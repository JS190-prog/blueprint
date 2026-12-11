"""Hand-drawn finish for a Blueprint render, and the turn from the drawing to the render.

The drawing is painted over the render it replaces, from that render's geometry passes (tools/paintpass.py), so the
drawn house and the rendered one share every edge to the pixel and one can turn into the other in place:

  * an underpainting: the render flattened inside each material (edge-preserving blur, the material's mean colour,
    tone bands with cool shadows and warm lights);
  * gouache strokes in three sizes, laid along the surfaces in perspective (a wall's strokes run along the wall, a
    roof's down the slope, a floor's across the plan) and stopped at every material edge, each with bristles that
    carry their own paint, end at their own length and run dry toward the tail;
  * pigment gathered at the edge of each wash, an uneven wash, the tooth of the paper;
  * ink lines from the geometry (outlines where depth jumps, creases where the surface turns, joins where the
    material changes) with a pressure that rises and falls, small breaks, a slight wobble, thinner and fainter with
    distance, and left out where they would crowd (foliage, gravel).

Run in the `anime` conda env (numpy, opencv, numba):

    python tools/paintover.py paint blueprint-out/courtyard/render_aerial_pp.png --out blueprint-out/courtyard/drawn_aerial.png
    python tools/paintover.py blend --real blueprint-out/courtyard/render_aerial_pp.png \
        --drawn blueprint-out/courtyard/drawn_aerial.png --p 0.5 --origin 7,7.6 --out blueprint-out/courtyard/turn_aerial.png
    python tools/paintover.py film --real blueprint-out/courtyard/render_aerial_pp.png \
        --drawn blueprint-out/courtyard/drawn_aerial.png --origin 6.1,7.6 --out-dir <frames> --step 3 --size 480x270
    python tools/paintover.py persist <frame_00.png> <frame_01.png> ...
    python tools/paintover.py --selftest

`paint` reads `<render stem>.npz` beside the render (or `--npz`) and writes the drawing, `<out stem>.lines.png`
(the ink alone, which `blend` keeps on the front of the turn) and `<out stem>.layers.npz` (the pen sketch, the paint
without ink, and when the colour reaches each pixel) for `film`: blank paper, the pen drawing the lines stroke by
stroke (`--pen` s), the colour going on wash by wash (`--colour` s), then the turn to the render (`--turn` s). `blend --p` runs 0 (all drawing) to 1 (all render): the
render spreads over the ground from `--origin` (x,y in metres, e.g. the tree the house is built round), the sky last,
with a brushed front, a little wet light on it and the ink lingering just behind it.

Every random choice comes from `--seed`, so a frame painted again is the same. Strokes, the pen's breaks and pressure
and the wash's unevenness are fixed to the surfaces (the position pass, with the camera's focal length fitted to the
passes), so in a moving camera's frames the paint stays on the house instead of sliding over it; only the sky's
strokes and the paper stay on the screen. `persist` measures that on a moving camera's frames (tools/paintmove.py
renders a short one): the share of each layer's strokes that come back on the same surface point.
"""
import argparse
import os
import sys

# run from the env's python.exe without `conda activate`, numpy's LAPACK cannot find its MKL libraries and the process
# dies without a message (exit 0xC06D007F) at the first least-squares solve
_LIB = os.path.join(sys.prefix, "Library", "bin")
if os.name == "nt" and os.path.isdir(_LIB) and _LIB.lower() not in os.environ.get("PATH", "").lower():
    os.environ["PATH"] = _LIB + os.pathsep + os.environ.get("PATH", "")

import cv2  # noqa: E402
import numpy as np  # noqa: E402
from numba import njit  # noqa: E402

INK = np.array([0.07, 0.055, 0.05], np.float32)  # sepia-black, RGB
# a painted background has no black: the darkest paint is lifted toward a deep blue-grey, so the pen still shows on
# charred cladding and a dark roof
DARK_LIFT = np.array([0.11, 0.12, 0.16], np.float32)  # the colour a true black becomes
DARK_LIFT_Y = 0.11  # how far the darkest value rises; colours keep their hue and saturation
PAPER = np.array([0.965, 0.945, 0.9], np.float32)
BACK = 150.0  # metres: past this the scene is backdrop (sky, hills, mist), laid in as washes without ink
LAYERS = (  # the stroke layers: spacing (px at 1080p), width, opacity (built, natural), where, natural dab size
    (9.0, (7.0, 10.0), (0.3, 0.85), None, 1.5),
    (5.0, (3.5, 5.0), (0.3, 0.9), 0.035, 1.25),
    (3.0, (1.6, 2.4), (0.25, 0.9), 0.08, 1.0),
)


# ---------------------------------------------------------------- small helpers
def smoothstep(e0, e1, x):
    t = np.clip((x - e0) / (e1 - e0), 0.0, 1.0)
    return t * t * (3 - 2 * t)


def fbm(h, w, scale, rng, octaves=4, gain=0.5):
    """Value noise in [-1, 1] (about), feature size `scale` px."""
    out = np.zeros((h, w), np.float32)
    amp, tot = 1.0, 0.0
    for o in range(octaves):
        s = max(scale / (2 ** o), 1.0)
        gh, gw = int(h / s) + 3, int(w / s) + 3
        g = rng.standard_normal((gh, gw)).astype(np.float32)
        up = cv2.resize(g, (int(gw * s), int(gh * s)), interpolation=cv2.INTER_CUBIC)[:h, :w]
        out += amp * up
        tot += amp
        amp *= gain
    return out / tot


def luma(img):
    return img[..., 0] * 0.2126 + img[..., 1] * 0.7152 + img[..., 2] * 0.0722


def read_rgb(path):
    im = cv2.imread(path, cv2.IMREAD_UNCHANGED)
    if im is None:
        raise SystemExit(f"cannot read {path}")
    scale = 65535.0 if im.dtype == np.uint16 else 255.0
    im = im[..., :3][..., ::-1].astype(np.float32) / scale
    return np.ascontiguousarray(im)


def write_rgb(path, img):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    out = (np.clip(img, 0, 1) * 255 + 0.5).astype(np.uint8)[..., ::-1]
    if not cv2.imwrite(path, out):
        raise SystemExit(f"cannot write {path}")


def boundary(ids):
    """True on the pixels whose right or lower neighbour has another id."""
    b = np.zeros(ids.shape, bool)
    b[:, :-1] |= ids[:, :-1] != ids[:, 1:]
    b[:-1, :] |= ids[:-1, :] != ids[1:, :]
    return b


# ---------------------------------------------------------------- fixed to the world
# A moving camera sees the same wall in every frame; a stroke or a break in a line placed on the screen would slide
# over it. Everything random that lies on a surface is therefore drawn from where on the surface it is (the position
# pass), at a size measured in pixels where the surface is now: the same wall gets the same strokes in every frame.
_GOLD = np.uint64(0x9E3779B97F4A7C15)


def _mix(z):
    """splitmix64's finaliser on a uint64 array."""
    z = z ^ (z >> np.uint64(30))
    z = z * np.uint64(0xBF58476D1CE4E5B9)
    z = z ^ (z >> np.uint64(27))
    z = z * np.uint64(0x94D049BB133111EB)
    return z ^ (z >> np.uint64(31))


def cell_key(ix, iy, iz, lvl, salt):
    """One uint64 per lattice cell (int64 arrays) of a level, under a salt."""
    z = _mix(np.full(ix.shape, (salt * 0x9E3779B97F4A7C15) & 0xFFFFFFFFFFFFFFFF, np.uint64) ^ lvl.astype(np.int64).view(np.uint64))
    for c in (ix, iy, iz):
        z = _mix(z ^ c.astype(np.int64).view(np.uint64))
    return z


def unit(key, k):
    """The k-th uniform number in [0, 1) drawn from each key."""
    z = _mix(key + np.uint64((k * 0x9E3779B97F4A7C15 + 1) & 0xFFFFFFFFFFFFFFFF))
    return ((z >> np.uint64(11)).astype(np.float64) / float(1 << 53)).astype(np.float32)


