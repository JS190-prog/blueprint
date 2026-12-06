"""The location map of a presale film in 2D, from OpenStreetMap: rail lines in their own colours, stations, schools and
parks, water and the big roads, the complex, a walking route that draws itself, and a circular zoom inset on the
complex, frame by frame over a slow push-in. Planned lines are dashed and carry a footnote (planned, target year, who
announced it); the OSM attribution is on every frame. Names are 2D, in the film's fonts: nothing here is 3D.

    python -I tools/locmap.py fetch map.json [--offline] [--refresh] [--overpass-url URL]   # one Overpass request, cached
    uv run --no-project --with pillow python -X utf8 tools/locmap.py render map.json --out D:/film/out \\
        (--frames N | --frames-json frames.json --scene s15) [--step 3] [--res 480x270] [--only 1,60]
    uv run --no-project --with pillow python -I tools/locmap.py --selftest      # a fixture; no network

map.json (paths relative to it):
    {"name": "gwangju", "center": {"lat": 37.40, "lon": 127.25}, "radius_m": 2500,
     "complex": {"name": "단지", "polygon": [[lat, lon], ...]} | {"name": "단지", "lat": .., "lon": .., "radius_m": 90},
     "stations": ["경기광주역", ...],                      # labelled stations (default: every station in view)
     "schools": ["광주푸른초등학교"], "parks": true,           # labelled schools; parks drawn without names
     "planned": [{"name": "수서광주선", "colour": "#888888", "waypoints": [[lat, lon], ...],
                  "target_year": 2031, "by": "국토교통부"}],
     "route": "route/route.json",                        # tools/route.py output: the walk line drawn in red
     "draw": [0.25, 0.75],                               # share of the shot over which the route draws
     "inset": {"radius_m": 350},                         # the circle: 350 m round the complex, enlarged (omit for none)
     "fonts": {"regular": "assets/fonts/X-Medium.ttf", "bold": "assets/fonts/X-Bold.ttf"},
     "cache": "cache", "safe_bottom": 0.2}

Data: one Overpass request per `fetch` (route.py's `fetch`: cached under `cache`, never sent twice, its User-Agent),
in route.py's tangent-plane projection (`Frame`). Line colours: the relation's own `colour` tag when OSM has one, else
LINE_COLOURS by line name (the colours the operators' maps use, as commonly published; check a new line against the
operator's current map), else grey. Attribution: route.OSM_ATTRIBUTION, on screen and in the description.
"""
import json
import math
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import overlay  # noqa: E402
import route as R  # noqa: E402  (projection, the cached fetch, the attribution; route.py is not changed here)

LINE_COLOURS = {
    "1호선": "#0052A4", "2호선": "#00A84D", "3호선": "#EF7C1C", "4호선": "#00A5DE", "5호선": "#996CAC",
    "6호선": "#CD7C2F", "7호선": "#747F00", "8호선": "#E6186C", "9호선": "#BDB092", "경의중앙선": "#77C4A3",
    "경춘선": "#0C8E72", "수인분당선": "#FABE00", "신분당선": "#D4003B", "공항철도": "#0090D2", "경강선": "#0054A6",
    "서해선": "#8FC31F", "우이신설선": "#B0CE18", "신림선": "#6789CA", "김포골드라인": "#A17800",
    "의정부경전철": "#FDA600", "에버라인": "#509F22", "인천1호선": "#7CA8D5", "인천2호선": "#ED8B00", "GTX-A": "#9A6292",
}
BG, WATER, PARK, ROAD, ROAD_EDGE = (231, 233, 237), (178, 205, 226), (205, 226, 196), (255, 255, 255), (184, 190, 200)
INK, GREY, RED = (14, 24, 44), (120, 126, 136), (226, 38, 38)
PLANNED_GREY = (130, 136, 146)


