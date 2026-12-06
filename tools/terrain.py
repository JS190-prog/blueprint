"""Ground heights for a route film from NGII 수치지형도 Ver2.0 (1:5000 SHP sheets the user downloaded by hand).

Plain Python 3.8+ (stdlib only, no Blender): reads the sheets' contours (N3L_F0010000, 등고수치) and spot heights
(N3P_F0020000, 수치), maps them from the sheets' Transverse Mercator (the .prj, EPSG:5186 for these) into the route's
east/north metres, and fills a grid by harmonic interpolation: every contour sample and spot height fixes its cell, the
cells between take the average of their neighbours (solved coarse to fine). A harmonic surface has no maximum or minimum
away from the data, so no height is invented beyond what a contour or a spot says; there are no terraces (each cell is
not the nearest contour's value but a blend across the gap), and a 3x3 smoothing pass rounds the cones a lone spot height
leaves. A spot height further than one contour interval from the contours-only surface is not ground (an embankment,
a viaduct or deck, a wall top: on the test route a 50.4 m spot 10 m from a 40.5 m one, beside the elevated station) and
is left out, listed in the report. Two grids: 2 m over the scene's slab (the walk, its buildings, 80 m round), 8 m over the context buildings.

    python tools/route.py terrain job/route.json --sheets job/terrain        # -> job/terrain/ground.json + route["terrain"]
    python -I tools/terrain.py --selftest

The sheets are licensed for the user's own use (국토지리정보원 준수사항, no export abroad): ground.json lives in the
job's terrain folder beside them and is never committed. Read references/route-guide.md "Terrain".
"""
import json
import math
import os
import re
import struct
import sys

CONTOURS = "N3L_F0010000"   # 등고선: 구분, 등고수치, UFID
SPOTS = "N3P_F0020000"      # 표고점: 수치, UFID
FINE_STEP, COARSE_STEP = 2.0, 8.0
FINE_MARGIN = 90.0          # past the walk and its buildings (the scene's slab reaches 80 m)
CONTEXT_MARGIN = 340.0      # past the walk (context buildings reach 300 m)
SMOOTH_PASSES = 2
CORNER_LIMIT = 1.5          # a building whose footprint corners differ more than this is reported
PROFILE_SMOOTH_M = 4.0      # the camera's height profile: moving average over +-4 m of walk


# ------------------------------------------------------------------------------------------------ files
def read_encoding(base):
    try:
        with open(base + ".cpg", encoding="ascii") as fh:
            name = fh.read().strip().lower().replace("-", "_")
    except OSError:
        return "euc_kr"
    return name or "euc_kr"


def read_dbf(path, encoding="euc_kr"):
    with open(path, "rb") as fh:
        data = fh.read()
    n, hlen, rlen = struct.unpack("<IHH", data[4:12])
    fields, pos = [], 32
    while data[pos] != 0x0D:
        name = data[pos:pos + 11].split(b"\0")[0].decode(encoding, "replace")
        fields.append((name, chr(data[pos + 11]), data[pos + 16]))
        pos += 32
    out = []
    for i in range(n):
        rec = data[hlen + i * rlen: hlen + (i + 1) * rlen]
        if rec[:1] == b"*":
            continue
        row, off = {}, 1
        for name, kind, length in fields:
            raw = rec[off:off + length].decode(encoding, "replace").strip()
            off += length
            if kind in "NF":
                try:
                    row[name] = float(raw) if raw else None
                except ValueError:
                    row[name] = None
            else:
                row[name] = raw
        out.append(row)
    return out


def read_shp(path):
    """[[part, ...] per record], each part a list of (x, y): points, polylines and polygons (plain, Z or M)."""
    with open(path, "rb") as fh:
        data = fh.read()
    pos, out = 100, []
    while pos + 8 <= len(data):
        _num, words = struct.unpack(">ii", data[pos:pos + 8])
        body = data[pos + 8: pos + 8 + 2 * words]
        pos += 8 + 2 * words
        kind = struct.unpack("<i", body[:4])[0]
        if kind == 0:
            out.append([])
        elif kind in (1, 11, 21):
            out.append([[struct.unpack("<2d", body[4:20])]])
        elif kind in (3, 5, 13, 15, 23, 25):
            nparts, npts = struct.unpack("<2i", body[36:44])
            starts = list(struct.unpack(f"<{nparts}i", body[44:44 + 4 * nparts])) + [npts]
            p0 = 44 + 4 * nparts
            pts = [struct.unpack("<2d", body[p0 + 16 * k: p0 + 16 * k + 16]) for k in range(npts)]
            out.append([pts[starts[j]:starts[j + 1]] for j in range(nparts)])
        else:
            raise ValueError(f"{path}: shape type {kind} not read")
    return out