def anchor(P):
    """What fixing to the world needs from the passes: the surface pixels, their position and planar depth, and the
    camera's focal length in pixels, fitted to the passes (x * z = f u.p + ...), with the whole projection (`cam`,
    for `project`). None when the passes do not fit a pinhole camera (a synthetic test scene): then everything stays
    on the screen. Cached in P."""
    if "_anchor" in P:
        return P["_anchor"]
    z = P["depth"]
    valid = (z < 1e9) & ~P.get("sky", np.zeros(z.shape, bool))
    A = None
    ys, xs = np.nonzero(valid)
    if len(ys) > 200:
        step = max(len(ys) // 20000, 1)
        ys, xs = ys[::step], xs[::step]
        pos = P["position"][ys, xs].astype(np.float64)
        zz = z[ys, xs].astype(np.float64)
        M = np.c_[pos, np.ones(len(zz))]
        a, *_ = np.linalg.lstsq(M, zz, rcond=None)
        axis = a[:3] / max(np.linalg.norm(a[:3]), 1e-9)
        N = np.c_[pos, np.ones(len(zz)), zz]

        def screen(sc):  # sc * z is linear in the position and z
            v, *_ = np.linalg.lstsq(N, sc * zz, rcond=None)
            fit = np.abs(N @ v / zz - sc)
            # an edge pixel's position is the average of the surfaces it covers: fit again without those
            ok = fit < 0.5
            if ok.sum() > 100:
                v, *_ = np.linalg.lstsq(N[ok], (sc * zz)[ok], rcond=None)
                fit = np.abs(N @ v / zz - sc)
            return v, float(np.median(fit))

        (vx, ex), (vy, ey) = screen(xs + 0.5), screen(ys + 0.5)
        fu = vx[:3] - (vx[:3] @ axis) * axis  # the part along the axis trades off against the principal point
        f = float(np.linalg.norm(fu))
        if abs(np.linalg.norm(a[:3]) - 1) < 0.01 and max(ex, ey) < 0.1 and f > 1:
            A = dict(pos=np.ascontiguousarray(P["position"], dtype=np.float32), z=z.astype(np.float32),
                     valid=valid, f=f, cam=(a, vx, vy))
    P["_anchor"] = A
    return A


@njit(cache=True)
def _lattice(ix, iy, iz, salt):
    h = (ix * 73856093) ^ (iy * 19349663) ^ (iz * 83492791) ^ (salt * 2654435761)
    h &= 0xFFFFFFFF
    h ^= h >> 16
    h = (h * 0x7FEB352D) & 0xFFFFFFFF
    h ^= h >> 15
    h = (h * 0x846CA68B) & 0xFFFFFFFF
    h ^= h >> 16
    return h / 2147483647.5 - 1.0


@njit(cache=True)
def _wnoise(pos, z, valid, scale_px, f, salt, octaves, gain, out):
    """Value noise on the surfaces: per octave a lattice whose cell is `scale` px where the surface is now, taken
    from the two power-of-two lattices either side and blended, so the pattern holds still as the camera moves."""
    h, w = z.shape
    for y in range(h):
        for x in range(w):
            if not valid[y, x]:
                continue
            acc, amp, tot = 0.0, 1.0, 0.0
            for o in range(octaves):
                lv = np.log2(max(scale_px / 2.0 ** o, 1.0) * z[y, x] / f)
                l0 = np.floor(lv)
                fr = lv - l0
                v = 0.0
                for k in range(2):
                    lvl = int(l0) + k
                    cell = 2.0 ** lvl
                    qx, qy, qz = pos[y, x, 0] / cell, pos[y, x, 1] / cell, pos[y, x, 2] / cell
                    x0, y0, z0 = np.floor(qx), np.floor(qy), np.floor(qz)
                    tx, ty, tz = qx - x0, qy - y0, qz - z0
                    tx, ty, tz = tx * tx * (3 - 2 * tx), ty * ty * (3 - 2 * ty), tz * tz * (3 - 2 * tz)
                    sl = salt * 131 + lvl * 7919 + o * 31
                    i0, j0, k0 = int(x0), int(y0), int(z0)
                    c = 0.0
                    for dz in range(2):
                        for dy in range(2):
                            for dx in range(2):
                                wgt = (tx if dx else 1 - tx) * (ty if dy else 1 - ty) * (tz if dz else 1 - tz)
                                c += wgt * _lattice(i0 + dx, j0 + dy, k0 + dz, sl)
                    v += (fr if k else 1 - fr) * c
                acc += amp * v
                tot += amp
                amp *= gain
            out[y, x] = acc / tot


def wfbm(P, scale, rng, octaves=4, gain=0.5):
    """fbm() fixed to the surfaces (see anchor()); on the screen where there is no surface (the sky), and everywhere
    when the passes do not fit a camera. Scaled to fbm()'s spread, so thresholds on it read the same."""
    h, w = P["depth"].shape
    screen = fbm(h, w, scale, rng, octaves, gain)
    salt = int(rng.integers(1 << 30))
    A = anchor(P)
    if A is None or not A["valid"].any():
        return screen
    out = np.zeros((h, w), np.float32)
    _wnoise(A["pos"], A["z"], A["valid"], float(scale), A["f"], salt, octaves, gain, out)
    v = A["valid"]
    out[v] *= screen.std() / max(float(out[v].std()), 1e-6)
    return np.where(v, out, screen).astype(np.float32)


def stroke_sites(A, where, sp, salt):
    """Stroke centres fixed to the world, about `sp` px apart: one per cell of a lattice whose cell is `sp` px where
    the surface is now (power-of-two sizes), at the surface pixel nearest the cell's own jittered point. Returns
    (ys, xs, keys): the key names the stroke, so it is drawn the same in every frame."""
    yy, xx = np.nonzero(where & A["valid"])
    if len(yy) == 0:
        return yy, xx, np.zeros(0, np.uint64)
    p = A["pos"][yy, xx].astype(np.float64)
    lvl = np.round(np.log2(sp * A["z"][yy, xx].astype(np.float64) / A["f"])).astype(np.int64)
    cell = np.exp2(lvl)[:, None]
    ci = np.floor(p / cell).astype(np.int64)
    key = cell_key(ci[:, 0], ci[:, 1], ci[:, 2], lvl, salt)
    jit = np.stack([unit(key, 90 + j) for j in range(3)], 1).astype(np.float64)
    d = (((ci + jit) * cell - p) ** 2).sum(1)
    order = np.lexsort((d, key))
    ks = key[order]
    first = np.r_[True, ks[1:] != ks[:-1]]
    pick = order[first]
    return yy[pick], xx[pick], key[pick]


def project(A, p):
    """World points (n, 3) to the pixel coordinates (u, v; pixel edges at whole numbers) and planar depth in A's
    camera."""
    a, vx, vy = A["cam"]
    z = p @ a[:3] + a[3]
    N = np.c_[p, np.ones(len(p)), z]
    return N @ vx / z, N @ vy / z, z


def persist(Ps, spacings=None):
    """Do the strokes hold still in a moving camera's frames (Ps: the passes of consecutive frames)? For each stroke
    layer: of the strokes frame i lays on a surface point frame i+1 still sees (projected with i+1's fitted camera,
    its depth there agreeing within 1 %), the share frame i+1 lays again, and how far (px) from where that point now
    is. This counts the strokes themselves: comparing the paintings pixel by pixel, even warped onto each other with
    the passes, mostly measures the render's own change from frame to frame (about 6/255 on a 32-sample CPU truck)."""
    As = [anchor(P) for P in Ps]
    if len(As) < 2 or any(A is None for A in As):
        raise ValueError("persist needs two or more frames whose passes fit a camera")
    h = As[0]["z"].shape[0]
    out = []
    for sp in spacings or [L[0] * h / 1080.0 for L in LAYERS]:
        kept, total, off = 0, 0, [np.zeros(0)]
        for A, B in zip(As, As[1:]):
            ya, xa, ka = stroke_sites(A, np.ones(A["z"].shape, bool), sp, 1)
            yb, xb, kb = stroke_sites(B, np.ones(B["z"].shape, bool), sp, 1)
            if len(ka) == 0 or len(kb) == 0:
                continue
            u, v, z = project(B, A["pos"][ya, xa].astype(np.float64))
            hb, wb = B["z"].shape
            iu, iv = np.floor(u).astype(np.int64), np.floor(v).astype(np.int64)
            seen = (iu >= 4) & (iv >= 4) & (iu < wb - 4) & (iv < hb - 4)
            seen[seen] = np.abs(B["z"][iv[seen], iu[seen]] - z[seen]) < 0.01 * z[seen]
            order = np.argsort(kb)
            ks = kb[order]
            i = np.minimum(np.searchsorted(ks, ka[seen]), len(ks) - 1)
            hit = ks[i] == ka[seen]
            j = order[i[hit]]
            kept, total = kept + int(hit.sum()), total + int(seen.sum())
            off.append(np.hypot(xb[j] + 0.5 - u[seen][hit], yb[j] + 0.5 - v[seen][hit]))
        off = np.concatenate(off)
        nan = float("nan")
        out.append(dict(spacing=sp, share=kept / max(total, 1), strokes=total,
                        median=float(np.median(off)) if len(off) else nan,
                        p90=float(np.percentile(off, 90)) if len(off) else nan))
    return out


# ---------------------------------------------------------------- the stroke rasteriser
@njit(cache=True)
def _hash(a, b):
    x = np.sin(a * 12.9898 + b * 78.233) * 43758.5453
    return x - np.floor(x)


@njit(cache=True)
def _ss(e0, e1, x):
    t = (x - e0) / (e1 - e0)
    t = min(max(t, 0.0), 1.0)
    return t * t * (3.0 - 2.0 * t)


@njit(cache=True)
def paint_strokes(canvas, region, depth, sx, sy, dx, dy, length, width, col, opac, seed, curve, spill, backm):
    """Lay strokes in order onto canvas (H, W, 3), each kept inside the region and depth of its own centre; a
    stroke with `spill` set may also run onto the backdrop `backm` (a leaf clump over the sky behind it)."""
    h, w = region.shape
    for i in range(sx.shape[0]):
        cx, cy = sx[i], sy[i]
        ix, iy = int(cx), int(cy)
        if ix < 0 or iy < 0 or ix >= w or iy >= h:
            continue
        r0 = region[iy, ix]
        d0 = depth[iy, ix]
        L, Wd = length[i], width[i]
        ux, uy = dx[i], dy[i]
        half = 0.5 * L
        reach = half + Wd + 2.0
        x0, x1 = max(int(cx - reach), 0), min(int(cx + reach) + 1, w)
        y0, y1 = max(int(cy - reach), 0), min(int(cy + reach) + 1, h)
        nb = max(2, int(Wd / 1.3))
        s = seed[i]
        start = -half * (0.92 + 0.08 * _hash(s, 3.1))
        for y in range(y0, y1):
            for x in range(x0, x1):
                if region[y, x] != r0:
                    if not (spill[i] and backm[y, x]):
                        continue
                else:
                    d = depth[y, x]
                    if d0 < 1e9 and abs(d - d0) > 0.04 * d0 + 0.03:
                        continue
                px, py = x + 0.5 - cx, y + 0.5 - cy
                u = px * ux + py * uy
                v = -px * uy + py * ux
                v -= curve[i] * u * u / max(L, 1.0)
                if abs(v) > 0.5 * Wd + 1.0 or u < start - 1.0 or u > half + 1.0:
                    continue
                k = int((v + 0.5 * Wd) / Wd * nb)
                k = min(max(k, 0), nb - 1)
                hb = _hash(s, k + 1.0)
                end = half * (0.8 + 0.2 * _hash(s + 7.0, k + 1.0))
                a = _ss(end, end - 0.9 * Wd, u) * _ss(start, start + 0.35 * Wd, u)
                a *= _ss(0.5 * Wd, 0.5 * Wd - 1.0, abs(v))
                a *= 0.72 + 0.28 * hb
                dry = _ss(0.1 * L, end, u) * 0.75
                if _hash(s + 13.0, k + 1.0) > 0.55:
                    a *= 1.0 - dry
                a *= opac[i]
                if a <= 0.0:
                    continue
                tint = 1.0 + 0.07 * (_hash(s + 29.0, k + 1.0) - 0.5)
                for c in range(3):
                    canvas[y, x, c] += (col[i, c] * tint - canvas[y, x, c]) * a


# ---------------------------------------------------------------- the passes
def load_passes(npz, shape):
    d = np.load(npz)
    P = {k: d[k] for k in d.files}
    if P["depth"].shape != shape:
        raise SystemExit(f"{npz}: passes are {P['depth'].shape}, the render is {shape}")
    return fill_holes(P)


def nearest(holes, sources):
    """For each pixel in `holes`, its own (y, x) and the (y, x) of the nearest pixel in `sources`."""
    _, lab = cv2.distanceTransformWithLabels((~sources).astype(np.uint8), cv2.DIST_L2, 3, labelType=cv2.DIST_LABEL_PIXEL)
    sy, sx = np.nonzero(sources)  # opencv numbers the source pixels 1.. in raster order
    idx = np.zeros(lab.max() + 1, np.int64)
    idx[1:len(sy) + 1] = np.arange(len(sy))
    hy, hx = np.nonzero(holes)
    src = idx[lab[hy, hx]]
    return hy, hx, sy[src], sx[src]


def fill_holes(P):
    """Sky is where nothing was hit. Through glass and translucent paper Cycles leaves the index passes at 0 on
    scattered pixels; painted as sky they come out as a rash of sky-coloured dots. Each such pixel takes every pass
    from its nearest hit pixel. (A pass file written before paintpass kept the raw depth marks those pixels as sky
    too, so specks thinner than 3 px are holes whatever their depth says.)"""
    none = P["obj"] == 0
    opened = cv2.morphologyEx(none.astype(np.uint8), cv2.MORPH_OPEN, np.ones((3, 3), np.uint8)).astype(bool)
    holes = none & ((P["depth"] < 1e9) | ~opened)
    P = dict(P)
    if holes.any() and (~none).any():
        hy, hx, sy, sx = nearest(holes, ~none)
        for k in ("obj", "mat", "depth", "normal", "position", "albedo"):
            a = P[k].copy()
            a[hy, hx] = a[sy, sx]
            P[k] = a
    P = mend_strays(P)
    P["sky"] = P["obj"] == 0
    P["depth"] = np.where(P["sky"], np.float32(1e10), P["depth"]).astype(np.float32)
    return P


@njit(cache=True)
def small_patches(ids, most):
    """True on every pixel whose 4-connected patch of equal ids has at most `most` pixels. Each pixel floods its
    patch only until it has seen `most` + 1 pixels, so a large patch costs a few steps per pixel."""
    h, w = ids.shape
    out = np.zeros((h, w), np.bool_)
    seen = np.zeros((h, w), np.int32)  # the flood that last visited a pixel
    qy = np.empty(most + 1, np.int32)
    qx = np.empty(most + 1, np.int32)
    run = 0
    for y in range(h):
        for x in range(w):
            v = ids[y, x]
            run += 1
            n = 1
            qy[0], qx[0] = y, x
            seen[y, x] = run
            i = 0
            while i < n and n <= most:
                cy, cx = qy[i], qx[i]
                i += 1
                for k in range(4):
                    ny = cy + (1 if k == 0 else -1 if k == 1 else 0)
                    nx = cx + (1 if k == 2 else -1 if k == 3 else 0)
                    if ny < 0 or nx < 0 or ny >= h or nx >= w or ids[ny, nx] != v or seen[ny, nx] == run:
                        continue
                    seen[ny, nx] = run
                    qy[n], qx[n] = ny, nx
                    n += 1
                    if n > most:
                        break
            out[y, x] = n <= most
    return out


@njit(cache=True)
def half_width(ids, inside, r):
    """Per pixel: the largest distance-to-edge (`inside`) found within r px among pixels of its own id, i.e. about
    half the width of the thing it belongs to, measured without looking into its neighbours."""
    h, w = ids.shape
    out = np.zeros((h, w), np.float32)
    for y in range(h):
        for x in range(w):
            v = ids[y, x]
            best = inside[y, x]
            for yy in range(max(y - r, 0), min(y + r + 1, h)):
                for xx in range(max(x - r, 0), min(x + r + 1, w)):
                    if ids[yy, xx] == v and inside[yy, xx] > best:
                        best = inside[yy, xx]
            out[y, x] = best
    return out


NEIGH8 = ((-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1))


def mend_strays(P, rounds=3):
    """Index passes are not anti-aliased: on a translucent screen about one pixel in a hundred carries the id of what
    is behind it, alone or in a clump of two or three, and painted with that material's colour it becomes a dark dot.
    A pixel in a patch of at most three pixels of one material (4-connected; a one-pixel line is long, so it stays)
    takes every pass from the neighbour holding the commonest material around it."""
    P = dict(P)
    h, w = P["mat"].shape
    for _ in range(rounds):
        stray = small_patches(P["mat"].astype(np.int32), 3)
        if not stray.any():
            break
        m = np.pad(P["mat"], 1, mode="edge")
        ys, xs = np.nonzero(stray)
        nb = np.stack([m[1 + dy + ys, 1 + dx + xs] for dy, dx in NEIGH8], 1)  # (n, 8)
        votes = (nb[:, :, None] == nb[:, None, :]).sum(-1)
        pick = np.argmax(votes, 1)
        dy = np.array([d[0] for d in NEIGH8])[pick]
        dx = np.array([d[1] for d in NEIGH8])[pick]
        sy, sx = np.clip(ys + dy, 0, h - 1), np.clip(xs + dx, 0, w - 1)
        for k in ("obj", "mat", "depth", "normal", "position", "albedo"):
            a = P[k].copy()
            a[ys, xs] = P[k][sy, sx]
            P[k] = a
    return P


def stroke_field(P, base, sky):
    """A unit screen direction per pixel that follows the surface in perspective (level in the backdrop `sky`)."""
    h, w = P["depth"].shape
    pos, n = P["position"].astype(np.float32), P["normal"].astype(np.float32)
    up = np.array([0, 0, 1], np.float32)
    nz = n[..., 2]
    wall_t = np.cross(np.broadcast_to(up, n.shape), n)
    slope_t = up - n * nz[..., None]
    floor_t = np.broadcast_to(np.array([1, 0, 0], np.float32), n.shape)
    t = np.where((np.abs(nz) < 0.3)[..., None], wall_t, np.where((np.abs(nz) < 0.95)[..., None], slope_t, floor_t))
    t /= np.linalg.norm(t, axis=-1, keepdims=True) + 1e-6
    # the screen Jacobian of the position pass, smoothed inside surfaces
    jx = np.zeros_like(pos)
    jy = np.zeros_like(pos)
    jx[:, 1:-1] = (pos[:, 2:] - pos[:, :-2]) * 0.5
    jy[1:-1] = (pos[2:] - pos[:-2]) * 0.5
    dep = P["depth"]
    ok = (~sky) & (np.linalg.norm(jx, axis=-1) < 0.05 * np.minimum(dep, 1e3)) & (np.linalg.norm(jy, axis=-1) < 0.05 * np.minimum(dep, 1e3))
    wgt = cv2.GaussianBlur(ok.astype(np.float32), (0, 0), 2.0) + 1e-6
    jx = cv2.GaussianBlur(jx * ok[..., None], (0, 0), 2.0) / wgt[..., None]
    jy = cv2.GaussianBlur(jy * ok[..., None], (0, 0), 2.0) / wgt[..., None]
    # least squares: the pixel step d with J d closest to t
    a, b, c = (jx * jx).sum(-1), (jx * jy).sum(-1), (jy * jy).sum(-1)
    p, q = (jx * t).sum(-1), (jy * t).sum(-1)
    det = a * c - b * b
    good = ok & (np.abs(det) > 1e-12)
    ddx = np.where(good, (c * p - b * q) / np.where(good, det, 1), 1.0)
    ddy = np.where(good, (a * q - b * p) / np.where(good, det, 1), 0.0)
    # where the picture itself has a strong line (boards, seams), follow it instead
    lum = cv2.GaussianBlur(luma(base), (0, 0), 1.0)
    gx, gy = cv2.Sobel(lum, cv2.CV_32F, 1, 0, ksize=3), cv2.Sobel(lum, cv2.CV_32F, 0, 1, ksize=3)
    sxx, syy, sxy = (cv2.GaussianBlur(z, (0, 0), 4.0) for z in (gx * gx, gy * gy, gx * gy))
    tr = sxx + syy + 1e-8
    coh = np.sqrt((sxx - syy) ** 2 + 4 * sxy ** 2) / tr
    ang = 0.5 * np.arctan2(2 * sxy, sxx - syy) + np.pi / 2  # along the edge
    tx, ty = np.cos(ang), np.sin(ang)
    # a surface direction that does not move on screen (a twig end along the view) solves to zero; a zero
    # direction lets a stroke fill its whole box, a pale square over the sky. Level instead
    nrm = np.hypot(ddx, ddy)
    flat = nrm < 1e-4
    ddx, ddy = np.where(flat, 1.0, ddx / np.maximum(nrm, 1e-4)), np.where(flat, 0.0, ddy / np.maximum(nrm, 1e-4))
    # pick the edge direction's sign nearest the surface direction, then blend by coherence
    sgn = np.sign(tx * ddx + ty * ddy + 1e-6)
    wc = smoothstep(0.35, 0.8, coh) * (tr > 1e-4) * 0.85
    fx = ddx * (1 - wc) + tx * sgn * wc
    fy = ddy * (1 - wc) + ty * sgn * wc
    fx = np.where(sky, 1.0, fx)
    fy = np.where(sky, 0.0, fy)
    nrm = np.hypot(fx, fy)
    flat = nrm < 1e-4  # the blend of two opposite directions cancels: level as well
    return (np.where(flat, 1.0, fx / np.maximum(nrm, 1e-4)).astype(np.float32),
            np.where(flat, 0.0, fy / np.maximum(nrm, 1e-4)).astype(np.float32))


# ---------------------------------------------------------------- the drawing
def to_lin(x):
    return np.where(x <= 0.04045, x / 12.92, ((x + 0.055) / 1.055) ** 2.4).astype(np.float32)


def to_srgb(x):
    x = np.clip(x, 0, 1)
    return np.where(x <= 0.0031308, x * 12.92, 1.055 * x ** (1 / 2.4) - 0.055).astype(np.float32)


def region_mean(values, region, weight=None):
    """Each region's (weighted) mean of values (H, W, C), as an image."""
    ids = region.ravel()
    wt = np.ones(ids.shape, np.float32) if weight is None else weight.ravel().astype(np.float32)
    cnt = np.bincount(ids, wt, minlength=ids.max() + 1) + 1e-6
    mean = np.stack([np.bincount(ids, values[..., c].ravel() * wt, minlength=len(cnt)) / cnt
                     for c in range(values.shape[-1])], -1)
    return mean[region].astype(np.float32)


def clean_albedo(P):
    """Cycles' diffuse colour pass is not denoised: through glass and translucent paper it speckles, and a speckle
    divided into the render becomes a dark spot. Two 5 px medians take the speckle out and keep the edges."""
    A = np.clip(P["albedo"].astype(np.float32), 0, 1)
    for _ in range(2):
        A = cv2.medianBlur(A, 5)
    return A


def materials(P, region, back, s):
    """Per pixel: the cleaned diffuse colour, where it can be trusted (`valid`), how natural its material is (grain
    in its own colour: grass, leaves, rock, 0..1) and which natural materials are foliage: broken up into many small
    pieces against other things (leaves with the sky or the ground showing between them). A foliage pixel is part leaf
    and part whatever shows through, so its light cannot be read by dividing by its colour."""
    A = clean_albedo(P)
    la = luma(to_srgb(A))
    grain = np.sqrt(np.maximum(cv2.GaussianBlur(la * la, (0, 0), 3 * s) - cv2.GaussianBlur(la, (0, 0), 3 * s) ** 2, 0))
    valid = (luma(A) > 0.02) & ~back
    vf = valid.astype(np.float32)
    nat = np.where(valid, smoothstep(0.03, 0.08, region_mean(grain[..., None], region, vf)[..., 0]), 0.0).astype(np.float32)
    # charred cedar is as grainy as grass; it stands upright and flat, so it is painted as a built surface
    upright = region_mean((np.abs(P["normal"][..., 2]) < 0.35).astype(np.float32)[..., None], region)[..., 0]
    nat = nat * (1 - smoothstep(0.5, 0.7, upright))
    edge = cv2.dilate(boundary(region).astype(np.uint8), np.ones((5, 5), np.uint8)).astype(np.float32)
    broken = region_mean(edge[..., None], region)[..., 0]
    # dark needles have little grain in absolute terms: a material broken up this finely is foliage whatever its colour
    foliage = ((broken > 0.45) | ((nat > 0.4) & (broken > 0.3))) & ~back & (region > 0)
    nat = np.maximum(nat, foliage.astype(np.float32))
    return A, valid, nat, foliage


def underpainting(img, P, region, back, mats, rng, s):
    """Light and colour taken apart and painted back flat.

    The render divided by Cycles' diffuse colour is the light on each pixel, without the texture. That light is
    smoothed and split in two, the way a background painter does it: one threshold for the whole picture (a stop
    below the sunlit surfaces) parts light from shade, and each material gets one flat value in the light and one in
    the shade, with a fifth of the real gradient left in. The colour becomes each material's own colour, nearly
    flat; shade turns cool and light warm. Glass, lamps and anything without a diffuse colour keep the render,
    smoothed. The backdrop (sky, hills, mist past 150 m) is laid in as broad flat washes.
    """
    h, w = region.shape
    lin = to_lin(img)
    A, valid, nat, foliage = mats
    valid = valid & ~foliage
    ya, yb = luma(A), luma(lin)
    # the light, in stops, smoothed inside surfaces, then stepped
    stops = np.where(valid, np.log2((yb + 1e-4) / (ya + 1e-4)), 0).astype(np.float32)
    # a light sitting on a step's edge flickers across it pixel by pixel (a rash of half-bright dots on paper
    # screens): take the small dips out first, then smooth, then step gently
    stops = cv2.medianBlur(cv2.medianBlur(stops, 5), 5)
    for _ in range(2):
        stops = cv2.bilateralFilter(stops, 0, 0.6, 6 * s)
    vf = valid.astype(np.float32)
    lit = np.percentile(stops[valid], 80) if valid.any() else 0.0
    tone = smoothstep(lit - 1.12, lit - 0.88, stops) * vf  # 1 in the light, 0 in the shade
    sh = vf * (1 - tone)
    lit_r = region_mean(stops[..., None], region, tone)[..., 0]
    shade_r = region_mean(stops[..., None], region, sh)[..., 0]
    # a material seen only in the light (or only in the shade) has no value for the other side: use its own mean
    has_lit = region_mean(tone[..., None], region)[..., 0] > 0.02
    has_sh = region_mean(sh[..., None], region)[..., 0] > 0.02
    mean_r = region_mean(stops[..., None], region, vf)[..., 0]
    lit_r = np.where(has_lit, lit_r, mean_r)
    shade_r = np.where(has_sh, shade_r, mean_r)
    stops_q = 0.8 * (tone * lit_r + (1 - tone) * shade_r) + 0.2 * stops
    # the colour of the light (warm lamps, cool sky fill), broad
    tint = lin / (A + 1e-3)
    tint = tint / (luma(tint)[..., None] + 1e-4)
    # read only where there is light and colour enough to read it: on near-black cladding the ratio is noise and
    # sky reflection, and a blue tint times a brown board painted it in purple blotches. Those pixels take the
    # light of their neighbours, or none
    conf = vf * smoothstep(0.004, 0.03, yb) * smoothstep(0.03, 0.1, ya)
    cb = cv2.GaussianBlur(conf, (0, 0), 12 * s)
    tint = cv2.GaussianBlur(tint * conf[..., None], (0, 0), 12 * s) / (cb[..., None] + 1e-4)
    trust = smoothstep(0.0, 0.25, cb / (cv2.GaussianBlur(vf, (0, 0), 12 * s) + 1e-4))[..., None]
    tint = 1 + (tint - 1) * trust
    tint = np.clip(np.where(valid[..., None], tint, 1.0), 0.4, 2.5)
    # each material's colour, nearly flat
    a_s = cv2.bilateralFilter(A, 0, 0.05, 3 * s)
    a_flat = 0.6 * region_mean(A, region, vf) + 0.4 * a_s
    painted = to_srgb(a_flat * np.exp2(stops_q)[..., None] * tint)
    # without a diffuse colour: the render, smoothed and pulled to its material's mean
    smooth = img.copy()
    for _ in range(2):
        smooth = cv2.bilateralFilter(smooth, 0, 0.08, 3 * s)
    # without a diffuse colour (a metal roof, glass): split by brightness into two flat values per material
    pf = (~valid & ~back & ~foliage).astype(np.float32)
    yp = luma(smooth)
    yp = cv2.GaussianBlur(yp * pf, (0, 0), 4 * s) / (cv2.GaussianBlur(pf, (0, 0), 4 * s) + 1e-4)
    mp = np.maximum(region_mean(yp[..., None], region, pf)[..., 0], 1e-3)
    tone_p = smoothstep(0.9 * mp, 1.1 * mp, yp) * pf
    lit_p = region_mean(smooth, region, tone_p)
    sh_p = region_mean(smooth, region, pf - tone_p)
    # a fair share of the smooth render stays: on a glossy roof the split alone turns reflections into stains
    plain = 0.6 * smooth + 0.4 * (tone_p[..., None] * lit_p + (1 - tone_p[..., None]) * sh_p)
    # the backdrop: each layer (sky, a ridge, the mist) its own soft gradient, wide and level like a wash
    wash = img.copy()
    ids, counts = np.unique(region[back], return_counts=True)
    kx, ky = int(120 * s) | 1, int(14 * s) | 1
    for r in ids[np.argsort(-counts)][:40]:
        m = ((region == r) & back).astype(np.float32)
        num = cv2.blur(img * m[..., None], (kx, ky))
        den = cv2.blur(m, (kx, ky))[..., None] + 1e-6
        wash = np.where(m[..., None] > 0, num / den, wash)
    # far trees break the layers into flecks: one more level smear over the whole backdrop
    bf = back.astype(np.float32)
    kx2, ky2 = int(41 * s) | 1, int(5 * s) | 1
    wash = cv2.blur(wash * bf[..., None], (kx2, ky2)) / (cv2.blur(bf, (kx2, ky2))[..., None] + 1e-6)
    wash = cv2.GaussianBlur(wash, (0, 0), 1.2 * s)
    # foliage: each kind of leaf in two flat colours, the lit side and the shaded side, read from the render
    ff = foliage.astype(np.float32)
    yl = luma(smooth)
    yl = cv2.GaussianBlur(yl * ff, (0, 0), 5 * s) / (cv2.GaussianBlur(ff, (0, 0), 5 * s) + 1e-4)
    m_r = np.maximum(region_mean(yl[..., None], region, ff)[..., 0], 1e-3)  # 0 outside foliage: keep the step finite
    tone_f = smoothstep(0.85 * m_r, 1.05 * m_r, yl) * ff
    inner = cv2.erode(ff, np.ones((3, 3), np.uint8)) + 0.05 * ff  # the fringe is part sky: it counts for little
    lit_c = region_mean(smooth, region, tone_f * inner)
    sh_c = region_mean(smooth, region, (ff - tone_f) * inner)
    # the lit side measured from a needle tree is still half sky; paint it as the shade colour in warm sun instead
    lit_c = 0.35 * lit_c + 0.65 * np.clip(sh_c * np.array([1.5, 1.6, 1.2], np.float32), 0, 1)
    leaves = tone_f[..., None] * lit_c + (1 - tone_f[..., None]) * sh_c
    base = np.where(valid[..., None], painted, np.where(back[..., None], wash, np.where(foliage[..., None], leaves, plain)))
    tone = np.where(foliage, tone_f, tone)
    # on the house and the ground: cool shade, warm light, a little more colour, an uneven wash
    tone = np.where(pf > 0, tone_p, tone)
    light = np.where(valid | foliage | (pf > 0), tone, smoothstep(0.15, 0.6, luma(base)))[..., None]
    cool = np.array([0.9, 0.95, 1.08], np.float32)
    warm = np.array([1.05, 1.0, 0.93], np.float32)
    near = base * (cool + (warm - cool) * light)
    y = luma(near)[..., None]
    near = (y + (near - y) * 1.15) * (1 + 0.035 * wfbm(P, 90 * s, rng, 3)[..., None])
    # lift the near-blacks by scaling, not by adding grey (added grey turned dark grass from green to slate)
    yn = luma(np.clip(near, 0, 1))
    lifted = yn + (1 - yn) ** 8 * DARK_LIFT_Y
    # capped: a near-black pixel scaled by its own tiny luma would blow one channel up into a bright speck
    near = near * np.minimum(lifted / (yn + 1e-3), 4.0)[..., None] + (1 - smoothstep(0.0, 0.03, yn))[..., None] * DARK_LIFT
    base = np.where(back[..., None], base, near)
    return np.clip(base, 0, 1).astype(np.float32)


def strokes(canvas, base, region, depth, fx, fy, detail, nat, back, rng, s, P=None):
    """Gouache strokes in three sizes. Materials with grain in their own colour (grass, leaves, rock) get short,
    loaded dabs that vary in value; built surfaces, glass and lamps get long, thin, nearly transparent strokes along
    the surface; the backdrop a few broad level strokes."""
    h, w = region.shape
    # a dab may run out over the sky only from inside a full clump: from a stray sprig it paints a dark dot in the sky
    k = int(9 * s) | 1
    full = cv2.blur((nat > 0.5).astype(np.float32) * ~back, (k, k)) > 0.5
    A = anchor(P) if P is not None else None
    for li, (spacing, wr, (op0, op1), need, clump) in enumerate(LAYERS):
        sp = spacing * s
        salt = int(rng.integers(1 << 30))
        # on the screen: a jittered grid, kept where there is no surface to fix a stroke to (the sky, or all of a
        # picture whose passes fit no camera)
        gx, gy = np.meshgrid(np.arange(sp / 2, w, sp), np.arange(sp / 2, h, sp))
        x = (gx + rng.uniform(-0.5, 0.5, gx.shape) * sp).ravel().astype(np.float32)
        y = (gy + rng.uniform(-0.5, 0.5, gy.shape) * sp).ravel().astype(np.float32)
        ix, iy = np.clip(x.astype(int), 0, w - 1), np.clip(y.astype(int), 0, h - 1)
        U = rng.random((len(x), 14)).astype(np.float32)
        if A is not None:
            on = ~A["valid"][iy, ix]
            x, y, ix, iy, U = x[on], y[on], ix[on], iy[on], U[on]
            ay, ax, keys = stroke_sites(A, np.ones((h, w), bool), sp, salt + li)
            x = np.r_[x, ax + 0.5].astype(np.float32)
            y = np.r_[y, ay + 0.5].astype(np.float32)
            ix, iy = np.r_[ix, ax], np.r_[iy, ay]
            U = np.r_[U, np.stack([unit(keys, j) for j in range(14)], 1)]
        keep = np.ones(x.shape, bool) if need is None else ((detail[iy, ix] > need) | (U[:, 1] < 0.12)) & ~back[iy, ix]
        x, y, ix, iy, U = x[keep], y[keep], ix[keep], iy[keep], U[keep]
        order = np.argsort(U[:, 0], kind="stable")  # the order the strokes go on, the same in every frame
        x, y, ix, iy, U = x[order], y[order], ix[order], iy[order], U[order]
        m = len(x)
        z = (U - 0.5) * 3.4641  # unit spread
        n = nat[iy, ix]
        bk = back[iy, ix]
        jitter = z[:, 2] * (0.1 + 0.35 * n) * (1 - 0.7 * bk)  # radians: dabs turn more, the backdrop stays level
        ca, sa = np.cos(jitter), np.sin(jitter)
        dx0, dy0 = fx[iy, ix], fy[iy, ix]
        dx =(dx0 * ca - dy0 * sa).astype(np.float32)
        dy = (dx0 * sa + dy0 * ca).astype(np.float32)
        # leaves, grass and rock: round loaded dabs, larger than the strokes on built surfaces
        width = (wr[0] + (wr[1] - wr[0]) * U[:, 3]) * s * (1 + 1.2 * bk) * (1 + (clump - 1) * n)
        length = width * np.where(bk, 4.0 + 3.0 * U[:, 4], (2.4 + U[:, 4]) * (1 - n) + (1.0 + 0.35 * U[:, 5]) * n)
        vary = np.where(bk, 0.012, 0.025 + 0.035 * n)[:, None]
        col = base[iy, ix] * (1 + z[:, 6:7] * vary) + z[:, 7:10] * 0.012 * (1 - 0.7 * bk)[:, None]
        op = np.where(bk, 0.2, op0 + (op1 - op0) * n)
        paint_strokes(canvas, region, depth, x, y, dx, dy, length.astype(np.float32), width.astype(np.float32),
                      np.clip(col, 0, 1).astype(np.float32), op.astype(np.float32),
                      (U[:, 10] * 1000).astype(np.float32), (z[:, 11] * (0.12 + 0.2 * n)).astype(np.float32),
                      (n > 0.5) & ~bk & full[iy, ix], back)
    return canvas


def ink(P, rng, s, quiet=None):
    """Ink alpha (H, W) from the geometry: outlines, creases, material joins. `quiet` (0..1 per pixel) thins the
    pen where it would only scribble round leaves and grass."""
    depth, obj, mat = P["depth"], P["obj"], P["mat"]
    h, w = depth.shape
    ld = np.log(np.minimum(depth, 1e4))
    # raw normals: a blur would round every corner off below the crease threshold (bump noise is left to the
    # crowding test below)
    n = P["normal"].astype(np.float32)
    n = n / (np.linalg.norm(n, axis=-1, keepdims=True) + 1e-6)
    weight = np.zeros((h, w), np.float32)
    creases = np.zeros((h, w), bool)
    for sl_a, sl_b in (((slice(None), slice(0, -1)), (slice(None), slice(1, None))),
                       ((slice(0, -1), slice(None)), (slice(1, None), slice(None)))):
        # outline: draw on the nearer side of a depth jump
        jump = ld[sl_b] - ld[sl_a]
        near_a = jump > 0.06
        near_b = jump < -0.06
        wa = weight[sl_a]
        wb = weight[sl_b]
        # the silhouette against something far behind it is the boldest line; a surface folding behind itself (the
        # brow of the ground over the ground beyond) only a light one: drawn bold it was a dashed rule across the field
        fold = (obj[sl_a] == obj[sl_b]) & (mat[sl_a] == mat[sl_b])
        np.maximum(wa, near_a * np.where(fold, 0.45, 1.0 + 0.4 * (jump > 0.4)), out=wa)
        np.maximum(wb, near_b * np.where(fold, 0.45, 1.0 + 0.4 * (jump < -0.4)), out=wb)
        same = (np.abs(jump) <= 0.06) & (obj[sl_a] > 0) & (obj[sl_b] > 0)  # sky has no normal: no creases in it
        crease = same & ((n[sl_a] * n[sl_b]).sum(-1) < 0.82)
        np.maximum(creases[sl_a], crease, out=creases[sl_a])
        join = same & ~crease & (mat[sl_a] != mat[sl_b])
        np.maximum(wa, join * 0.5, out=wa)
    # a fold of the surface runs on: a crease shorter than about 12 px is the bump of a textured ground (grass,
    # straw), and inked it scattered black specks over the field
    nc, lab, st, _ = cv2.connectedComponentsWithStats(creases.astype(np.uint8), connectivity=8)
    stub = np.maximum(st[:, cv2.CC_STAT_WIDTH], st[:, cv2.CC_STAT_HEIGHT]) < max(12.0 * s, 5.0)
    stub[0] = False
    # and it is drawn light and unbroken: a roof's standing seams drawn bold and with the pen's gaps were rows of
    # black dashes that greyed the whole roof
    creases &= ~stub[lab]
    np.maximum(weight, creases * 0.55, out=weight)
    # leave lines out where they crowd (leaves, gravel): they read as scribble, not drawing
    kd = max(int(9 * s) | 1, 5)  # at least 5 px: a 1 px window calls every line crowded
    dens = cv2.blur((weight > 0).astype(np.float32), (kd, kd))
    weight *= 1 - 0.8 * smoothstep(0.22, 0.4, dens)
    if quiet is not None:
        weight *= 1 - cv2.dilate(quiet.astype(np.float32), np.ones((3, 3), np.uint8))
    # pressure along the line, small breaks, fainter and thinner with distance
    pressure = 0.5 + 0.5 * np.clip(wfbm(P, 70 * s, rng, 3) * 1.6, -1, 1)
    breaks = smoothstep(-0.75, -0.55, wfbm(P, 25 * s, rng, 2))
    breaks = np.where(creases & (weight <= 0.55), np.maximum(breaks, 0.9), breaks)
    far = np.clip(1.1 - 0.45 * np.log10(np.maximum(depth, 1.0) / 8.0), 0.18, 1.0) * smoothstep(BACK, BACK * 0.35, depth)
    strength = weight * breaks * far
    line = strength > 0.05
    # a line is long: a fleck shorter than 5 px (an id that strayed through a paper screen) is a dot, not a line
    n, lab, st, _ = cv2.connectedComponentsWithStats(line.astype(np.uint8), connectivity=8)
    short = np.maximum(st[:, cv2.CC_STAT_WIDTH], st[:, cv2.CC_STAT_HEIGHT]) < max(5.0 * s, 3.0)
    short[0] = False
    line &= ~short[lab]
    if not line.any():
        return np.zeros((h, w), np.float32)
    dist, lab = cv2.distanceTransformWithLabels((~line).astype(np.uint8), cv2.DIST_L2, 5, labelType=cv2.DIST_LABEL_PIXEL)
    ys, xs = np.nonzero(line)
    # label k belongs to the k-th zero pixel in raster order (opencv numbers them so)
    zero_idx = np.zeros(lab.max() + 1, np.int64)
    zero_idx[1:len(ys) + 1] = np.arange(len(ys))
    nearest = zero_idx[lab]
    ps = (pressure[ys, xs] * strength[ys, xs])[nearest]
    radius = np.maximum((0.6 + 1.0 * ps) * s, 0.45)  # never thinner than a fine pen, at any size
    alpha = np.clip(radius - dist + 0.5, 0, 1) * np.clip(0.25 + 0.9 * strength[ys, xs][nearest], 0, 1)
    # a slight wobble of the hand
    wx, wy = wfbm(P, 45 * s, rng, 2) * 0.9 * s, wfbm(P, 45 * s, rng, 2) * 0.9 * s
    mx, my = np.meshgrid(np.arange(w, dtype=np.float32), np.arange(h, dtype=np.float32))
    alpha = cv2.remap(alpha.astype(np.float32), mx + wx, my + wy, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    return np.clip(alpha, 0, 1).astype(np.float32)


def paper(h, w, rng, s):
    tooth = fbm(h, w, 2.2 * s, rng, 2)
    fibre = cv2.GaussianBlur(rng.standard_normal((h, w)).astype(np.float32), (0, 0), sigmaX=6 * s, sigmaY=0.7 * s)
    fibre /= fibre.std() + 1e-6
    blot = fbm(h, w, 160 * s, rng, 3)
    return tooth * 0.6 + fibre * 0.25 + blot * 0.4


def backdrop(P, s):
    """Sky and everything past BACK; a piece of nearer ground smaller than about 40 px caught inside it (ground
    seen between far trees right at the limit) joins it, or it is painted as a bright fleck on the wash."""
    back = P["sky"] | (P["depth"] > BACK)
    n, lab, st, _ = cv2.connectedComponentsWithStats((~back).astype(np.uint8), connectivity=4)
    small = st[:, cv2.CC_STAT_AREA] < max(40.0 * s * s, 4.0)
    small[0] = False  # label 0 is the backdrop itself
    return back | small[lab]


def paint(img, P, seed=7):
    h, w = img.shape[:2]
    s = h / 1080.0
    rng = np.random.default_rng(seed)
    back = backdrop(P, s)
    region = np.where(P["sky"], 0, P["mat"] + 1).astype(np.int32)
    # a twig that joined the backdrop takes the material and the distance of the backdrop around it: with its own
    # material the wash paints it in its dark needle colour, and with its own distance the pen outlines it at full
    # strength (a twig 26 m away is near enough for a bold line). Either way a black dot in the sky
    depth = P["depth"].astype(np.float32).copy()
    far = P["sky"] | (P["depth"] > BACK)
    joined = back & ~far
    if joined.any():
        jy, jx, sy, sx = nearest(joined, far)
        region[jy, jx] = region[sy, sx]
        depth[jy, jx] = depth[sy, sx]
    mats = materials(P, region, back, s)
    A, valid, nat, foliage = mats
    # small gaps between leaves read as a rash of light dots: a clump is painted as one mass
    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (int(5 * s) | 1, int(5 * s) | 1))
    gaps = cv2.morphologyEx(foliage.astype(np.uint8), cv2.MORPH_CLOSE, k).astype(bool) & ~foliage
    if gaps.any():
        gy, gx, sy, sx = nearest(gaps, foliage)
        region[gy, gx] = region[sy, sx]
        depth[gy, gx] = depth[sy, sx]
        foliage = foliage | gaps
        back = back & ~gaps
        nat = np.where(gaps, 1.0, nat).astype(np.float32)
        valid = valid & ~gaps
    # a sprig standing alone (smaller than about 30 px) is left out, as a painter would: painted in the clump's
    # shade colour it is a dark dot. It takes whatever lies round it (sky, a ridge, the ground)
    n, lab, st, _ = cv2.connectedComponentsWithStats(foliage.astype(np.uint8), connectivity=8)
    tiny = st[:, cv2.CC_STAT_AREA] < max(30.0 * s * s, 4.0)
    tiny[0] = False
    sprig = tiny[lab]
    if sprig.any():
        hy, hx, sy, sx = nearest(sprig, ~foliage)
        region[hy, hx] = region[sy, sx]
        depth[hy, hx] = depth[sy, sx]
        back[hy, hx] = back[sy, sx]
        valid[hy, hx] = valid[sy, sx]
        nat[hy, hx] = nat[sy, sx]
        foliage = foliage & ~sprig
    # the same for a fleck of any material out against the backdrop (a twig, the tip of a far branch)
    # A whole patch goes, not only its rim: a rim-only merge left the middle of every twig as a dark dot
    most = max(int(40 * s * s), 4)
    touch = cv2.dilate(back.astype(np.uint8), np.ones((3, 3), np.uint8)).astype(bool)
    n, lab = cv2.connectedComponents((small_patches(region, most) & ~back).astype(np.uint8), connectivity=8)
    keep = np.zeros(n, bool)
    keep[np.unique(lab[touch & (lab > 0)])] = True
    size = np.bincount(lab.ravel(), minlength=n)
    keep &= size <= 3 * most  # a cluster of small pieces bigger than that is a far crown, painted as one
    keep[0] = False
    fleck = keep[lab]
    if fleck.any():
        hy, hx, sy, sx = nearest(fleck, back)
        region[hy, hx] = region[sy, sx]
        depth[hy, hx] = depth[sy, sx]
        back[hy, hx] = True
        valid[hy, hx] = False
        nat[hy, hx] = 0.0
        foliage = foliage & ~fleck
    mats = (A, valid, nat, foliage)
    base = underpainting(img, P, region, back, mats, rng, s)
    fx, fy = stroke_field(P, base, back)
    ly = luma(img)
    detail = np.sqrt(np.maximum(cv2.GaussianBlur(ly * ly, (0, 0), 3 * s) - cv2.GaussianBlur(ly, (0, 0), 3 * s) ** 2, 0))
    detail = np.maximum(detail, boundary(region).astype(np.float32) * 0.1)
    detail = cv2.dilate(detail, np.ones((3, 3), np.uint8))
    canvas = strokes(base.copy(), base, region, depth, fx, fy, detail, nat, back, rng, s, P)
    # the index passes are not anti-aliased, so every material edge is a pixel staircase: soften a 1 px band
    band = cv2.dilate(boundary(region).astype(np.uint8), np.ones((3, 3), np.uint8)).astype(bool)
    canvas = np.where(band[..., None], cv2.GaussianBlur(canvas, (0, 0), 0.8 * max(s, 0.5)), canvas)
    # pigment gathers at the edge of each wash
    edge = boundary(region)
    d = cv2.distanceTransform((~edge).astype(np.uint8), cv2.DIST_L2, 3)
    canvas *= (1 - 0.1 * np.exp(-d / (2.5 * s)))[..., None]
    # the paper: its tooth shows through, most in the light
    pp = paper(h, w, rng, s)[..., None]
    y = luma(canvas)[..., None]
    canvas = canvas * (1 + np.where(back, 0.02, 0.045)[..., None] * pp) + (PAPER - canvas) * 0.03 * smoothstep(0.4, 1.0, y)
    # a far twig is thinner than the pen: outlined, and broken by the pen's gaps, it becomes a row of black dots.
    # Nothing more than 20 m away and under about 4 px wide gets a line; a near window bar keeps its line
    edge_px = boundary(region)
    edge_px[1:, :] |= edge_px[:-1, :].copy()
    edge_px[:, 1:] |= edge_px[:, :-1].copy()
    inside = cv2.distanceTransform((~edge_px).astype(np.uint8), cv2.DIST_L2, 3)
    thin = (half_width(region, inside.astype(np.float32), 3) < 2.0) & (depth > 20.0)
    thin = cv2.dilate(thin.astype(np.uint8), np.ones((3, 3), np.uint8)).astype(np.float32)
    # twigs seen between the needles are bark, not leaf: without this their outlines come out as black dots
    near_leaves = cv2.dilate(foliage.astype(np.uint8), np.ones((int(9 * s) | 1, int(9 * s) | 1), np.uint8)).astype(np.float32)
    # the pen follows the tidied map, so nothing is outlined that was left out of the painting
    drawn = dict(P, depth=depth, mat=region, obj=np.where(region == 0, 0, np.maximum(P["obj"], 1)))
    lines = ink(drawn, rng, s, quiet=np.maximum.reduce([nat * 0.9, near_leaves * 0.97, thin]))
    canvas = np.clip(canvas, 0, 1)  # the paint is finished before the pen goes on (and the film lays it the same way)
    out = canvas + (INK - canvas) * lines[..., None]
    # for the film: the pen drawing comes before the paint, so it outlines the trees the paint will fill (lighter
    # than the house); its own random stream, so the drawing above is the same with or without it
    srng = np.random.default_rng(seed + 202)
    # leaves are drawn as clump outlines below; the geometry pen among them drew little rings and flecks
    sketch = ink(drawn, srng, s, quiet=np.maximum.reduce([thin, nat * 0.45, near_leaves * 0.97]))
    # the geometry pen leaves trees as scattered flecks (their edges are needles): a sketcher draws each clump's
    # outline, and the ridges of the far hills lightly
    kc = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (int(9 * s) | 1, int(9 * s) | 1))
    clump = cv2.morphologyEx(cv2.morphologyEx(foliage.astype(np.uint8), cv2.MORPH_CLOSE, kc), cv2.MORPH_OPEN, kc)
    clump = cv2.GaussianBlur(clump.astype(np.float32), (0, 0), 1.5 * s) > 0.5
    # the sky seen through a crown is not drawn: a hole smaller than about 25 px across would be a little ring
    nh, hl, hs, _ = cv2.connectedComponentsWithStats((~clump).astype(np.uint8), connectivity=4)
    small_hole = hs[:, cv2.CC_STAT_AREA] < 600 * s * s
    small_hole[0] = False
    clump |= small_hole[hl]
    # and a clump smaller than that (a sprig standing alone) would be a little circle
    nk, kl, ks, _ = cv2.connectedComponentsWithStats(clump.astype(np.uint8), connectivity=8)
    tiny_clump = ks[:, cv2.CC_STAT_AREA] < 600 * s * s
    tiny_clump[0] = False
    clump &= ~tiny_clump[kl]
    inner = cv2.erode(back.astype(np.uint8), np.ones((3, 3), np.uint8)).astype(bool)  # not where a tree meets the sky
    ridge = inner & boundary(np.where(back, region, -1))
    pen = np.zeros(region.shape, np.float32)
    pen[boundary(clump.astype(np.int32))] = 0.75
    pen = np.maximum(pen, ridge * 0.4)
    pen *= smoothstep(-0.8, -0.6, wfbm(drawn, 30 * s, srng, 2))  # the pen's breaks
    pen = cv2.GaussianBlur(cv2.dilate(pen, np.ones((2, 2), np.uint8)), (0, 0), 0.6 * max(s, 0.5))
    sketch = np.maximum(sketch, pen)
    layers = dict(sketch=sketch, wash=np.clip(canvas, 0, 1).astype(np.float32),
                  colour=colour_order(region, back, foliage, np.random.default_rng(seed + 303), s))
    return np.clip(out, 0, 1).astype(np.float32), lines, layers