# ------------------------------------------------------------------------------------------------ data
def query(south, west, north, east):
    b = f"({south:.6f},{west:.6f},{north:.6f},{east:.6f})"
    return (f"[out:json][timeout:120];("
            f"relation[\"route\"~\"^(subway|train|light_rail)$\"]{b};"
            f"node[\"railway\"~\"^(station|halt)$\"]{b};"
            f"way[\"amenity\"=\"school\"]{b};node[\"amenity\"=\"school\"]{b};"
            f"way[\"leisure\"=\"park\"]{b};way[\"natural\"=\"water\"]{b};way[\"waterway\"=\"river\"]{b};"
            f"way[\"highway\"~\"^(motorway|trunk|primary)$\"]{b};"
            f");out geom{b};")


def bbox(center, radius):
    f = R.Frame(center["lat"], center["lon"])
    s, w = f.ll(-radius * 1.25, -radius * 1.25)
    n, e = f.ll(radius * 1.25, radius * 1.25)
    return s, w, n, e


def line_colour(tags):
    c = tags.get("colour") or tags.get("color")
    if c and re.fullmatch(r"#?[0-9A-Fa-f]{6}", c):
        return "#" + c.lstrip("#")
    name = " ".join(tags.get(k, "") for k in ("ref", "name", "name:ko"))
    for line, col in LINE_COLOURS.items():
        if line in name:
            return col
    return None


def hex_rgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def parse(payload, frame):
    """Overpass json -> layers in metres: rail [{name, colour, lines}], stations, schools, parks, water, roads."""
    xy = lambda g: [frame.xy(p["lat"], p["lon"]) for p in g if p]
    out = {"rail": [], "stations": [], "schools": [], "parks": [], "water": [], "rivers": [], "roads": []}
    for el in payload.get("elements", []):
        tags = el.get("tags", {})
        if el["type"] == "relation" and tags.get("route") in ("subway", "train", "light_rail"):
            lines = [xy(m["geometry"]) for m in el.get("members", []) if m.get("type") == "way" and m.get("geometry")]
            out["rail"].append({"name": tags.get("name", ""), "ref": tags.get("ref", ""), "colour": line_colour(tags),
                                "lines": [ln for ln in lines if len(ln) > 1]})
        elif el["type"] == "node" and tags.get("railway") in ("station", "halt"):
            out["stations"].append({"name": tags.get("name", ""), "xy": frame.xy(el["lat"], el["lon"])})
        elif tags.get("amenity") == "school":
            if el["type"] == "node":
                p = frame.xy(el["lat"], el["lon"])
            elif el.get("geometry"):
                g = xy(el["geometry"])
                p = (sum(q[0] for q in g) / len(g), sum(q[1] for q in g) / len(g))
            else:
                continue
            out["schools"].append({"name": tags.get("name", ""), "xy": p})
        elif el["type"] == "way" and el.get("geometry"):
            g = xy(el["geometry"])
            if tags.get("leisure") == "park":
                out["parks"].append(g)
            elif tags.get("natural") == "water":
                out["water"].append(g)
            elif tags.get("waterway") == "river":
                out["rivers"].append(g)
            elif tags.get("highway") in ("motorway", "trunk", "primary"):
                out["roads"].append({"line": g, "major": tags["highway"] in ("motorway", "trunk")})
    return out


def fetch(spec, base, offline=False, refresh=False, overpass_url=None):
    cache = os.path.join(base, spec.get("cache", "cache"))
    payload, path, sent = R.fetch(overpass_url or R.OVERPASS_URL, cache, data=query(*bbox(spec["center"], spec["radius_m"])),
                                  offline=offline, refresh=refresh, counter={})
    return payload, path, sent


# ------------------------------------------------------------------------------------------------ drawing
class View:
    """Metres -> pixels for a map centred on (cx, cy) metres, `span` metres across the frame's short side."""

    def __init__(self, size, span, cx=0.0, cy=0.0):
        self.w, self.h = size
        self.s = min(size) / span
        self.cx, self.cy = cx, cy

    def __call__(self, p):
        return (self.w / 2 + (p[0] - self.cx) * self.s, self.h / 2 - (p[1] - self.cy) * self.s)


