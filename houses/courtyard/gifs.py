"""The README's two GIFs from the courtyard film's silent cut (hud.py's output), 600 px wide at 10 fps.

    python houses/courtyard/gifs.py [--film blueprint-out/courtyard/silent.mp4] [--out docs]

courtyard.gif: from 1.4 s, every 3rd frame (real time), 50 frames: the frame, floors and walls landing.
hero.gif: from 0.1 s, every 9th frame (3x speed), 52 frames: the whole build, the wave and the lights.
One palette per GIF, from its own frames only: palettegen reads to the end of its input, so an untrimmed input put the
rest of the film's colours into it and a change after the GIF's last frame changed the GIF (2026-12-19; trimmed, 7.4 and
6.3 MB, 13% and 4% closer to the film). Needs ffmpeg on PATH.
"""
import argparse
import os
import subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..", "..")
GIFS = {"courtyard": (1.4, 3, 50), "hero": (0.1, 9, 52)}  # name: (start s, every nth frame, frames)
PALETTE = ("scale=600:-2:flags=lanczos,split[a][b];[a]palettegen=max_colors=256:stats_mode=diff[p];"
           "[b][p]paletteuse=dither=sierra2_4a:diff_mode=rectangle")


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--film", default=os.path.join(ROOT, "blueprint-out", "courtyard", "silent.mp4"))
    ap.add_argument("--out", default=os.path.join(ROOT, "docs"))
    a = ap.parse_args()
    if not os.path.isfile(a.film):
        raise SystemExit(f"error: no film at {os.path.abspath(a.film)}")
    for name, (start, nth, count) in GIFS.items():
        path = os.path.abspath(os.path.join(a.out, f"{name}.gif"))
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", str(start), "-t", f"{nth * count / 30:.4f}", "-i", a.film,
                        "-vf", f"select='not(mod(n\\,{nth}))',setpts=N/10/TB,{PALETTE}",
                        "-frames:v", str(count), "-r", "10", "-loop", "0", path], check=True)
        print(f"{path}: {os.path.getsize(path) / 1e6:.1f} MB")


if __name__ == "__main__":
    main()