# ---------------------------------------------------------------- the turn
def arrival(P, origin, rng, s):
    """When (0..1) each pixel turns from drawing to render: outward over the ground from origin, the backdrop last."""
    pos, sky = P["position"], backdrop(P, s)
    h, w = sky.shape
    r = np.hypot(pos[..., 0] - origin[0], pos[..., 1] - origin[1])
    rmax = np.percentile(r[~sky], 99.5) if (~sky).any() else 1.0
    # by log distance: the house near the origin takes most of the turn, the far ground goes quickly
    r0 = 4.0
    t = np.where(sky, 0.0, np.clip(np.log1p(r / r0) / np.log1p(rmax / r0), 0, 1) * 0.82)
    # the sky goes last, from the horizon up
    rows = np.arange(h, dtype=np.float32)[:, None] / h
    t = np.where(sky, 0.82 + 0.18 * (1 - rows), t)
    # a brushed front: wobbly but narrow (a wide noise turns the front into a mottled dissolve across the house)
    t = t + 0.015 * wfbm(P, 60 * s, rng, 3)  # no fine noise: on a surface all at one distance it mottles
    return t.astype(np.float32)


def blend(real, drawn, lines, P, p, origin, seed=7, t=None):
    """The picture at turn progress p (0 drawn, 1 render). `t` is arrival(); pass it in to reuse it across frames."""
    h, w = real.shape[:2]
    if t is None:
        t = arrival(P, origin, np.random.default_rng(seed + 101), h / 1080.0)
    soft = 0.012
    if p <= 0.0:
        return drawn.copy()
    if p >= 1.0:
        return real.copy()
    wr = smoothstep(t - soft, t + soft, np.full_like(t, p))  # 1 once the front has passed
    out = drawn + (real - drawn) * wr[..., None]
    # the ink lingers just behind the front, then fades into the render
    behind = np.clip((p - t) / 0.12, 0, 1)
    linger = lines * wr * (1 - behind) * 0.85
    out = out + (INK - out) * linger[..., None]
    # a little wet light on the front
    front = np.exp(-((p - t) / soft) ** 2)
    out = out + front[..., None] * 0.06 * np.array([1.0, 0.92, 0.75], np.float32)
    return np.clip(out, 0, 1).astype(np.float32)


