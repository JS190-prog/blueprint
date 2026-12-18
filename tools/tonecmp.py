"""How a render's tones sit against its reference frame: the first thing to fix, before any material is judged.

    python tools/tonecmp.py reference.png render.png [reference2.png render2.png ...]
    python tools/tonecmp.py ab before.png after.png [--noise again.png] [--region NAME X Y W H ...]
    python tools/tonecmp.py --selftest

For each pair: brightness at the 1st, 10th, 50th, 90th and 99th percentile, the mean colour and the mean saturation, and
what differs enough to see, in words. Numbers of two different pictures never match exactly; inside 0.06 is close.

`ab` is for one change to a scene, rendered before and after from the same camera at the same size: per region (pixels,
X Y from the top left; the whole frame when none is given) the mean of |after - before| and of after - before, in 8-bit
luma (0.2126 R + 0.7152 G + 0.0722 B). A path tracer's noise alone moves pixels, so a change smaller than the noise
proves nothing: --noise is the before render again with only Cycles' seed changed, which any scene script takes as

    blender -b --factory-startup --python-expr "import bpy; bpy.app.handlers.render_init.append(lambda *a: setattr(bpy.context.scene.cycles, 'seed', 7))" -P <scene.py> -- <the same options>

and a region's change is real when it is more than 1.5 times the floor that noise reaches there (`real`). Put the part
the change was for in one region and what it must leave alone in others. Inputs are only read; a size that differs or a
region outside the frame exits 2.
"""
import argparse
import sys

import numpy as np
from PIL import Image

PCT = (1, 10, 50, 90, 99)


def stats(path):
    a = np.asarray(Image.open(path).convert("RGB").resize((480, 270))).astype(float) / 255
    return np.percentile(a.mean(2), PCT), a.mean((0, 1)), float((a.max(2) - a.min(2)).mean())


def words(ref, got):
    (p, c, s), (q, d, t) = ref, got
    out = []
    if q[0] - p[0] > 0.05:
        out.append("blacks are grey: less haze or a higher-contrast look")
    if abs(q[2] - p[2]) > 0.06:
        out.append("middle is " + ("bright" if q[2] > p[2] else "dark") + ": the sky's strength or the exposure, then the materials' values")
    if abs(q[4] - p[4]) > 0.2:
        out.append("highlights are " + ("hot" if q[4] > p[4] else "dull") + ": the lamps")
    warm = (d[0] - d[2]) - (c[0] - c[2])
    if abs(warm) > 0.04:
        out.append("too " + ("warm" if warm > 0 else "cold"))
    if abs(t - s) > 0.03:
        out.append("too " + ("colourful" if t > s else "grey"))
    return out


FLOOR_X = 1.5  # a change is real past this many times the seed-only difference


def luma(path):
    return np.asarray(Image.open(path).convert("RGB")).astype(float) @ np.array((0.2126, 0.7152, 0.0722))


def ab(before, after, noise=None, regions=()):
    """[{region, abs, signed[, floor, real]}] for each (name, x, y, w, h); SystemExit with 'error: ...' on bad input."""
    b = luma(before)
    h, w = b.shape
    pics = {after: luma(after)}
    if noise:
        pics[noise] = luma(noise)
    for path, im in pics.items():
        if im.shape != b.shape:
            raise SystemExit(f"error: {path} is {im.shape[1]}x{im.shape[0]}, {before} is {w}x{h}: render both at one size")
    a, n = pics[after], pics.get(noise)
    rows = []
    for name, x, y, rw, rh in regions or [("full", 0, 0, w, h)]:
        if min(x, y) < 0 or min(rw, rh) <= 0 or x + rw > w or y + rh > h:
            raise SystemExit(f"error: region {name} ({x} {y} {rw} {rh}) is not inside the {w}x{h} frame")
        at = (slice(y, y + rh), slice(x, x + rw))
        d = a[at] - b[at]
        row = {"region": name, "abs": float(np.abs(d).mean()), "signed": float(d.mean())}
        if n is not None:
            row["floor"] = float(np.abs(n[at] - b[at]).mean())
            row["real"] = row["abs"] > FLOOR_X * row["floor"]
        rows.append(row)
    return rows