def read_layer(folder, layer):
    base = os.path.join(folder, layer)
    return read_shp(base + ".shp"), read_dbf(base + ".dbf", read_encoding(base))


# ------------------------------------------------------------------------------------------------ projection
def tm_params(prj_text):
    def par(name):
        m = re.search(r'PARAMETER\["%s",\s*([-0-9.eE]+)\]' % name, prj_text, re.I)
        if not m:
            raise ValueError(f".prj has no {name}")
        return float(m.group(1))
    if "Transverse_Mercator" not in prj_text:
        raise ValueError(".prj is not Transverse Mercator")
    sph = re.search(r'SPHEROID\["[^"]*",\s*([0-9.]+),\s*([0-9.]+)\]', prj_text)
    a, rf = (float(sph.group(1)), float(sph.group(2))) if sph else (6378137.0, 298.257222101)
    return {"a": a, "f": 1 / rf, "lat0": par("latitude_of_origin"), "lon0": par("central_meridian"),
            "k0": par("scale_factor"), "fe": par("false_easting"), "fn": par("false_northing")}


def _meridian(phi, a, e2):
    e4, e6 = e2 * e2, e2 ** 3
    return a * ((1 - e2 / 4 - 3 * e4 / 64 - 5 * e6 / 256) * phi - (3 * e2 / 8 + 3 * e4 / 32 + 45 * e6 / 1024) * math.sin(2 * phi)
                + (15 * e4 / 256 + 45 * e6 / 1024) * math.sin(4 * phi) - (35 * e6 / 3072) * math.sin(6 * phi))


def tm_forward(lat, lon, p):
    """(easting, northing) of a geodetic point: Snyder (1987) 8-9 to 8-11, millimetres within a few degrees."""
    a, f = p["a"], p["f"]
    e2 = 2 * f - f * f
    ep2 = e2 / (1 - e2)
    phi, lam = math.radians(lat), math.radians(lon - p["lon0"])
    n = a / math.sqrt(1 - e2 * math.sin(phi) ** 2)
    t = math.tan(phi) ** 2
    c = ep2 * math.cos(phi) ** 2
    aa = lam * math.cos(phi)
    m, m0 = _meridian(phi, a, e2), _meridian(math.radians(p["lat0"]), a, e2)
    x = p["k0"] * n * (aa + (1 - t + c) * aa ** 3 / 6 + (5 - 18 * t + t * t + 72 * c - 58 * ep2) * aa ** 5 / 120)
    y = p["k0"] * (m - m0 + n * math.tan(phi) * (aa * aa / 2 + (5 - t + 9 * c + 4 * c * c) * aa ** 4 / 24
                                                + (61 - 58 * t + t * t + 600 * c - 330 * ep2) * aa ** 6 / 720))
    return p["fe"] + x, p["fn"] + y


def _solve3(m, v):
    """Gaussian elimination of a 3x3 system."""
    a = [row[:] + [v[i]] for i, row in enumerate(m)]
    for c in range(3):
        piv = max(range(c, 3), key=lambda r: abs(a[r][c]))
        a[c], a[piv] = a[piv], a[c]
        for r in range(3):
            if r != c:
                k = a[r][c] / a[c][c]
                a[r] = [x - k * y for x, y in zip(a[r], a[c])]
    return [a[i][3] / a[i][i] for i in range(3)]


