"""A click-worthy upload thumbnail from frames of the film: the pulled-out home on the left, its furnished room on the
right, one short reaction line and one red marker.

  uv run --no-project --with pillow python -X utf8 tools/thumbnail.py <spec.json>   (or --selftest)

spec (paths relative to the spec file):
  {"out": "out/film/thumbnail.png",
   "left":  {"video": "out/shorts/short1.mp4", "t": 3.5, "box": [70, 300, 1010, 1240]},   # source pixels x0 y0 x1 y1
   "right": {"video": "out/film/final_1080p.mp4", "t": 121, "box": [560, 0, 1295, 940]},  # or "image": "a.png"
   "ring":  [343, 540, 320, 175],    # red ellipse on the output: centre x, centre y, radius x, radius y
   "text":  "이 집 안은?",            # the reaction, 2-6 letters (spaces and ?! not counted)
   "tag":   "3D 예상도"}              # small honest label (an estimate is still an estimate)

Why this layout: on the channel this was made for, the Shorts that opened on the tower with one home pulled out kept
54-60% of viewers, the best of 100 videos, while thumbnails that restated the title in a text band drew few clicks.
So the thumbnail shows that same moment large, answers it with the room inside, and adds a reaction instead of the
title. Each box is cover-fitted to its panel (centre-cropped), so choose boxes that avoid burned-in captions.
"""
import json
import os
import re
import subprocess
import sys
import tempfile

from PIL import Image, ImageDraw, ImageFont

W, H = 1280, 720
SPLIT = 717                      # left panel width; the right panel gets the rest
GAP = 8                          # white divider
FONTS = [os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\Windows\Fonts\Pretendard-Black.ttf"),
         r"C:\Windows\Fonts\Pretendard-Black.ttf", r"C:\Windows\Fonts\malgunbd.ttf"]
YELLOW, RED, INK = (255, 214, 0), (235, 30, 35), (10, 12, 16)


def letters(text):
    return len(re.sub(r"[\s?!.,~]", "", text))


def font(size):
    for f in FONTS:
        if os.path.exists(f):
            return ImageFont.truetype(f, size)
    raise SystemExit("no heavy Korean font found (Pretendard Black or Malgun Gothic Bold)")


def cover(img, w, h):
    """Scale and centre-crop img to exactly w x h."""
    s = max(w / img.width, h / img.height)
    img = img.resize((round(img.width * s), round(img.height * s)), Image.LANCZOS)
    x, y = (img.width - w) // 2, (img.height - h) // 2
    return img.crop((x, y, x + w, y + h))


def grab(src, base, tmp):
    if "image" in src:
        img = Image.open(os.path.join(base, src["image"]))
    else:
        png = os.path.join(tmp, f"f{abs(hash(json.dumps(src, sort_keys=True)))}.png")
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", str(src["t"]), "-i", os.path.join(base, src["video"]),
                        "-frames:v", "1", png], check=True)
        img = Image.open(png)
    return img.convert("RGB").crop(tuple(src["box"])) if src.get("box") else img.convert("RGB")


def compose(left, right, ring, text, tag):
    canvas = Image.new("RGB", (W, H), "white")
    canvas.paste(cover(left, SPLIT, H), (0, 0))
    canvas.paste(cover(right, W - SPLIT - GAP, H), (SPLIT + GAP, 0))
    d = ImageDraw.Draw(canvas)
    cx, cy, rx, ry = ring
    for k in range(3):  # a dark halo under the red ring so it reads on light facades
        d.ellipse((cx - rx - k, cy - ry - k, cx + rx + k, cy + ry + k), outline=INK, width=4)
    d.ellipse((cx - rx, cy - ry, cx + rx, cy + ry), outline=RED, width=12)
    # arrow from the ring to the room
    x0, x1, y = cx + rx - 10, SPLIT + 70, cy
    d.line((x0, y, x1 - 40, y), fill=INK, width=30)
    d.line((x0, y, x1 - 40, y), fill=RED, width=20)
    d.polygon([(x1, y), (x1 - 62, y - 44), (x1 - 62, y + 44)], fill=RED, outline=INK)
    big = font(150)
    while d.textlength(text, font=big) > W - 80 and big.size > 60:
        big = font(big.size - 6)
    d.text((40, 24), text, font=big, fill=YELLOW, stroke_width=14, stroke_fill=INK)
    if tag:
        f = font(38)
        tw = d.textlength(tag, font=f)
        d.rounded_rectangle((40, H - 90, 40 + tw + 40, H - 30), radius=16, fill=(12, 18, 28))
        d.text((60, H - 84), tag, font=f, fill="white")
    return canvas


def selftest():
    assert letters("이 집 안은?") == 4 and letters("아직 없는 집") == 5 and letters("집") == 1
    assert cover(Image.new("RGB", (1920, 1080)), 563, 720).size == (563, 720)
    assert cover(Image.new("RGB", (940, 940)), SPLIT, H).size == (SPLIT, H)
    left, right = Image.new("RGB", (940, 940), (120, 130, 140)), Image.new("RGB", (735, 940), (230, 225, 215))
    img = compose(left, right, [343, 532, 323, 176], "이 집 안은?", "3D 예상도")
    assert img.size == (W, H)
    assert img.getpixel((SPLIT + GAP // 2, 10)) == (255, 255, 255)   # divider
    assert img.getpixel((343 + 323 - 3, 532)) == RED                   # ring edge
    print("selftest ok")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if sys.argv[1:] == ["--selftest"]:
        selftest()
        sys.exit()
    spec_path = os.path.abspath(sys.argv[1])
    base = os.path.dirname(spec_path)
    spec = json.load(open(spec_path, encoding="utf-8"))
    n = letters(spec["text"])
    if not 2 <= n <= 6:
        raise SystemExit(f"reaction text must be 2-6 letters, got {n}: {spec['text']!r}")
    with tempfile.TemporaryDirectory() as tmp:
        img = compose(grab(spec["left"], base, tmp), grab(spec["right"], base, tmp), spec["ring"], spec["text"], spec.get("tag"))
    out = os.path.join(base, spec["out"])
    os.makedirs(os.path.dirname(out), exist_ok=True)
    img.save(out, optimize=True)
    size = os.path.getsize(out)
    if size >= 2 * 1024 * 1024:  # YouTube refuses thumbnails of 2 MB or more
        img.save(out := os.path.splitext(out)[0] + ".jpg", quality=90)
        size = os.path.getsize(out)
    print(out, size)
    assert size < 2 * 1024 * 1024
