"""Check a film's burned-in captions before the encode: rows, time on screen, reading speed, gaps, cuts, safe zones.

clock.py only wraps a caption to a width. This reads the captions the way the film's assembler makes them and says what a
viewer would trip over, so it is found in seconds and not after a 15-minute encode.

    python tools/caption_check.py script.json --frames frames.json [--short N | --set NAME] [--upright] [--font F]
    python tools/caption_check.py --srt final_1080p.srt [--frames frames.json] [--upright] [--font F]
    python tools/caption_check.py script.json --frames frames.json --upright --overlay-spec walk_2d/spec.json
    python tools/caption_check.py ... --format json        # {"schema": "blueprint/issues@1", ...}
    python -I tools/caption_check.py --selftest

Exit 0: no errors (warnings are allowed). 1: at least one error. 2: bad input ("error: ..." on stderr, no traceback).
Results go to stdout, notes to stderr.

Where the captions come from
  * script.json is the clock's (tools/clock.py): {"scenes": [{"id", "say", ...}], "sets": {name: [line, ...]},
    "shorts": [{"order": N, "lines": [{"say"}, ...]}]}. The caption of a line is its `say`, exactly as the assemblers burn it.
  * frames.json holds how long every line is. Both of its shapes are read: the clock's {"fps", "scenes": {id: frames},
    "sets": {name: [frames]}} and the older flat one {id: frames, "V1": [frames, ...]} that the finished films wrote. The
    clock cuts a film into scenes, so every scene boundary is a cut.
  * --short N takes script["shorts"] with "order" N and the frame list "V<N>" (flat) or sets["V<N>"] / sets["short<N>"];
    --set NAME takes script["sets"][NAME] and the frame list of the same name.
  * --srt reads the .srt the assembler wrote next to the film (times from the file; a line break is a caption row).
    Its end is where the voice stops; the caption itself stays burned in until the next scene starts.
  * --timing screen (default) judges a caption from its start to the start of the next one (the last one: its end plus
    --hold, 0.25 s, the clock's GAP): that is how long it is really on screen. --timing speech judges the .srt window
    as written; there the gap and cut checks can fail, which is why a film burned from speech windows needs them.

What is checked (severity; a flag sets the number)
  rows        more rows than --max-lines (2): warning. A line that cannot be wrapped into --width: error. The rows are
              clock.wrap() with the film's caption font (--font, else FILM_FONT_CAPTION / FILM_FONT_BOLD, else
              assets/fonts/Pretendard-Bold.ttf found above the input) at the width of the assembler: landscape 1120 px of a
              1280x720 layout at 36 px (film/rough.py); upright 707 px of 1080x1920 at 54 px (film/shorts.py). The upright
              assembler has its own breaker (up to 3 rows, commas dropped); clock.wrap is the nearest shared function.
              Without a font the rows are not measured and only the rows of an .srt are counted.
  time        on screen under --min-s (0.8): error. Over --max-s (7): warning.
  speed       spoken units a second over --max-cps (7.5): warning. A unit is one Hangul syllable (U+AC00-U+D7A3) or one
              ASCII letter or digit; spaces and punctuation are not counted, "1,249" is four units, a word the voice
              spells out longer than it is written ("1,249" -> "천이백사십구") counts as written, so the speed is a floor.
  gap         between two captions: 0 or at least --min-gap (2) frames. 1 frame is a flash, a negative gap an overlap: error.
  cut         a caption may not start or end 1 to --cut (3) frames away from a cut; exactly on it is right: error.
  zones       the caption box (and, with --overlay-spec, the overlay's tags, footnotes, counter and minimap) against
              the safe zones below. One issue per zone and kind, not per caption.

Safe zones (fractions of the frame; an ESTIMATE of YouTube's overlay, set 2026-12-18 from the film's own Shorts
assembler and the Shorts player as it looks that day, not from a YouTube document; the platform changes, so look again
when the app does and change the numbers here)
  upright 9:16  keep out of the top 15% (search, camera, title), the bottom 25% (channel, title, music, progress), 5% at
                both sides, and the button column: x from 85% of the width, y from 35% of the height down.
  landscape 16:9  keep inside a 5% title-safe margin on every side.
A zone hit is a warning, because the zones are an estimate: the Shorts already published end their captions at 76.5%
of the height, inside the estimated bottom 25%. --strict-zones makes a 9:16 hit an error.

Reading speed default: MEASURED on our own final cuts of 2026-12-18, not a published standard. The captions of the gwangju,
yongin, seocho and wangsuk films (165 captions in 4 long cuts and 8 Shorts, read from their .srt files on D:/tmp) were
on screen at a median 6.10, 90th percentile 6.62, 95th 6.90 and at most 7.11 units a second (from a caption's start to the
next one's). The warning is set just above that, at 7.5. Over the voice window alone (which stops before the next scene)
the same captions reach 7.86; the threshold is for time on screen, so use --timing screen to compare.

--overlay-spec: the compose spec of tools/overlay.py. build_layer is run on every --every (12th) frame and the pixels of
each element are tested against the zones. --out-size WxH is the picture size (default 1920x1080, upright 1080x1920).

Plain Python 3 with Pillow (to measure the rows and read the overlay layer); clock.py and overlay.py are imported from this folder.
"""
import argparse
import hashlib
import json
import os
import re
import sys
import tempfile
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

