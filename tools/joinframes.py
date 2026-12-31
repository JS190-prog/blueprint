"""Numbered pictures (and lettering, and sound) into one mp4 in which picture n sits exactly on frame n * step.

    python tools/joinframes.py <frames dir> --out <abs>/film.mp4 [--over <lettering dir>] [--audio mix.wav]
        [--fps 24] [--step 1] [--total 8352] [--res 1920x1080] [--crf 17] [--preset medium]
    python tools/joinframes.py --selftest

A file's number is the last run of digits in its name, and the pictures of a --step 3 preview are held for three frames.
It refuses a gap, and lettering that does not have the same numbers.

Why not a plain ffconcat list: ffmpeg gives a picture list the time base 1/25 s, so `duration 0.041667` is rounded and
`fps=24` (or `-r 30`) then drops one picture and doubles another about once a second. On 2026-12-26 a 348 s film lost 244
of its 8,352 pictures this way with the right frame count, length and sound, so every count check passed. Here the times
are written from the picture's index (`settb`, `setpts=N*step`) and the list's own are ignored. --selftest joins
pictures that carry their number and reads every one back.
"""
import argparse
import os
import re
import subprocess
import sys
import tempfile

FF, FP = os.environ.get("FFMPEG", "ffmpeg"), os.environ.get("FFPROBE", "ffprobe")


def numbered(folder):
    out = {}
    for n in os.listdir(folder):
        m = re.fullmatch(r".*?(\d+)\.png", n)
        if m and ".part" not in n:
            if int(m[1]) in out:
                raise ValueError(f"{folder}: two pictures numbered {int(m[1])}")
            out[int(m[1])] = os.path.join(os.path.abspath(folder), n).replace("\\", "/")
    if not out:
        raise ValueError(f"{folder}: no numbered PNG")
    return out


def filters(step, fps, size, over):
    at = f"settb=1/{fps},setpts=N*{step},"
    tail = "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p,setparams=color_primaries=bt709:color_trc=bt709:colorspace=bt709[x]"
    fit = (f"scale={size[0]}:{size[1]}:flags=lanczos," if size else "") + f"fps={fps},"
    if not over:
        return f"[0:v]{at}{fit}format=gbrp,{tail}"
    return f"[0:v]{at}{fit}format=gbrp[v];[1:v]{at}{fit.replace('lanczos', 'area')}format=rgba[o];[v][o]overlay=format=gbrp,{tail}"


def join(frames, out, over=None, audio=None, fps=24, step=1, total=None, size=None, crf=17, preset="medium"):
    pics = numbered(frames)
    keys = sorted(pics)
    want = list(range(keys[0], keys[0] + len(keys) * step, step))
    if keys != want:
        raise ValueError(f"pictures are not every {step}: first difference at {next(a for a, b in zip(want, keys) if a != b)}")
    total = total or len(keys) * step
    if not (len(keys) - 1) * step < total <= len(keys) * step:
        raise ValueError(f"{len(keys)} pictures at step {step} cannot make {total} frames")
    sets = [pics]
    if over:
        sets.append(numbered(over))
        if sorted(sets[1]) != keys:
            raise ValueError(f"{len(set(keys) ^ set(sets[1]))} numbers are in only one of the two folders")
    with tempfile.TemporaryDirectory() as tmp:
        cmd = [FF, "-v", "error", "-y"]
        for i, s in enumerate(sets):
            path = os.path.join(tmp, f"{i}.ffconcat")
            with open(path, "w", encoding="utf-8") as f:       # the last one twice: the list's last picture has no length of its own
                f.write("ffconcat version 1.0\n" + "".join(f"file '{s[k]}'\nduration {step / fps:.6f}\n" for k in keys) + f"file '{s[keys[-1]]}'\n")
            cmd += ["-safe", "0", "-f", "concat", "-i", path]
        if audio:
            cmd += ["-i", audio]
        cmd += ["-filter_complex", filters(step, fps, size, over), "-map", "[x]"]
        if audio:
            cmd += ["-map", f"{len(sets)}:a", "-c:a", "aac", "-b:a", "192k", "-ar", "48000"]
        cmd += ["-frames:v", str(total), "-c:v", "libx264", "-crf", str(crf), "-preset", preset, "-colorspace", "bt709",
                "-color_primaries", "bt709", "-color_trc", "bt709", "-movflags", "+faststart", out]
        subprocess.run(cmd, check=True)
    n = int(subprocess.run([FP, "-v", "error", "-count_packets", "-select_streams", "v", "-show_entries", "stream=nb_read_packets",
                            "-of", "csv=p=0", out], capture_output=True, text=True, check=True).stdout.strip().strip(","))
    if n != total:
        raise ValueError(f"{out} has {n} frames, not {total}")
    return n


