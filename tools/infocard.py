"""Information cards drawn in 2D from facts.json: the unit-type table, the developer and builder line, the section band
and the recap card. Facts only: every number on a card comes from facts.json (tools/clock.py facts checks the file),
and words that sell instead of inform are refused.

    uv run --no-project --with pillow python -X utf8 tools/infocard.py check cards.json
    uv run --no-project --with pillow python -X utf8 tools/infocard.py render cards.json types --out D:/film/out/info \\
        (--frames N | --frames-json frames.json --scene s05) [--step 3] [--res 480x270] [--page 2] [--over frames/%04d.png]
    uv run --no-project --with pillow python -I tools/infocard.py --selftest

cards.json (paths relative to it):
    {"facts": "facts.json", "fonts": {"regular": "assets/fonts/X-Medium.ttf", "bold": "assets/fonts/X-Bold.ttf"},
     "cards": {
       "types":   {"kind": "types", "title": "타입별 공급", "note": "1단지 입주자 모집공고 기준",
                   "footnote": "※ 최고 분양가는 타입별 최고 층·동 금액"},
       "recap":   {"kind": "recap", "title": "한눈에 보기",
                   "rows": [{"text": "10개 동 1,249세대", "facts": ["buildings", "households"]}, ...]},
       "parties": {"kind": "parties"},                         # 시행 ○○ · 시공 ○○ (items developer, builder)
       "band_2":  {"kind": "band", "num": 2, "text": "교통"}}}  # the section band, top left

A `types` card with more than six types becomes pages of at most six (7 -> 4 + 3); `render ... --page k` draws page k
and `check` lists the pages. Full cards (types, recap) are drawn on a paper ground with two soft lights drifting
across it, rows coming in one after another and a slow push-in, so no stretch of the card is a still picture
(tools/stillness.py, apartment-complex.md section 4). `band` and `parties` are drawn over existing frames (`--over`)
or as transparent PNGs. Frames go to {out}/{card}[_p{k}]/f_%04d.png, frame n showing film frame 1 + (n - 1) * step.
"""
import json
import math
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import overlay  # noqa: E402  (fonts, colours; stdlib at import)

PAPER, INK, GREY, LINE = (238, 240, 243), (14, 24, 44), (98, 108, 124), (206, 211, 219)
ACCENT = (0, 98, 160)
MAX_ROWS = 6
SELLING = ("프리미엄", "premium", "탁월", "명품", "최고급", "최상급", "최상의", "1위", "랜드마크", "로또", "대박", "완벽",
           "압도적", "특급", "황금", "명당", "자부심", "품격", "하이엔드", "독보적", "유일무이", "안전마진", "시세차익")