def fit_affine(ll_of_xy, box, prj):
    """TM -> route metres as an affine map fitted on a 7x7 grid of the box: (to_xy(E, N), worst residual in metres).
    Over a kilometre the two planes differ by a rotation (grid convergence) and a scale under 1e-5, nothing a straight
    map misses by more than millimetres."""
    x0, x1, y0, y1 = box
    pairs = []
    for i in range(7):
        for j in range(7):
            x, y = x0 + (x1 - x0) * i / 6, y0 + (y1 - y0) * j / 6
            pairs.append((tm_forward(*ll_of_xy(x, y), prj), (x, y)))
    e0, n0 = pairs[24][0]
    rows = [(e - e0, n - n0, 1.0) for (e, n), _ in pairs]
    ata = [[sum(r[i] * r[j] for r in rows) for j in range(3)] for i in range(3)]
    cx = _solve3(ata, [sum(r[i] * xy[0] for r, (_, xy) in zip(rows, pairs)) for i in range(3)])
    cy = _solve3(ata, [sum(r[i] * xy[1] for r, (_, xy) in zip(rows, pairs)) for i in range(3)])

    def to_xy(e, n):
        de, dn = e - e0, n - n0
        return cx[0] * de + cx[1] * dn + cx[2], cy[0] * de + cy[1] * dn + cy[2]
    worst = max(math.dist(to_xy(*en), xy) for en, xy in pairs)
    return to_xy, worst


# ------------------------------------------------------------------------------------------------ the grid
class Grid:
    """Heights on a regular grid (x0, y0 the first cell's centre), bilinear between cell centres."""

    def __init__(self, x0, y0, step, nx, ny, z=None):
        self.x0, self.y0, self.step, self.nx, self.ny = x0, y0, step, nx, ny
        self.z = z if z is not None else [0.0] * (nx * ny)

    @classmethod
    def over(cls, box, step):
        x0, x1, y0, y1 = box
        nx, ny = int(math.ceil((x1 - x0) / step)) + 1, int(math.ceil((y1 - y0) / step)) + 1
        return cls(x0, y0, step, nx, ny)

    def inside(self, x, y):
        return (self.x0 <= x <= self.x0 + (self.nx - 1) * self.step and
                self.y0 <= y <= self.y0 + (self.ny - 1) * self.step)

    def cell(self, x, y):
        i, j = int(round((x - self.x0) / self.step)), int(round((y - self.y0) / self.step))
        return (i, j) if 0 <= i < self.nx and 0 <= j < self.ny else None

    def sample(self, x, y):
        fx = min(max((x - self.x0) / self.step, 0.0), self.nx - 1.0)
        fy = min(max((y - self.y0) / self.step, 0.0), self.ny - 1.0)
        i, j = min(int(fx), self.nx - 2), min(int(fy), self.ny - 2)
        u, v = fx - i, fy - j
        z, nx = self.z, self.nx
        return ((1 - u) * (1 - v) * z[j * nx + i] + u * (1 - v) * z[j * nx + i + 1] +
                (1 - u) * v * z[(j + 1) * nx + i] + u * v * z[(j + 1) * nx + i + 1])

    def to_json(self):
        return {"x0": round(self.x0, 3), "y0": round(self.y0, 3), "step": self.step, "nx": self.nx, "ny": self.ny,
                "z": [round(v, 3) for v in self.z]}

    @classmethod
    def from_json(cls, d):
        return cls(d["x0"], d["y0"], d["step"], d["nx"], d["ny"], list(d["z"]))


def densify(line, spacing):
    out = [line[0]]
    for a, b in zip(line, line[1:]):
        n = max(1, int(math.ceil(math.dist(a, b) / spacing)))
        out += [(a[0] + (b[0] - a[0]) * k / n, a[1] + (b[1] - a[1]) * k / n) for k in range(1, n + 1)]
    return out


def constraints(grid, contours, spots):
    """{cell index: height} from contour samples (every half cell) and spot heights; cells two data fall in average."""
    acc = {}
    for value, line in contours:
        for x, y in densify(line, grid.step / 2):
            c = grid.cell(x, y)
            if c:
                acc.setdefault(c[1] * grid.nx + c[0], []).append(value)
    for value, (x, y) in spots:
        c = grid.cell(x, y)
        if c:
            acc[c[1] * grid.nx + c[0]] = [value]   # a surveyed point outranks the contours sharing its cell
    return {k: sum(v) / len(v) for k, v in acc.items()}