# ---------------------------------------------------------------- the film: pen, colour, render
@njit(cache=True)
def _geodesic(mask, seeds_y, seeds_x):
    """Steps (8-connected, diagonal sqrt 2) from the nearest seed through `mask` pixels; inf off the mask."""
    h, w = mask.shape
    dist = np.full((h, w), np.inf, np.float32)
    cap = h * w * 4
    qy = np.empty(cap, np.int32)
    qx = np.empty(cap, np.int32)
    head, tail = 0, 0
    for i in range(seeds_y.shape[0]):
        dist[seeds_y[i], seeds_x[i]] = 0.0
        qy[tail] = seeds_y[i]
        qx[tail] = seeds_x[i]
        tail += 1
    while head < tail:  # a label-correcting queue: a pixel goes back in when a shorter way reaches it
        y = qy[head]
        x = qx[head]
        head += 1
        d = dist[y, x]
        for dy in range(-1, 2):
            for dx in range(-1, 2):
                if dy == 0 and dx == 0:
                    continue
                yy = y + dy
                xx = x + dx
                if yy < 0 or xx < 0 or yy >= h or xx >= w or not mask[yy, xx]:
                    continue
                nd = d + (1.4142135 if dy != 0 and dx != 0 else 1.0)
                if nd < dist[yy, xx] - 1e-4 and tail < cap:
                    dist[yy, xx] = nd
                    qy[tail] = yy
                    qx[tail] = xx
                    tail += 1
    return dist


