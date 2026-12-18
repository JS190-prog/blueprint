"""The 2D layer over rendered frames: tags with leader lines on points of the 3D scene, small source footnotes, the
walking counter of a route film and the floor-plan minimap of a unit walk. Nothing here is drawn in 3D: the scene
records where its points land on screen (the Blender helper below), and this script draws the words onto the frames
with the film's own fonts.

    uv run --no-project --with pillow python -X utf8 tools/overlay.py compose spec.json [--force] [--only 1,120]
    uv run --no-project --with pillow python -X utf8 tools/overlay.py plan rooms.json --out plan.png   # the minimap image
    uv run --no-project --with pillow python -I tools/overlay.py --selftest     # maths, occlusion, fades, drawing
    blender -b --factory-startup --python-exit-code 1 -P tools/overlay.py -- --selftest   # the helper against Blender

In a scene script (Blender), next to the render loop:

    sys.path.insert(0, "<skill>/tools"); import overlay
    rec = overlay.Recorder(scene, cam, [
        {"id": "exit2", "label": "경기광주역 2번 출구", "kind": "place", "at": (12.0, -3.5, 4.0)},
        {"id": "aircon", "label": "시스템에어컨", "kind": "item", "badge": "유상", "obj": "aircon_living", "offset": (0, 0, 0.1)},
    ], ignore=("route_ribbon",), step=step)
    for n in range(1, total + 1):           # n: the output frame number (f_%04d.png)
        set_frame(n); rec.capture(n)          # or overlay.record(scene, cam, anchors, total, path, set_frame) in --dry
    rec.save(os.path.join(out, f"anchors_{shot}.json"))

capture() uses Blender's own world_to_camera_view and one scene.ray_cast from the camera to each point (objects in
`ignore` and the anchor's own object do not hide it). Frames are not rendered for this, so a scene's --dry can write it.

anchors_<shot>.json:
    {"version": 1, "res": [W, H], "step": 1, "frames": N,
     "anchors": {id: {"label": str, "kind": "place"|"item"|"room"|"plain", "badge": "기본"|"유상"|null}},
     "per_frame": [{"f": n, "cam": [x, y, z], "fwd": [x, y, z],
                    "a": {id: {"xy": [px, py], "z": depth_m, "in": bool, "occ": bool}}}, ...]}
`xy` is in pixels of `res` from the top-left; `in` is inside the frame and in front of the camera; `occ` is hidden
behind something.

spec.json for compose (paths relative to the spec):
    {"frames": "walk/f_%04d.png", "out": "walk_2d/f_%04d.png",
     "fonts": {"regular": "assets/fonts/Pretendard-Medium.ttf", "bold": "assets/fonts/Pretendard-Bold.ttf"},
     "anchors": "anchors_walk.json", "labels": {id: "override label"}, "hide": [id, ...],
     "counter": {"from": "overlay_walk.json", "mode": "left" | "elapsed"},
     "footnotes": [{"claim": "walk_exit2", "frames": [1, 240]}, {"text": "...", "frames": [241, 400]}],
     "script": "film/script.json",                       # where claim ids are looked up (script["claims"])
     "minimap": {"plan": "houses/unit84e/plan.json", "rooms": "houses/unit84e/rooms.json"},
     "safe_bottom": 0.2,                                  # the burned-in caption band, kept clear of tags
     "upright": true,                                     # 9:16: safe_bottom defaults to 0.25 (a Short's player covers the bottom 25%)
     "max_depth_m": 60}                                   # optional: no tags for points farther than this
Fonts: the film's open-licence fonts (SKILL.md: each film picks them and carries them in assets/fonts), else the
FILM_FONT_CAPTION / FILM_FONT_BOLD environment variables as the film's other builders read them. A font from the
Windows font folder is refused (licensed to one machine; the third presale film's lesson).

rooms.json (the minimap; plan metres, x right, y down, as in plan.json):
    {"rooms": [{"name": "거실", "rect": [x0, y0, x1, y1]} | {"name": "안방", "poly": [[x, y], ...]}, ...],
     "walls": "walls.json"}                                # optional, drawn dark: the builder's traced walls
The camera's world position goes to plan metres as plan.json's builder does (P(x, y) = (x - cx, cy - y), cx, cy =
plan["center"]), or by `"world_to_plan": [[a, b, c], [d, e, f]]` in the minimap spec.

Claims (references/apartment-complex.md, "Minutes and metres carry their basis"): a script's time or distance claim is
{"text", "mode", "from", "to", "value", "source", "date", "planned": {"target_year", "by"}?, "note"?}; the footnote
drawn for it is claim_note(claim). `tools/clock.py claims` refuses a script whose minutes and metres have none.
"""
import json
import math
import os
import re
import sys

FADE = 6                       # frames a tag takes to fade in or out
NAVY = (14, 24, 44)
RED = (226, 38, 38)
TEAL = (0, 128, 110)           # 기본 (included)
ORANGE = (222, 110, 20)        # 유상 (paid option)
BADGES = {"기본": TEAL, "유상": ORANGE}
SYSTEM_FONTS = ("malgun", "gulim", "batang", "dotum", "gungsuh", "arial", "segoe", "times", "calibri")


# ================================================================================================ maths (pure Python)
def mat_inv(m):
    """Inverse of a 4x4 (list of rows), Gauss-Jordan."""
    a = [list(map(float, r)) + [1.0 if i == j else 0.0 for j in range(4)] for i, r in enumerate(m)]
    for c in range(4):
        p = max(range(c, 4), key=lambda r: abs(a[r][c]))
        if abs(a[p][c]) < 1e-12:
            raise ValueError("singular camera matrix")
        a[c], a[p] = a[p], a[c]
        d = a[c][c]
        a[c] = [x / d for x in a[c]]
        for r in range(4):
            if r != c and a[r][c]:
                f = a[r][c]
                a[r] = [x - f * y for x, y in zip(a[r], a[c])]
    return [r[4:] for r in a]


def mat_apply(m, p):
    return tuple(m[i][0] * p[0] + m[i][1] * p[1] + m[i][2] * p[2] + m[i][3] for i in range(3))