def relax(grid, fixed, tol=0.002, max_sweeps=4000, omega=1.85):
    """Over-relaxed Gauss-Seidel on the free cells: each the mean of its neighbours (edges mirror). Returns sweeps."""
    z, nx, ny = grid.z, grid.nx, grid.ny
    for k, v in fixed.items():
        z[k] = v
    free = [k for k in range(nx * ny) if k not in fixed]
    nbrs = []
    for k in free:
        i, j = k % nx, k // nx
        nbrs.append([q for q, ok in ((k - 1, i > 0), (k + 1, i < nx - 1), (k - nx, j > 0), (k + nx, j < ny - 1)) if ok])
    for sweep in range(1, max_sweeps + 1):
        worst = 0.0
        for k, nb in zip(free, nbrs):
            new = sum(z[q] for q in nb) / len(nb)
            d = omega * (new - z[k])
            z[k] += d
            if abs(d) > worst:
                worst = abs(d)
        if worst < tol:
            return sweep
    return max_sweeps


def smooth(grid, passes):
    z, nx, ny = grid.z, grid.nx, grid.ny
    for _ in range(passes):
        new = z[:]
        for j in range(ny):
            for i in range(nx):
                vals = [z[jj * nx + ii] for jj in range(max(0, j - 1), min(ny, j + 2))
                        for ii in range(max(0, i - 1), min(nx, i + 2))]
                new[j * nx + i] = sum(vals) / len(vals)
        z[:] = new


def solve(box, step, contours, spots, start=None):
    """A harmonic grid over the box, started from `start` (a coarser Grid) or from a 4x coarser solve of its own."""
    g = Grid.over(box, step)
    fixed = constraints(g, contours, spots)
    if not fixed:
        raise ValueError("no contour or spot height falls in the box")
    if start is None and min(g.nx, g.ny) > 24:
        start = solve(box, step * 4, contours, spots)
    if start is not None:
        g.z = [start.sample(g.x0 + i * step, g.y0 + j * step) for j in range(g.ny) for i in range(g.nx)]
    else:
        mean = sum(fixed.values()) / len(fixed)
        g.z = [mean] * (g.nx * g.ny)
    g.sweeps = relax(g, fixed)
    g.fixed = fixed
    return g


# ------------------------------------------------------------------------------------------------ the sheets
def off_ground(contours, spots, box):
    """Spot heights further from the contours-only surface (8 m grid) than one contour interval: between two contours
    the ground lies between their values, so such a point stands on a structure. (kept, dropped [(value, (x, y),
    residual)])."""
    values = sorted(set(v for v, _ in contours))
    interval = min((b - a for a, b in zip(values, values[1:])), default=5.0)
    base = solve(box, COARSE_STEP, contours, [])
    kept, dropped = [], []
    for v, p in spots:
        r = v - base.sample(*p)
        (dropped if abs(r) > interval else kept).append((v, p) if abs(r) <= interval else (v, p, round(r, 2)))
    return kept, dropped, interval


def load_sheets(folders, to_xy, box):
    """Contours [(value, [(x, y)...])] and spots [(value, (x, y))] in route metres, kept when inside the box (a contour
    part is kept whole when any vertex is), and per sheet its contour end points (for the seam check)."""
    xmin, xmax, ymin, ymax = box

    def keep(p):
        return xmin <= p[0] <= xmax and ymin <= p[1] <= ymax
    contours, spots, ends = [], [], {}
    for folder in folders:
        sheet = os.path.basename(os.path.normpath(folder))
        shapes, rows = read_layer(folder, CONTOURS)
        for parts, row in zip(shapes, rows):
            v = row.get("등고수치")
            if v is None:
                continue
            for part in parts:
                line = [to_xy(*p) for p in part]
                if len(line) >= 2 and any(keep(p) for p in line):
                    contours.append((v, line))
                    ends.setdefault(sheet, []).extend([(v, line[0]), (v, line[-1])])
        shapes, rows = read_layer(folder, SPOTS)
        for parts, row in zip(shapes, rows):
            v = row.get("수치")
            if v is None or not parts:
                continue
            p = to_xy(*parts[0][0])
            if keep(p):
                spots.append((v, p))
    return contours, spots, ends


