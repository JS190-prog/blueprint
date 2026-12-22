"""Read a flat's plan, tell its rooms apart, and stage every one of them for a photograph.

Nothing here knows a particular flat. The rooms come from walls.json and plan.json (walls, openings, furniture): what the walls and
the doors close off is a room, what stands in it says which kind it is. Ceilings, curtains, stone wall, lamps, fittings, clothes,
towels and the camera are then placed from the room's own sizes. tools/stagekit.py makes the pieces.

A unit's builder can call it (houses/apartment/photo.py does), or it is run over a builder that knows nothing of it, whose files
are only read:

  blender -b --factory-startup --python-exit-code 1 -P tools/staging.py -- houses/<unit>/build.py --list
  blender -b --factory-startup --python-exit-code 1 -P tools/staging.py -- houses/<unit>/build.py room_living room_bath1 --res 1920x1080 --samples 128 --out <dir>

  no shot names: every room_* shot. --list: the rooms and shots, nothing rendered. Other options go on to the builder.
  --spec official            only furniture and loose things; everything fixed to the building stays as the plan has it
  --spec cove=off,art=off    single items (the names are in ITEMS); the same in plan.json: "spec": {"cove": false} or "spec": "official"
  --soft <dir>               sewn sofas and beds (tools/softkit.py) to use instead of the builder's own; default ~/.blueprint/soft; one in the temp folder is refused
  --wind <m/s>               the curtains billow as at an open window (tools/wind.py; 1.5 is a light draught). Off by default
  --check-json <abs path>    write the staging findings as Blueprint issues

The command exits 1 before rendering if CHECK staging finds anything, also with --list.

What was added that the plan does not have is printed and written to <out>/staging.json, fixed things apart from loose ones: a
presale film has to say which is which.
"""
import json
import math
import os
import sys
import tempfile
from collections import deque

import bmesh
import bpy
import numpy as np
from mathutils import Vector

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lookkit  # noqa: E402
import wind  # noqa: E402
from stagekit import WARM, Kit  # noqa: E402

CELL = 0.03
# name: (fixed to the building or loose, what a caption calls it)
ITEMS = {
    "finishes": ("fixed", "바닥·벽지·도어 마감"), "cove": ("fixed", "우물천장·간접조명"), "stone_wall": ("fixed", "거실 아트월"), "tv_cabinet": ("fixed", "벽 부착 거실장"),
    "kitchen_top": ("fixed", "주방 상부장 윗막이"), "kitchen_tile": ("fixed", "주방 벽 타일"), "bath_tile": ("fixed", "욕실 타일"), "bath_fittings": ("fixed", "욕실 위생도기·수전·거울장"), "open_closet": ("fixed", "오픈형 드레스룸 시스템장"),
    "wardrobe": ("fixed", "붙박이장 도어"), "sink": ("fixed", "언더 싱크볼"), "entrance_tile": ("fixed", "현관 바닥 타일"), "shoe_cabinet": ("fixed", "띄움 시공 신발장"), "laundry_shelf": ("fixed", "세탁실 선반"),
    "curtains": ("loose", "커튼"), "bedding": ("loose", "침구·소파 쿠션"), "cloth": ("loose", "가구 패브릭"), "tv": ("loose", "TV"), "rug": ("loose", "러그"), "lamps": ("loose", "스탠드 조명"),
    "art": ("loose", "액자"), "plants": ("loose", "화분"), "fridge": ("loose", "냉장고·냉장고장"), "appliances": ("loose", "세탁기·건조기"), "styling": ("loose", "소품"),
}
# what a builder has to define for staging: the apartment's and every unit builder copied from it (or from one of those) do
NEEDS = ("scene", "PLAN", "WALLS", "PARTS", "STAGE", "SHOT", "OPTS", "ASSETS", "M", "H", "P", "CX", "CY", "snap", "box", "cyl", "link", "_obj", "inp", "principled",
         "textured", "glass", "place", "model_src", "rect_frame", "interior", "sun", "aim_sun", "bg", "INTERIOR", "ceiling", "extrude_rects")
DIR = {"+x": (1, 0), "-x": (-1, 0), "+y": (0, 1), "-y": (0, -1)}
AISLE = 0.25  # the share of a kept island's aisle floor the kitchen's camera must see (sampled points, nothing in front)
MAIN = {"bedroom": ("bed",), "living": ("sofa", "tv_console", "coffee_table", "side_table", "dining_table", "chair", "armchair")}  # what such a room is shown for
WHOLE = {"vanity": 2.0, "washer": 2.0, "bed": 1.0, "bathtub": 1.5, "sofa": 1.5, "toilet": 1.2, "wardrobe": 1.0, "shower": 0.8, "dining_table": 0.8, "tv_console": 0.6, "desk": 0.6}
WET = ("toilet", "bathtub", "shower")


def read_spec(plan, option=None):
    """Which items are on: all of them, less what plan.json's "spec" and then --spec turn off."""
    on = {k: True for k in ITEMS}

    def apply(s):
        if not s:
            return
        if isinstance(s, str):
            for part in s.split(","):
                k, _, v = part.strip().partition("=")
                if k == "official":
                    on.update({q: False for q, (fixed, _) in ITEMS.items() if fixed == "fixed"})
                elif k != "full":
                    apply({k: v.lower() not in ("off", "false", "0", "no")})
            return
        for k, v in s.items():
            if k.startswith("_"):
                continue
            if k not in on:
                raise SystemExit(f"staging: no item {k!r}; there are {', '.join(ITEMS)}, and official")
            on[k] = bool(v)
    apply(plan.get("spec"))
    apply(option if isinstance(option, str) else None)
    return on


# ---------------------------------------------------------------- reading the plan
def kind_of(f):
    """A piece's kind as the rooms are told apart by: a curved or a corner sofa is a sofa."""
    return "sofa" if "sofa" in f["type"] else f["type"]


def rect_of(f):
    if "x0" in f:
        return f["x0"], f["x1"], f["y0"], f["y1"]
    if "wall" in f:  # hung on a wall: "wall": [the axis across it, where its face is, the way it faces], "at": along it
        ax, c, s = f["wall"]
        across, along = tuple(sorted((c, c + s * f.get("d", 0.05)))), (f["at"] - f.get("w", 0.6) / 2, f["at"] + f.get("w", 0.6) / 2)
        return (*across, *along) if ax == "x" else (*along, *across)
    (x, y), t = f["at"], f["type"]
    r = f.get("r") or {"chair": 0.23, "nightstand": 0.22, "washer": 0.31, "toilet": 0.36, "armchair": 0.42, "office_chair": 0.33, "stool": 0.22}.get(t, 0.2)
    return x - r, x + r, y - r, y + r


def over(a, b, gap=0.0):
    return min(a[1], b[1]) - max(a[0], b[0]) > -gap and min(a[3], b[3]) - max(a[2], b[2]) > -gap


class Room(dict):
    """kind, name, label, rect (x0, x1, y0, y1: the open rectangle round what stands in it), items, windows."""
    __getattr__ = dict.__getitem__