def selftest():
    import os
    import tempfile

    d = tempfile.mkdtemp(prefix="tonecmp_")
    ramp = np.tile(np.linspace(5, 200, 480).astype(np.uint8)[None, :, None], (270, 1, 3))
    foggy = (ramp * 0.6 + 70).astype(np.uint8)
    blue = ramp.copy()
    blue[..., 0] = blue[..., 0] * 0.7
    for name, im in (("a", ramp), ("f", foggy), ("b", blue)):
        Image.fromarray(im).save(os.path.join(d, name + ".png"))
    a, f, b = (stats(os.path.join(d, n + ".png")) for n in "afb")
    assert words(a, a) == []
    assert any("blacks" in w for w in words(a, f)) and any("cold" in w for w in words(a, b)), (words(a, f), words(a, b))
    # ab: a wall brightened by 8 on a noisy render is real, the rest of the frame stays inside the seed-only floor
    clean = np.tile(np.linspace(20, 220, 320)[None, :, None], (180, 1, 3))

    def noisy(seed, lift=0.0):
        im = clean + np.random.default_rng(seed).normal(0, 6, clean.shape)
        im[40:120, 40:140] += lift
        return Image.fromarray(np.clip(im, 0, 255).astype(np.uint8))

    for name, im in (("before", noisy(5)), ("after", noisy(5, 8.0)), ("again", noisy(6)), ("small", Image.fromarray(ramp))):
        im.save(os.path.join(d, name + ".png"))
    at = lambda n: os.path.join(d, n + ".png")  # noqa: E731
    wall, sky = ("wall", 40, 40, 100, 80), ("sky", 180, 20, 120, 60)
    got = {r["region"]: r for r in ab(at("before"), at("after"), at("again"), [wall, sky])}
    assert got["wall"]["real"] and abs(got["wall"]["signed"] - 8) < 1, got
    assert not got["sky"]["real"] and got["sky"]["abs"] == 0 and got["sky"]["floor"] > 4, got
    assert ab(at("before"), at("after"))[0]["region"] == "full" and "floor" not in ab(at("before"), at("after"))[0]
    for bad in ((at("before"), at("small")), (at("before"), at("after"), None, [("out", 300, 0, 40, 10)])):
        try:
            ab(*bad)
            raise AssertionError(("bad input passed", bad))
        except SystemExit as e:
            assert str(e).startswith("error: "), e
    print("tonecmp selftest OK")


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    args = sys.argv[1:]
    if args == ["--selftest"]:
        selftest()
    elif args[:1] == ["ab"]:
        ap = argparse.ArgumentParser(prog="tonecmp.py ab")
        ap.add_argument("before")
        ap.add_argument("after")
        ap.add_argument("--noise", help="the before render again with only Cycles' seed changed")
        ap.add_argument("--region", nargs=5, action="append", default=[], metavar=("NAME", "X", "Y", "W", "H"))
        o = ap.parse_args(args[1:])
        try:
            regions = [(r[0], *map(int, r[1:])) for r in o.region]
        except ValueError:
            sys.stderr.write("error: --region takes a name and four whole pixel numbers\n")
            raise SystemExit(2)
        try:
            rows = ab(o.before, o.after, o.noise, regions)
        except SystemExit as e:
            sys.stderr.write(f"{e}\n")
            raise SystemExit(2)
        except (OSError, ValueError) as e:
            sys.stderr.write(f"error: {e}\n")
            raise SystemExit(2)
        for r in rows:
            tail = f"  floor {r['floor']:.2f}  {'real' if r['real'] else 'within noise'}" if "floor" in r else ""
            print(f"{r['region']}: |change| {r['abs']:.2f}  signed {r['signed']:+.2f}{tail}")
    elif not args or len(args) % 2:
        raise SystemExit(__doc__)
    else:
        for r, g in zip(args[::2], args[1::2]):
            a, b = stats(r), stats(g)
            for name, (p, c, s) in ((r, a), (g, b)):
                print(f"{' '.join(f'{v:.2f}' for v in p)}  rgb {' '.join(f'{v:.2f}' for v in c)}  sat {s:.3f}  {name}")
            print("  ->", "; ".join(words(a, b)) or "close")
