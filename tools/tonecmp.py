"""How a render's tones sit against its reference frame: the first thing to fix, before any material is judged.

    python tools/tonecmp.py reference.png render.png [reference2.png render2.png ...]
    python tools/tonecmp.py --selftest

For each pair: brightness at the 1st, 10th, 50th, 90th and 99th percentile, the mean colour and the mean saturation, and
what differs enough to see, in words. Numbers of two different pictures never match exactly; inside 0.06 is close.
"""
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
    print("tonecmp selftest OK")


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    args = sys.argv[1:]
    if args == ["--selftest"]:
        selftest()
    elif not args or len(args) % 2:
        raise SystemExit(__doc__)
    else:
        for r, g in zip(args[::2], args[1::2]):
            a, b = stats(r), stats(g)
            for name, (p, c, s) in ((r, a), (g, b)):
                print(f"{' '.join(f'{v:.2f}' for v in p)}  rgb {' '.join(f'{v:.2f}' for v in c)}  sat {s:.3f}  {name}")
            print("  ->", "; ".join(words(a, b)) or "close")