SCHEMA = "blueprint/issues@1"
ZONES_CHECKED = "2026-12-18"
FPS = 24
HOLD = 0.25   # the clock's GAP: how long the last caption stays after its line

# layouts of the assemblers (film/rough.py: captions in a 1280x720 layout scaled to the picture; film/shorts.py: 1080x1920)
LAYOUTS = {
    "landscape": {"frame": (1280, 720), "size": 36, "step": 48, "bottom": 692, "width": 1120, "pad": (18, 8, 18, 4), "block": True},
    "upright": {"frame": (1080, 1920), "size": 54, "step": 76, "bottom": 1480, "width": 707, "pad": (6, 0, 6, 8), "block": False},
}
# safe zones as fractions (left, top, right, bottom) of the frame: the parts a caption or tag must stay out of
ZONES = {
    "landscape": {"left 5% margin": (0, 0, .05, 1), "right 5% margin": (.95, 0, 1, 1),
                  "top 5% margin": (0, 0, 1, .05), "bottom 5% margin": (0, .95, 1, 1)},
    "upright": {"top 15%": (0, 0, 1, .15), "bottom 25%": (0, .75, 1, 1), "left 5% margin": (0, 0, .05, 1),
                "right 5% margin": (.95, 0, 1, 1), "button column": (.85, .35, 1, 1)},
}


class BadInput(Exception):
    pass


# ---------------------------------------------------------------- text
def units(text):
    """Spoken units: Hangul syllables and ASCII letters and digits."""
    return sum(1 for c in text if "\uac00" <= c <= "\ud7a3" or (c.isascii() and c.isalnum()))


def stamp(sec):
    return f"{int(sec // 60)}:{sec % 60:05.2f}"


# ---------------------------------------------------------------- reading the inputs
def load_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except OSError as e:
        raise BadInput(f"cannot read {path}: {e.strerror}")
    except ValueError as e:
        raise BadInput(f"{path} is not JSON: {e}")


def frame_lists(frames, name=None):
    """frames.json in either shape -> (fps, {scene id: frames}, {list name: [frames]})."""
    if not isinstance(frames, dict):
        raise BadInput("frames.json must be an object")
    if "scenes" in frames and isinstance(frames["scenes"], dict):   # the clock's
        return frames.get("fps", FPS), dict(frames["scenes"]), dict(frames.get("sets") or {})
    scenes = {k: v for k, v in frames.items() if isinstance(v, int) and not isinstance(v, bool)}
    lists = {k: v for k, v in frames.items() if isinstance(v, list)}
    return frames.get("fps", FPS), scenes, lists


def captions_from_script(script, frames, short=None, set_name=None):
    """[{index, id, text, start, end, speech_end}] in frames, from the lines and the lengths of one cut. Also its cuts."""
    fps, scenes, lists = frame_lists(frames)
    if short is not None:
        entry = next((s for s in script.get("shorts") or [] if s.get("order") == short), None)
        if entry is None:
            raise BadInput(f"script has no short with order {short}")
        lines = [x if isinstance(x, dict) else {"say": x} for x in entry.get("lines", [])]
        for key in (f"V{short}", f"short{short}"):
            if key in lists:
                counts = lists[key]
                break
        else:
            raise BadInput(f"frames.json has no list V{short} / short{short} for the short")
        ids = [f"short{short}[{i}]" for i in range(len(lines))]
    elif set_name is not None:
        raw = (script.get("sets") or {}).get(set_name)
        if raw is None:
            raise BadInput(f"script has no set {set_name!r}")
        lines = [x if isinstance(x, dict) else {"say": x} for x in raw]
        if set_name not in lists:
            raise BadInput(f"frames.json has no list {set_name!r}")
        counts, ids = lists[set_name], [f"{set_name}[{i}]" for i in range(len(lines))]
    else:
        lines = script.get("scenes") or []
        if not lines:
            raise BadInput("script has no scenes")
        ids = [s.get("id", f"scene {i}") for i, s in enumerate(lines)]
        missing = [i for i in ids if i not in scenes]
        if missing:
            raise BadInput(f"frames.json has no length for: {', '.join(map(str, missing[:6]))}")
        counts = [scenes[i] for i in ids]
    if len(counts) != len(lines):
        raise BadInput(f"{len(lines)} lines in the script but {len(counts)} lengths in frames.json")
    out, t = [], 0
    cuts = [0]
    for i, (ln, n, sid) in enumerate(zip(lines, counts, ids)):
        text = ln.get("say") or ""
        if text.strip():
            out.append({"index": len(out) + 1, "id": sid, "text": text, "start": t, "end": t + n, "speech_end": None})
        t += n
        cuts.append(t)
    return fps, out, cuts


