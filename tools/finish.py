"""Finish rendered frames before captions and encoding: a motion-compensated temporal filter that takes out the denoiser's
boil, then an optional vignette and a fine grain whose pattern is fixed by the frame number.

    python tools/finish.py FRAMES OUT [--pattern f_%04d.png] [--cuts 241,577] [--no-stabilise] [--sigma 0.02]
                           [--strength 0.62] [--grain 0.0075] [--vignette 0] [--workers 6]
    python -I tools/finish.py --selftest

Low-sample Cycles frames cleaned by the denoiser shimmer from frame to frame on flat walls and in shadows ("boil"); grain,
not a denoiser, is what hides the last of it in a film. Each frame is blended with its two neighbours after they are warped
onto it by optical flow (DIS), and only where the warped neighbour agrees with it: a pixel that differs by much more than
--sigma, or that moved fast, keeps its own value, so edges, moving parts and parts flying in never ghost. Frames in --cuts
(the first frame number of each new shot) are not blended with the frame before them. Then a vignette (off by default; 0.3
is strong) and the grain: two normal noises (one shared by the channels, one per channel), blurred a little, weighted to
the mid-tones, seeded by the frame number so a frame finished again comes out identical. On 8-bit output the grain also
dithers away sky banding before the encoder can make it worse.

Not done here, on purpose: a colour grade and bloom. Blueprint frames are display-referred PNGs after Khronos PBR Neutral,
so exposure and contrast belong in the scene (view transform, exposure) where the light still has its range.

Reads PNG frames of one size (8- or 16-bit, RGB or RGBA; alpha is kept as it is) and writes the same names, depth and size
into OUT. Resumable: a frame already in OUT as a whole PNG newer than its source and the two it blends is skipped (frames
rendered again are finished again, 2026-12-19), every frame is written into OUT/.partial and moved,
and OUT/finish.json keeps the settings: a run with other settings into the same OUT is refused (exit 2). Run it after the
render and before hud.py / captions, and give the finished folder to the next step. Needs numpy and opencv-python. Prints
one JSON line with the counts.
"""
import argparse
import glob
import json
import os
import re
import sys
import time
from concurrent.futures import ProcessPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from longrender import png_size  # noqa: E402

LUMA = (0.2126, 0.7152, 0.0722)


# ---------------------------------------------------------------- frames on disk
def frame_files(folder, pattern):
    """[(number, path)] of the frames matching a printf pattern such as f_%04d.png, by number."""
    m = re.fullmatch(r"(.*)%0?(\d*)d(.*)", pattern)
    if not m:
        raise ValueError(f"pattern needs one %d: {pattern}")
    head, tail = m.group(1), m.group(3)
    found = []
    for path in glob.glob(os.path.join(folder, glob.escape(head) + "*" + glob.escape(tail))):
        middle = os.path.basename(path)[len(head):len(os.path.basename(path)) - len(tail) or None]
        if middle.isdigit():
            found.append((int(middle), path))
    return sorted(found)


def read(path):
    """-> (float32 RGB in 0..1, alpha or None, dtype)"""
    import cv2
    import numpy as np

    raw = cv2.imread(path, cv2.IMREAD_UNCHANGED)
    if raw is None:
        raise RuntimeError(f"cannot read {path}")
    if raw.ndim == 2:
        raw = cv2.cvtColor(raw, cv2.COLOR_GRAY2BGR)
    scale = 65535.0 if raw.dtype == np.uint16 else 255.0
    rgb = raw[..., 2::-1].astype(np.float32) / scale
    alpha = raw[..., 3] if raw.shape[2] == 4 else None
    return np.ascontiguousarray(rgb), alpha, raw.dtype


def write(path, rgb, alpha, dtype):
    import cv2
    import numpy as np

    scale = 65535.0 if dtype == np.uint16 else 255.0
    out = (np.clip(rgb, 0, 1)[..., ::-1] * scale + 0.5).astype(dtype)
    if alpha is not None:
        out = np.dstack([out, alpha])
    ok, data = cv2.imencode(".png", out, [cv2.IMWRITE_PNG_COMPRESSION, 3])
    if not ok:
        raise RuntimeError(f"cannot encode {path}")
    partial = os.path.join(os.path.dirname(path), ".partial", os.path.basename(path))
    with open(partial, "wb") as f:
        f.write(data.tobytes())
    os.replace(partial, path)


