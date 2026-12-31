"""The plan film: one generated image per shot, the narration and the captions, before any scene is built.

A narrated 3D film used to be shown first as a 270p render, so every change to what it says or shows (open on a hook,
a park that looks planted, a route you can see) cost a rebuild of the scenes and an hour of rendering. The person
approves the plan on this instead: the script's lines spoken by the same local voice the film uses (the takes are named
by their text, so the film reuses them), each over a still made by an image model, with the film's captions. Only the
approved plan is built in 3D and rendered at 270p, for the motion and the timing.

    python tools/animatic.py prompts script.json --out plan/shots.json [--style "..."]
    python tools/animatic.py images plan/shots.json --imagegen <generator.py> [--homes main,alt]
    python tools/animatic.py film script.json --shots plan/shots.json --out plan/plan.mp4 [--voice voice/] [--reading r.json]
    python -I tools/animatic.py --selftest

script.json is the clock's (tools/clock.py): {"scenes": [{"id", "say", "part"?, "top"?, "shot"?}, ...]}. `shot` says in
plain words what the picture shows ("eye-level view into the residents' restaurant, lunch buffet, forest outside the
windows"). A line without `shot` keeps the previous line's picture, so one image serves the lines of one scene and the
credits go to shots, not sentences.

shots.json: [{"key", "shot", "prompt", "out", "lines": [ids]}]; `out` is plan/img/<key>.png, key the first 8 hex digits of the
sha1 of the prompt, so an edited shot gets a new image and an untouched one keeps its own. Edit a prompt there by hand
and run `images` again: only missing images are made.

images: calls `python -I <generator> --prompt P --out O --homes H` for every missing image, one job at a time per home
(an account), the homes in parallel. The generator is the machine's image wrapper (for Codex: codex_imagegen.py, which
falls over to the next home when one is out of credits). A failed shot is reported; run `images` again when the credit is
back. `film` refuses while any shot has no image: the plan is shown in pictures or not at all (a grey card with words was
rejected by the person, 2026-12-04).

film: every line lasts its tidied take plus the clock's GAP (and REST before a new part), exactly as long as its scene
will be; without --voice the length is estimated from the syllables (7 a second) and the film is silent. The picture
drifts in slowly (8%), the caption is the line as written, `top` sits in a box at the top. Next to the film it writes
<out>.sheet.jpg: every shot with the ids of its lines, so the person can say "s07 shows the wrong thing".

Pillow, numpy (for the takes, through clock.py), ffmpeg and ffprobe.
"""
import argparse
import hashlib
import json
import os
import queue
import re
import subprocess
import sys
import tempfile
import threading

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import clock  # noqa: E402

SIZE = (1280, 720)
FPS = clock.FPS
SYLLABLES_PER_S = 7.0
DRIFT = 0.08
NO_TEXT = "No text, letters, numbers, signs, logos or watermarks anywhere in the image."
STYLE = ("Photoreal architectural visualisation still, natural light, 16:9 wide frame, eye-level or aerial as described, "
         "Korean apartment complex context.")
FONTS = ("C:/Windows/Fonts/malgunbd.ttf", "C:/Windows/Fonts/malgun.ttf",
         "/usr/share/fonts/truetype/noto/NotoSansCJK-Bold.ttc", "/System/Library/Fonts/AppleSDGothicNeo.ttc")


def font_file(path=None):
    for f in ([path] if path else FONTS):
        if f and os.path.exists(f):
            return f
    sys.exit("animatic: no font with Hangul found; give --font")


# ---------------------------------------------------------------- shots
def shots(script, style=STYLE):
    """One shot per run of lines that share a picture: a line without `shot` keeps the one before."""
    out, current = [], None
    for s in script["scenes"]:
        if s.get("shot"):
            prompt = f"generate one 16:9 image. {style} {s['shot'].strip().rstrip('.')}. {NO_TEXT}"
            key = hashlib.sha1(prompt.encode("utf-8")).hexdigest()[:8]
            current = {"key": key, "shot": s["shot"].strip(), "prompt": prompt, "out": f"img/{key}.png", "lines": []}
            out.append(current)
        if current is None:
            raise ValueError(f"the first line ({s['id']}) needs a shot")
        current["lines"].append(s["id"])
    return out