def camera_view(p, cam):
    """Blender's world_to_camera_view for a perspective camera with sensor fit AUTO: (u, v, depth), u and v 0-1 from the
    bottom-left of the frame. cam: {"matrix": 4x4 rows (matrix_world), "lens": mm, "sensor": mm, "res": [W, H],
    "shift_x": 0, "shift_y": 0}."""
    x, y, z = mat_apply(mat_inv(cam["matrix"]), p)
    depth = -z
    w, h = cam["res"]
    size = cam.get("sensor", 36.0) / cam["lens"]          # the frame's long side at unit depth
    fw, fh = (size, size * h / w) if w >= h else (size * w / h, size)
    cx, cy = cam.get("shift_x", 0.0) * size, cam.get("shift_y", 0.0) * size
    if depth <= 1e-9:
        return (0.5, 0.5, depth)
    return ((x / depth - cx) / fw + 0.5, (y / depth - cy) / fh + 0.5, depth)


def to_pixels(u, v, res):
    return (u * res[0], (1.0 - v) * res[1])


def in_frame(u, v, depth, margin=0.0):
    return depth > 0 and -margin <= u <= 1 + margin and -margin <= v <= 1 + margin


def ray_box(o, d, bmin, bmax):
    """Distance along the unit ray o + t d to an axis-aligned box, or None."""
    t0, t1 = -math.inf, math.inf
    for i in range(3):
        if abs(d[i]) < 1e-12:
            if not bmin[i] <= o[i] <= bmax[i]:
                return None
            continue
        a, b = (bmin[i] - o[i]) / d[i], (bmax[i] - o[i]) / d[i]
        t0, t1 = max(t0, min(a, b)), min(t1, max(a, b))
    return t0 if t1 >= max(t0, 0.0) else None


def occluded_by_boxes(eye, p, boxes, eps=0.05):
    """The pure-Python stand-in for scene.ray_cast used by the selftest: is p hidden behind any box (bmin, bmax)?"""
    d = [p[i] - eye[i] for i in range(3)]
    dist = math.sqrt(sum(x * x for x in d))
    d = [x / dist for x in d]
    return any((t := ray_box(eye, d, a, b)) is not None and 0 <= t < dist - eps for a, b in boxes)


def point_in_polygon(p, poly):
    x, y = p
    inside = False
    for i in range(len(poly)):
        (x1, y1), (x2, y2) = poly[i], poly[(i + 1) % len(poly)]
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            inside = not inside
    return inside


def fades(flags, n=FADE):
    """Opacity per frame from visibility flags: a tag eases in after it appears and out before it goes, never pops.
    A visible run shorter than 2n frames peaks below 1. The shot's first and last frames are cuts, not appearances:
    a tag visible there is at full strength."""
    out = [0.0] * len(flags)
    k = 0
    while k < len(flags):
        if not flags[k]:
            k += 1
            continue
        e = k
        while e < len(flags) and flags[e]:
            e += 1
        for i in range(k, e):
            fade_in = 1.0 if k == 0 else (i - k + 1) / n
            fade_out = 1.0 if e == len(flags) else (e - i) / n
            out[i] = min(1.0, fade_in, fade_out)
        k = e
    return out


def room_at(p, rooms):
    for r in rooms:
        if point_in_polygon(p, room_poly(r)):
            return r["name"]
    return None


def room_poly(r):
    if "poly" in r:
        return [tuple(q) for q in r["poly"]]
    x0, y0, x1, y1 = r["rect"]
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]


def world_to_plan(w, plan_center=None, affine=None):
    if affine:
        (a, b, c), (d, e, f) = affine
        return (a * w[0] + b * w[1] + c, d * w[0] + e * w[1] + f)
    cx, cy = plan_center
    return (w[0] + cx, cy - w[1])


# ================================================================================================ claims
CLAIM_FIELDS = ("text", "mode", "from", "to", "value", "source", "date")
MODES = ("도보", "차", "철도", "버스", "셔틀", "직선", "자전거")


def claim_problems(c):
    """What a claim lacks; empty when it can be said."""
    bad = [k for k in CLAIM_FIELDS if not str(c.get(k, "")).strip()]
    if c.get("mode") and c["mode"] not in MODES:
        bad.append(f"mode {c['mode']!r} not one of {'/'.join(MODES)}")
    if c.get("date") and not re.fullmatch(r"\d{4}-\d{2}(-\d{2})?", str(c["date"])):
        bad.append(f"date {c['date']!r} is not YYYY-MM or YYYY-MM-DD")
    pl = c.get("planned")
    if pl is not None and not (pl.get("target_year") and pl.get("by")):
        bad.append("planned needs target_year and by (who announced it)")
    return bad


def claim_note(c):
    """The footnote for a claim: route, source and date; a planned line says it is planned, by whom and for when."""
    if c.get("note"):
        return c["note"]
    route = f"{c['mode']} {c['from']}→{c['to']}" if c["mode"] != "직선" else f"직선거리 {c['from']}→{c['to']}"
    parts = [route, f"{c['source']} 기준", str(c["date"])]
    if c.get("planned"):
        parts.insert(1, f"예정: {c['planned']['by']} 발표, {c['planned']['target_year']}년 개통 목표")
    return "※ " + " · ".join(parts)