def pen_order(sketch, t, rng):
    """When (0..1) the pen reaches each line pixel (inf off the lines): each stroke is drawn from one end to the other
    at the pen's speed, and the strokes start in the order of the turn (`t`: the house round the origin first, the
    far ground last)."""
    mask = sketch > 0.05
    out = np.full(mask.shape, np.inf, np.float32)
    n, lab = cv2.connectedComponents(mask.astype(np.uint8), connectivity=8)
    if n < 2:
        return out
    flat = lab.ravel()
    _, first = np.unique(flat, return_index=True)  # one pixel of each stroke (label 0 is the paper)
    ys, xs = np.unravel_index(first[1:], lab.shape)
    d0 = _geodesic(mask, ys.astype(np.int32), xs.astype(np.int32)).ravel()
    # the pixel of each stroke farthest from that one is an end of the stroke: the pen starts there
    idx = np.nonzero(flat > 0)[0]
    srt = idx[np.lexsort((d0[idx], flat[idx]))]  # by stroke, then by distance
    last = np.r_[np.nonzero(np.diff(flat[srt]))[0], len(srt) - 1]
    ends = srt[last]  # one per stroke, in label order 1..n-1
    ey, ex = np.unravel_index(ends, lab.shape)
    d = _geodesic(mask, ey.astype(np.int32), ex.astype(np.int32))
    length = np.zeros(n, np.float32)
    np.maximum.at(length, flat[idx], d.ravel()[idx])
    # a long stroke takes longer: the longest a third of the drawing
    dur = np.zeros(n, np.float32)
    dur[1:] = 0.32 * np.maximum(length[1:] / max(float(length.max()), 1.0), 0.03)
    rank = np.argsort(np.argsort(t[ey, ex] + rng.normal(0, 0.02, n - 1)))
    start = np.zeros(n, np.float32)
    start[1:] = 0.66 * rank / max(n - 2, 1)
    lab_on = lab[mask]
    out[mask] = start[lab_on] + dur[lab_on] * d[mask] / np.maximum(length[lab_on], 1.0)
    return out