def generate(shots_path, generator, homes, python=sys.executable):
    """Every missing image, one job per home at a time. Returns the keys that failed."""
    base = os.path.dirname(os.path.abspath(shots_path))
    todo = queue.Queue()
    for sh in json.load(open(shots_path, encoding="utf-8")):
        if not os.path.exists(os.path.join(base, sh["out"])):
            todo.put(sh)
    failed, lock = [], threading.Lock()
    print(f"animatic: {todo.qsize()} image(s) to make on {', '.join(homes)}", flush=True)

    def worker(home):
        while True:
            try:
                sh = todo.get_nowait()
            except queue.Empty:
                return
            out = os.path.join(base, sh["out"])
            os.makedirs(os.path.dirname(out), exist_ok=True)
            r = subprocess.run([python, "-I", generator, "--prompt", sh["prompt"], "--out", out, "--homes", home],
                               capture_output=True, text=True, encoding="utf-8", errors="replace")
            ok = r.returncode == 0 and os.path.exists(out)
            with lock:
                print(f"  {sh['key']} {'+'.join(sh['lines'])} on {home}: {'ok' if ok else 'FAILED ' + r.stderr.strip()[-300:]}", flush=True)
                if not ok:
                    failed.append(sh["key"])

    threads = [threading.Thread(target=worker, args=(h,)) for h in homes]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return failed


# ---------------------------------------------------------------- film
def durations(script, voice=None, tidy_dir=None, reading=None):
    """{id: (seconds, tidied take or None)}: the clock's length when the line is spoken, else an estimate."""
    scenes = script["scenes"]
    ck = clock.Clock(script, voice, tidy_dir, reading) if voice else None
    out = {}
    for s, then in zip(scenes, scenes[1:] + [None]):
        rest = clock.REST if then is None or then.get("part") != s.get("part") else 0.0
        wav = None
        if ck:
            wav = ck.wav_of(s["say"])
            speech = clock.length(wav)
        else:
            speech = len(re.findall(r"[가-힣A-Za-z0-9]", s["say"])) / SYLLABLES_PER_S
        out[s["id"]] = (round((speech + clock.GAP + rest) * FPS) / FPS, wav)
    return out