# ================================================================================================ Blender helper
class Recorder:
    """Writes anchors_<shot>.json from inside a scene script (see the module docstring)."""

    def __init__(self, scene, camera, anchors, ignore=(), step=1, res=None, eps=0.05):
        self.scene, self.cam, self.step, self.eps = scene, camera, step, eps
        self.res = list(res or (int(scene.render.resolution_x * scene.render.resolution_percentage / 100),
                                int(scene.render.resolution_y * scene.render.resolution_percentage / 100)))
        self.ignore = set(ignore)
        self.anchors = []
        for a in anchors:
            if not a.get("id") or not (a.get("obj") or a.get("at") is not None):
                raise ValueError(f"an anchor needs an id and an obj or a point: {a}")
            if a.get("obj") and a["obj"] not in __import__("bpy").data.objects:
                raise ValueError(f"anchor {a['id']}: no object named {a['obj']!r}")
            self.anchors.append(a)
        self.frames = []

    def _point(self, a):
        from mathutils import Vector
        off = Vector(a.get("offset", (0, 0, 0)))
        if a.get("obj"):
            import bpy
            return bpy.data.objects[a["obj"]].matrix_world.translation + off
        return Vector(a["at"]) + off

    def _hidden(self, eye, p, own):
        d = p - eye
        dist = d.length
        if dist < 1e-6:
            return False
        d.normalize()
        dg = __import__("bpy").context.evaluated_depsgraph_get()
        o, left = eye.copy(), dist - self.eps
        for _ in range(16):                       # step past ignored hits
            hit, loc, _n, _i, obj, _m = self.scene.ray_cast(dg, o, d, distance=left)
            if not hit:
                return False
            name = obj.original.name if hasattr(obj, "original") else obj.name
            if name not in self.ignore and name != own:
                return True
            step = (loc - o).length + 1e-3
            o, left = o + d * step, left - step
            if left <= 0:
                return False
        return False

    def capture(self, n):
        from bpy_extras.object_utils import world_to_camera_view
        from mathutils import Vector
        eye = self.cam.matrix_world.translation.copy()
        fwd = (self.cam.matrix_world.to_3x3() @ Vector((0, 0, -1))).normalized()
        row = {"f": n, "cam": [round(x, 4) for x in eye], "fwd": [round(x, 4) for x in fwd], "a": {}}
        for a in self.anchors:
            p = self._point(a)
            co = world_to_camera_view(self.scene, self.cam, p)
            inside = in_frame(co.x, co.y, co.z)
            px = to_pixels(co.x, co.y, self.res)
            row["a"][a["id"]] = {"xy": [round(px[0], 1), round(px[1], 1)], "z": round(co.z, 3), "in": inside,
                                 "occ": bool(inside and self._hidden(eye, p, a.get("obj")))}
        self.frames.append(row)
        return row

    def save(self, path):
        data = {"version": 1, "res": self.res, "step": self.step, "frames": len(self.frames),
                "anchors": {a["id"]: {"label": a.get("label", a["id"]), "kind": a.get("kind", "plain"),
                                      "badge": a.get("badge")} for a in self.anchors},
                "per_frame": self.frames}
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False)
        return path


def record(scene, camera, anchors, frames, path, set_frame, ignore=(), step=1):
    """capture() for frames 1..frames with the scene's own set_frame(n), then save: for --dry, before any render."""
    rec = Recorder(scene, camera, anchors, ignore=ignore, step=step)
    for n in range(1, frames + 1):
        set_frame(n)
        rec.capture(n)
    return rec.save(path)