def parse_srt(path, fps=FPS):
    """[{index, id, text, rows, start, end, speech_end}] in frames; the rows are the text lines of the entry."""
    try:
        with open(path, encoding="utf-8-sig") as f:
            body = f.read().replace("\r", "")
    except OSError as e:
        raise BadInput(f"cannot read {path}: {e.strerror}")
    out = []
    for blk in re.split(r"\n\s*\n", body.strip()):
        lines = blk.split("\n")
        k = next((i for i, x in enumerate(lines) if "-->" in x), None)
        if k is None:
            continue
        m = re.match(r"\s*(\d+):(\d+):(\d+)[,.](\d+)\s*-->\s*(\d+):(\d+):(\d+)[,.](\d+)", lines[k])
        if not m:
            raise BadInput(f"{path}: cannot read the time line {lines[k]!r}")
        g = [int(x) for x in m.groups()]
        a, b = g[0] * 3600 + g[1] * 60 + g[2] + g[3] / 1000, g[4] * 3600 + g[5] * 60 + g[6] + g[7] / 1000
        rows = [x.strip() for x in lines[k + 1:] if x.strip()]
        out.append({"index": len(out) + 1, "id": f"srt {len(out) + 1}", "text": " ".join(rows), "rows": rows if len(rows) > 1 else None,
                    "start": round(a * fps), "end": round(b * fps), "speech_end": round(b * fps)})
    if not out:
        raise BadInput(f"{path}: no captions")
    return out


def on_screen(caps, timing, fps, hold=HOLD):
    """The window a caption is really on screen: to the next caption's start (the last one: its end plus `hold`)."""
    if timing == "speech":
        return caps
    for c, nxt in zip(caps, caps[1:] + [None]):
        if nxt:
            c["end"] = nxt["start"]
        elif c["speech_end"] is not None:
            c["end"] = c["speech_end"] + round(hold * fps)
    return caps


# ---------------------------------------------------------------- the font and the rows
def find_font(explicit, start_dirs):
    for p in (explicit, os.environ.get("FILM_FONT_CAPTION"), os.environ.get("FILM_FONT_BOLD")):
        if p:
            if not os.path.exists(p):
                raise BadInput(f"font not found: {p}")
            return p
    for d in start_dirs:
        d = os.path.abspath(d)
        for _ in range(5):
            f = os.path.join(d, "assets", "fonts", "Pretendard-Bold.ttf")
            if os.path.exists(f):
                return f
            d = os.path.dirname(d)
    return None


def make_measure(font_path, size):
    from PIL import Image, ImageDraw, ImageFont
    try:
        f = ImageFont.truetype(font_path, size)
    except OSError as e:
        raise BadInput(f"cannot open font {font_path}: {e}")
    d = ImageDraw.Draw(Image.new("RGB", (8, 8)))
    return lambda row: d.textlength(row, font=f)


# ---------------------------------------------------------------- checks
def issue(check, severity, message, key_part, **data):
    key = hashlib.sha1(f"{check}|{key_part}".encode("utf-8")).hexdigest()[:12]
    return {"key": key, "check": check, "severity": severity, "message": message, "data": data}


def label(c):
    return f"caption {c['index']} ({c['id']}) '{c['text'][:28]}'"


def check_rows(caps, measure, width, max_lines, keep=()):
    """Fills c['rows'] where the caption has none, and flags too many rows and lines that cannot fit."""
    import clock
    out = []
    for c in caps:
        rows = c.get("rows")
        if rows is None and measure:
            try:
                rows = c["rows"] = clock.wrap(c["text"], measure, width, keep=tuple(keep))
            except AssertionError:
                out.append(issue("rows.too_wide", "error", f"{label(c)} cannot be wrapped into {width} px", f"{c['index']}|{c['text']}",
                                 caption=c["index"], text=c["text"], width_px=width))
                continue
        if rows is None:
            continue
        if measure:
            wide = max(measure(r) for r in rows)
            if wide > width:
                out.append(issue("rows.too_wide", "error", f"{label(c)}: a row is {wide:.0f} px, the width is {width}", f"{c['index']}|{c['text']}",
                                 caption=c["index"], text=c["text"], row_px=round(wide), width_px=width))
        if len(rows) > max_lines:
            out.append(issue("rows.count", "warning", f"{label(c)} has {len(rows)} rows, at most {max_lines}", f"{c['index']}|{c['text']}",
                             caption=c["index"], text=c["text"], rows=rows, max_lines=max_lines))
    return out