def overlay(path, s, fnt):
    from PIL import Image, ImageDraw, ImageFont
    img = Image.new("RGBA", SIZE, (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    def block(text, size, y, box, bottom=False):
        f = ImageFont.truetype(fnt, size)
        rows = clock.wrap(text, lambda r: d.textlength(r, font=f), SIZE[0] - 200)
        step = int(size * 1.35)
        top = y - step * len(rows) if bottom else y
        w = max(d.textlength(r, font=f) for r in rows)
        d.rounded_rectangle([(SIZE[0] - w) / 2 - 16, top - 8, (SIZE[0] + w) / 2 + 16, top + step * len(rows) + 2], 10, fill=box)
        for i, r in enumerate(rows):
            d.text(((SIZE[0] - d.textlength(r, font=f)) / 2, top + i * step), r, font=f, fill=(255, 255, 255, 255))

    if s.get("top"):
        block(s["top"], 30, 40, (20, 60, 110, 215))
    block(s["say"], 32, SIZE[1] - 40, (0, 0, 0, 150), bottom=True)
    d.text((16, 12), s["id"], font=ImageFont.truetype(fnt, 20), fill=(255, 255, 255, 200))
    img.save(path)


# RGB pictures go into the film with the HD matrix and say so; ffmpeg's default is bt601, which shifts blues and reds (2026-12-31)
BT709 = "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p,setparams=color_primaries=bt709:color_trc=bt709:colorspace=bt709"


def segment(img, ovl, wav, seconds, out):
    n = round(seconds * FPS)
    zoom = f"1+{DRIFT}*on/{max(n - 1, 1)}"
    vf = (f"[0:v]scale={SIZE[0] * 2}:{SIZE[1] * 2}:force_original_aspect_ratio=increase,crop={SIZE[0] * 2}:{SIZE[1] * 2},"
          f"zoompan=z='{zoom}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={n}:s={SIZE[0]}x{SIZE[1]}:fps={FPS}[b];"
          f"[b][1:v]overlay=0:0:format=gbrp,{BT709}[v]")
    audio = ["-i", wav] if wav else ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo"]
    af = "[2:a]aresample=48000,aformat=channel_layouts=stereo,apad[a]"
    clock.run([clock.FF, "-v", "error", "-y", "-i", img, "-i", ovl, *audio, "-filter_complex", vf + ";" + af,
               "-map", "[v]", "-map", "[a]", "-frames:v", str(n), "-t", f"{n / FPS:.4f}", "-c:v", "libx264", "-preset",
               "veryfast", "-crf", "23", "-r", str(FPS), "-c:a", "aac", "-b:a", "160k", "-ar", "48000", out])


def sheet(entries, out, fnt, cols=4):
    """Every shot with the ids of its lines."""
    from PIL import Image, ImageDraw, ImageFont
    w, h = 400, 225
    rows = (len(entries) + cols - 1) // cols
    img = Image.new("RGB", (cols * w, rows * (h + 30)), (20, 20, 20))
    d = ImageDraw.Draw(img)
    f = ImageFont.truetype(fnt, 18)
    for i, (path, label) in enumerate(entries):
        x, y = i % cols * w, i // cols * (h + 30)
        img.paste(Image.open(path).convert("RGB").resize((w - 6, h - 6)), (x + 3, y + 3))
        d.text((x + 6, y + h), label, font=f, fill=(240, 240, 240))
    img.save(out, quality=88)


def film(script, shots_list, base, out, voice=None, tidy_dir=None, reading=None, fnt=None):
    """The plan film and its sheet. Returns the total seconds."""
    fnt = font_file(fnt)
    missing = [f"{sh['key']} ({'+'.join(sh['lines'])})" for sh in shots_list if not os.path.exists(os.path.join(base, sh["out"]))]
    if missing:
        raise FileNotFoundError(f"no image yet for {len(missing)} shot(s): {', '.join(missing)}; run `images` first")
    dur = durations(script, voice, tidy_dir, reading)
    by_line = {i: sh for sh in shots_list for i in sh["lines"]}
    tmp = tempfile.mkdtemp(prefix="animatic_")
    parts, seen, total = [], [], 0.0
    for s in script["scenes"]:
        sh = by_line[s["id"]]
        img = os.path.join(base, sh["out"])
        if sh["key"] not in [k for k, _ in seen]:
            seen.append((sh["key"], img))
        ovl = os.path.join(tmp, f"ovl_{s['id']}.png")
        overlay(ovl, s, fnt)
        seconds, wav = dur[s["id"]]
        part = os.path.join(tmp, f"{len(parts):03d}.mp4")
        segment(img, ovl, wav, seconds, part)
        parts.append(part)
        total += seconds
    listing = os.path.join(tmp, "list.txt")
    with open(listing, "w", encoding="utf-8") as f:
        f.writelines(f"file '{p.replace(os.sep, '/')}'\n" for p in parts)
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    clock.run([clock.FF, "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", listing, "-c", "copy", "-movflags", "+faststart", out])
    labels = {k: "+".join(sh["lines"]) for sh in shots_list for k in [sh["key"]]}
    sheet([(img, labels[k]) for k, img in seen], os.path.splitext(out)[0] + ".sheet.jpg", fnt)
    return total


# ---------------------------------------------------------------- selftest
def selftest():
    from PIL import Image
    script = {"scenes": [{"id": "s01", "part": "a", "say": "점심과 저녁을 단지 안 식당에서 해결합니다.", "shot": "restaurant"},
                         {"id": "s02", "part": "a", "say": "아이들은 독서실에서 공부합니다.", "top": "관리형 독서실"},
                         {"id": "s03", "part": "b", "say": "바로 이 단지입니다.", "shot": "aerial view"}]}
    sh = shots(script, style="S.")
    assert [x["lines"] for x in sh] == [["s01", "s02"], ["s03"]], sh
    assert sh[0]["prompt"] == f"generate one 16:9 image. S. restaurant. {NO_TEXT}" and sh[0]["out"] == f"img/{sh[0]['key']}.png"
    assert shots(script, style="S.")[1]["key"] == sh[1]["key"] != shots(script, style="T.")[1]["key"]
    try:
        shots({"scenes": [{"id": "x", "say": "a"}]})
        raise AssertionError("a first line without a shot passed")
    except ValueError:
        pass
    d = durations(script)
    assert d["s01"][1] is None and abs(d["s01"][0] - (18 / 7 + clock.GAP)) < 1 / FPS, d  # same part follows: no REST
    assert abs(d["s02"][0] - (14 / 7 + clock.GAP + clock.REST)) < 1 / FPS, d
    with tempfile.TemporaryDirectory() as base:
        os.makedirs(os.path.join(base, "img"))
        Image.new("RGB", (1536, 1024), (90, 140, 90)).save(os.path.join(base, sh[0]["out"]))
        out = os.path.join(base, "plan.mp4")
        try:
            film(script, sh, base, out)
            raise AssertionError("a plan without s03's image was made")
        except FileNotFoundError as e:
            assert "s03" in str(e) and not os.path.exists(out), e
        Image.new("RGB", (1024, 1536), (60, 90, 140)).save(os.path.join(base, sh[1]["out"]))  # upright: cropped to 16:9
        total = film(script, sh, base, out)
        got = float(clock.run([clock.FP, "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", out]))
        assert abs(got - total) < 0.15, (got, total)
        assert os.path.exists(os.path.join(base, "plan.sheet.jpg"))
    print("animatic selftest ok")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd")
    p = sub.add_parser("prompts", help="write one prompt per shot")
    p.add_argument("script")
    p.add_argument("--out", required=True)
    p.add_argument("--style", default=STYLE)
    g = sub.add_parser("images", help="make the missing images")
    g.add_argument("shots")
    g.add_argument("--imagegen", required=True, help="image wrapper: --prompt P --out O --homes H")
    g.add_argument("--homes", default="main,alt")
    f = sub.add_parser("film", help="the plan film and its sheet")
    f.add_argument("script")
    f.add_argument("--shots", required=True)
    f.add_argument("--out", required=True)
    f.add_argument("--voice")
    f.add_argument("--tidy")
    f.add_argument("--reading")
    f.add_argument("--font")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if a.cmd == "prompts":
        data = shots(json.load(open(a.script, encoding="utf-8")), a.style)
        old = {}
        if os.path.exists(a.out):  # a prompt edited by hand stays, as long as its lines are the same
            old = {"+".join(x["lines"]): x for x in json.load(open(a.out, encoding="utf-8"))}
        data = [old.get("+".join(x["lines"]), x) for x in data]
        clock.write_if_changed(a.out, data)
        print(f"{len(data)} shots for {sum(len(x['lines']) for x in data)} lines -> {a.out}")
    elif a.cmd == "images":
        failed = generate(a.shots, a.imagegen, [h for h in a.homes.split(",") if h])
        sys.exit(f"animatic: {len(failed)} image(s) failed: {', '.join(failed)}" if failed else 0)
    elif a.cmd == "film":
        script = json.load(open(a.script, encoding="utf-8"))
        reading = json.load(open(a.reading, encoding="utf-8")) if a.reading else {}
        sh = json.load(open(a.shots, encoding="utf-8"))
        tidy_dir = a.tidy or os.path.join(os.path.dirname(os.path.abspath(a.out)), "tidy")
        total = film(script, sh, os.path.dirname(os.path.abspath(a.shots)), a.out, a.voice, tidy_dir, reading, a.font)
        print(f"{a.out}: {total:.1f} s, {len(sh)} shots, sheet {os.path.splitext(a.out)[0]}.sheet.jpg")
    else:
        ap.error("give a command or --selftest")


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    main()