# ================================================================================================ drawing (Pillow)
def refuse_system_font(path):
    p = os.path.normcase(os.path.abspath(path))
    win = os.path.normcase(os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts"))
    if p.startswith(win + os.sep) or any(s in os.path.basename(p).lower() for s in SYSTEM_FONTS):
        raise SystemExit(f"{path}: a system font; use the film's open-licence font from its assets/fonts "
                         "(SKILL.md: each film picks its fonts)")


class Fonts:
    def __init__(self, regular=None, bold=None, allow_default=False):
        regular = regular or os.environ.get("FILM_FONT_CAPTION") or os.environ.get("FILM_FONT_BOLD")
        bold = bold or os.environ.get("FILM_FONT_BOLD") or regular
        if not regular and not allow_default:
            raise SystemExit("no font: give spec fonts or FILM_FONT_CAPTION / FILM_FONT_BOLD (the film's own OFL fonts)")
        for f in (regular, bold):
            if f:
                refuse_system_font(f)
                if not os.path.exists(f):
                    raise SystemExit(f"font not found: {f}")
        self.paths, self.cache = {False: regular, True: bold}, {}

    def get(self, size, bold=False):
        from PIL import ImageFont
        key = (max(6, int(size)), bold)
        if key not in self.cache:
            path = self.paths[bold]
            self.cache[key] = ImageFont.truetype(path, key[0]) if path else ImageFont.load_default(key[0])
        return self.cache[key]


def _rgba(c, a):
    return (*c, int(round(255 * a)))


def tag_boxes(items, size, fonts, safe_bottom=0.2, keep_out=()):
    """Where each tag's box goes: above its point with a leader, flipped left near the right edge, pushed up when it
    would overlap an earlier box or the caption band, and moved right of (else below) a `keep_out` box such as the
    counter panel. items: [{"xy", "label", "badge"}] -> list of (x0, y0, x1, y1)."""
    from PIL import Image, ImageDraw
    w, h = size
    d = ImageDraw.Draw(Image.new("RGB", (8, 8)))
    fs = h * 0.026
    f, fb = fonts.get(fs, True), fonts.get(fs * 0.8, True)
    pad, lead, gap = fs * 0.45, h * 0.075, fs * 0.3
    limit = h * (1 - safe_bottom) - pad
    boxes = []
    for it in sorted(items, key=lambda t: t["xy"][1]):
        tw = d.textlength(it["label"], font=f)
        bw = tw + 2 * pad + ((d.textlength(it["badge"], font=fb) + pad * 1.6) if it.get("badge") else 0)
        bh = fs + 2 * pad
        x, y = it["xy"]
        x0 = x + fs * 0.2 if x + bw < w - pad else x - bw - fs * 0.2
        x0 = min(max(pad, x0), w - pad - bw)
        y1 = min(y - lead, limit)
        y0 = y1 - bh
        moved = True
        while moved:
            moved = False
            for b in boxes:
                if x0 < b[2] + gap and b[0] - gap < x0 + bw and y0 < b[3] + gap and b[1] - gap < y1:
                    y1 = b[1] - gap
                    y0 = y1 - bh
                    moved = True
        if y0 < pad:
            y0, y1 = pad, pad + bh
        for k in keep_out:   # the counter panel: step right of it, or below it when the frame is too narrow
            if x0 < k[2] + gap and k[0] - gap < x0 + bw and y0 < k[3] + gap and k[1] - gap < y1:
                if k[2] + gap + bw <= w - pad:
                    x0 = k[2] + gap
                else:
                    y0, y1 = k[3] + gap, k[3] + gap + bh
        it["box"] = (x0, y0, x0 + bw, y1)
        boxes.append(it["box"])
    return items


def draw_tags(layer, items, fonts):
    """Tags with leader lines on an RGBA layer; items carry box (tag_boxes), alpha, kind, badge."""
    from PIL import ImageDraw
    d = ImageDraw.Draw(layer)
    h = layer.size[1]
    fs = h * 0.026
    f, fb = fonts.get(fs, True), fonts.get(fs * 0.8, True)
    pad = fs * 0.45
    for it in items:
        a = it.get("alpha", 1.0)
        if a <= 0:
            continue
        x, y = it["xy"]
        x0, y0, x1, y1 = it["box"]
        light = it.get("kind") == "item"
        ink, paper = (NAVY, (255, 255, 255)) if light else ((255, 255, 255), NAVY)
        anchor_x = min(max(x, x0 + pad), x1 - pad)
        lw = max(1, int(h / 400))
        d.line((x, y, anchor_x, y1), fill=_rgba((255, 255, 255), a), width=lw + 2)
        d.line((x, y, anchor_x, y1), fill=_rgba(NAVY, a), width=lw)
        r = max(3, h * 0.006)
        d.ellipse((x - r - 2, y - r - 2, x + r + 2, y + r + 2), fill=_rgba((255, 255, 255), a))
        d.ellipse((x - r, y - r, x + r, y + r), fill=_rgba(RED, a))
        d.rounded_rectangle((x0, y0, x1, y1), radius=fs * 0.35, fill=_rgba(paper, 0.9 * a))
        tx = x0 + pad
        if it.get("badge"):
            bw = d.textlength(it["badge"], font=fb) + pad * 1.2
            d.rounded_rectangle((tx, y0 + pad * 0.55, tx + bw, y1 - pad * 0.55), radius=fs * 0.25,
                                fill=_rgba(BADGES.get(it["badge"], RED), a))
            d.text((tx + pad * 0.6, (y0 + y1) / 2), it["badge"], font=fb, fill=_rgba((255, 255, 255), a), anchor="lm")
            tx += bw + pad * 0.4
        d.text((tx, (y0 + y1) / 2), it["label"], font=f, fill=_rgba(ink, a), anchor="lm")


def draw_footnotes(layer, texts, fonts, safe_bottom=0.2):
    """Small source notes at the right, just above the caption band (the way the builders' own ads hedge 'N분')."""
    from PIL import ImageDraw
    d = ImageDraw.Draw(layer)
    w, h = layer.size
    f = fonts.get(max(9, h * 0.017))
    y = h * (1 - safe_bottom) - h * 0.012
    room = w - 2 * h * 0.03
    lines = []
    for t in texts:   # a note wider than the frame wraps at its " · " joints (then anywhere), never off the edge
        parts, cur = t.split(" · "), ""
        for i, p in enumerate(parts):
            cand = p if not cur else cur + " · " + p
            if d.textlength(cand, font=f) <= room or not cur:
                cur = cand
            else:
                lines.append(cur)
                cur = "  " + p
            while d.textlength(cur, font=f) > room and len(cur) > 1:
                k = len(cur)
                while k > 1 and d.textlength(cur[:k], font=f) > room:
                    k -= 1
                sp = cur.rfind(" ", 0, k)
                if sp > len(cur[:k]) // 3:   # break at a space rather than inside a word
                    k = sp
                lines.append(cur[:k])
                cur = "  " + cur[k:]
        lines.append(cur)
    for t in reversed(lines):
        d.text((w - h * 0.03, y), t, font=f, fill=(255, 255, 255, 235), anchor="rs", stroke_width=max(1, int(h / 540)),
               stroke_fill=(0, 0, 0, 200))
        y -= f.size * 1.35


def _arrow(d, cx, cy, s, direction, fill):
    """A turn arrow as a polygon (no glyph needed): left, right or straight."""
    pts = [(-0.18, 0.5), (-0.18, -0.05), (-0.45, -0.05), (0, -0.5), (0.45, -0.05), (0.18, -0.05), (0.18, 0.5)]
    ang = {"left": -math.pi / 2, "right": math.pi / 2}.get(direction, 0.0)
    ca, sa = math.cos(ang), math.sin(ang)
    d.polygon([(cx + s * (x * ca - y * sa), cy + s * (x * sa + y * ca)) for x, y in pts], fill=fill)


def counter_text(rec, first, mode):
    if mode == "elapsed":
        mins = max(0.0, first["left_min"] - rec["left_min"])
        walked = max(0.0, first["left_m"] - rec["left_m"])
        return f"걸은 거리 {walked:.0f} m", f"도보 {int(mins)}분 {int(round((mins % 1) * 60)):02d}초"
    return f"남은 거리 {rec['left_m']:.0f} m", f"도보 약 {max(1, math.ceil(rec['left_min']))}분"


def counter_box(size, rec, first, mode, fonts):
    """The counter panel's rectangle (what draw_counter fills), for tags to keep clear of."""
    from PIL import Image
    layer = Image.new("RGBA", (int(size[0]), int(size[1])))
    return draw_counter(layer, rec, first, mode, fonts, measure_only=True)


def draw_counter(layer, rec, first, mode, fonts, measure_only=False):
    """Top-left panel of a route film: distance and minutes (left or walked), and the next turn. Returns its box."""
    from PIL import ImageDraw
    d = ImageDraw.Draw(layer)
    w, h = layer.size
    big, small = fonts.get(h * 0.04, True), fonts.get(h * 0.026)
    l1, l2 = counter_text(rec, first, mode)
    turn = rec.get("next_turn")
    if turn:   # route.py writes "왼쪽"/"오른쪽"; older overlay files say "left"/"right"
        turn = {**turn, "direction": {"왼쪽": "left", "오른쪽": "right"}.get(turn["direction"], turn["direction"])}
    l3 = None
    if turn and turn["in_m"] <= 60:
        l3 = f"{turn['in_m']:.0f} m 앞 {'왼쪽' if turn['direction'] == 'left' else '오른쪽'}"
    pad = h * 0.02
    bw = max(d.textlength(l1, font=big), d.textlength(l2, font=small),
             d.textlength(l3, font=small) + small.size * 1.4 if l3 else 0) + 2 * pad
    bh = big.size + small.size * (2.5 if l3 else 1.2) + 2 * pad
    x0, y0 = h * 0.03, h * 0.03
    if measure_only:
        return (x0, y0, x0 + bw, y0 + bh)
    d.rounded_rectangle((x0, y0, x0 + bw, y0 + bh), radius=pad, fill=(*NAVY, 215))
    d.text((x0 + pad, y0 + pad), l1, font=big, fill=(255, 255, 255, 255))
    d.text((x0 + pad, y0 + pad + big.size * 1.15), l2, font=small, fill=(210, 222, 240, 255))
    if l3:
        yy = y0 + pad + big.size * 1.15 + small.size * 1.3
        _arrow(d, x0 + pad + small.size * 0.5, yy + small.size * 0.55, small.size, turn["direction"], (255, 80, 70, 255))
        d.text((x0 + pad + small.size * 1.4, yy), l3, font=small, fill=(255, 255, 255, 255))
    return (x0, y0, x0 + bw, y0 + bh)


def plan_image(rooms, size_px=600, walls=None, fonts=None, margin=0.4):
    """The minimap picture: rooms filled light with their names, walls dark. Returns (image, transform) where
    transform(plan_xy) gives the pixel."""
    from PIL import Image, ImageDraw
    polys = [room_poly(r) for r in rooms] + [[(w_["x0"], w_["y0"]), (w_["x1"], w_["y1"])] for w_ in (walls or [])]
    xs = [p[0] for poly in polys for p in poly]
    ys = [p[1] for poly in polys for p in poly]
    x0, y0, x1, y1 = min(xs) - margin, min(ys) - margin, max(xs) + margin, max(ys) + margin
    s = size_px / max(x1 - x0, y1 - y0)
    img = Image.new("RGBA", (int((x1 - x0) * s), int((y1 - y0) * s)), (255, 255, 255, 235))
    d = ImageDraw.Draw(img)
    t = lambda p: ((p[0] - x0) * s, (p[1] - y0) * s)
    for r in rooms:
        d.polygon([t(p) for p in room_poly(r)], fill=(232, 236, 242, 255), outline=(150, 160, 175, 255))
    for w_ in walls or []:
        a, b = t((w_["x0"], w_["y0"])), t((w_["x1"], w_["y1"]))
        d.rectangle((min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1])), fill=(40, 46, 58, 255))
    if fonts:
        f = fonts.get(size_px * 0.045, True)
        for r in rooms:
            poly = room_poly(r)
            cx, cy = sum(p[0] for p in poly) / len(poly), sum(p[1] for p in poly) / len(poly)
            d.text(t((cx, cy)), r["name"], font=f, fill=(60, 70, 88, 255), anchor="mm")
    return img, t