def check_time(caps, fps, min_s, max_s, max_cps):
    out = []
    for c in caps:
        sec = (c["end"] - c["start"]) / fps
        base = dict(caption=c["index"], text=c["text"], start_s=round(c["start"] / fps, 3), seconds=round(sec, 3))
        if sec < min_s:
            out.append(issue("time.short", "error", f"{label(c)} is on screen {sec:.2f} s, at least {min_s} s", f"{c['index']}|{c['text']}", min_s=min_s, **base))
        if sec > max_s:
            out.append(issue("time.long", "warning", f"{label(c)} is on screen {sec:.2f} s, at most {max_s} s", f"{c['index']}|{c['text']}", max_s=max_s, **base))
        n = units(c["text"])
        if sec > 0 and n / sec > max_cps:
            out.append(issue("speed", "warning", f"{label(c)}: {n} units in {sec:.2f} s is {n / sec:.2f} a second, over {max_cps}",
                             f"{c['index']}|{c['text']}", units=n, per_second=round(n / sec, 2), max_cps=max_cps, **base))
    return out


def check_gaps(caps, fps, min_gap):
    out = []
    for a, b in zip(caps, caps[1:]):
        gap = b["start"] - a["end"]
        if gap < 0 or 0 < gap < min_gap:
            what = "overlaps" if gap < 0 else f"leaves a {gap}-frame flash before"
            out.append(issue("gap", "error", f"{label(a)} {what} {label(b)} (gap {gap} frames, 0 or at least {min_gap})", f"{a['index']}|{a['text']}",
                             caption=a["index"], next=b["index"], gap_frames=gap, min_gap=min_gap, at_s=round(a["end"] / fps, 3)))
    return out


def check_cuts(caps, cuts, fps, near):
    out = []
    if not cuts:
        return out
    for c in caps:
        for edge, f in (("starts", c["start"]), ("ends", c["end"])):
            for cut in cuts:
                if 0 < abs(f - cut) <= near:
                    out.append(issue("cut", "error", f"{label(c)} {edge} {abs(f - cut)} frames {'after' if f > cut else 'before'} the cut at frame {cut}: on it, or more than {near} frames away",
                                     f"{c['index']}|{edge}|{c['text']}", caption=c["index"], edge=edge, frame=f, cut=cut, offset=f - cut, near=near))
    return out


def rect_hits(box, frac, size):
    """The part of box (px) inside a zone given as fractions; 0 when they only touch."""
    w, h = size
    z = (frac[0] * w, frac[1] * h, frac[2] * w, frac[3] * h)
    return max(0.0, min(box[2], z[2]) - max(box[0], z[0])) * max(0.0, min(box[3], z[3]) - max(box[1], z[1]))


def caption_box(rows, measure, lay):
    """The box a caption's rows fill in the layout's own frame: centred, the last row's bottom at lay['bottom']."""
    pl, pt, pr, pb = lay["pad"]
    w = max(measure(r) for r in rows)
    fw = lay["frame"][0]
    n = len(rows)
    top = lay["bottom"] - lay["step"] * n
    if lay["block"]:   # landscape: one box round all rows, `step` high each
        bottom = top + lay["step"] * n
    else:              # upright: each row drawn from its own top, about 1.2 x size high
        bottom = top + lay["step"] * (n - 1) + lay["size"] * 1.2
    return ((fw - w) / 2 - pl, top - pt, (fw + w) / 2 + pr, bottom + pb)


def check_caption_zones(caps, measure, lay, zones, strict=False):
    """One issue per zone: the captions whose box reaches into it."""
    hit = {}
    size = lay["frame"]
    for c in caps:
        if not c.get("rows") or not measure:
            continue
        box = caption_box(c["rows"], measure, lay)
        for name, frac in zones.items():
            if rect_hits(box, frac, size) > 0:
                hit.setdefault(name, []).append((c, box))
    out = []
    for name, lst in hit.items():
        c0, b0 = lst[0]
        sev = "error" if strict and lay["name"] == "upright" else "warning"
        out.append(issue("zone.caption", sev, f"{len(lst)} of {len(caps)} captions reach into the {name} zone (first: {label(c0)}, box {tuple(round(v) for v in b0)} in a {size[0]}x{size[1]} layout)",
                         f"caption|{name}", zone=name, count=len(lst), captions=[c["index"] for c, _ in lst][:20], layout=list(size),
                         frac=list(zones[name]), checked=ZONES_CHECKED))
    return out


