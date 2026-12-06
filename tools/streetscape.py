"""Street furniture and road markings for the route guide scene (tools/route_scene.py), from route.json alone:

  * road markings: double yellow centre lines on two-way roads of two lanes or more, white dashed lane lines, a white
    stop line before each crosswalk on the approach half; none inside a crosswalk;
  * street lamps (9 m pole, 2 m arm over the road, LED head) beside the main roads the walk runs along, on both kerbs,
    and low park lamps along footways away from roads;
  * concrete utility poles with three sagging wires along the old village's narrow roads;
  * vehicle signal masts (pole on the approach's right kerb, arm over its lanes, a three-lamp head, a blank blue sign
    board) at signalled crossings;
  * cars: moving cars in the lanes of the main roads, parked cars along the edge of the village roads, from
    ~/.blueprint/cars/cars.blend (CC BY 4.0, see its LICENCE.md), each kept 1 m or more off the walk;
  * white construction hoarding round a site the walk passes (route.json "sites"), on the site's side of the walk;
  * the complex's main gate (문주): two dark granite pylons, a deep beam with a light soffit, a glazed guard house.

What goes where is planned in plain Python (`plan_*` functions, `python streetscape.py --selftest`); `build(...)`
needs bpy. Nothing carries text: sign boards are blank. Everything is seeded, so the same route gives the same street.
"""
import hashlib
import math
import os
import random
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import route as R  # noqa: E402

CARS = os.path.join(os.path.expanduser("~"), ".blueprint", "cars", "cars.blend")
MAIN = {"primary", "secondary", "tertiary", "primary_link", "secondary_link", "tertiary_link", "trunk", "trunk_link"}
VILLAGE = {"residential", "living_street", "service", "unclassified"}
CROSSWALK_W = 4.0
LAMP_PITCH, LAMP_H, LAMP_ARM = 30.0, 9.0, 2.0
POLE_PITCH, POLE_H = 30.0, 10.0
CAR_COLOURS = [((0.86, 0.87, 0.87), 35), ((0.55, 0.57, 0.60), 20), ((0.22, 0.23, 0.24), 15), ((0.02, 0.02, 0.025), 15),
               ((0.07, 0.13, 0.32), 8), ((0.42, 0.04, 0.04), 7)]
CAR_KINDS = [("sedan", 35), ("suv", 30), ("hatch", 15), ("compact", 10), ("minivan", 10)]


def _rng(*parts):
    return random.Random(int(hashlib.sha1("|".join(map(str, parts)).encode()).hexdigest()[:12], 16))


def _unit(v):
    ln = math.hypot(*v) or 1.0
    return (v[0] / ln, v[1] / ln)


def _dirs(line):
    out = []
    for i in range(len(line)):
        a, b = line[max(0, i - 1)], line[min(len(line) - 1, i + 1)]
        out.append(_unit((b[0] - a[0], b[1] - a[1])))
    return out


def offset_line(line, off):
    """The polyline moved `off` metres to its left (negative: right)."""
    return [(p[0] - d[1] * off, p[1] + d[0] * off) for p, d in zip(line, _dirs(line))]


def walk_distance(p, walk):
    return min(math.dist(p, q) for q in walk)


def lanes_of(r):
    s = str(r.get("lanes") or "")
    return int(s) if s.isdigit() and int(s) > 0 else max(1, round(r["width_m"] / 3.25))


def in_keepout(q, keepouts, margin=0.5):
    """Inside a crosswalk's rectangle (keepouts: (centre, road direction, half width))."""
    for c, d, hw in keepouts:
        rel = (q[0] - c[0], q[1] - c[1])
        along = rel[0] * d[0] + rel[1] * d[1]
        lat = -rel[0] * d[1] + rel[1] * d[0]
        if abs(along) < CROSSWALK_W / 2 + margin and abs(lat) < hw + margin:
            return True
    return False


def on_carriageway(q, roads, pad=0.0):
    return any(d < r["width_m"] / 2 + pad for d, _, _, r in R.road_near(q, roads, pad + 0.01))


# ------------------------------------------------------------------------------------------------ planning
def plan_markings(roads, keepouts, step=0.5):
    """[{colour, width, line, dash}] strips: dash (on, off) metres or None for solid."""
    out = []
    for r in roads:
        if r.get("tunnel") or r["highway"] not in MAIN | {"residential", "unclassified"}:
            continue
        w, lanes = r["width_m"], lanes_of(r)
        if r["highway"] in ("residential", "unclassified") and w < 6.5:
            continue
        line = R.resample([tuple(p) for p in r["line"]], step)
        if len(line) < 3:
            continue
        hw = w / 2
        if not r.get("oneway") and lanes >= 2 and w >= 5.5:
            for off in (-0.15, 0.15):
                out.append({"colour": "yellow", "width": 0.12, "line": offset_line(line, off), "dash": None, "road": r["id"]})
            per = max(1, lanes // 2)
            for k in range(1, per):
                for sgn in (1, -1):
                    out.append({"colour": "white", "width": 0.12, "line": offset_line(line, sgn * k * hw / per),
                                "dash": (3.0, 5.0), "road": r["id"]})
        elif r.get("oneway") and lanes >= 2:
            for k in range(1, lanes):
                out.append({"colour": "white", "width": 0.12, "line": offset_line(line, -hw + k * w / lanes),
                            "dash": (3.0, 5.0), "road": r["id"]})
    # cut every strip where it crosses a crosswalk
    cut = []
    for m in out:
        run = []
        for q in m["line"]:
            if in_keepout(q, keepouts):
                if len(run) >= 2:
                    cut.append(dict(m, line=run))
                run = []
            else:
                run.append(q)
        if len(run) >= 2:
            cut.append(dict(m, line=run))
    return cut


def plan_stop_lines(keepouts):
    """A 0.45 m white stop line 2 m before each crosswalk, across the half of the road whose traffic approaches it
    (traffic keeps right)."""
    out = []
    for c, d, hw in keepouts:
        nrm = (-d[1], d[0])
        for s in (1, -1):
            along = s * (CROSSWALK_W / 2 + 2.0)
            # traffic coming from side s drives toward -s*d and keeps right, i.e. to -nrm of -s*d: its lanes lie on
            # lateral s (west of a crossing on an eastward road: the south half)
            a = (c[0] + d[0] * along, c[1] + d[1] * along)
            p0 = (a[0] + nrm[0] * s * 0.3, a[1] + nrm[1] * s * 0.3)
            p1 = (a[0] + nrm[0] * s * (hw - 0.2), a[1] + nrm[1] * s * (hw - 0.2))
            out.append({"colour": "white", "width": 0.45, "line": [p0, p1], "dash": None})
    return out


def _beside(walk, roads, i, kinds):
    near = [n for n in R.road_near(walk[i], roads, 14.0) if n[3]["highway"] in kinds and not n[3].get("tunnel")]
    return near[0] if near else None


def _foot(p, r):
    (_, t, _), a, b = min(((R.seg_point(p, a, b), a, b) for a, b in zip(r["line"], r["line"][1:])), key=lambda e: e[0][0])
    a, b = tuple(a), tuple(b)
    foot = (a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1]))
    d = _unit((b[0] - a[0], b[1] - a[1]))
    return foot, d


def _ok(q, walk, roads, keepouts, avoid, clear):
    if walk_distance(q, walk) < clear or in_keepout(q, keepouts, 1.5) or on_carriageway(q, roads, 0.2):
        return False
    return all(math.dist(q, a) > rad for a, rad in avoid)