def draw_minimap(layer, plan, transform, pin, heading, room, fonts):
    """The plan at the top right with a red pin where the camera stands, a wedge where it looks, and the room's name."""
    from PIL import ImageDraw
    w, h = layer.size
    target = h * 0.30
    s = target / max(plan.size)
    pm = plan.resize((max(1, int(plan.width * s)), max(1, int(plan.height * s))))
    x0, y0 = int(w - pm.width - h * 0.03), int(h * 0.03)
    layer.alpha_composite(pm, (x0, y0))
    d = ImageDraw.Draw(layer)
    px, py = transform(pin)
    px, py = x0 + px * s, y0 + py * s
    if heading is not None:
        r, half = h * 0.045, math.radians(28)
        a = heading
        d.polygon([(px, py), (px + r * math.cos(a - half), py + r * math.sin(a - half)),
                   (px + r * math.cos(a + half), py + r * math.sin(a + half))], fill=(*RED, 110))
    rr = h * 0.009
    d.ellipse((px - rr - 2, py - rr - 2, px + rr + 2, py + rr + 2), fill=(255, 255, 255, 255))
    d.ellipse((px - rr, py - rr, px + rr, py + rr), fill=(*RED, 255))
    if room:
        f = fonts.get(h * 0.03, True)
        tw = d.textlength(room, font=f)
        bx1, by0 = x0 + pm.width, y0 + pm.height + h * 0.008
        d.rounded_rectangle((bx1 - tw - h * 0.03, by0, bx1, by0 + f.size + h * 0.02), radius=h * 0.01,
                            fill=(*NAVY, 225))
        d.text((bx1 - h * 0.015, by0 + h * 0.01), room, font=f, fill=(255, 255, 255, 255), anchor="ra")