def check_layer(layer, zones, element, frame, hits):
    """Marks the zones an overlay layer's opaque pixels reach into: hits[(element, zone)] = [frame, ...]."""
    w, h = layer.size
    alpha = layer.getchannel("A")
    for name, frac in zones.items():
        box = tuple(int(round(v)) for v in (frac[0] * w, frac[1] * h, frac[2] * w, frac[3] * h))
        if box[2] > box[0] and box[3] > box[1] and alpha.crop(box).getextrema()[1] > 40:
            hits.setdefault((element, name), []).append(frame)


def check_overlay(spec_path, size, zones, upright, every, allow_default_font=False, strict=False):
    import overlay
    spec_path = os.path.abspath(spec_path)
    try:
        spec = overlay._load(spec_path)
        ctx = overlay.context(spec, os.path.dirname(spec_path), allow_default_font)
    except (OSError, ValueError, KeyError) as e:
        raise BadInput(f"{spec_path}: {e}")
    except SystemExit as e:   # overlay.py refuses with SystemExit(message): no font, a system font, a claim without a basis
        raise BadInput(f"{spec_path}: {e}")
    frames = [1]
    if ctx.get("anchors"):
        frames.append(max(ctx["anchors"]["rows"]) if ctx["anchors"]["rows"] else 1)
    if ctx.get("counter"):
        frames.append(len(ctx["counter"]["rows"]))
    frames += [b for (_, b, _) in ctx["footnotes"] if b < 10 ** 8]
    last = max(frames)
    parts = {"tag": {"counter": None, "minimap": None, "footnotes": []}, "footnote": {"anchors": None, "counter": None, "minimap": None},
             "counter": {"anchors": None, "minimap": None, "footnotes": []}, "minimap": {"anchors": None, "counter": None, "footnotes": []}}
    hits = {}
    for n in range(1, last + 1, every):
        for element, off in parts.items():
            if element == "minimap" and not ctx.get("minimap"):
                continue
            sub = {**ctx, **off}
            check_layer(overlay.build_layer(size, n, sub), zones, element, n, hits)
    out = []
    for (element, name), fl in hits.items():
        out.append(issue("zone.overlay", "error" if strict and upright else "warning",
                         f"the overlay's {element} reaches into the {name} zone on {len(fl)} sampled frames (first: frame {fl[0]})",
                         f"overlay|{element}|{name}", element=element, zone=name, frames=fl[:20], sampled_every=every,
                         safe_bottom=ctx["safe_bottom"], checked=ZONES_CHECKED))
    return out


# ---------------------------------------------------------------- running and printing
def run_checks(caps, cuts, cfg, measure=None, layout=None, zones=None, keep=(), strict_zones=False):
    out = check_rows(caps, measure, cfg["width"], cfg["max_lines"], keep)
    out += check_time(caps, cfg["fps"], cfg["min_s"], cfg["max_s"], cfg["max_cps"])
    out += check_gaps(caps, cfg["fps"], cfg["min_gap"])
    out += check_cuts(caps, cuts, cfg["fps"], cfg["cut"])
    if layout and zones and measure:
        out += check_caption_zones(caps, measure, layout, zones, strict=strict_zones)
    return out


def table(issues, caps, fps):
    errors = sum(i["severity"] == "error" for i in issues)
    lines = [f"{'severity':8s} {'check':13s} message"]
    for i in sorted(issues, key=lambda x: (x["severity"] != "error", x["check"])):
        lines.append(f"{i['severity']:8s} {i['check']:13s} {i['message']}")
    cps = sorted(units(c["text"]) / ((c["end"] - c["start"]) / fps) for c in caps if c["end"] > c["start"])
    lines.append(f"{len(caps)} captions, {errors} errors, {len(issues) - errors} warnings"
                 + (f"; units a second: median {cps[len(cps) // 2]:.2f}, max {cps[-1]:.2f}" if cps else ""))
    return "\n".join(lines)


def parse_size(text):
    m = re.fullmatch(r"(\d+)x(\d+)", text or "")
    if not m:
        raise BadInput(f"a size is WIDTHxHEIGHT, not {text!r}")
    return int(m.group(1)), int(m.group(2))


