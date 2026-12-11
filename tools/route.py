"""A walking route for a route guide film: the path in metres, its turns and crossings, the street around it from
OpenStreetMap, and one checkpoint per place that has to be looked at in street view before the scene is built.

Plain Python 3.8+ (stdlib only, no Blender). The scene builder (`route_scene.py`) imports this module for the walk
line, the camera track and the checks, so the two cannot disagree.

    python tools/route.py plan spec.json --job D:/work/route          # -> job/route.json (+ job/cache/*.json)
    python tools/route.py plan spec.json --job ... --offline          # only what is cached; refuses to touch the network
    python tools/route.py plan spec.json --job ... --vworld-env <dotenv>   # + VWorld building footprints with floors
    python tools/route.py check D:/work/route/route.json              # what is still unfilled; exit 1 until every checkpoint is
    python tools/route.py walk route.json                             # the walk line again after filling observations
    python tools/route.py plot route.json --out plan.png              # working plan picture (Pillow: python without -I)
    python tools/route.py terrain route.json --sheets job/terrain     # NGII 1:5000 sheets -> job/terrain/ground.json
    python tools/route.py compare route.json --stills out/stills --out compare   # still beside street view, per checkpoint
    python -I tools/route.py --selftest                               # no network, synthetic route and OSM fixture

spec.json (coordinates come from the agent: the kakaomap MCP `search_places` / `address_to_coordinates`):

    {"name": "exit2-to-gate1", "mode": "walk",
     "start": {"lat": 37.3993, "lon": 127.2530, "name": "...", "kind": "subway_exit"},
     "end":   {"lat": 37.4038, "lon": 127.2531, "name": "...", "kind": "gate"},
     "via": [{"lat": ..., "lon": ..., "name": "..."}],               # optional, passed to the router in order
     "waypoints": [[lat, lon], ...],                                 # optional manual path (router "manual", or the fallback)
     "router": "osrm",                                               # osrm (FOSSGIS foot profile) | manual
     "walk_speed_m_s": 1.3, "corridor_m": 60, "side": "right",       # side of the road when nothing says otherwise
     "sidewalk_width_m": 3.0, "turn_deg": 35, "step_m": 1.0,
     "kakao": {"distance_m": 567, "duration_s": 541, "steps": ["..."]}}   # optional: kakaomap get_route(mode=walk) pasted

kakaomap's get_route(mode="walk") returns distance, duration and step guidance (exit number, crossings, landmarks) but no
coordinates (checked 2026-12-06), so the path comes from OSRM or manual waypoints, and the kakao numbers are kept as a
cross-check (`plan` warns when the lengths differ by more than 20%).

Network use: at most one OSRM request and one Overpass request per run, each only when its response is not cached under
job/cache/ (the cache key is the request itself), with a descriptive User-Agent that carries no personal data. FOSSGIS
asks for at most one request a second, a valid User-Agent and attribution; overpass-api.de for under about 10,000
requests and 1 GB a day. `--refresh` fetches again (still one each). VWorld (GIS건물통합정보, CC BY) is paged until
complete and cached the same way, without the key (references/route-guide.md, "VWorld buildings").

Projection: east/north metres on the WGS84 tangent plane at the start (exact ECEF -> ENU). A point d metres from the
origin is d^2/2R below that plane, and plane distances are short of ground distances by about d^3/(6R^2): under 1 mm
within 5 km. Heights: neither OSM nor the VWorld Data API has them; `terrain` reads NGII contour sheets the user
downloaded (tools/terrain.py) into a ground file the scene uses with --terrain. Without it the scene is flat.

route.json (x east, y north, metres; s = distance along the path):
    path        the router's line, simplified (Douglas-Peucker, `simplify_m`) and resampled every `step_m`
    walk        the line the walker takes: the path moved off a road's centreline onto its sidewalk where the router ran
                along a road (side from the checkpoints, else from where the walker came from, else `side`)
    turns       [{s, x, y, angle_deg, direction}] where the heading turns by `turn_deg` or more over +-8 m
    crossings   [{s, x, y, road, highway, width_m, length_m, signals, osm}] where the walk crosses a road's centreline
    checkpoints start, every turn, crossing, bus stop and via point, and the end; each with lat/lon, heading, street-view
                links, `osm_hint` (what OSM says, unconfirmed) and `observed` (filled by the agent after looking; `kit` is
                what the scene places there, or "none")
    buildings   what the scene builds: VWorld footprints (source, kind, floors, height_m, height_from, ground_floor_m,
                floor_m) and the OSM ones VWorld does not cover; footprints the walk passes through are left out
                (source.buildings_walked_through)
    osm         buildings (outline, levels, height_m), roads (line, highway, width_m, lanes, name), trees, attribution
"""
import argparse
import hashlib
import json
import math
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

USER_AGENT = "blueprint-route-guide/1.0 (offline 3D street-scene builder; python-urllib; one request per run, cached)"
OSRM_URL = "https://routing.openstreetmap.de/routed-foot/route/v1/driving/{coords}?overview=full&geometries=geojson&steps=true"
OVERPASS_URL = "https://overpass-api.de/api/interpreter"
OSM_ATTRIBUTION = "지도 데이터 © OpenStreetMap contributors, ODbL 1.0 (https://www.openstreetmap.org/copyright)"
OSRM_ATTRIBUTION = "경로 계산: OSRM (FOSSGIS routing.openstreetmap.de), 데이터 © OpenStreetMap contributors"

A_WGS, F_WGS = 6378137.0, 1 / 298.257223563
E2 = F_WGS * (2 - F_WGS)

# Roads a pedestrian crosses. Widths are fallbacks for ways without a width or lanes tag: a typical carriageway of each
# class in a Korean town (kerb to kerb); check them in street view and put the real value in the checkpoint.
CAR_ROADS = {"motorway": 22.0, "trunk": 22.0, "primary": 20.0, "secondary": 15.0, "tertiary": 12.0,
             "unclassified": 7.0, "residential": 7.0, "living_street": 6.0, "service": 5.0,
             "motorway_link": 7.0, "trunk_link": 7.0, "primary_link": 7.0, "secondary_link": 7.0, "tertiary_link": 7.0}
LANE_M = 3.25           # a lane where only `lanes` is tagged
LEVEL_M = 3.0           # a storey where only building:levels is tagged
DEFAULT_LEVELS = {"apartments": 15, "residential": 4, "commercial": 5, "retail": 3, "house": 2, "train_station": 2,
                  "school": 4, "church": 3, "yes": 4}

KITS = {"subway_exit_stairs", "subway_exit_escalator", "bus_shelter", "smart_shelter", "bus_pole", "crosswalk",
        "crosswalk_signals", "gate", "bollards", "none"}
OBSERVED = {"what": "", "kit": None, "side": None, "sidewalk_width_m": None, "kerb": None, "trees": None,
            "building_edge": None, "subway_exit": None, "crossing": None, "bus_shelter": None, "gate": None,
            "facing_deg": None, "screenshot": "", "looked": False}


# ------------------------------------------------------------------------------------------------ projection
def _ecef(lat, lon, h=0.0):
    la, lo = math.radians(lat), math.radians(lon)
    n = A_WGS / math.sqrt(1 - E2 * math.sin(la) ** 2)
    return ((n + h) * math.cos(la) * math.cos(lo), (n + h) * math.cos(la) * math.sin(lo),
            (n * (1 - E2) + h) * math.sin(la))


def _geodetic(x, y, z):
    lon = math.atan2(y, x)
    p = math.hypot(x, y)
    lat = math.atan2(z, p * (1 - E2))
    h = 0.0
    for _ in range(6):
        n = A_WGS / math.sqrt(1 - E2 * math.sin(lat) ** 2)
        h = p / math.cos(lat) - n
        lat = math.atan2(z, p * (1 - E2 * n / (n + h)))
    return math.degrees(lat), math.degrees(lon), h


class Frame:
    """East/north metres on the WGS84 tangent plane at (lat0, lon0)."""

    def __init__(self, lat0, lon0):
        self.lat0, self.lon0 = lat0, lon0
        self.o = _ecef(lat0, lon0)
        la, lo = math.radians(lat0), math.radians(lon0)
        self.e = (-math.sin(lo), math.cos(lo), 0.0)
        self.n = (-math.sin(la) * math.cos(lo), -math.sin(la) * math.sin(lo), math.cos(la))
        self.u = (math.cos(la) * math.cos(lo), math.cos(la) * math.sin(lo), math.sin(la))

    def xy(self, lat, lon):
        p = _ecef(lat, lon)
        d = [p[i] - self.o[i] for i in range(3)]
        return (sum(d[i] * self.e[i] for i in range(3)), sum(d[i] * self.n[i] for i in range(3)))

    def ll(self, x, y):
        u = -(x * x + y * y) / (2 * A_WGS)
        for _ in range(3):
            p = [self.o[i] + x * self.e[i] + y * self.n[i] + u * self.u[i] for i in range(3)]
            lat, lon, h = _geodetic(*p)
            u -= h
        return lat, lon


# ------------------------------------------------------------------------------------------------ geometry
def dist(a, b):
    return math.hypot(b[0] - a[0], b[1] - a[1])