class Layout:
    def __init__(self, plan, walls, snap, H):
        self.plan, self.walls, self.H = plan, walls["walls"], H
        self.items = [f for f in plan["furniture"]]
        self.openings = [dict(o, **snap(o)) for o in plan["openings"]]
        rs = self.walls + walls["floor"]
        self.x0, self.y0 = min(r["x0"] for r in rs) - 0.3, min(r["y0"] for r in rs) - 0.3
        self.nx, self.ny = (int((max(r[b] for r in rs) + 0.3 - a) / CELL) + 1 for a, b in ((self.x0, "x1"), (self.y0, "y1")))
        solid, floor = np.zeros((self.ny, self.nx), bool), np.zeros((self.ny, self.nx), bool)
        for r in self.walls:
            solid[self.cells(r["x0"], r["x1"], r["y0"], r["y1"], 0.004)] = True
        for r in walls["floor"]:
            floor[self.cells(r["x0"], r["x1"], r["y0"], r["y1"])] = True
        for o in self.openings:
            solid[self.cells(o["x0"], o["x1"], o["y0"], o["y1"], 0.02)] = True
        self.label = self.split(~solid)
        for k in range(1, self.label.max() + 1):  # what is not floor is outside, what is tiny is a trace's leftover
            m = self.label == k
            if m.sum() * CELL * CELL < 0.5 or floor[m].mean() < 0.6:
                self.label[m] = 0
        self.rooms = self.name_rooms()

    def cells(self, x0, x1, y0, y1, grow=0.0):
        q = [int(round((v - o) / CELL)) for v, o in ((y0 - grow, self.y0), (y1 + grow, self.y0), (x0 - grow, self.x0), (x1 + grow, self.x0))]
        return slice(max(q[0], 0), max(q[1], 0)), slice(max(q[2], 0), max(q[3], 0))

    def split(self, free, slit=4):
        """Label the rooms. A traced plan has slits of a few centimetres beside its doors: they do not join two rooms."""
        def shrink(m):
            for ax in (0, 1):
                acc = m.copy()
                for k in range(1, slit + 1):
                    for way in (k, -k):
                        acc &= np.roll(m, way, ax)
                m = acc
            return m
        lab = self.flood(shrink(free))
        for _ in range(3 * slit):  # back out to the walls
            for ax, way in ((0, 1), (0, -1), (1, 1), (1, -1)):
                n = np.roll(lab, way, ax)
                lab = np.where((lab == 0) & free, n, lab)
        return lab

    @staticmethod
    def flood(free):
        lab, n = np.zeros(free.shape, np.int32), 0
        todo = free.copy()
        ny, nx = free.shape
        for sy, sx in zip(*np.nonzero(free)):
            if not todo[sy, sx]:
                continue
            n += 1
            todo[sy, sx] = False
            q = deque([(sy, sx)])
            while q:
                y, x = q.popleft()
                lab[y, x] = n
                for v, u in ((y + 1, x), (y - 1, x), (y, x + 1), (y, x - 1)):
                    if 0 <= v < ny and 0 <= u < nx and todo[v, u]:
                        todo[v, u] = False
                        q.append((v, u))
        return lab

    def at(self, x, y):
        i, j = int((y - self.y0) / CELL), int((x - self.x0) / CELL)
        return int(self.label[i, j]) if 0 <= i < self.ny and 0 <= j < self.nx else 0

    def home(self, r):
        """The room a rectangle stands in: the label most of its cells have."""
        m = self.label[self.cells(*r)]
        m = m[m > 0]
        return int(np.bincount(m).argmax()) if m.size else 0

    def grow(self, seed, label, share=0.88):
        """The rectangle round `seed` that is this room's: each side runs out until a wall takes more than a little of it."""
        s = self.cells(*seed)
        y0, y1, x0, x1 = s[0].start, s[0].stop, s[1].start, s[1].stop
        m, going = self.label == label, [True] * 4
        while any(going):
            for k in range(4):
                if not going[k]:
                    continue
                line = (m[y0 - 1, x0:x1], m[y1, x0:x1], m[y0:y1, x0 - 1], m[y0:y1, x1])[k]
                if line.size and line.mean() >= share:
                    y0, y1, x0, x1 = y0 - (k == 0), y1 + (k == 1), x0 - (k == 2), x1 + (k == 3)
                else:
                    going[k] = False
        r = [self.x0 + x0 * CELL, self.x0 + x1 * CELL, self.y0 + y0 * CELL, self.y0 + y1 * CELL]
        cx, cy = (r[0] + r[1]) / 2, (r[2] + r[3]) / 2
        for k, (d, v) in enumerate((((-1, 0), r[0]), ((1, 0), r[1]), ((0, -1), r[2]), ((0, 1), r[3]))):  # to the wall's own face, not the grid's
            edge = [h for t in np.linspace(0.1, 0.9, 9) for h in [self.hit((cx, r[2] + (r[3] - r[2]) * t) if d[0] else (r[0] + (r[1] - r[0]) * t, cy), d)] if h]
            near = [(cx + d[0] * h if d[0] else cy + d[1] * h) for h in edge]
            near = [q for q in near if abs(q - v) < 0.1]
            if near:
                r[k] = sorted(near)[len(near) // 2]
        return tuple(r)

    def hit(self, p, d, most=9.0):
        """Metres from p along d to the nearest wall face; None when a door or a window comes first or there is nothing."""
        def first(rects):
            best = most
            for r in rects:
                if d[0]:
                    if r["y0"] < p[1] < r["y1"]:
                        t = (r["x0"] - p[0]) if d[0] > 0 else (p[0] - r["x1"])
                        best = min(best, t if t > -1e-6 else (0.0 if r["x0"] < p[0] < r["x1"] else best))
                elif r["x0"] < p[0] < r["x1"]:
                    t = (r["y0"] - p[1]) if d[1] > 0 else (p[1] - r["y1"])
                    best = min(best, t if t > -1e-6 else (0.0 if r["y0"] < p[1] < r["y1"] else best))
            return best
        w, o = first(self.walls), first(self.openings)
        return w if w < most and w <= o + 1e-6 else None

    def faces(self, label):
        """Every run of wall this room looks at: dict(n = the way it looks, c = its line, a0, a1 along it)."""
        out = []
        for w in self.walls:
            for n in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                c = w[("x" if n[0] else "y") + ("1" if n[0] + n[1] > 0 else "0")]
                lo, hi = (w["y0"], w["y1"]) if n[0] else (w["x0"], w["x1"])
                k = max(1, int((hi - lo) / CELL))
                run = None
                for i in range(k + 1):
                    a, b = lo + (hi - lo) * i / k, lo + (hi - lo) * (i + 1) / k
                    q = (a + b) / 2
                    here = i < k and self.at(*((c + n[0] * 0.026, q) if n[0] else (q, c + n[1] * 0.026))) == label
                    if here:
                        run = (run[0], b) if run else (a, b)
                    elif run:
                        out.append(dict(n=n, c=c, a0=run[0], a1=run[1]))
                        run = None
        out.sort(key=lambda f: (f["n"], round(f["c"], 2), f["a0"]))
        merged = []
        for f in out:
            g = merged[-1] if merged else None
            if g and g["n"] == f["n"] and abs(g["c"] - f["c"]) < 0.012 and f["a0"] - g["a1"] < 0.045:
                g["a1"], g["c"] = max(g["a1"], f["a1"]), max(g["c"], f["c"]) if f["n"][0] + f["n"][1] > 0 else min(g["c"], f["c"])
            else:
                merged.append(dict(f))
        return merged

    def windows(self, label, rect):
        """Windows of this room inside its rectangle: line of the wall's inner face, extent, which way in is."""
        out = []
        for o in self.openings:
            if o["kind"] not in ("window", "glazing", "slider") or o.get("grille"):
                continue
            ax = o["axis"]
            a0, a1, b0, b1 = (o["x0"], o["x1"], o["y0"], o["y1"]) if ax == "x" else (o["y0"], o["y1"], o["x0"], o["x1"])
            m = (a0 + a1) / 2
            for s, c in ((1, b1), (-1, b0)):
                p = (m, c + s * 0.09) if ax == "x" else (c + s * 0.09, m)
                if self.at(*p) == label and rect[0] - 0.1 < p[0] < rect[1] + 0.1 and rect[2] - 0.1 < p[1] < rect[3] + 0.1:
                    q = [self.hit((t, c + s * 0.5) if ax == "x" else (c + s * 0.5, t), (0, -s) if ax == "x" else (-s, 0)) for t in (a0 - 0.1, a1 + 0.1)]
                    q = [c + s * (0.5 - h) for h in q if h is not None and abs(h - 0.5) < 0.12]  # the room's face beside it
                    if q:
                        c = max(q) if s > 0 else min(q)
                    out.append(dict(axis=ax, a0=a0, a1=a1, c=c, s=s, sill=o.get("sill", 0.0), name=o.get("name", "")))
        return sorted(out, key=lambda w: w["a0"] - w["a1"])

    def name_rooms(self):
        by = {}
        for f in self.items:
            k = self.home(rect_of(f))
            if k:
                by.setdefault(k, []).append(f)
        shelves = {}
        for b in self.plan.get("boxes", []):
            if b["name"].startswith("dress"):
                shelves.setdefault(self.home(rect_of(b)), []).append(dict(b, type="wardrobe"))
        rooms, count = [], {}

        def add(kind, label, seed, items, **kw):
            count[kind] = count.get(kind, 0) + 1
            rect = kw.pop("rect", None) or self.grow(seed, label)
            rooms.append(Room(kind=kind, name=f"{kind}{count[kind]}", label=label, rect=rect, items=items, seed=seed, windows=self.windows(label, rect), **kw))

        def hull(fs):
            r = [rect_of(f) for f in fs]
            return min(q[0] for q in r), max(q[1] for q in r), min(q[2] for q in r), max(q[3] for q in r)

        def inner(r):  # a seed the room can grow from: the middle of what stands there, off the walls it touches
            cx, cy = (r[0] + r[1]) / 2, (r[2] + r[3]) / 2
            return cx - 0.06, cx + 0.06, cy - 0.06, cy + 0.06

        def round_(k, main):  # the room's widest open rectangle, unless what it is for stands elsewhere in it (a utility room open to
            # the outdoor unit's): then the rectangle round that
            r = self.middle(k, True)
            if any(over(rect_of(f), r) for f in main):
                return r
            h = hull(main)
            return self.grow((h[0] + 0.05, h[1] - 0.05, h[2] + 0.05, h[3] - 0.05), k)

        for k in sorted(set(by) | set(shelves) - {0}):
            fs = by.get(k, [])
            t = {kind_of(f) for f in fs}
            of = lambda *names: [f for f in fs if kind_of(f) in names]
            if t & set(WET) or t & {"vanity"} and not t & {"bed", "sofa"}:
                add("bath" if t & set(WET) else "powder", k, self.middle(k), fs, rect=round_(k, of(*WET, "vanity")))
            elif "washer" in t:
                add("laundry", k, self.middle(k), fs, rect=round_(k, of("washer")))
            elif t & {"bed"}:
                for b in of("bed"):
                    r = self.grow(inner(rect_of(b)), k)
                    add("bedroom", k, rect_of(b), [f for f in fs if over(rect_of(f), r)], rect=r)
            elif "sofa" in t:
                for s in of("sofa"):
                    near = [s] + [f for f in of("tv_console", "coffee_table") if math.dist(inner(rect_of(f))[::2], inner(rect_of(s))[::2]) < 5]
                    h = hull(near)
                    r = self.grow((h[0] + 0.12, h[1] - 0.12, h[2] + 0.12, h[3] - 0.12), k)
                    add("living", k, h, [f for f in fs if over(rect_of(f), r)], rect=r)
            elif fs and t <= {"wardrobe", "model", "rug", "console", "plant"} and "wardrobe" in t or k in shelves:
                add("dressing", k, self.middle(k), of("wardrobe") + shelves.get(k, []), rect=self.middle(k, True))
        for o in self.openings:
            if o["kind"] == "entrance":
                self.entrance(o, add)
        return rooms

    def middle(self, label, whole=False):
        """The middle of a closed room; or, whole, its largest open rectangle."""
        ys, xs = np.nonzero(self.label == label)
        best = None
        for q in (0.5, 0.35, 0.65):
            for p in (0.5, 0.35, 0.65):
                i, j = int(np.quantile(ys, q)), int(np.quantile(xs, p))
                if self.label[i, j] != label:
                    continue
                x, y = self.x0 + (j + 0.5) * CELL, self.y0 + (i + 0.5) * CELL
                seed = (x - 0.05, x + 0.05, y - 0.05, y + 0.05)
                if not whole:
                    return seed
                r = self.grow(seed, label, 0.8)
                if best is None or (r[1] - r[0]) * (r[3] - r[2]) > (best[1] - best[0]) * (best[3] - best[2]):
                    best = r
        return best

    def entrance(self, o, add):
        ax = o["axis"]
        a0, a1, b0, b1 = (o["x0"], o["x1"], o["y0"], o["y1"]) if ax == "x" else (o["y0"], o["y1"], o["x0"], o["x1"])
        for s, c in ((1, b1), (-1, b0)):
            p = lambda a, t: (a, c + s * t) if ax == "x" else (c + s * t, a)
            k = self.at(*p((a0 + a1) / 2, 0.2))
            if not k:
                continue
            tiled = next((f for f in self.plan.get("floors", []) if "entr" in f["name"] or "현관" in f["name"]), None)
            taken = [rect_of(f) for f in self.items if f["type"] in ("wardrobe", "console")] + [rect_of(b) for b in self.plan.get("boxes", [])]

            def reach(way, most):  # beside the door, until a wall or a cabinet
                t = 0.0
                while t < most:
                    q = p((a0 if way < 0 else a1) + way * (t + CELL), 0.45)
                    if self.at(*q) != k or any(r[0] < q[0] < r[1] and r[2] < q[1] < r[3] for r in taken):
                        break
                    t += CELL
                return t
            deep = 0.0
            while deep < 1.25 and self.at(*p((a0 + a1) / 2, deep + CELL)) == k:
                deep += CELL
            lo, hi = a0 - reach(-1, 0.6), a1 + reach(1, 0.45)
            if tiled:
                r = (tiled["x0"], tiled["x1"], tiled["y0"], tiled["y1"])
            else:
                q = sorted((c, c + s * deep))
                r = (lo, hi, *q) if ax == "x" else (*q, lo, hi)
            close = [f for f in self.items if f["type"] == "wardrobe" and over(rect_of(f), r, 0.2)] + [dict(b, type="wardrobe") for b in self.plan.get("boxes", []) if "shoe" in b["name"]]
            add("entrance", k, r, close, rect=r, door=dict(axis=ax, a0=a0, a1=a1, c=c, s=s), tiled=bool(tiled))
            return

    def open_rect(self, room):
        """The room's rectangle without the wardrobes along its sides."""
        x0, x1, y0, y1 = room["rect"]
        for f in room["items"]:
            if f["type"] != "wardrobe":
                continue
            a = rect_of(f)
            if a[1] - a[0] >= a[3] - a[2]:
                if (a[1] - a[0]) < 0.45 * (x1 - x0):
                    continue
                y0, y1 = (max(y0, a[3]), y1) if (a[2] + a[3]) / 2 < (y0 + y1) / 2 else (y0, min(y1, a[2]))
            elif (a[3] - a[2]) >= 0.45 * (y1 - y0):
                x0, x1 = (max(x0, a[1]), x1) if (a[0] + a[1]) / 2 < (x0 + x1) / 2 else (x0, min(x1, a[0]))
        return x0, x1, y0, y1

    def fit(self, r, label):
        """A cabinet's rectangle as the plan has it, drawn back to the room where a side of it is inside a wall."""
        x0, x1, y0, y1 = r
        seen = lambda p: self.at(*p) == label
        mx, my = np.linspace(x0 + 0.05, x1 - 0.05, 9), np.linspace(y0 + 0.05, y1 - 0.05, 9)
        for _ in range(12):
            x0 += 0.03 * (np.mean([seen((x0 + 0.015, y)) for y in my]) < 0.5)
            x1 -= 0.03 * (np.mean([seen((x1 - 0.015, y)) for y in my]) < 0.5)
            y0 += 0.03 * (np.mean([seen((x, y0 + 0.015)) for x in mx]) < 0.5)
            y1 -= 0.03 * (np.mean([seen((x, y1 - 0.015)) for x in mx]) < 0.5)
        return (float(x0), float(x1), float(y0), float(y1)) if x1 - x0 > 0.25 and y1 - y0 > 0.25 else r

    def opens(self, r, label):
        """The way a cabinet standing in a room opens: the side with most open floor in front of it, long sides first."""
        best = (-1, (0, 1))
        for n in DIR.values():
            c = {(1, 0): r[1], (-1, 0): r[0], (0, 1): r[3], (0, -1): r[2]}[n]
            lo, hi = (r[2], r[3]) if n[0] else (r[0], r[1])
            free = np.mean([self.at(*((c + n[0] * t, a) if n[0] else (a, c + n[1] * t))) == label for a in np.linspace(lo + 0.05, hi - 0.05, 9) for t in (0.1, 0.3, 0.5)])
            free += 0.25 if hi - lo >= max(r[1] - r[0], r[3] - r[2]) - 0.01 else 0
            best = max(best, (free, n))
        return best[1]


def minus(rects, hole):
    out = []
    for a in rects:
        if not over(a, hole):
            out.append(a)
            continue
        x0, x1, y0, y1 = a
        hx0, hx1, hy0, hy1 = max(x0, hole[0]), min(x1, hole[1]), max(y0, hole[2]), min(y1, hole[3])
        out += [r for r in ((x0, x1, y0, hy0), (x0, x1, hy1, y1), (x0, hx0, hy0, hy1), (hx1, x1, hy0, hy1)) if r[1] - r[0] > 1e-4 and r[3] - r[2] > 1e-4]
    return out


def level(walls, most=0.03, keep=None):
    """Two strips that follow on along a wall with their faces a few millimetres apart: a step of the trace, not of the building, and
    a dark line up the wall in a photograph. The face set back comes forward to the other. A step over `most` (a column, a duct) stays,
    and so does one whose levelling would change `keep(walls)` (the openings are fitted to the wall ends)."""
    walls = [dict(w) for w in walls]
    was, moved = keep(walls) if keep else None, 0
    for run, side in (("x", "y"), ("y", "x")):
        lo, hi = run + "0", run + "1"
        for face, proud in ((side + "0", min), (side + "1", max)):
            changed = True
            while changed:
                changed = False
                for a in walls:
                    for b in walls:
                        if a is b or abs(a[hi] - b[lo]) > 0.012 or max(a[side + "1"] - a[side + "0"], b[side + "1"] - b[side + "0"]) > 0.75:
                            continue
                        if not 0.003 < abs(a[face] - b[face]) <= most or min(a[side + "1"], b[side + "1"]) - max(a[side + "0"], b[side + "0"]) < 0.04:
                            continue
                        v = proud(a[face], b[face])
                        w = a if a[face] != v else b
                        old, w[face] = w[face], v
                        if keep and keep(walls) != was:
                            w[face] = old
                            continue
                        changed, moved = True, moved + 1
    return walls, moved


def across_sink(plan):
    """The counters and islands across the aisle from the sink, as (name, gap, aisle, its rectangle): the aisle is where one stands at the run,
    the floor up to 0.4 m from its front, as far along as both go. Seen, it parts the island from the units; hidden behind the
    island, the two read as one block (84E, 2026-12-17)."""
    K = plan.get("kitchen")
    if not K or "sink" not in K:
        return []
    x0, x1, y0, y1 = K["run"]
    i = 0 if x1 - x0 >= y1 - y0 else 1  # the run's long axis; the sink is a place along it
    lo, hi = (y0, y1) if i == 0 else (x0, x1)
    out, seen = [], set()
    boxes = [dict(b, type="box") for b in plan.get("boxes", []) if any(w in b["name"] for w in ("peninsula", "island", "bar_"))]  # drawn as plain boxes
    for c in K.get("counters", []) + [f for f in plan.get("furniture", []) if "island" in f["type"]] + boxes:
        name = c["name"].split("_")[0] if c.get("type") == "box" else c.get("name") or c.get("type", "counter")
        if name in seen:  # a box counter's plinth, base and top are one piece
            continue
        q = rect_of(c)
        along, across = (q[0], q[1]) if i == 0 else (q[2], q[3]), (q[2], q[3]) if i == 0 else (q[0], q[1])
        far = across[0] >= hi
        gap = across[0] - hi if far else lo - across[1]
        if along[0] < K["sink"] + 0.4 and along[1] > K["sink"] - 0.4 and 0.05 < gap < 2.2:
            seen.add(name)
            a = (max(along[0], (x0, y0)[i]), min(along[1], (x1, y1)[i]))
            b = (hi, hi + min(0.4, gap)) if far else (lo - min(0.4, gap), lo)
            out.append((name, gap, (*a, *b) if i == 0 else (*b, *a), q))
    return out


def kitchen_faults(plan):
    """A counter or an island across the aisle from the sink: on 114A2 (2026-12-17) the plan's peninsula, 1.38 m off, read in the
    photograph as a block in front of the tap ("you cannot cook with that there") and was taken out. Only a reason written in
    plan.json's "staging": {"peninsula": "..."} keeps one, and then the kitchen's camera must show the aisle's floor."""
    if plan.get("staging", {}).get("peninsula"):
        return []
    return [f"kitchen: {name} stands across the aisle from the sink ({gap:.2f} m): it reads as a block in front of the"
            f" tap. Leave it out of plan.json, or give the reason in \"staging\": {{\"peninsula\": ...}}" for name, gap, _, _ in across_sink(plan)]


def bed_wall_faults(plan, walls):
    """A bed sewn with "wall" has its duvet and throw cut off at the mattress on that side. softkit's +y is the head turned a quarter
    clockwise on the plan: (hy, -hx). Gwangju 59D's single bed had "wall": -1 towards the room, 1.82 m from any wall, and in the
    photograph its throw lay on the bed as a board ("판처럼 보여서 문제", 2026-12-18); nothing was within reach on either side."""
    bad = []
    for f in plan.get("furniture", []):
        if f["type"] != "bed" or not f.get("wall"):
            continue
        hx, hy = DIR[f["head"]]
        nx, ny = hy * f["wall"], -hx * f["wall"]
        if nx:
            edge = f["x1"] if nx > 0 else f["x0"]
            gaps = [w["x0"] - edge if nx > 0 else edge - w["x1"] for w in walls if w["y0"] < f["y1"] - 0.1 and w["y1"] > f["y0"] + 0.1]
        else:
            edge = f["y1"] if ny > 0 else f["y0"]
            gaps = [w["y0"] - edge if ny > 0 else edge - w["y1"] for w in walls if w["x0"] < f["x1"] - 0.1 and w["x1"] > f["x0"] + 0.1]
        gap = min((g for g in gaps if g > -0.05), default=None)
        if gap is None or gap > 0.1:
            bad.append(f"bed at {f['x0']:.2f}, {f['y0']:.2f}: its \"wall\": {f['wall']} side ({'+' if nx + ny > 0 else '-'}{'x' if nx else 'y'} on the plan) is"
                       f" {'open' if gap is None else f'{gap:.2f} m from a wall'}, so its duvet and throw stop at the mattress there. Give the side"
                       f" that touches a wall, or no \"wall\"")
    return bad


def base_rgb(m, else_=(0.6, 0.55, 0.48)):
    """The flat colour a material has, for a cloth that keeps the colour the plan chose."""
    b = next((n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None) if m and m.node_tree else None
    s = b and b.inputs["Base Color"]
    return tuple(s.default_value[:3]) if s and not s.is_linked else else_


def soft_dir(soft=None):
    """The folder of sewn sofas and beds. One in the temp folder is refused: Gwangju 84E's sat in a session scratchpad that a
    three-day cleanup empties (2026-12-17), and without it the builder's boxy pieces come back without a word."""
    d = os.path.abspath(soft or os.path.join(os.path.expanduser("~"), ".blueprint", "soft"))
    t = os.path.abspath(tempfile.gettempdir())
    if os.path.normcase(d) == os.path.normcase(t) or os.path.normcase(d).startswith(os.path.normcase(t) + os.sep):
        raise SystemExit(f"staging: --soft {d} is in the temp folder {t}, which is cleaned; sew into the unit's own folder (<unit>/soft) or ~/.blueprint/soft")
    return d


# ---------------------------------------------------------------- staging
class Stage:
    def __init__(self, G, spec, soft=None):
        missing = [k for k in NEEDS if k not in G]
        if missing:  # a builder of another kind: say what it lacks rather than fail somewhere inside
            raise SystemExit(f"staging: the builder has no {', '.join(missing)}; a flat's builder copied from houses/apartment/build.py has them all")
        G.setdefault("lookkit", lookkit)
        self.G, self.k, self.on, self.soft = G, Kit(G), spec, soft_dir(soft)
        self.M, self.box, self.P, self.H = G["M"], G["box"], G["P"], G["H"]
        self.plan, self.themed = G["PLAN"], bool(G["PLAN"].get("theme"))
        self.hint = self.plan.get("staging", {})
        self.level_walls()
        self.L = Layout(G["PLAN"], G["WALLS"], G["snap"], G["H"])
        self.done, self.shots, self.hidden, self.framed, self.kitchen_room = [], {}, [], {}, None
        self.low, self.high = self.H, self.H  # underside of the ceiling round a raised middle, and of the middle
        self.rises, self.cold = {}, None

    def level_walls(self):
        """A builder that does not clean its trace leaves steps of a centimetre or two in a wall face: level them and build the walls
        and the skirting again. A builder with its own clean_walls (the apartment's) is left as it is."""
        G, W = self.G, self.G["WALLS"]
        if "extrude_rects" not in G or "clean_walls" in G or "walls" not in bpy.context.scene.objects:
            return

        def keep(walls):
            was, W["walls"] = W["walls"], walls
            try:
                return [tuple(round(o[k], 3) for k in ("x0", "x1", "y0", "y1")) for o in map(G["snap"], self.plan["openings"])]
            finally:
                W["walls"] = was
        W["walls"], n = level(W["walls"], keep=keep)
        if not n:
            return
        was = G["STAGE"][0]
        for name, tag, make in (("walls", "walls", lambda: G["extrude_rects"]("walls", W["walls"], 0.0, self.H, self.M["cap"], self.M["wall"])),
                                ("skirting", "builtin", G.get("skirting"))):
            old = bpy.context.scene.objects.get(name)
            if old is None or make is None:
                continue
            coll = list(old.users_collection)
            self.drop({name})
            G["STAGE"][0] = tag
            o = make()
            o.name = name
            for c in coll:
                if o.name not in c.objects:
                    c.objects.link(o)
            for c in list(o.users_collection):
                if c not in coll:
                    c.objects.unlink(o)
        G["STAGE"][0] = was
        print(f"staging: {n} wall faces of the trace levelled (steps of 3 cm and less)")

    def note(self, item, room):
        if (item, room) not in self.done:
            self.done.append((item, room))

    def stage(self, s):
        self.G["STAGE"][0] = s

    # -------------------------------------------------------- what is there already
    def where(self, o):
        c = o.matrix_world @ (sum((Vector(v) for v in o.bound_box), Vector()) / 8) if o.type == "MESH" else o.matrix_world.translation
        return c.x + self.G["CX"], self.G["CY"] - c.y, c.z

    def drop(self, names, rect=None, grow=0.05, prefix=False):
        """Take pieces of the plan's own out, by name and place."""
        bpy.context.view_layer.update()
        gone = []
        for o in list(bpy.context.scene.objects):
            n = o.name.split(".")[0]
            if n in names or prefix and n.startswith(tuple(names)):
                x, y, _ = self.where(o)
                if rect is None or rect[0] - grow <= x <= rect[1] + grow and rect[2] - grow <= y <= rect[3] + grow:
                    gone.append(o)
        self.G["PARTS"][:] = [p for p in self.G["PARTS"] if p[0] not in gone]
        n = len(gone)
        for o in gone:
            bpy.data.objects.remove(o, do_unlink=True)
        return n

    def bounds(self):
        """Plan boxes of every mesh in the scene but the shell: (x0, x1, y0, y1, z0, z1, name)."""
        bpy.context.view_layer.update()
        out = []
        for o in bpy.context.scene.objects:
            n = o.name.split(".")[0]
            if o.type not in ("MESH", "CURVE") or n in ("walls", "floor", "ceiling", "skirting", "plan_sheet", "shadow_catcher", "far_ground") or n.startswith("bath_"):
                continue
            q = [o.matrix_world @ Vector(c) for c in o.bound_box]
            xs, ys, zs = [p.x + self.G["CX"] for p in q], [self.G["CY"] - p.y for p in q], [p.z for p in q]
            if max(xs) - min(xs) < 8:
                out.append((min(xs), max(xs), min(ys), max(ys), min(zs), max(zs), n))
        return out

    def top_at(self, x, y, z=1.45):
        """The height of whatever stands at a point of the plan, seen from above."""
        bpy.context.view_layer.update()
        p = self.P(x, y)
        ok, at, *_ = bpy.context.scene.ray_cast(bpy.context.evaluated_depsgraph_get(), (p.x, p.y, z), (0, 0, -1))
        return at.z if ok else 0.0

    def clear(self, x, y, r, room=None, skip=("rug",)):
        """Nothing of the plan within r of a point on the floor, and no wall."""
        q = (x - r, x + r, y - r, y + r)
        if any(over(rect_of(f), q) for f in self.plan["furniture"] + [dict(b, type="box") for b in self.plan.get("boxes", [])] if f["type"] not in skip + ("pendant",)):
            return False
        lab = room["label"] if room else self.L.at(x, y)
        return all(self.L.at(x + r * math.cos(t), y + r * math.sin(t)) == lab for t in np.linspace(0, 6.28, 13)) and not self.swings(q)

    def swings(self, q):
        """Is this in the way of a door leaf?"""
        for o in self.plan["openings"]:
            if o["kind"] in ("door", "entrance"):
                e = 0.6 if o.get("leaf") else 0.45
                w = (o["x0"] + 0.1, o["x1"] - 0.1, o["y0"] - e, o["y1"] + e) if o["x1"] - o["x0"] > o["y1"] - o["y0"] else (o["x0"] - e, o["x1"] + e, o["y0"] + 0.1, o["y1"] - 0.1)
                if over(q, w):
                    return True
        return False

    def free_wall(self, room, width, z0, z1, inside=None, outside=(), ahead=0.6, score=None, gap=0.05):
        """The best bare stretch of wall `width` wide between two heights: (point on the face, way it looks, open floor ahead)."""
        solid, best = self.bounds(), None
        for f in self.L.faces(room["label"]):
            n, a = f["n"], f["a0"] + width / 2 + gap
            while a <= f["a1"] - width / 2 - gap + 1e-6:
                p = (f["c"], a) if n[0] else (a, f["c"])
                q = [(f["c"], f["c"] + (n[0] + n[1]) * 0.22), (a - width / 2 - gap, a + width / 2 + gap)]
                q = tuple(sorted(q[0])) + q[1] if n[0] else q[1] + tuple(sorted(q[0]))
                a += 0.06
                if inside and not over((p[0] - 0.01, p[0] + 0.01, p[1] - 0.01, p[1] + 0.01), inside, 0.05) or any(over(q, r) for r in outside):
                    continue
                if any(over(q, b) and b[5] > z0 and b[4] < z1 for b in solid) or self.swings(q) and ahead < 1.0:
                    continue
                depth = 0.0
                while depth < 6 and self.L.at(p[0] + n[0] * (depth + 0.1), p[1] + n[1] * (depth + 0.1)) == room["label"]:
                    depth += 0.1
                if depth < ahead:
                    continue
                s = score(p, n, depth) if score else depth
                if best is None or s > best[0] + 1e-6:
                    best = (s, p, n, depth)
        return best and best[1:]

    # -------------------------------------------------------- surfaces
    def swap(self, key, new):
        old = self.M.get(key)
        if not old:
            return
        for coll in (bpy.data.meshes, bpy.data.curves):
            for me in coll:
                for i, m in enumerate(me.materials):
                    if m == old:
                        me.materials[i] = new
        self.M[key] = new

    def case_key(self, first, second):
        """The key of the cabinets' finish: beige by default, else what the plan's own set calls it."""
        return "case" if "case" in self.M and lookkit.beige_default(self.G["OPTS"], self.plan) else first if first in self.M else second

    def finishes(self):
        k, G, M = self.k, self.G, self.M
        cloths = {"boucle": ("sofa", "jogging_melange", (0.62, 0.595, 0.55), 1.3), "upholstery": ("headboard", "poly_wool_herringbone", (0.30, 0.265, 0.225), 1.2),
                  "linen_greige": ("greige", "waffle_pique_cotton", (0.47, 0.43, 0.37), 1.0), "throw": ("throw", "poly_wool_herringbone", (0.25, 0.16, 0.10), 1.3)}
        if "sheet" in M:  # the presale units' names: sheet under, linen over
            cloths.update(sofa=cloths.pop("boucle"), sheet=("sheet", "cotton_jersey", (0.70, 0.69, 0.665), 0.6), linen=("duvet", "waffle_pique_cotton", (0.60, 0.565, 0.51), 0.9),
                          accent=("accent", "cotton_jersey", (0.31, 0.22, 0.15), 0.9), accent2=("accent2", "hessian_380", (0.47, 0.43, 0.37), 0.9))
        else:
            cloths["linen"] = ("sheet", "cotton_jersey", (0.70, 0.69, 0.665), 0.6)
        if self.on["cloth"]:
            for key, (name, tex, rgb, normal) in cloths.items():
                if key in M:
                    if self.themed:  # the plan's own colour, with threads in it
                        rgb = tuple(min(c, 0.74) for c in base_rgb(M[key], rgb))
                    self.swap(key, k.cloth(name, tex, rgb, normal=normal, sheen=0.5 if name in ("sofa", "throw") else 0.35))
            self.note("cloth", "모든 방")
        if not self.on["finishes"] or self.themed:
            return
        wall, ceiling = k.paper_wall("wall", (0.76, 0.75, 0.725)), k.paper_wall("ceiling", (0.84, 0.838, 0.825))
        self.ceiling_mat = ceiling
        floor = dict(value=1.0, sat=0.72, rough=(0.75, 0.06), normal=0.8, rot=math.pi / 2)
        t = G["textured"]
        new = {"wall": wall, "ceiling": ceiling, "parquet": t("stage_floor", "laminate_floor_02", 1.7, **floor)}
        if "parquet_uv" in M:  # a film's floor is tiles that fly in: their UVs carry the resting place, so the boards line up once they land
            new["parquet_uv"] = t("stage_floor_uv", "laminate_floor_02", 1.7, box=False, coord="UV", **floor)
        for m in [v for q, v in new.items() if q.startswith("parquet")]:
            lookkit.wear(m, smudge=0.07, smudge_size=0.35, mottle=0.05, mottle_size=0.7)
        new["white"] = new["cream"] = lookkit.wear(G["principled"]("stage_white", (0.74, 0.725, 0.695), 0.42), smudge=0.1, wave=0.0002, wave_size=0.2)
        new["sage"] = lookkit.wear(t("stage_unit", "walnut_veneer", 1.5, value=0.95, sat=0.85, rough=(0.7, 0.08)), smudge=0.05)
        new["oak"] = lookkit.wear(t("stage_oak", "walnut_veneer", 1.5, value=1.05, sat=0.85, rough=(0.7, 0.08)), smudge=0.05)
        if lookkit.beige_default(G["OPTS"], self.plan):
            new.update({q: lookkit.beige(G["principled"], "stage_beige_" + q) for q in ("oak", "sage", "case")})
        new["stone"] = k.marble("table_stone", (0.70, 0.685, 0.655), (0.40, 0.375, 0.34), size=0.6)
        new["marble"] = new["worktop"] = k.marble("worktop", (0.66, 0.65, 0.625), (0.48, 0.46, 0.43), size=0.7, rough=0.22)
        for key, m in new.items():
            self.swap(key, m)
        self.note("finishes", "모든 방")

    # -------------------------------------------------------- ceiling
    def ceilings(self, rooms):
        """A lowered band round a raised middle with light in its edge. Where the storey is too low to lower anything (2.3 m is
        usual), the middle goes up into the slab instead."""
        G, box, INT = self.G, self.box, self.G["INTERIOR"]
        rooms = [r for r in rooms if r.kind in ("living", "bedroom") and min(r.rect[1] - r.rect[0], r.rect[3] - r.rect[2]) > 2.2]
        if not self.on["cove"] or not rooms:
            return
        carve = self.H < 2.55
        self.low, self.high = (self.H, self.H + 0.12) if carve else (max(self.H - 0.2, 2.4), self.H)
        base, top = self.low, self.high
        mat, led = getattr(self, "ceiling_mat", None) or self.M.get("ceiling") or self.M["wall"], self.k.led()
        self.stage("ceiling")
        for r in rooms:
            x0, x1, y0, y1 = self.L.open_rect(r)
            main = r.windows[0] if r.windows else None
            e = 0.68 if min(x1 - x0, y1 - y0) > 2.9 else 0.5
            rx0, rx1, ry0, ry1 = x0 + e, x1 - e, y0 + e, y1 - e
            if r.kind == "living":  # over the lounge, not the whole open plan
                s = r.seed
                if main and main["axis"] == "x" or not main and (y1 - y0) > (x1 - x0):
                    ry0, ry1 = (max(ry0, s[2] - 0.1), ry1) if not main or main["s"] < 0 else (ry0, min(ry1, s[3] + 0.1))
                else:
                    rx0, rx1 = (max(rx0, s[0] - 0.1), rx1) if not main or main["s"] < 0 else (rx0, min(rx1, s[1] + 0.1))
            if main:  # room for the curtains between it and the window wall
                c = main["c"] + main["s"] * 0.72
                if main["axis"] == "x":
                    ry0, ry1 = (ry0, min(ry1, c)) if main["s"] < 0 else (max(ry0, c), ry1)
                else:
                    rx0, rx1 = (rx0, min(rx1, c)) if main["s"] < 0 else (max(rx0, c), rx1)
            rise = tuple(self.hint.get("rise", {}).get(r.name, (rx0, rx1, ry0, ry1)))
            rx0, rx1, ry0, ry1 = rise
            if rx1 - rx0 < 0.9 or ry1 - ry0 < 0.9:
                continue
            self.rises[r.name] = rise
            if not carve:
                b = list(r.rect)
                if main:  # the band stops short of the window wall: the curtains hang from the slab behind it
                    b[(3 if main["s"] < 0 else 2) if main["axis"] == "x" else (1 if main["s"] < 0 else 0)] = main["c"] + main["s"] * 0.24
                r["band"] = tuple(b)
                for q in minus([tuple(b)], rise):
                    box("stage_band", *q, base, top - 0.002, mat, bevel=0.0, coll=INT)
            t, d = (0.0, 0.07) if carve else (0.02, 0.07)  # the lip that hides the strip
            for q in ((rx0 - t, rx1 + t, ry0 - t, ry0 + d), (rx0 - t, rx1 + t, ry1 - d, ry1 + t), (rx0 - t, rx0 + d, ry0 + d, ry1 - d), (rx1 - d, rx1 + t, ry0 + d, ry1 - d)):
                box("stage_lip", *q, base, base + 0.016, mat, bevel=0.0015, coll=INT)
            for q in ((rx0 + 0.02, rx1 - 0.02, ry0 + 0.008, ry0 + 0.03), (rx0 + 0.02, rx1 - 0.02, ry1 - 0.03, ry1 - 0.008),
                      (rx0 + 0.008, rx0 + 0.03, ry0 + 0.04, ry1 - 0.04), (rx1 - 0.03, rx1 - 0.008, ry0 + 0.04, ry1 - 0.04)):
                box("stage_led", *q, base + 0.018, base + 0.024, led, bevel=0.0, coll=INT)
            if carve:
                box("stage_rise_top", rx0 - 0.01, rx1 + 0.01, ry0 - 0.01, ry1 + 0.01, top, top + 0.06, mat, bevel=0.0, coll=INT)
                for q in ((rx0 - 0.02, rx1 + 0.02, ry0 - 0.02, ry0), (rx0 - 0.02, rx1 + 0.02, ry1, ry1 + 0.02), (rx0 - 0.02, rx0, ry0, ry1), (rx1, rx1 + 0.02, ry0, ry1)):
                    box("stage_rise_side", *q, base + 0.001, top + 0.01, mat, bevel=0.0, coll=INT)
            self.note("cove", r.name)
        if carve:
            parts = [(f["x0"], f["x1"], f["y0"], f["y1"]) for f in G["WALLS"]["floor"]]
            for q in self.rises.values():
                parts = minus(parts, q)
            self.drop({"ceiling"})
            o = G["extrude_rects"]("ceiling", [dict(zip(("x0", "x1", "y0", "y1"), q)) for q in parts], self.H, self.H + 0.2, mat, mat, INT)
            if "ceiling" in G:
                G["ceiling"] = o
        bpy.context.view_layer.update()
        for o in list(bpy.context.scene.objects):  # what hung on the old ceiling goes with the new one
            n = o.name.split(".")[0]
            if not (n in ("downlight", "downlight_trim", "downlight_spot", "room_light", "room_light_area", "pendant_canopy") or n.startswith(("cassette", "detector", "diffuser", "fixture_c"))):
                continue
            x, y, z = self.where(o)
            if z < self.H - 0.3:
                continue
            for r in rooms:
                q = self.rises.get(r.name)
                if not q:
                    continue
                inside = q[0] - 0.05 < x < q[1] + 0.05 and q[2] - 0.05 < y < q[3] + 0.05
                if carve and inside:
                    o.location.z += top - base
                elif not carve and not inside and over((x, x, y, y), r["band"], 0.001):
                    o.location.z -= top - base
                elif not carve and not inside and over((x, x, y, y), r["band"], 0.2) and n.startswith("cassette"):  # it straddled the pocket: into the band
                    w = r.windows[0]
                    o.location.z -= top - base
                    if w["axis"] == "x":
                        o.location.y -= w["s"] * 0.27
                    else:
                        o.location.x += w["s"] * 0.27
        if carve:
            for f in self.plan["furniture"]:
                if f["type"] == "pendant" and any(q[0] < f["at"][0] < q[1] and q[2] < f["at"][1] < q[3] for q in self.rises.values()):
                    G["cyl"]("stage_pendant_cord", *f["at"], 0.004, self.H - 0.01, top, self.M["black"], bevel=0.0, coll=INT)

    # -------------------------------------------------------- windows
    def curtains(self, rooms):
        if not self.on["curtains"]:
            return
        self.stage("decor")
        k = self.k
        voile = k.mat("voile", lambda: k.sheer("voile", float(self.G["OPTS"].get("voile", 0.42))))
        linen = k.cloth("drape", "hessian_380", (0.60, 0.565, 0.51), normal=0.8)
        seed = 1
        for r in rooms:
            if r.kind not in ("living", "bedroom"):
                continue
            self.drop({"curtain"}, r.rect, 0.25)
            for n, w in enumerate(r.windows):
                if w["sill"] > 0.95:
                    continue
                ax, c, s = w["axis"], w["c"], w["s"]
                lo, hi = (r.rect[0], r.rect[1]) if ax == "x" else (r.rect[2], r.rect[3])
                a0 = lo + 0.03 if w["a0"] - lo < 0.75 else w["a0"] - (0.16 if n else 0.42)  # wall to wall, unless there is a lot of wall
                a1 = hi - 0.03 if hi - w["a1"] < 0.75 else w["a1"] + (0.16 if n else 0.42)
                pts = [(a, c + s * t) if ax == "x" else (c + s * t, a) for a in np.linspace(a0, a1, 40) for t in (0.05,)]
                keep = [a for a, p in zip(np.linspace(a0, a1, 40), pts) if self.L.at(*p) == r.label and not any(
                    over(rect_of(f), (p[0] - 0.02, p[0] + 0.02, p[1] - 0.02, p[1] + 0.02)) for f in r["items"] if f["type"] in ("wardrobe", "console", "tv_console", "desk", "kids_shelf"))]
                if len(keep) < 10:
                    continue
                a0, a1 = min(keep), max(keep)
                top = (self.high if n == 0 and "band" in r else self.low) - 0.008
                hung = [k.curtain(ax, a0, a1, c + s * 0.042, voile, top, 0.085, 0.024, "voile", seed)]
                wide = min(0.52, max(0.36, (a1 - a0) * 0.2))
                for e, q in ((a0, 1), (a1, -1)):
                    seed += 1
                    if n and (w["sill"] > 0.3 or (a1 - a0) < 1.6 and r.windows[0]["axis"] != ax and abs(e - r.windows[0]["c"]) < 0.5):
                        continue  # a small second window has its voile; one that meets the first in a corner is dressed at its free end
                    z = sorted((e, e + q * wide))
                    b = (*z, *sorted((c + s * 0.06, c + s * 0.21))) if ax == "x" else (*sorted((c + s * 0.06, c + s * 0.21)), *z)
                    if any(over(rect_of(f), b) for f in self.plan["furniture"] if f["type"] not in ("rug", "pendant", "plant", "model")):
                        continue
                    hung.append(k.curtain(ax, e, e + q * wide, c + s * 0.135, linen, top, 0.13, 0.043, "drape", seed + 20))
                seed += 1
                if self.G["OPTS"].get("wind"):
                    room = self.P(*((0, s) if ax == "x" else (s, 0))) - self.P(0, 0)  # from the glass inward, in the scene's axes
                    wind.cloth(hung, float(str(self.G["OPTS"]["wind"]).partition(",")[0]), (room.x, room.y))
                self.note("curtains", r.name)

    # -------------------------------------------------------- sofas and beds sewn anew
    def resew(self, rooms):
        """A unit whose builder brings its own sewn furniture gets the pieces in --soft where one of that size is there."""
        if not self.on["bedding"] or "SOFT_MAT" in self.G or not os.path.isdir(self.soft):
            return
        for f in self.plan["furniture"]:
            if f["type"] not in ("sofa", "bed", "curved_sofa"):
                continue
            c, d, D, Lg = self.G["rect_frame"](dict(f, face=f.get("face") or f["head"]))
            tag = f"{f['type']}_{round(D * 100)}x{round(Lg * 100)}" if "sofa" in f["type"] else f"bed_{round(Lg * 100)}x{round(D * 100)}"
            path = os.path.join(self.soft, tag + ".blend")
            if not os.path.exists(path):
                print(f"staging: {tag} is not sewn in {self.soft}; the plan's own stays")
                continue
            r = rect_of(f)
            # the builder's own pieces: sewn ones carry "part"; a sofa it draws itself (114A2's curved_sofa: sofa_body, sofa_cushion,
            # sofa_throw ...) does not, and its cushions and throw stayed on the sewn one (2026-12-18)
            gone = [o for o in bpy.context.scene.objects if ("part" in o or o.name.startswith("sofa_")) and over((*[self.where(o)[0]] * 2, *[self.where(o)[1]] * 2), r, 0.001)]
            self.G["PARTS"][:] = [p for p in self.G["PARTS"] if p[0] not in gone]
            for o in gone:
                bpy.data.objects.remove(o, do_unlink=True)
            self.stage("furniture")
            with bpy.data.libraries.load(path) as (src, to):
                to.collections = [tag]
            coll, mats, low = to.collections[0], f.get("mats", {}), f.get("low", 0.0)
            p = self.P(c.x, c.y)
            for o in list(coll.objects):
                coll.objects.unlink(o)
                part, key = o["part"].split("/")[:2]
                if low and part.startswith("leg"):
                    bpy.data.objects.remove(o)
                    continue
                o.data.materials.clear()
                o.data.materials.append(self.M[mats.get(part, mats.get(key, key))])
                self.G["link"](o)
                o.location, o.rotation_euler = (p.x, p.y, -low), (0, 0, math.atan2(-d.y, d.x))
            self.note("bedding", next((q.name for q in rooms if f in q["items"]), ""))

    # -------------------------------------------------------- rooms
    def taken(self, x, y, r):
        """The plan's own decor near a point."""
        return any(math.dist(d["at"], (x, y)) < r for d in self.plan.get("decor", []))

    def rugs(self):
        if not self.on["rug"]:
            return
        self.stage("rug")
        for f in self.plan["furniture"]:
            if f["type"] != "rug":
                continue
            r = rect_of(f)
            self.drop({"rug"}, r, 0.0)
            lab = self.L.home(r)
            room = next((q for q in self.L.rooms if q.label == lab and over(q.rect, r)), None)
            if room and not self.themed:  # drawn to the furniture: a plan's rug often runs under the cabinet
                q = room.rect
                r = (max(r[0], q[0] + 0.12), min(r[1], q[1] - 0.12), max(r[2], q[2] + 0.12), min(r[3], q[3] - 0.30))
                tv = next((g for g in room["items"] if g["type"] == "tv_console"), None)
                if tv and room.kind == "living":
                    d, t = DIR[tv["face"]], rect_of(tv)
                    r = (max(r[0], t[1] + 0.25) if d[0] > 0 else r[0], min(r[1], t[0] - 0.25) if d[0] < 0 else r[1], max(r[2], t[3] + 0.25) if d[1] > 0 else r[2], min(r[3], t[2] - 0.25) if d[1] < 0 else r[3])
            rgb = base_rgb(self.M.get(f.get("material", "rug")), (0.78, 0.74, 0.66)) if self.themed else (0.86, 0.83, 0.77) if room and room.kind == "living" else (0.82, 0.79, 0.73)
            top = max(rgb)  # a pile bounces light in itself: brighter than this and its threads are gone
            self.k.rug(*r, tuple(c * min(1.0, 0.82 / top) for c in rgb) if self.themed else rgb, round_="r" in f)
            self.note("rug", room.name if room else "")

    def living(self, r):
        k, M, box = self.k, self.M, self.box
        fs = r["items"]
        one = lambda t: next((f for f in fs if kind_of(f) == t), None)
        sofa, tv, table = one("sofa"), one("tv_console"), one("coffee_table")
        win = r.windows[0] if r.windows else None
        if self.on["plants"] and win:
            self.stage("decor")
            own = [f for f in fs if f["type"] == "plant"]
            if not self.themed:
                for f in own:
                    self.drop({f["model"]}, rect_of(f), 0.1)
            if not (own and self.themed):
                lo, hi = (r.rect[0], r.rect[1]) if win["axis"] == "x" else (r.rect[2], r.rect[3])
                away = rect_of(tv) if tv else (0, 0, 0, 0)
                spots = [((a, win["c"] + win["s"] * e) if win["axis"] == "x" else (win["c"] + win["s"] * e, a)) for e in (0.42, 0.5) for a in np.arange(lo + 0.42, hi - 0.41, 0.06)]
                spots = [p for p in spots if not any(over(rect_of(f), (p[0] - 0.15, p[0] + 0.15, p[1] - 0.15, p[1] + 0.15)) for f in fs if f["type"] not in ("rug", "pendant", "plant", "tv_console"))]
                if spots:  # in a corner, away from the screen
                    i = 0 if win["axis"] == "x" else 1
                    p = min(spots, key=lambda p: min(p[i] - lo, hi - p[i]) - 0.15 * abs(p[i] - (away[2 * i] + away[2 * i + 1]) / 2))
                    k.potted(*p)
                    r["plant"] = p
                    self.note("plants", r.name)
        if tv:
            self.tv_wall(r, tv)
        if sofa:
            d = DIR[sofa["face"]]
            c, _, D, Lg = self.G["rect_frame"](sofa)
            t = (-d[1], d[0])
            ends = [(s, (c.x + t[0] * s * (Lg / 2 + 0.24) - d[0] * (D / 2 - 0.22), c.y + t[1] * s * (Lg / 2 + 0.24) - d[1] * (D / 2 - 0.22))) for s in (1, -1)]
            if win:  # at the end away from the window
                ends.sort(key=lambda e: -abs(e[1][1 if win["axis"] == "x" else 0] - win["c"]))
            if self.on["lamps"]:
                self.stage("decor")
                for s, p in ends:
                    if self.clear(*p, 0.17, r):
                        k.floor_lamp(*p)
                        r["lamp"] = p
                        self.note("lamps", r.name)
                        break
            h = self.L.hit((c.x, c.y), (-d[0], -d[1]))
            at = h is not None and (c.x - d[0] * h, c.y - d[1] * h)
            if self.on["art"] and at and h < D / 2 + 0.35 and not any(over((a["x0"], a["x1"], a["y0"], a["y1"]), (at[0] - 0.3, at[0] + 0.3, at[1] - 0.3, at[1] + 0.3), 0.4) for a in self.plan.get("art", [])):
                self.drop({"art_frame", "art_mount", "art_print"}, r.rect, 0.1)
                k.picture(at, d, min(1.1, Lg * 0.45), 0.76, 1.66, 0, 0.10)
                self.note("art", r.name)
        if self.on["styling"] and table:
            self.stage("decor")
            (x, y), rad = table["at"], table.get("r", 0.4)
            if not self.themed:
                self.drop({"mug", "mug_coffee", "mug_handle", "steam", "book_cover", "book_pages", "wicker_basket_01", "side_top", "side_stem", "side_foot"}, r.rect)
            z = self.top_at(x + rad * 0.5, y)
            if 0.2 < z < 0.6:
                q = rad / 0.45
                k.book(x - 0.06 * q, y + 0.14 * q, z, 0.23, 0.31 * min(1, q), 0.026, 14, (0.46, 0.42, 0.36))
                k.book(x - 0.055 * q, y + 0.135 * q, z + 0.026, 0.20, 0.27 * min(1, q), 0.021, 5, (0.16, 0.085, 0.05))
                k.cup(x + 0.21 * q, y - 0.08 * q, z)
                k.tumbler(x - 0.20 * q, y - 0.19 * q, z)
                self.note("styling", r.name)

    def tv_wall(self, r, f):
        """Stone behind the screen from end to end of its wall, a bigger screen on it, a long cabinet that floats."""
        k, box, M = self.k, self.box, self.M
        d = DIR[f["face"]]
        c, _, D, Lg = self.G["rect_frame"](f)
        t, i = (-d[1], d[0]), 1 if d[0] else 0
        hits = [(a, self.L.hit((c.x + t[0] * a, c.y + t[1] * a), (-d[0], -d[1]))) for a in np.arange(-4, 4.01, 0.05)]
        mid = [h for a, h in hits if h is not None and abs(a) < Lg / 2]
        if not mid:
            return
        h0 = min(h for h in mid)
        run = [0.0, 0.0]
        near = {round(a / 0.05): h for a, h in hits}
        for s, e in ((-1, 0), (1, 1)):
            n = 0
            while near.get(s * (n + 1)) is not None and -0.02 < near[s * (n + 1)] - h0 < 0.10:
                p = (c.x + t[0] * s * (n + 1) * 0.05, c.y + t[1] * s * (n + 1) * 0.05)
                if not (r.rect[0] - 0.02 <= p[0] <= r.rect[1] + 0.02 and r.rect[2] - 0.02 <= p[1] <= r.rect[3] + 0.02):
                    break
                n += 1
            run[e] = s * n * 0.05
        at = (c.x - d[0] * h0, c.y - d[1] * h0)  # on the wall's face behind the middle of the cabinet
        a0, a1 = sorted(run)
        lower = self.low
        self.stage("builtin")
        thick = 0.0
        B = lambda name, lx0, lx1, ly0, ly1, z0, z1, m, **kw: k.block(name, at, d, lx0, lx1, ly0, ly1, z0, z1, m, **kw)
        wide = self.hint.get("stone")
        if wide:  # along the wall, plan metres
            base = at[i]
            a0, a1 = sorted((q - base) * (t[i] or 1) for q in wide)
        if self.on["stone_wall"] and a1 - a0 > 1.4:
            thick = 0.045
            stone = k.mat("tv_stone", lambda: k.marble("tv_stone", lean=(0.55, 0.9, 1.0)))
            n = max(2, round((a1 - a0) / 1.0))
            joint = 0.0015
            for q in range(n):
                y0, y1 = a0 + (a1 - a0) * q / n, a0 + (a1 - a0) * (q + 1) / n
                for z0, z1 in (((0.0, 1.20), (1.20, lower)) if lower < 2.45 else ((0.0, 1.30), (1.30, lower))):
                    B("slab", 0.006, thick, y0 + joint, y1 - joint, z0 + joint, z1 - joint, stone, bevel=0.0012)
            B("slab_back", 0.0, thick - 0.006, a0 + 0.004, a1 - 0.004, 0.0, lower - 0.004, M["black"], bevel=0.0)
            for q, s in ((a0, -1), (a1, 1)):  # the return that closes it to the wall
                B("slab_end", 0.0, thick, q - 0.001, q + 0.001, 0.0, lower, stone, bevel=0.0)
            self.note("stone_wall", r.name)
        if self.on["tv"]:
            self.drop({"tv", "tv_picture", "tv_screen", "tv_mount"}, (min(at[0], c.x) - 0.1, max(at[0], c.x) + 0.1, min(at[1], c.y) - 0.1, max(at[1], c.y) + 0.1), 0.1)
            w = 1.66 if a1 - a0 > 2.2 and Lg > 1.5 else min(1.45, Lg - 0.1)
            hh, z = w * 0.5625, 0.98 if f.get("low", 0.5) >= 0.45 else 0.90
            B("tv", thick + 0.004, thick + 0.034, -w / 2, w / 2, z, z + hh, M["black"], bevel=0.003)
            B("tv_glass", thick + 0.034, thick + 0.0355, -w / 2 + 0.004, w / 2 - 0.004, z + 0.006, z + hh - 0.004, M["tv"], bevel=0.0)
            self.note("tv", r.name)
        top, front, e0, e1 = None, D, -Lg / 2, Lg / 2
        if self.on["tv_cabinet"] and not self.themed:
            self.drop({"tv_console", "console_seam", "book", "ceramic_vase_01"}, (min(at[0], c.x) - 0.3, max(at[0], c.x) + 0.3, min(at[1], c.y) - Lg / 2, max(at[1], c.y) + Lg / 2) if d[0] else
                      (min(at[0], c.x) - Lg / 2, max(at[0], c.x) + Lg / 2, min(at[1], c.y) - 0.3, max(at[1], c.y) + 0.3))
            e0, e1 = max(a0 + 0.2, -1.3), min(a1 - 0.2, 1.3)
            if r.get("plant"):  # it stops short of the plant in the corner
                v = (r["plant"][0] - at[0], r["plant"][1] - at[1])
                if v[0] * d[0] + v[1] * d[1] < 0.75:
                    y = v[0] * t[0] + v[1] * t[1]
                    e0, e1 = (e0, min(e1, y - 0.28)) if y > 0 else (max(e0, y + 0.28), e1)
            front, top = 0.40, 0.47
            B("cabinet", thick + 0.001, thick + front, e0, e1, 0.20, top, M["oak"])
            n = max(2, round((e1 - e0) / 0.63))
            for q in range(1, n):
                y = e0 + (e1 - e0) * q / n
                B("cabinet_gap", thick + front - 0.01, thick + front + 0.0015, y - 0.0015, y + 0.0015, 0.205, 0.465, M["black"], bevel=0.0)
            B("cabinet_led", thick + 0.10, thick + 0.13, e0 + 0.1, e1 - 0.1, 0.193, 0.199, k.led(), bevel=0.0)
            self.note("tv_cabinet", r.name)
        if self.on["styling"]:
            self.stage("decor")
            spot = lambda y: (at[0] + d[0] * (thick + 0.20) + t[0] * y, at[1] + d[1] * (thick + 0.20) + t[1] * y)
            win = r.windows[0] if r.windows else None
            s = 1
            if win:  # the branch at the window end, the candles at the other
                j = 1 if win["axis"] == "x" else 0
                s = 1 if abs(spot(1)[j] - win["c"]) < abs(spot(-1)[j] - win["c"]) else -1
            ends = (e1 - 0.26, e0 + 0.26) if s > 0 else (e0 + 0.26, e1 - 0.26)
            for what, y in (("twigs", ends[0]), ("candles", ends[1]), ("book", ends[1] + s * 0.42)):
                p = spot(y)
                if what == "twigs" and r.get("plant") and math.dist(p, r["plant"]) < 0.5:
                    continue
                z = top or self.top_at(*p, 0.9)
                if not 0.2 < z < 0.8 or self.taken(*p, 0.32):
                    continue
                if what == "twigs":
                    self.G["place"]("ceramic_vase_02", *p, z=z, height=0.24)
                    k.twigs(*p, z + 0.09, 0.62, 4)
                elif what == "candles":
                    k.candles(*p, z, t)
                else:
                    k.book(*p, z, 0.2, 0.27, 0.024, 92 if d[0] else 2, (0.33, 0.34, 0.31))

    def dining(self):
        if not self.on["styling"]:
            return
        self.stage("decor")
        for f in self.plan["furniture"]:
            if f["type"] != "dining_table":
                continue
            x0, x1, y0, y1 = rect_of(f)
            cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
            if not self.themed:
                self.drop({"ceramic_vase_01"}, (x0, x1, y0, y1))
            z = self.top_at(x0 + 0.12, y0 + 0.12)
            if not 0.6 < z < 0.95:
                continue
            if not self.taken(cx, cy, 0.5):
                self.G["place"]("ceramic_vase_04", cx, cy - 0.04, z=z, height=0.27)
                self.k.twigs(cx, cy - 0.04, z + 0.12, 0.52, 9)
            for g in self.plan["furniture"]:
                if g["type"] == "chair" and over(rect_of(g), (x0, x1, y0, y1), 0.25):
                    d, (x, y) = DIR[g["face"]], g["at"]
                    long = (x1 - x0 >= y1 - y0) == bool(d[1])  # a place is laid along the table, not at its head
                    if long:
                        x, y = (x, (y0 if d[1] > 0 else y1) + d[1] * 0.20) if d[1] else ((x0 if d[0] > 0 else x1) + d[0] * 0.20, y)
                        self.k.setting(x, y, z)
            self.note("styling", "dining")

    def kitchen(self):
        K, M, k = self.plan.get("kitchen"), self.M, self.k
        if not K:
            return
        self.stage("builtin")
        x0, x1, y0, y1 = K["run"]
        lab = self.L.home((x0, x1, y1 + 0.1, y1 + 0.5))
        if self.on["fridge"]:
            own = M["oak"] if not self.themed else M.get("cream", M["white"])
            f0, f1 = K.get("fridge", (0, 0))
            tall = [f for f in self.plan["furniture"] if f["type"] == "wardrobe" and self.L.home(rect_of(f)) == lab and not any(f in r["items"] for r in self.L.rooms if r.kind in ("entrance", "dressing", "bedroom"))]
            if f1 - f0 > 0.55:
                self.drop({"fridge_column", "fridge_split", "fridge_handle_groove", "fridge_split_cut", "fridge_handle_groove_cut", "fridge_recess_cutter"}, (f0, f1, y0, y1))
                k.fridge_unit((f0, f1, y0, y1), (0, 1), self.low, own)
                self.cold = ((f0 + f1) / 2, y1), (0, 1)
                self.note("fridge", "kitchen")
            elif tall:  # the plan's tall units: the longest that is deep enough has the fridge in it
                f = max(tall, key=lambda f: max(f["x1"] - f["x0"], f["y1"] - f["y0"]))
                q = self.L.fit(rect_of(f), lab)
                d = self.L.opens(q, lab)
                if max(q[1] - q[0], q[3] - q[2]) > 0.95 and min(q[1] - q[0], q[3] - q[2]) > 0.55:
                    self.drop({"wardrobe", "wardrobe_seam"}, q)
                    t, c = (-d[1], d[0]), ((q[0] + q[1]) / 2, (q[2] + q[3]) / 2)
                    near = t[0] * ((x0 + x1) / 2 - c[0]) + t[1] * ((y0 + y1) / 2 - c[1])  # at the kitchen's end
                    k.fridge_unit(q, d, self.low, own, first=1 if near > 0 else -1)
                    e = (max(q[1] - q[0], q[3] - q[2]) / 2 - 0.5) * (1 if near > 0 else -1)
                    e2 = min(q[1] - q[0], q[3] - q[2]) / 2
                    self.cold = (c[0] + t[0] * e + d[0] * e2, c[1] + t[1] * e + d[1] * e2), d
                    self.note("fridge", "kitchen")
        if self.on["kitchen_top"]:  # units that stop short of the ceiling are closed up to it
            tops = [b for b in self.bounds() if b[6] in ("wall_units", "uppers", "upper_units") and b[2] < y0 + 0.1 and self.low - b[5] > 0.08]
            if tops:
                z = min(b[5] for b in tops)
                self.box("stage_kitchen_top", min(b[0] for b in tops), max(b[1] for b in tops), y0, y0 + 0.335, z + 0.002, self.low, M["white"], bevel=0.002)
                self.note("kitchen_top", "kitchen")
        if self.on["kitchen_tile"]:  # the wall behind the worktop is tiled, not the worktop's stone carried up it
            back = [o for o in bpy.context.scene.objects if o.name.split(".")[0] in ("splashback", "backsplash") and o.type == "MESH"]
            if back:
                for o in back:  # 600 x 300 glazed, laid along the wall it is on
                    p = "YZ" if o.dimensions.x < o.dimensions.y else "XZ"
                    o.data.materials.clear()
                    o.data.materials.append(k.mat("kitchen_tile_" + p, lambda p=p: k.tile("kitchen_tile_" + p, p, (0.6, 0.3), (0.80, 0.785, 0.75), (0.50, 0.48, 0.45), rough=0.12, cloud=0.05)))
                self.note("kitchen_tile", "kitchen")
        if self.on["sink"] and "sink" in K:
            own = [b for b in self.bounds() if b[6] == "sink"]
            cut = [o for o in bpy.context.scene.objects if o.name.split(".")[0] in ("worktop", "base_units")]
            if own and cut:
                b = own[0]
                self.drop({"sink", "sink_bowl"}, b[:4])
                k.sink((b[0] + b[1]) / 2, (b[2] + b[3]) / 2, (b[1] - b[0]) / 2, (b[3] - b[2]) / 2 - 0.01, 0.9, cut)
                self.note("sink", "kitchen")

    def closed_wardrobes(self, r):
        """Built-in wardrobes of a bedroom: doors with gaps between them and a slim pull, in place of a box with lines on it."""
        if not self.on["wardrobe"]:
            return
        self.stage("builtin")
        for f in self.plan["furniture"]:
            if f["type"] != "wardrobe" or self.L.home(rect_of(f)) != r.label:
                continue
            q = rect_of(f)
            d = self.L.opens(q, r.label)
            self.drop({"wardrobe", "wardrobe_seam"}, q)
            self.drop({f"wardrobe_{i}_handle_{j}" for i in range(40) for j in range(1, 12)}, q, 0.08)
            q = self.L.fit(q, r.label)
            c = ((q[0] + q[1]) / 2, (q[2] + q[3]) / 2)
            D, Lg = (q[1] - q[0], q[3] - q[2]) if d[0] else (q[3] - q[2], q[1] - q[0])
            inside = not self.on["cove"] or "band" not in r or not over(q, r["band"], -0.05)
            self.k.doors(c, d, D, -Lg / 2, Lg / 2, 0.0, (self.H if inside else self.low) - 0.004, self.M[f.get("mat") or self.case_key("white", "cream")])
            self.note("wardrobe", r.name)

    def bedroom(self, r):
        k = self.k
        self.closed_wardrobes(r)
        self.stage("decor")
        bed = next(f for f in r["items"] if f["type"] == "bed" and over(rect_of(f), r["seed"]))
        n = 0
        for f in r["items"]:
            if f["type"] != "nightstand":
                continue
            x, y = f["at"]
            if self.on["lamps"]:
                self.drop({"lamp_shade", "lamp_base", "table_lamp"}, (x, x, y, y), 0.25)
                z = self.top_at(x, y)
                if 0.3 < z < 0.8:
                    k.table_lamp(x, y, z)
                    self.note("lamps", r.name)
            n += 1
        d = DIR[bed["head"]]
        x0, x1, y0, y1 = rect_of(bed)
        c = ((x0 + x1) / 2, (y0 + y1) / 2)
        h = self.L.hit(c, d)
        if self.on["art"] and h is not None and h < max(x1 - x0, y1 - y0) / 2 + 0.3:
            at = (c[0] + d[0] * h, c[1] + d[1] * h)
            if not any(over((a["x0"], a["x1"], a["y0"], a["y1"]), (at[0], at[0], at[1], at[1]), 0.8) for a in self.plan.get("art", [])):
                k.picture(at, (-d[0], -d[1]), 0.68, 0.70, min(1.80, self.low - 0.55), int(r.name[-1]), 0.07)
                self.note("art", r.name)

    def shell_tile(self, r, walls=True):
        """Tile on the floor and, in a bathroom, on every wall up to the ceiling."""
        k = self.k
        self.stage("builtin")
        floor = k.tile("floor_tile", "XY", (0.6, 0.6), (0.40, 0.385, 0.36), (0.27, 0.26, 0.24), rough=0.42) if "floor_tile" not in k.mats else k.mats["floor_tile"]
        k.mats["floor_tile"] = floor
        own = [o for o in bpy.context.scene.objects if o.name.startswith("floor_") and o.type == "MESH" and self.L.home((self.where(o)[0] - 0.1, self.where(o)[0] + 0.1, self.where(o)[1] - 0.1, self.where(o)[1] + 0.1)) == r.label]
        for o in own:
            o.data.materials.clear()
            o.data.materials.append(floor)
        if not own:
            self.box("stage_floor_tile", *[v + e for v, e in zip(r.rect, (-0.02, 0.02, -0.02, 0.02))], 0.0, 0.006, floor, bevel=0.0)
        if not walls:
            return
        self.drop({"bath_wall_tile", "bath_head_tile"}, self.extent(r.label), 0.1)
        for o in bpy.context.scene.objects:  # no painted skirting under tile
            if o.name.split(".")[0] == "skirting":
                bm = bmesh.new()
                bm.from_mesh(o.data)
                gone = []
                for f in bm.faces:
                    c = o.matrix_world @ f.calc_center_median()
                    x, y = c.x + self.G["CX"], self.G["CY"] - c.y
                    if any(self.L.at(x + a, y + b) == r.label for a, b in ((0.04, 0), (-0.04, 0), (0, 0.04), (0, -0.04), (0, 0))):
                        gone.append(f)
                bmesh.ops.delete(bm, geom=gone, context="FACES")
                bm.to_mesh(o.data)
                bm.free()
        mats = {p: k.mat("wall_tile_" + p, lambda p=p: k.tile("wall_tile_" + p, p, (0.6, 1.2) if self.H > 2.35 else (0.6, 0.575), (0.63, 0.605, 0.56), (0.48, 0.46, 0.42), rough=0.24)) for p in ("YZ", "XZ")}
        for f in self.L.faces(r.label):
            n, c = f["n"], f["c"]
            q = sorted((c, c + (n[0] + n[1]) * 0.004))
            self.box("stage_wall_tile", *((*q, f["a0"], f["a1"]) if n[0] else (f["a0"], f["a1"], *q)), 0.006, self.H, mats["YZ" if n[0] else "XZ"], bevel=0.0)
        head = self.plan["door_head"]
        for o in self.L.openings:  # over the door
            if o["kind"] != "door":
                continue
            ax = o["axis"]
            a0, a1, b0, b1 = (o["x0"], o["x1"], o["y0"], o["y1"]) if ax == "x" else (o["y0"], o["y1"], o["x0"], o["x1"])
            for s, c in ((1, b1), (-1, b0)):
                m = (a0 + a1) / 2
                if self.L.at(*((m, c + s * 0.06) if ax == "x" else (c + s * 0.06, m))) == r.label:
                    q = sorted((c, c + s * 0.004))
                    self.box("stage_wall_tile", *((a0, a1, *q) if ax == "x" else (*q, a0, a1)), head, self.H, mats["XZ" if ax == "x" else "YZ"], bevel=0.0)
        self.note("bath_tile", r.name)

    def extent(self, label):
        ys, xs = np.nonzero(self.L.label == label)
        return self.L.x0 + xs.min() * CELL, self.L.x0 + (xs.max() + 1) * CELL, self.L.y0 + ys.min() * CELL, self.L.y0 + (ys.max() + 1) * CELL

    def side(self, f, label):
        """Which sides of a rectangle are wall: {way out: True}."""
        x0, x1, y0, y1 = rect_of(f)
        c = ((x0 + x1) / 2, (y0 + y1) / 2)
        out = {}
        for n, half in (((1, 0), (x1 - x0) / 2), ((-1, 0), (x1 - x0) / 2), ((0, 1), (y1 - y0) / 2), ((0, -1), (y1 - y0) / 2)):
            h = self.L.hit(c, n)
            out[n] = h is not None and h < half + 0.2
        return out

    def wall_point(self, p, n):
        h = self.L.hit(p, (-n[0], -n[1]))
        return None if h is None else (p[0] - n[0] * h, p[1] - n[1] * h)

    def bath(self, r):
        k, G = self.k, self.G
        if self.on["bath_tile"] and r.kind == "bath":
            self.shell_tile(r)
        self.stage("builtin")
        fit, sty = self.on["bath_fittings"], self.on["styling"]
        skin = 0.004 if self.on["bath_tile"] and r.kind == "bath" else 0.0
        off = lambda p, n: (p[0] + n[0] * skin, p[1] + n[1] * skin)
        self.drop({"toilet_roll_holder"}, r.rect, 0.2) if fit else None
        for f in r["items"]:
            t, q = f["type"], rect_of(f)
            if t == "toilet" and fit:
                d = DIR[f["face"]]
                w = self.wall_point(f["at"], d)
                if w is None:
                    continue
                self.drop({"toilet", "toilet_seat", "flush_plate"}, q, 0.1)
                w = off(w, d)
                k.toilet(w, d)
                side = (-d[1], d[0])
                for s in (1, -1):  # the paper on the wall behind, on the freer side
                    p = (w[0] + side[0] * s * 0.33, w[1] + side[1] * s * 0.33)
                    if self.L.at(p[0] + d[0] * 0.2, p[1] + d[1] * 0.2) == r.label and not any(g is not f and over(rect_of(g), (p[0] - 0.1, p[0] + 0.1, p[1] - 0.1, p[1] + 0.1)) for g in r["items"]):
                        cr, paper = k.chrome(), k.plain("tissue", (0.80, 0.79, 0.77), 0.95)
                        z = 0.72
                        k.pipe([(*k.world(p, d, 0.0, -0.065), z), (*k.world(p, d, 0.062, -0.065), z), (*k.world(p, d, 0.062, 0.065), z)], 0.006, cr, "roll_holder")
                        k.lathe([(0.02, 0.0), (0.052, 0.0), (0.052, 0.10), (0.02, 0.10)], paper, (*k.world(p, d, 0.062, -0.05), z), "roll", 48, d=side)
                        break
            elif t == "vanity" and fit:
                d = DIR[f["face"]]
                self.drop({"vanity", "vanity_top", "basin", "mirror", "vanity_mirror", "vanity_light_bar", "soap_dispenser", "vanity_tumbler"}, q, 0.2)
                g = dict(f)
                w = self.wall_point(((q[0] + q[1]) / 2, (q[2] + q[3]) / 2), d)  # back against the wall itself
                if w:
                    g["x0" if d[0] > 0 else "x1" if d[0] < 0 else "y0" if d[1] > 0 else "y1"] = off(w, d)[0 if d[0] else 1]
                k.vanity(g, d, self.low)
                if sty:
                    c, _, D, Lg = G["rect_frame"](dict(g, face=f["face"]))
                    side = (-d[1], d[0])
                    for s, rgb, h in ((1, (0.23, 0.10, 0.03), 0.155), (-1, (0.62, 0.58, 0.50), 0.0)):
                        p = k.world((c.x, c.y), d, -D / 2 + 0.09, s * (Lg / 2 - 0.06))
                        if h:
                            k.bottle(*p, 0.852, h, 0.029, k.plain("soap", rgb, 0.2, smudge=0.08, smudge_size=0.06))
                        else:
                            k.lathe([(0.0, 0.0), (0.028, 0.0), (0.034, 0.09), (0.031, 0.09), (0.026, 0.006), (0.0, 0.006)], k.ceramic(), (*p, 0.852), "beaker", 40)
                            for a, (lx, ly) in enumerate(((0.012, 0.02), (-0.016, -0.014))):
                                k.pipe([(*p, 0.862), (*k.world(p, d, lx * 1.2, ly * 1.2), 1.03)], 0.0035, k.plain(f"brush{a}", ((0.70, 0.68, 0.62), (0.10, 0.12, 0.12))[a], 0.4), "brush")
            elif t == "bathtub" and fit:
                walls = self.side(f, r.label)
                long = ((0, 1), (0, -1)) if q[1] - q[0] >= q[3] - q[2] else ((1, 0), (-1, 0))
                d = next((n for n in long if not walls[n]), long[0])
                self.drop({"tub_bottom", "tub_rim"}, q, 0.1)
                side = (-d[1], d[0])
                q = [v - e * 0.02 for v, e in zip(self.L.fit(q, r.label), (-1, 1, -1, 1))]
                k.bathtub(dict(zip(("x0", "x1", "y0", "y1"), q)), d, 1 if walls.get(side) else -1)
            elif t == "shower" and fit:
                walls = self.side(f, r.label)
                g = {"x0": (-1, 0), "x1": (1, 0), "y0": (0, -1), "y1": (0, 1)}[f["glass"]]
                ways = [n for n in (((-g[0], -g[1])), (g[1], g[0]), (-g[1], -g[0])) if walls.get(n)]
                self.drop({"shower_mixer_rail_head", "shower_head", "shower_fitting"}, q, 0.25)
                c = ((q[0] + q[1]) / 2, (q[2] + q[3]) / 2)
                if ways:
                    n = (-ways[0][0], -ways[0][1])
                    w = self.wall_point(c, n)
                    k.shower_column(off(w, n), n, min(2.12, self.H - 0.14))
                    if sty and len(ways) > 1:
                        m = (-ways[1][0], -ways[1][1])
                        w = self.wall_point((c[0] - n[0] * 0.12, c[1] - n[1] * 0.12), m)
                        if w:
                            k.shower_shelf(off(w, m), m)
                self.box("stage_shower_tray", q[0] - 0.02 * walls[(-1, 0)], q[1] + 0.02 * walls[(1, 0)], q[2] - 0.02 * walls[(0, -1)], q[3] + 0.02 * walls[(0, 1)], 0.006, 0.037, k.mats.get("floor_tile") or self.M["ceramic"], bevel=0.0) if self.on["bath_tile"] else None
        if fit:
            self.note("bath_fittings", r.name)
        if sty:
            self.stage("decor")
            fixtures = [rect_of(f) for f in r["items"] if f["type"] in WET + ("vanity",)]
            at = self.free_wall(r, 0.56, 0.55, 1.45, ahead=0.6, outside=[(q[0] - 0.02, q[1] + 0.02, q[2] - 0.02, q[3] + 0.02) for q in fixtures])
            if at and r.kind == "bath":
                k.towel_rail(off(at[0], at[1]), at[1], 0.52, 1.22)
            mat = next((f for t in ("bathtub", "shower", "vanity") for f in r["items"] if f["type"] == t), None)
            if mat:
                q = rect_of(mat)
                c = ((q[0] + q[1]) / 2, (q[2] + q[3]) / 2)
                free = [n for n, w in self.side(mat, r.label).items() if not w]
                for n in free:
                    half = ((q[1] - q[0]) if n[0] else (q[3] - q[2])) / 2
                    for w, l in ((0.45, 0.7), (0.4, 0.55)):
                        p = (c[0] + n[0] * (half + 0.06 + w / 2), c[1] + n[1] * (half + 0.06 + w / 2))
                        z = (p[0] - w / 2, p[0] + w / 2, p[1] - l / 2, p[1] + l / 2) if n[0] else (p[0] - l / 2, p[0] + l / 2, p[1] - w / 2, p[1] + w / 2)
                        if (self.L.label[self.L.cells(*z)] == r.label).all() and not any(over(z, e) for e in fixtures):
                            k.rug(*z, (0.80, 0.78, 0.73), pile=0.014, per_m2=90000, name="bath_mat")
                            break
                    else:
                        continue
                    break
            self.note("styling", r.name)

    def laundry(self, r):
        k = self.k
        if self.on["bath_tile"]:
            self.shell_tile(r, walls=False)
        boxes = [rect_of(f) for f in r["items"] if f["type"] == "washer"]
        all_ = (min(q[0] for q in boxes), max(q[1] for q in boxes), min(q[2] for q in boxes), max(q[3] for q in boxes))
        ms, face = [], lambda f: DIR[f["face"]] if f.get("face") else self.L.opens(all_, r.label)  # side by side they look the same way
        for f in (f for f in r["items"] if f["type"] == "washer"):
            d, w = face(f), self.wall_point(f["at"], face(f))  # 3 cm off the wall behind it, whatever the plan's circle says
            self.drop({"washer", "washer_door"}, rect_of(f), 0.1) if self.on["appliances"] else None
            ms.append(dict(f, at=(w[0] + d[0] * 0.33, w[1] + d[1] * 0.33) if w else f["at"]))
        if self.on["appliances"]:
            self.stage("builtin")
            for n, f in enumerate(ms):
                d = face(f)
                k.washer(f["at"], d, 0.0, dryer=n == 1)
                if len(ms) == 1 and self.H > 2.0:
                    k.block("stack_plate", f["at"], d, -0.29, 0.28, -0.295, 0.295, 0.851, 0.871, k.black(), bevel=0.002)
                    k.washer(f["at"], d, 0.872, dryer=True)
            self.note("appliances", r.name)
        lit = any(o.name.split(".")[0] in ("downlight", "room_light", "room_light_area", "stage_lamp") and over((p := self.where(o))[:1] * 2 + p[1:2] * 2, r.rect)
                  for o in bpy.context.scene.objects)
        if not r.windows and not lit:  # a utility room with louvres and no light of its own was night in the photograph: a ceiling panel
            k.lamp("AREA", (r.rect[0] + r.rect[1]) / 2, (r.rect[2] + r.rect[3]) / 2, self.H - 0.03, 22, 0.45, (1.0, 0.9, 0.78))
        d = face(ms[0])
        side = (-d[1], d[0])
        if len(ms) > 1 and self.on["laundry_shelf"]:
            xs, ys = [f["at"][0] for f in ms], [f["at"][1] for f in ms]
            c = (sum(xs) / len(xs), sum(ys) / len(ys))
            w = self.wall_point(c, d)
            if w:
                half = max(math.dist(f["at"], c) for f in ms) + 0.31
                for z in (1.30, 1.66):
                    k.block("laundry_shelf", w, d, 0.0, 0.30, -half, half, z, z + 0.022, self.M["oak"], bevel=0.0015)
                if self.on["styling"]:
                    k.folded(k.world(w, d, 0.15, -half + 0.22), d, 1.322, 0.30, 0.24, 5, [k.towel(), k.towel((0.56, 0.50, 0.43), "towel2")])
                    k.folded(k.world(w, d, 0.15, -half + 0.60), d, 1.322, 0.30, 0.24, 3, [k.towel()])
                    k.toiletries(k.world(w, d, 0.14, half - 0.24), side, 1.322)
                    k.basket(k.world(w, d, 0.15, half - 0.24), 1.682, 0.12, 0.17, False)
                    k.basket(k.world(w, d, 0.15, -half + 0.28), 1.682, 0.12, 0.17)
                self.note("laundry_shelf", r.name)
        if self.on["styling"]:
            self.stage("decor")
            q = rect_of(ms[0])
            for rad in (0.17, 0.14):
                spots = [(x, y) for x in np.arange(r.rect[0] + rad + 0.04, r.rect[1] - rad - 0.03, 0.05) for y in np.arange(r.rect[2] + rad + 0.04, r.rect[3] - rad - 0.03, 0.05)]
                spots = [p for p in spots if self.clear(*p, rad, r, skip=("rug",))]
                if spots:
                    p = min(spots, key=lambda p: math.dist(p, ((q[0] + q[1]) / 2, (q[2] + q[3]) / 2)))
                    k.basket(p, 0.006, rad, 0.30)
                    break
            self.note("styling", r.name)

    def dressing(self, r):
        k = self.k
        if self.on["open_closet"]:
            self.stage("builtin")
            for n, f in enumerate(r["items"]):
                q = rect_of(f)
                d = self.L.opens(q, r.label)
                if f.get("name"):
                    self.drop({f["name"]}, q)
                else:
                    self.drop({"wardrobe", "wardrobe_seam"}, q)
                    self.drop({f"wardrobe_{i}_handle_{j}" for i in range(40) for j in range(1, 12)}, q, 0.08)
                k.closet(dict(zip(("x0", "x1", "y0", "y1"), self.L.fit(q, r.label))), d, self.low, n)
            x, y = (r.rect[0] + r.rect[1]) / 2, (r.rect[2] + r.rect[3]) / 2
            k.lamp("AREA", x, y, self.low - 0.03, 16, 0.5, (1.0, 0.84, 0.66))
            self.note("open_closet", r.name)
        if self.on["styling"]:
            self.stage("decor")
            at = self.free_wall(r, 0.55, 0.0, 1.9, ahead=0.7)
            if at:  # a long mirror on the bare wall
                k.block("mirror_frame", at[0], at[1], 0.0, 0.028, -0.26, 0.26, 0.12, 1.86, self.M["oak"], bevel=0.003)
                k.block("mirror_glass", at[0], at[1], 0.0285, 0.0295, -0.25, 0.25, 0.13, 1.85, self.M["mirror"], bevel=0.0)
            x0, x1, y0, y1 = r.rect
            for f in r["items"]:
                q = rect_of(f)
                d = self.L.opens(q, r.label)
                if d[0]:
                    x0, x1 = (max(x0, q[1]), x1) if d[0] > 0 else (x0, min(x1, q[0]))
                else:
                    y0, y1 = (max(y0, q[3]), y1) if d[1] > 0 else (y0, min(y1, q[2]))
            if min(x1 - x0, y1 - y0) > 0.75:
                w, l = min(0.9, (x1 - x0) - 0.3), min(1.3, (y1 - y0) - 0.3)
                cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
                if not self.swings((cx - 0.2, cx + 0.2, cy - 0.2, cy + 0.2)):
                    self.stage("rug")
                    k.rug(cx - w / 2, cx + w / 2, cy - l / 2, cy + l / 2, (0.80, 0.77, 0.71), pile=0.014)
                    if min(x1 - x0, y1 - y0) > 1.2:  # a pouf to sit on
                        self.stage("decor")
                        m = k.cloth("pouf", "jogging_melange", (0.52, 0.47, 0.40), normal=1.3, sheen=0.5)
                        k.lathe([(0.0, 0.02), (0.19, 0.02), (0.215, 0.06), (0.22, 0.20), (0.215, 0.34), (0.19, 0.39), (0.10, 0.405), (0.0, 0.408)], m, (cx, cy, 0.018), "pouf", curve=6)
            self.note("styling", r.name)

    def entrance(self, r):
        k, box, M = self.k, self.box, self.M
        door, s = r.door, r.door["s"]
        n = (0, s) if door["axis"] == "x" else (s, 0)  # into the flat
        if self.on["entrance_tile"]:
            self.stage("builtin")
            tile = k.mat("entrance_tile", lambda: k.tile("entrance_tile", "XY", (0.6, 0.6), (0.50, 0.475, 0.435), (0.34, 0.32, 0.29), rough=0.28))
            own = [o for o in bpy.context.scene.objects if o.name.startswith("floor_entr")]
            for o in own:
                o.data.materials.clear()
                o.data.materials.append(tile)
            q = r.rect
            if not own:
                box("stage_entrance_floor", *q, 0.0, 0.006, tile, bevel=0.0)
                for e in ((q[0] - 0.05, q[0], q[2], q[3]), (q[1], q[1] + 0.05, q[2], q[3])) if door["axis"] == "x" else ((q[0], q[1], q[2] - 0.05, q[2]), (q[0], q[1], q[3], q[3] + 0.05)):
                    c = ((e[0] + e[1]) / 2, (e[2] + e[3]) / 2)
                    if self.L.at(*c) == r.label and not any(over(rect_of(f), (c[0], c[0], c[1], c[1]), 0.02) for f in r["items"]):
                        box("stage_threshold", *e, 0.0, 0.014, self.M.get("marble") or tile, bevel=0.003)
            self.note("entrance_tile", r.name)
        if not any(o.name.startswith("fixture_") for o in bpy.context.scene.objects):  # the builder's door is a bare slab
            self.stage("builtin")
            e = [b for b in self.bounds() if b[6] == "entrance_door"]
            if e:
                b = e[0]
                face = (b[3] if s > 0 else b[2]) if door["axis"] == "x" else (b[1] if s > 0 else b[0])
                m = (door["a0"] + door["a1"]) / 2
                k.door_lock((m, face) if door["axis"] == "x" else (face, m), n, door["a1"] - door["a0"], b[5])
        for f in r["items"]:
            q = rect_of(f)
            d = self.L.opens(q, r.label)
            if self.on["shoe_cabinet"]:
                self.stage("builtin")
                self.drop({f["name"]}, q) if f.get("name") else self.drop({"wardrobe", "wardrobe_seam"}, q)
                self.drop({f"wardrobe_{i}_handle_{j}" for i in range(40) for j in range(1, 12)}, q, 0.08)
                self.shoes(self.L.fit(q, r.label), d, M[self.case_key("cream", "white")])
                self.note("shoe_cabinet", r.name)
        if self.on["styling"]:
            self.stage("decor")
            x0, x1, y0, y1 = r.rect
            mid = ((x0 + x1) / 2, (y0 + y1) / 2)
            spots = [(x, y) for x in np.arange(x0 + 0.13, x1 - 0.12, 0.04) for y in np.arange(y0 + 0.13, y1 - 0.12, 0.04)]
            j = 0 if door["axis"] == "x" else 1
            spots = [p for p in spots if (p[j] < door["a0"] - 0.06 or p[j] > door["a1"] + 0.06) and self.L.at(*p) == r.label and not any(over(rect_of(f), (p[0] - 0.11, p[0] + 0.11, p[1] - 0.11, p[1] + 0.11)) for f in r["items"])]
            if spots:
                i = 1 - j
                k.umbrella_stand(min(spots, key=lambda p: abs(p[i] - door["c"]) + 0.3 * min(abs(p[j] - r.rect[2 * j]), abs(p[j] - r.rect[2 * j + 1]))))
            # slippers just inside, where the tile ends
            ends = []
            for w in DIR.values():
                e = {(1, 0): x1, (-1, 0): x0, (0, 1): y1, (0, -1): y0}[w]
                p = (e + w[0] * 0.28, mid[1]) if w[0] else (mid[0], e + w[1] * 0.28)
                if w != (-n[0], -n[1]) and self.L.at(*p) == r.label and self.L.at(p[0] + w[0] * 0.4, p[1] + w[1] * 0.4) == r.label and not any(over(rect_of(f), (p[0] - 0.15, p[0] + 0.15, p[1] - 0.15, p[1] + 0.15)) for f in self.plan["furniture"]):
                    ends.append((w, p))
            if ends:
                w, p = ends[0]
                side = (-w[1], w[0])
                for e in (-0.17, 0.17):
                    k.slippers((p[0] + side[0] * e, p[1] + side[1] * e), w)
            self.note("styling", r.name)

    def shoes(self, q, d, mat):
        """A shoe cabinet as Korean flats have it: off the floor with a light under it, doors above and below a lit open shelf."""
        k = self.k
        c = ((q[0] + q[1]) / 2, (q[2] + q[3]) / 2)
        D, Lg = (q[1] - q[0], q[3] - q[2]) if d[0] else (q[3] - q[2], q[1] - q[0])
        top, n = min(self.low, self.H) - 0.004, max(1, round(Lg / 0.42))
        B = lambda name, lx0, lx1, ly0, ly1, z0, z1, m, **kw: k.block(name, c, d, lx0, lx1, ly0, ly1, z0, z1, m, **kw)
        oak, led = self.M["oak"], k.led()
        B("shoe_back", -D / 2, -D / 2 + 0.018, -Lg / 2, Lg / 2, 0.24, top, oak, bevel=0.0)
        for z0, z1 in ((0.24, 0.94), (1.24, top)):
            B("shoe_body", -D / 2 + 0.018, D / 2 - 0.02, -Lg / 2, Lg / 2, z0, z1, mat, bevel=0.0015)
            for i in range(n):
                B("shoe_door", D / 2 - 0.02, D / 2, -Lg / 2 + Lg * i / n + 0.0015, -Lg / 2 + Lg * (i + 1) / n - 0.0015, z0, z1, mat, bevel=0.0015)
        for s in (-1, 1):
            B("shoe_cheek", -D / 2 + 0.018, D / 2, s * (Lg / 2 - 0.009) - 0.009, s * (Lg / 2 - 0.009) + 0.009, 0.9405, 1.2395, oak, bevel=0.0)
        B("shoe_shelf", -D / 2 + 0.018, D / 2, -Lg / 2 + 0.018, Lg / 2 - 0.018, 0.9405, 0.956, oak, bevel=0.001)
        B("shoe_led", D / 2 - 0.06, D / 2 - 0.045, -Lg / 2 + 0.03, Lg / 2 - 0.03, 1.232, 1.239, led, bevel=0.0)
        B("shoe_led", D / 2 - 0.08, D / 2 - 0.065, -Lg / 2 + 0.03, Lg / 2 - 0.03, 0.232, 0.239, led, bevel=0.0)
        for lx, z, e in ((D / 2 - 0.07, 1.225, 3), (D / 2 - 0.09, 0.225, 5)):
            x, y = k.world(c, d, lx, 0.0)
            k.lamp("AREA", x, y, z, e, 0.03 if d[0] else Lg * 0.9, WARM, Lg * 0.9 if d[0] else 0.03)
        if self.on["styling"]:
            e = Lg / 2 - 0.16
            self.G["place"]("ceramic_vase_02", *k.world(c, d, 0.02, e), z=0.956, height=0.19)
            k.lathe([(0.0, 0.0), (0.06, 0.0), (0.10, 0.022), (0.103, 0.022), (0.065, -0.003), (0.0, -0.003)], k.bronze(), (*k.world(c, d, 0.03, -e), 0.96), "key_bowl")
            shoe = k.plain("shoe_leather", (0.045, 0.03, 0.022), 0.35)
            for s in (-1, 1):  # a pair under it
                p = k.world(c, d, 0.02, -Lg / 4 + s * 0.055)
                k.loft([([(x * q1, y * q2 + 0.008 * s * math.sin(x * 12)) for x, y in _sole()], z + 0.006) for q1, q2, z in
                        ((0.98, 0.95, 0.0), (1.0, 1.0, 0.004), (1.0, 1.0, 0.018), (0.97, 0.93, 0.030), (0.92, 0.80, 0.052), (0.80, 0.62, 0.068))], shoe, p, d, "shoe", caps=(True, True))

    def pictures(self):
        """The plan's own pictures, plain colour in a black frame (they read as a switched-off screen): a print of the same size there."""
        if not self.on["art"]:
            return
        self.stage("decor")
        for i, a in enumerate(self.plan.get("art", [])):
            f, c = rect_of(a), ((a["px0"] + a["px1"]) / 2, (a["py0"] + a["py1"]) / 2)
            at = [(f[0] + f[1]) / 2, (f[2] + f[3]) / 2]
            k = 0 if f[1] - f[0] < f[3] - f[2] else 1
            n = [0, 0]
            n[k] = 1 if c[k] > at[k] else -1
            at[k] = f[2 * k] if n[k] > 0 else f[2 * k + 1]  # the wall behind the frame
            if self.drop({"art_frame", "art_print"}, f):
                self.k.picture(at, n, f[3 - 2 * k] - f[2 - 2 * k], a["z1"] - a["z0"], (a["z0"] + a["z1"]) / 2, i, 0.08)
                self.note("art", next((q.name for q in self.L.rooms if over(q.rect, f, 0.2)), "living1"))

    def hall(self):
        """A picture at the end of a corridor, with a light on it."""
        if not self.on["art"]:
            return
        self.stage("decor")
        for r in self.L.rooms:
            if r.kind != "entrance":
                continue
            rooms = [q.rect for q in self.L.rooms if q is not r and q.label == r.label]
            at = self.free_wall(r, 0.62, 0.95, 1.95, outside=rooms + [r.rect], ahead=2.0)
            if at:
                p, n, _ = at
                self.k.picture(p, n, 0.56, 0.78, 1.52, 2, 0.08)
                self.k.lamp("SPOT", p[0] + n[0] * 0.65, p[1] + n[1] * 0.65, self.low - 0.03, 14, 0.03, rot=Vector((-n[0] * 0.65, n[1] * 0.65, 1.52 - self.low)).to_track_quat("-Z", "Y").to_euler())
                self.note("art", "hall")

    # -------------------------------------------------------- light and camera
    def light(self):
        G, o, view = self.G, self.G["OPTS"], self.G["scene"].view_settings
        view.view_transform = "AgX"
        for look in ("AgX - High Contrast", "High Contrast"):
            try:
                view.look = look
                break
            except TypeError:
                pass
        view.use_white_balance, view.white_balance_temperature = True, float(o.get("kelvin", 5700))  # between the lamps and the sky, as a camera is set
        if "bloom" not in o:  # a lens's glow round the window and the lamps
            o["bloom"], o["bloom_over"] = 0.10, 2.5
            lookkit.bloom(G["scene"], o)
        G["sun"].angle = math.radians(1.6)
        if "clamp" not in o:
            G["scene"].cycles.sample_clamp_indirect = 6
        # the sun a little off the living room's main window, low
        az = 242.0
        for r in self.L.rooms:
            if r.kind == "living" and r.windows:
                w = r.windows[0]
                out = (0, -w["s"]) if w["axis"] == "x" else (-w["s"], 0)
                az = (math.degrees(math.atan2(-out[1], out[0])) - 28) % 360
        inside = dict(exposure=0.85, sun=7.0, sky=1.5, az=az, el=24.0)
        own = "INSIDE" in G
        if own:
            G["INSIDE"].update(inside)
        names = dict(exposure="exposure", sun="sun", sky="sky", az="sun_az", el="sun_el")
        v = {k: float(o.get(names[k], d)) for k, d in inside.items()}
        plain = G["interior"]

        def interior(*a, **kw):
            while self.hidden:  # a door taken off for the shot before
                self.hidden.pop().hide_render = False
            cam = plain(*a, **kw)
            if not own:  # a builder that fixes its own light: ours instead
                view.exposure, G["sun"].energy = v["exposure"], v["sun"]
                G["aim_sun"](v["az"], v["el"])
                G["bg"].inputs["Strength"].default_value = v["sky"]
            return cam
        G["interior"] = interior

    def shot(self, p0, p1, lens, eye, tz, fstop=None, ev=0.0, clip=None, doors=None):
        G = self.G

        def go():
            cam = G["interior"](tuple(p0), tuple(p1), lens, eye=eye)
            a, b = G["P"](*p0), G["P"](*p1)
            cam.location, cam.rotation_euler = (a.x, a.y, eye), (Vector((b.x, b.y, eye)) - Vector((a.x, a.y, eye))).to_track_quat("-Z", "Y").to_euler()
            # the camera stays level and the lens shifts, as an architecture photographer keeps a room's verticals upright
            cam.data.lens, cam.data.shift_y = lens, (tz - eye) / (b - a).length * lens / 36
            if fstop:
                cam.data.dof.use_dof, cam.data.dof.aperture_fstop = True, fstop
                cam.data.dof.focus_distance = (b - a).length
            if clip:  # it stands back behind the wall at its back, which it does not see
                cam.data.clip_start = clip
            if doors:  # a leaf that stands open into a small room is taken off its hinges for the picture
                for o in G["scene"].objects:
                    n = o.name.split(".")[0]
                    if n.startswith(("door_leaf", "door_handle", "fixture_handle")):
                        x, y, _ = self.where(o)
                        if doors[0] < x < doors[1] and doors[2] < y < doors[3] and not o.hide_render:
                            o.hide_render = True
                            self.hidden.append(o)
                bpy.context.view_layer.update()
                v = (Vector((b.x, b.y, 0)) - Vector((a.x, a.y, 0))).normalized()
                for o in G["scene"].objects if clip else ():  # a thin thing the cut runs through shows its inside: leave it out
                    if o.name.startswith("stage_") and o.type == "MESH" and not o.hide_render:
                        t = [(o.matrix_world @ Vector(c) - cam.location).dot(v) for c in o.bound_box]
                        if min(t) < clip < max(t) and max(t) - min(t) < 0.07:
                            o.hide_render = True
                            self.hidden.append(o)
            G["scene"].view_settings.exposure += ev
            return cam
        return go

    def cameras(self):
        bpy.context.view_layer.update()
        self.dg = bpy.context.evaluated_depsgraph_get()
        self.shell = {o.name for o in bpy.context.scene.objects if o.name.split(".")[0] in ("walls", "ceiling", "skirting") or o.name.startswith(("lintel", "stage_wall_tile", "stage_band", "stage_rise", "stage_lip"))}
        for o, s in self.G["PARTS"]:
            try:
                if s in ("walls", "ceiling"):
                    self.shell.add(o.name)
            except ReferenceError:  # taken out since
                pass
        solid = self.bounds()
        self.pieces = [(*rect_of(f), kind_of(f)) for f in self.plan["furniture"] if f["type"] not in ("rug", "pendant")] + [(*rect_of(b), "box") for b in self.plan.get("boxes", [])]
        for r in self.L.rooms:  # what has to be whole in the room's picture: the boxes of what stands on each of its main pieces
            r["whole"] = []
            for f in r["items"]:
                w = WHOLE.get(kind_of(f), 0.0) * (2.0 if r.kind == "dressing" and f["type"] == "wardrobe" else 1.0)
                q = rect_of(f)
                b = [c for c in solid if q[0] - 0.05 <= (c[0] + c[1]) / 2 <= q[1] + 0.05 and q[2] - 0.05 <= (c[2] + c[3]) / 2 <= q[3] + 0.05 and c[5] > 0.05
                     and c[1] - c[0] < 4 and c[3] - c[2] < 4]
                if w:
                    r["whole"].append((w, (min(c[0] for c in b), max(c[1] for c in b), min(c[2] for c in b), max(c[3] for c in b), max(0.0, min(c[4] for c in b)),
                                           min(max(c[5] for c in b), 1.2)) if b else (*q, 0.0, 0.85)))  # the body: a mirror cabinet above a basin may leave the frame
        for r in self.L.rooms:
            a, kw = self.wide(r) if r.kind in ("living", "bedroom") else self.straight(r)
            self.shots["room_" + r.name] = self.shot(*a, **kw)
        p = self.kitchen_view()
        if p:
            self.shots["room_kitchen"] = self.shot(*p)
        # a camera set by hand in plan.json is measured too: the room's line then reads what the still shows (Wangsuk 59A bedroom 2
        # printed the stager's cabinet cut 14% while its hand-set camera showed none, 2026-12-18)
        rooms = {"room_" + r.name: r for r in self.L.rooms}
        if self.kitchen_room:
            rooms["room_kitchen"] = self.kitchen_room
        for name, s in self.hint.get("shots", {}).items():
            a = (s["from"], s["to"], s["lens"], s.get("eye", 1.3), s.get("look", 1.15), s.get("fstop"), s.get("ev", 0.0), s.get("clip"))
            self.shots[name] = self.shot(*a)
            if name in rooms:
                self.framed[rooms[name].name] = dict(self.framing(rooms[name], a, dict(clip=s.get("clip"))), hand=True)

    def blocked(self, p, q, rects):
        for t in np.linspace(0.06, 0.97, 40):
            x, y = p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t
            if not self.L.at(x, y) or any(r[0] < x < r[1] and r[2] < y < r[3] for r in rects):
                return True
        return False

    def wide(self, r):
        """Where a photographer would stand in a living room or a bedroom: far back, off the axis, the window to one side."""
        x0, x1, y0, y1 = r.rect
        tall = [rect_of(f) for f in r["items"] if f["type"] in ("wardrobe", "kids_shelf")] + [rect_of(b) for b in self.plan.get("boxes", []) if b.get("z1", 9) > 1.2]
        low = [rect_of(f) for f in self.plan["furniture"] if f["type"] not in ("rug", "pendant")]
        K = self.plan.get("kitchen", {})
        if K:
            low += [tuple(K["run"])] + [rect_of(c) for c in K.get("counters", [])]
            tall.append((K["fridge"][0], K["fridge"][1], *K["run"][2:]))
        win = r.windows[0] if r.windows else None
        out = None if not win else ((0, -win["s"]) if win["axis"] == "x" else (-win["s"], 0))
        if r.get("lamp"):
            low.append((r["lamp"][0] - 0.2, r["lamp"][0] + 0.2, r["lamp"][1] - 0.2, r["lamp"][1] + 0.2))
        if r.kind == "bedroom":
            bed = next(f for f in r["items"] if f["type"] == "bed" and over(rect_of(f), r["seed"]))
            b, d = rect_of(bed), DIR[bed["head"]]
            aim, front = ((b[0] + b[1]) / 2 + d[0] * 0.35, (b[2] + b[3]) / 2 + d[1] * 0.35), (-d[0], -d[1])
        else:
            s = r["seed"]
            aim, front = ((s[0] + s[1]) / 2, (s[2] + s[3]) / 2), None
            if win:  # towards the window end of the lounge
                aim = (aim[0] + out[0] * 0.5, aim[1] + out[1] * 0.5)
        seen = []
        for x in np.arange(x0 + 0.28, x1 - 0.27, 0.12):
            for y in np.arange(y0 + 0.28, y1 - 0.27, 0.12):
                if self.L.at(x, y) != r.label or any(over(q, (x, x, y, y), 0.14) for q in low) or any(over(q, (x, x, y, y), 0.22) for q in tall):
                    continue
                v = (aim[0] - x, aim[1] - y)
                dist = math.hypot(*v)
                if dist < 1.2 or self.blocked((x, y), aim, tall):
                    continue
                v = (v[0] / dist, v[1] / dist)
                s = min(dist, 4.6 if r.kind == "living" else 3.6)
                s -= 0.9 * max(0.0, abs(v[0]) - 0.94) / 0.06 + 0.9 * max(0.0, abs(v[1]) - 0.94) / 0.06  # not square on to a wall
                if out:
                    w = v[0] * out[0] + v[1] * out[1]
                    s -= 1.6 * max(0.0, -w) + 1.2 * max(0.0, w - 0.86)  # never with its back to the window, nor straight into it
                if front:
                    f = -(v[0] * front[0] + v[1] * front[1])
                    s += 1.2 * min(f, 0.75)  # from the foot of the bed
                near = min((math.hypot(max(q[0] - x, 0, x - q[1]), max(q[2] - y, 0, y - q[3])) for q in low if self.ahead((x, y), v, q)), default=9)
                s -= 2.2 * max(0.0, (0.95 if r.kind == "living" else 0.7) - near)  # nothing big right before the lens
                if r.get("lamp"):  # its shade hangs at the lens's own height and fills a corner of the frame from twice as far as a sofa does
                    u = (r["lamp"][0] - x, r["lamp"][1] - y)
                    if u[0] * v[0] + u[1] * v[1] > 0.6 * math.hypot(*u):
                        s -= 2.2 * max(0.0, 1.9 - math.hypot(*u))
                a0 = math.atan2(v[1], v[0])
                s -= 5.0 * np.mean([self.blocked((x, y), (x + 1.3 * math.cos(a0 + e), y + 1.3 * math.sin(a0 + e)), tall) for e in np.radians(np.linspace(-42, 42, 15))])
                seen.append((s, (float(x), float(y))))
        shot = ((18, 1.28, 1.08), {}) if r.kind == "living" else ((19, 1.22, 0.98), dict(ev=0.25))
        # the rule's best few, then what each would show: a wardrobe's end 1.4 m off can still fill a third of the frame
        seen = sorted(seen, reverse=True) or [(0.0, (x0 + 0.3, y0 + 0.3))]
        shots = [((c[1], aim, *shot[0]), shot[1]) for c in seen]
        m = self.framing(r, *shots[0])
        if m["cover"] <= 0.2:
            self.framed[r.name] = m
            return shots[0]
        # a piece that is not what the room is for (a wardrobe's end, a shelf) covers a fifth of the frame: every other place the rule
        # allows, by what it would show
        def turn(p, deg):  # the same place, looking a little to one side
            v, c = (aim[0] - p[0], aim[1] - p[1]), math.radians(deg)
            return (p[0] + v[0] * math.cos(c) - v[1] * math.sin(c), p[1] + v[0] * math.sin(c) + v[1] * math.cos(c))
        more = [(c, deg) for c in seen[:60] for deg in (0, -12, -6, 6, 12)]
        shots = [((c[1], turn(c[1], deg), *shot[0]), shot[1]) for c, deg in more]
        k = self.pick(r, shots, [0.06 * c[0] - 0.01 * abs(deg) for c, deg in more])
        if self.framed[r.name]["score"] + 0.06 * more[k][0][0] < m["score"] + 0.06 * seen[0][0] + 0.2:  # only what is clearly better
            self.framed[r.name] = m
            return shots[0]
        return shots[k]

    def kitchen_view(self):
        """Back in the open plan with the run of units and the refrigerator both in the frame, each seen from its front."""
        K = self.plan.get("kitchen")
        if not K:
            return None
        x0, x1, y0, y1 = K["run"]
        run, lab = ((x0 + x1) / 2, y1), self.L.home((x0, x1, y1 + 0.1, y1 + 0.5))
        low = [rect_of(f) for f in self.plan["furniture"] if f["type"] not in ("rug", "pendant")] + [tuple(K["run"])] + [rect_of(c) for c in K.get("counters", [])]
        tall = [rect_of(f) for f in self.plan["furniture"] if f["type"] in ("wardrobe", "kids_shelf")] + [rect_of(b) for b in self.plan.get("boxes", []) if b.get("z1", 9) > 1.2]
        low += [(r["lamp"][0] - 0.2, r["lamp"][0] + 0.2, r["lamp"][1] - 0.2, r["lamp"][1] + 0.2) for r in self.L.rooms if r.get("lamp")]
        kept = across_sink(self.plan)
        aisle, passes = [a for _, _, a, _ in kept], []
        for cold in (self.cold, None):
            seen = []
            passes.append(seen)
            for x in np.arange(x0 - 4.0, x1 + 4.0, 0.15):
                for y in np.arange(y1 + 1.2, y1 + 5.6, 0.15):
                    if self.L.at(x, y) != lab or any(over(q, (x, x, y, y), 0.2) for q in low + tall) or not all(self.L.at(x + a, y + b) == lab for a, b in ((0.25, 0), (-0.25, 0), (0, 0.25), (0, -0.25))):
                        continue
                    eyes = [((run[0] - x, run[1] - y), (0, 1))] + ([((cold[0][0] - x, cold[0][1] - y), cold[1])] if cold else [])
                    n = [(math.hypot(*v) or 1, v, f) for v, f in eyes]
                    front = [-(v[0] * f[0] + v[1] * f[1]) / m for m, v, f in n]
                    if min(front) < 0.3 or self.blocked((x, y), (run[0], run[1] + 0.05), tall) or cold and self.blocked((x, y), (cold[0][0] + cold[1][0] * 0.12, cold[0][1] + cold[1][1] * 0.12), tall):
                        continue
                    u = [(v[0] / m, v[1] / m) for m, v, _ in n]
                    if cold and u[0][0] * u[1][0] + u[0][1] * u[1][1] < 0.45:
                        continue
                    v = (sum(q[0] for q in u) / len(u), sum(q[1] for q in u) / len(u))
                    m = math.hypot(*v)
                    v = (v[0] / m, v[1] / m)
                    near = min((math.hypot(max(q[0] - x, 0, x - q[1]), max(q[2] - y, 0, y - q[3])) for q in low if self.ahead((x, y), v, q)), default=9)
                    a0 = math.atan2(v[1], v[0])
                    shut = np.mean([self.blocked((x, y), (x + 1.6 * math.cos(a0 + e), y + 1.6 * math.sin(a0 + e)), tall) for e in np.radians(np.linspace(-40, 40, 13))])
                    s = -4.0 * shut + 0.5 * min(n[0][0], 4.2) + sum(min(f, 0.8) for f in front) - 2.0 * max(0.0, 0.8 - near)
                    seen.append((s, (float(x), float(y)), (float(x + v[0] * n[0][0]), float(y + v[1] * n[0][0]))))
            if seen and not aisle:
                break
        seen = next((s for s in passes if s), None)
        if not seen:
            return None
        # a kept island's aisle shows only from its open end, where a refrigerator on a side wall is seen side-on (84E,
        # 2026-12-17): those places go to the rays too, which weigh the refrigerator with the rest
        pool = seen + [c for s in passes if s is not seen for c in s] if aisle else seen
        # what the rule's best few would show: on 59D (2026-12-17) a wall took a third of the frame, on 114A2 the dining chairs its foot
        seen.sort(reverse=True)
        f0, f1 = (K["fridge"][0], K["fridge"][1]) if K.get("fridge") else (x0, x1)
        cs = [rect_of(c) for c in K.get("counters", [])] + [q for *_, q in kept]
        zone = (min([x0, f0] + [c[0] for c in cs]), max([x1, f1] + [c[1] for c in cs]), y0, max([y1 + 1.3] + [c[3] + 0.4 for c in cs]))
        kr = Room(kind="kitchen", name="kitchen", label=lab, rect=zone, items=[], windows=[], enough=0.75, least=0.7, whole_w=3.0,
                  whole=[(2.0, (x0, x1, y0, y1, 0.0, min(K.get("uppers_z", 1.5) + 0.7, self.H - 0.05)))] + ([(1.0, (f0, f1, y0, y1, 0.0, 1.85))] if K.get("fridge") else [])
                  + [(1.5, (*q[:4], 0.0, 0.9)) for *_, q in kept],  # a kept island whole, not a corner of worktop at the frame's edge (59A)
                  aisle=aisle)  # a kept island: the floor between it and the sink must show
        self.kitchen_room = kr  # a kitchen camera set by hand is measured against the same

        def turn(c, deg):
            p, q = c[1], c[2]
            v, r_ = (q[0] - p[0], q[1] - p[1]), math.radians(deg)
            return (p[0] + v[0] * math.cos(r_) - v[1] * math.sin(r_), p[1] + v[0] * math.sin(r_) + v[1] * math.cos(r_))
        rule = ((seen[0][1], seen[0][2], 20, 1.35, 1.15, None, 0.2), {})
        m = self.framing(kr, *rule)
        if m["whole"] >= 0.9 and m["near"] <= 0.05 and m["hog"] <= 0.12 and m["room"] >= 0.7 and m["lamp"] <= 0.015 and m["aisle"] >= AISLE:
            self.framed["kitchen"] = m
            return rule[0]
        # every place the rule allows, on a coarse grid of rays (the rule likes standing far back: on 59D that put the kitchen at the end
        # of a corridor of wall), then the best sixteen turned a little and with wider lenses
        bias = lambda c: 0.03 * (c[0] - seen[0][0])
        # sixteen places at least 0.45 m apart: the best sixteen of Wangsuk 59A (2026-12-18) all stood at the end of one corridor
        # behind the tall units, and the open floor 1 m nearer, where the whole kitchen shows, never reached the rays
        rough = []
        for c in sorted(pool, key=lambda c: -(self.framing(kr, (c[1], c[2], 20, 1.35, 1.15, None, 0.2), {}, nx=10, ny=6)["score"] + bias(c))):
            if all(math.hypot(c[1][0] - q[1][0], c[1][1] - q[1][1]) >= 0.45 for q in rough):
                rough.append(c)
            if len(rough) == 16:
                break
        more = [(c, deg, lens) for c in rough for deg in (0, -8, 8) for lens in (20, 18, 16) + ((14,) if aisle else ())]
        shots = [((c[1], turn(c, deg), lens, 1.35, 1.15, None, 0.2), {}) for c, deg, lens in more]
        k = self.pick(kr, shots, [bias(c) - 0.005 * abs(deg) for c, deg, lens in more], keep=8)
        if self.framed["kitchen"]["score"] < m["score"] + 0.1:  # only what is clearly better
            self.framed["kitchen"] = m
            return rule[0]
        return shots[k][0]

    def meter(self, name, aim=0.28):
        """What an exposure meter would change for this shot: a small render, read in scene light, the window left out."""
        G, sc = self.G, self.G["scene"]
        keep = sc.render.resolution_x, sc.render.resolution_y, sc.cycles.samples, sc.render.filepath, sc.render.image_settings.file_format
        path = os.path.join(bpy.app.tempdir, "stage_meter.exr")
        sc.camera = G["SHOT"][name]()
        sc.render.resolution_x, sc.render.resolution_y, sc.cycles.samples = 192, 108, 24
        sc.render.image_settings.file_format, sc.render.filepath = "OPEN_EXR", path
        bpy.ops.render.render(write_still=True)
        im = bpy.data.images.load(path, check_existing=False)
        a = np.empty(len(im.pixels), np.float32)
        im.pixels.foreach_get(a)
        bpy.data.images.remove(im)
        sc.render.resolution_x, sc.render.resolution_y, sc.cycles.samples = keep[:3]
        sc.render.image_settings.file_format = keep[4]
        sc.render.filepath = keep[3]
        y = a.reshape(-1, 4)[:, :3] @ np.array([0.2126, 0.7152, 0.0722], np.float32) * 2 ** sc.view_settings.exposure
        y = y[(y > 0.004) & (y < 2.5)]
        return float(np.clip(math.log2(aim / math.exp(np.log(y).mean())), -1.0, 0.4)) if y.size > 500 else 0.0

    @staticmethod
    def ahead(p, v, q):
        c = ((q[0] + q[1]) / 2 - p[0], (q[2] + q[3]) / 2 - p[1])
        n = math.hypot(*c) or 1
        return (c[0] * v[0] + c[1] * v[1]) / n > 0.70

    def straight(self, r):
        """A small room, square on from behind one of its walls, which the near clip cuts away: as far back as makes the room's own
        width fill the frame."""
        x0, x1, y0, y1 = r.rect
        if r.kind == "entrance":  # from the flat towards the door
            n = (0, r.door["s"]) if r.door["axis"] == "x" else (r.door["s"], 0)
            m = (r.door["a0"] + r.door["a1"]) / 2
            c = (m, r.door["c"] + n[1] * 0.1) if n[1] else (r.door["c"] + n[0] * 0.1, m)
            far = 0.0
            while far < 3.4 and self.L.at(c[0] + n[0] * (far + 0.2), c[1] + n[1] * (far + 0.2)) == r.label:
                far += 0.05
            p = (c[0] + n[0] * far, c[1] + n[1] * far)
            return (p, c, 18 if far < 2.8 else 22, 1.25, 1.12), dict(ev=0.6)
        main = {"bath": "vanity", "powder": "vanity", "laundry": "washer", "dressing": "wardrobe"}[r.kind]
        weight = {main: 2.0, "toilet": 1.0, "bathtub": 1.4, "shower": 0.6}
        ways = {}
        for d in DIR.values():  # how well the room reads looking this way
            i = 0 if d[0] else 1
            lo, hi = r.rect[2 * i], r.rect[2 * i + 1]
            v = 0.35 * min(hi - lo, 2.5)
            for f in r["items"]:
                q = rect_of(f)
                far = ((q[2 * i] + q[2 * i + 1]) / 2 - lo) / (hi - lo)
                far = min(max(far if d[i] > 0 else 1 - far, 0.0), 1.0)
                face = DIR[f["face"]] if f.get("face") else self.L.opens(q, r.label) if f["type"] in ("wardrobe", "washer") else (0, 0)
                toward = -(face[0] * d[0] + face[1] * d[1])
                w = weight.get(f["type"], 0.0)
                if f["type"] == "wardrobe":
                    v -= 0.2 * (abs(toward) < 0.5)
                    w *= max(q[1] - q[0], q[3] - q[2]) / 1.5
                v += w * (min(far, 0.8) + (0.5 if toward > 0.5 else -1.2 if toward < -0.5 else 0.0))
                if f["type"] == "shower" and f["glass"][0] == "xy"[i] and far < 0.5:
                    v -= 2.0  # a pane of glass right across the view
                if f["type"] in ("wardrobe", "vanity") and far < 0.3 and abs(toward) > 0.5:
                    v -= 2.0
            ways[d] = v
        g = self.extent(r.label)
        doors = (g[0] - 0.15, g[1] + 0.15, g[2] - 0.15, g[3] + 0.15)
        # the rule's shot: square on from behind the wall at the back of the best way, cut away; a room hardly a room, through its door
        d = max(ways, key=ways.get)
        rule = self.cutaway(r, d, doors)
        i = 0 if d[0] else 1
        a0, a1 = r.rect[2 - 2 * i], r.rect[3 - 2 * i]
        aisle = a1 - a0 if r.kind != "dressing" else a1 - a0 - sum(min(rect_of(f)[1] - rect_of(f)[0], rect_of(f)[3] - rect_of(f)[2]) for f in r["items"] if not self.L.opens(rect_of(f), r.label)[i])
        m = self.framing(r, *rule)
        if r.rect[2 * i + 1] - r.rect[2 * i] >= 1.1 and aisle >= 1.25 and m["cut"] <= 0.08 and m["whole"] >= 0.5:
            self.framed[r.name] = m
            return rule
        # hardly a room (seen from the other side of its door it was mostly the wall round the door), the cut goes through the inside of
        # something, or half the main pieces are out of the frame: every way in instead, cut away from each wall or through each door, standing in it or back from it, and the one
        # whose frame shows the room best
        if not (r.rect[2 * i + 1] - r.rect[2 * i] >= 1.1 and aisle >= 1.25):
            rule = self.back_from_door(r, g, doors) or rule
        shots = [rule] + [self.cutaway(r, e, doors) for e in DIR.values()] + self.doorway(r, g, doors)

        def way(p, q):
            v = (q[0] - p[0], q[1] - p[1])
            return ways[max(DIR.values(), key=lambda d: d[0] * v[0] + d[1] * v[1])]
        return shots[self.pick(r, shots, [0.2] + [0.15 * way(a[0], a[1]) for a, _ in shots[1:]])]

    def cutaway(self, r, d, doors):
        """Square on from behind the wall at the camera's back, which the near clip cuts away: as far back as makes the room's own
        width fill the frame."""
        i = 0 if d[0] else 1
        lo, hi = r.rect[2 * i], r.rect[2 * i + 1]
        # the wall at the camera's back is cut where the whole width is open: a step in it would fill the frame with its inside
        a0, a1, s = r.rect[2 - 2 * i], r.rect[3 - 2 * i], d[i]
        far, near = (hi, lo) if s > 0 else (lo, hi)
        for a in np.linspace(a0 + 0.05, a1 - 0.05, 30):
            c = far - s * 0.08
            while s * (c - near) > 0 and self.L.at(*((c, a) if i == 0 else (a, c))) == r.label:
                c -= s * 0.01
            if s * (c - near) < 0.45:
                near = c if s * (c - near) > 0 else near
        lo, hi = (near + 0.012, hi) if s > 0 else (lo, near - 0.012)
        c, m = near + s * 0.15, (a0 + a1) / 2  # and as wide as the room is there
        while self.L.at(*((c, a0) if i == 0 else (a0, c))) != r.label and a0 < m:
            a0 += 0.01
        while self.L.at(*((c, a1) if i == 0 else (a1, c))) != r.label and a1 > m:
            a1 -= 0.01
        w = a1 - a0
        lens = 21 if w < 2.0 else 20
        back = w * lens / 36 * 0.96
        mid = (a0 + a1) / 2
        e, t = (lo - back, hi) if d[i] > 0 else (hi + back, lo)
        p, q = ((e, mid), (t, mid)) if i == 0 else ((mid, e), (mid, t))
        return (p, q, lens, 1.25, 1.12), dict(ev=0.3 if r.windows else 0.6, clip=back + 0.004, doors=doors)

    def back_from_door(self, r, g, doors):
        """Hardly a room: seen through its own door, from as far back on the other side as there is floor."""
        o = next((o for o in self.L.openings if o["kind"] == "door" and over((o["x0"], o["x1"], o["y0"], o["y1"]), g, 0.2)), None)
        if not o:
            return None
        i = 0 if o["axis"] == "y" else 1
        lo, hi = r.rect[2 * i], r.rect[2 * i + 1]
        s = 1 if o[("x0", "y0")[i]] < (lo + hi) / 2 else -1
        t = hi if s > 0 else lo
        m = (o["x0"] + o["x1"], o["y0"] + o["y1"])[1 - i] / 2
        far = 0.0
        edge, shut = o[("x1", "y1")[i]] if s < 0 else o[("x0", "y0")[i]], [rect_of(f) for f in self.plan["furniture"] if f["type"] != "rug"]
        while far < 1.9:
            c = (edge - s * (far + 0.12), m) if i == 0 else (m, edge - s * (far + 0.12))
            if far > 0.05 and not self.L.at(*c) or any(over(q, (c[0], c[0], c[1], c[1]), 0.1) for q in shut):
                break
            far += 0.05
        e = edge - s * far
        p, q = ((e, m), (t, m)) if i == 0 else ((m, e), (m, t))
        lens = float(np.clip(36 * (far + 0.15) / (1.75 * (o[("y1", "x1")[i]] - o[("y0", "x0")[i]])), 17, 17 if r.kind == "laundry" else 28))
        return (p, q, lens, 1.2, 1.1), dict(ev=0.6, doors=doors)

    def doorway(self, r, g, doors):
        """Through each of the room's doors: standing in it, or back from it on the other side and a little to either side of it."""
        out, shut = [], [rect_of(f) for f in self.plan["furniture"] if f["type"] not in ("rug", "pendant")]
        for o in self.L.openings:
            if o["kind"] != "door" or not over((o["x0"], o["x1"], o["y0"], o["y1"]), g, 0.2):
                continue
            i = 0 if o["axis"] == "y" else 1  # the way through it
            lo, hi = r.rect[2 * i], r.rect[2 * i + 1]
            s = 1 if o[("x0", "y0")[i]] < (lo + hi) / 2 else -1  # into the room
            m = (o["x0"] + o["x1"], o["y0"] + o["y1"])[1 - i] / 2
            half = (o[("y1", "x1")[i]] - o[("y0", "x0")[i]]) / 2
            edge = o[("x0", "y0")[i]] if s > 0 else o[("x1", "y1")[i]]  # its face away from the room
            a0, a1 = r.rect[2 - 2 * i], r.rect[3 - 2 * i]
            t = (hi if s > 0 else lo) - s * 0.35
            aims = [(t, (a0 + a1) / 2), (t, a0 + 0.35), (t, a1 - 0.35)]
            for back in (-0.08, 0.35, 0.75, 1.15, 1.6, 2.1):
                for side in ((0.0,) if back < 0 else (0.0, -0.6 * half, 0.6 * half)):
                    c, a = edge - s * back, m + side
                    p = (c, a) if i == 0 else (a, c)
                    if back > 0 and (self.L.at(*p) in (0, r.label) or any(over(q, (p[0], p[0], p[1], p[1]), 0.18) for q in shut)):
                        continue
                    for aim in aims:
                        q = aim if i == 0 else aim[::-1]
                        for lens in ((16, 18) if back < 0.5 else (18, 20)):
                            out.append(((p, q, lens, 1.25, 1.12), dict(ev=0.6, doors=doors)))
        return out

    def pick(self, r, shots, bias, keep=5):
        """The shot whose frame scores best: all of them on a coarse grid of rays, the best few again on a fine one."""
        rough = sorted(range(len(shots)), key=lambda k: -(self.framing(r, *shots[k], nx=10, ny=6)["score"] + bias[k]))[:keep]
        fine = {k: self.framing(r, *shots[k]) for k in rough}
        k = max(rough, key=lambda k: fine[k]["score"] + bias[k])
        self.framed[r.name] = fine[k]
        if os.environ.get("STAGING_DEBUG"):
            for j in sorted(set(rough) | {0}, key=lambda j: -(fine.get(j) or self.framing(r, *shots[j]))["score"] - bias[j]):
                m = fine.get(j) or self.framing(r, *shots[j])
                a = shots[j][0]
                print(f"  {r.name} {'*' if j == k else ' '}{j:3d} {m['score'] + bias[j]:+.2f} bias {bias[j]:+.2f} from {a[0][0]:.2f},{a[0][1]:.2f} to {a[1][0]:.2f},{a[1][1]:.2f} lens {a[2]} clip {shots[j][1].get('clip') or 0:.2f} "
                      + " ".join(f"{q} {m[q]:.2f}" for q in ("room", "thing", "whole", "bare", "cut", "close", "near", "hog", "cover", "lamp", "aisle", "edge")) + f" {m['cutby'] or ''}")
        return k

    def framing(self, r, a, kw, nx=32, ny=18):
        """What a shot would show, from rays on a coarse grid of its frame, nothing rendered: the shares of the frame that are inside
        the room, things in it, bare wall within 0.8 m of the lens, the inside of a wall the near clip cut, a thing within 0.5 m of the
        lens or of the cut, and
        the most that one thing within 1.8 m covers. A score from them."""
        p0, p1, lens, eye, tz = a[:5]
        if self.G.get("FILM"):  # a film walks its own path and never takes these stills: the rule's cameras, nothing measured
            return dict(room=1.0, thing=0.0, whole=1.0, bare=0.0, cut=0.0, close=0.0, near=0.0, hog=0.0, cover=0.0, lamp=0.0, aisle=1.0, edge=0.0, cutby={}, score=0.0)
        clip, doors = kw.get("clip"), kw.get("doors")
        sc, dg, shell = self.G["scene"], self.dg, self.shell
        A, B = self.P(*p0), self.P(*p1)
        f = Vector((B.x - A.x, B.y - A.y, 0.0))
        dist = f.length
        f.normalize()
        right, up = f.cross(Vector((0, 0, 1))), Vector((0, 0, 1))
        W, H = sc.render.resolution_x, sc.render.resolution_y
        sx, sy = (36.0, 36.0 * H / W) if W >= H else (36.0 * W / H, 36.0)
        shift = (tz - eye) / dist * lens / 36 * 36
        o = Vector((A.x, A.y, eye))
        x0, x1, y0, y1 = r.rect
        n = dict(room=0, thing=0, bare=0, cut=0, close=0, near=0)
        hog, cover, cuts, cutby = {}, {}, {}, {}
        rim, rimmed = {}, set()  # pieces near the lens, and which of them the frame's sides or bottom cut

        def straddle(ob):  # is the object cut by the near clip (its box on both sides of it)? Faces turned the wrong way are not a cut
            if ob.name not in cuts:
                t = [(ob.matrix_world @ Vector(c) - o).dot(f) for c in ob.bound_box]
                cuts[ob.name] = (min(t) < clip < max(t)) + (min(t) < clip < max(t) and max(t) - min(t) < 0.07 and ob.name.startswith("stage_"))
            return {ob.name} if cuts[ob.name] else set()
        for i in range(nx):
            for j in range(ny):
                d = (right * (((i + 0.5) / nx - 0.5) * sx) + up * (((j + 0.5) / ny - 0.5) * sy + shift) + f * lens).normalized()
                start = o + d * ((clip or 0.05) / d.dot(f))
                for _ in range(8):  # through what the shot takes away
                    hit, loc, nrm, _i, ob, _m = sc.ray_cast(dg, start, d, distance=40.0)
                    if not hit:
                        break
                    nm = ob.name.split(".")[0]
                    if ob.hide_render or clip and straddle(ob) and cuts[ob.name] == 2 or doors and nm.startswith(("door_leaf", "door_handle", "fixture_handle")) and \
                            doors[0] < loc.x + self.G["CX"] < doors[1] and doors[2] < self.G["CY"] - loc.y < doors[3]:
                        start = loc + d * 0.003
                        continue
                    break
                if not hit:
                    continue
                t = (loc - o).length
                x, y = loc.x + self.G["CX"], self.G["CY"] - loc.y
                wall = ob.name in shell
                if clip and nrm.dot(d) > 0.1 and (wall or ob.name in straddle(ob)):  # the inside of a wall the cut went through, or of what stands behind one
                    n["cut"] += 1
                    cutby[ob.name] = cutby.get(ob.name, 0) + 1
                    continue
                if wall and t < 0.8:
                    n["bare"] += 1
                key = next((k for k, q in enumerate(self.pieces) if q[0] - 0.05 < x < q[1] + 0.05 and q[2] - 0.05 < y < q[3] + 0.05), None)
                other = not wall and (key is None or self.pieces[key][4] not in MAIN.get(r.kind, ()))
                if other and key is not None:
                    cover[key] = cover.get(key, 0) + 1
                if not wall and key is not None and self.pieces[key][4] != "box" and (loc - o).dot(f) < 2.5:
                    rim[key] = rim.get(key, 0) + 1
                    if i in (0, nx - 1) or j == 0:
                        rimmed.add(key)
                if other and nm != "floor" and (loc - o).dot(f) - (clip or 0.0) < 1.2:
                    n["near"] += 1
                if not wall and (loc - o).dot(f) - (clip or 0.0) < 0.5:  # at the lens, or just behind the cut, which is the same
                    n["close"] += 1
                if not wall and t < 1.8:  # one piece of furniture, whatever it is made of
                    hog[ob.name if key is None else key] = hog.get(ob.name if key is None else key, 0) + 1
                if x0 - 0.08 < x < x1 + 0.08 and y0 - 0.08 < y < y1 + 0.08:
                    n["room"] += 1
                    if not wall and nm != "floor":
                        n["thing"] += 1
        m = {k: v / (nx * ny) for k, v in n.items()}
        m["hog"] = max(hog.values(), default=0) / (nx * ny)
        m["cover"] = max(cover.values(), default=0) / (nx * ny)
        # a piece in the foreground that the frame cuts: 59D's dining chair back across the living room's corner, the office
        # chairs in 114A2's bedrooms (2026-12-17), each 5-7% of the frame, below every other limit, and still clutter. Only
        # a sliver counts: under half of the piece's box in the frame (a bed seen from its foot is cut too, and fine). Reported,
        # not searched on: a search that weighed it moved 59D's living room to a corner with the sofa cut instead; the fix that
        # worked was the photographer's, a chair pushed in to its desk or a camera set by hand
        def share_in(q, z1=0.8):
            inn = 0
            for x in q[:2]:
                for y in q[2:4]:
                    for z in (0.0, z1):
                        c = self.P(x, y)
                        v = Vector((c.x, c.y, z)) - o
                        zc = v.dot(f)
                        inn += zc > (clip or 0.05) and abs(v.dot(right) / zc * lens) <= sx / 2 and abs(v.dot(up) / zc * lens - shift) <= sy / 2
            return inn / 8
        m["edge"] = max((rim[k] for k in rimmed if share_in(self.pieces[k]) < 0.5), default=0) / (nx * ny)
        m["cutby"] = cutby
        whole, total = 0.0, 0.0
        for w, b in r.get("whole", ()):  # how much of each main piece is in the frame: its box's corners, projected
            inn = 0
            for x in b[:2]:
                for y in b[2:4]:
                    for z in b[4:]:
                        q = self.P(x, y)
                        v = Vector((q.x, q.y, z)) - o
                        zc = v.dot(f)
                        inn += zc > (clip or 0.05) and abs(v.dot(right) / zc * lens) <= sx / 2 + 1e-6 and abs(v.dot(up) / zc * lens - shift) <= sy / 2 + 1e-6
            whole, total = whole + w * inn / 8, total + w
        m["whole"] = whole / total if total else 1.0
        lamp = 0.0  # a hanging shade near the lens: on 84E's kitchen (2026-12-17) the globe over the table took the top of the frame
        for q in self.plan["furniture"]:
            if q["type"] == "pendant" and "at" in q:
                c = self.P(*q["at"])
                v = Vector((c.x, c.y, q.get("z", 1.5) + q.get("r", 0.2))) - o
                zc = v.dot(f)
                if zc > (clip or 0.05) and abs(v.dot(right) / zc * lens) <= sx / 2 and abs(v.dot(up) / zc * lens - shift) <= sy / 2:
                    lamp = max(lamp, math.pi * (q.get("r", 0.2) * lens / zc) ** 2 / (sx * sy))
        m["lamp"] = lamp
        # an aisle's floor seen, nothing in front of it: on 84E (2026-12-17) the island hid the floor and the units' feet, and
        # the island read as a block in front of the sink however whole the run was in the frame
        seen = total = 0
        for ax0, ax1, ay0, ay1 in r.get("aisle", ()):
            nx_, ny_ = (8, 2) if ax1 - ax0 >= ay1 - ay0 else (2, 8)
            for x in np.linspace(ax0 + 0.1, ax1 - 0.1, nx_):
                for y in np.linspace(ay0 + 0.1, ay1 - 0.1, ny_):
                    total += 1
                    q = self.P(x, y)
                    v = Vector((q.x, q.y, 0.03)) - o
                    zc = v.dot(f)
                    if not (zc > (clip or 0.05) and abs(v.dot(right) / zc * lens) <= sx / 2 and abs(v.dot(up) / zc * lens - shift) <= sy / 2):
                        continue
                    d, far = v.normalized(), v.length
                    start = o + d * ((clip or 0.05) / d.dot(f))
                    for _ in range(8):
                        hit, loc, _n, _i, ob, _m = sc.ray_cast(dg, start, d, distance=far - 0.05 - (start - o).length)
                        if hit and ob.hide_render:
                            start = loc + d * 0.003
                            continue
                        break
                    seen += not hit
        m["aisle"] = seen / total if total else 1.0
        # a room may say when it fills enough of the frame and how much its whole pieces weigh: a kitchen seen from close fills it
        # with cupboard doors and loses the space (59D, 2026-12-17); and the least it may fill: backed off to keep a kept island
        # whole, 59D's kitchen took 18% of the frame behind a wall; at 0.5 Wangsuk 59A's took 55% with a third of the frame the
        # wall at the end of the tall units (2026-12-18), so it is the 70% the rule's camera is held to
        m["score"] = (min(m["room"], r.get("enough", 1.0)) - 3.0 * max(0.0, r.get("least", 0.0) - m["room"]) + 0.7 * m["thing"] + r.get("whole_w", 1.5) * m["whole"] - 1.5 * m["bare"] - 3.0 * m["cut"] - 1.5 * m["close"] - 3.0 * max(0.0, m["hog"] - 0.1) - 3.0 * max(0.0, m["cover"] - 0.15) - 3.0 * max(0.0, m["near"] - 0.05)
                      - 30.0 * max(0.0, m["lamp"] - 0.015) - 8.0 * max(0.0, AISLE - m["aisle"]) + 0.004 * min(lens, 20))
        return m

    # -------------------------------------------------------- all of it
    def run(self, kinds=None):
        G = self.G
        need = ["laminate_floor_02", "jogging_melange", "poly_wool_herringbone", "cotton_jersey", "hessian_380", "waffle_pique_cotton", "walnut_veneer", "pachira_aquatica_01", "ceramic_vase_02", "ceramic_vase_04"]
        missing = [a for a in need if a not in G["ASSETS"]]
        if missing:
            raise SystemExit(f"staging: not downloaded yet: {', '.join(missing)}. Run houses/apartment/fetch_assets.py, or build without staging (--plain).")
        was, rooms = G["STAGE"][0], self.L.rooms
        self.finishes()
        self.ceilings(rooms)
        self.curtains(rooms)
        self.resew(rooms)
        self.rugs()
        for r in rooms:
            getattr(self, {"powder": "bath"}.get(r.kind, r.kind))(r)
        self.dining()
        self.kitchen()
        self.pictures()
        self.hall()
        self.light()
        self.cameras()
        G["SHOT"].update(self.shots)
        G["STAGE"][0] = was
        return self

    def check(self):
        """What is wrong with what was placed: a curtain in a wall, a band under a door head, a room without a camera that sees it,
        a counter across the aisle from the sink, a bed sewn against a wall that is not there."""
        bad = kitchen_faults(self.plan) + bed_wall_faults(self.plan, self.L.walls)
        if self.rises and self.low < self.plan["door_head"] + 0.1:
            bad.append(f"ceiling at {self.low:.2f} over doors of {self.plan['door_head']:.2f}")
        for b in self.bounds():
            if b[6].startswith("stage_") and not b[6].startswith(("stage_band", "stage_rise", "stage_lip", "stage_plant", "stage_wall_tile", "stage_floor", "stage_entrance", "stage_threshold", "stage_shower_tray", "stage_slab", "stage_twig")):
                c = ((b[0] + b[1]) / 2, (b[2] + b[3]) / 2)
                if any(w["x0"] + 0.05 < c[0] < w["x1"] - 0.05 and w["y0"] + 0.05 < c[1] < w["y1"] - 0.05 for w in self.L.walls):
                    bad.append(f"{b[6]} stands in a wall at {c[0]:.2f}, {c[1]:.2f}")
            if b[4] < -0.03 and b[6].startswith("stage_"):
                bad.append(f"{b[6]} goes through the floor")
        return bad

    def report(self, out=None):
        rows = [dict(item=i, kind=ITEMS[i][0], label=ITEMS[i][1], rooms=sorted({r for j, r in self.done if j == i and r})) for i in ITEMS if any(j == i for j, _ in self.done)]
        for kind, says in (("fixed", "건물에 고정된 연출(분양 사양과 대조할 것)"), ("loose", "가구·소품 연출")):
            print(f"STAGED {says}: " + ", ".join(f"{q['label']}[{q['item']}]" for q in rows if q["kind"] == kind))
        if out:
            data = dict(rooms=[dict(name=r.name, kind=r.kind, rect=[round(float(v), 2) for v in r.rect]) for r in self.L.rooms], staged=rows, off=[i for i, v in self.on.items() if not v],
                        caption="실내 이미지의 " + "·".join(q["label"] for q in rows if q["kind"] == "fixed") + " 및 가구·소품은 연출이며 실제 공급 사양과 다를 수 있습니다." if any(q["kind"] == "fixed" for q in rows) else "가구·소품은 연출이며 분양가에 포함되지 않습니다.")
            with open(os.path.join(out, "staging.json"), "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=1)


def _sole():
    """A shoe's outline, heel at -x."""
    out = []
    for i in range(48):
        a = 2 * math.pi * i / 48
        x = 0.135 * math.cos(a)
        out.append((x, math.sin(a) * (0.043 + 0.010 * math.cos(a) - 0.010 * math.cos(2 * a + 0.4))))
    return out


def add(G, spec=None, soft=None):
    """Stage the flat whose builder's globals are G. Returns the Stage (its .L has the rooms, .shots the cameras)."""
    return Stage(G, read_spec(G["PLAN"], spec if spec is not None else G["OPTS"].get("spec")), soft).run()


def selftest():
    """Reading a plan, without a scene: a flat of 8 x 6 m with a bedroom, a bathroom and an open living room, its walls traced with slits."""
    W = lambda x0, x1, y0, y1: dict(x0=x0, x1=x1, y0=y0, y1=y1)
    walls = [W(0, 8, 0, 0.2), W(0, 8, 5.8, 5.9), W(0, 0.2, 0, 6), W(7.8, 8, 0, 6), W(0, 3, 5.9, 6), W(5, 8, 5.9, 6), W(3.9, 4.1, 0.2, 2.0), W(3.9, 4.1, 2.97, 5.8),
             W(4.1, 5.95, 2.4, 2.6), W(6.85, 7.8, 2.4, 2.6)]
    walls[1:2] = [W(0, 1.0, 5.8, 5.9), W(2.8, 5.0, 5.8, 5.9), W(7.0, 8, 5.8, 5.9)]
    plan = dict(openings=[dict(kind="door", name="a", x0=3.9, x1=4.1, y0=2.05, y1=2.92, axis="y"), dict(kind="door", name="b", x0=6.0, x1=6.8, y0=2.4, y1=2.6, axis="x"),
                          dict(kind="window", name="w1", x0=1.0, x1=2.8, y0=5.8, y1=6.0, axis="x", sill=0.4), dict(kind="window", name="w2", x0=5.0, x1=7.0, y0=5.8, y1=6.0, axis="x", sill=0.0),
                          dict(kind="entrance", x0=0, x1=0.2, y0=0.6, y1=1.6, axis="y")],
                furniture=[dict(type="sofa", x0=0.3, x1=1.2, y0=3.2, y1=5.2, face="+x"), dict(type="tv_console", x0=3.5, x1=3.9, y0=3.3, y1=5.1, face="-x"),
                           dict(type="bed", x0=5.2, x1=6.8, y0=2.65, y1=4.65, head="-y"), dict(type="toilet", at=[5.0, 0.56], face="+y"), dict(type="vanity", x0=7.2, x1=7.8, y0=0.9, y1=1.7, face="-x")])
    L = Layout(plan, dict(walls=walls, floor=[W(0.2, 7.8, 0.2, 5.8)]), lambda o: o, 2.3)
    kinds = {r.kind: r for r in L.rooms}
    assert sorted(r.kind for r in L.rooms) == ["bath", "bedroom", "entrance", "living"], [r.name for r in L.rooms]
    assert len({kinds[k].label for k in ("bath", "bedroom", "living")}) == 3 and kinds["entrance"].label == kinds["living"].label
    for k, want in (("bath", (4.1, 7.8, 0.2, 2.4)), ("bedroom", (4.1, 7.8, 2.6, 5.8))):
        assert max(abs(a - b) for a, b in zip(kinds[k].rect, want)) < 0.05, (k, kinds[k].rect)
    w = kinds["bedroom"].windows
    assert len(w) == 1 and abs(w[0]["c"] - 5.8) < 0.02 and w[0]["s"] == -1 and [q["name"] for q in kinds["living"].windows] == ["w1"], (w, kinds["living"].windows)
    assert L.opens((3.3, 3.85, 3.0, 5.6), kinds["living"].label) == (-1, 0)
    assert abs(sum((a[1] - a[0]) * (a[3] - a[2]) for a in minus([(0, 4, 0, 3)], (1, 2, 1, 2))) - 11) < 1e-9
    on = read_spec(dict(spec={"cove": False}), "official,curtains=off")
    assert not on["cove"] and not on["bath_tile"] and not on["curtains"] and on["rug"]
    try:
        read_spec({}, "covee=off")
    except SystemExit:
        pass
    else:
        raise AssertionError("an unknown item passed")
    steps = [W(0, 1.0, 0, 0.2), W(1.0, 2.0, 0.017, 0.2), W(2.0, 3.0, 0.06, 0.2)]  # 17 mm: the trace; 43 mm further on: the building
    flat, n = level(steps)
    assert n == 1 and flat[1]["y0"] == 0 and flat[2]["y0"] == 0.06, flat
    assert level(steps, keep=lambda w: w[1]["y0"])[1] == 0
    assert np.allclose(rect_of(dict(type="arch_mirror", wall=["x", 6.38, 1], at=17.9, w=0.62)), (6.38, 6.43, 17.59, 18.21))
    k114 = dict(kitchen=dict(run=[8.912, 12.488, 0.454, 1.07], sink=11.15, counters=[dict(name="left", x0=8.912, x1=9.52, y0=1.07, y1=3.35),
                                                                                     dict(name="peninsula", x0=9.52, x1=11.2, y0=2.45, y1=3.35)]))
    assert [b.split(" stands")[0] for b in kitchen_faults(k114)] == ["kitchen: peninsula"], kitchen_faults(k114)
    assert not kitchen_faults(dict(k114, staging={"peninsula": "the sale's own VR shows it"}))
    assert np.allclose(across_sink(dict(k114, staging={"peninsula": "kept"}))[0][2], (9.52, 11.2, 1.07, 1.47)), across_sink(k114)  # still measured
    k114["kitchen"]["counters"].pop()
    assert not kitchen_faults(k114)
    k59 = dict(kitchen=dict(run=[6.644, 8.998, 0.39, 1.06], sink=7.76), boxes=[dict(name=f"peninsula_{p}", x0=7.65, x1=8.998, y0=2.35, y1=3.25) for p in ("plinth", "base", "top")]
               + [dict(name="east_top", x0=8.33, x1=8.998, y0=1.03, y1=2.35)])
    assert [b.split(" stands")[0] for b in kitchen_faults(k59)] == ["kitchen: peninsula"], kitchen_faults(k59)
    assert np.allclose(across_sink(k59)[0][2], (7.65, 8.998, 1.06, 1.46)), across_sink(k59)
    for bad in (tempfile.gettempdir(), os.path.join(tempfile.gettempdir(), "claude", "scratchpad", "soft")):
        try:
            soft_dir(bad)
            raise AssertionError(f"a soft folder in the temp folder passed: {bad}")
        except SystemExit:
            pass
    w59 = [W(0.3, 0.445, 5.7, 9.0), W(0.3, 3.0, 8.97, 9.4), W(0.3, 3.0, 5.64, 5.77)]  # Gwangju 59D bedroom 2: west, window and corridor walls
    bed = dict(type="bed", x0=0.445, x1=2.395, y0=7.59, y1=8.61, head="-x")
    assert len(bed_wall_faults(dict(furniture=[dict(bed, wall=-1)]), w59)) == 1 and not bed_wall_faults(dict(furniture=[bed]), w59)
    assert not bed_wall_faults(dict(furniture=[dict(bed, y1=8.95, wall=1)]), w59)  # the window wall 2 cm off: sewn against it
    assert not bed_wall_faults(dict(furniture=[dict(type="bed", x0=7.75, x1=8.77, y0=6.25, y1=8.2, head="+y", wall=-1)]), [W(7.6, 7.71, 5.0, 9.0)])  # Wangsuk 59A
    assert soft_dir(None).endswith(os.path.join(".blueprint", "soft")) and soft_dir(os.path.join(tempfile.gettempdir() + "x", "soft"))
    print("staging selftest ok")


def main(argv):
    if argv[:1] == ["--selftest"]:
        return selftest()
    if not argv or not argv[0].endswith(".py"):
        raise SystemExit(__doc__)
    script, shots, own, rest, i = os.path.abspath(argv[0]), [], {}, [], 1
    while i < len(argv):
        a = argv[i]
        if a in ("--list", "--plain"):
            own[a[2:]] = True
        elif a in ("--spec", "--out", "--soft", "--check-json"):
            if i + 1 == len(argv) or argv[i + 1].startswith("--"):
                raise SystemExit(f"error: {a} needs a value")
            own[a[2:]] = argv[i + 1]
            i += 1
        elif a.startswith("--"):
            rest.append(a)
            if i + 1 < len(argv) and not argv[i + 1].startswith("--"):
                rest.append(argv[i + 1])
                i += 1
        else:
            shots.append(a)
        i += 1
    out = os.path.abspath(own.get("out") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "blueprint-out", "staged_" + os.path.basename(os.path.dirname(script))))
    os.makedirs(out, exist_ok=True)
    os.environ["BLUEPRINT_OUT"] = out  # whatever the builder writes stays out of its own folders
    G = {"__name__": "__main__", "__file__": script}
    sys.path.insert(0, os.path.dirname(script))
    sys.argv = [sys.argv[0], "--", *rest, *(["--plain"] if "houses/apartment/" in script.replace("\\", "/") else [])]
    with lookkit.no_render():
        with open(script, encoding="utf-8") as f:
            exec(compile(f.read(), script, "exec"), G)
    findings = []
    if not own.get("plain"):
        S = add(G, own.get("spec") or G["PLAN"].get("spec"), own.get("soft"))
        for r in S.L.rooms:
            m = S.framed.get(r.name, {})
            print(f"ROOM {r.name:12s} {r.rect[1] - r.rect[0]:.2f} x {r.rect[3] - r.rect[2]:.2f} m at {r.rect[0]:.2f}, {r.rect[2]:.2f}; windows {len(r.windows)}; {', '.join(f['type'] for f in r['items'])}"
                  + (f"; frame{' (set by hand)' if m.get('hand') else ''}: room {m['room']:.0%}, things {m['thing']:.0%}, main pieces whole {m['whole']:.0%}, bare wall near {m['bare']:.0%}, cut {m['cut']:.0%}, largest near thing {m['hog']:.0%}, largest other piece {m['cover']:.0%}, cut at the edge {m['edge']:.0%}" if m else ""))
        m = S.framed.get("kitchen")
        if m:
            print(f"KITCHEN frame{' (set by hand)' if m.get('hand') else ''}: kitchen {m['room']:.0%}, things {m['thing']:.0%}, run and refrigerator whole {m['whole']:.0%}, bare wall near {m['bare']:.0%}, other things near {m['near']:.0%}, largest near thing {m['hog']:.0%}, hanging shade {m['lamp']:.1%}" + (f", aisle floor seen {m['aisle']:.0%}" if across_sink(S.plan) else ""))
        S.report(out)
        findings = S.check()
        print("CHECK staging:", findings)
        shots = shots or ([] if own.get("list") else list(S.shots))
    print("SHOTS", " ".join(G["SHOT"]))
    if "check-json" in own:
        from frameqc import listed_issues, write_issues

        write_issues(own["check-json"], "staging", listed_issues("staging", findings))
    if findings:
        return 1
    if own.get("list"):
        return
    scene = G["scene"]
    for s in shots:
        ev = S.meter(s) if not own.get("plain") and s.startswith("room_") else 0.0
        scene.camera = G["SHOT"][s]()
        scene.view_settings.exposure += ev
        scene.render.filepath = os.path.join(out, f"{s}.png")
        bpy.ops.render.render(write_still=True)
        print(f"rendered {s} (metered {ev:+.2f} stops) -> {scene.render.filepath}", flush=True)


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    status = main(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else [])
    if status:
        sys.exit(status)