def colour_order(region, back, foliage, rng, s):
    """When (0..1) the paint reaches each pixel, the way a background painter works: the sky and the far washes first,
    top down; then the big flat areas (the ground); then the house, material by material; the leaves last. Inside a
    material the brush crosses it on a slant, with a ragged front."""
    h, w = region.shape
    ys, xs = np.mgrid[0:h, 0:w].astype(np.float32)
    u = (xs * 0.8 + ys * 0.6) / (0.8 * w + 0.6 * h)
    ids = region.ravel()
    m = ids.max() + 1
    lo = np.full(m, np.inf, np.float32)
    hi = np.full(m, -np.inf, np.float32)
    np.minimum.at(lo, ids, u.ravel())
    np.maximum.at(hi, ids, u.ravel())
    across = (u - lo[region]) / np.maximum(hi[region] - lo[region], 1e-3)
    area = np.bincount(ids, minlength=m) / float(h * w)
    big = area[region] > 0.03
    base = np.where(back, 0.0, np.where(foliage, 0.62, np.where(big, 0.22, 0.42)))
    span = np.where(back, 0.25, np.where(foliage, 0.36, np.where(big, 0.25, 0.3)))
    per = rng.uniform(0, 1, m).astype(np.float32)[region]  # the house's materials one after another, not all at once
    within = np.where(back, ys / h, np.where(big | foliage, across, 0.45 * per + 0.55 * across))
    t = base + span * within + 0.03 * fbm(h, w, 40 * s, rng, 3)
    return np.clip(t, 0, 1).astype(np.float32)