def main(argv=None):
    for s in (sys.stdout, sys.stderr):
        if hasattr(s, "reconfigure"):   # a StringIO in the selftest has none
            s.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0], formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("script", nargs="?", help="script.json (the clock's)")
    ap.add_argument("--frames", help="frames.json")
    ap.add_argument("--srt", help="read the captions from this .srt instead of the script")
    ap.add_argument("--short", type=int, help="the Short with this order in script['shorts']")
    ap.add_argument("--set", dest="set_name", help="script['sets'][NAME]")
    ap.add_argument("--upright", action="store_true", help="9:16 layout and safe zones")
    ap.add_argument("--strict-zones", action="store_true", help="a 9:16 safe-zone hit is an error, not a warning")
    ap.add_argument("--timing", choices=("screen", "speech"), default="screen")
    ap.add_argument("--hold", type=float, default=HOLD, help="seconds the last caption stays after its line")
    ap.add_argument("--fps", type=float)
    ap.add_argument("--font")
    ap.add_argument("--size", type=int, help="caption font size in the layout's own frame")
    ap.add_argument("--width", type=int, help="caption width in the layout's own frame")
    ap.add_argument("--bottom", type=int, help="y of the caption's bottom in the layout's own frame")
    ap.add_argument("--keep", action="append", default=[], help="a phrase never broken over two rows (repeatable)")
    ap.add_argument("--max-lines", type=int, default=2)
    ap.add_argument("--min-s", type=float, default=0.8)
    ap.add_argument("--max-s", type=float, default=7.0)
    ap.add_argument("--max-cps", type=float, default=7.5, help="units a second; measured on our own final cuts, see the docstring")
    ap.add_argument("--min-gap", type=int, default=2, help="frames")
    ap.add_argument("--cut", type=int, default=3, help="frames a caption's edge keeps from a cut")
    ap.add_argument("--overlay-spec", help="tools/overlay.py compose spec: its tags are checked against the zones too")
    ap.add_argument("--out-size", help="WxH of the picture the overlay is drawn at")
    ap.add_argument("--every", type=int, default=12, help="check every Nth overlay frame")
    ap.add_argument("--format", choices=("table", "json"), default="table")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args(argv)
    if a.selftest:
        return selftest()
    try:
        return run(a)
    except BadInput as e:
        print(f"error: {e}", file=sys.stderr)
        return 2


