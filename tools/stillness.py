"""How much of a film is still? The mean absolute difference of 8-bit luma between neighbouring frames, measured in a band
of the picture that carries no captions.

    python tools/stillness.py film.mp4 [more.mp4 ...] [--size 1280x720] [--band 140:580] [--threshold 0.12] [--text]

A pair of neighbouring frames whose mean absolute luma difference is under the threshold (0.12) is still. The film is
scaled to --size first (the finished 24 fps cut was measured at 1280x720, band rows 140-579 of 720, which leaves out the
caption block at the bottom and the notice at the top), then the band is cut out and turned to grey. Prints a JSON list
with, per film, the number of pairs, the number of still ones, the percentage and the index of every still pair
(counting from 1); --text prints one line per film instead. A still pair is a picture that was stretched or frozen to
fit a sentence, or a camera that stopped on arrival; the first cut of a construction film had 27.8% of them, the
finished one 0.27%.

Needs ffmpeg on PATH (or FFMPEG=/path/to/ffmpeg) and numpy. Exit code 1 when a film cannot be read.

    python -I tools/stillness.py --selftest
"""
import argparse
import json
import os
import subprocess
import sys

FF = os.environ.get("FFMPEG", "ffmpeg")
THRESHOLD = 0.12


def still_pairs(frames, threshold=THRESHOLD):
    """frames: iterable of uint8 grey arrays of one size -> (number of pairs, [index of the first frame of each still pair, from 1])."""
    import numpy as np

    previous, pairs, still = None, 0, []
    for frame in frames:
        frame = np.asarray(frame).astype(np.int16)
        if previous is not None:
            pairs += 1
            if np.abs(frame - previous).mean() < threshold:
                still.append(pairs)
        previous = frame
    return pairs, still


def band_frames(process, width, height):
    while raw := process.stdout.read(width * height):
        if len(raw) < width * height:
            break
        import numpy as np

        yield np.frombuffer(raw, dtype=np.uint8).reshape(height, width)


def measure(path, size=(1280, 720), band=(140, 580), threshold=THRESHOLD):
    """The stillness of one film: the keys path, pairs, still, percent, indices."""
    width, rows = size[0], band[1] - band[0]
    command = [FF, "-v", "error", "-threads", "2", "-i", path,
               "-vf", f"scale={size[0]}:{size[1]},crop={width}:{rows}:0:{band[0]},format=gray", "-an", "-f", "rawvideo", "-"]
    with subprocess.Popen(command, stdout=subprocess.PIPE) as process:
        pairs, still = still_pairs(band_frames(process, width, rows), threshold)
        if process.wait():
            raise RuntimeError(f"ffmpeg exit {process.returncode}: {path}")
    return {"path": path, "pairs": pairs, "still": len(still), "percent": round(100 * len(still) / max(1, pairs), 4), "indices": still}


def selftest():
    import tempfile

    import numpy as np

    rng = np.random.default_rng(1)
    a = rng.integers(0, 255, (40, 64), dtype=np.uint8)
    moving = [np.roll(a, 3 * k, axis=1) for k in range(5)]
    pairs, still = still_pairs(moving + [moving[-1]] * 3)  # four moving pairs, then three frozen ones
    assert (pairs, still) == (7, [5, 6, 7]), (pairs, still)
    assert still_pairs([a + (k % 2) for k in range(4)], 0.12)[1] == []  # a flicker of 1 level is not still
    assert still_pairs([a, a + np.uint8(0)], 0.12)[1] == [1]
    with tempfile.TemporaryDirectory() as tmp:
        clip = os.path.join(tmp, "t.mp4")
        # 1 s of moving test picture, then its last frame held for 1 s at 24 fps: 47 pairs, the last 24 of them still
        subprocess.run([FF, "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=320x180:r=24:d=1", "-vf",
                        "tpad=stop_mode=clone:stop_duration=1", "-pix_fmt", "yuv420p", "-c:v", "libx264", "-crf", "12", clip], check=True)
        r = measure(clip, size=(320, 180), band=(20, 160))
        assert r["pairs"] == 47 and 22 <= r["still"] <= 24 and r["indices"][-1] == 47, r
        assert r["indices"][0] >= 24, r  # nothing before the hold is still
    print(f"stillness selftest ok: {r['still']} of {r['pairs']} pairs still ({r['percent']}%)")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("films", nargs="*")
    ap.add_argument("--size", default="1280x720", help="scale the film to this first (default 1280x720)")
    ap.add_argument("--band", default="140:580", help="first and one-past-last row of the caption-free band (default 140:580)")
    ap.add_argument("--threshold", type=float, default=THRESHOLD, help="mean absolute luma difference under which a pair is still (0.12)")
    ap.add_argument("--text", action="store_true", help="one summary line per film instead of the JSON with every still pair's index")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest or a.films == ["selftest"]:
        return selftest()
    if not a.films:
        ap.error("give at least one film")
    size = tuple(int(v) for v in a.size.lower().split("x"))
    band = tuple(int(v) for v in a.band.split(":"))
    assert len(size) == 2 and len(band) == 2 and 0 <= band[0] < band[1] <= size[1], (size, band)
    out = [measure(p, size, band, a.threshold) for p in a.films]
    if a.text:
        for r in out:
            print(f"{r['path']}: {r['still']} of {r['pairs']} pairs still ({r['percent']}%)")
    else:
        print(json.dumps(out, indent=1))


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    main()