def film_frame(stage, q, real, drawn, lines, layers, P, origin, seed, t, pen_t, paperimg):
    """One frame: stage 'pen' (q: 0 blank paper .. 1 the pen drawing done), 'colour' (0 the pen drawing .. 1 the
    painting) or 'turn' (0 the painting .. 1 the render)."""
    if stage == "turn":
        return blend(real, drawn, lines, P, q, origin, seed, t)
    sketch, wash, ct = layers["sketch"], layers["wash"], layers["colour"]
    if stage == "pen":
        pt = np.where(np.isfinite(pen_t), pen_t, 2.0)  # off the lines: never reached
        # the pen's tip a few pixels long: a longer soft tip greyed a field of parallel seams drawn side by side
        L = sketch * smoothstep(pt, pt + 0.0015, np.float32(q))
        return np.clip(paperimg + (INK - paperimg) * L[..., None], 0, 1).astype(np.float32)
    soft = 0.025
    q = -soft + q * (1 + 5 * soft)  # so that q 0 is untouched paper and q 1 is the painting, wet edges and all dry
    m = smoothstep(ct - soft, ct + soft, np.float32(q))
    col = paperimg + (wash - paperimg) * m[..., None]
    # a wet edge: pigment gathers just behind the front of each wash
    col = col * (1 - 0.12 * np.exp(-((q - ct - soft) / soft) ** 2))[..., None]
    # the pen drawing goes under the paint once both sides of a line are painted (an outline of a tree sits on the
    # sky's edge; the sky going on first must not take it), the inked lines stay on the painting
    both = cv2.erode(m.astype(np.float32), np.ones((5, 5), np.uint8))
    L = sketch * (1 - both) + lines * m
    return np.clip(col + (INK - col) * L[..., None], 0, 1).astype(np.float32)


# ---------------------------------------------------------------- selftest
def _synthetic(h=120, w=160):
    """Two walls meeting at a corner over a floor, sky above: passes and a render."""
    ys, xs = np.mgrid[0:h, 0:w].astype(np.float32)
    sky = ys < h * 0.3
    left = (~sky) & (xs < w * 0.5) & (ys < h * 0.75)
    right = (~sky) & (xs >= w * 0.5) & (ys < h * 0.75)
    floor = (~sky) & (ys >= h * 0.75)
    obj = np.where(sky, 0, np.where(left, 1, np.where(right, 2, 3))).astype(np.int32)
    mat = np.where(sky, 0, np.where(left, 1, np.where(right, 2, 3))).astype(np.int32)
    depth = np.where(sky, 1e10, np.where(floor, 6.0, 8.0)).astype(np.float32)
    normal = np.zeros((h, w, 3), np.float32)
    normal[left] = (-0.7, -0.7, 0)
    normal[right] = (0.7, -0.7, 0)
    normal[floor] = (0, 0, 1)
    position = np.stack([xs / 20, 8 - ys * 0 + floor * -2, (h - ys) / 20], -1).astype(np.float32)
    img = np.zeros((h, w, 3), np.float32)
    img[sky] = (0.55, 0.7, 0.9)
    img[left] = (0.8, 0.2, 0.15)
    img[right] = (0.15, 0.25, 0.8)
    img[floor] = (0.5, 0.45, 0.35)
    img += np.random.default_rng(0).normal(0, 0.03, img.shape).astype(np.float32)
    P = dict(depth=depth, normal=normal, position=position, albedo=img.copy(), obj=obj, mat=mat)
    return np.clip(img, 0, 1), P, left, right


def _selftest_holes():
    img, P, left, right = _synthetic()
    P = dict(P)
    obj, depth = P["obj"].copy(), P["depth"].copy()
    obj[60, 40] = 0          # a speck on the red wall, depth kept (a current pass file)
    obj[62, 44] = 0
    depth[62, 44] = 1e10     # a speck whose depth an old pass file overwrote
    P["obj"], P["depth"] = obj, depth
    F = fill_holes(P)
    assert F["obj"][60, 40] == 1 and F["obj"][62, 44] == 1 and not F["sky"][60, 40] and not F["sky"][62, 44]
    assert F["depth"][62, 44] == 8.0 and F["sky"][5, 5] and F["sky"].sum() == (P["obj"] == 0).sum() - 2
    # a stray material id inside a wall takes the wall's passes; a real two-pixel-wide strip is kept
    mat = P["mat"].copy()
    mat[50, 20] = 2
    mat[44, 20:22] = 2        # a clump of two
    mat[40:60, 30] = 3        # a real one-pixel strip (a kumiko bar)
    M = mend_strays(dict(P, mat=mat))
    assert M["mat"][50, 20] == 1 and (M["mat"][44, 20:22] == 1).all() and (M["mat"][40:60, 30] == 3).all()