def seams(ends, reach=3.0):
    """Contours cut at a sheet edge end on it; the neighbour sheet's same contour should start within centimetres.
    Pairs each end with the nearest same-height end of another sheet within `reach` metres."""
    gaps = []
    sheets = sorted(ends)
    for a in sheets:
        for v, p in ends[a]:
            best = None
            for b in sheets:
                if b == a:
                    continue
                for w, q in ends[b]:
                    if w == v:
                        d = math.dist(p, q)
                        if d <= reach and (best is None or d < best):
                            best = d
            if best is not None:
                gaps.append(best)
    return {"pairs": len(gaps) // 2, "max_gap_m": round(max(gaps), 3) if gaps else None,
            "mean_gap_m": round(sum(gaps) / len(gaps), 3) if gaps else None, "reach_m": reach}


# ------------------------------------------------------------------------------------------------ reports
def profile(walk, step, height):
    """Heights along the walk (one per walk point), their +-PROFILE_SMOOTH_M moving average, and the numbers the check
    prints: lowest, highest, total climb and descent (of the smoothed profile), the steepest 10 m grade."""
    raw = [height(x, y) for x, y in walk]
    k = max(1, int(round(PROFILE_SMOOTH_M / step)))
    sm = [sum(raw[max(0, i - k):i + k + 1]) / len(raw[max(0, i - k):i + k + 1]) for i in range(len(raw))]
    climb = sum(max(0.0, b - a) for a, b in zip(sm, sm[1:]))
    drop = sum(max(0.0, a - b) for a, b in zip(sm, sm[1:]))
    w = max(1, int(round(10.0 / step)))
    grades = [((raw[i + w] - raw[i]) / (w * step), i * step) for i in range(len(raw) - w)]
    g, at = max(grades, key=lambda t: abs(t[0])) if grades else (0.0, 0.0)
    return raw, sm, {"min_m": round(min(raw), 2), "max_m": round(max(raw), 2), "climb_m": round(climb, 2),
                     "descent_m": round(drop, 2), "steepest_10m_pct": round(100 * g, 1), "steepest_at_s": at}


def corners(buildings, height, limit=CORNER_LIMIT):
    """(id, lowest, highest) of every footprint; those whose corners differ more than `limit`."""
    out, over = {}, []
    for b in buildings:
        hs = [height(x, y) for x, y in b["outline"]]
        out[str(b["id"])] = (min(hs), max(hs))
        if max(hs) - min(hs) > limit:
            over.append((str(b["id"]), round(max(hs) - min(hs), 2)))
    return out, sorted(over, key=lambda t: -t[1])