# ================================================================================================ compose
def _load(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def _claims(script):
    return script.get("claims", {}) if script else {}


def build_layer(size, n, ctx):
    """Everything drawn for output frame n, as an RGBA layer."""
    from PIL import Image
    layer = Image.new("RGBA", size, (0, 0, 0, 0))
    fonts, safe = ctx["fonts"], ctx["safe_bottom"]
    an = ctx.get("anchors")
    cnt = ctx.get("counter")
    keep_out = []
    if cnt and cnt["rows"]:
        keep_out.append(counter_box(size, cnt["rows"][min(n, len(cnt["rows"])) - 1], cnt["rows"][0], cnt["mode"], fonts))
    if an:
        row = an["rows"].get(n)
        sx, sy = size[0] / an["res"][0], size[1] / an["res"][1]
        items = []
        for aid, meta in an["meta"].items():
            if aid in ctx["hide"] or not row or aid not in row["a"]:
                continue
            alpha = an["alpha"][aid][n - 1] if n - 1 < len(an["alpha"][aid]) else 0.0
            if alpha <= 0:
                continue
            p = row["a"][aid]
            items.append({"xy": (p["xy"][0] * sx, p["xy"][1] * sy), "label": ctx["labels"].get(aid, meta["label"]),
                          "kind": meta.get("kind"), "badge": meta.get("badge"), "alpha": alpha})
        if items:
            draw_tags(layer, tag_boxes(items, size, fonts, safe, keep_out), fonts)
    mm = ctx.get("minimap")
    if mm and an and an["rows"].get(n):
        row = an["rows"][n]
        pin = world_to_plan(row["cam"], mm["center"], mm.get("affine"))
        f2 = world_to_plan((row["cam"][0] + row["fwd"][0], row["cam"][1] + row["fwd"][1]), mm["center"], mm.get("affine"))
        heading = math.atan2(f2[1] - pin[1], f2[0] - pin[0]) if math.hypot(row["fwd"][0], row["fwd"][1]) > 0.05 else None
        draw_minimap(layer, mm["img"], mm["t"], pin, heading, room_at(pin, mm["rooms"]), fonts)
    if cnt:
        rows = cnt["rows"]
        if rows:
            draw_counter(layer, rows[min(n, len(rows)) - 1], rows[0], cnt["mode"], fonts)
    notes = [t for (a, b, t) in ctx["footnotes"] if a <= n <= b]
    if notes:
        draw_footnotes(layer, notes, fonts, safe)
    return layer


def context(spec, base, allow_default_font=False):
    rel = lambda p: p if os.path.isabs(p) else os.path.join(base, p)
    fonts = spec.get("fonts", {})
    ctx = {"fonts": Fonts(fonts.get("regular") and rel(fonts["regular"]), fonts.get("bold") and rel(fonts["bold"]),
                          allow_default=allow_default_font),
           "safe_bottom": spec.get("safe_bottom", 0.25 if spec.get("upright") else 0.2), "labels": spec.get("labels", {}), "hide": set(spec.get("hide", []))}
    script = _load(rel(spec["script"])) if spec.get("script") else None
    if spec.get("anchors"):
        a = _load(rel(spec["anchors"]))
        rows = {r["f"]: r for r in a["per_frame"]}
        n = max(rows) if rows else 0
        far = spec.get("max_depth_m")   # tags of points farther than this fade out (a route's far corners clutter)
        alpha = {aid: fades([bool(rows.get(f) and rows[f]["a"].get(aid, {}).get("in") and not rows[f]["a"][aid]["occ"]
                                  and (far is None or rows[f]["a"][aid]["z"] <= far))
                             for f in range(1, n + 1)]) for aid in a["anchors"]}
        ctx["anchors"] = {"res": a["res"], "meta": a["anchors"], "rows": rows, "alpha": alpha}
    if spec.get("counter"):
        ow = _load(rel(spec["counter"]["from"]))
        ctx["counter"] = {"rows": ow["per_frame"], "mode": spec["counter"].get("mode", "left")}
    notes = []
    for fn in spec.get("footnotes", []):
        if "claim" in fn:
            c = _claims(script).get(fn["claim"])
            if c is None:
                raise SystemExit(f"footnote claim {fn['claim']!r} not in the script's claims")
            bad = claim_problems(c)
            if bad:
                raise SystemExit(f"claim {fn['claim']}: {', '.join(bad)}")
            text = claim_note(c)
        else:
            text = fn["text"]
        a, b = fn.get("frames", [1, 10 ** 9])
        notes.append((a, b, text))
    ctx["footnotes"] = notes
    if spec.get("minimap"):
        mm = spec["minimap"]
        rooms = _load(rel(mm["rooms"]))
        walls = rooms.get("walls")
        if isinstance(walls, str):
            walls = _load(os.path.join(os.path.dirname(rel(mm["rooms"])), walls))["walls"]
        center = _load(rel(mm["plan"]))["center"] if mm.get("plan") else None
        img, t = plan_image(rooms["rooms"], 600, walls, ctx["fonts"])
        ctx["minimap"] = {"img": img, "t": t, "rooms": rooms["rooms"], "center": center,
                          "affine": mm.get("world_to_plan")}
    return ctx


def compose(spec_path, force=False, only=None):
    from PIL import Image
    spec_path = os.path.abspath(spec_path)
    base = os.path.dirname(spec_path)
    spec = _load(spec_path)
    rel = lambda p: p if os.path.isabs(p) else os.path.join(base, p)
    ctx = context(spec, base)
    src, dst = rel(spec["frames"]), rel(spec["out"])
    if os.path.normcase(os.path.dirname(src)) == os.path.normcase(os.path.dirname(dst)):
        raise SystemExit("out must be another folder than frames (the rendered frames are never overwritten)")
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    n, done, skipped = 1, 0, 0
    while os.path.exists(src % n):
        if only and n not in only:
            n += 1
            continue
        out = dst % n
        if not force and os.path.exists(out) and os.path.getmtime(out) >= max(os.path.getmtime(src % n), os.path.getmtime(spec_path)):
            skipped += 1
        else:
            img = Image.open(src % n).convert("RGBA")
            img.alpha_composite(build_layer(img.size, n, ctx))
            img.convert("RGB").save(out)
            done += 1
        n += 1
    if n == 1:
        raise SystemExit(f"no frames at {src % 1}")
    print(f"overlay: {done} frames drawn, {skipped} up to date, {n - 1} in all -> {os.path.dirname(dst)}")


# ================================================================================================ selftests
def _cam_looking_north(res, lens=50.0, shift_x=0.0, shift_y=0.0):
    # camera at (0, -10, 0) looking along +y with +z up: local X -> world X, local Y -> world Z, local Z -> world -Y
    return {"matrix": [[1, 0, 0, 0], [0, 0, -1, -10], [0, 1, 0, 0], [0, 0, 0, 1]], "lens": lens, "sensor": 36.0,
            "res": list(res), "shift_x": shift_x, "shift_y": shift_y}


def selftest():
    from PIL import Image
    near = lambda a, b, e=1e-6: abs(a - b) < e
    cam = _cam_looking_north((1920, 1080))
    u, v, z = camera_view((0, 0, 0), cam)
    assert near(u, 0.5) and near(v, 0.5) and near(z, 10.0), (u, v, z)
    u, v, z = camera_view((1, 0, 0), cam)
    assert near(u, 0.5 + 0.1 / 0.72), u                      # 36 mm sensor / 50 mm lens = 0.72 at unit depth
    u, v, z = camera_view((0, 0, 1), cam)
    assert near(v, 0.5 + 0.1 / 0.405), v                     # the short side: 0.72 x 1080 / 1920
    assert near(to_pixels(u, v, (1920, 1080))[1], (1 - v) * 1080)
    u, v, _ = camera_view((0, 0, 0), _cam_looking_north((1920, 1080), shift_x=0.1))
    assert near(u, 0.4), u                                    # shift moves the frame right, the point left
    u, v, _ = camera_view((0, 0, 1), _cam_looking_north((1080, 1920)))
    assert near(v, 0.5 + 0.1 / 0.72), v                      # upright: the long side is vertical
    assert camera_view((0, -20, 0), cam)[2] < 0 and not in_frame(*camera_view((0, -20, 0), cam))
    assert len(mat_inv(cam["matrix"])) == 4 and near(mat_apply(mat_inv(cam["matrix"]), (0, -10, 0))[2], 0.0)
    # occlusion: a wall between the camera and the point hides it; moved aside it does not
    eye, p = (0, -10, 0), (0, 5, 0)
    assert occluded_by_boxes(eye, p, [((-1, -1, -1), (1, 0, 1))])
    assert not occluded_by_boxes(eye, p, [((3, -1, -1), (5, 0, 1))])
    assert not occluded_by_boxes(eye, p, [((-1, 5.01, -1), (1, 7, 1))])   # behind the point
    assert not occluded_by_boxes(eye, (0, 5, 0), [((-1, 4.98, -1), (1, 5.5, 1))])  # the point's own surface (eps)
    # fades never pop
    a = fades([0, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 0, 0, 1, 1, 0], n=6)
    assert a[0] == 0 and near(a[1], 1 / 6) and a[7] == 1.0 and near(a[14], 1 / 6) and a[15] == 0
    assert max(a[17:19]) <= 1 / 6 + 1e-9                      # a two-frame flicker stays faint
    assert all(abs(x - y) <= 1 / 6 + 1e-9 for x, y in zip(a, a[1:]))
    edge = fades([1] * 12 + [0] + [1] * 3)          # the shot's ends are cuts: no fade there, only round the gap
    assert edge[0] == 1.0 and near(edge[11], 1 / 6) and edge[12] == 0 and near(edge[13], 1 / 6) and near(edge[15], 0.5)
    # rooms and the plan transform used by the builders: P(x, y) = (x - cx, cy - y)
    rooms = [{"name": "거실", "rect": [0, 0, 5, 4]}, {"name": "안방", "poly": [[5, 0], [9, 0], [9, 4], [5, 4]]}]
    assert room_at((2, 2), rooms) == "거실" and room_at((6, 1), rooms) == "안방" and room_at((20, 1), rooms) is None
    cx, cy = 4.5, 2.0
    assert world_to_plan((6 - cx, cy - 1), (cx, cy)) == (6, 1)
    assert world_to_plan((1, 2), affine=[[1, 0, 3], [0, -1, 4]]) == (4, 2)
    # claims and their footnote
    c = {"text": "9분", "mode": "도보", "from": "2번 출구", "to": "정문", "value": "9분", "source": "카카오맵 도보 경로",
         "date": "2026-12-06"}
    assert claim_problems(c) == [] and claim_note(c) == "※ 도보 2번 출구→정문 · 카카오맵 도보 경로 기준 · 2026-12-06"
    assert claim_problems({**c, "source": ""}) == ["source"] and "mode" in claim_problems({**c, "mode": "택시"})[0]
    pl = {**c, "mode": "철도", "planned": {"target_year": 2031, "by": "국토교통부"}}
    assert "예정: 국토교통부 발표, 2031년 개통 목표" in claim_note(pl) and claim_problems({**c, "planned": {}})
    # fonts: a Windows font is refused
    for bad in (r"C:\Windows\Fonts\malgun.ttf", "D:/x/malgunbd.ttf"):
        try:
            refuse_system_font(bad)
            raise AssertionError("a system font passed")
        except SystemExit:
            pass
    fonts = Fonts(allow_default=True) if not (os.environ.get("FILM_FONT_CAPTION") or os.environ.get("FILM_FONT_BOLD")) else Fonts()
    # drawing: two tags on one point do not overlap, keep out of the caption band, the anchor dot is red
    size = (960, 540)
    items = tag_boxes([{"xy": (480, 300), "label": "Station exit 2"}, {"xy": (482, 302), "label": "Gate 1", "badge": "유상"},
                       {"xy": (900, 500), "label": "Right edge"}], size, fonts, 0.2)
    b = [it["box"] for it in items]
    for i in range(len(b)):
        for j in range(i + 1, len(b)):
            assert not (b[i][0] < b[j][2] and b[j][0] < b[i][2] and b[i][1] < b[j][3] and b[j][1] < b[i][3]), b
    assert all(x[3] <= size[1] * 0.8 and x[2] <= size[0] and x[0] >= 0 for x in b), b
    layer = Image.new("RGBA", size, (0, 0, 0, 0))
    draw_tags(layer, items, fonts)
    assert layer.getpixel((480, 300))[:3] == RED and layer.getpixel((480, 300))[3] == 255
    box = items[0]["box"]
    assert layer.getpixel((int(box[0]) + 2, int((box[1] + box[3]) / 2)))[3] > 200        # the box is drawn
    layer2 = Image.new("RGBA", size, (0, 0, 0, 0))
    draw_tags(layer2, [{**items[0], "alpha": 0.5}], fonts)
    assert 100 < layer2.getpixel((480, 300))[3] < 160                                     # half faded
    draw_footnotes(layer, [claim_note(c).replace("→", "->")], fonts, 0.2)
    assert any(layer.getpixel((x, y))[3] for x in range(700, 940) for y in range(400, 432))
    rec = {"left_m": 320.0, "left_min": 4.1, "next_turn": {"direction": "right", "in_m": 40.0}}
    assert counter_text(rec, {"left_m": 549.0, "left_min": 7.0}, "left")[1] == "도보 약 5분"
    assert counter_text(rec, {"left_m": 549.0, "left_min": 7.0}, "elapsed") == ("걸은 거리 229 m", "도보 2분 54초")
    panel = draw_counter(layer, rec, rec, "left", fonts)
    assert panel == counter_box(size, rec, rec, "left", fonts)
    # a tag whose point is under the counter panel steps right of it
    t = tag_boxes([{"xy": (panel[0] + 5, panel[3] + 10), "label": "역"}], size, fonts, 0.2, [panel])[0]["box"]
    assert t[0] >= panel[2] or t[1] >= panel[3], (t, panel)
    # a footnote wider than an upright frame wraps instead of running off its left edge
    narrow = Image.new("RGBA", (270, 480), (0, 0, 0, 0))
    draw_footnotes(narrow, ["※ 도보 출발지 이름이 아주 긴 출구→도착지 이름이 아주 긴 정문 · 카카오맵 길찾기(도보) 기준 · 2026-12-06"],
                   fonts, 0.2)
    assert not any(narrow.getpixel((x, y))[3] for x in range(0, 3) for y in range(0, 480))
    rows_used = {y for y in range(480) if any(narrow.getpixel((x, y))[3] for x in range(0, 270, 2))}
    assert max(rows_used) - min(rows_used) > 14, "expected more than one line"
    assert layer.getpixel((int(540 * 0.03) + 3, int(540 * 0.03) + 30))[3] > 150
    plan, t = plan_image(rooms, 300, [{"x0": 4.9, "y0": 0, "x1": 5.1, "y1": 3}], fonts)
    assert plan.getpixel(tuple(map(int, t((5.0, 1.5)))))[:3] == (40, 46, 58)             # the wall
    draw_minimap(layer, plan, t, (6, 1), 0.0, room_at((6, 1), rooms), fonts)
    print("overlay selftest ok (font: %s)" % (fonts.paths[False] or "Pillow default, glyphs not checked"))


def blender_selftest():
    """Inside Blender: the pure camera_view equals Blender's world_to_camera_view, and the recorder's ray cast hides a
    point behind a cube but not one beside it."""
    import random
    import tempfile

    import bpy
    from bpy_extras.object_utils import world_to_camera_view
    from mathutils import Matrix, Vector

    for o in list(bpy.data.objects):
        bpy.data.objects.remove(o, do_unlink=True)
    scene = bpy.context.scene
    rnd = random.Random(3)
    for res, shift in (((1920, 1080), (0.0, 0.0)), ((1080, 1920), (0.05, -0.06)), ((960, 540), (-0.1, 0.02))):
        scene.render.resolution_x, scene.render.resolution_y, scene.render.resolution_percentage = *res, 100
        cd = bpy.data.cameras.new("c")
        cd.lens, cd.sensor_width, cd.sensor_fit, cd.shift_x, cd.shift_y = 28.0, 36.0, "AUTO", *shift
        cam = bpy.data.objects.new("cam", cd)
        scene.collection.objects.link(cam)
        cam.location = (rnd.uniform(-5, 5), rnd.uniform(-30, -20), rnd.uniform(1, 8))
        cam.rotation_euler = (math.radians(80), 0, math.radians(rnd.uniform(-20, 20)))
        bpy.context.view_layer.update()
        m = [list(r) for r in cam.matrix_world]
        pc = {"matrix": m, "lens": 28.0, "sensor": 36.0, "res": list(res), "shift_x": shift[0], "shift_y": shift[1]}
        for _ in range(20):
            p = Vector((rnd.uniform(-10, 10), rnd.uniform(-5, 20), rnd.uniform(-2, 10)))
            b = world_to_camera_view(scene, cam, p)
            u, v, z = camera_view(tuple(p), pc)
            assert abs(b.x - u) < 1e-5 and abs(b.y - v) < 1e-5 and abs(b.z - z) < 1e-4, (res, tuple(b), (u, v, z))
        bpy.data.objects.remove(cam, do_unlink=True)
    scene.render.resolution_x, scene.render.resolution_y = 960, 540
    cd = bpy.data.cameras.new("c2")
    cam = bpy.data.objects.new("cam2", cd)
    scene.collection.objects.link(cam)
    cam.matrix_world = Matrix(((1, 0, 0, 0), (0, 0, -1, -10), (0, 1, 0, 0), (0, 0, 0, 1)))
    bpy.ops.mesh.primitive_cube_add(size=2, location=(0, -2, 0))
    bpy.context.active_object.name = "wall"
    bpy.ops.mesh.primitive_cube_add(size=0.6, location=(-3, 5, 0))   # off the wall's line of sight
    bpy.context.active_object.name = "target"
    bpy.context.view_layer.update()
    rec = Recorder(scene, cam, [{"id": "behind", "label": "behind", "at": (0, 5, 0)},
                                {"id": "beside", "label": "beside", "at": (4, 5, 0)},
                                {"id": "own", "label": "own", "obj": "target", "offset": (0, 0, 0)}])
    row = rec.capture(1)
    assert row["a"]["behind"]["occ"] and row["a"]["behind"]["in"], row
    assert not row["a"]["beside"]["occ"] and row["a"]["beside"]["in"], row
    assert not row["a"]["own"]["occ"], row                 # its own faces round its centre do not hide it
    rec.ignore.add("wall")
    assert not rec.capture(2)["a"]["behind"]["occ"]       # an ignored object hides nothing
    with tempfile.TemporaryDirectory() as tmp:
        data = _load(rec.save(os.path.join(tmp, "a.json")))
    assert data["frames"] == 2 and data["res"] == [960, 540] and data["anchors"]["own"]["kind"] == "plain"
    # (4, 5, 0) from (0, -10, 0) at the default 50 mm / 36 mm: u = 0.5 + (4 / 15) / 0.72
    assert abs(data["per_frame"][0]["a"]["beside"]["xy"][0] - (0.5 + 4 / 15 / 0.72) * 960) < 0.2, data["per_frame"][0]
    print("overlay blender selftest ok")


def main(argv):
    import argparse
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd")
    c = sub.add_parser("compose", help="draw the 2D layer onto every frame of a shot")
    c.add_argument("spec")
    c.add_argument("--force", action="store_true")
    c.add_argument("--only", help="comma-separated frame numbers")
    p = sub.add_parser("plan", help="the minimap picture of a rooms.json")
    p.add_argument("rooms")
    p.add_argument("--out", required=True)
    p.add_argument("--size", type=int, default=600)
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args(argv)
    if a.selftest:
        return selftest()
    if a.cmd == "compose":
        compose(a.spec, a.force, {int(x) for x in a.only.split(",")} if a.only else None)
    elif a.cmd == "plan":
        rooms = _load(a.rooms)
        walls = rooms.get("walls")
        if isinstance(walls, str):
            walls = _load(os.path.join(os.path.dirname(os.path.abspath(a.rooms)), walls))["walls"]
        img, _ = plan_image(rooms["rooms"], a.size, walls, Fonts())
        img.save(a.out)
        print(a.out, img.size)
    else:
        ap.error("give a command or --selftest")


if __name__ == "__main__":
    try:
        import bpy  # noqa: F401
        in_blender = True
    except ImportError:
        in_blender = False
    if in_blender:
        args = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
        if "--selftest" in args:
            blender_selftest()
    else:
        for stream in (sys.stdout, sys.stderr):
            stream.reconfigure(encoding="utf-8", errors="replace")
        main(sys.argv[1:])