def plan_lamps(walk, step, roads, keepouts, avoid):
    """Street lamps on both kerbs of the main road the walk runs beside, every LAMP_PITCH m of the walk (the far kerb
    half a pitch on); park lamps 1.8 m to the walker's left along stretches with no road within 14 m."""
    out, last_park = [], -1e9
    n = len(walk)
    for i in range(0, n, max(1, int(round(LAMP_PITCH / 2 / step)))):
        s = i * step
        if s < 5 or s > (n - 1) * step - 3:
            continue
        near = _beside(walk, roads, i, MAIN)
        if near:
            r = near[3]
            foot, d = _foot(walk[i], r)
            nrm = (-d[1], d[0])
            if (walk[i][0] - foot[0]) * nrm[0] + (walk[i][1] - foot[1]) * nrm[1] < 0:
                nrm = (-nrm[0], -nrm[1])
            hw = r["width_m"] / 2
            far = int(round(s / (LAMP_PITCH / 2))) % 2 == 1
            side = -1 if far else 1
            q = (foot[0] + nrm[0] * side * (hw + 0.6), foot[1] + nrm[1] * side * (hw + 0.6))
            if _ok(q, walk, roads, keepouts, avoid, 0.9):
                out.append({"kind": "street", "x": q[0], "y": q[1], "arm": (-nrm[0] * side, -nrm[1] * side), "s": s})
        else:
            if s - last_park < 22:
                continue
            d = _unit((walk[min(n - 1, i + 2)][0] - walk[max(0, i - 2)][0], walk[min(n - 1, i + 2)][1] - walk[max(0, i - 2)][1]))
            q = (walk[i][0] - d[1] * 1.8, walk[i][1] + d[0] * 1.8)
            if _ok(q, walk, roads, keepouts, avoid, 1.2):
                out.append({"kind": "park", "x": q[0], "y": q[1], "arm": None, "s": s})
                last_park = s
    return out


def plan_utility_poles(walk, roads, buildings, avoid, reach=45.0):
    """Concrete poles every POLE_PITCH m along village roads within `reach` of the walk, 0.3 m outside one edge,
    chained per road for the wires."""
    chains = []
    for r in roads:
        if r["highway"] not in VILLAGE or r.get("tunnel"):
            continue
        line = R.resample([tuple(p) for p in r["line"]], 1.0)
        if len(line) < 10 or min(walk_distance(q, walk) for q in line[::5]) > reach:
            continue
        rng = _rng("poles", r["id"])
        side = rng.choice((1, -1))
        edge = offset_line(line, side * (r["width_m"] / 2 + 0.3))
        chain, k = [], int(rng.uniform(5, POLE_PITCH))
        while k < len(edge):
            q = edge[k]
            if walk_distance(q, walk) <= reach and walk_distance(q, walk) >= 1.0 and \
                    not any(R.point_in_polygon(q, [tuple(p) for p in b["outline"]]) for b in buildings) and \
                    not on_carriageway(q, roads, 0.1) and all(math.dist(q, a) > rad for a, rad in avoid):
                chain.append(q)
            else:
                if len(chain) >= 1:
                    chains.append(chain)
                chain = []
            k += int(POLE_PITCH)
        if chain:
            chains.append(chain)
    return chains


def plan_signal_masts(crossings_geo, keepouts):
    """Per signalled crosswalk and approach: pole on the approach's right kerb just past the crosswalk, arm over the
    approach lanes."""
    out = []
    for c, d, hw in crossings_geo:
        nrm = (-d[1], d[0])
        for s in (1, -1):
            # traffic from side s heads -s*d; its lanes lie on lateral s (see plan_stop_lines); the pole stands on
            # that kerb a metre beyond the crosswalk, the arm over the lanes, the head facing the traffic
            along = -s * (CROSSWALK_W / 2 + 1.0)
            base = (c[0] + d[0] * along + nrm[0] * s * (hw + 0.7), c[1] + d[1] * along + nrm[1] * s * (hw + 0.7))
            out.append({"x": base[0], "y": base[1], "arm": (-nrm[0] * s, -nrm[1] * s), "arm_len": min(hw + 0.2, 6.0),
                        "faces": (d[0] * s, d[1] * s)})
    return out