# ---------------------------------------------------------------- the filter
def gray8(rgb):
    import numpy as np

    return np.clip((rgb * np.array(LUMA, np.float32)).sum(-1) * 255, 0, 255).astype(np.uint8)


def warp(img, ref_g, img_g, dis):
    """img moved onto the reference by optical flow -> (warped img, flow length in pixels)"""
    import cv2
    import numpy as np

    flow = dis.calc(ref_g, img_g, None)
    h, w = ref_g.shape
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    moved = cv2.remap(img, xx + flow[..., 0], yy + flow[..., 1], cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
    return moved, np.linalg.norm(flow, axis=2)


def stabilise(prev, cur, nxt, sigma=0.02, strength=0.62):
    """Edge-stopping, motion-compensated 3-tap temporal filter (after keep-warm's final.py, in display space)."""
    import cv2
    import numpy as np

    g0 = gray8(cur)
    dis = cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_FAST)
    fast = 22.0 * cur.shape[1] / 1920  # flow length (px) past which a neighbour stops counting, scaled to the width
    acc, weights = cur.copy(), np.ones(cur.shape[:2] + (1,), np.float32)
    for nb in (prev, nxt):
        if nb is None:
            continue
        moved, length = warp(nb, g0, gray8(nb), dis)
        d = cv2.GaussianBlur(np.abs(moved - cur).max(-1), (0, 0), 1.3)
        w = strength * np.exp(-(d / sigma) ** 2) * np.clip(1.4 - length / fast, 0, 1)
        w = w[..., None].astype(np.float32)
        acc += moved * w
        weights += w
    return acc / weights


def vignette(rgb, amount):
    import numpy as np

    if amount <= 0:
        return rgb
    h, w = rgb.shape[:2]
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    r = np.sqrt(((xx - w / 2) / (w * 0.62)) ** 2 + ((yy - h / 2) / (h * 0.86)) ** 2)
    return rgb * (1 - amount * np.clip(r - 0.35, 0, 1) ** 1.7)[..., None]


def grain(rgb, number, amount=0.0075):
    """Mid-tone weighted grain, the same for the same frame number."""
    import cv2
    import numpy as np

    if amount <= 0:
        return rgb
    h, w = rgb.shape[:2]
    rng = np.random.default_rng(1000 + number)
    n = rng.normal(size=(h, w, 1)).astype(np.float32) * 0.75 + rng.normal(size=(h, w, 3)).astype(np.float32) * 0.25
    n = cv2.GaussianBlur(n, (0, 0), 0.55) * 1.6
    if n.ndim == 2:
        n = n[..., None]
    lum = rgb.mean(-1, keepdims=True)
    return np.clip(rgb + n * amount * (0.35 + 1.3 * np.sqrt(np.clip(lum * (1 - lum), 0, 1))), 0, 1)


# ---------------------------------------------------------------- the job
def job(task):
    prev_path, path, next_path, out, number, opt = task
    import cv2

    cv2.setNumThreads(1)
    cur, alpha, dtype = read(path)
    x = cur
    if opt["stabilise"]:
        prev = read(prev_path)[0] if prev_path else None
        nxt = read(next_path)[0] if next_path else None
        x = stabilise(prev, cur, nxt, opt["sigma"], opt["strength"])
    x = grain(vignette(x, opt["vignette"]), number, opt["grain"])
    write(out, x, alpha, dtype)
    return number


