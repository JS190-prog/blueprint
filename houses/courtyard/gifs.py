"""The README's two GIFs from the courtyard film's silent cut (hud.py's output), 600 px wide at 10 fps.

    python houses/courtyard/gifs.py [--film blueprint-out/courtyard/silent.mp4] [--out docs]
    python houses/courtyard/gifs.py --selftest

courtyard.gif: from 1.4 s, every 3rd frame (real time), 50 frames: the frame, floors and walls landing.
hero.gif: from 0.1 s, every 9th frame (3x speed), 52 frames: the whole build, the wave and the lights.
One palette per GIF, from its own frames only: palettegen reads to the end of its input, so an untrimmed input put the
rest of the film's colours into it and a change after the GIF's last frame changed the GIF (2026-12-19; trimmed, 7.4 and
6.3 MB, 13% and 4% closer to the film). Needs ffmpeg on PATH.
"""
import argparse
import os
import subprocess
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..", "..")
GIFS = {"courtyard": (1.4, 3, 50), "hero": (0.1, 9, 52)}  # name: (start s, every nth frame, frames)
PALETTE = ("scale=600:-2:flags=lanczos,split[a][b];[a]palettegen=max_colors=256:stats_mode=diff[p];"
           "[b][p]paletteuse=dither=sierra2_4a:diff_mode=rectangle")


def gif(film, path, start, nth, count, fps=30):
    """`count` frames of `film`, every `nth` from `start` s, at 10 fps; the input is cut to them before the palette."""
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", str(start), "-t", f"{nth * count / fps:.4f}", "-i", film,
                    "-vf", f"select='not(mod(n\\,{nth}))',setpts=N/10/TB,{PALETTE}",
                    "-frames:v", str(count), "-r", "10", "-loop", "0", path], check=True)


def global_palette(path):
    """The GIF's global colour table as (r, g, b) tuples."""
    data = open(path, "rb").read()
    assert data[:6] in (b"GIF87a", b"GIF89a") and data[10] & 0x80, "no global colour table"
    n = 2 << (data[10] & 7)
    return [tuple(data[13 + 3 * i:16 + 3 * i]) for i in range(n)]


def selftest():
    """Grey noise for 2 s, then red noise: a GIF of the grey part alone has no red in its palette, and its frame count."""
    with tempfile.TemporaryDirectory() as tmp:
        film, out = os.path.join(tmp, "film.mp4"), os.path.join(tmp, "t.gif")
        seg = "color=c={}:s=96x54:r=30:d=2,format=yuv420p,noise=c0s=40:c0f=t"  # noise in the luma only: grey stays grey
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", seg.format("gray"), "-f", "lavfi", "-i", seg.format("red"),
                        "-filter_complex", "[0][1]concat=n=2:v=1:a=0", "-c:v", "libx264", "-pix_fmt", "yuv420p", film], check=True)
        gif(film, out, 0.1, 3, 15)  # 0.1-1.6 s, all grey
        frames = subprocess.run(["ffprobe", "-v", "error", "-count_frames", "-show_entries", "stream=nb_read_frames", "-of", "csv=p=0", out],
                                capture_output=True, text=True, encoding="utf-8", check=True).stdout.strip()
        reds = [c for c in global_palette(out) if c[0] - max(c[1], c[2]) > 60]
        assert frames == "15" and not reds, (frames, reds[:5])
    print("gifs selftest ok")


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--film", default=os.path.join(ROOT, "blueprint-out", "courtyard", "silent.mp4"))
    ap.add_argument("--out", default=os.path.join(ROOT, "docs"))
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if not os.path.isfile(a.film):
        raise SystemExit(f"error: no film at {os.path.abspath(a.film)}")
    for name, (start, nth, count) in GIFS.items():
        path = os.path.abspath(os.path.join(a.out, f"{name}.gif"))
        gif(a.film, path, start, nth, count)
        print(f"{path}: {os.path.getsize(path) / 1e6:.1f} MB")


if __name__ == "__main__":
    main()