def plan_cars(walk, roads, keepouts, reach=60.0, clear=1.2, spare=()):
    """Cars as {kind, x, y, yaw, colour}: moving in the lanes of main roads (keeping right), parked along village
    roads; none within `clear` m of the walk (body corners) or on a crosswalk, none overlapping."""
    out = []
    for r in roads:
        if r.get("tunnel"):
            continue
        line = R.resample([tuple(p) for p in r["line"]], 1.0)
        if len(line) < 8:
            continue
        hw, rng = r["width_m"] / 2, _rng("cars", r["id"])
        dirs = _dirs(line)
        if r["highway"] in MAIN and r["width_m"] >= 6.0:
            lanes = lanes_of(r)
            per = max(1, lanes if r.get("oneway") else lanes // 2)
            slots = []
            for k in range(per):
                lat = (k + 0.5) * (hw * 2 / lanes if r.get("oneway") else hw / per)
                if r.get("oneway"):
                    slots.append((-hw + lat, 1))
                else:
                    slots += [(-lat, 1), (lat, -1)]
            pitch, p_take, parked = 11, 0.33, False
        elif r["highway"] in VILLAGE and r["width_m"] >= 4.0:
            slots, pitch, p_take, parked = [(-(hw - 1.15), 1)], 6, 0.45, True
        else:
            continue
        for lat, way in slots:
            i = rng.randrange(0, pitch)
            while i < len(line):
                if rng.random() < p_take:
                    p, d = line[i], dirs[i]
                    q = (p[0] - d[1] * lat, p[1] + d[0] * lat)
                    yaw = math.atan2(d[1], d[0]) + (0 if way > 0 else math.pi)
                    kind = rng.choices([k for k, _ in CAR_KINDS], weights=[w for _, w in CAR_KINDS])[0]
                    car = {"kind": kind, "x": q[0], "y": q[1], "yaw": yaw, "parked": parked, "road": r["id"],
                           "colour": rng.choices([c for c, _ in CAR_COLOURS], weights=[w for _, w in CAR_COLOURS])[0]}
                    box = car_box(car)
                    if walk_distance(q, walk) <= reach and \
                            min(walk_distance(c, walk) for c in box) >= clear and \
                            not any(in_keepout(c, keepouts, 1.0) for c in box + [q]) and \
                            all(math.dist(q, (o["x"], o["y"])) > 5.2 for o in out) and \
                            all(math.dist(q, v) > 8.0 for v in spare):
                        out.append(car)
                i += pitch
    return out


def car_box(car, length=4.8, width=1.9):
    c, s = math.cos(car["yaw"]), math.sin(car["yaw"])
    return [(car["x"] + c * x - s * y, car["y"] + s * x + c * y)
            for x, y in ((-length / 2, -width / 2), (length / 2, -width / 2), (length / 2, width / 2), (-length / 2, width / 2))]


def plan_hoarding(sites, walk, roads, offset=4.0, pitch=1.0):
    """Polylines of white hoarding for each site the walk goes through: along the walk inside the site, `offset` m
    toward the side where most of the site lies, then round the site's boundary on that side (kept 4 m off the walk
    and off carriageways)."""
    out = []
    for site in sites:
        poly = [tuple(p) for p in site["outline"]]
        inside = [i for i, q in enumerate(walk) if R.point_in_polygon(q, poly)]
        if len(inside) < 3:
            continue
        cx, cy = sum(p[0] for p in poly) / len(poly), sum(p[1] for p in poly) / len(poly)
        i0, i1 = inside[0], inside[-1]
        seg = walk[i0:i1 + 1]
        dirs = _dirs(seg)
        mid = seg[len(seg) // 2]
        dm = dirs[len(seg) // 2]
        side = 1 if (-dm[1] * (cx - mid[0]) + dm[0] * (cy - mid[1])) > 0 else -1
        fence = [q for q in offset_line(seg, side * offset)
                 if R.point_in_polygon(q, poly) and not on_carriageway(q, roads, 0.3)]
        # the boundary on that side, sampled every metre
        ring = R.resample(poly + poly[:1], pitch)
        bound = []
        for q in ring:
            j = min(range(len(seg)), key=lambda k: math.dist(seg[k], q))
            lat = -dirs[j][1] * (q[0] - seg[j][0]) + dirs[j][0] * (q[1] - seg[j][1])
            ok = lat * side > 0 and walk_distance(q, walk) > offset and not on_carriageway(q, roads, 0.5)
            bound.append(q if ok else None)
        runs, run = [], []
        for q in [q for q in fence] + [None] + bound:
            if q is None or (run and math.dist(run[-1], q) > 2.5):
                if len(run) >= 3:
                    runs.append(run)
                run = [] if q is None else [q]
            else:
                run.append(q)
        if len(run) >= 3:
            runs.append(run)
        out.append({"site": site["id"], "side": side, "runs": runs})
    return out


BARRIER_H, BARRIER_PITCH, BARRIER_GAP = 5.0, 4.0, 3.0


def plan_noise_barrier(route, walk, roads):
    """Noise barriers a checkpoint observed ({"road": name, "side_deg": compass direction from the road to the
    barrier, "half_length_m": along the road either side of the checkpoint, "height_m", optional "way": the OSM way
    whose edge carries it and "kerb_offset_m"}, in observed.noise_barrier): a line kerb_offset_m (0.8 m) outside the
    kerb, on the side_deg side, of the named way, else of the way that lies furthest toward side_deg; cut where it
    would come within BARRIER_GAP m of the walk. (cp05: the road view stands on the southern carriageway and the
    barrier runs along its northern edge, between the two carriageways, by a yellow edge line.) No barrier is mapped in OSM on the
    test route, so its length is the observation's, not a measurement."""
    out = []
    for c in route["checkpoints"]:
        nb = (c.get("observed") or {}).get("noise_barrier")
        if not nb:
            continue
        ways = [r for r in roads if r.get("name") == nb["road"]]
        if not ways:
            continue
        f = math.radians(nb["side_deg"])
        side_v = (math.sin(f), math.cos(f))
        cen = lambda r: (sum(p[0] for p in r["line"]) / len(r["line"]), sum(p[1] for p in r["line"]) / len(r["line"]))
        way = next((r for r in ways if str(r["id"]) == str(nb.get("way"))), None) or \
            max(ways, key=lambda r: cen(r)[0] * side_v[0] + cen(r)[1] * side_v[1])
        hw = way["width_m"] / 2 + float(nb.get("kerb_offset_m", 0.8))
        line = R.resample(way["line"], 1.0)
        dirs = _dirs(line)
        sgn = 1 if (-dirs[len(line) // 2][1] * side_v[0] + dirs[len(line) // 2][0] * side_v[1]) > 0 else -1
        edge = offset_line(line, sgn * hw)
        k0 = min(range(len(edge)), key=lambda k: math.dist(edge[k], (c["x"], c["y"])))
        half = float(nb.get("half_length_m", 100.0))
        runs, run = [], []
        for k, q in enumerate(edge):
            keep = abs(k - k0) * 1.0 <= half and walk_distance(q, walk) > BARRIER_GAP
            if keep:
                run.append(q)
            elif len(run) >= 3:
                runs.append(run)
                run = []
            else:
                run = []
        if len(run) >= 3:
            runs.append(run)
        out.append({"cp": c["id"], "road": nb["road"], "height": float(nb.get("height_m", BARRIER_H)), "runs": runs})
    return out


# ------------------------------------------------------------------------------------------------ observed furniture
# Street furniture OSM does not map, read off a road view by the agent: each item in a checkpoint's
# observed.furniture, placed at the x, y the pano's bearing and distance give (its `source` says which pano, pan and
# pixel). Kinds: bus_shelter (the kit's shelter, set back kerb_offset_m from the nearest carriageway), billboard,
# pole (a signal and/or sign pole with an arm, boards and signal heads), hatched_island (the yellow hatched 안전지대
# between two carriageways, with chain posts), planted_strip (a kerbed hedge bed along a carriageway), banner (a
# plain-colour banner on the nearest hoarding), tree and no_trees (route_scene's street trees).
def observed(route, kind):
    """Every checkpoint's observed.furniture entries of one kind, each with its checkpoint id."""
    out = []
    for c in route["checkpoints"]:
        for it in (c.get("observed") or {}).get("furniture") or []:
            if it.get("kind") == kind:
                out.append(dict(it, cp=c["id"]))
    return out


def clip_to_polygon(p, q, poly):
    """The parts of segment p-q inside a polygon, as (start, end) pairs."""
    hits = sorted(t for a, b in zip(poly, poly[1:] + poly[:1]) for t in [R._intersect(p, q, a, b)] if t is not None)
    ts = [t for i, t in enumerate(hits) if i == 0 or t - hits[i - 1] > 1e-7]   # a vertex hit counts once, not twice
    if R.point_in_polygon(p, poly):
        ts = [0.0] + ts
    if len(ts) % 2:
        ts.append(1.0)
    at = lambda t: (p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t)
    return [(at(ts[i]), at(ts[i + 1])) for i in range(0, len(ts) - 1, 2) if ts[i + 1] - ts[i] > 1e-6]


def plan_islands(route, step=1.0, hatch_pitch=1.5):
    """Hatched islands {cp, outline, a_edge, b_edge, posts, hatch}: the gore between two carriageways ("between":
    [way a, way b]) along way a wherever their kerbs are 0.3 to max_gap_m (10) apart (the longest such stretch);
    chain posts every post_pitch_m (2.5) 0.3 m inside way a's kerb ("posts_on": "b" for the other); yellow hatching
    at 45 degrees every 1.5 m as (start, end) segments."""
    roads = {str(r["id"]): r for r in route["osm"]["roads"]}
    out = []
    for it in observed(route, "hatched_island"):
        a, b = (roads.get(str(w)) for w in it["between"])
        if a is None or b is None:
            continue
        ha, hb = a["width_m"] / 2, b["width_m"] / 2
        bl = [tuple(p) for p in b["line"]]
        runs, cur = [], []
        for p in R.resample([tuple(p) for p in a["line"]], step):
            (d, t, _), q1, q2 = min(((R.seg_point(p, q1, q2), q1, q2) for q1, q2 in zip(bl, bl[1:])), key=lambda e: e[0][0])
            foot = (q1[0] + t * (q2[0] - q1[0]), q1[1] + t * (q2[1] - q1[1]))
            end = (q1 == bl[0] and t < 1e-6) or (q2 == bl[-1] and t > 1 - 1e-6)   # beyond way b: no gore there
            if not end and 0.3 < d - ha - hb < float(it.get("max_gap_m", 10.0)):
                u = ((foot[0] - p[0]) / d, (foot[1] - p[1]) / d)
                cur.append(((p[0] + u[0] * ha, p[1] + u[1] * ha), (foot[0] - u[0] * hb, foot[1] - u[1] * hb)))
            else:
                if len(cur) >= 3:
                    runs.append(cur)
                cur = []
        if len(cur) >= 3:
            runs.append(cur)
        if not runs:
            continue
        run = max(runs, key=len)
        ea, eb = [x for x, _ in run], [y for _, y in run]
        outline = ea + eb[::-1]
        k = max(1, int(round(float(it.get("post_pitch_m", 2.5)) / step)))
        on_b = it.get("posts_on") == "b"
        posts = []
        for i in range(0, len(run), k):
            pa, pb = run[i]
            u = _unit((pb[0] - pa[0], pb[1] - pa[1]))
            posts.append((pb[0] - u[0] * 0.3, pb[1] - u[1] * 0.3) if on_b else (pa[0] + u[0] * 0.3, pa[1] + u[1] * 0.3))
        da = _unit((ea[-1][0] - ea[0][0], ea[-1][1] - ea[0][1]))
        c45, s45 = math.cos(math.radians(45)), math.sin(math.radians(45))
        sd = (da[0] * c45 - da[1] * s45, da[0] * s45 + da[1] * c45)
        if sum((eb[len(eb) // 2][j] - ea[len(ea) // 2][j]) * (-da[1], da[0])[j] for j in (0, 1)) < 0:
            sd = (da[0] * c45 + da[1] * s45, -da[0] * s45 + da[1] * c45)   # lean the stripes toward way b
        span = float(it.get("max_gap_m", 10.0)) * 2
        length = R.cumulative(ea)[-1]
        hatch = []
        s = -span
        while s < length + span:
            o = (ea[0][0] + da[0] * s - sd[0], ea[0][1] + da[1] * s - sd[1])
            hatch += clip_to_polygon(o, (o[0] + sd[0] * (span + 2), o[1] + sd[1] * (span + 2)), outline)
            s += hatch_pitch
        out.append({"cp": it["cp"], "between": it["between"], "outline": outline, "a_edge": ea, "b_edge": eb,
                    "posts": posts, "chain": bool(it.get("chain", True)), "hatch": hatch})
    return out


def plan_planted_strips(route, step=1.0):
    """Planted strips {cp, line, width}: a hedge bed along way ("way") on its side_deg side, offset_m past the kerb
    (0.3), width_m wide (2.0), trim_m short of the way's ends (6), cut where it would come within 1.5 m of the walk."""
    roads = {str(r["id"]): r for r in route["osm"]["roads"]}
    walk = [tuple(p) for p in route["walk"]]
    out = []
    for it in observed(route, "planted_strip"):
        r = roads.get(str(it["way"]))
        if r is None:
            continue
        line = R.resample([tuple(p) for p in r["line"]], step)
        trim = int(round(float(it.get("trim_m", 6.0)) / step))
        line = line[trim:len(line) - trim]
        if len(line) < 3:
            continue
        width = float(it.get("width_m", 2.0))
        f = math.radians(it["side_deg"])
        dirs = _dirs(line)
        mid = len(line) // 2
        sgn = 1 if (-dirs[mid][1] * math.sin(f) + dirs[mid][0] * math.cos(f)) > 0 else -1
        centre = offset_line(line, sgn * (r["width_m"] / 2 + float(it.get("offset_m", 0.3)) + width / 2))
        runs, cur = [], []
        for q in centre:
            if walk_distance(q, walk) > width / 2 + 1.5:
                cur.append(q)
            else:
                if len(cur) >= 3:
                    runs.append(cur)
                cur = []
        if len(cur) >= 3:
            runs.append(cur)
        out += [{"cp": it["cp"], "line": run, "width": width} for run in runs]
    return out


def place_shelter(it, roads):
    """(location, yaw) of an observed bus shelter: at the observed point, or kerb_offset_m from the nearest
    carriageway's kerb if given; local +y away from the road (as route_scene.plan_placements turns the kit)."""
    p = (it["x"], it["y"])
    near = R.road_near(p, roads, 40.0)
    if not near:
        return None
    r = near[0][3]
    (_, t, _), a, b = min(((R.seg_point(p, a, b), a, b) for a, b in zip(r["line"], r["line"][1:])), key=lambda e: e[0][0])
    foot = (a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1]))
    d = _unit((b[0] - a[0], b[1] - a[1]))
    nrm = (-d[1], d[0])
    if (p[0] - foot[0]) * nrm[0] + (p[1] - foot[1]) * nrm[1] < 0:
        nrm = (-nrm[0], -nrm[1])
    off = r["width_m"] / 2 + float(it["kerb_offset_m"]) if "kerb_offset_m" in it else math.dist(p, foot)
    xaxis = (nrm[1], -nrm[0])
    return (foot[0] + nrm[0] * off, foot[1] + nrm[1] * off), math.atan2(xaxis[1], xaxis[0])


def observed_masts(route):
    """Observed poles as signal masts in plan_signal_masts' form, plus their boards and pedestrian heads."""
    out = []
    for it in observed(route, "pole"):
        a = math.radians(it.get("arm_deg", 0.0))
        f = math.radians(it.get("face_deg", 0.0))
        out.append({"x": it["x"], "y": it["y"], "arm": (math.sin(a), math.cos(a)), "arm_len": float(it.get("arm_m", 0.0)),
                    "faces": (math.sin(f), math.cos(f)), "height": float(it.get("height_m", 6.2)),
                    "signal": bool(it.get("signal", True)), "boards": it.get("boards", []),
                    "ped_face_deg": it.get("ped_face_deg"), "observed": True})
    return out


GATE_HALF, GATE_H, BEAM_T, PYLON_W, PYLON_D = 8.0, 7.6, 1.6, 1.8, 2.6


def plan_gate(end, d, half_opening=GATE_HALF):
    """The 문주 at the end of the walk, as the street view shows 광주역자연앤자이 GATE 1 (cp06 pano, pan 255): a dark
    portal about 20 m wide and 7.6 m high square to d (the way in): pylons either side of a `2 * half_opening` m
    opening, a deep beam over them, a guard house inside the portal on the right, two barrier arms beside it."""
    nrm = (-d[1], d[0])
    g = {"centre": end, "dir": d, "pylons": [], "half": half_opening}
    for side in (1, -1):
        off = half_opening + PYLON_W / 2
        g["pylons"].append((end[0] + nrm[0] * side * off, end[1] + nrm[1] * side * off))
    g["guard"] = (end[0] - nrm[0] * (half_opening - 2.0) + d[0] * 0.4, end[1] - nrm[1] * (half_opening - 2.0) + d[1] * 0.4)
    g["barriers"] = [(end[0] - nrm[0] * off_ - d[0] * 0.8, end[1] - nrm[1] * off_ - d[1] * 0.8) for off_ in (2.2, 4.6)]
    return g


# ------------------------------------------------------------------------------------------------ Blender
def build(bpy, sc, facade, mat, RS, col_name="Route | street"):
    """Everything above into sc (route_scene.Scene): returns {counts}; registers poles, pylons and the guard house as
    obstacles through sc.register."""
    route, walk = sc.route, [tuple(p) for p in sc.route["walk"]]
    step = route["step_m"]
    roads = route["osm"]["roads"]
    col = bpy.data.collections.get(col_name) or bpy.data.collections.new(col_name)
    if col.name not in [c.name for c in bpy.context.scene.collection.children]:
        bpy.context.scene.collection.children.link(col)
    keepouts = []
    for cross in route["crossings"]:
        for g in RS.crosswalk_geometry(route, cross, walk):
            keepouts.append((g["centre"], g["dir"], g["hw"]))
    avoid = [((c["x"], c["y"]), 4.0) for c in route["checkpoints"] if c["observed"].get("kit") not in (None, "none")]
    counts = {}
    white = mat("Route | road marking", (0.80, 0.80, 0.77), 0.55)
    yellow = mat("Route | road marking yellow", (0.80, 0.58, 0.08), 0.55)
    z = RS.ROAD_Z + 0.003
    # markings
    marks = plan_markings(roads, keepouts) + plan_stop_lines(keepouts)
    for colour, m_ in (("yellow", yellow), ("white", white)):
        verts, faces = [], []
        for mk in (x for x in marks if x["colour"] == colour):
            line, hw_, dash = mk["line"], mk["width"] / 2, mk["dash"]
            cum = R.cumulative(line)
            dirs = _dirs(line)
            for i in range(len(line) - 1):
                if dash and (cum[i] % (dash[0] + dash[1])) > dash[0]:
                    continue
                a, b, da, db = line[i], line[i + 1], dirs[i], dirs[i + 1]
                base = len(verts)
                verts += [(a[0] + da[1] * hw_, a[1] - da[0] * hw_, z), (b[0] + db[1] * hw_, b[1] - db[0] * hw_, z),
                          (b[0] - db[1] * hw_, b[1] + db[0] * hw_, z), (a[0] - da[1] * hw_, a[1] + da[0] * hw_, z)]
                faces.append((base, base + 1, base + 2, base + 3))
        if faces:
            RS.mesh_obj(f"Road markings {colour}", verts, faces, m_, col)
    counts["marking_strips"] = len(marks)
    # lamps
    steel = mat("Route | lamp steel", (0.42, 0.44, 0.46), 0.4, metal=0.7)
    led = mat("Route | lamp head", (0.15, 0.15, 0.16), 0.4)
    islands = plan_islands(route)   # a hatched island is carriageway: no lamp stands on it
    lamps = [L for L in plan_lamps(walk, step, roads, keepouts, avoid)
             if not any(R.polygon_distance((L["x"], L["y"]), isl["outline"]) < 0.5 for isl in islands)]
    for k, L in enumerate(lamps):
        h = LAMP_H if L["kind"] == "street" else 4.2
        pole = RS.box_at(f"Lamp pole {k}", (L["x"], L["y"], h / 2), (0.16, 0.16, h), 0.0, steel, col)
        sc.register(pole)
        if L["arm"]:
            ax, ay = L["arm"]
            yaw = math.atan2(ay, ax)
            RS.box_at(f"Lamp arm {k}", (L["x"] + ax * LAMP_ARM / 2, L["y"] + ay * LAMP_ARM / 2, h - 0.1),
                      (LAMP_ARM, 0.08, 0.08), yaw, steel, col)
            RS.box_at(f"Lamp head {k}", (L["x"] + ax * (LAMP_ARM + 0.25), L["y"] + ay * (LAMP_ARM + 0.25), h - 0.18),
                      (0.65, 0.28, 0.12), yaw, led, col)
        else:
            RS.box_at(f"Park lamp head {k}", (L["x"], L["y"], h + 0.2), (0.35, 0.35, 0.4), 0.0, led, col)
    counts["lamps"] = len(lamps)
    # utility poles and wires
    concrete = mat("Route | utility pole concrete", (0.62, 0.61, 0.58), 0.8)
    wire = mat("Route | wire", (0.02, 0.02, 0.02), 0.5)
    chains = plan_utility_poles(walk, roads, RS.blds(route), avoid)
    n_poles = 0
    curve = bpy.data.curves.new("Overhead wires", "CURVE")
    curve.dimensions, curve.bevel_depth = "3D", 0.012
    for chain in chains:
        for q in chain:
            p = RS.box_at(f"Utility pole {n_poles}", (q[0], q[1], POLE_H / 2), (0.3, 0.3, POLE_H), 0.0, concrete, col)
            RS.box_at(f"Utility crossarm {n_poles}", (q[0], q[1], POLE_H - 0.6), (1.4, 0.1, 0.1), 0.3, concrete, col)
            sc.register(p)
            n_poles += 1
        for a, b in zip(chain, chain[1:]):
            for zh in (POLE_H - 0.5, POLE_H - 1.0, POLE_H - 1.5):
                sp = curve.splines.new("POLY")
                sp.points.add(8)
                for j, pt in enumerate(sp.points):
                    t = j / 8
                    sag = 0.45 * 4 * t * (1 - t)
                    pt.co = (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, zh - sag, 1)
    if chains:
        curve.materials.append(wire)
        wobj = bpy.data.objects.new("Overhead wires", curve)
        col.objects.link(wobj)
    counts["utility_poles"] = n_poles
    # signal masts at signalled crossings
    head = mat("Route | signal head", (0.03, 0.03, 0.03), 0.5)
    red = mat("Route | signal lens red", (0.75, 0.05, 0.03), 0.3, emission=1.5)
    blue = mat("Route | blank sign blue", (0.05, 0.22, 0.55), 0.5)
    pole_mat = mat("Route | signal pole", (0.32, 0.33, 0.33), 0.45, metal=0.6)
    signalled = []
    def signalled_cp(cross):  # the street view says so: kit crosswalk_signals, or observed crossing.signals
        for c in route["checkpoints"]:
            o = c["observed"]
            kits = o.get("kit") if isinstance(o.get("kit"), list) else [o.get("kit")]
            if math.dist((c["x"], c["y"]), (cross["x"], cross["y"])) < 15 and (
                    "crosswalk_signals" in kits or (o.get("crossing") or {}).get("signals") is True):
                return True
        return False
    for cross in route["crossings"]:
        if cross.get("signals") or signalled_cp(cross):
            signalled += [(g["centre"], g["dir"], g["hw"]) for g in RS.crosswalk_geometry(route, cross, walk)]
    # observed poles (road view) replace the planned masts within 15 m of one that carries signals (a junction's corner)
    seen = observed_masts(route)
    masts = [m for m in plan_signal_masts(signalled, keepouts) if walk_distance((m["x"], m["y"]), walk) > 0.9 and
             not any(o["signal"] and math.dist((m["x"], m["y"]), (o["x"], o["y"])) < 15.0 for o in seen)] + seen
    ped = mat("Route | signal lens green", (0.05, 0.6, 0.35), 0.3, emission=1.2)
    for k, m in enumerate(masts):
        top = m.get("height", 6.2)
        pole = RS.box_at(f"Signal mast {k}", (m["x"], m["y"], top / 2), (0.26, 0.26, top), 0.0, pole_mat, col)
        sc.register(pole)
        ax, ay = m["arm"]
        yaw = math.atan2(ay, ax)
        L = m["arm_len"]
        if L > 0:
            RS.box_at(f"Signal arm {k}", (m["x"] + ax * L / 2, m["y"] + ay * L / 2, top - 0.3), (L, 0.14, 0.14), yaw,
                      pole_mat, col)
        fx, fy = m["faces"]
        if L > 0 and m.get("signal", True):
            hx, hy = m["x"] + ax * (L - 0.7), m["y"] + ay * (L - 0.7)
            RS.box_at(f"Signal head {k}", (hx, hy, top - 0.65), (1.25, 0.32, 0.38), yaw, head, col)
            RS.box_at(f"Signal lens {k}", (hx - ax * 0.42 + fx * 0.17, hy - ay * 0.42 + fy * 0.17, top - 0.65),
                      (0.24, 0.02, 0.24), yaw, red, col)
        if not m.get("observed") and k % 2 == 0:
            RS.box_at(f"Blank sign {k}", (m["x"] + ax * L * 0.45, m["y"] + ay * L * 0.45, 6.9), (2.6, 0.08, 1.3), yaw,
                      blue, col)
        for j, bd in enumerate(m.get("boards") or []):   # direction and name boards, blank (no lettering)
            f = math.radians(bd.get("face_deg", 0.0))
            bfx, bfy = math.sin(f), math.cos(f)
            al = float(bd.get("along_m", 0.0))
            bx, by = m["x"] + ax * al + bfx * 0.2, m["y"] + ay * al + bfy * 0.2
            RS.box_at(f"Blank sign {k}.{j}", (bx, by, float(bd["z_m"])), (float(bd["w_m"]), 0.08, float(bd["h_m"])),
                      math.atan2(bfy, bfx) - math.pi / 2, mat(f"Route | board {k}.{j}", tuple(bd["rgb"]), 0.5) if bd.get("rgb") else blue, col)
        if m.get("ped_face_deg") is not None:
            f = math.radians(m["ped_face_deg"])
            px_, py_ = m["x"] + math.sin(f) * 0.25, m["y"] + math.cos(f) * 0.25
            pyaw = math.atan2(math.cos(f), math.sin(f)) - math.pi / 2
            RS.box_at(f"Pedestrian signal head {k}", (px_, py_, 2.75), (0.32, 0.25, 0.62), pyaw, head, col)
            RS.box_at(f"Pedestrian signal lens {k}", (px_ + math.sin(f) * 0.13, py_ + math.cos(f) * 0.13, 2.6),
                      (0.22, 0.02, 0.22), pyaw, ped, col)
    counts["signal_masts"] = len(masts)
    counts["observed_poles"] = len(seen)
    # cars
    # no car parked on a still camera's spot (the street view cars stand on the road, where its car drove)
    cars = plan_cars(walk, roads, keepouts, spare=getattr(sc, "view_points", ()))
    placed = 0
    if cars and os.path.exists(CARS):
        with bpy.data.libraries.load(CARS, link=False) as (src, dst):
            dst.meshes = [m for m in src.meshes if m.startswith("car_") and not m.endswith("_lit")]
        meshes = {m.name[4:]: m for m in dst.meshes if m}
        for k, c in enumerate(cars):
            me = meshes.get(c["kind"]) or next(iter(meshes.values()))
            o = bpy.data.objects.new(f"Car {k} {c['kind']}", me)
            o.location = (c["x"], c["y"], RS.ROAD_Z)
            o.rotation_euler = (0, 0, c["yaw"])
            o.color = (*c["colour"], 1)
            col.objects.link(o)
            if c["parked"]:
                sc.obstacles.append((o.name, car_box(c), None))
            placed += 1
    elif cars:
        sc.report["warnings"].append(f"car pack missing ({CARS}): no cars")
    counts["cars"] = placed
    counts["cars_licence"] = "Generic passenger car pack by Comrade1280, CC BY 4.0 (~/.blueprint/cars/LICENCE.md)" if placed else None
    # hoarding
    hoard = facade._uv_material(bpy, "Route | construction hoarding", (0.84, 0.85, 0.84), "slats", 1.0, 400.0,
                                rough=0.5, metal=0.3, mortar=(0.66, 0.67, 0.67))
    fences = plan_hoarding(route.get("sites", []), walk, roads)
    n_runs = 0
    for f in fences:
        for run in f["runs"]:
            verts, faces, uvs = [], [], []
            cum = R.cumulative(run)
            for i, q in enumerate(run):
                verts += [(q[0], q[1], 0.0), (q[0], q[1], 3.0)]
                if i:
                    b0 = 2 * (i - 1)
                    faces.append((b0, b0 + 2, b0 + 3, b0 + 1))
                    uvs.append([(cum[i - 1], 0), (cum[i], 0), (cum[i], 3.0), (cum[i - 1], 3.0)])
            o = facade._mesh(bpy, f"Hoarding {f['site']} {n_runs}", verts, faces, uvs, [hoard], None, col)
            sc.obstacles.append((o.name, [(x, y) for x, y, _ in verts[::2]] + [(x, y) for x, y, _ in verts[::2]][::-1],
                                 None))
            n_runs += 1
    counts["hoarding_m"] = round(sum(R.cumulative(run)[-1] for f in fences for run in f["runs"]), 1)
    # banners on the hoarding (road view): plain colour, a stripe along the top; lettering only by the sign rules
    segs = [(a, b) for f in fences for run in f["runs"] for a, b in zip(run, run[1:])]
    banners = observed(route, "banner")
    for k, it in enumerate(banners if segs else []):
        p = (it["x"], it["y"])
        (_, t, _), a, b = min(((R.seg_point(p, a, b), a, b) for a, b in segs), key=lambda e: e[0][0])
        q = (a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1]))
        d = _unit((b[0] - a[0], b[1] - a[1]))
        n = (-d[1], d[0])
        if (p[0] - q[0]) * n[0] + (p[1] - q[1]) * n[1] < 0:
            n = (-n[0], -n[1])
        w, h, z = float(it["w_m"]), float(it["h_m"]), float(it.get("z_m", 1.0))
        yaw = math.atan2(d[1], d[0])
        RS.box_at(f"Banner {k}", (q[0] + n[0] * 0.06, q[1] + n[1] * 0.06, z + h / 2), (w, 0.02, h), yaw,
                  mat(f"Route | banner {k}", tuple(it.get("bg", (0.92, 0.92, 0.90))), 0.7), col)
        if it.get("stripe"):
            sz = z + h * (0.12 if it.get("stripe_at") == "bottom" else 0.88)
            RS.box_at(f"Banner stripe {k}", (q[0] + n[0] * 0.075, q[1] + n[1] * 0.075, sz), (w, 0.01, h * 0.24),
                      yaw, mat(f"Route | banner stripe {k}", tuple(it["stripe"]), 0.6), col)
    counts["banners"] = len(banners) if segs else 0
    # noise barriers (road view cp05): a concrete base, a band of green-grey translucent panels, ribbed metal panels
    # above in alternating light grey and pinkish beige bands about 1.1 m tall, galvanised H-posts every 4 m
    base_m = mat("Route | barrier base", (0.55, 0.53, 0.48), 0.85, tex="noise")
    clear_m = facade._uv_material(bpy, "Route | barrier clear band", (0.28, 0.36, 0.34), "panel", 1.95, 0.8,
                                  rough=0.15, mortar=(0.45, 0.47, 0.48))
    ribs = [facade._uv_material(bpy, f"Route | barrier panels {k}", rgb, "slats", 4.0, 0.25, rough=0.55, metal=0.2,
                                mortar=tuple(c * 0.85 for c in rgb))
            for k, rgb in enumerate(((0.66, 0.67, 0.68), (0.74, 0.64, 0.60)))]
    post_m = mat("Route | barrier posts", (0.55, 0.57, 0.58), 0.4, metal=0.7)
    total = 0.0
    for nb in plan_noise_barrier(route, walk, roads):
        for k, run in enumerate(nb["runs"]):
            cum = R.cumulative(run)
            n_bands = max(1, round((nb["height"] - 1.5) / 1.1))
            bands = [(f"panels {i}", 1.5 + (nb["height"] - 1.5) * i / n_bands, 1.5 + (nb["height"] - 1.5) * (i + 1) / n_bands,
                      ribs[i % 2]) for i in range(n_bands)]
            for name, z0, z1, m in [("base", 0.0, 0.7, base_m), ("clear", 0.7, 1.5, clear_m)] + bands:
                verts, faces, uvs = [], [], []
                for i, q in enumerate(run):
                    verts += [(q[0], q[1], z0), (q[0], q[1], z1)]
                    if i:
                        b0 = 2 * (i - 1)
                        faces.append((b0, b0 + 2, b0 + 3, b0 + 1))
                        uvs.append([(cum[i - 1], z0), (cum[i], z0), (cum[i], z1), (cum[i - 1], z1)])
                o = facade._mesh(bpy, f"Noise barrier {nb['cp']} {k} {name}", verts, faces, uvs, [m], None, col)
                if name == "base":
                    sc.obstacles.append((o.name, [(x, y) for x, y, _ in verts[::2]] +
                                         [(x, y) for x, y, _ in verts[::2]][::-1], None))
            dirs = _dirs(run)
            s = 0.0
            while s <= cum[-1]:
                j = min(range(len(run)), key=lambda i: abs(cum[i] - s))
                RS.box_at("Noise barrier post", (run[j][0], run[j][1], nb["height"] / 2 + 0.05), (0.2, 0.25, nb["height"] + 0.1),
                          math.atan2(dirs[j][1], dirs[j][0]), post_m, col)
                s += BARRIER_PITCH
            total += cum[-1]
    counts["noise_barrier_m"] = round(total, 1)
    # hatched islands: road surface (the slab is cut there, route_scene), yellow hatching and edge lines, chain posts
    asphalt = bpy.data.materials.get("Route | asphalt") or mat("Route | asphalt", (0.17, 0.17, 0.18), 0.8)
    black = mat("Route | chain post", (0.03, 0.03, 0.03), 0.5)
    band = mat("Route | chain post band", (0.85, 0.65, 0.05), 0.5)
    zr = RS.ROAD_Z

    def flat_quad(pts, z):
        area = sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(pts, pts[1:] + pts[:1]))
        return [(x, y, z) for x, y in (pts if area > 0 else pts[::-1])]

    def strip_quads(seg, width, z):
        (a, b), w2 = seg, width / 2
        d = _unit((b[0] - a[0], b[1] - a[1]))
        n = (-d[1] * w2, d[0] * w2)
        return flat_quad([(a[0] - n[0], a[1] - n[1]), (b[0] - n[0], b[1] - n[1]), (b[0] + n[0], b[1] + n[1]),
                          (a[0] + n[0], a[1] + n[1])], z)

    n_posts = 0
    for k, isl in enumerate(islands):
        verts, faces = [], []
        for (a0, b0), (a1, b1) in zip(zip(isl["a_edge"], isl["b_edge"]), list(zip(isl["a_edge"], isl["b_edge"]))[1:]):
            q = flat_quad([a0, a1, b1, b0], zr + 0.0002)
            faces.append(tuple(range(len(verts), len(verts) + 4)))
            verts += q
        RS.mesh_obj(f"Hatched island {k}", verts, faces, asphalt, col)
        verts, faces = [], []
        segs = list(isl["hatch"]) + list(zip(isl["a_edge"], isl["a_edge"][1:])) + list(zip(isl["b_edge"], isl["b_edge"][1:]))
        for j, sg in enumerate(segs):
            q = strip_quads(sg, 0.3 if j < len(isl["hatch"]) else 0.15, zr + 0.006)
            faces.append(tuple(range(len(verts), len(verts) + 4)))
            verts += q
        if faces:
            RS.mesh_obj(f"Island hatching {k}", verts, faces, yellow, col)
        for j, (x, y) in enumerate(isl["posts"]):
            RS.box_at(f"Chain post {k}.{j}", (x, y, zr + 0.45), (0.13, 0.13, 0.9), 0.0, black, col)
            RS.box_at(f"Chain post band {k}.{j}", (x, y, zr + 0.72), (0.14, 0.14, 0.12), 0.0, band, col)
            n_posts += 1
        if isl["chain"] and len(isl["posts"]) > 1:
            chain = bpy.data.curves.new(f"Island chain {k}", "CURVE")
            chain.dimensions, chain.bevel_depth = "3D", 0.012
            for a, b in zip(isl["posts"], isl["posts"][1:]):
                sp = chain.splines.new("POLY")
                sp.points.add(6)
                for j, pt in enumerate(sp.points):
                    t = j / 6
                    pt.co = (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, zr + 0.62 - 0.14 * 4 * t * (1 - t), 1)
            chain.materials.append(black)
            col.objects.link(bpy.data.objects.new(f"Island chain {k}", chain))
    counts["hatched_islands"] = len(islands)
    counts["island_posts"] = n_posts
    # planted strips: a 0.25 m concrete kerb round a bed, a clipped hedge 0.9 m tall
    kerb_m = mat("Route | planter kerb", (0.55, 0.55, 0.53), 0.8, tex="noise")
    hedge_m = mat("Route | hedge", (0.07, 0.15, 0.05), 0.9, tex="noise")
    strips = plan_planted_strips(route)
    for k, ps in enumerate(strips):
        for name, half, z0, z1, m_ in (("kerb", ps["width"] / 2, 0.0, 0.25, kerb_m),
                                       ("hedge", ps["width"] / 2 - 0.25, 0.2, 1.0, hedge_m)):
            left, right = R.ribbon(ps["line"], half)
            n = len(left)
            verts = [(x, y, z0) for x, y in left + right] + [(x, y, z1) for x, y in left + right]
            faces = []
            for i in range(n - 1):
                faces += [(2 * n + i, 2 * n + i + 1, 3 * n + i + 1, 3 * n + i),   # top
                          (i, i + 1, 2 * n + i + 1, 2 * n + i), (n + i, 3 * n + i, 3 * n + i + 1, n + i + 1)]
            faces += [(0, n, 3 * n, 2 * n), (n - 1, 2 * n - 1, 4 * n - 1, 3 * n - 1)]
            RS.mesh_obj(f"Planted strip {k} {name}", verts, faces, m_, col)
    counts["planted_strips_m"] = round(sum(R.cumulative(ps["line"])[-1] for ps in strips), 1)
    # billboards: a main column at one end, a post under the panel, a grey frame and a blank face
    frame_m = mat("Route | billboard frame", (0.42, 0.43, 0.44), 0.5, metal=0.5)
    face_m = mat("Route | billboard face", (0.60, 0.61, 0.60), 0.7)
    boards = observed(route, "billboard")
    for k, it in enumerate(boards):
        a, f = math.radians(it["axis_deg"]), math.radians(it["face_deg"])
        ax, ay, fx, fy = math.sin(a), math.cos(a), math.sin(f), math.cos(f)
        w, h, bot = float(it["w_m"]), float(it["h_m"]), float(it["bottom_m"])
        x0, y0 = it["x"], it["y"]
        sc.register(RS.box_at(f"Billboard column {k}", (x0, y0, (bot + h + 0.4) / 2), (0.7, 0.7, bot + h + 0.4), a, frame_m, col))
        p2 = (x0 + ax * w * 0.6, y0 + ay * w * 0.6)
        sc.register(RS.box_at(f"Billboard post {k}", (p2[0], p2[1], bot / 2), (0.3, 0.3, bot), a, frame_m, col))
        cx, cy = x0 + ax * w / 2, y0 + ay * w / 2
        yaw = math.atan2(ay, ax)
        RS.box_at(f"Billboard frame {k}", (cx, cy, bot + h / 2), (w, 0.5, h), yaw, frame_m, col)
        RS.box_at(f"Billboard face {k}", (cx + fx * 0.27, cy + fy * 0.27, bot + h / 2), (w - 0.3, 0.04, h - 0.3), yaw, face_m, col)
    counts["billboards"] = len(boards)
    return counts


def build_gate(bpy, sc, e, mat, RS):
    """The 문주 (complex main gate) at the end of the walk, from street view (cp06 pano, pan 255): charcoal granite
    pylons and beam, a warm wood-tone soffit, a rust-coloured (corten) panel on the left pylon's face, a light grey
    guard house with dark glass inside the portal, two barrier arms. No name, number or logo."""
    granite = mat("Route | gate granite", (0.08, 0.08, 0.085), 0.45, tex="noise")
    soffit = mat("Route | gate soffit", (0.50, 0.30, 0.17), 0.6)
    corten = mat("Route | gate corten panel", (0.42, 0.16, 0.07), 0.7, tex="noise")
    glass = mat("Route | guard house glass", (0.04, 0.055, 0.065), 0.05)
    frame = mat("Route | guard house frame", (0.66, 0.67, 0.67), 0.5)
    arm = mat("Route | barrier arm", (0.85, 0.80, 0.75), 0.5)
    (gx, gy), d = e["loc"], e["dir"]
    g = plan_gate((gx, gy), d)
    yaw = math.atan2(d[1], d[0])
    nrm = (-d[1], d[0])
    k = sc.col["kit"]
    n = 0
    for i, c in enumerate(g["pylons"]):
        p = RS.box_at("Gate pylon", (c[0], c[1], GATE_H / 2), (PYLON_D, PYLON_W, GATE_H), yaw, granite, k)
        sc.register(p)
        n += 1
        if i == 0:  # the left pylon (seen walking in) carries a rust panel on its street face
            RS.box_at("Gate panel", (c[0] - d[0] * (PYLON_D / 2 + 0.02), c[1] - d[1] * (PYLON_D / 2 + 0.02), 3.2),
                      (0.04, PYLON_W - 0.3, 4.6), yaw, corten, k)
            n += 1
    span = 2 * (g["half"] + PYLON_W)
    beam = RS.box_at("Gate beam", (gx, gy, GATE_H - BEAM_T / 2), (PYLON_D, span, BEAM_T), yaw, granite, k)
    sc.solids.append(beam)
    RS.box_at("Gate soffit", (gx, gy, GATE_H - BEAM_T - 0.01), (PYLON_D - 0.2, span - 2 * PYLON_W, 0.02), yaw, soffit, k)
    hx, hy = g["guard"]
    house = RS.box_at("Guard house", (hx, hy, 1.5), (3.0, 3.0, 3.0), yaw, frame, k)
    sc.register(house)
    RS.box_at("Guard house glass", (hx - d[0] * 1.51, hy - d[1] * 1.51, 1.7), (0.02, 2.6, 1.6), yaw, glass, k)
    RS.box_at("Guard house glass side", (hx + nrm[0] * 1.51, hy + nrm[1] * 1.51, 1.7), (2.6, 0.02, 1.6), yaw, glass, k)
    for bx, by in g["barriers"]:
        RS.box_at("Barrier post", (bx, by, 0.5), (0.3, 0.3, 1.0), yaw, frame, k)
        RS.box_at("Barrier arm", (bx + nrm[0] * 1.7, by + nrm[1] * 1.7, 0.95), (0.06, 3.4, 0.08), yaw, arm, k)
    return n + 6


# ------------------------------------------------------------------------------------------------ selftest
def selftest():
    road = {"id": 1, "highway": "secondary", "width_m": 13.0, "lanes": "4", "oneway": False,
            "line": [(-100.0, 0.0), (100.0, 0.0)]}
    village = {"id": 2, "highway": "living_street", "width_m": 6.0, "lanes": None, "oneway": False,
               "line": [(30.0, 8.0), (30.0, 120.0)]}
    roads = [road, village]
    walk = R.resample([(-60.0, 8.0), (25.0, 8.0), (25.0, 100.0)], 1.0)
    keep = [((0.0, 0.0), (1.0, 0.0), 6.5)]  # a crosswalk across the secondary at x = 0 (road direction +x)
    marks = plan_markings(roads, keep)
    yellow = [m for m in marks if m["colour"] == "yellow"]
    white = [m for m in marks if m["colour"] == "white"]
    assert len(yellow) == 4 and len(white) == 4, (len(yellow), len(white))   # 2 lines + 1 lane line each side, cut in two
    assert not any(in_keepout(q, keep) for m in marks for q in m["line"])
    assert not any(m["road"] == 2 for m in marks)                            # a 6 m living street: no paint
    stops = plan_stop_lines(keep)
    # traffic heading east (+x) keeps right (-y): the stop line west of the crosswalk is on the south half
    west = next(s for s in stops if s["line"][0][0] < 0)
    assert all(q[1] < 0 for q in west["line"]), west
    lamps = plan_lamps(walk, 1.0, roads, keep, [])
    street = [L for L in lamps if L["kind"] == "street"]
    assert street and all(walk_distance((L["x"], L["y"]), walk) >= 0.9 for L in lamps)
    assert all(not on_carriageway((L["x"], L["y"]), roads, 0.2) for L in lamps)
    assert any(L["y"] < 0 for L in street) and any(L["y"] > 0 for L in street)  # both kerbs
    chains = plan_utility_poles(walk, roads, [], [])
    assert chains and all(abs(abs(q[0] - 30.0) - 3.3) < 0.05 for c in chains for q in c), chains
    masts = plan_signal_masts(keep, keep)
    # the pole for eastbound traffic (coming from the west, s = -1) stands on the south kerb east of the crosswalk
    m_east = next(m for m in masts if m["x"] > 0)
    assert m_east["y"] < -6.5 and m_east["arm"][1] > 0, m_east
    cars = plan_cars(walk, roads, keep)
    assert cars and all(min(walk_distance(c, walk) for c in car_box(k)) >= 1.2 for k in cars for c in [car_box(k)[0]])
    for k in cars:
        if k["road"] == 1:
            # keeping right: heading east (yaw 0) south of the centreline, heading west north of it
            assert (k["y"] < 0) == (abs(k["yaw"]) < 1e-6), k
    assert plan_cars(walk, roads, keep) == cars
    site = {"id": "s", "outline": [(-50.0, 20.0), (20.0, 20.0), (20.0, 90.0), (-50.0, 90.0)]}
    w2 = R.resample([(10.0, 10.0), (10.0, 100.0)], 1.0)
    fen = plan_hoarding([site], w2, roads)
    assert fen and fen[0]["side"] == 1 and fen[0]["runs"]          # the site lies west (left of a northward walk)
    assert all(walk_distance(q, w2) >= 3.9 for run in fen[0]["runs"] for q in run)
    g = plan_gate((0.0, 0.0), (0.0, 1.0))   # walking north: left is west (-x)
    assert abs(abs(g["pylons"][0][0]) - (GATE_HALF + PYLON_W / 2)) < 1e-9 and g["pylons"][0][0] < 0
    assert g["guard"][0] > 0 and abs(g["guard"][0]) < GATE_HALF  # inside the portal, on the right
    # a noise barrier on the north side of a dual carriageway: outside the northern way only, gapped at the walk
    south = {"id": 3, "name": "대로", "highway": "primary", "width_m": 10.0, "line": [(-150.0, 0.0), (150.0, 0.0)]}
    north = {"id": 4, "name": "대로", "highway": "primary", "width_m": 10.0, "line": [(150.0, 14.0), (-150.0, 14.0)]}
    rt = {"checkpoints": [{"id": "cp9", "x": 0.0, "y": 7.0,
                           "observed": {"noise_barrier": {"road": "대로", "side_deg": 0, "half_length_m": 60}}}]}
    wk = [(0.0, -30.0 + i) for i in range(70)]            # crossing both ways at x 0
    nb = plan_noise_barrier(rt, wk, [south, north])
    pts = [q for run in nb[0]["runs"] for q in run]
    assert len(nb[0]["runs"]) == 2 and all(abs(q[1] - 19.8) < 0.05 for q in pts), nb   # 14 + 5 + 0.8, north only
    assert all(abs(q[0]) > BARRIER_GAP - 0.01 and abs(q[0]) <= 61 for q in pts)
    # observed furniture: a gore between way a (y 0, 6 m) and way b diverging north (4 m), posts inside a's kerb
    wa = {"id": 5, "highway": "tertiary", "width_m": 6.0, "line": [(-50.0, 0.0), (50.0, 0.0)]}
    wb = {"id": 6, "highway": "tertiary", "width_m": 4.0, "line": [(-50.0, 6.5), (50.0, 20.0)]}
    furn = [{"kind": "hatched_island", "between": ["5", "6"]},
            {"kind": "planted_strip", "way": "5", "side_deg": 180},
            {"kind": "pole", "x": 1.0, "y": -4.0, "arm_deg": 90, "arm_m": 5, "boards": [{"z_m": 7, "w_m": 3, "h_m": 1}]}]
    rt = {"checkpoints": [{"id": "cpf", "x": 0.0, "y": -10.0, "observed": {"furniture": furn}}],
          "osm": {"roads": [wa, wb]}, "walk": [(-60.0, -40.0 + i * 0.0) for i in range(2)]}
    isl = plan_islands(rt)
    assert len(isl) == 1 and isl[0]["posts"] and isl[0]["hatch"], isl
    assert all(abs(p[1] - 3.3) < 0.05 for p in isl[0]["posts"]), isl[0]["posts"]   # 0.3 m inside way a's kerb
    gaps = [math.dist(p, q) for p, q in zip(isl[0]["a_edge"], isl[0]["b_edge"])]
    assert all(0.3 < g < 10.0 for g in gaps) and max(gaps) > 9.0, gaps                # 1.5 m at the nose, cut at 10 m
    mids = [((a[0] + b[0]) / 2, (a[1] + b[1]) / 2) for a, b in isl[0]["hatch"]]
    assert all(R.point_in_polygon(m, isl[0]["outline"]) for m in mids)
    ps = plan_planted_strips(rt)
    assert len(ps) == 1 and all(abs(q[1] + 4.3) < 0.05 for q in ps[0]["line"]), ps   # south of way a: 3 + 0.3 + 1
    assert min(q[0] for q in ps[0]["line"]) >= -44.1 and max(q[0] for q in ps[0]["line"]) <= 44.1
    (sx, sy), yaw = place_shelter({"x": 0.0, "y": -6.0, "kerb_offset_m": 2.0}, [wa])
    assert abs(sx) < 1e-6 and abs(sy + 5.0) < 1e-6 and abs(abs(yaw) - math.pi) < 1e-6, (sx, sy, yaw)
    (sx, sy), _ = place_shelter({"x": 0.0, "y": -6.0}, [wa])
    assert abs(sx) < 1e-6 and abs(sy + 6.0) < 1e-6, (sx, sy)
    m = observed_masts(rt)
    assert len(m) == 1 and abs(m[0]["arm"][0] - 1) < 1e-9 and m[0]["observed"] and m[0]["boards"]
    print("streetscape selftest ok")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if "--selftest" in sys.argv:
        selftest()