def run(a):
    if not a.srt and not a.script:
        raise BadInput("give script.json (with --frames) or --srt")
    frames = load_json(a.frames) if a.frames else None
    fps = a.fps or (frame_lists(frames)[0] if frames else FPS)
    cuts = None
    if a.srt:
        caps = parse_srt(a.srt, fps)
        if frames:
            _, scenes, lists = frame_lists(frames)
            counts = list(scenes.values()) if not (a.short or a.set_name) else lists.get(a.set_name or f"V{a.short}", [])
            cuts, t = [0], 0
            for n in counts:
                t += n
                cuts.append(t)
        src_dirs = [os.path.dirname(os.path.abspath(a.srt))]
    else:
        if frames is None:
            raise BadInput("a script needs --frames")
        fps_f, caps, cuts = captions_from_script(load_json(a.script), frames, a.short, a.set_name)
        fps = a.fps or fps_f
        src_dirs = [os.path.dirname(os.path.abspath(a.script))]
    if a.timing == "speech" and not a.srt:
        raise BadInput("--timing speech needs --srt (a script only knows the scene lengths)")
    if a.srt:
        caps = on_screen(caps, a.timing, fps, a.hold)
    name = "upright" if a.upright else "landscape"
    lay = {**LAYOUTS[name], "name": name}
    for k, v in (("size", a.size), ("width", a.width), ("bottom", a.bottom)):
        if v:
            lay[k] = v
    cfg = {"fps": fps, "width": lay["width"], "max_lines": a.max_lines, "min_s": a.min_s, "max_s": a.max_s, "max_cps": a.max_cps,
           "min_gap": a.min_gap, "cut": a.cut}
    font = find_font(a.font, src_dirs)
    measure = make_measure(font, lay["size"]) if font else None
    if measure is None:
        print("note: no caption font found (--font, FILM_FONT_CAPTION, FILM_FONT_BOLD or assets/fonts/Pretendard-Bold.ttf): rows are not measured, "
              "the zone check is skipped", file=sys.stderr)
    elif a.format == "table":
        print(f"note: rows measured with {font}", file=sys.stderr)
    issues = run_checks(caps, cuts, cfg, measure, lay, ZONES[name], a.keep, a.strict_zones)
    if a.overlay_spec:
        size = parse_size(a.out_size) if a.out_size else (1080, 1920) if a.upright else (1920, 1080)
        issues += check_overlay(a.overlay_spec, size, ZONES[name], a.upright, max(1, a.every), strict=a.strict_zones)
    if a.format == "json":
        doc = {"schema": SCHEMA, "source": "caption_check", "generated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "issues": issues}
        print(json.dumps(doc, ensure_ascii=False, indent=1))
    else:
        print(table(issues, caps, fps))
    return 1 if any(i["severity"] == "error" for i in issues) else 0


# ---------------------------------------------------------------- selftest
def selftest():
    import contextlib
    import io
    fake = lambda row: 10.0 * len(row)   # 10 px a character: deterministic, no font

    assert units("가나다 abc 12!") == 8 and units("1,249세대") == 6 and units(" .,?") == 0
    assert parse_size("1920x1080") == (1920, 1080)
    try:
        parse_size("big")
        raise AssertionError("size accepted")
    except BadInput:
        pass

    def cap(i, text, a, b, **kw):
        return {"index": i, "id": f"s{i}", "text": text, "start": a, "end": b, "speech_end": None, **kw}

    cfg = {"fps": 24, "width": 200, "max_lines": 2, "min_s": 0.8, "max_s": 7.0, "max_cps": 7.5, "min_gap": 2, "cut": 3}
    # rows: a 3-row caption warns, a 2-row one does not, a word wider than the width is an error
    three = cap(1, "aaaa bbbb cccc dddd eeee ffff", 0, 240)
    two = cap(2, "aaaa bbbb cccc dddd", 240, 480)
    wide = cap(3, "x" * 30, 480, 720)
    got = {(i["check"], i["data"]["caption"]) for i in check_rows([three, two, wide], fake, 100, 2)}
    assert got == {("rows.count", 1), ("rows.too_wide", 3)}, got
    assert two["rows"] == ["aaaa bbbb", "cccc dddd"], two["rows"]
    assert check_rows([cap(1, "가나다", 0, 24, rows=["가", "나", "다"])], None, 200, 2)[0]["check"] == "rows.count"   # .srt rows, no font
    # time: under 0.8 s is an error, over 7 s a warning, 0.8 s exactly passes
    t = check_time([cap(1, "가나", 0, 18), cap(2, "가나", 18, 18 + 20), cap(3, "가나", 0, 24 * 8)], 24, 0.8, 7.0, 7.5)
    assert [(i["check"], i["severity"], i["data"]["caption"]) for i in t] == [("time.short", "error", 1), ("time.long", "warning", 3)], t
    # speed: 10 units in 1.2 s is 8.3 a second (warning); in 1.5 s is 6.7 (pass)
    assert [i["check"] for i in check_time([cap(1, "가나다라마바사아자차", 0, 29)], 24, 0.8, 7, 7.5)] == ["speed"]   # 29 frames: 1.208 s
    assert check_time([cap(1, "가나다라마바사아자차", 0, 36)], 24, 0.8, 7, 7.5) == []
    # gaps: 0 and 6 frames pass; 1 frame and an overlap are errors
    g = check_gaps([cap(1, "a", 0, 48), cap(2, "b", 48, 100), cap(3, "c", 106, 150), cap(4, "d", 151, 200), cap(5, "e", 190, 240)], 24, 2)
    assert [(i["data"]["caption"], i["data"]["gap_frames"]) for i in g] == [(3, 1), (4, -10)], g
    # cuts: exactly on a cut passes; 1 to 3 frames from one is an error; 4 passes
    c = check_cuts([cap(1, "a", 0, 100), cap(2, "b", 100, 197), cap(3, "c", 203, 300)], [0, 100, 200, 300], 24, 3)
    assert [(i["data"]["caption"], i["data"]["edge"], i["data"]["offset"]) for i in c] == [(2, "ends", -3), (3, "starts", 3)], c
    assert check_cuts([cap(1, "a", 0, 96)], [0, 100], 24, 3) == []
    # the timing: a caption stays until the next one starts, the last one 0.25 s after its voice
    s = on_screen([cap(1, "a", 0, 100, speech_end=100), cap(2, "b", 120, 200, speech_end=200)], "screen", 24)
    assert (s[0]["end"], s[1]["end"]) == (120, 206), s
    assert on_screen([cap(1, "a", 0, 100, speech_end=100)], "speech", 24)[0]["end"] == 100
    # zones: an upright caption low in the frame is in the bottom 25%, one higher is not; a long one reaches the side margin
    up = {**LAYOUTS["upright"], "name": "upright"}
    low = cap(1, "x", 0, 24, rows=["가나다 라마바"])
    z = check_caption_zones([low], fake, up, ZONES["upright"])
    assert {i["data"]["zone"] for i in z} == {"bottom 25%"} and all(i["severity"] == "warning" for i in z), z
    assert all(i["severity"] == "error" for i in check_caption_zones([low], fake, up, ZONES["upright"], strict=True))
    up2 = {**up, "bottom": 1300}
    assert check_caption_zones([low], fake, up2, ZONES["upright"]) == []
    assert {i["data"]["zone"] for i in check_caption_zones([cap(1, "x", 0, 24, rows=["가" * 100])], fake, up2, ZONES["upright"])} >= {"left 5% margin", "right 5% margin"}
    land = {**LAYOUTS["landscape"], "name": "landscape"}
    zl = check_caption_zones([cap(1, "x", 0, 24, rows=["가나다 라마바"])], fake, land, ZONES["landscape"])
    assert [(i["data"]["zone"], i["severity"]) for i in zl] == [("bottom 5% margin", "warning")], zl   # film/rough.py's band ends at 96.7%
    # overlay pixels: an opaque box in the right column of an upright layer is found, a free one is not
    from PIL import Image, ImageDraw
    layer = Image.new("RGBA", (1080, 1920), (0, 0, 0, 0))
    ImageDraw.Draw(layer).rectangle([920, 1000, 1000, 1040], fill=(255, 255, 255, 255))
    hits = {}
    check_layer(layer, ZONES["upright"], "tag", 7, hits)
    assert set(hits) == {("tag", "button column")} and hits[("tag", "button column")] == [7], hits
    # the overlay: a footnote sits at the right above 80% of an upright frame, inside the button column and the bottom 25%
    with tempfile.TemporaryDirectory() as tmp:
        spec = os.path.join(tmp, "spec.json")
        with open(spec, "w", encoding="utf-8") as f:
            json.dump({"footnotes": [{"text": "note about 5 min", "frames": [1, 24]}]}, f)
        found = {(i["data"]["element"], i["data"]["zone"]) for i in check_overlay(spec, (540, 960), ZONES["upright"], True, 12, True)}
        assert ("footnote", "button column") in found and ("footnote", "bottom 25%") in found and not any(e == "tag" for e, _ in found), found
        with open(spec, "w", encoding="utf-8") as f:
            json.dump({"upright": True, "footnotes": [{"text": "note", "frames": [1, 24]}]}, f)
        try:
            check_overlay(spec, (540, 960), ZONES["upright"], True, 12)   # no font given: overlay.py refuses
            raise AssertionError("no font accepted")
        except BadInput:
            pass
    # inputs in both shapes of frames.json
    script = {"scenes": [{"id": "s01", "say": "하나"}, {"id": "s02", "say": ""}, {"id": "s03", "say": "셋"}],
              "shorts": [{"order": 1, "lines": [{"say": "가"}, {"say": "나"}]}]}
    for fr in ({"fps": 24, "scenes": {"s01": 48, "s02": 24, "s03": 72}, "sets": {"V1": [30, 40]}}, {"s01": 48, "s02": 24, "s03": 72, "V1": [30, 40], "wide": {}}):
        _, caps, cuts = captions_from_script(script, fr)
        assert [(c["id"], c["start"], c["end"]) for c in caps] == [("s01", 0, 48), ("s03", 72, 144)] and cuts == [0, 48, 72, 144], (caps, cuts)
        assert check_gaps(caps, 24, 2) == [] and check_gaps([caps[0], cap(2, "x", 49, 60)], 24, 2)
        _, caps, cuts = captions_from_script(script, fr, short=1)
        assert [(c["start"], c["end"]) for c in caps] == [(0, 30), (30, 70)], caps
    for bad in (dict(short=2), dict(set_name="nope")):
        try:
            captions_from_script(script, {"s01": 1, "s02": 1, "s03": 1}, **bad)
            raise AssertionError("bad selection accepted")
        except BadInput:
            pass
    # keys are stable and differ between checks
    k1 = issue("gap", "error", "m", "1|a")["key"]
    assert k1 == hashlib.sha1(b"gap|1|a").hexdigest()[:12] and k1 != issue("cut", "error", "m", "1|a")["key"]
    # the files: an .srt, a script with a frame file, bad input, and the exit codes
    with tempfile.TemporaryDirectory() as tmp:
        srt = os.path.join(tmp, "a.srt")
        with open(srt, "w", encoding="utf-8") as f:
            f.write("1\n00:00:00,000 --> 00:00:03,000\n가나다라마바사 아자차\n\n2\n00:00:03,250 --> 00:00:03,500\n짧다\n")
        caps = on_screen(parse_srt(srt), "screen", 24)
        assert [(c["start"], c["end"]) for c in caps] == [(0, 78), (78, 84 + 6)], caps
        sp = os.path.join(tmp, "script.json")
        fp = os.path.join(tmp, "frames.json")
        with open(sp, "w", encoding="utf-8") as f:
            json.dump({"scenes": [{"id": "s01", "say": "가나다라마바 사아자차"}, {"id": "s02", "say": "카타파하"}]}, f, ensure_ascii=False)
        with open(fp, "w", encoding="utf-8") as f:
            json.dump({"fps": 24, "scenes": {"s01": 72, "s02": 10}}, f)
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = main([sp, "--frames", fp, "--format", "json"])
        doc = json.loads(out.getvalue())
        assert code == 1 and doc["schema"] == SCHEMA and doc["source"] == "caption_check" and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", doc["generated"]), doc
        assert [i["check"] for i in doc["issues"] if i["severity"] == "error"] == ["time.short"] and all(len(i["key"]) == 12 for i in doc["issues"]), doc["issues"]
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            assert main([os.path.join(tmp, "missing.json"), "--frames", fp]) == 2
            assert main([]) == 2
            assert main([sp]) == 2
        assert err.getvalue().count("error: ") == 3 and "Traceback" not in err.getvalue(), err.getvalue()
    print("caption_check selftest ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