def nearest_data(points, contours, spots, cell=10.0):
    """Per point the distance to the nearest contour sample or spot height (how far the surface is interpolated)."""
    buckets = {}
    for _, line in contours:
        for p in densify(line, 2.0):
            buckets.setdefault((int(p[0] // cell), int(p[1] // cell)), []).append(p)
    for _, p in spots:
        buckets.setdefault((int(p[0] // cell), int(p[1] // cell)), []).append(p)
    out = []
    for x, y in points:
        ci, cj = int(x // cell), int(y // cell)
        best, r = None, 0
        while best is None or best > (r - 1) * cell:
            for i in range(ci - r, ci + r + 1):
                for j in range(cj - r, cj + r + 1):
                    if max(abs(i - ci), abs(j - cj)) != r:
                        continue
                    for q in buckets.get((i, j), ()):
                        d = math.dist((x, y), q)
                        if best is None or d < best:
                            best = d
            r += 1
            if r > 200:
                break
        out.append(best)
    return out


# ------------------------------------------------------------------------------------------------ build / load
def fine_box(route):
    pts = [tuple(p) for p in route["walk"]]
    for b in route.get("buildings") or route["osm"]["buildings"]:
        pts += [tuple(p) for p in b["outline"]]
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return min(xs) - FINE_MARGIN, max(xs) + FINE_MARGIN, min(ys) - FINE_MARGIN, max(ys) + FINE_MARGIN


def coarse_box(route):
    xs, ys = [p[0] for p in route["walk"]], [p[1] for p in route["walk"]]
    return min(xs) - CONTEXT_MARGIN, max(xs) + CONTEXT_MARGIN, min(ys) - CONTEXT_MARGIN, max(ys) + CONTEXT_MARGIN


def build(route, folders, ll_of_xy):
    """The ground file's content: both grids, the walk's height at its start (z_ref: the scene's 0), and the report."""
    prj_path = os.path.join(folders[0], CONTOURS + ".prj")
    with open(prj_path, encoding="utf-8", errors="replace") as fh:
        prj = tm_params(fh.read())
    big = coarse_box(route)
    to_xy, fit_err = fit_affine(ll_of_xy, big, prj)
    contours, spots, ends = load_sheets(folders, to_xy, (big[0] - 50, big[1] + 50, big[2] - 50, big[3] + 50))
    spots, dropped, interval = off_ground(contours, spots, big)
    coarse = solve(big, COARSE_STEP, contours, spots)
    fine = solve(fine_box(route), FINE_STEP, contours, spots, start=coarse)
    residual_before = max(abs(fine.z[k] - v) for k, v in fine.fixed.items())
    smooth(fine, SMOOTH_PASSES)
    resid = max(abs(fine.z[k] - v) for k, v in fine.fixed.items())
    lo, hi = min(v for v, _ in contours + spots), max(v for v, _ in contours + spots)
    ground = {"version": 1, "source": {"sheets": [os.path.basename(os.path.normpath(f)) for f in folders],
                                       "layers": [CONTOURS, SPOTS], "projection": prj, "fit_residual_m": round(fit_err, 4),
                                       "contours": len(contours), "spots": len(spots),
                                       "licence": "국토지리정보원 수치지형도 Ver2.0 (1:5000): the user's own use; not "
                                                  "committed, not redistributed, not exported abroad"},
              "datum": "metres above mean sea level (NGII)",
              "method": f"harmonic interpolation, {FINE_STEP} m and {COARSE_STEP} m grids, {SMOOTH_PASSES} 3x3 passes",
              "fine": fine.to_json(), "coarse": coarse.to_json(),
              "fit": {"data_range_m": [lo, hi], "fixed_cells": len(fine.fixed), "sweeps": fine.sweeps,
                      "max_change_at_data_m": round(resid, 3), "before_smoothing_m": round(residual_before, 3)},
              "seams": seams(ends),
              "spots_off_ground": {"interval_m": interval, "dropped": [
                  {"value_m": v, "x": round(p[0], 1), "y": round(p[1], 1), "above_contours_m": r} for v, p, r in dropped]}}
    g = Ground(ground)
    ground["z_ref_m"] = round(g.absolute(*route["walk"][0]), 3)
    return ground, report(route, Ground(ground), contours, spots)


class Ground:
    """Scene heights (metres above the walk's start) from a ground file: the fine grid where it reaches, else the
    coarse one."""

    def __init__(self, data):
        self.data = data
        self.fine, self.coarse = Grid.from_json(data["fine"]), Grid.from_json(data["coarse"])
        self.z_ref = data.get("z_ref_m", 0.0)

    @classmethod
    def load(cls, path):
        with open(path, encoding="utf-8") as fh:
            return cls(json.load(fh))

    def absolute(self, x, y):
        return (self.fine if self.fine.inside(x, y) else self.coarse).sample(x, y)

    def __call__(self, x, y):
        return self.absolute(x, y) - self.z_ref


def report(route, ground, contours=None, spots=None):
    walk = [tuple(p) for p in route["walk"]]
    missing = [i for i, (x, y) in enumerate(walk) if not ground.fine.inside(x, y)]
    _, _, prof = profile(walk, route["step_m"], ground.absolute)
    _, over = corners(route.get("buildings") or route["osm"]["buildings"], ground.absolute)
    near = [d for d in ground.data.get("spots_off_ground", {}).get("dropped", [])
            if min(math.dist((d["x"], d["y"]), w) for w in walk) < 120]
    rep = {**prof, "route_points": len(walk), "route_points_without_height": len(missing),
           "buildings_corner_over_1_5m": over, "seams": ground.data.get("seams"), "fit": ground.data.get("fit"),
           "spots_off_ground_within_120m": near}
    if contours is not None:
        gaps = nearest_data(walk, contours, spots)
        rep["walk_farthest_from_data_m"] = round(max(gaps), 1)
    return rep


# ------------------------------------------------------------------------------------------------ selftest
def selftest():
    import tempfile
    prj = tm_params('PROJCS["x",GEOGCS["g",DATUM["d",SPHEROID["GRS_1980",6378137,298.257222101]]],'
                    'PROJECTION["Transverse_Mercator"],PARAMETER["latitude_of_origin",38],PARAMETER["central_meridian",'
                    '127],PARAMETER["scale_factor",1],PARAMETER["false_easting",200000],PARAMETER["false_northing",600000]]')
    # pyproj EPSG:4326 -> EPSG:5186, 2026-12-06
    for (lat, lon), (e, n) in (((38.0, 127.0), (200000.0, 600000.0)),
                               ((37.399292203698444, 127.25300375480991), (222402.0, 533357.0)),
                               ((36.5, 127.9), (280632.9692, 433903.1864))):
        got = tm_forward(lat, lon, prj)
        assert math.dist(got, (e, n)) < 0.01, (lat, lon, got)
    # a shapefile and dbf written here, read back
    tmp = tempfile.mkdtemp()
    base = os.path.join(tmp, "t")
    pts = [(0.0, 0.0), (10.0, 0.0), (10.0, 5.0)]
    body = struct.pack("<i4d2i", 13, 0, 0, 10, 5, 1, 3) + struct.pack("<i", 0) + b"".join(struct.pack("<2d", *p) for p in pts)
    with open(base + ".shp", "wb") as fh:
        fh.write(b"\0" * 100 + struct.pack(">ii", 1, len(body) // 2) + body)
    name = "등고수치".encode("euc_kr")
    hdr = struct.pack("<4xIHH20x", 1, 32 + 32 + 1, 1 + 8) + name.ljust(11, b"\0") + b"N" + b"\0" * 4 + bytes([8, 2]) + b"\0" * 14
    with open(base + ".dbf", "wb") as fh:
        fh.write(hdr + b"\r" + b" " + b"   45.00")
    assert read_shp(base + ".shp") == [[pts]]
    assert read_dbf(base + ".dbf") == [{"등고수치": 45.0}]
    # a plane between two straight contours comes back as a plane: harmonic, no terraces, no overshoot
    contours = [(40.0, [(-50.0, -60.0), (-50.0, 60.0)]), (45.0, [(50.0, -60.0), (50.0, 60.0)])]
    g = solve((-50, 50, -40, 40), 2.0, contours, [])
    for x in (-30.0, 0.0, 22.0):
        assert abs(g.sample(x, 0.0) - (42.5 + 5 * x / 100)) < 0.05, (x, g.sample(x, 0.0))
    assert min(g.z) >= 40 - 1e-6 and max(g.z) <= 45 + 1e-6
    # a lone spot height inside makes a mound, smoothing keeps it within the data
    g2 = solve((-50, 50, -40, 40), 2.0, contours, [(47.0, (0.0, 0.0))])
    smooth(g2, SMOOTH_PASSES)
    assert 42.5 < g2.sample(0, 0) <= 47.0 and max(g2.z) <= 47.0
    # a spot ten metres above its surroundings (a deck, not ground) is dropped; one within the interval is kept
    kept, dropped, interval = off_ground(contours, [(53.5, (0.0, 0.0)), (44.0, (20.0, 0.0))], (-50, 50, -40, 40))
    assert interval == 5.0 and [v for v, _ in kept] == [44.0] and dropped[0][0] == 53.5
    raw, sm, prof = profile([(x, 0.0) for x in range(-40, 41)], 1.0, g.sample)
    assert abs(prof["climb_m"] - (prof["max_m"] - prof["min_m"])) < 0.3 and abs(prof["steepest_10m_pct"] - 5.0) < 0.3
    gaps = seams({"a": [(40.0, (0.0, 0.0))], "b": [(40.0, (0.0, 0.04)), (45.0, (0.0, 0.0))]})
    assert gaps["pairs"] == 1 and gaps["max_gap_m"] == 0.04
    print("terrain selftest ok")


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except AttributeError:
            pass
    if "--selftest" in sys.argv:
        selftest()