# ------------------------------------------------------------------------------------------------ numbers, the Korean way
def won(v):
    """882000000 -> '8억 8,200만 원'; 44000000 -> '4,400만 원'."""
    v = int(round(v))
    eok, man = divmod(v // 10000, 10000)
    parts = ([f"{eok}억"] if eok else []) + ([f"{man:,}만"] if man else [])
    return " ".join(parts or ["0"]) + " 원"


def area(v):
    return f"{v:.2f}㎡".replace(".00㎡", "㎡")


def number_tokens(text):
    return {t.replace(",", "") for t in re.findall(r"\d[\d,]*(?:\.\d+)?", str(text))}


def fact_tokens(value):
    """Every way a fact's numbers may be written on a card (as said, with 억/만 split, dates split)."""
    out = set()
    vals = value if isinstance(value, (list, tuple)) else [value]
    for v in vals:
        if isinstance(v, dict):
            for x in v.values():
                out |= fact_tokens(x)
            continue
        out |= number_tokens(v)
        out |= {re.sub(r"\.0+$", "", t) for t in number_tokens(v)}
        if isinstance(v, (int, float)) and v >= 10000:
            out |= number_tokens(won(v))
        if isinstance(v, str):
            out |= {t.lstrip("0") or "0" for t in re.findall(r"\d+", v)}
    return out


def selling_words(text):
    low = text.lower()
    return [w for w in SELLING if w.lower() in low]


# ------------------------------------------------------------------------------------------------ data
def load(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def pages(types, size=MAX_ROWS):
    """Split a long table evenly: 7 -> 4 + 3, 13 -> 5 + 4 + 4."""
    n = len(types)
    k = max(1, math.ceil(n / size))
    base, extra = divmod(n, k)
    out, i = [], 0
    for p in range(k):
        m = base + (1 if p < extra else 0)
        out.append(types[i:i + m])
        i += m
    return out


def type_row(t):
    price = won(t["price_max"]) if t.get("price_max") else (t.get("price_note") or "미정")
    contract = ""
    if t.get("contract_pct") is not None:
        contract = f"{t['contract_pct']:g}%"
        if t.get("price_max"):
            contract += f" ({won(t['price_max'] * t['contract_pct'] / 100).replace(' 원', '')})"
    return [t["type"], area(t["area_m2"]), f"{t['units']:,}세대", price, contract]


def check(cards, facts):
    """What keeps a card from being drawn: missing facts, numbers that are not in the facts it names, selling words."""
    items = facts.get("items", {})
    issues = []
    for name, c in cards.get("cards", {}).items():
        texts = [c.get("title", ""), c.get("note", ""), c.get("footnote", ""), c.get("text", "")]
        if c["kind"] == "types":
            if not facts.get("types"):
                issues.append(f"{name}: facts.json has no types")
            for t in facts.get("types", []):
                for f in ("type", "area_m2", "units"):
                    if t.get(f) in (None, ""):
                        issues.append(f"{name}: type {t.get('type', '?')} has no {f}")
        elif c["kind"] == "recap":
            if not 3 <= len(c.get("rows", [])) <= 6:
                issues.append(f"{name}: a recap has 3-6 rows")
            for r in c.get("rows", []):
                texts.append(r["text"])
                refs = r.get("facts", [])
                if not refs:
                    issues.append(f"{name}: row {r['text']!r} names no facts")
                known = set()
                for k in refs:
                    if k in items and "skip" not in items[k]:
                        known |= fact_tokens(items[k]["value"])
                    elif any(t.get("type") == k for t in facts.get("types", [])):
                        t = next(t for t in facts["types"] if t.get("type") == k)
                        known |= fact_tokens([v for f, v in t.items() if f not in ("source", "find")])
                    else:
                        issues.append(f"{name}: row {r['text']!r}: fact {k!r} is not in facts.json (or is skipped)")
                stray = number_tokens(r["text"]) - known
                if stray and refs:
                    issues.append(f"{name}: row {r['text']!r}: {sorted(stray)} not in its facts {refs}")
        elif c["kind"] == "parties":
            for k in ("developer", "builder"):
                if k not in items or "skip" in items[k]:
                    issues.append(f"{name}: facts item {k} missing")
        elif c["kind"] == "band":
            if not c.get("text"):
                issues.append(f"{name}: band text")
        else:
            issues.append(f"{name}: unknown kind {c['kind']!r}")
        for t in texts:
            if selling_words(t):
                issues.append(f"{name}: selling words {selling_words(t)} in {t!r} (facts only)")
    return issues


# ------------------------------------------------------------------------------------------------ drawing
def ease(x):
    x = min(1.0, max(0.0, x))
    return x * x * (3 - 2 * x)


class Ground:
    """Paper with two soft lights drifting across it: enough change between frames for the stillness check."""

    def __init__(self, size):
        from PIL import Image
        self.size = size
        w, h = size
        g = Image.radial_gradient("L").resize((int(h * 1.6), int(h * 1.6)))
        self.blob = g.point(lambda v: int(255 - v))                  # bright centre
        self.paper = Image.new("RGB", size, PAPER)

    def at(self, t):
        """The ground at t seconds: the lights placed to the sub-pixel (an affine shift, not a rounded paste, so they
        move on every frame) and a light grain seeded by the frame, +-2 levels, as tools/finish.py adds to a film."""
        import random

        from PIL import Image, ImageChops
        w, h = self.size
        img = self.paper.copy()
        for k, (sx, sy, ph, col) in enumerate(((0.21, 0.13, 0.0, (255, 255, 255)), (0.17, 0.23, 2.1, (214, 224, 238)))):
            cx = w * (0.3 + 0.45 * k + 0.12 * math.sin(t * sx * 2 * math.pi / 3 + ph))
            cy = h * (0.35 + 0.3 * k + 0.12 * math.cos(t * sy * 2 * math.pi / 3 + ph))
            ox, oy = cx - self.blob.width / 2, cy - self.blob.height / 2
            mask = self.blob.point(lambda v: v * 0.55).transform(
                (w, h), Image.AFFINE, (1, 0, -ox, 0, 1, -oy), resample=Image.BILINEAR)
            img.paste(Image.new("RGB", (w, h), col), (0, 0), mask)
        rnd = random.Random(int(round(t * 1000)))
        grain = Image.frombytes("L", (w, h), rnd.randbytes(w * h)).point(lambda v: v * 5 // 256)
        return ImageChops.add(img, Image.merge("RGB", (grain, grain, grain)), 1.0, -2)


def _push(img, t, total):
    """The slow push-in of a full card (1.0 -> 1.03 over the card)."""
    from PIL import Image
    s = 1.0 + 0.03 * ease(t / max(total, 1e-6))
    if s <= 1.0005:
        return img
    w, h = img.size
    big = img.resize((round(w * s), round(h * s)), Image.BICUBIC)
    x, y = (big.width - w) // 2, (big.height - h) // 2
    return big.crop((x, y, x + w, y + h))


def draw_types(size, t, total, rows, card, fonts, ground):
    from PIL import Image, ImageDraw
    w, h = size
    img = ground.at(t).convert("RGBA")
    lay = Image.new("RGBA", size, (0, 0, 0, 0))
    d = ImageDraw.Draw(lay)
    mx = w * 0.08
    ft, fn, fh_, fr = fonts.get(h * 0.06, True), fonts.get(h * 0.026), fonts.get(h * 0.028), fonts.get(h * 0.042, True)
    a0 = ease(t / 0.4)
    d.text((mx, h * 0.10), card.get("title", "타입별 공급"), font=ft, fill=(*INK, int(255 * a0)))
    if card.get("note"):
        d.text((mx, h * 0.10 + ft.size * 1.3), card["note"], font=fn, fill=(*GREY, int(255 * a0)))
    cols = [0.0, 0.17, 0.37, 0.56, 0.82]                                   # share of the table width
    heads = ["타입", "전용면적", "세대수", "최고 분양가", "계약금"]
    tw = w - 2 * mx
    top = h * 0.32
    rh = min(h * 0.095, (h * 0.80 - top) / max(1, len(rows)))
    for c, label in zip(cols, heads):
        d.text((mx + c * tw, top - fh_.size * 1.6), label, font=fh_, fill=(*GREY, int(255 * a0)))
    d.line((mx, top - fh_.size * 0.3, w - mx, top - fh_.size * 0.3), fill=(*INK, int(255 * a0)), width=max(1, h // 360))
    for i, r in enumerate(rows):
        a = ease((t - 0.35 - 0.22 * i) / 0.4)
        if a <= 0:
            continue
        y = top + i * rh + (1 - a) * h * 0.02
        if i % 2 == 0:
            d.rectangle((mx, y, w - mx, y + rh), fill=(255, 255, 255, int(150 * a)))
        for c, val in zip(cols, r):
            bold = c == 0.0
            f = fr if bold else fonts.get(h * 0.036)
            d.text((mx + c * tw + h * 0.01, y + rh / 2), val, font=f, fill=(*(ACCENT if bold else INK), int(255 * a)),
                   anchor="lm")
        d.line((mx, y + rh, w - mx, y + rh), fill=(*LINE, int(255 * a)), width=1)
    if card.get("footnote"):
        d.text((mx, h * 0.86), card["footnote"], font=fonts.get(h * 0.022), fill=(*GREY, int(255 * a0)))
    img.alpha_composite(lay)
    return _push(img.convert("RGB"), t, total)


def draw_recap(size, t, total, card, fonts, ground):
    from PIL import Image, ImageDraw
    w, h = size
    img = ground.at(t).convert("RGBA")
    lay = Image.new("RGBA", size, (0, 0, 0, 0))
    d = ImageDraw.Draw(lay)
    mx = w * 0.12
    ft, fr = fonts.get(h * 0.06, True), fonts.get(h * 0.046, True)
    a0 = ease(t / 0.4)
    d.text((mx, h * 0.12), card.get("title", "한눈에 보기"), font=ft, fill=(*INK, int(255 * a0)))
    rows = card["rows"]
    top, rh = h * 0.30, min(h * 0.11, h * 0.55 / len(rows))
    for i, r in enumerate(rows):
        a = ease((t - 0.35 - 0.3 * i) / 0.4)
        if a <= 0:
            continue
        y = top + i * rh
        x = mx + (1 - a) * h * 0.03
        d.rounded_rectangle((x, y + rh * 0.3, x + h * 0.012, y + rh * 0.7), radius=h * 0.006, fill=(*ACCENT, int(255 * a)))
        d.text((x + h * 0.035, y + rh / 2), r["text"], font=fr, fill=(*INK, int(255 * a)), anchor="lm")
    img.alpha_composite(lay)
    return _push(img.convert("RGB"), t, total)


def draw_band(base, t, card, fonts, items=None):
    """Top-left section band (number pill + section name), or the parties line (시행 · 시공) bottom-left above the
    captions; eased in over 0.4 s. base: RGBA frame or transparent layer."""
    from PIL import Image, ImageDraw
    w, h = base.size
    a = ease(t / 0.4)
    layer = Image.new("RGBA", base.size, (0, 0, 0, 0))   # drawn apart and composited: alpha must blend, not replace
    d = ImageDraw.Draw(layer)
    if card["kind"] == "band":
        f, fb = fonts.get(h * 0.034, True), fonts.get(h * 0.03, True)
        num = f"{card.get('num', 0):02d}" if card.get("num") is not None else ""
        x, y = h * 0.04 - (1 - a) * h * 0.03, h * 0.045
        pw = (d.textlength(num, font=fb) + h * 0.03) if num else 0
        tw = d.textlength(card["text"], font=f)
        d.rounded_rectangle((x, y, x + pw + tw + h * 0.05, y + h * 0.065), radius=h * 0.012, fill=(*INK, int(215 * a)))
        if num:
            d.rounded_rectangle((x + h * 0.012, y + h * 0.012, x + h * 0.012 + pw, y + h * 0.053), radius=h * 0.008,
                                fill=(*ACCENT, int(255 * a)))
            d.text((x + h * 0.012 + pw / 2, y + h * 0.0325), num, font=fb, fill=(255, 255, 255, int(255 * a)), anchor="mm")
        d.text((x + pw + h * 0.03, y + h * 0.0325), card["text"], font=f, fill=(255, 255, 255, int(255 * a)), anchor="lm")
    else:
        text = f"시행 {items['developer']['value']} · 시공 {items['builder']['value']}"
        f = fonts.get(h * 0.026)
        x, y = h * 0.04, h * 0.76
        tw = d.textlength(text, font=f)
        d.rounded_rectangle((x, y, x + tw + h * 0.04, y + f.size + h * 0.025), radius=h * 0.01, fill=(*INK, int(200 * a)))
        d.text((x + h * 0.02, y + h * 0.0125), text, font=f, fill=(255, 255, 255, int(255 * a)))
    base.alpha_composite(layer)
    return base


# ------------------------------------------------------------------------------------------------ render
def frame_count(args):
    if args.frames:
        return args.frames
    fj = load(args.frames_json)
    if args.scene not in fj.get("scenes", {}):
        raise SystemExit(f"scene {args.scene!r} not in {args.frames_json}")
    return fj["scenes"][args.scene]


def render(cards_path, name, out, frames, step=1, res=(1920, 1080), page=1, over=None, fps=24, only=None, fonts=None):
    from PIL import Image
    base = os.path.dirname(os.path.abspath(cards_path))
    rel = lambda p: p if os.path.isabs(p) else os.path.join(base, p)
    cards = load(cards_path)
    facts = load(rel(cards["facts"]))
    issues = check({"cards": {name: cards["cards"][name]}}, facts)
    if issues:
        raise SystemExit("card refused:\n - " + "\n - ".join(issues))
    card = cards["cards"][name]
    fonts = fonts or overlay.Fonts(*(rel(cards["fonts"][k]) if cards.get("fonts", {}).get(k) else None
                                    for k in ("regular", "bold")))
    kind = card["kind"]
    folder = name
    rows = None
    if kind == "types":
        pg = pages(facts["types"])
        if not 1 <= page <= len(pg):
            raise SystemExit(f"{name} has {len(pg)} page(s)")
        rows = [type_row(t) for t in pg[page - 1]]
        folder = name if len(pg) == 1 else f"{name}_p{page}"
    os.makedirs(os.path.join(out, folder), exist_ok=True)
    total = (frames + step - 1) // step
    ground = Ground(res) if kind in ("types", "recap") else None
    written = []
    for n in range(1, total + 1):
        if only and n not in only:
            continue
        t = (n - 1) * step / fps
        if kind == "types":
            img = draw_types(res, t, frames / fps, rows, card, fonts, ground)
        elif kind == "recap":
            img = draw_recap(res, t, frames / fps, card, fonts, ground)
        else:
            src = (over % n) if over else None
            img = Image.open(src).convert("RGBA") if src else Image.new("RGBA", res, (0, 0, 0, 0))
            img = draw_band(img, t, card, fonts, facts.get("items"))
            if over:
                img = img.convert("RGB")
        path = os.path.join(out, folder, f"f_{n:04d}.png")
        img.save(path)
        written.append(path)
    print(f"infocard {name}{'' if folder == name else ' page %d' % page}: {len(written)} frames -> {os.path.join(out, folder)}")
    return written


def selftest():
    import tempfile

    from PIL import Image, ImageChops, ImageStat
    assert won(882000000) == "8억 8,200만 원" and won(44000000) == "4,400만 원" and won(500000000) == "5억 원"
    assert area(84.98) == "84.98㎡" and area(59.0) == "59㎡"
    assert [len(p) for p in pages(list(range(7)))] == [4, 3] and [len(p) for p in pages(list(range(13)))] == [5, 4, 4]
    assert [len(p) for p in pages(list(range(6)))] == [6]
    assert type_row({"type": "84A", "area_m2": 84.98, "units": 423, "price_max": 882000000, "contract_pct": 5}) == \
        ["84A", "84.98㎡", "423세대", "8억 8,200만 원", "5% (4,410만)"]
    assert type_row({"type": "84B", "area_m2": 84.9, "units": 10, "price_note": "미정"})[3] == "미정"
    assert {"882000000", "8", "8200"} <= fact_tokens(882000000) and {"2030", "10"} <= fact_tokens("2030-10")
    assert set(selling_words("탁월한 PREMIUM 입지")) == {"premium", "탁월"} and selling_words("최고 26층") == []
    facts = {"items": {"households": {"value": 1249, "source": "a"}, "buildings": {"value": 10, "source": "a"},
                       "move_in": {"value": "2030-10", "source": "a"}, "developer": {"value": "가나개발", "source": "a"},
                       "builder": {"value": "다라건설", "source": "a"}},
             "types": [{"type": f"T{i}", "area_m2": 59 + i, "units": 100 + i, "price_max": 400000000 + i * 10 ** 7,
                        "contract_pct": 10, "source": "a"} for i in range(7)]}
    good = {"cards": {"r": {"kind": "recap", "title": "한눈에 보기", "rows": [
        {"text": "10개 동 1,249세대", "facts": ["buildings", "households"]},
        {"text": "입주 예정 2030년 10월", "facts": ["move_in"]},
        {"text": "T0 최고 4억 원", "facts": ["T0"]}]}}}
    assert check(good, facts) == [], check(good, facts)
    bad = {"cards": {"r": {"kind": "recap", "title": "탁월한 입지", "rows": [
        {"text": "10개 동 1,250세대", "facts": ["buildings", "households"]}, {"text": "역세권", "facts": []},
        {"text": "x", "facts": ["school"]}]}, "p": {"kind": "parties"}}}
    got = check(bad, {"items": {}, "types": []})
    assert any("1250" in i for i in got) and any("names no facts" in i for i in got) and any("school" in i for i in got)
    assert any("selling words" in i for i in got) and any("developer missing" in i for i in got), got
    with tempfile.TemporaryDirectory() as tmp:
        cards = {"facts": "facts.json", "cards": {
            "types": {"kind": "types", "title": "Types", "note": "notice", "footnote": "max price per type"},
            "recap": good["cards"]["r"], "band": {"kind": "band", "num": 2, "text": "Transit"}, "parties": {"kind": "parties"}}}
        json.dump(facts, open(os.path.join(tmp, "facts.json"), "w", encoding="utf-8"), ensure_ascii=False)
        cp = os.path.join(tmp, "cards.json")
        json.dump(cards, open(cp, "w", encoding="utf-8"), ensure_ascii=False)
        env = os.environ.get("FILM_FONT_BOLD") or os.environ.get("FILM_FONT_CAPTION")
        fonts = overlay.Fonts() if env else overlay.Fonts(allow_default=True)   # Pillow's own font: no Korean glyphs
        if True:
            res = (480, 270)
            p1 = render(cp, "types", tmp, 72, res=res, page=1, fonts=fonts)
            p2 = render(cp, "types", tmp, 24, res=res, page=2, step=3, fonts=fonts)
            assert len(p1) == 72 and len(p2) == 8 and os.path.basename(os.path.dirname(p1[0])) == "types_p1"
            imgs = [Image.open(p).convert("L") for p in p1]
            band = lambda im: im.crop((0, int(res[1] * 0.13), res[0], int(res[1] * 0.81)))
            diffs = [ImageStat.Stat(ImageChops.difference(band(a), band(b))).mean[0] for a, b in zip(imgs, imgs[1:])]
            still = sum(d < 0.12 for d in diffs) / len(diffs)
            assert still < 0.05, (still, min(diffs))            # the drifting ground keeps the card alive
            assert ImageStat.Stat(imgs[-1]).stddev[0] > ImageStat.Stat(imgs[0]).stddev[0]   # rows came in
            r = render(cp, "recap", tmp, 48, res=res, fonts=fonts)
            assert len(r) == 48
            frames_dir = os.path.join(tmp, "src")
            os.makedirs(frames_dir)
            for n in (1, 2, 3):
                Image.new("RGB", res, (90, 120, 90)).save(os.path.join(frames_dir, f"{n:04d}.png"))
            b = render(cp, "band", tmp, 3, res=res, over=os.path.join(frames_dir, "%04d.png"), fonts=fonts)
            assert Image.open(b[0]).convert("RGB").getpixel((int(270 * 0.06), int(270 * 0.075))) == (90, 120, 90)
            last = Image.open(b[-1]).convert("RGB")
            assert last.getpixel((int(270 * 0.06), int(270 * 0.075))) != (90, 120, 90)  # the band is on the frame
            pt = render(cp, "parties", tmp, 12, res=res, fonts=fonts)
            assert Image.open(pt[-1]).mode == "RGBA" and Image.open(pt[-1]).getbbox() is not None
            print(f"infocard selftest ok (stillness of the table card {still:.2%}, mean frame difference "
                  f"{sum(diffs) / len(diffs):.2f})")


def main(argv):
    import argparse
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd")
    c = sub.add_parser("check")
    c.add_argument("cards")
    r = sub.add_parser("render")
    r.add_argument("cards")
    r.add_argument("name")
    r.add_argument("--out", required=True)
    g = r.add_mutually_exclusive_group(required=True)
    g.add_argument("--frames", type=int)
    g.add_argument("--frames-json")
    r.add_argument("--scene")
    r.add_argument("--step", type=int, default=1)
    r.add_argument("--res", default="1920x1080")
    r.add_argument("--page", type=int, default=1)
    r.add_argument("--over", help="frames to draw a band on, e.g. D:/film/out/orbit/f_%%04d.png")
    r.add_argument("--fps", type=int, default=24)
    r.add_argument("--only", help="comma-separated frame numbers")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args(argv)
    if a.selftest:
        return selftest()
    if a.cmd == "check":
        cards = load(a.cards)
        facts = load(os.path.join(os.path.dirname(os.path.abspath(a.cards)), cards["facts"]))
        issues = check(cards, facts)
        for name, card in cards["cards"].items():
            if card["kind"] == "types" and facts.get("types"):
                print(f"{name}: {len(facts['types'])} types on {len(pages(facts['types']))} page(s): "
                      + " | ".join(", ".join(t["type"] for t in p) for p in pages(facts["types"])))
        for i in issues:
            print(" -", i)
        print("cards: ok" if not issues else f"cards: {len(issues)} to fix")
        sys.exit(1 if issues else 0)
    if a.cmd == "render":
        if a.frames_json and not a.scene:
            ap.error("--frames-json needs --scene")
        res = tuple(map(int, a.res.lower().split("x")))
        render(a.cards, a.name, a.out, frame_count(a), a.step, res, a.page, a.over, a.fps,
               {int(x) for x in a.only.split(",")} if a.only else None)
    else:
        ap.error("give a command or --selftest")


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    main(sys.argv[1:])