def selftest():
    from PIL import Image
    w, bits, n = 24, 8, 200

    def draw(folder, mode, top):
        os.makedirs(folder)
        for i in range(n):
            im = Image.new(mode, (w * bits, 64), (0, 0, 0) if mode == "RGB" else (0, 0, 0, 0))
            for b in range(bits):
                if i >> b & 1:
                    im.paste((255,) * len(mode), (b * w, top, b * w + w, top + 32))
            im.save(f"{folder}/f_{i * step:05d}.png")

    def read(path):                                           # both numbers of every frame: the picture's row and the lettering's
        raw = subprocess.run([FF, "-v", "error", "-i", path, "-fps_mode", "passthrough", "-f", "rawvideo", "-pix_fmt", "gray", "-"],
                             capture_output=True, check=True).stdout
        size = w * bits * 64
        return [[sum((raw[k + y * w * bits + b * w + w // 2] > 127) << b for b in range(bits)) for y in (16, 48)] for k in range(0, len(raw), size)]
    with tempfile.TemporaryDirectory() as tmp:
        for fps, step in ((24, 1), (24, 3), (30, 1), (30, 3)):
            a, o, out = f"{tmp}/a{fps}{step}", f"{tmp}/o{fps}{step}", f"{tmp}/{fps}{step}.mp4"
            draw(a, "RGB", 0)
            draw(o, "RGBA", 32)
            total = n * step - (step - 1)                      # a film whose length is not a multiple of the step
            join(a, out, over=o, fps=fps, step=step, total=total, preset="ultrafast")
            bad = [k for k, got in enumerate(read(out)) if got != [k // step] * 2]
            assert not bad, f"{fps} fps step {step}: {len(bad)} frames show another picture, first {bad[:5]}"
        os.remove(f"{a}/f_{30 * step:05d}.png")
        try:
            join(a, out, fps=fps, step=step)
        except ValueError:
            pass
        else:
            raise AssertionError("a gap was not refused")
        # the file says bt709, so read as bt709 a flat colour must come back (a missing matrix gave 28 99 181 for 35 102 177, 2026-12-31)
        os.makedirs(f"{tmp}/c")
        want = (35, 102, 177)
        for i in range(3):
            Image.new("RGB", (64, 64), want).save(f"{tmp}/c/f_{i}.png")
        join(f"{tmp}/c", f"{tmp}/c.mp4")
        got = subprocess.run([FF, "-v", "error", "-i", f"{tmp}/c.mp4", "-frames:v", "1", "-vf", "scale=in_color_matrix=bt709,format=rgb24",
                              "-f", "rawvideo", "-"], capture_output=True, check=True).stdout[:3]
        assert max(abs(x - y) for x, y in zip(got, want)) <= 3, f"colour {want} comes back as {tuple(got)}"
    print("joinframes selftest ok")


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("frames", nargs="?")
    p.add_argument("--out")
    p.add_argument("--over")
    p.add_argument("--audio")
    p.add_argument("--fps", type=int, default=24)
    p.add_argument("--step", type=int, default=1)
    p.add_argument("--total", type=int)
    p.add_argument("--res", type=lambda s: tuple(map(int, s.split("x"))))
    p.add_argument("--crf", type=int, default=17)
    p.add_argument("--preset", default="medium")
    p.add_argument("--selftest", action="store_true")
    a = p.parse_args()
    if a.selftest:
        return selftest()
    if not a.frames or not a.out:
        p.error("a frames folder and --out are needed")
    try:
        n = join(a.frames, os.path.abspath(a.out), a.over, a.audio, a.fps, a.step, a.total, a.res, a.crf, a.preset)
    except ValueError as e:
        sys.exit(f"error: {e}")
    print("SAVED", os.path.abspath(a.out), n, "frames")


if __name__ == "__main__":
    main()