def _poly(d, v, pts, **kw):
    if len(pts) > 2:
        d.polygon([v(p) for p in pts], **kw)


def _line(d, v, pts, fill, width):
    if len(pts) > 1:
        d.line([v(p) for p in pts], fill=fill, width=max(1, int(width)), joint="curve")


def dashed(d, pts, fill, width, dash, gap):
    """A dashed polyline in pixels; returns the number of dashes drawn."""
    n, carry, on = 0, 0.0, True
    for a, b in zip(pts, pts[1:]):
        seg = math.dist(a, b)
        pos = 0.0
        while pos < seg:
            run = max(1e-6, (dash if on else gap) - carry)
            cut = pos + run > seg                  # the segment ends before this dash or gap does
            end = seg if cut else pos + run
            if on:
                t0, t1 = pos / seg, end / seg
                d.line([(a[0] + (b[0] - a[0]) * t0, a[1] + (b[1] - a[1]) * t0),
                        (a[0] + (b[0] - a[0]) * t1, a[1] + (b[1] - a[1]) * t1)], fill=fill, width=max(1, int(width)))
                n += 1
            if cut:
                carry += end - pos
            else:
                carry, on = 0.0, not on
            pos = end
    return n


def partial(points, share):
    """The first `share` of a polyline by length (the route drawing itself)."""
    if share <= 0 or len(points) < 2:
        return points[:1]
    total = sum(math.dist(a, b) for a, b in zip(points, points[1:]))
    left, out = total * min(1.0, share), [points[0]]
    for a, b in zip(points, points[1:]):
        d = math.dist(a, b)
        if d >= left:
            t = left / d if d else 0
            out.append((a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t))
            return out
        out.append(b)
        left -= d
    return out


def base_map(size, view, layers, planned, complex_poly, scale_px):
    """Everything without words: ground, water, parks, roads, rail (OSM colour, white casing), planned lines dashed,
    the complex."""
    from PIL import Image, ImageDraw
    img = Image.new("RGB", size, BG)
    d = ImageDraw.Draw(img)
    for g in layers["water"]:
        _poly(d, view, g, fill=WATER)
    for g in layers["rivers"]:
        _line(d, view, g, WATER, scale_px * 6)
    for g in layers["parks"]:
        _poly(d, view, g, fill=PARK)
    for r in layers["roads"]:
        w = scale_px * (4.5 if r["major"] else 3.0)
        _line(d, view, r["line"], ROAD_EDGE, w + 2)
    for r in layers["roads"]:
        _line(d, view, r["line"], ROAD, scale_px * (4.5 if r["major"] else 3.0))
    rail_w = max(2.0, scale_px * 6)          # a line stays readable on the 270p preview
    for rl in layers["rail"]:
        for ln in rl["lines"]:
            _line(d, view, ln, (255, 255, 255), rail_w + 2)
    for rl in layers["rail"]:
        col = hex_rgb(rl["colour"]) if rl["colour"] else GREY
        for ln in rl["lines"]:
            _line(d, view, ln, col, rail_w)
    for p in planned:
        col = hex_rgb(p["colour"]) if p.get("colour") else PLANNED_GREY
        dash, gap = max(5.0, scale_px * 14), max(3.0, scale_px * 9)
        dashed(d, [view(q) for q in p["xy"]], (255, 255, 255), rail_w + 2, dash, gap)
        dashed(d, [view(q) for q in p["xy"]], col, rail_w, dash, gap)
    if complex_poly:
        _poly(d, view, complex_poly, fill=RED, outline=(255, 255, 255))
    return img