def finish(frames, out, pattern="f_%04d.png", cuts=(), workers=6, **settings):
    opt = {"pattern": pattern, "cuts": sorted(int(c) for c in cuts), "stabilise": True, "sigma": 0.02, "strength": 0.62,
           "grain": 0.0075, "vignette": 0.0, **settings}
    files = frame_files(frames, pattern)
    if not files:
        raise RuntimeError(f"no frames matching {pattern} in {frames}")
    os.makedirs(os.path.join(out, ".partial"), exist_ok=True)
    receipt = os.path.join(out, "finish.json")
    if os.path.exists(receipt):
        with open(receipt, encoding="utf-8") as f:
            old = json.load(f)
        if old != opt:
            print(f"{out} was finished with other settings {old}; use another OUT or delete it", file=sys.stderr)
            return 2
    else:
        with open(receipt, "w", encoding="utf-8") as f:
            json.dump(opt, f, indent=1)
    cut = set(opt["cuts"])
    tasks, kept = [], 0
    for i, (number, path) in enumerate(files):
        target = os.path.join(out, os.path.basename(path))
        prev_path = files[i - 1][1] if i > 0 and number not in cut else None
        next_path = files[i + 1][1] if i + 1 < len(files) and files[i + 1][0] not in cut else None
        # kept only if newer than its frame and the neighbours it blends: frames rendered again are finished again
        if png_size(target) is not None and os.path.getmtime(target) >= max(os.path.getmtime(p) for p in (prev_path, path, next_path) if p):
            kept += 1
            continue
        tasks.append((prev_path, path, next_path, target, number, opt))
    start = time.monotonic()
    with ProcessPoolExecutor(max(1, workers)) as pool:
        for k, _ in enumerate(pool.map(job, tasks, chunksize=4)):
            if k % 120 == 0:
                print(f"finish {k}/{len(tasks)} {time.monotonic() - start:.0f}s", file=sys.stderr, flush=True)
    print(json.dumps({"frames": len(files), "finished": len(tasks), "kept": kept, "seconds": round(time.monotonic() - start, 1), "out": out}))
    return 0


# ---------------------------------------------------------------- selftest
def _boil_sequence(folder, count=9, noise=0.008, size=(192, 108)):
    """A textured picture sliding right 2 px a frame, with fresh noise on every frame (the boil), as 8-bit PNGs."""
    import cv2
    import numpy as np

    rng = np.random.default_rng(5)
    w, h = size
    base = cv2.GaussianBlur(rng.random((h, w * 2, 3)).astype(np.float32), (0, 0), 3) * 0.6 + 0.2
    clean = []
    for k in range(count):
        frame = base[:, 40 - 2 * k:40 - 2 * k + w] if 40 - 2 * k >= 0 else base[:, :w]
        clean.append(frame)
        noisy = np.clip(frame + rng.normal(0, noise, frame.shape).astype(np.float32), 0, 1)
        cv2.imwrite(os.path.join(folder, f"f_{k + 1:04d}.png"), (noisy[..., ::-1] * 255 + 0.5).astype(np.uint8))
    return clean