def _selftest():
    _selftest_holes()
    img, P, left, right = _synthetic()
    P = fill_holes(P)
    a, la, lay = paint(img, P, seed=3)
    b, lb, _ = paint(img, P, seed=3)
    # the film: every sketch pixel gets a pen time inside the drawing; the colour order puts the sky before the walls
    rng = np.random.default_rng(1)
    pt = pen_order(lay["sketch"], arrival(P, (0.0, 0.0), rng, 1.0), rng)
    on = lay["sketch"] > 0.05
    assert on.any() and np.isfinite(pt[on]).all() and 0 <= pt[on].min() and pt[on].max() <= 1.0, "pen times"
    assert np.isinf(pt[~on]).all()
    assert lay["colour"][P["obj"] == 0].mean() < lay["colour"][left].mean(), "the sky is washed in before the walls"
    blank = film_frame("pen", 0.0, img, a, la, lay, P, (0.0, 0.0), 3, None, pt, np.full_like(img, PAPER))
    assert np.allclose(blank, PAPER, atol=1e-6), "the film starts on blank paper"
    done = film_frame("colour", 1.0, img, a, la, lay, P, (0.0, 0.0), 3, None, pt, np.full_like(img, PAPER))
    assert np.abs(done - a).max() < 1e-4, "the colour stage ends on the painting"
    assert a.shape == img.shape and a.dtype == np.float32 and 0 <= a.min() and a.max() <= 1
    assert np.array_equal(a, b) and np.array_equal(la, lb), "same seed, same drawing"
    # every stroke has a direction, even where the surface tangent does not move on screen (a floor seen edge on)
    Pz = dict(P, position=np.zeros_like(P["position"]))
    fx, fy = stroke_field(Pz, img, np.zeros(left.shape, bool))
    assert np.hypot(fx, fy).min() > 0.99, "a zero stroke direction paints a square"
    # strokes are fixed to the world: a pinhole view of a wall over the ground, and the same view panned 20 px (a
    # crop), lay the same strokes on the same spots, and the camera fit finds the focal length
    def pinhole(h, w, f, x0, cx=0.0):
        ys, xs = np.mgrid[0:h, 0:w].astype(np.float64)
        rx, rz = (xs + x0 + 0.5 - 100.0) / f, -(ys + 0.5 - h * 0.4) / f  # rays (rx, 1, rz) from a camera at (cx, 0, 1.5)
        zg = np.where(rz < 0, 1.5 / np.maximum(-rz, 1e-6), np.inf)  # depth to the ground
        z = np.minimum(zg, 10.0)  # the wall at y 10
        pos = np.stack([cx + rx * z, z, 1.5 + rz * z], -1).astype(np.float32)
        return dict(depth=z.astype(np.float32), position=pos, sky=np.zeros((h, w), bool))
    Pa, Pb = pinhole(120, 200, 100.0, 0), pinhole(120, 160, 100.0, 20)
    Aa, Ab = anchor(Pa), anchor(Pb)
    assert Aa is not None and abs(Aa["f"] - 100.0) < 0.5 and abs(Ab["f"] - 100.0) < 0.5, "camera fit"
    ya, xa, ka = stroke_sites(Aa, np.ones((120, 200), bool), 6.0, 5)
    yb, xb, kb = stroke_sites(Ab, np.ones((120, 160), bool), 6.0, 5)
    inner = (xa >= 40) & (xa < 160)
    sa = set(zip(ka[inner].tolist(), (xa[inner] - 20).tolist(), ya[inner].tolist()))
    sb = set(zip(kb.tolist(), xb.tolist(), yb.tolist()))
    assert len(sa) > 100 and len(sa & sb) / len(sa) > 0.97, "a pan keeps the strokes where they were"
    # and a sideways move (the ground slides past the wall) lays most of them again on their own surface point
    pm = persist([Pa, pinhole(120, 200, 100.0, 0, cx=0.05)], spacings=[6.0])[0]
    assert Aa["cam"] is not None and pm["strokes"] > 300 and pm["share"] > 0.9 and pm["median"] < 0.75, pm
    # strokes stay inside their material: the red wall stays red right up to the corner, the blue wall blue
    h, w = left.shape
    band_l = left & (np.arange(w)[None, :] >= w * 0.5 - 4)
    band_r = right & (np.arange(w)[None, :] < w * 0.5 + 4)
    assert (a[band_l][:, 0] > a[band_l][:, 2]).mean() > 0.97, "blue paint crossed onto the red wall"
    assert (a[band_r][:, 2] > a[band_r][:, 0]).mean() > 0.97, "red paint crossed onto the blue wall"
    # ink on the corner crease and on the wall/floor and wall/sky outlines, none in the open wall
    assert la[:, w // 2 - 2:w // 2 + 2][~(P["obj"][:, w // 2 - 2:w // 2 + 2] == 0)].max() > 0.5, "no ink on the corner"
    assert la[int(h * 0.3) - 2:int(h * 0.3) + 2].max() > 0.5, "no ink on the roof line"
    assert la[int(h * 0.45):int(h * 0.6), 10:40].max() < 0.05, "ink in the middle of a wall"
    # the drawing differs from the render (it was painted), and the turn runs from one to the other
    assert np.abs(a - img).mean() > 0.01
    assert np.array_equal(blend(img, a, la, P, 0.0, (4.0, 8.0)), a)
    assert np.array_equal(blend(img, a, la, P, 1.0, (4.0, 8.0)), img)
    mid = blend(img, a, la, P, 0.45, (0.0, 8.0))
    # the turn starts at the origin (the left edge, x = 0 m) and has not reached the far right yet
    near = np.abs(mid[left][:, :] - img[left]).mean()
    assert np.abs(mid[:, :20] - img[:, :20])[~(P["obj"][:, :20] == 0)].mean() < np.abs(mid[:, -20:] - img[:, -20:])[~(P["obj"][:, -20:] == 0)].mean(), near
    print("paintover selftest ok")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--selftest", action="store_true")
    sub = ap.add_subparsers(dest="cmd")
    pa = sub.add_parser("paint")
    pa.add_argument("render")
    pa.add_argument("--npz")
    pa.add_argument("--out", required=True)
    pa.add_argument("--seed", type=int, default=7)
    pb = sub.add_parser("blend")
    pb.add_argument("--real", required=True)
    pb.add_argument("--drawn", required=True)
    pb.add_argument("--npz")
    pb.add_argument("--lines")
    pb.add_argument("--p", type=float, required=True)
    pb.add_argument("--origin", default="0,0")
    pb.add_argument("--out", required=True)
    pb.add_argument("--seed", type=int, default=7)
    pt = sub.add_parser("film", help="frames of the pen drawing, the colour going on, then the turn to the render "
                                      "(fixed camera)")
    pt.add_argument("--real", required=True)
    pt.add_argument("--drawn", required=True)
    pt.add_argument("--npz")
    pt.add_argument("--lines")
    pt.add_argument("--origin", default="0,0")
    pt.add_argument("--out-dir", required=True)
    pt.add_argument("--pen", type=float, default=4.0, help="seconds of the pen drawing (0: start on the painting)")
    pt.add_argument("--colour", type=float, default=4.0, help="seconds of the colour going on")
    pt.add_argument("--turn", type=float, default=5.0, help="seconds of the turn to the render")
    pt.add_argument("--hold", type=float, default=1.0, help="seconds held at the start and end (half between stages)")
    pt.add_argument("--fps", type=int, default=24)
    pt.add_argument("--step", type=int, default=1, help="write every n-th frame (3 for a cheap preview)")
    pt.add_argument("--size", default="", help="WxH of the written frames, e.g. 480x270 (default: full size)")
    pt.add_argument("--seed", type=int, default=7)
    pp = sub.add_parser("persist", help="how well the strokes hold still across a moving camera's frames (renders "
                                         "with their .npz passes, in order)")
    pp.add_argument("renders", nargs="+")
    a = ap.parse_args()
    if a.selftest:
        _selftest()
        return
    if a.cmd == "paint":
        img = read_rgb(a.render)
        P = load_passes(a.npz or os.path.splitext(a.render)[0] + ".npz", img.shape[:2])
        out, lines, layers = paint(img, P, a.seed)
        write_rgb(a.out, out)
        stem = os.path.splitext(a.out)[0]
        cv2.imwrite(stem + ".lines.png", (lines * 255 + 0.5).astype(np.uint8))
        np.savez_compressed(stem + ".layers.npz", **{k: v.astype(np.float16) for k, v in layers.items()})
        print(f"painted {a.out}")
    elif a.cmd == "persist":
        if len(a.renders) < 2:
            raise SystemExit("persist needs two or more frames")
        Ps = []
        for r in a.renders:
            img = read_rgb(r)
            Ps.append(load_passes(os.path.splitext(r)[0] + ".npz", img.shape[:2]))
        h = Ps[0]["depth"].shape[0]
        for L, m in zip(LAYERS, persist(Ps)):
            print(f"strokes {L[0]:g} px apart at 1080p ({m['spacing']:.1f} px here): {100 * m['share']:.1f}% of "
                  f"{m['strokes']} still-visible strokes come back, off their surface point by median "
                  f"{m['median']:.2f} px (90% under {m['p90']:.2f} px)")
        print(f"{len(Ps)} frames, {h} px high")
    elif a.cmd in ("blend", "film"):
        real, drawn = read_rgb(a.real), read_rgb(a.drawn)
        P = load_passes(a.npz or os.path.splitext(a.real)[0] + ".npz", real.shape[:2])
        lp = a.lines or os.path.splitext(a.drawn)[0] + ".lines.png"
        lines = cv2.imread(lp, cv2.IMREAD_GRAYSCALE)
        if lines is None:
            raise SystemExit(f"cannot read {lp}")
        lines = lines.astype(np.float32) / 255
        origin = tuple(float(v) for v in a.origin.split(","))
        if a.cmd == "blend":
            write_rgb(a.out, blend(real, drawn, lines, P, a.p, origin, a.seed))
            print(f"blended {a.out} at p={a.p}")
            return
        h, w = real.shape[:2]
        s = h / 1080.0
        t = arrival(P, origin, np.random.default_rng(a.seed + 101), s)
        layers, pen_t, paperimg = None, None, None
        if a.pen > 0 or a.colour > 0:
            lz = os.path.splitext(a.drawn)[0] + ".layers.npz"
            if not os.path.exists(lz):
                raise SystemExit(f"{lz} is missing: paint the drawing again (paint writes it)")
            layers = {k: v.astype(np.float32) for k, v in np.load(lz).items()}
            pen_t = pen_order(layers["sketch"], t, np.random.default_rng(a.seed + 404))
            grain = paper(h, w, np.random.default_rng(a.seed + 505), s)
            paperimg = (np.full((h, w, 3), PAPER, np.float32) * (1 + 0.045 * grain)[..., None]).astype(np.float32)
        # the timeline: (stage, seconds moving, seconds held after it); a held frame keeps the stage's last picture
        plan = [(st, sec, hold) for st, sec, hold in (("pen", a.pen, a.hold / 2), ("colour", a.colour, a.hold / 2),
                                                       ("turn", a.turn, a.hold)) if sec > 0]
        if not plan:
            raise SystemExit("nothing to film: every stage is 0 s")
        lead = a.hold / 2 if plan[0][0] != "turn" else a.hold  # the blank paper (or the painting) before anything moves
        size = tuple(int(v) for v in a.size.lower().split("x")) if a.size else None
        os.makedirs(a.out_dir, exist_ok=True)
        total = int(round((lead + sum(sec + hold for _, sec, hold in plan)) * a.fps))
        n = 0
        for f in range(0, total, a.step):
            left = f / a.fps - lead
            stage, q = plan[-1][0], 1.0
            for st, sec, hold in plan:
                if left < sec + hold:
                    stage, q = st, float(smoothstep(0.0, 1.0, np.float32(max(left, 0.0) / sec)))  # eased in and out
                    break
                left -= sec + hold
            frame = film_frame(stage, q, real, drawn, lines, layers, P, origin, a.seed, t, pen_t, paperimg)
            if size:
                frame = cv2.resize(frame, size, interpolation=cv2.INTER_AREA)
            write_rgb(os.path.join(a.out_dir, f"frame_{n:04d}.png"), frame)
            n += 1
        print(f"wrote {n} frames of {total} to {a.out_dir} (play at {a.fps / a.step:g} fps)")
    else:
        ap.print_help()


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    # run as the module `paintover`, the name every importer uses: numba keeps its compiled cache under the module
    # name, and a cache written by an importer could not be loaded back by __main__ (ModuleNotFoundError)
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import paintover
    paintover.main()