def label_layout(cands, size, fonts, safe_bottom):
    """Greedy labels: placed right of their point, else left; skipped when they would overlap another or the caption
    band. cands: [{"xy", "text", "bold"}] in priority order."""
    from PIL import Image, ImageDraw
    d = ImageDraw.Draw(Image.new("RGB", (4, 4)))
    w, h = size
    boxes, out = [], []
    for c in cands:
        f = fonts.get(h * (0.03 if c.get("bold") else 0.024), c.get("bold", False))
        tw, th = d.textlength(c["text"], font=f), f.size
        x, y = c["xy"]
        for bx in (x + h * 0.015, x - h * 0.015 - tw):
            box = (bx - 3, y - th * 0.6 - 3, bx + tw + 3, y + th * 0.6 + 3)
            if box[0] < 0 or box[2] > w or box[1] < 0 or box[3] > h * (1 - safe_bottom):
                continue
            if any(box[0] < b[2] and b[0] < box[2] and box[1] < b[3] and b[1] < box[3] for b in boxes):
                continue
            boxes.append(box)
            out.append({**c, "box": box, "font": f})
            break
    return out


def draw_labels(layer, labels, alpha):
    from PIL import ImageDraw
    d = ImageDraw.Draw(layer)
    for lb in labels:
        x0, y0, x1, y1 = lb["box"]
        d.text((x0 + 3, (y0 + y1) / 2), lb["text"], font=lb["font"], anchor="lm", fill=(*INK, int(255 * alpha)),
               stroke_width=max(1, int(layer.size[1] / 360)), stroke_fill=(255, 255, 255, int(255 * alpha)))


def draw_points(layer, pts, alpha, h):
    from PIL import ImageDraw
    d = ImageDraw.Draw(layer)
    for kind, (x, y) in pts:
        r = h * (0.011 if kind == "station" else 0.007)
        if kind == "station":
            d.ellipse((x - r, y - r, x + r, y + r), fill=(255, 255, 255, int(255 * alpha)), outline=(*INK, int(255 * alpha)),
                      width=max(1, int(h / 300)))
        else:
            d.rectangle((x - r, y - r, x + r, y + r), fill=(235, 130, 30, int(255 * alpha)))


def inset(img, view_big, center_xy, radius_m, size, render, h):
    """A circle in the lower right showing `radius_m` round the complex at full size, a ring round the same spot on the
    map and a soft cone between them. img: RGBA; render(size_px, span_m, centre) -> RGB map with the route."""
    from PIL import Image, ImageDraw
    w = size[0]
    R_ = int(h * 0.20)
    cx, cy = int(w - R_ - h * 0.05), int(h * (1 - 0.2) - R_ - h * 0.03)
    sub = render((2 * R_, 2 * R_), 2 * radius_m, center_xy)
    mask = Image.new("L", (2 * R_, 2 * R_), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, 2 * R_ - 1, 2 * R_ - 1), fill=255)
    sx, sy = view_big(center_xy)
    r_small = radius_m * view_big.s
    cone = Image.new("RGBA", size, (0, 0, 0, 0))
    ImageDraw.Draw(cone).polygon([(sx, sy - r_small), (cx, cy - R_), (cx, cy + R_), (sx, sy + r_small)], fill=(*INK, 28))
    img.alpha_composite(cone)
    img.paste(sub.convert("RGBA"), (cx - R_, cy - R_), mask)
    d = ImageDraw.Draw(img)
    d.ellipse((cx - R_, cy - R_, cx + R_, cy + R_), outline=(*INK, 255), width=max(2, int(h / 180)))
    d.ellipse((sx - r_small, sy - r_small, sx + r_small, sy + r_small), outline=(*INK, 255), width=max(1, int(h / 360)))
    return (cx, cy, R_)


def draw_route(img, view, route, share, h):
    """The walking route up to `share` of its length: red over a white casing, a dot at its head. img: RGBA."""
    from PIL import ImageDraw
    part = partial(route, share)
    if len(part) < 2:
        return
    d = ImageDraw.Draw(img)
    d.line([view(p) for p in part], fill=(255, 255, 255, 255), width=max(4, int(h * 0.012)), joint="curve")
    d.line([view(p) for p in part], fill=(*RED, 255), width=max(2, int(h * 0.008)), joint="curve")
    x, y = view(part[-1])
    rr = max(3, h * 0.012)
    d.ellipse((x - rr, y - rr, x + rr, y + rr), fill=(*RED, 255), outline=(255, 255, 255, 255), width=2)