def selftest():
    import tempfile

    import numpy as np

    with tempfile.TemporaryDirectory() as tmp:
        src, out = os.path.join(tmp, "src"), os.path.join(tmp, "out")
        os.makedirs(src)
        clean = _boil_sequence(src)
        assert [n for n, _ in frame_files(src, "f_%04d.png")] == list(range(1, 10))
        # 1. the filter brings a boiling frame closer to the clean one, without blurring it
        assert finish(src, out, workers=2, grain=0) == 0
        k = 4
        raw = read(os.path.join(src, f"f_{k + 1:04d}.png"))[0]
        fin = read(os.path.join(out, f"f_{k + 1:04d}.png"))[0]
        err_raw, err_fin = np.abs(raw - clean[k]).mean(), np.abs(fin - clean[k]).mean()
        assert err_fin < 0.8 * err_raw, (err_raw, err_fin)
        # 2. a second run with the same settings finishes nothing; other settings are refused
        assert finish(src, out, workers=2, grain=0) == 0
        assert finish(src, out, workers=2, grain=0.01) == 2
        # 3. a cut keeps the frames on either side apart: a white frame after a cut stays pure white
        import cv2

        cut_src, cut_out = os.path.join(tmp, "cut"), os.path.join(tmp, "cut_out")
        os.makedirs(cut_src)
        for k, v in enumerate((0, 0, 255, 255)):
            cv2.imwrite(os.path.join(cut_src, f"f_{k + 1:04d}.png"), np.full((36, 64, 3), v, np.uint8))
        assert finish(cut_src, cut_out, cuts=[3], workers=1, grain=0) == 0
        assert read(os.path.join(cut_out, "f_0003.png"))[0].min() == 1.0 and read(os.path.join(cut_out, "f_0002.png"))[0].max() == 0.0
        # 4. grain is fixed by the frame number and its size follows --grain; alpha passes through
        a = np.full((40, 60, 3), 0.5, np.float32)
        g1, g2, g3 = grain(a, 7), grain(a, 7), grain(a, 8)
        assert np.array_equal(g1, g2) and not np.array_equal(g1, g3) and 0.003 < np.abs(g1 - a).mean() < 0.02
        rgba = np.dstack([np.full((20, 30, 3), 128, np.uint8), np.full((20, 30), 77, np.uint8)])
        alpha_src, alpha_out = os.path.join(tmp, "alpha"), os.path.join(tmp, "alpha_out")
        os.makedirs(alpha_src)
        for k in (1, 2):
            cv2.imwrite(os.path.join(alpha_src, f"f_{k:04d}.png"), rgba)
        assert finish(alpha_src, alpha_out, workers=1) == 0
        back = cv2.imread(os.path.join(alpha_out, "f_0002.png"), cv2.IMREAD_UNCHANGED)
        assert back.shape == (20, 30, 4) and (back[..., 3] == 77).all()
        # 5. a frame cut short in OUT is finished again
        target = os.path.join(out, "f_0005.png")
        data = open(target, "rb").read()
        open(target, "wb").write(data[:len(data) // 2])
        assert finish(src, out, workers=1, grain=0) == 0 and png_size(target) is not None
        # 6. a frame rendered again is finished again with both its neighbours; the rest are kept
        stamp = {n: os.path.getmtime(os.path.join(out, f"f_{n:04d}.png")) for n in range(1, 10)}
        later = max(stamp.values()) + 10
        os.utime(os.path.join(src, "f_0007.png"), (later, later))
        assert finish(src, out, workers=1, grain=0) == 0
        again = {n for n in range(1, 10) if os.path.getmtime(os.path.join(out, f"f_{n:04d}.png")) != stamp[n]}
        assert again == {6, 7, 8}, again
    print(f"finish selftest ok: boil error {err_raw:.4f} -> {err_fin:.4f}")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("frames", nargs="?")
    ap.add_argument("out", nargs="?")
    ap.add_argument("--pattern", default="f_%04d.png")
    ap.add_argument("--cuts", default="", help="comma-separated first frame numbers of new shots (not blended across)")
    ap.add_argument("--no-stabilise", action="store_true", help="grain and vignette only")
    ap.add_argument("--sigma", type=float, default=0.02, help="difference (0..1) past which a neighbour stops counting")
    ap.add_argument("--strength", type=float, default=0.62, help="weight of a neighbour that agrees fully")
    ap.add_argument("--grain", type=float, default=0.0075, help="grain amount, 0 for none")
    ap.add_argument("--vignette", type=float, default=0.0, help="corner darkening, 0 for none (0.3 is strong)")
    ap.add_argument("--workers", type=int, default=max(1, min(6, (os.cpu_count() or 2) - 2)))
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest or a.frames == "selftest":
        return selftest()
    if not (a.frames and a.out):
        ap.error("give FRAMES and OUT")
    if os.path.abspath(a.frames) == os.path.abspath(a.out):
        ap.error("OUT must be another folder than FRAMES")
    cuts = [int(c) for c in a.cuts.split(",") if c.strip()]
    sys.exit(finish(a.frames, a.out, a.pattern, cuts, a.workers, stabilise=not a.no_stabilise, sigma=a.sigma,
                    strength=a.strength, grain=a.grain, vignette=a.vignette))


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    main()