def seg_point(p, a, b):
    """(distance, t, signed lateral) of p from segment a-b; lateral > 0 left of a->b."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    ll = dx * dx + dy * dy
    t = 0.0 if ll == 0 else max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / ll))
    q = (a[0] + t * dx, a[1] + t * dy)
    side = (dx * (p[1] - a[1]) - dy * (p[0] - a[0])) / math.sqrt(ll) if ll else 0.0
    return dist(p, q), t, side


def simplify(points, tol):
    """Douglas-Peucker."""
    if len(points) < 3:
        return list(points)
    keep = [False] * len(points)
    keep[0] = keep[-1] = True
    stack = [(0, len(points) - 1)]
    while stack:
        i, j = stack.pop()
        best, k = -1.0, None
        for m in range(i + 1, j):
            d = seg_point(points[m], points[i], points[j])[0]
            if d > best:
                best, k = d, m
        if k is not None and best > tol:
            keep[k] = True
            stack += [(i, k), (k, j)]
    return [p for p, f in zip(points, keep) if f]


def cumulative(points):
    s = [0.0]
    for a, b in zip(points, points[1:]):
        s.append(s[-1] + dist(a, b))
    return s


def resample(points, step):
    """Points every `step` metres along the line (the last one at its end)."""
    s = cumulative(points)
    total = s[-1]
    n = max(1, int(math.ceil(total / step - 1e-9)))
    out, j = [], 0
    for i in range(n + 1):
        t = min(total, i * step)
        while j < len(s) - 2 and s[j + 1] < t:
            j += 1
        seg = s[j + 1] - s[j]
        f = 0.0 if seg == 0 else (t - s[j]) / seg
        a, b = points[j], points[j + 1]
        out.append((a[0] + f * (b[0] - a[0]), a[1] + f * (b[1] - a[1])))
    return out


def at(points, s_list, s):
    """The point at distance s on a line with cumulative distances s_list."""
    s = max(0.0, min(s_list[-1], s))
    lo, hi = 0, len(s_list) - 1
    while hi - lo > 1:
        mid = (lo + hi) // 2
        if s_list[mid] <= s:
            lo = mid
        else:
            hi = mid
    seg = s_list[hi] - s_list[lo]
    f = 0.0 if seg == 0 else (s - s_list[lo]) / seg
    a, b = points[lo], points[hi]
    return (a[0] + f * (b[0] - a[0]), a[1] + f * (b[1] - a[1]))


def heading(a, b):
    """Compass heading a->b in degrees (0 north, 90 east)."""
    return math.degrees(math.atan2(b[0] - a[0], b[1] - a[1])) % 360


def ribbon(line, half, miter_limit=2.0):
    """(left, right) edges of a band `half` metres either side of a polyline, mitred at the bends (capped at
    miter_limit x half, so a hairpin does not throw a spike)."""
    left, right = [], []
    n = len(line)
    for i in range(n):
        a = line[max(0, i - 1)]
        b = line[min(n - 1, i + 1)]
        if i == 0 or i == n - 1:
            t = (b[0] - a[0], b[1] - a[1])
            ln = math.hypot(*t) or 1.0
            nx, ny, k = -t[1] / ln, t[0] / ln, 1.0
        else:
            p = line[i]
            t1 = (p[0] - a[0], p[1] - a[1])
            t2 = (b[0] - p[0], b[1] - p[1])
            l1, l2 = math.hypot(*t1) or 1.0, math.hypot(*t2) or 1.0
            n1 = (-t1[1] / l1, t1[0] / l1)
            n2 = (-t2[1] / l2, t2[0] / l2)
            mx, my = n1[0] + n2[0], n1[1] + n2[1]
            ml = math.hypot(mx, my) or 1.0
            nx, ny = mx / ml, my / ml
            cos = nx * n1[0] + ny * n1[1]
            k = min(miter_limit, 1.0 / max(cos, 1e-6))
        p = line[i]
        left.append((p[0] + nx * half * k, p[1] + ny * half * k))
        right.append((p[0] - nx * half * k, p[1] - ny * half * k))
    return left, right


def turns(points, step, threshold, window=8.0):
    k = max(1, int(round(window / step)))
    found = []
    for i in range(k, len(points) - k):
        a, b, c = points[i - k], points[i], points[i + k]
        v1, v2 = (b[0] - a[0], b[1] - a[1]), (c[0] - b[0], c[1] - b[1])
        ang = math.degrees(math.atan2(v1[0] * v2[1] - v1[1] * v2[0], v1[0] * v2[0] + v1[1] * v2[1]))
        if abs(ang) >= threshold:
            if found and i - found[-1][0] <= k:
                if abs(ang) > abs(found[-1][1]):
                    found[-1] = (i, ang)
            else:
                found.append((i, ang))
    return [{"s": round(i * step, 2), "x": round(points[i][0], 3), "y": round(points[i][1], 3),
             "angle_deg": round(a, 1), "direction": "left" if a > 0 else "right"} for i, a in found]


def _intersect(p1, p2, q1, q2):
    d = (p2[0] - p1[0]) * (q2[1] - q1[1]) - (p2[1] - p1[1]) * (q2[0] - q1[0])
    if abs(d) < 1e-12:
        return None
    t = ((q1[0] - p1[0]) * (q2[1] - q1[1]) - (q1[1] - p1[1]) * (q2[0] - q1[0])) / d
    u = ((q1[0] - p1[0]) * (p2[1] - p1[1]) - (q1[1] - p1[1]) * (p2[0] - p1[0])) / d
    if -1e-9 <= t <= 1 + 1e-9 and -1e-9 <= u <= 1 + 1e-9:
        return t
    return None


def point_in_polygon(p, poly):
    x, y = p
    inside = False
    for (x1, y1), (x2, y2) in zip(poly, poly[1:] + poly[:1]):
        if (y1 > y) != (y2 > y) and x < x1 + (y - y1) * (x2 - x1) / (y2 - y1):
            inside = not inside
    return inside


def polygon_distance(p, poly):
    if point_in_polygon(p, poly):
        return 0.0
    return min(seg_point(p, a, b)[0] for a, b in zip(poly, poly[1:] + poly[:1]))


def road_near(p, roads, reach):
    """[(distance, signed lateral, unit direction, road)] for car roads whose centreline is within reach + half width."""
    out = []
    for r in roads:
        hw = r["width_m"] / 2
        best = None
        for a, b in zip(r["line"], r["line"][1:]):
            d, t, side = seg_point(p, a, b)
            if d <= hw + reach and (best is None or d < best[0]):
                ln = dist(a, b) or 1.0
                best = (d, side, ((b[0] - a[0]) / ln, (b[1] - a[1]) / ln), r)
        if best:
            out.append(best)
    return sorted(out, key=lambda e: e[0])


# ------------------------------------------------------------------------------------------------ crossings and the walk line
def _layer(r):
    try:
        return int(str(r.get("layer") or "0").strip())
    except ValueError:
        return 0


def _grade(r):
    return bool(r.get("bridge") or r.get("tunnel")) or _layer(r) != 0


def crossings(path, step, roads, footways=(), merge_m=6.0):
    """Where the path crosses a carriageway's centreline at more than about 30 degrees (|cos| < 0.85, the same line
    walk_line uses for running along a road). Crossings whose kerb-to-kerb spans are less than merge_m apart are one crossing (a dual carriageway mapped
    as two one-way ways, its slip lanes): `roads` lists them and `length_m` spans them kerb to kerb. A crossing where
    the road is a bridge or a tunnel, or where the path follows a footway with tunnel/bridge/layer, is
    `grade`: "underpass" | "overpass" (no carriageway at the walker's level; the film cuts across it)."""
    found = []
    s_line = [k * step for k in range(len(path))]
    for r in roads:
        for i, (a, b) in enumerate(zip(path, path[1:])):
            for q1, q2 in zip(r["line"], r["line"][1:]):
                t = _intersect(a, b, q1, q2)
                if t is None:
                    continue
                pv = (b[0] - a[0], b[1] - a[1])
                rv = (q2[0] - q1[0], q2[1] - q1[1])
                cos = abs(pv[0] * rv[0] + pv[1] * rv[1]) / ((math.hypot(*pv) * math.hypot(*rv)) or 1)
                if cos >= 0.85:  # running along it, not across it
                    continue
                s = (i + t) * step
                p = (a[0] + t * pv[0], a[1] + t * pv[1])
                hw = r["width_m"] / 2
                inside = [k for k, q in enumerate(path)
                          if abs(k * step - s) < hw * 3 + 5
                          and min(seg_point(q, c, d)[0] for c, d in zip(r["line"], r["line"][1:])) < hw]
                span = (inside[0] * step, inside[-1] * step) if inside else (s - hw, s + hw)
                if r.get("tunnel") or _layer(r) < 0:
                    continue  # the road runs below: nothing to cross at the walker's level
                grade = "underpass" if r.get("bridge") or _layer(r) > 0 else None
                for f in footways:
                    if _grade(f) and min(seg_point(p, c, d)[0] for c, d in zip(f["line"], f["line"][1:])) < 3.0:
                        grade = "underpass" if f.get("tunnel") or _layer(f) < 0 else "overpass"
                found.append({"s": s, "span": span, "road": r.get("name") or "", "road_id": r["id"],
                              "highway": r["highway"], "width_m": r["width_m"], "grade": grade})
    found.sort(key=lambda c: c["s"])
    groups = []
    for c in found:  # merge_m: the widest gap between two carriageways that still reads as one crossing (an island)
        if groups and c["span"][0] - max(x["span"][1] for x in groups[-1]) < merge_m:
            groups[-1].append(c)
        else:
            groups.append([c])
    out = []
    for g in groups:
        lo = min(c["span"][0] for c in g)
        hi = max(c["span"][1] for c in g)
        s = (lo + hi) / 2
        p = at(path, s_line, s)
        main = max(g, key=lambda c: c["width_m"])
        roads_seen = []
        for c in g:
            if c["road_id"] not in [x["id"] for x in roads_seen]:
                roads_seen.append({"id": c["road_id"], "name": c["road"], "highway": c["highway"], "width_m": c["width_m"]})
        out.append({"s": round(s, 2), "x": round(p[0], 3), "y": round(p[1], 3), "s0": round(lo, 1), "s1": round(hi, 1),
                    "road": main["road"], "road_id": main["road_id"], "highway": main["highway"],
                    "width_m": main["width_m"], "length_m": round(max(hi - lo, step), 1), "roads": roads_seen,
                    "grade": next((c["grade"] for c in g if c["grade"]), None), "signals": None, "osm": {}})
    return out


def attach_crossing_nodes(cross, nodes):
    for c in cross:
        near = [(dist((c["x"], c["y"]), (n["x"], n["y"])), n) for n in nodes
                if n["tags"].get("highway") in ("crossing", "traffic_signals") or "crossing" in n["tags"]]
        near = [e for e in near if e[0] < 15.0]
        if near:
            d, n = min(near, key=lambda e: e[0])
            tags = n["tags"]
            c["osm"] = {"node": n["id"], "distance_m": round(d, 1), "tags": tags}
            c["signals"] = bool(tags.get("crossing") == "traffic_signals" or tags.get("crossing:signals") == "yes"
                                or tags.get("highway") == "traffic_signals")
    return cross


def walk_line(path, step, roads, cross, checkpoints, default_side="right", default_width=3.0, smooth_m=8.0):
    """The path moved from a road's centreline to its sidewalk wherever the router ran along a road.

    A sample runs along a road when that road's centreline is within its half width + 0.5 m and nearly parallel
    (|cos| > 0.85). Each run of samples along one road takes a side: a checkpoint in the run whose `observed.side` is
    set, else the side of the road the walker was on just before the run (or just after it), else `default_side`
    relative to the walking direction. The offset is half the carriageway plus half the sidewalk (`sidewalk_width_m` of
    a checkpoint in the run, else default_width) and is eased in and out over `smooth_m`."""
    n = len(path)
    along = [None] * n
    for i, p in enumerate(path):
        j = min(n - 1, i + 1)
        k = max(0, j - 1)
        dv = (path[j][0] - path[k][0], path[j][1] - path[k][1])
        ln = math.hypot(*dv) or 1.0
        dv = (dv[0] / ln, dv[1] / ln)
        for d, side, rdir, r in road_near(p, roads, 0.5):
            if d <= r["width_m"] / 2 + 0.5 and abs(dv[0] * rdir[0] + dv[1] * rdir[1]) > 0.85:
                along[i] = (r, rdir, side, dv)
                break
    runs, i = [], 0
    while i < n:
        if along[i] is None:
            i += 1
            continue
        j = i
        while j + 1 < n and along[j + 1] is not None and along[j + 1][0]["id"] == along[i][0]["id"]:
            j += 1
        runs.append((i, j))
        i = j + 1
    offsets = [(0.0, 0.0)] * n
    sides = []
    for i, j in runs:
        r = along[i][0]
        hw = r["width_m"] / 2
        s0, s1 = i * step, j * step
        cps = [c for c in checkpoints if s0 - 5 <= c["s"] <= s1]
        width = next((c["observed"]["sidewalk_width_m"] for c in cps if c["observed"].get("sidewalk_width_m")),
                     default_width)
        side_word = next((c["observed"]["side"] for c in cps if c["observed"].get("side") in ("left", "right")), None)
        sign, why = None, ""
        if side_word:
            why = "checkpoint"
            walk_dir = along[i][3]
            rdir = along[i][1]
            same = walk_dir[0] * rdir[0] + walk_dir[1] * rdir[1] > 0
            sign = (1 if side_word == "left" else -1) * (1 if same else -1)
        if sign is None:
            for k in list(range(i - 1, max(-1, i - int(20 / step)), -1)) + list(range(j + 1, min(n, j + int(20 / step)))):
                hits = [e for e in road_near(path[k], [r], 30.0)]
                if hits and abs(hits[0][1]) > hw + 0.3:
                    sign, why = (1 if hits[0][1] > 0 else -1), "neighbour"
                    break
        if sign is None:
            walk_dir, rdir = along[i][3], along[i][1]
            same = walk_dir[0] * rdir[0] + walk_dir[1] * rdir[1] > 0
            sign = (1 if default_side == "left" else -1) * (1 if same else -1)
            why = "default"
        target = sign * (hw + width / 2)
        for k in range(i, j + 1):
            _, rdir, lat, _ = along[k]
            nrm = (-rdir[1], rdir[0])  # left normal of the road direction
            shift = target - lat
            # a slip lane or the other half of a dual carriageway beside this one: step out past it as well
            for _ in range(3):
                q = (path[k][0] + nrm[0] * shift, path[k][1] + nrm[1] * shift)
                other = [(d, o) for d, _, _, o in road_near(q, roads, 0.0)
                         if o["id"] != r["id"] and d < o["width_m"] / 2 + 0.3]
                if not other:
                    break
                d, o = other[0]
                shift += sign * (o["width_m"] / 2 + 0.3 - d + width / 2)
            offsets[k] = (nrm[0] * shift, nrm[1] * shift)
        sides.append({"road": r.get("name") or r["id"], "s0": round(s0, 1), "s1": round(s1, 1),
                      "side": "left" if sign > 0 else "right", "of": "road direction", "offset_m": round(target, 2),
                      "sidewalk_width_m": width, "why": why})
    # A router leads from a door or an exit straight to the centreline of the road it then follows: the stretch of that
    # approach inside the carriageway, away from any crossing of it, goes to the sidewalk the run is on.
    in_run = [False] * n
    run_sign = {}
    for (i, j), sd in zip(runs, sides):
        for k in range(i, j + 1):
            in_run[k] = True
        run_sign.setdefault(along[i][0]["id"], 1 if sd["offset_m"] > 0 else -1)
    for i, p in enumerate(path):
        if in_run[i]:
            continue
        for d, lat, rdir, r in road_near(p, roads, 0.0):
            hw = r["width_m"] / 2
            if d >= hw or any(r["id"] in [x["id"] for x in c.get("roads", [{"id": c["road_id"]}])]
                              and c.get("s0", c["s"]) - 5 <= i * step <= c.get("s1", c["s"]) + 5 for c in cross):
                continue
            sign = run_sign.get(r["id"], 1 if lat >= 0 else -1)
            target = sign * (hw + default_width / 2)
            if abs(lat) < abs(target):
                nrm = (-rdir[1], rdir[0])
                offsets[i] = (nrm[0] * (target - lat), nrm[1] * (target - lat))
            break
    w = max(1, int(round(smooth_m / step / 2)))
    smooth = []
    for i in range(n):
        lo, hi = max(0, i - w), min(n, i + w + 1)
        sx = sum(o[0] for o in offsets[lo:hi]) / (hi - lo)
        sy = sum(o[1] for o in offsets[lo:hi]) / (hi - lo)
        smooth.append((sx, sy))
    # the ends stay where the router put them (an exit, a gate): ease the offset to its run value there
    line = [(p[0] + o[0], p[1] + o[1]) for p, o in zip(path, smooth)]
    return line, sides


def _avoid_pass(line, step, polys, clearance, max_shift, ramp_m):
    n = len(line)
    push = [(0.0, 0.0)] * n
    report = []
    for item in polys:
        poly, prefer = (item["poly"], item.get("prefer")) if isinstance(item, dict) else (item, None)
        cx = sum(p[0] for p in poly) / len(poly)
        cy = sum(p[1] for p in poly) / len(poly)
        need = []
        for i, p in enumerate(line):
            if polygon_distance(p, poly) >= clearance:
                continue
            j, k = min(n - 1, i + 1), max(0, i - 1)
            t = (line[j][0] - line[k][0], line[j][1] - line[k][1])
            ln = math.hypot(*t) or 1.0
            nrm = (-t[1] / ln, t[0] / ln)
            if prefer:  # the side the obstacle says to pass on (a shelter: behind it, away from the road)
                away = 1 if prefer[0] * nrm[0] + prefer[1] * nrm[1] >= 0 else -1
            else:
                away = 1 if (p[0] - cx) * nrm[0] + (p[1] - cy) * nrm[1] >= 0 else -1
            amt = 0.0  # step out 5 cm at a time until clear
            while amt < max_shift + 0.05 and polygon_distance((p[0] + away * nrm[0] * amt,
                                                               p[1] + away * nrm[1] * amt), poly) < clearance:
                amt += 0.05
            need.append((i, away * amt, nrm))
        if not need:
            continue
        peak = max(abs(a) for _, a, _ in need)
        report.append({"at_s": round(need[0][0] * step, 1), "shift_m": round(peak, 2)})
        r = max(1, int(round(ramp_m / step)))
        lo, hi = need[0][0], need[-1][0]
        sign = 1 if sum(a for _, a, _ in need) >= 0 else -1
        nrm = need[len(need) // 2][2]
        for i in range(max(0, lo - r), min(n, hi + r + 1)):
            if lo <= i <= hi:
                f = 1.0
            elif i < lo:
                f = 0.5 - 0.5 * math.cos(math.pi * (i - (lo - r)) / r)
            else:
                f = 0.5 - 0.5 * math.cos(math.pi * ((hi + r) - i) / r)
            amt = sign * min(peak, max_shift) * f
            q = (push[i][0] + nrm[0] * amt, push[i][1] + nrm[1] * amt)
            if math.hypot(*q) > math.hypot(*push[i]):  # shifts from neighbouring obstacles add, they do not cancel
                push[i] = q
    return [(p[0] + q[0], p[1] + q[1]) for p, q in zip(line, push)], report


def avoid(line, step, polys, clearance=0.6, max_shift=2.5, ramp_m=6.0, passes=8):
    """Push the line sideways away from obstacle footprints until it clears every one by `clearance` (each a polygon,
    or {"poly", "prefer": (x, y)} to pass it on the side that vector points to),
    easing each shift in and out over `ramp_m`; passes repeat until nothing is nearer (a shift round one obstacle can
    bring the line to the next). Returns (line, report): report has `shifts`, `passes`, `clear_m` (the nearest any
    point of the final line comes to an obstacle), `moved_m` (the largest displacement) and `ok` (clear and never
    moved more than max_shift)."""
    cur, shifts, k = list(line), [], 0
    for k in range(1, passes + 1):
        cur, rep = _avoid_pass(cur, step, polys, clearance, max_shift, ramp_m)
        shifts += rep
        if not rep:
            break
    shapes = [i["poly"] if isinstance(i, dict) else i for i in polys]
    clear = min((polygon_distance(p, poly) for poly in shapes for p in cur), default=float("inf"))
    moved = max((dist(a, b) for a, b in zip(line, cur)), default=0.0)
    return cur, {"shifts": shifts, "passes": k, "clear_m": round(clear, 2) if polys else None,
                 "moved_m": round(moved, 2), "ok": (not polys or clear >= clearance - 0.06) and moved <= max_shift + 0.05}


def on_road(line, step, roads, cross, margin=0.1, zone_extra=3.0):
    """Samples of the walk line on a carriageway outside a crossing zone: [(s, road name)]."""
    zones = [(c.get("s0", c["s"] - c["length_m"] / 2) - zone_extra, c.get("s1", c["s"] + c["length_m"] / 2) + zone_extra)
             for c in cross]
    bad = []
    for i, p in enumerate(line):
        s = i * step
        if any(a <= s <= b for a, b in zones):
            continue
        for d, _, _, r in road_near(p, roads, 0.0):
            if d < r["width_m"] / 2 - margin:
                bad.append((round(s, 1), r.get("name") or r["id"]))
                break
    return bad


# ------------------------------------------------------------------------------------------------ the camera
def camera_track(line, step, fps, frames=None, speed=1.3, lookahead=5.0, ease_in=1.0, ease_out=1.5,
                 stop_short=1.5, yaw_tau=0.35, eye=1.6, pitch_deg=-4.0, speed_range=(0.9, 1.7), spans=None):
    """Per frame [{"f", "s", "x", "y", "z", "yaw", "pitch", "speed", "span", "cut"}] (yaw: radians about +z, 0 looks
    along +y, like a Blender camera rotated (90 deg, 0, yaw)). `spans` [(s0, s1), ...] are the stretches the camera
    walks (default: all of it); between two spans the film cuts (`cut` is true on the first frame after one), so a long
    route becomes its checkpoints and an underpass is crossed in a cut. The walker eases in at the first span and out at
    the last; with `frames` (the narration clock) the cruise speed is what covers the spans in that time and must stay
    inside `speed_range` (else ValueError: change the narration, the spans or the route; never walk at a speed nobody
    walks)."""
    s_line = [i * step for i in range(len(line))]
    s_end = max(0.0, s_line[-1] - stop_short)
    spans = [(max(0.0, a), min(s_end, b)) for a, b in (spans or [(0.0, s_end)])]
    spans = [(a, b) for a, b in spans if b - a >= 1.0]
    if not spans:
        raise ValueError("no span of the walk is 1 m or longer")
    cum = [0.0]
    for a, b in spans:
        cum.append(cum[-1] + b - a)
    walked = cum[-1]
    eased = (ease_in + ease_out) / 2
    if frames:
        t_total = frames / fps
        cruise = walked / max(1e-6, t_total - eased)
        if not speed_range[0] <= cruise <= speed_range[1]:
            raise ValueError(f"{frames} frames at {fps} fps walk {walked:.0f} m at {cruise:.2f} m/s, outside "
                             f"{speed_range[0]}-{speed_range[1]} m/s: change the narration, the spans or the route")
    else:
        cruise = speed
        t_total = walked / speed + eased
        frames = int(round(t_total * fps))

    def u_of(t):
        if t <= ease_in:
            return cruise * t * t / (2 * ease_in)
        if t >= t_total - ease_out:
            r = max(0.0, t_total - t)
            return walked - cruise * r * r / (2 * ease_out)
        return cruise * (t - ease_in / 2)

    raw = []
    for f in range(frames):
        u = max(0.0, min(walked, u_of(f / fps)))
        k = min(len(spans) - 1, max(i for i in range(len(spans)) if cum[i] <= u + 1e-9))
        s = spans[k][0] + (u - cum[k])
        p = at(line, s_line, s)
        if s + lookahead <= s_line[-1]:
            q = at(line, s_line, s + lookahead)
        else:  # past the end: keep looking along the last stretch
            a, b = at(line, s_line, s_line[-1] - lookahead), line[-1]
            q = (p[0] + b[0] - a[0], p[1] + b[1] - a[1])
        raw.append((f, s, p, -math.atan2(q[0] - p[0], q[1] - p[1]), k))
    yaws = [r[3] for r in raw]
    for i in range(1, len(yaws)):  # unwrap
        while yaws[i] - yaws[i - 1] > math.pi:
            yaws[i] -= 2 * math.pi
        while yaws[i] - yaws[i - 1] < -math.pi:
            yaws[i] += 2 * math.pi
    a = 1 - math.exp(-1 / (fps * yaw_tau)) if yaw_tau > 0 else 1.0
    out = yaws[:]
    starts = [i for i in range(len(raw)) if i == 0 or raw[i][4] != raw[i - 1][4]] + [len(raw)]
    for lo, hi in zip(starts, starts[1:]):  # smooth each shot on its own: a cut is a cut
        fwd = yaws[lo:hi]
        for i in range(1, len(fwd)):
            fwd[i] = fwd[i - 1] + a * (yaws[lo + i] - fwd[i - 1])
        back = fwd[:]
        for i in range(len(back) - 2, -1, -1):
            back[i] = back[i + 1] + a * (fwd[i] - back[i + 1])
        out[lo:hi] = back
    return [{"f": f + 1, "s": round(s, 3), "x": p[0], "y": p[1], "z": eye, "yaw": y, "pitch": math.radians(pitch_deg),
             "speed": cruise, "span": k, "cut": f > 0 and k != raw[f - 1][4]}
            for (f, s, p, _, k), y in zip(raw, out)]


def walk_spans(route, mode="all", before=10.0, after=15.0, min_gap=8.0, grade_margin=2.0):
    """The stretches the camera walks. "all": the whole walk; "checkpoints": from `before` metres ahead of every
    checkpoint to `after` past it, joined where the gap is under `min_gap`. Either way an underpass or a footbridge
    (a crossing with a `grade`) is left out from margin before its start to margin after its end: the film cuts across
    it instead of walking over a carriageway the walker never sets foot on."""
    length = route["length_m"]
    if mode == "all":
        spans = [(0.0, length)]
    else:
        spans = []
        grades = [c for c in route["crossings"] if c.get("grade")]
        for c in sorted(route["checkpoints"], key=lambda c: c["s"]):
            g = next((x for x in grades if abs(x["s"] - c["s"]) < 6.0), None)
            if g:  # walk up to the underpass and away from its far end; the cut below removes the middle
                a = max(0.0, g.get("s0", g["s"]) - grade_margin - before)
                b = min(length, g.get("s1", g["s"]) + grade_margin + after)
            else:
                a, b = max(0.0, c["s"] - before), min(length, c["s"] + after)
            if spans and a - spans[-1][1] < min_gap:
                spans[-1] = (spans[-1][0], max(spans[-1][1], b))
            else:
                spans.append((a, b))
    for c in route["crossings"]:
        if not c.get("grade"):
            continue
        g0, g1 = c.get("s0", c["s"]) - grade_margin, c.get("s1", c["s"]) + grade_margin
        cut = []
        for a, b in spans:
            if b <= g0 or a >= g1:
                cut.append((a, b))
                continue
            if a < g0:
                cut.append((a, g0))
            if b > g1:
                cut.append((g1, b))
        spans = cut
    return [(round(a, 1), round(b, 1)) for a, b in spans if b - a >= 1.0]


TURN_KO = {"left": "왼쪽", "right": "오른쪽"}


def counter_pace(route):
    """(m/s, why) of the counter's minutes: kakaomap's walking pace (its duration over its distance) when the spec
    carries get_route's answer, so the start shows kakao's own minutes; else the spec's walking speed."""
    k = route.get("spec", {}).get("kakao") or {}
    if k.get("distance_m") and k.get("duration_s"):
        return k["distance_m"] / k["duration_s"], "kakaomap get_route walk pace"
    return route["walk_speed_m_s"], "spec walk_speed_m_s"


def _date_in(text):
    m = re.search(r"\d{4}-\d{2}-\d{2}", str(text or ""))
    return m.group(0) if m else None


def walk_claims(route):
    """The route's minutes and metres with their basis, for a script's `claims` (references/apartment-complex.md,
    "Minutes and metres carry their basis"; fields as tools/overlay.py claim_note draws them):
      walk_kakao   kakaomap get_route's walking time and distance (spec.kakao), as a voice line says it ("9분");
      walk_counter the counter's numbers: this route's measured walk at the pace counter_pace() gives."""
    spec = route.get("spec", {})
    a = spec.get("start", {}).get("name") or "출발"
    b = spec.get("end", {}).get("name") or "도착"
    today = time.strftime("%Y-%m-%d")
    out = {}
    k = spec.get("kakao") or {}
    if k.get("distance_m") and k.get("duration_s"):
        mins = int(round(k["duration_s"] / 60))
        out["walk_kakao"] = {"text": f"{mins}분", "mode": "도보", "from": a, "to": b,
                             "value": f"{k['distance_m']} m, {k['duration_s']}초",
                             "source": "카카오맵 길찾기(도보)", "date": _date_in(k.get("source")) or today}
    v, why = counter_pace(route)
    src = route.get("source", {})
    cache = src.get("cache")
    osrm_date = (time.strftime("%Y-%m-%d", time.localtime(os.path.getmtime(cache)))
                 if cache and os.path.exists(cache) else today)
    router = "OSRM 도보 경로(FOSSGIS)" if str(src.get("router", "")).startswith("osrm") else str(src.get("router") or "경로")
    pace = "카카오맵 도보 속도" if why.startswith("kakaomap") else "보행 속도"
    out["walk_counter"] = {"text": f"{route['length_m']:.0f} m", "mode": "도보", "from": a, "to": b,
                           "value": f"{route['length_m']:.0f} m, {route['length_m'] / v / 60:.1f}분 ({v:.2f} m/s)",
                           "source": f"{router} + {pace}", "date": osrm_date}
    return out


def overlay(track, route, nominal_speed=None):
    """What the 2D captions step needs per frame: distance and walking time left (at counter_pace(), the real walking
    pace, not the film's), the next turn ("왼쪽"/"오른쪽", as tools/overlay.py draws it) and the next checkpoint.
    Nothing of this is drawn in 3D."""
    v = nominal_speed or counter_pace(route)[0]
    total = route["length_m"]
    out = []
    for t in track:
        nxt = next((u for u in route["turns"] if u["s"] > t["s"]), None)
        cp = next((c for c in route["checkpoints"] if c["s"] >= t["s"] - 2), None)
        out.append({"f": t["f"], "s": round(t["s"], 1), "cut": bool(t.get("cut")),
                    "left_m": round(max(0.0, total - t["s"]), 0),
                    "left_min": round(max(0.0, total - t["s"]) / v / 60, 1),
                    "next_turn": None if nxt is None else {"direction": TURN_KO.get(nxt["direction"], nxt["direction"]),
                                                           "in_m": round(nxt["s"] - t["s"], 0)},
                    "checkpoint": None if cp is None else cp["id"]})
    return out


# ------------------------------------------------------------------------------------------------ the network, once each
def fetch(url, cache_dir, data=None, offline=False, refresh=False, counter=None):
    key = hashlib.sha1((url + "\n" + (data or "")).encode("utf-8")).hexdigest()[:16]
    host = urllib.parse.urlparse(url).netloc.split(".")[0]
    path = os.path.join(cache_dir, f"{host}_{key}.json")
    if os.path.exists(path) and not refresh:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh), path, False
    if offline:
        raise RuntimeError(f"offline and not cached: {url}")
    if counter is not None:
        counter[host] = counter.get(host, 0) + 1
        if counter[host] > 1:
            raise RuntimeError(f"a second request to {host} in one run")
    body = urllib.parse.urlencode({"data": data}).encode("utf-8") if data else None
    req = urllib.request.Request(url, data=body, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            raw = resp.read()
    except urllib.error.HTTPError as exc:
        # no automatic retry: a busy public server is not asked again by a loop
        raise RuntimeError(f"{host} answered HTTP {exc.code}; run again later or pick another instance "
                           f"(--overpass-url for Overpass): {exc.read()[:200]!r}") from None
    try:
        payload = json.loads(raw.decode("utf-8"))
    except ValueError:  # not UTF-8 or not JSON: some instances answer HTTP 200 with an error page
        raise RuntimeError(f"{urllib.parse.urlparse(url).netloc} answered a body that is not JSON; run again later "
                           f"or pick another instance (--overpass-url for Overpass): {raw[:200]!r}") from None
    os.makedirs(cache_dir, exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False)
    return payload, path, True


def overpass_query(south, west, north, east):
    b = f"({south:.6f},{west:.6f},{north:.6f},{east:.6f})"
    return (f"[out:json][timeout:90];("
            f"way[\"building\"]{b};way[\"highway\"]{b};"
            f"node[\"highway\"~\"^(crossing|traffic_signals|bus_stop|street_lamp)$\"]{b};"
            f"node[\"railway\"=\"subway_entrance\"]{b};node[\"entrance\"]{b};"
            f"node[\"barrier\"~\"^(gate|lift_gate|bollard)$\"]{b};node[\"natural\"=\"tree\"]{b};"
            f");out body geom;")


def parse_osm(payload, frame):
    buildings, roads, footways, nodes = [], [], [], []
    for el in payload.get("elements", []):
        tags = el.get("tags", {})
        if el["type"] == "node":
            x, y = frame.xy(el["lat"], el["lon"])
            nodes.append({"id": el["id"], "x": round(x, 3), "y": round(y, 3), "lat": el["lat"], "lon": el["lon"],
                          "tags": tags})
            continue
        if el["type"] != "way" or "geometry" not in el:
            continue
        line = [frame.xy(g["lat"], g["lon"]) for g in el["geometry"]]
        if "building" in tags:
            if len(line) > 3 and dist(line[0], line[-1]) < 0.01:
                line = line[:-1]
            if len(line) < 3:
                continue
            kind = tags.get("building", "yes")
            if tags.get("height"):
                try:
                    height, why = float(str(tags["height"]).split()[0]), "height tag"
                except ValueError:
                    height, why = None, ""
            else:
                height, why = None, ""
            levels = tags.get("building:levels")
            if height is None and levels:
                try:
                    height, why = float(levels) * LEVEL_M, "building:levels x 3 m"
                except ValueError:
                    pass
            if height is None:
                height, why = DEFAULT_LEVELS.get(kind, 4) * LEVEL_M, f"default for building={kind}"
            buildings.append({"id": el["id"], "kind": kind, "outline": [(round(x, 3), round(y, 3)) for x, y in line],
                              "height_m": round(height, 1), "height_from": why, "name": tags.get("name", "")})
        elif tags.get("highway") in CAR_ROADS:
            if tags.get("service") in ("parking_aisle", "drive-through"):
                continue
            hw = tags["highway"]
            width, why = None, ""
            if tags.get("width"):
                try:
                    width, why = float(str(tags["width"]).split()[0]), "width tag"
                except ValueError:
                    pass
            if width is None and tags.get("lanes"):
                try:
                    width, why = int(tags["lanes"]) * LANE_M, f"lanes x {LANE_M} m"
                except ValueError:
                    pass
            if width is None:
                width, why = CAR_ROADS[hw], f"default for highway={hw}"
                if tags.get("oneway") == "yes":   # one carriageway of a dual road: the default is both directions
                    width, why = max(LANE_M, width / 2), f"half the default for highway={hw} (oneway)"
            roads.append({"id": el["id"], "highway": hw, "name": tags.get("name", ""), "width_m": width,
                          "width_from": why, "lanes": tags.get("lanes"), "oneway": tags.get("oneway") == "yes",
                          "sidewalk": tags.get("sidewalk"), "bridge": tags.get("bridge"), "tunnel": tags.get("tunnel"),
                          "layer": tags.get("layer"), "line": [(round(x, 3), round(y, 3)) for x, y in line]})
        elif "highway" in tags:
            footways.append({"id": el["id"], "highway": tags["highway"], "footway": tags.get("footway"),
                             "bridge": tags.get("bridge"), "tunnel": tags.get("tunnel"), "layer": tags.get("layer"),
                             "line": [(round(x, 3), round(y, 3)) for x, y in line]})
    return buildings, roads, footways, nodes


# ------------------------------------------------------------------------------------------------ VWorld (buildings)
VWORLD_DATA = "https://api.vworld.kr/req/data"


class VWorldError(RuntimeError):
    """A VWorld failure whose message never carries the key, the domain or a request URL."""


def vworld_credentials(env_path=None):
    """(key, domain) from a dotenv file (`--vworld-env`, else BLUEPRINT_VWORLD_ENV) or the VWORLD_API_KEY /
    VWORLD_DOMAIN variables. The values are never printed, logged or written anywhere."""
    path = env_path or os.environ.get("BLUEPRINT_VWORLD_ENV")
    values = {}
    if path:
        with open(path, encoding="utf-8-sig") as fh:
            for line in fh:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    values[k.strip()] = v.strip().strip('"').strip("'")
    key = (values.get("VWORLD_API_KEY") or os.environ.get("VWORLD_API_KEY") or "").strip()
    domain = (values.get("VWORLD_DOMAIN") or os.environ.get("VWORLD_DOMAIN") or "").strip()
    if not key:
        raise VWorldError("no VWorld key: pass --vworld-env <dotenv file with VWORLD_API_KEY> or set VWORLD_API_KEY")
    return key, domain


def _scrub(text, secrets):
    """Text with every secret removed, also a cut-off piece of one (8+ characters): a truncated echo such as the
    first 120 bytes of an error page can hold the start of the key, which a whole-key replace misses."""
    text = text.decode("utf-8", "replace") if isinstance(text, bytes) else str(text)
    for s in secrets:
        if s:
            for form in (s, urllib.parse.quote(s, safe=""), urllib.parse.quote_plus(s)):
                text = text.replace(form, "<redacted>")
            if len(s) >= 8:
                text = re.sub(r"[A-Za-z0-9._~%+-]{8,}",
                              lambda m: "<redacted>" if m.group(0) in s or s[:8] in m.group(0) else m.group(0), text)
    return text


def vworld_get(params, creds, timeout=40):
    """One Data API call. Returns the parsed payload, or None for NOT_FOUND (nothing in the filter). Raises
    VWorldError with a message that names no key, domain or URL."""
    key, domain = creds
    query = dict(params, key=key, **({"domain": domain} if domain else {}))
    url = VWORLD_DATA + "?" + urllib.parse.urlencode(query)
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        raise VWorldError(f"VWorld HTTP {exc.code} (request URL withheld)") from None
    except Exception as exc:  # noqa: BLE001 - network errors can quote the URL: scrub before showing
        raise VWorldError("VWorld request failed: " + _scrub(type(exc).__name__ + ": " + str(exc), creds)) from None
    if key in raw or (domain and urllib.parse.quote(key) in raw):
        raise VWorldError("VWorld echoed the key in its answer: not kept")
    try:
        payload = json.loads(raw)
        resp = payload["response"]
    except (ValueError, KeyError, TypeError):
        raise VWorldError("VWorld answer is not the expected JSON") from None
    status = str(resp.get("status", ""))
    if status == "NOT_FOUND":
        return None
    if status != "OK":
        err = resp.get("error") if isinstance(resp.get("error"), dict) else {}
        code = str(err.get("code", status))
        code = code if re.fullmatch(r"[A-Za-z0-9_-]{1,64}", code) else "UNKNOWN"
        text = _scrub(str(err.get("text", ""))[:160], creds)
        raise VWorldError(f"VWorld status {status} {code}: {text}")
    return payload


def _count(group, field):
    value = (group or {}).get(field)
    if isinstance(value, str) and value.isdigit():
        value = int(value)
    if type(value) is not int:
        raise VWorldError(f"VWorld answer has no usable {field}: cannot tell whether it is complete")
    return value


def vworld_layer(layer, bbox, creds, cache_dir, offline=False, refresh=False, size=1000, max_pages=40, getter=None):
    """Every feature of a Data API layer inside bbox (west, south, east, north in WGS84), paged until complete.
    A page whose feature count differs from its `record.current`, or a total that does not add up, stops with an
    error (nothing is cached). The cache file holds the query without key or domain, the features and the page
    counts; `getter` replaces the network in tests."""
    w, s, e, n = bbox
    query = {"service": "data", "version": "2.0", "request": "GetFeature", "data": layer,
             "geomFilter": f"BOX({w:.7f},{s:.7f},{e:.7f},{n:.7f})", "format": "json", "crs": "EPSG:4326",
             "size": size, "geometry": "true", "attribute": "true"}
    tag = hashlib.sha1(json.dumps(query, sort_keys=True).encode("utf-8")).hexdigest()[:16]
    path = os.path.join(cache_dir, f"vworld_{layer}_{tag}.json")
    if os.path.exists(path) and not refresh:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh), path, False
    if offline:
        raise VWorldError(f"offline and not cached: VWorld {layer}")
    getter = getter or (lambda p: vworld_get(p, creds))
    features, pages, total = [], 0, 0
    for page in range(1, max_pages + 1):
        payload = getter(dict(query, page=page))
        if payload is None:
            break
        resp = payload["response"]
        got = ((resp.get("result") or {}).get("featureCollection") or {}).get("features") or []
        if len(got) != _count(resp.get("record"), "current"):
            raise VWorldError(f"VWorld {layer} page {page}: {len(got)} features, record.current says otherwise")
        total = _count(resp.get("record"), "total")
        features += got
        pages = _count(resp.get("page"), "total")
        if _count(resp.get("page"), "current") >= pages:
            break
        time.sleep(0.25)
    else:
        raise VWorldError(f"VWorld {layer}: more than {max_pages} pages; make the corridor smaller")
    if len(features) != total:
        raise VWorldError(f"VWorld {layer}: {len(features)} of {total} features came back: partial, not cached")
    data = {"layer": layer, "query": query, "pages": pages, "record_total": total, "features": features,
            "api_key_embedded": False, "fetched_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    text = json.dumps(data, ensure_ascii=False)
    if creds and creds[0] and creds[0] in text:
        raise VWorldError("the key would have been cached: refused")
    os.makedirs(cache_dir, exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)
    return data, path, True


# GIS건물통합정보 is the one VWorld building layer used. Licences as VWorld's download pages state them (2026-12-06):
# GIS건물통합정보 (dsId 18) "CC BY"; 도로명주소 건물 (LT_C_SPBD, dsId 30056) "CC BY-NC-ND" - a film made from
# extruded footprints is a derivative, so that layer is not fetched.
VWORLD_BUILDINGS = "LT_C_BLDGINFO"
VWORLD_ATTRIBUTION = ("Buildings: 국토교통부 GIS건물통합정보 via VWorld (vworld.kr), CC BY - "
                      "https://www.vworld.kr/dtmk/dtmk_ntads_s002.do?dsId=18")
# 건축물대장 main-use codes (주용도코드, first two digits) -> the use the scene dresses for
USE_GROUPS = {"01": "house", "02": "apartment", "03": "shop", "04": "shop", "07": "shop", "14": "office",
              "15": "shop", "16": "shop", "17": "industrial", "18": "industrial", "20": "industrial"}
# storey heights (m): ground floor, upper floors
STOREY_M = {"house": (3.0, 3.0), "apartment": (3.0, 3.0), "shop": (4.2, 3.3), "office": (4.2, 3.3),
            "industrial": (4.5, 4.0), "public": (4.2, 3.6), "other": (3.3, 3.3),
            "station": (7.0, 7.0)}   # a station hall: glazed concourse to the eaves, then the roof vault (facade.py)


def _num(value):
    try:
        v = float(str(value).strip())
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def storey_height(use, floors, height=None):
    """(height_m, how, ground_floor_m, floor_m). A recorded height is kept when it fits the floor count (2.4-6 m a
    floor); otherwise floors x the use's storey heights."""
    g, f = STOREY_M.get(use, STOREY_M["other"])
    if floors and height and 2.4 * floors <= height <= 6.0 * floors + 6.0:
        return round(height, 1), "VWorld height", g, f
    if floors:
        return round(g + f * (floors - 1), 1), f"{floors} floors: {g} m ground + {f} m upper ({use})", g, f
    return None, "", g, f


def parse_vworld_buildings(features, frame):
    """GIS건물통합정보 features -> building records in the local frame. Each polygon of a MultiPolygon is a block (its
    outer ring; courtyards are not cut). Floors come from grnd_flr, use from the main-use code."""
    out = []
    for i, f in enumerate(features):
        p = f.get("properties") or {}
        g = f.get("geometry") or {}
        polys = g.get("coordinates") or []
        if g.get("type") == "Polygon":
            polys = [polys]
        code = str(p.get("mnnm_cde") or p.get("main_prpos_code") or p.get("prpos_code") or p.get("usability") or "")
        code = code.strip()
        floors = int(_num(p.get("grnd_flr")) or 0)
        use = USE_GROUPS.get(code[:2], "public" if code[:2].isdigit() else "other")
        if use == "other" and (floors >= 10 or re.fullmatch(r"\d+동", str(p.get("dong_nm") or "").strip())):
            use = "apartment"   # no use code, but a block number (101동) or 10+ floors: an apartment block
        if use == "other" and "근린생활시설" in f"{p.get('dong_nm') or ''} {p.get('bld_nm') or ''}":
            use = "shop"        # no use code, but named 근린생활시설-1 (neighbourhood shops): the complex's shop row
        if re.search(r"역사$|역$|역 ?[0-9]*번? ?출입구$", str(p.get("bld_nm") or "").strip()):
            use = "station"     # 경기광주역사 on the test route: built as a station hall, not as a shop row
        height, why, g_m, f_m = storey_height(use, floors, _num(p.get("height")))
        for j, poly in enumerate(polys):
            if not poly or len(poly[0]) < 4:
                continue
            ring = [frame.xy(lat, lon) for lon, lat in (c[:2] for c in poly[0])]
            if dist(ring[0], ring[-1]) < 0.01:
                ring = ring[:-1]
            out.append({"id": f"vw{i}" + (f".{j}" if len(polys) > 1 else ""), "source": "vworld",
                        "kind": use, "use_code": code, "use_name": p.get("dong_nm") or "",
                        "floors": floors or None, "basement": int(_num(p.get("ugrnd_flr")) or 0),
                        "outline": [(round(x, 3), round(y, 3)) for x, y in ring],
                        "height_m": height, "height_from": why, "ground_floor_m": g_m, "floor_m": f_m,
                        "name": p.get("bld_nm") or ""})
    return out


def centroid(poly):
    return (sum(p[0] for p in poly) / len(poly), sum(p[1] for p in poly) / len(poly))


def merge_buildings(vworld, osm):
    """VWorld footprints first; an OSM footprint is dropped when the two overlap (either centroid inside the other).
    VWorld footprints with no floor count borrow the OSM height when an OSM one overlaps, else one storey."""
    out, dropped = [], 0
    for v in vworld:
        vc = centroid(v["outline"])
        hit = [o for o in osm if point_in_polygon(vc, o["outline"]) or point_in_polygon(centroid(o["outline"]), v["outline"])]
        if v["height_m"] is None:
            if hit:
                v["height_m"], v["height_from"] = hit[0]["height_m"], "OSM: " + hit[0]["height_from"]
            elif abs(area_of(v["outline"])) >= 200:
                # no floor count on a large footprint: on the test route the complex's shop row by the gate (660 m2);
                # sheds and annexes are small
                v["height_m"], v["floors"] = 7.5, 2
                v["height_from"] = "no floor count, 200 m2 or more: two storeys of shops (an estimate)"
                v["ground_floor_m"], v["floor_m"] = STOREY_M["shop"]
                v["kind"] = "shop" if v["kind"] == "other" else v["kind"]
            else:
                v["height_m"], v["height_from"] = 3.3, "no floor count: one storey (sheds and annexes have none)"
        out.append(v)
    for o in osm:
        oc = centroid(o["outline"])
        if any(point_in_polygon(oc, v["outline"]) or point_in_polygon(centroid(v["outline"]), o["outline"])
               for v in vworld):
            dropped += 1
            continue
        g, f = STOREY_M["other"]
        out.append(dict(o, source="osm", floors=None, ground_floor_m=g, floor_m=f))
    return out, dropped


def osrm_coords(spec):
    pts = [spec["start"]] + list(spec.get("via", [])) + [spec["end"]]
    return ";".join(f"{p['lon']:.7f},{p['lat']:.7f}" for p in pts)


def router_path(spec, cache, offline, refresh, counter):
    """[(lat, lon)], description of where it came from."""
    if spec.get("router", "osrm") == "osrm":
        url = OSRM_URL.format(coords=osrm_coords(spec))
        try:
            data, path, fresh = fetch(url, cache, offline=offline, refresh=refresh, counter=counter)
            if data.get("code") == "Ok" and data.get("routes"):
                r = data["routes"][0]
                pts = [(c[1], c[0]) for c in r["geometry"]["coordinates"]]
                steps = [{"name": st.get("name", ""), "distance_m": st.get("distance"),
                          "maneuver": st["maneuver"].get("type"), "modifier": st["maneuver"].get("modifier")}
                         for leg in r["legs"] for st in leg["steps"]]
                return pts, {"router": "osrm-foot (FOSSGIS)", "url": url, "cache": path, "fetched": fresh,
                             "distance_m": r.get("distance"), "duration_s": r.get("duration"), "steps": steps}
            reason = f"OSRM answered {data.get('code')}"
        except Exception as exc:  # noqa: BLE001 - any network or format failure falls back to waypoints
            reason = f"OSRM failed: {exc}"
        if not spec.get("waypoints"):
            raise RuntimeError(reason + " and the spec has no manual waypoints")
        print("WARN", reason, "- using manual waypoints", file=sys.stderr)
    if not spec.get("waypoints"):
        raise RuntimeError("router manual needs waypoints")
    pts = [(spec["start"]["lat"], spec["start"]["lon"])] + [tuple(w) for w in spec["waypoints"]] + \
          [(spec["end"]["lat"], spec["end"]["lon"])]
    return pts, {"router": "manual waypoints"}


# ------------------------------------------------------------------------------------------------ checkpoints
def links(lat, lon, name=""):
    """Links checked in the T3 browser on 2026-12-06. kakao_roadview opens the nearest panorama and redirects to
    `https://map.kakao.com/?panoid=<id>&pan=<compass deg>&...&map_attribute=ROADVIEW...`: change `pan` to the
    checkpoint's heading_deg to look along the walk. naver_map opens the map at the point; Naver has no coordinate link
    to a panorama, so the panorama is opened from the map (street view button), or by its id:
    `https://map.naver.com/p?c=<lon>,<lat>,19,0,0,0,dh&p=<pano id>,<pan deg>,<tilt>,<fov>,Float`
    (references/route-guide.md says how the id was found)."""
    return {"kakao_roadview": f"https://map.kakao.com/link/roadview/{lat:.7f},{lon:.7f}",
            "kakao_map": f"https://map.kakao.com/link/map/{urllib.parse.quote(name or 'point')},{lat:.7f},{lon:.7f}",
            "naver_map": f"https://map.naver.com/p?c={lon:.7f},{lat:.7f},19,0,0,0,dh"}


def make_checkpoints(route_pts, step, frame, spec, turn_list, cross, nodes):
    s_list = [i * step for i in range(len(route_pts))]
    length = s_list[-1]
    raw = [{"s": 0.0, "kind": [spec["start"].get("kind", "start")], "name": spec["start"].get("name", "")}]
    for t in turn_list:
        raw.append({"s": t["s"], "kind": ["turn"], "turn": t["direction"], "name": ""})
    for c in cross:
        raw.append({"s": c["s"], "kind": [c.get("grade") or "crossing"], "name": c["road"]})
    for v in spec.get("via", []):
        vx, vy = frame.xy(v["lat"], v["lon"])
        s = min(range(len(route_pts)), key=lambda i: dist(route_pts[i], (vx, vy))) * step
        raw.append({"s": s, "kind": ["via"], "name": v.get("name", "")})
    for n in nodes:
        if n["tags"].get("highway") == "bus_stop" or n["tags"].get("public_transport") == "platform":
            i = min(range(len(route_pts)), key=lambda k: dist(route_pts[k], (n["x"], n["y"])))
            if dist(route_pts[i], (n["x"], n["y"])) < 15:
                raw.append({"s": i * step, "kind": ["bus_stop"], "name": n["tags"].get("name", "")})
    raw.append({"s": length, "kind": [spec["end"].get("kind", "destination")], "name": spec["end"].get("name", "")})
    raw.sort(key=lambda r: r["s"])
    merged = []
    for r in raw:
        if merged and r["s"] - merged[-1]["s"] < 6.0:
            m = merged[-1]
            m["kind"] += [k for k in r["kind"] if k not in m["kind"]]
            m["name"] = m["name"] or r["name"]
            if "turn" in r:
                m["turn"] = r["turn"]
            continue
        merged.append(dict(r))
    out = []
    for i, m in enumerate(merged):
        p = at(route_pts, s_list, m["s"])
        a = at(route_pts, s_list, max(0.0, m["s"] - 3))
        b = at(route_pts, s_list, min(length, m["s"] + 3))
        lat, lon = frame.ll(*p)
        hint = {}
        for n in nodes:
            d = dist(p, (n["x"], n["y"]))
            tags = n["tags"]
            if tags.get("railway") == "subway_entrance" and d < 40:
                hint.setdefault("subway_entrances", []).append({"ref": tags.get("ref"), "name": tags.get("name"),
                                                                "description": tags.get("description"),
                                                                "distance_m": round(d, 1)})
            elif tags.get("barrier") in ("gate", "lift_gate") and d < 40:
                hint.setdefault("gates", []).append({"barrier": tags["barrier"], "distance_m": round(d, 1)})
            elif tags.get("highway") == "bus_stop" and d < 20:
                hint.setdefault("bus_stops", []).append({"name": tags.get("name"), "shelter": tags.get("shelter"),
                                                         "distance_m": round(d, 1)})
            elif ("crossing" in tags or tags.get("highway") == "crossing") and d < 15:
                hint.setdefault("crossings", []).append({"crossing": tags.get("crossing"), "distance_m": round(d, 1)})
        c = next((c for c in cross if abs(c["s"] - m["s"]) < 6.0), None)
        if c:
            hint["crossing_road"] = {"name": c["road"], "highway": c["highway"], "width_m": c["width_m"],
                                     "signals": c["signals"], "length_m": c["length_m"], "grade": c.get("grade"),
                                     "roads": [x["name"] or x["highway"] for x in c.get("roads", [])]}
        out.append({"id": f"cp{i:02d}", "kind": m["kind"], "name": m["name"], "s": round(m["s"], 1),
                    "x": round(p[0], 3), "y": round(p[1], 3), "lat": round(lat, 7), "lon": round(lon, 7),
                    "heading_deg": round(heading(a, b), 1), "turn": m.get("turn"),
                    "links": links(lat, lon, m["name"]), "osm_hint": hint,
                    "observed": dict(OBSERVED), "confidence": None})
    return out


def carry_observations(old, new, radius=4.0):
    """Keep what the agent filled in when the plan is made again: same kind within radius metres."""
    kept = 0
    for c in new:
        best = None
        for o in old:
            if set(o["kind"]) & set(c["kind"]) and dist((o["x"], o["y"]), (c["x"], c["y"])) <= radius:
                if best is None or dist((o["x"], o["y"]), (c["x"], c["y"])) < dist((best["x"], best["y"]), (c["x"], c["y"])):
                    best = o
        if best and (best["observed"].get("looked") or best["observed"].get("kit")):
            c["observed"] = {**dict(OBSERVED), **best["observed"]}
            c["confidence"] = best.get("confidence")
            kept += 1
    return kept


# ------------------------------------------------------------------------------------------------ plan
def build(spec, route_ll, source, osm_payload, frame=None, vworld_features=None):
    frame = frame or Frame(spec["start"]["lat"], spec["start"]["lon"])
    step = float(spec.get("step_m", 1.0))
    raw = [frame.xy(lat, lon) for lat, lon in route_ll]
    # a router snaps the ends to its nearest way: the walk starts at the exit and ends at the gate the spec names
    for key, idx in (("start", 0), ("end", -1)):
        p = frame.xy(spec[key]["lat"], spec[key]["lon"])
        gap = dist(p, raw[idx])
        source[f"{key}_snap_m"] = round(gap, 1)
        if gap > 1.0:
            raw.insert(0 if idx == 0 else len(raw), p)
    simple = simplify(raw, float(spec.get("simplify_m", 0.3)))
    path = resample(simple, step)
    buildings, roads, footways, nodes = parse_osm(osm_payload, frame) if osm_payload else ([], [], [], [])
    corridor = float(spec.get("corridor_m", 60))
    probe = path[::max(1, int(5 / step))] + [path[-1]]

    def near(points, reach):
        return any(min(dist(p, q) for q in probe) < reach for p in points[:: max(1, len(points) // 12)]) or \
            any(polygon_distance(q, points) < reach for q in probe[:: max(1, len(probe) // 40)])

    buildings = [b for b in buildings if near(b["outline"], corridor)]
    vw = [b for b in parse_vworld_buildings(vworld_features or [], frame) if near(b["outline"], corridor)]
    merged, dropped = merge_buildings(vw, buildings)
    # a footprint the walk goes through is not a building the walker enters: on the test route it was a 143 x 132 m
    # VWorld block (1 floor above ground, 2 below, no areas) over a cleared lot that street view (2025-11) and the
    # aerial show behind white construction hoarding, with the mapped footway along it. It becomes a site: the scene
    # fences it off the walk instead of building it.
    walked = [b for b in merged if sum(point_in_polygon(q, b["outline"]) for q in path[::2]) >= 3]
    merged = [b for b in merged if b not in walked]
    sites = [{"id": b["id"], "kind": "construction site", "outline": b["outline"], "source": b.get("source", "osm"),
              "floors": b.get("floors"), "basement": b.get("basement")} for b in walked]
    source["buildings_walked_through"] = [{k: v for k, v in s.items() if k != "outline"} for s in sites]
    if vworld_features is not None:
        source.setdefault("vworld", {}).update(buildings=len(vw), osm_replaced=dropped,
                                              with_floors=sum(1 for b in vw if b["floors"]))
    roads = [r for r in roads if min(seg_point(q, a, b)[0] for q in probe for a, b in zip(r["line"], r["line"][1:]))
             < corridor + 40]
    turn_list = turns(path, step, float(spec.get("turn_deg", 35)))
    cross = attach_crossing_nodes(crossings(path, step, roads, footways), nodes)
    cps = make_checkpoints(path, step, frame, spec, turn_list, cross, nodes)
    length = cumulative(simple)[-1]  # sample i sits at i * step along this line; the chords between samples are shorter
    speed = float(spec.get("walk_speed_m_s", 1.3))
    route = {"version": 1, "name": spec.get("name", "route"), "spec": spec,
             "origin": {"lat": frame.lat0, "lon": frame.lon0},
             "projection": "WGS84 tangent plane (ENU) at the start; x east, y north, metres; flat (no heights)",
             "source": source, "step_m": step, "walk_speed_m_s": speed,
             "length_m": round(length, 1), "duration_s": round(length / speed, 1),
             "path": [(round(x, 3), round(y, 3)) for x, y in path], "turns": turn_list, "crossings": cross,
             "checkpoints": cps, "buildings": merged, "sites": sites,
             "osm": {"buildings": buildings, "roads": roads, "footways": footways,
                     "trees": [n for n in nodes if n["tags"].get("natural") == "tree"],
                     "nodes": [n for n in nodes if n["tags"].get("natural") != "tree"],
                     "attribution": OSM_ATTRIBUTION},
             "attribution": [OSM_ATTRIBUTION] + ([VWORLD_ATTRIBUTION] if vw else []) +
                            ([OSRM_ATTRIBUTION] if source.get("router", "").startswith("osrm") else [])}
    refresh_walk(route)
    kakao = spec.get("kakao")
    if kakao and kakao.get("distance_m"):
        diff = (length - kakao["distance_m"]) / kakao["distance_m"]
        route["kakao_check"] = {"kakao_m": kakao["distance_m"], "ours_m": round(length, 1),
                                "difference": round(diff, 3), "ok": abs(diff) <= 0.2}
    route["claims"] = walk_claims(route)
    return route


def refresh_walk(route):
    """The walk line again from the path, roads, crossings and the checkpoints' observations (run after filling)."""
    spec = route["spec"]
    line, sides = walk_line(route["path"], route["step_m"], route["osm"]["roads"], route["crossings"],
                            route["checkpoints"], spec.get("side", "right"), float(spec.get("sidewalk_width_m", 3.0)))
    route["walk"] = [(round(x, 3), round(y, 3)) for x, y in line]
    route["walk_sides"] = sides
    route["on_road"] = on_road(line, route["step_m"], route["osm"]["roads"], route["crossings"])
    return route


def plan(spec_path, job, offline=False, refresh=False, overpass_url=None, vworld_env=None):
    with open(spec_path, encoding="utf-8") as fh:
        spec = json.load(fh)
    job = os.path.abspath(job)
    cache = os.path.join(job, "cache")
    os.makedirs(cache, exist_ok=True)
    counter = {}
    route_ll, source = router_path(spec, cache, offline, refresh, counter)
    frame = Frame(spec["start"]["lat"], spec["start"]["lon"])
    corridor = float(spec.get("corridor_m", 60))
    lats, lons = [p[0] for p in route_ll], [p[1] for p in route_ll]
    dlat = corridor / 111000.0
    dlon = corridor / (111000.0 * math.cos(math.radians(frame.lat0)))
    q = overpass_query(min(lats) - dlat, min(lons) - dlon, max(lats) + dlat, max(lons) + dlon)
    endpoint = overpass_url or spec.get("overpass_url") or OVERPASS_URL
    osm, osm_path, osm_fresh = fetch(endpoint, cache, data=q, offline=offline, refresh=refresh, counter=counter)
    source["overpass"] = {"url": endpoint, "cache": osm_path, "fetched": osm_fresh, "elements": len(osm.get("elements", []))}
    features = None
    if spec.get("vworld", True):
        # the key is read here only when the answer is not cached yet; an explicit --vworld-env that fails stops
        bbox = (min(lons) - dlon, min(lats) - dlat, max(lons) + dlon, max(lats) + dlat)
        try:
            try:
                creds = vworld_credentials(vworld_env)
            except VWorldError:
                if vworld_env:
                    raise
                creds = None
            getter = None if creds else (lambda p: (_ for _ in ()).throw(VWorldError(
                "no VWorld key: pass --vworld-env <dotenv with VWORLD_API_KEY> or set BLUEPRINT_VWORLD_ENV")))
            data, vw_path, vw_fresh = vworld_layer(VWORLD_BUILDINGS, bbox, creds, cache, offline=offline,
                                                   refresh=refresh, getter=getter)
            features = data["features"]
            source["vworld"] = {"layer": VWORLD_BUILDINGS, "cache": vw_path, "fetched": vw_fresh,
                                "features": len(features), "pages": data["pages"], "licence": "CC BY",
                                "licence_source": "https://www.vworld.kr/dtmk/dtmk_ntads_s002.do?dsId=18"}
        except VWorldError as exc:
            if vworld_env or spec.get("vworld") is True:
                raise
            print(f"WARN VWorld buildings skipped ({exc}); OSM buildings only", file=sys.stderr)
            source["vworld"] = {"skipped": str(exc)}
    route = build(spec, route_ll, source, osm, frame, features)
    out = os.path.join(job, "route.json")
    if os.path.exists(out):
        with open(out, encoding="utf-8") as fh:
            old = json.load(fh)
        kept = carry_observations(old["checkpoints"], route["checkpoints"])
        if kept:
            refresh_walk(route)
        print(f"kept the observations of {kept} checkpoint(s) from the previous route.json")
    save(route, out)
    summary(route, counter)
    return route


CONTEXT_STOREY_M = 3.0


def context(route, cache, radius_m=300.0, vworld_env=None, offline=False, refresh=False):
    """The skyline beyond the corridor: GIS건물통합정보 (VWorld LT_C_BLDGINFO, CC BY) in a box `radius_m` round the walk,
    one cached paged request with the same key handling as plan(). Every footprint that overlaps a building the
    corridor already has, or that stands within the corridor, is skipped. Massing only: floors x 3 m (no floor
    count: VWorld's recorded height, else two storeys). Writes route["context"]."""
    frame = Frame(route["origin"]["lat"], route["origin"]["lon"])
    xs, ys = [p[0] for p in route["walk"]], [p[1] for p in route["walk"]]
    lat0, lon0 = frame.ll(min(xs) - radius_m, min(ys) - radius_m)
    lat1, lon1 = frame.ll(max(xs) + radius_m, max(ys) + radius_m)
    try:
        creds = vworld_credentials(vworld_env)
    except VWorldError:
        if vworld_env:
            raise
        creds = None
    getter = None if creds else (lambda p: (_ for _ in ()).throw(VWorldError(
        "no VWorld key and no cached answer: pass --vworld-env <dotenv with VWORLD_API_KEY>")))
    data, path, fresh = vworld_layer(VWORLD_BUILDINGS, (lon0, lat0, lon1, lat1), creds, cache, offline=offline,
                                     refresh=refresh, getter=getter)
    near = float(route["spec"].get("corridor_m", 60))
    have = [[tuple(p) for p in b["outline"]] for b in route["buildings"]]
    walk = [tuple(p) for p in route["walk"][::3]]
    out, skipped = [], {"corridor": 0, "overlap": 0, "far": 0}
    for b in parse_vworld_buildings(data["features"], frame):
        ring = [tuple(p) for p in b["outline"]]
        c = centroid(ring)
        dmin = min(dist(c, w) for w in walk)
        if dmin > radius_m * 1.05:
            skipped["far"] += 1
            continue
        if any(point_in_polygon(c, h) or point_in_polygon(centroid(h), ring) for h in have):
            skipped["overlap"] += 1
            continue
        if dmin < near:
            skipped["corridor"] += 1
            continue
        floors = b.get("floors")
        if floors:
            h, why = floors * CONTEXT_STOREY_M, f"{floors} floors x {CONTEXT_STOREY_M} m"
        else:
            h, why = ((b["height_m"], b["height_from"]) if (b["height_m"] or 0) > 3.4
                      else (6.0, "no floor count: two storeys"))
        out.append(dict(b, id="ctx" + b["id"][2:], height_m=round(h, 1), height_from=why))
    route["context"] = {"radius_m": radius_m, "buildings": out, "skipped": skipped,
                        "source": {"layer": VWORLD_BUILDINGS, "cache": path, "fetched": fresh,
                                   "features": len(data["features"]), "pages": data["pages"], "licence": "CC BY"}}
    if VWORLD_ATTRIBUTION not in route.get("attribution", []):
        route.setdefault("attribution", []).append(VWORLD_ATTRIBUTION)
    return route["context"]


def building_sources(route):
    out = {}
    for b in route.get("buildings", route["osm"]["buildings"]):
        k = b.get("source", "osm")
        out[k] = out.get(k, 0) + 1
    return out


def save(route, path):
    tmp = path + ".partial"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(route, fh, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def summary(route, counter=None):
    print(f"route {route['name']}: {route['length_m']} m, {route['duration_s'] / 60:.1f} min at "
          f"{route['walk_speed_m_s']} m/s, {len(route['turns'])} turns, {len(route['crossings'])} crossings, "
          f"{len(route['checkpoints'])} checkpoints, {len(route.get('buildings', route['osm']['buildings']))} buildings "
          f"({', '.join(f'{k} {v}' for k, v in building_sources(route).items())}), "
          f"{len(route['osm']['roads'])} roads; requests this run: {counter or {}}")
    if route.get("kakao_check"):
        k = route["kakao_check"]
        print(f"kakao walk {k['kakao_m']} m vs {k['ours_m']} m ({k['difference']:+.0%})" + ("" if k["ok"] else "  WARN"))
    print(f"walk line on a carriageway outside crossings: {len(route['on_road'])} samples")
    for c in route["checkpoints"]:
        print(f"  {c['id']} {'+'.join(c['kind']):<22} s={c['s']:>6} {c['links']['kakao_roadview']}")


def plot(route, out, scale=2.0, margin=30):
    """A working plan picture (Pillow): buildings, carriageways at their width, footways (tunnels purple, bridges
    blue), the router's path (black), the walk line (red), crossings (orange) and checkpoints (blue, numbered). For the
    agent's own checks: it carries checkpoint numbers and is never cut into a film."""
    from PIL import Image, ImageDraw

    x0 = min(p[0] for p in route["path"]) - margin
    x1 = max(p[0] for p in route["path"]) + margin
    y0 = min(p[1] for p in route["path"]) - margin
    y1 = max(p[1] for p in route["path"]) + margin
    w, h = int((x1 - x0) * scale), int((y1 - y0) * scale)
    img = Image.new("RGB", (w, h), (246, 245, 240))
    d = ImageDraw.Draw(img)

    def px(p):
        return ((p[0] - x0) * scale, (y1 - p[1]) * scale)

    for b in route.get("buildings", route["osm"]["buildings"]):
        fill = (205, 200, 192) if b.get("source") == "vworld" else (215, 205, 225)
        d.polygon([px(p) for p in b["outline"]], fill=fill, outline=(150, 145, 140))
    for r in route["osm"]["roads"]:
        grade = r.get("bridge") or r.get("tunnel")
        d.line([px(p) for p in r["line"]], fill=(170, 170, 178) if not grade else (200, 200, 230),
               width=max(1, int(r["width_m"] * scale)))
    for f in route["osm"]["footways"]:
        col = (140, 60, 170) if f.get("tunnel") else (60, 110, 200) if f.get("bridge") else (80, 150, 80)
        d.line([px(p) for p in f["line"]], fill=col, width=max(1, int(scale)))
    d.line([px(p) for p in route["path"]], fill=(0, 0, 0), width=1)
    d.line([px(p) for p in route["walk"]], fill=(220, 40, 40), width=max(2, int(scale)))
    for c in route["crossings"]:
        x, y = px((c["x"], c["y"]))
        d.ellipse((x - 6, y - 6, x + 6, y + 6), outline=(240, 140, 0), width=3)
    for i, c in enumerate(route["checkpoints"]):
        x, y = px((c["x"], c["y"]))
        d.ellipse((x - 4, y - 4, x + 4, y + 4), fill=(30, 80, 220))
        d.text((x + 6, y - 6), str(i), fill=(30, 80, 220))
    img.save(out)
    return out


def compare(route_path, stills_dir, out_dir, height=360):
    """One picture per checkpoint: the scene's still (left) beside the first street-view screenshot named in
    observed.screenshot (right, a path relative to route.json's folder), both scaled to `height`. Working sheets for
    the job folder only: the screenshots are the map services' imagery, never shown in a film or a repository."""
    from PIL import Image

    with open(route_path, encoding="utf-8") as fh:
        route = json.load(fh)
    base = os.path.dirname(os.path.abspath(route_path))
    os.makedirs(out_dir, exist_ok=True)
    made = []
    for c in route["checkpoints"]:
        still = os.path.join(stills_dir, f"{c['id']}.png")
        shot = (c["observed"].get("screenshot") or "").split(";")[0].strip()
        if not os.path.exists(still) or not shot:
            continue
        ref = shot if os.path.isabs(shot) else os.path.join(base, shot)
        if not os.path.exists(ref):
            continue
        a, b = Image.open(still).convert("RGB"), Image.open(ref).convert("RGB")
        a = a.resize((round(a.width * height / a.height), height))
        b = b.resize((round(b.width * height / b.height), height))
        sheet = Image.new("RGB", (a.width + b.width + 8, height), (255, 255, 255))
        sheet.paste(a, (0, 0))
        sheet.paste(b, (a.width + 8, 0))
        path = os.path.join(out_dir, f"compare_{c['id']}.png")
        sheet.save(path)
        made.append(path)
    return made


# Kakao road-view screenshot furniture (1067 x 667 capture): title and date, close button, inset map, zoom buttons
KAKAO_UI = [(0.0, 0.0, 0.16, 0.09), (0.93, 0.0, 1.0, 0.09), (0.0, 0.68, 0.31, 1.0), (0.94, 0.74, 1.0, 1.0)]


def median_luma(img, mask_boxes=()):
    """Median display luminance 0..1 (Rec. 709 weights on the stored sRGB values), leaving out boxes given as
    fractions of the image (the road view's overlays)."""
    w, h = img.size
    px = img.convert("RGB").load()
    vals = []
    for y in range(0, h, 2):
        for x in range(0, w, 2):
            if any(x0 * w <= x < x1 * w and y0 * h <= y < y1 * h for x0, y0, x1, y1 in mask_boxes):
                continue
            r, g, b = px[x, y]
            vals.append((0.2126 * r + 0.7152 * g + 0.0722 * b) / 255)
    vals.sort()
    return vals[len(vals) // 2] if vals else 0.0


def compare_views(views_path, stills_dir, out_dir, height=360):
    """For each view of a --views list that names its road-view capture (`ref`, relative to the list's folder): the
    capture (left) beside the scene's still from the same spot and heading (right), one contact sheet of all of them,
    and the median luminance of both (the capture without Kakao's overlays) with their ratio. Working sheets for the
    job only: the captures are Kakao's imagery."""
    from PIL import Image, ImageDraw

    with open(views_path, encoding="utf-8") as fh:
        views = json.load(fh)
    base = os.path.dirname(os.path.abspath(views_path))
    os.makedirs(out_dir, exist_ok=True)
    pairs, rows = [], []
    for v in views:
        still = os.path.join(stills_dir, f"{v['id']}.png")
        ref = v.get("ref") and os.path.join(base, v["ref"])
        if not (ref and os.path.exists(ref) and os.path.exists(still)):
            continue
        a, b = Image.open(ref).convert("RGB"), Image.open(still).convert("RGB")
        la, lb = median_luma(a, KAKAO_UI), median_luma(b)
        rows.append({"id": v["id"], "road_view": round(la, 3), "scene": round(lb, 3), "ratio": round(lb / la, 2) if la else None})
        a = a.resize((round(a.width * height / a.height), height))
        b = b.resize((round(b.width * height / b.height), height))
        sheet = Image.new("RGB", (a.width + b.width + 8, height + 22), (255, 255, 255))
        sheet.paste(a, (0, 22))
        sheet.paste(b, (a.width + 8, 22))
        ImageDraw.Draw(sheet).text((4, 4), f"{v['id']}  road view | scene   median luma {la:.2f} | {lb:.2f}",
                                   fill=(0, 0, 0))
        path = os.path.join(out_dir, f"compare_{v['id']}.png")
        sheet.save(path)
        pairs.append(sheet)
    if pairs:
        cols = 2
        w = max(p.width for p in pairs) // 2
        h = max(p.height for p in pairs) // 2
        contact = Image.new("RGB", (w * cols, h * ((len(pairs) + cols - 1) // cols)), (255, 255, 255))
        for i, p in enumerate(pairs):
            contact.paste(p.resize((w, h)), ((i % cols) * w, (i // cols) * h))
        contact.save(os.path.join(out_dir, "contact_sheet.png"))
    with open(os.path.join(out_dir, "luma.json"), "w", encoding="utf-8") as fh:
        json.dump(rows, fh, indent=1)
    return rows


def check(route_path):
    with open(route_path, encoding="utf-8") as fh:
        route = json.load(fh)
    missing = 0
    for c in route["checkpoints"]:
        o = c["observed"]
        kit = o.get("kit")
        kits = kit if isinstance(kit, list) else ([kit] if kit else [])
        bad = [k for k in kits if k not in KITS]
        problems = []
        if not o.get("looked"):
            problems.append("not looked at")
        if not kits:
            problems.append("no kit (name one, or \"none\")")
        if bad:
            problems.append(f"unknown kit {bad}")
        if c.get("confidence") is None:
            problems.append("no confidence")
        missing += bool(problems)
        print(f"{c['id']} {'+'.join(c['kind']):<22} s={c['s']:>6} kit={kits or '-'} "
              + ("OK" if not problems else "; ".join(problems)))
    print(f"{missing} checkpoint(s) unfilled")
    return 0 if missing == 0 else 1


# ------------------------------------------------------------------------------------------------ selftest
def _fixture(frame):
    """A synthetic OSM answer in Overpass's own format: an east-west road (secondary, 15 m), a north-south road
    (tertiary, no tags -> 12 m) the walker crosses, a signalled crossing node, two buildings, a bus stop, a subway
    entrance with ref 2, and a gate."""
    def ll(x, y):
        lat, lon = frame.ll(x, y)
        return {"lat": lat, "lon": lon}

    def way(i, tags, pts):
        return {"type": "way", "id": i, "tags": tags, "geometry": [ll(*p) for p in pts]}

    def node(i, tags, x, y):
        return {"type": "node", "id": i, "tags": tags, **ll(x, y)}

    return {"elements": [
        way(1, {"highway": "secondary", "name": "Main road", "lanes": "4"}, [(-100, 0), (300, 0)]),
        way(2, {"highway": "tertiary", "name": "Side road"}, [(60, -100), (60, 200)]),
        way(3, {"building": "retail", "building:levels": "3"}, [(5, 12), (40, 12), (40, 30), (5, 30), (5, 12)]),
        way(4, {"building": "apartments"}, [(80, 40), (110, 40), (110, 70), (80, 70), (80, 40)]),
        node(10, {"highway": "crossing", "crossing": "traffic_signals"}, 60, 9.5),
        node(11, {"highway": "bus_stop", "name": "Stop"}, 100, 10),
        node(12, {"railway": "subway_entrance", "ref": "2"}, 0, 12),
        node(13, {"barrier": "lift_gate"}, 150, 92),
        node(14, {"natural": "tree"}, 30, 10),
    ]}


def selftest():
    import tempfile

    # projection: round trip and distances against the ellipsoid
    fr = Frame(37.3993, 127.2530)
    for x, y in ((0, 0), (500, -300), (-2500, 2500), (4000, 100)):
        lat, lon = fr.ll(x, y)
        bx, by = fr.xy(lat, lon)
        assert dist((x, y), (bx, by)) < 1e-3, (x, y, bx, by)
    # 1 arc-minute of latitude near 37.4 N is 1849.2 m on WGS84 (meridional radius of curvature)
    la = math.radians(37.4)
    m = A_WGS * (1 - E2) / (1 - E2 * math.sin(la) ** 2) ** 1.5
    a, b = fr.xy(37.4, 127.253), fr.xy(37.4 + 1 / 60, 127.253)
    assert abs(dist(a, b) - m * math.radians(1 / 60)) < 0.05, dist(a, b)

    # geometry
    line = [(0, 0), (10, 0.05), (20, 0), (20, 10)]
    assert simplify(line, 0.3) == [(0, 0), (20, 0), (20, 10)]
    rs = resample([(0, 0), (20, 0), (20, 10)], 1.0)
    assert len(rs) == 31 and dist(rs[-1], (20, 10)) < 1e-9
    t = turns(rs, 1.0, 35)
    assert len(t) == 1 and abs(t[0]["s"] - 20) <= 2 and t[0]["direction"] == "left", t

    # a route: up from the exit at (0, 10) to the road, east along the north side of Main road's centreline, across
    # Side road, north to the gate
    spec = {"name": "selftest", "start": {"lat": 0, "lon": 0, "name": "exit 2", "kind": "subway_exit"},
            "end": {"lat": 0, "lon": 0, "name": "gate", "kind": "gate"}, "walk_speed_m_s": 1.3,
            "side": "right", "sidewalk_width_m": 3.0, "corridor_m": 60,
            "kakao": {"distance_m": 250}}
    route_xy = [(0, 10), (0, 0.2), (150, 0.2), (150, 90)]
    route_ll = [fr.ll(*p) for p in route_xy]
    spec["start"].update(lat=route_ll[0][0], lon=route_ll[0][1])
    spec["end"].update(lat=route_ll[-1][0], lon=route_ll[-1][1])
    osm = _fixture(fr)
    r = build(spec, route_ll, {"router": "manual waypoints"}, osm, fr)
    assert abs(r["length_m"] - 249.6) < 0.05, r["length_m"]
    assert r["kakao_check"]["ok"]
    assert [round(u["s"]) for u in r["turns"]] == [10, 160] and [u["direction"] for u in r["turns"]] == ["left", "left"]
    assert len(r["crossings"]) == 1 and abs(r["crossings"][0]["s"] - 70) < 1 and r["crossings"][0]["signals"] is True
    assert r["crossings"][0]["width_m"] == 12.0  # tertiary default
    road = next(x for x in r["osm"]["roads"] if x["id"] == 1)
    assert road["width_m"] == 13.0 and road["width_from"].startswith("lanes")
    one = parse_osm({"elements": [{"type": "way", "id": 903, "tags": {"highway": "primary", "oneway": "yes"},
                                   "geometry": [dict(zip(("lat", "lon"), fr.ll(x, 0))) for x in (0, 50)]}]}, fr)[1]
    assert one[0]["width_m"] == CAR_ROADS["primary"] / 2, one   # one carriageway of a dual primary
    sq = [[fr.ll(x, y)[1], fr.ll(x, y)[0]] for x, y in ((0, 0), (10, 0), (10, 8), (0, 8), (0, 0))]
    shop = parse_vworld_buildings([{"properties": {"dong_nm": "근린생활시설-1", "usability": "", "grnd_flr": "1"},
                                    "geometry": {"type": "Polygon", "coordinates": [sq]}}], fr)
    assert shop[0]["kind"] == "shop", shop   # no use code, named a neighbourhood shop row
    # the walk runs on the north sidewalk of Main road (the walker came from the north): 6.5 + 1.5 = 8 m off centre
    mid = r["walk"][100]
    assert abs(mid[1] - 8.0) < 0.05, mid
    assert r["walk_sides"][0]["why"] == "neighbour"
    assert r["on_road"] == [], r["on_road"][:5]
    kinds = [c["kind"] for c in r["checkpoints"]]
    assert kinds[0] == ["subway_exit"] and kinds[-1] == ["gate"] and ["crossing"] in kinds and \
        any("bus_stop" in k for k in kinds), kinds
    start = r["checkpoints"][0]
    assert start["osm_hint"]["subway_entrances"][0]["ref"] == "2"
    assert start["links"]["kakao_roadview"].startswith("https://map.kakao.com/link/roadview/37.")
    assert r["checkpoints"][-1]["osm_hint"]["gates"][0]["barrier"] == "lift_gate"
    assert len(r["osm"]["buildings"]) == 2 and r["osm"]["buildings"][1]["height_m"] == 45.0
    assert all(isinstance(c["observed"], dict) and c["observed"]["kit"] is None for c in r["checkpoints"])

    # an observation flips the side: a checkpoint in the run says "left" of the walking direction (north)
    r2 = json.loads(json.dumps(r))
    cp = next(c for c in r2["checkpoints"] if "bus_stop" in c["kind"])
    cp["observed"].update(side="right", sidewalk_width_m=4.0, looked=True, kit="bus_shelter")
    refresh_walk(r2)
    assert abs(r2["walk"][100][1] + 8.5) < 0.05, r2["walk"][100]  # south side: 6.5 + 2.0
    assert r2["walk_sides"][0]["why"] == "checkpoint"
    # carried over on a new plan
    r3 = build(spec, route_ll, {"router": "manual waypoints"}, osm, fr)
    assert carry_observations(r2["checkpoints"], r3["checkpoints"]) == 1

    # a dual carriageway and its slip lane are one crossing; a footway tunnel under a road makes it an underpass;
    # a road in a tunnel is not crossed at all; a shallow diagonal (40 degrees) is still a crossing
    path = resample([(0, -30), (0, 60)], 1.0)
    dual = [{"id": 21, "name": "Big", "highway": "primary", "width_m": 10.0, "line": [(-50, 0), (50, 0)]},
            {"id": 22, "name": "Big", "highway": "primary", "width_m": 10.0, "line": [(-50, 12), (50, 12)]},
            {"id": 23, "name": "", "highway": "primary_link", "width_m": 6.0, "line": [(-50, 20), (50, 21)]},
            {"id": 24, "name": "Sunk", "highway": "primary", "width_m": 10.0, "tunnel": "yes", "line": [(-50, 40), (50, 40)]}]
    xs = crossings(path, 1.0, dual)
    assert len(xs) == 1 and len(xs[0]["roads"]) == 3 and xs[0]["s0"] <= 26 and xs[0]["s1"] >= 53 and xs[0]["grade"] is None, xs
    tunnel = [{"id": 31, "highway": "footway", "tunnel": "yes", "layer": "-1", "line": [(0, -8), (0, 20)]}]
    assert crossings(path, 1.0, dual[:2], tunnel)[0]["grade"] == "underpass"
    diag = resample([(0, 0), (40 * math.cos(math.radians(40)), 40 * math.sin(math.radians(40)))], 1.0)
    assert len(crossings(diag, 1.0, [{"id": 41, "name": "", "highway": "tertiary", "width_m": 3.25,
                                       "line": [(-10, 10), (60, 10)]}])) == 1

    # a band round a right-angle bend keeps its half width on both legs
    lft, rgt = ribbon([(0, 0), (10, 0), (10, 10)], 2.0)
    assert dist(lft[1], (8, 2)) < 1e-9 and dist(rgt[1], (12, -2)) < 1e-9 and dist(lft[0], (0, 2)) < 1e-9

    # an obstacle on the line is passed with clearance; a too-wide one is reported
    walk = [(float(i), 0.0) for i in range(60)]
    shelter = [(28, -0.5), (34, -0.5), (34, 1.2), (28, 1.2)]
    pole = [(36.1, 1.6), (36.3, 1.6), (36.3, 1.8), (36.1, 1.8)]   # right where the shift round the shelter lands
    moved, rep = avoid(walk, 1.0, [shelter, pole], clearance=0.6, max_shift=2.5)
    assert rep["ok"] and rep["passes"] >= 2 and rep["clear_m"] >= 0.54, rep
    # told to pass a shelter on its far side, the line goes round that side even though it starts nearer the other
    moved, rep = avoid(walk, 1.0, [{"poly": [(28, -0.2), (34, -0.2), (34, 1.5), (28, 1.5)], "prefer": (0, 1)}])
    assert rep["ok"] and moved[31][1] > 2.0, moved[31]
    wide = [(28, -3), (34, -3), (34, 3), (28, 3)]
    _, rep = avoid(walk, 1.0, [wide], clearance=0.6, max_shift=2.5)
    assert not rep["ok"]

    # camera: frames from the clock, speed range, smooth yaw, eye height
    line = resample([(0, 0), (0, 40), (40, 40)], 1.0)
    tr = camera_track(line, 1.0, 24)
    assert abs(tr[0]["s"]) < 1e-9 and abs(tr[-1]["s"] - (80 - 1.5)) < 0.05 and tr[0]["z"] == 1.6
    assert abs(tr[len(tr) // 2]["speed"] - 1.3) < 1e-9
    steps = [abs(b["yaw"] - a["yaw"]) for a, b in zip(tr, tr[1:])]
    assert max(steps) < math.radians(4), math.degrees(max(steps))
    assert abs(tr[-1]["yaw"] + math.pi / 2) < 0.05  # looking east (+x) at the end
    tr2 = camera_track(line, 1.0, 24, frames=1500)
    assert len(tr2) == 1500 and 1.2 < tr2[0]["speed"] < 1.4
    try:
        camera_track(line, 1.0, 24, frames=600)
        raise AssertionError("a 4 m/s walk was accepted")
    except ValueError:
        pass
    # spans: two stretches walked, a cut between them, each shot smoothed on its own
    tr3 = camera_track(line, 1.0, 24, spans=[(0, 20), (50, 70)])
    cuts = [t for t in tr3 if t["cut"]]
    assert len(cuts) == 1 and abs(cuts[0]["s"] - 50) < 0.2 and max(t["s"] for t in tr3) <= 70.01
    steps3 = [abs(b["yaw"] - a["yaw"]) for a, b in zip(tr3, tr3[1:]) if not b["cut"]]
    assert max(steps3) < math.radians(4)
    fake = {"length_m": 300.0, "checkpoints": [{"s": 0}, {"s": 40}, {"s": 50}, {"s": 200}, {"s": 300}],
            "crossings": [{"s": 205, "s0": 198, "s1": 212, "grade": "underpass"}]}
    assert walk_spans(fake, "checkpoints") == [(0.0, 15.0), (30.0, 65.0), (186.0, 196.0), (214.0, 229.0), (290.0, 300.0)], \
        walk_spans(fake, "checkpoints")
    assert walk_spans(fake, "all") == [(0.0, 196.0), (214.0, 300.0)]
    ov = overlay(tr, {"walk_speed_m_s": 1.3, "length_m": 80, "turns": [{"s": 40, "direction": "right"}],
                      "checkpoints": [{"id": "cp00", "s": 0}, {"id": "cp01", "s": 40}]})
    assert ov[0]["next_turn"] == {"direction": "오른쪽", "in_m": 40} and ov[0]["left_m"] == 80
    # the counter keeps kakao's pace: 567 m in 541 s says 9 minutes at the start of a 549 m walk, as kakao does
    kr = {"walk_speed_m_s": 1.3, "length_m": 549.2, "turns": [], "checkpoints": [], "source": {"router": "osrm-foot"},
          "spec": {"start": {"name": "2번 출구"}, "end": {"name": "정문"},
                   "kakao": {"distance_m": 567, "duration_s": 541, "source": "kakaomap get_route mode=walk, 2026-12-06"}}}
    assert math.ceil(overlay([{"f": 1, "s": 0.0}], kr)[0]["left_min"]) == 9
    cl = walk_claims(kr)
    assert cl["walk_kakao"]["text"] == "9분" and cl["walk_kakao"]["date"] == "2026-12-06"
    assert all(str(c[f]).strip() for c in cl.values() for f in ("text", "mode", "from", "to", "value", "source", "date"))

    # the network: offline without a cache refuses, a cached answer is reused, a second request in one run refuses
    with tempfile.TemporaryDirectory() as tmp:
        try:
            fetch("https://example.invalid/x", tmp, offline=True)
            raise AssertionError("offline fetch went through")
        except RuntimeError:
            pass
        url = "https://routing.example.org/route"
        key = hashlib.sha1((url + "\n").encode("utf-8")).hexdigest()[:16]
        with open(os.path.join(tmp, f"routing_{key}.json"), "w", encoding="utf-8") as fh:
            json.dump({"code": "Ok"}, fh)
        data, _, fresh = fetch(url, tmp, offline=True)
        assert data == {"code": "Ok"} and not fresh
        counter = {"overpass-api": 1}
        try:
            fetch("https://overpass-api.de/api/interpreter", tmp, data="q", counter=counter)
            raise AssertionError("second request allowed")
        except RuntimeError as exc:
            assert "second request" in str(exc)
        # a whole plan from cached OSRM + Overpass answers, offline, then check() on it
        osrm = {"code": "Ok", "routes": [{"distance": 250, "duration": 190, "geometry": {
            "coordinates": [[lon, lat] for lat, lon in route_ll]}, "legs": [{"steps": [
                {"name": "Main road", "distance": 250, "maneuver": {"type": "depart"}}]}]}]}
        spec_path = os.path.join(tmp, "spec.json")
        spec_o = dict(spec, router="osrm")
        with open(spec_path, "w", encoding="utf-8") as fh:
            json.dump(spec_o, fh)
        cache = os.path.join(tmp, "job", "cache")
        os.makedirs(cache)
        u = OSRM_URL.format(coords=osrm_coords(spec_o))
        with open(os.path.join(cache, f"routing_{hashlib.sha1((u + chr(10)).encode()).hexdigest()[:16]}.json"),
                  "w", encoding="utf-8") as fh:
            json.dump(osrm, fh)
        lats, lons = [p[0] for p in route_ll], [p[1] for p in route_ll]
        dlat, dlon = 60 / 111000.0, 60 / (111000.0 * math.cos(math.radians(fr.lat0)))
        q = overpass_query(min(lats) - dlat, min(lons) - dlon, max(lats) + dlat, max(lons) + dlon)
        with open(os.path.join(cache, f"overpass-api_{hashlib.sha1((OVERPASS_URL + chr(10) + q).encode()).hexdigest()[:16]}.json"),
                  "w", encoding="utf-8") as fh:
            json.dump(osm, fh)
        r4 = plan(spec_path, os.path.join(tmp, "job"), offline=True)
        assert r4["source"]["router"].startswith("osrm") and len(r4["checkpoints"]) == len(r["checkpoints"])
        assert check(os.path.join(tmp, "job", "route.json")) == 1
    _selftest_vworld(fr, spec, route_ll, osm)
    print("route selftest ok")


# Recorded GIS건물통합정보 features (LT_C_BLDGINFO, 경기 광주 역동, fetched 2026-12-06; 국토교통부 via VWorld, CC BY),
# properties cut to the ones read here. No key: the request carried it, the answer never does.
VWORLD_FIXTURE = [
    {"type": "Feature", "geometry": {"type": "MultiPolygon", "coordinates": [[[
        [127.2544502, 37.4020203], [127.2543998, 37.4019934], [127.2542602, 37.4021918], [127.2543629, 37.4022379],
        [127.2544925, 37.4020511], [127.2544415, 37.4020297], [127.2544502, 37.4020203]]]]},
     "properties": {"bld_nm": "우덕센스빌", "dong_nm": "마동", "usability": "02000", "grnd_flr": "4", "ugrnd_flr": "0",
                    "height": "15.7"}},
    {"type": "Feature", "geometry": {"type": "MultiPolygon", "coordinates": [[[
        [127.254107, 37.3994508], [127.2541988, 37.3993744], [127.2541461, 37.3993347], [127.2540939, 37.3993748],
        [127.2540759, 37.3993695], [127.254043, 37.3993959], [127.254107, 37.3994508]]]]},
     "properties": {"bld_nm": "", "dong_nm": "", "usability": "01000", "grnd_flr": "2", "ugrnd_flr": "1",
                    "height": "6.4"}},
    {"type": "Feature", "geometry": {"type": "MultiPolygon", "coordinates": [[[
        [127.2537776, 37.4001247], [127.2537049, 37.4000007], [127.2536365, 37.4000331], [127.2537083, 37.4001505],
        [127.2537776, 37.4001247]]]]},
     "properties": {"bld_nm": "", "dong_nm": "", "usability": "04000", "grnd_flr": "1", "ugrnd_flr": "0",
                    "height": "0"}},
    {"type": "Feature", "geometry": {"type": "MultiPolygon", "coordinates": [[[
        [127.2536179, 37.4037554], [127.2540109, 37.4038647], [127.2540921, 37.4036789], [127.253887, 37.4036219],
        [127.2538553, 37.4036945], [127.2536591, 37.4036399], [127.2536179, 37.4037554]]]]},
     "properties": {"bld_nm": "", "dong_nm": "", "usability": "", "grnd_flr": "0", "ugrnd_flr": "1", "height": "0"}},
]


def _vworld_page(features, page, pages, total):
    return {"response": {"status": "OK", "record": {"total": str(total), "current": str(len(features))},
                         "page": {"total": str(pages), "current": str(page), "size": "2"},
                         "result": {"featureCollection": {"type": "FeatureCollection", "features": features}}}}


def _selftest_vworld(fr, spec, route_ll, osm):
    import tempfile

    fake = ("FAKEKEY0-1234-5678-9ABC-DEF012345678", "example.org")
    # a cut-off echo of the key is scrubbed as well as the whole key
    assert "FAKEKEY0" not in _scrub(b"<APIKey>FAKEKEY0-1234-5678-9A</APIKey>", fake)
    assert "example.org" not in _scrub("https://api.vworld.kr/req/data?key=FAKEKEY0-1234-5678-9ABC-DEF012345678"
                                       "&domain=example.org", fake)
    pages = [_vworld_page(VWORLD_FIXTURE[:2], 1, 2, 4), _vworld_page(VWORLD_FIXTURE[2:], 2, 2, 4)]
    calls = []

    def getter(params):
        calls.append(params["page"])
        assert "key" not in params and "domain" not in params  # the getter adds them; the cached query has neither
        return pages[params["page"] - 1]

    bbox = (127.25, 37.39, 127.26, 37.41)
    with tempfile.TemporaryDirectory() as tmp:
        data, path, fresh = vworld_layer(VWORLD_BUILDINGS, bbox, fake, tmp, getter=getter)
        assert fresh and calls == [1, 2] and len(data["features"]) == 4 and data["pages"] == 2
        text = open(path, encoding="utf-8").read()
        assert fake[0] not in text and fake[1] not in text and '"key"' not in text
        data2, _, fresh2 = vworld_layer(VWORLD_BUILDINGS, bbox, None, tmp, offline=True)
        assert not fresh2 and data2["features"] == data["features"] and calls == [1, 2]
        # a total that does not add up, or a page holding fewer features than it says, is refused and not cached
        short = [_vworld_page(VWORLD_FIXTURE[:2], 1, 2, 5), _vworld_page(VWORLD_FIXTURE[2:], 2, 2, 5)]
        for bad in (short, [dict(pages[0], response=dict(pages[0]["response"], record={"total": "4", "current": "3"}))]):
            try:
                vworld_layer(VWORLD_BUILDINGS, (1, 2, 3, 4), fake, tmp, getter=lambda p, b=bad: b[p["page"] - 1])
                raise AssertionError("partial VWorld answer accepted")
            except VWorldError:
                pass
        assert len([f for f in os.listdir(tmp) if f.startswith("vworld_")]) == 1
    # floors, heights and uses
    vf = Frame(37.4, 127.254)
    bs = parse_vworld_buildings(VWORLD_FIXTURE, vf)
    apt, house, shop, shed = bs
    assert apt["kind"] == "apartment" and apt["floors"] == 4 and apt["height_m"] == 15.7 and apt["height_from"] == "VWorld height"
    assert house["kind"] == "house" and house["height_m"] == 6.4
    assert shop["kind"] == "shop" and shop["height_m"] == 4.2 and shop["ground_floor_m"] == 4.2
    assert shed["floors"] is None and shed["height_m"] is None and len(apt["outline"]) == 6
    assert abs(area_of(apt["outline"])) > 40
    # merge: an OSM footprint on the apartment goes, one elsewhere stays; the shed gets one storey
    cx, cy = centroid(apt["outline"])
    osm_b = [{"id": 1, "kind": "yes", "outline": [(cx - 3, cy - 3), (cx + 3, cy - 3), (cx + 3, cy + 3), (cx - 3, cy + 3)],
              "height_m": 12.0, "height_from": "default"},
             {"id": 2, "kind": "yes", "outline": [(500, 500), (510, 500), (510, 510), (500, 510)], "height_m": 9.0,
              "height_from": "default"}]
    merged, dropped = merge_buildings(bs, osm_b)
    assert dropped == 1 and [b["source"] for b in merged].count("osm") == 1
    # the fourth recorded footprint has no floor count and 250 m2 or so: two storeys of shops; a small one: a storey
    assert abs(area_of(shed["outline"])) >= 200 and merged[3]["height_m"] == 7.5 and merged[3]["floors"] == 2
    small = dict(shed, outline=[(0, 0), (6, 0), (6, 5), (0, 5)], height_m=None, floors=None)
    assert merge_buildings([small], [])[0][0]["height_m"] == 3.3
    # build(): a VWorld block over the walk (a station drawn over its plaza) is dropped and reported
    def ring(x0, y0, x1, y1):
        return [[[list(fr.ll(x, y))[::-1] for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0))]]]
    over = {"type": "Feature", "geometry": {"type": "MultiPolygon", "coordinates": ring(40, -20, 100, 20)},
            "properties": {"usability": "", "grnd_flr": "1", "ugrnd_flr": "2", "height": "0"}}
    beside = {"type": "Feature", "geometry": {"type": "MultiPolygon", "coordinates": ring(20, 12, 45, 28)},
              "properties": {"usability": "03000", "grnd_flr": "3", "height": "0"}}
    src = {"router": "manual waypoints"}
    r = build(spec, route_ll, src, osm, fr, [over, beside])
    assert [w["id"] for w in src["buildings_walked_through"]] == ["vw0"], src["buildings_walked_through"]
    kinds = {b["source"] for b in r["buildings"]}
    assert kinds == {"vworld", "osm"} and src["vworld"]["osm_replaced"] == 1, (kinds, src)
    shop3 = next(b for b in r["buildings"] if b["id"] == "vw1")
    assert shop3["height_m"] == round(4.2 + 2 * 3.3, 1) and VWORLD_ATTRIBUTION in r["attribution"]


def area_of(poly):
    return sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(poly, poly[1:] + poly[:1])) / 2.0


def terrain_cmd(route_path, sheets_dir):
    """job/terrain/ground.json from the sheet folders under `sheets_dir`, and route["terrain"] pointing at it."""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))   # python -I leaves the tools folder out
    import terrain as T
    with open(route_path, encoding="utf-8") as fh:
        route = json.load(fh)
    folders = sorted(os.path.join(sheets_dir, d) for d in os.listdir(sheets_dir)
                     if os.path.exists(os.path.join(sheets_dir, d, T.CONTOURS + ".shp")))
    if not folders:
        raise SystemExit(f"no sheet folder with {T.CONTOURS}.shp under {sheets_dir}")
    frame = Frame(route["origin"]["lat"], route["origin"]["lon"])
    t0 = time.time()
    ground, rep = T.build(route, folders, frame.ll)
    out = os.path.join(sheets_dir, "ground.json")
    with open(out, "w", encoding="utf-8") as fh:
        json.dump(ground, fh, ensure_ascii=False, separators=(",", ":"))
    route["terrain"] = {"file": os.path.relpath(out, os.path.dirname(route_path)).replace(os.sep, "/"),
                        "z_ref_m": ground["z_ref_m"], "sheets": ground["source"]["sheets"],
                        "report": {k: rep[k] for k in ("min_m", "max_m", "climb_m", "descent_m", "steepest_10m_pct",
                                                        "steepest_at_s", "route_points_without_height")}}
    save(route, route_path)
    print("TERRAIN " + json.dumps({"file": out, "seconds": round(time.time() - t0, 1), "z_ref_m": ground["z_ref_m"],
                                   "source": {k: ground["source"][k] for k in ("sheets", "contours", "spots",
                                                                               "fit_residual_m")}, **rep},
                                  ensure_ascii=False))
    return 0 if rep["route_points_without_height"] == 0 else 1


def main():
    if sys.argv[1:] in (["--selftest"], ["selftest"]):
        selftest()
        return 0
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("plan")
    p.add_argument("spec")
    p.add_argument("--job", required=True)
    p.add_argument("--offline", action="store_true")
    p.add_argument("--refresh", action="store_true")
    p.add_argument("--overpass-url", help="another public Overpass instance when overpass-api.de is at capacity")
    p.add_argument("--vworld-env", help="dotenv file holding VWORLD_API_KEY (and VWORLD_DOMAIN); read, never printed. "
                                        "Default: BLUEPRINT_VWORLD_ENV, then the VWORLD_API_KEY variable")
    c = sub.add_parser("check")
    c.add_argument("route")
    w = sub.add_parser("walk", help="recompute the walk line after filling observations")
    w.add_argument("route")
    cm = sub.add_parser("compare", help="each checkpoint's still beside its street-view screenshot (Pillow)")
    cm.add_argument("route")
    cm.add_argument("--stills", required=True)
    cm.add_argument("--out", required=True)
    vw = sub.add_parser("views", help="road view | scene sheets for a --views list, contact sheet, median luminance")
    vw.add_argument("views")
    vw.add_argument("--stills", required=True)
    vw.add_argument("--out", required=True)
    cx = sub.add_parser("context", help="massing-only skyline from VWorld round the walk (one cached request)")
    cx.add_argument("route")
    cx.add_argument("--radius", type=float, default=300.0)
    cx.add_argument("--vworld-env", help="dotenv file holding VWORLD_API_KEY; read, never printed")
    cx.add_argument("--offline", action="store_true")
    tr = sub.add_parser("terrain", help="ground heights from NGII 1:5000 contour sheets (tools/terrain.py)")
    tr.add_argument("route")
    tr.add_argument("--sheets", required=True, help="folder holding one sub-folder per sheet (N3L_F0010000.shp ...)")
    pl = sub.add_parser("plot", help="a working plan picture of route.json (Pillow)")
    pl.add_argument("route")
    pl.add_argument("--out", required=True)
    pl.add_argument("--scale", type=float, default=2.0)
    a = ap.parse_args()
    if a.cmd == "plan":
        plan(a.spec, a.job, a.offline, a.refresh, a.overpass_url, a.vworld_env)
        return 0
    if a.cmd == "check":
        return check(a.route)
    if a.cmd == "compare":
        for path in compare(a.route, os.path.abspath(a.stills), os.path.abspath(a.out)):
            print(path)
        return 0
    if a.cmd == "plot":
        with open(a.route, encoding="utf-8") as fh:
            print(plot(json.load(fh), os.path.abspath(a.out), a.scale))
        return 0
    if a.cmd == "views":
        for r in compare_views(a.views, os.path.abspath(a.stills), os.path.abspath(a.out)):
            print(f"  {r['id']}: road view {r['road_view']:.3f}  scene {r['scene']:.3f}  ratio {r['ratio']}")
        return 0
    if a.cmd == "context":
        path = os.path.abspath(a.route)
        with open(path, encoding="utf-8") as fh:
            route = json.load(fh)
        cache = os.path.join(os.path.dirname(path), "cache")
        ctx = context(route, cache, a.radius, a.vworld_env, a.offline)
        save(route, path)
        hs = sorted(b["height_m"] for b in ctx["buildings"])
        print(f"context: {len(ctx['buildings'])} buildings within {a.radius:.0f} m (VWorld {ctx['source']['features']} "
              f"features, {ctx['source']['pages']} page(s), cached {not ctx['source']['fetched']}); skipped "
              f"{ctx['skipped']}; heights {hs[0] if hs else 0}-{hs[-1] if hs else 0} m, "
              f"{sum(h >= 30 for h in hs)} of 10+ storeys")
        return 0
    if a.cmd == "terrain":
        return terrain_cmd(os.path.abspath(a.route), os.path.abspath(a.sheets))
    if a.cmd == "walk":
        with open(a.route, encoding="utf-8") as fh:
            route = json.load(fh)
        refresh_walk(route)
        route["claims"] = walk_claims(route)
        save(route, os.path.abspath(a.route))
        summary(route)
        return 0
    return 2


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except AttributeError:
            pass
    sys.exit(main())