# ------------------------------------------------------------------------------------------------ the shot
class MapShot:
    def __init__(self, spec, base, payload, fonts=None):
        self.spec = spec
        self.frame = R.Frame(spec["center"]["lat"], spec["center"]["lon"])
        self.layers = parse(payload, self.frame)
        rel = lambda p: p if os.path.isabs(p) else os.path.join(base, p)
        fs = spec.get("fonts", {})
        self.fonts = fonts or overlay.Fonts(fs.get("regular") and rel(fs["regular"]), fs.get("bold") and rel(fs["bold"]))
        cx = spec.get("complex", {})
        if cx.get("polygon"):
            self.complex = [self.frame.xy(a, b) for a, b in cx["polygon"]]
        elif cx.get("lat") is not None:
            c, r = self.frame.xy(cx["lat"], cx["lon"]), cx.get("radius_m", 90)
            self.complex = [(c[0] + r * math.cos(k * math.pi / 12), c[1] + r * math.sin(k * math.pi / 12)) for k in range(24)]
        else:
            self.complex = None
        self.complex_c = ((sum(p[0] for p in self.complex) / len(self.complex), sum(p[1] for p in self.complex) / len(self.complex))
                          if self.complex else (0.0, 0.0))
        self.planned = []
        for p in spec.get("planned", []):
            bad = [k for k in ("name", "waypoints", "target_year", "by") if not p.get(k)]
            if bad:
                raise SystemExit(f"planned line {p.get('name', '?')}: needs {', '.join(bad)} (planned, target year, who said so)")
            self.planned.append({**p, "xy": [self.frame.xy(a, b) for a, b in p["waypoints"]]})
        self.route = None
        if spec.get("route"):
            rj = overlay._load(rel(spec["route"]))
            rf = R.Frame(rj["origin"]["lat"], rj["origin"]["lon"])
            self.route = [self.frame.xy(*rf.ll(x, y)) for x, y in rj["walk"]]
        self.attribution = R.OSM_ATTRIBUTION

    def notes(self):
        out = [f"※ 점선: 예정 노선 · {p['name']} {p['target_year']}년 개통 목표({p['by']} 발표)" for p in self.planned]
        return out + [self.attribution]

    def labels(self, view, size, safe):
        h = size[1]
        want_st = set(self.spec.get("stations") or [])
        want_sc = set(self.spec.get("schools") or [])
        c = []
        if self.complex:
            c.append({"xy": view(self.complex_c), "text": self.spec["complex"].get("name", ""), "bold": True})
        for st in self.layers["stations"]:
            if st["name"] and (not want_st or st["name"] in want_st):
                c.append({"xy": view(st["xy"]), "text": st["name"], "bold": True, "kind": "station"})
        for sc in self.layers["schools"]:
            if sc["name"] and sc["name"] in want_sc:
                c.append({"xy": view(sc["xy"]), "text": sc["name"], "kind": "school"})
        for p in self.planned:
            mid = p["xy"][len(p["xy"]) // 2]
            c.append({"xy": view(mid), "text": f"{p['name']}(예정)"})
        inside = [x for x in c if 0 <= x["xy"][0] <= size[0] and 0 <= x["xy"][1] <= size[1] * (1 - safe)]
        return label_layout(inside, size, self.fonts, safe)

    def render_map(self, size, span, center):
        sc = min(size) / 1080 * (2500 / span) ** 0.35        # line widths grow a little as the map zooms in
        v = View(size, span, *center)
        return base_map(size, v, self.layers, self.planned, self.complex, sc), v

    def frame_image(self, size, t):
        """t: 0..1 over the shot."""
        from PIL import Image, ImageDraw
        safe = self.spec.get("safe_bottom", 0.2)
        r = self.spec["radius_m"]
        span = 2 * r * (1.15 - 0.15 * overlay_ease(t))                   # the slow push-in
        img, v = self.render_map(size, span, (0.0, 0.0))
        img = img.convert("RGBA")
        h = size[1]
        lay = Image.new("RGBA", size, (0, 0, 0, 0))
        d = ImageDraw.Draw(lay)
        share = 0.0
        if self.route:
            a, b = self.spec.get("draw", [0.25, 0.75])
            share = (t - a) / max(1e-6, b - a)
            draw_route(lay, v, self.route, share, h)
        la = overlay_ease(t / 0.15)
        labels = self.labels(v, size, safe)
        draw_points(lay, [(lb.get("kind", "x"), lb["xy"]) for lb in labels if lb.get("kind") in ("station", "school")], la, h)
        img.alpha_composite(lay)
        if self.spec.get("inset") and self.complex:
            ins = self.spec["inset"]
            ia = overlay_ease((t - 0.1) / 0.15)
            if ia > 0:
                def sub(sz, sp, c):
                    m, vv = self.render_map(sz, sp, c)
                    m = m.convert("RGBA")
                    if self.route:
                        draw_route(m, vv, self.route, share, h)
                    return m.convert("RGB")
                base = img.copy()
                inset(base, v, self.complex_c, ins.get("radius_m", 350), size, sub, h)
                img = Image.blend(img, base, ia)
        top = Image.new("RGBA", size, (0, 0, 0, 0))
        draw_labels(top, labels, la)
        overlay.draw_footnotes(top, self.notes(), self.fonts, safe)
        img.alpha_composite(top)
        return img.convert("RGB")


def overlay_ease(x):
    x = min(1.0, max(0.0, x))
    return x * x * (3 - 2 * x)


def render(spec_path, out, frames, step=1, res=(1920, 1080), only=None, fonts=None, payload=None):
    spec_path = os.path.abspath(spec_path)
    base = os.path.dirname(spec_path)
    spec = overlay._load(spec_path)
    if payload is None:
        payload, path, _ = fetch(spec, base, offline=True)
    shot = MapShot(spec, base, payload, fonts)
    folder = os.path.join(out, f"locmap_{spec.get('name', 'map')}")
    os.makedirs(folder, exist_ok=True)
    total = (frames + step - 1) // step
    written = []
    for n in range(1, total + 1):
        if only and n not in only:
            continue
        t = ((n - 1) * step) / max(1, frames - 1)
        p = os.path.join(folder, f"f_{n:04d}.png")
        shot.frame_image(res, t).save(p)
        written.append(p)
    print(f"locmap: {len(written)} frames -> {folder}")
    return written


# ------------------------------------------------------------------------------------------------ selftest
def _fixture(frame):
    ll = lambda x, y: dict(zip(("lat", "lon"), frame.ll(x, y)))
    line = lambda pts: [ll(x, y) for x, y in pts]
    return {"elements": [
        {"type": "relation", "id": 1, "tags": {"route": "train", "name": "경강선", "colour": "#0054A6"},
         "members": [{"type": "way", "geometry": line([(-3000, -400), (-500, -400), (0, -400), (3000, -400)])}]},
        {"type": "relation", "id": 2, "tags": {"route": "subway", "name": "수도권 전철 8호선"},
         "members": [{"type": "way", "geometry": line([(1500, -3000), (1500, 3000)])}]},
        {"type": "node", "id": 3, **ll(-500, -400), "tags": {"railway": "station", "name": "Station A"}},
        {"type": "node", "id": 4, **ll(1500, 900), "tags": {"railway": "station", "name": "Station B"}},
        {"type": "node", "id": 5, **ll(300, 600), "tags": {"amenity": "school", "name": "School C"}},
        {"type": "way", "id": 6, "tags": {"leisure": "park"}, "geometry": line([(-1800, 300), (-900, 300), (-900, 1100), (-1800, 1100)])},
        {"type": "way", "id": 7, "tags": {"natural": "water"}, "geometry": line([(-2400, -2000), (2400, -2000), (2400, -1500), (-2400, -1500)])},
        {"type": "way", "id": 8, "tags": {"highway": "trunk"}, "geometry": line([(-3000, 200), (3000, 200)])},
    ]}


def selftest():
    import tempfile

    from PIL import Image
    q = query(37.0, 127.0, 37.1, 127.1)
    assert q.count("(37.000000,127.000000,37.100000,127.100000)") == 9 and "out geom" in q   # clipped geometry
    assert line_colour({"colour": "0054A6"}) == "#0054A6" and line_colour({"name": "수도권 전철 8호선"}) == "#E6186C"
    assert line_colour({"name": "어딘가선"}) is None and hex_rgb("#0054A6") == (0, 84, 166)
    assert partial([(0, 0), (10, 0), (10, 10)], 0.75)[-1] == (10, 5.0) and partial([(0, 0), (4, 0)], 0) == [(0, 0)]
    center = {"lat": 37.40, "lon": 127.25}
    frame = R.Frame(center["lat"], center["lon"])
    layers = parse(_fixture(frame), frame)
    assert [r["colour"] for r in layers["rail"]] == ["#0054A6", "#E6186C"] and len(layers["stations"]) == 2
    assert abs(layers["stations"][0]["xy"][0] + 500) < 0.01 and len(layers["schools"]) == 1
    with tempfile.TemporaryDirectory() as tmp:
        # a walk line in route.json's own frame (another origin), as tools/route.py writes it
        origin = frame.ll(-500, -400)
        rf = R.Frame(*origin)
        walk_world = [(-500, -400), (-500, -100), (0, -100), (0, 0)]
        walk = [rf.xy(*frame.ll(x, y)) for x, y in walk_world]
        json.dump({"origin": {"lat": origin[0], "lon": origin[1]}, "walk": walk}, open(os.path.join(tmp, "route.json"), "w"))
        spec = {"name": "t", "center": center, "radius_m": 2500,
                "complex": {"name": "Complex", "lat": center["lat"], "lon": center["lon"], "radius_m": 120},
                "stations": ["Station A", "Station B"], "schools": ["School C"],
                "planned": [{"name": "Line P", "waypoints": [frame.ll(-2500, 1800), frame.ll(2500, 1800)],
                             "target_year": 2031, "by": "MOLIT"}],
                "route": "route.json", "draw": [0.2, 0.8], "inset": {"radius_m": 400}}
        sp = os.path.join(tmp, "map.json")
        json.dump(spec, open(sp, "w"))
        fonts = overlay.Fonts() if (os.environ.get("FILM_FONT_BOLD") or os.environ.get("FILM_FONT_CAPTION")) \
            else overlay.Fonts(allow_default=True)
        res = (480, 270)
        files = render(sp, tmp, 24, res=res, fonts=fonts, payload=_fixture(frame))
        first, mid, last = (Image.open(files[k]).convert("RGB") for k in (0, 12, 23))
        shot = MapShot(spec, tmp, _fixture(frame), fonts)
        span_end = 2 * 2500
        v = View(res, span_end)
        # the rail line at full zoom keeps the relation's colour; a point on the 8호선 is pink, off it is ground
        x0, y0 = map(int, v((1500, 500)))
        near = [last.getpixel((x, y)) for x in range(x0 - 2, x0 + 3) for y in range(y0 - 2, y0 + 3)]
        assert any(sum(abs(a - b) for a, b in zip(px, hex_rgb("#E6186C"))) < 60 for px in near), near
        # the planned line is dashed: along it both its grey and the ground show
        ys = int(v((0, 1800))[1])
        row = [last.getpixel((x, y)) for x in range(int(v((-2000, 0))[0]), int(v((-200, 0))[0])) for y in (ys - 1, ys, ys + 1)]
        assert any(sum(abs(a - b) for a, b in zip(p, PLANNED_GREY)) < 40 for p in row) and \
            any(sum(abs(a - b) for a, b in zip(p, BG)) < 12 for p in row), "planned line not dashed"
        # the route draws itself: none on the first frame, all of it (its end at the complex) on the last
        vs = View(res, 2 * 2500 * 1.15)
        red = lambda im, p: (lambda c: c[0] > 190 and c[1] < 90 and c[2] < 90)(im.getpixel(tuple(map(int, p))))
        reds = lambda im, p: any(red(im, (p[0] + dx, p[1] + dy)) for dx in (-1, 0, 1) for dy in (-1, 0, 1))
        assert not reds(first, vs((-500, -250))) and reds(last, v((-500, -250))), "route drawing"
        assert shot.route and abs(shot.route[-1][0]) < 0.05 and abs(shot.route[-1][1]) < 0.05   # frames agree
        # the inset circle's ring is drawn on the last frame (lower right), not on the first
        h = res[1]
        R_ = int(h * 0.20)
        cx, cy = int(res[0] - R_ - h * 0.05), int(h * 0.8 - R_ - h * 0.03)
        ring = last.getpixel((cx, cy - R_))
        assert sum(ring) < 200, ring
        # the footnotes (planned, attribution) sit above the caption band, right-aligned
        band = [last.getpixel((x, y)) for x in range(res[0] - 150, res[0] - 8) for y in range(int(h * 0.7), int(h * 0.8))]
        assert any(sum(p) < 200 or (p[0] > 245 and p[1] > 245 and p[2] > 245) for p in band)
        assert shot.notes()[0] == "※ 점선: 예정 노선 · Line P 2031년 개통 목표(MOLIT 발표)" and shot.notes()[-1] == R.OSM_ATTRIBUTION
        # a planned line without who announced it is refused
        try:
            MapShot({**spec, "planned": [{"name": "X", "waypoints": [[37.4, 127.2], [37.41, 127.3]], "target_year": 2031}]},
                    tmp, _fixture(frame), fonts)
            raise AssertionError("a planned line without its source passed")
        except SystemExit:
            pass
        labels = shot.labels(v, res, 0.2)
        for i, a in enumerate(labels):
            for b in labels[i + 1:]:
                assert not (a["box"][0] < b["box"][2] and b["box"][0] < a["box"][2] and a["box"][1] < b["box"][3]
                            and b["box"][1] < a["box"][3]), "labels overlap"
        assert {lb["text"] for lb in labels} >= {"Station A", "Station B", "Complex"}
    print("locmap selftest ok")


def main(argv):
    import argparse
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd")
    f = sub.add_parser("fetch")
    f.add_argument("spec")
    f.add_argument("--offline", action="store_true")
    f.add_argument("--refresh", action="store_true")
    f.add_argument("--overpass-url")
    r = sub.add_parser("render")
    r.add_argument("spec")
    r.add_argument("--out", required=True)
    g = r.add_mutually_exclusive_group(required=True)
    g.add_argument("--frames", type=int)
    g.add_argument("--frames-json")
    r.add_argument("--scene")
    r.add_argument("--step", type=int, default=1)
    r.add_argument("--res", default="1920x1080")
    r.add_argument("--only")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args(argv)
    if a.selftest:
        return selftest()
    if a.cmd == "fetch":
        spec = overlay._load(a.spec)
        payload, path, sent = fetch(spec, os.path.dirname(os.path.abspath(a.spec)), a.offline, a.refresh, a.overpass_url)
        layers = parse(payload, R.Frame(spec["center"]["lat"], spec["center"]["lon"]))
        print(("fetched" if sent else "cached"), path, {k: len(v) for k, v in layers.items()},
              "lines:", sorted({x["name"] or x["ref"] for x in layers["rail"]}))
    elif a.cmd == "render":
        if a.frames_json:
            if not a.scene:
                ap.error("--frames-json needs --scene")
            frames = overlay._load(a.frames_json)["scenes"][a.scene]
        else:
            frames = a.frames
        render(a.spec, a.out, frames, a.step, tuple(map(int, a.res.lower().split("x"))),
               {int(x) for x in a.only.split(",")} if a.only else None)
    else:
        ap.error("give a command or --selftest")


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    main(sys.argv[1:])
