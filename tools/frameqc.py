"""Check a folder of rendered frames before anyone looks at them: missing or damaged frames, fireflies, blown-out white,
black frames, sudden jumps that are not cuts, and (with --flicker) how much the picture boils between frames.

    python tools/frameqc.py FRAMES [--pattern f_%04d.png] [--size 1920x1080] [--cuts 241,577] [--max-hot 50]
                            [--flicker] [--text] [--workers 6] [--issues <abs path>]
    python tools/frameqc.py --selftest

After keep-warm's qc.py and flicker.py. Per frame, at full size:
- fireflies: pixels brighter than the 5x5 median by more than 0.45 (of 1) and by at least 21 grey levels than any pixel
  within 30 px that is not itself such a pixel (sky through leaves has a larger opening of sky near it);
- clipped: pixels at pure white in every channel;
- mean brightness (a frame under 0.01 is black).
Over the sequence, on a 240-pixel-wide grey copy:
- pops, away from the cuts in --cuts (first frame numbers of new shots): a jump, a step over 2.2 times the steps beside
  it plus 0.6 levels (keep-warm's rule), and a flash, one frame that differs from both neighbours by over 1.5 times what
  they differ from each other plus 0.6 levels (a light that blinks, a part that pops in for a frame);
- with --flicker, the motion-compensated residual (8-bit levels, median per frame) between neighbouring frames, after
  the next frame is warped onto the current one by optical flow: the denoiser's boil. To see what tools/finish.py
  takes out, compare the render with a `finish.py --grain 0` copy (grain changes every frame on purpose and reads as
  flicker here: 1.1 levels at the default amount). It has no pass mark.
Frozen frames are measured on the finished cut by stillness.py, not here.

Fails (exit 1) on: a gap in the frame numbers (the step is the smallest gap, so a --step 3 preview passes), a damaged or
unreadable PNG, a frame of another size (than --size, or than the first frame), or more than --max-hot fireflies in a
frame. Black frames, clipped white and pops are warnings: fades and suns are allowed, so look at the frames they name.
Prints a JSON report (--text: a few lines). --issues also writes Blueprint findings to an absolute path.
A missing folder or a folder with no matching frames exits 2. Needs numpy and opencv-python.
"""
import argparse
import hashlib
import json
import math
import os
import sys
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timezone
from functools import reduce
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from finish import frame_files, gray8, read, warp  # noqa: E402
from longrender import png_size  # noqa: E402

HOT, SMALL_W = 0.45, 240
RING_SIZE, RING_MARGIN = 61, 21  # px across, grey levels (of 255)


def issue(check, severity, message, ids, data):
    """Use the check and its identifiers to give each finding a stable key."""
    identity = json.dumps([check, *ids], ensure_ascii=False, separators=(",", ":"))
    key = hashlib.sha1(identity.encode("utf-8")).hexdigest()[:12]
    return dict(key=key, check=check, severity=severity, message=message, data=data)


def write_issues(path, source, findings):
    """Write a Blueprint findings file from a CLI option."""
    if not isinstance(path, (str, Path)) or not Path(path).is_absolute():
        raise SystemExit("error: give an absolute path for the issues file")
    report = dict(schema="blueprint/issues@1", source=source,
                  generated=datetime.now(timezone.utc).isoformat(), issues=findings)
    try:
        Path(path).write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    except OSError as exc:
        raise SystemExit(f"error: cannot write issues file: {exc}") from exc


def listed_issues(check, messages):
    """Turn an existing list of plain-text findings into one error per line."""
    seen = {}
    findings = []
    for message in messages:
        occurrence = seen.get(message, 0) + 1
        seen[message] = occurrence
        findings.append(issue(check, "error", message, (message, occurrence), {}))
    return findings


def firefly_mask(g, g8):
    """Hot pixels that are also brighter than everything near them that is not itself a hot pixel.

    Sky seen through leaves is hot against its 5x5 median, but a larger opening of the same sky lies close by; a
    firefly, or a burst of them, has nothing as bright around it once the hot pixels are taken out (2026-12-19: the
    courtyard film's 165 failing frames came down to none, and 59-60 of 60 specks were still found, also when crowded)."""
    import cv2
    import numpy as np

    median = cv2.medianBlur(g8, 5)
    hot = g - median.astype(np.float32) / 255 > HOT
    if hot.any():
        clean = np.where(hot, median, g8)  # the hot pixels out, so specks in a burst do not hide one another
        peak = cv2.dilate(clean, np.ones((RING_SIZE, RING_SIZE), dtype=np.uint8))
        hot &= cv2.subtract(g8, peak) >= RING_MARGIN
    return hot


def stats(path):
    """One frame -> (size or None, mean, hot pixels, clipped pixels, small grey copy)"""
    import cv2
    import numpy as np

    cv2.setNumThreads(1)
    size = png_size(path)
    if size is None:
        return None, 0.0, 0, 0, None
    rgb = read(path)[0]
    g = rgb.mean(-1)
    g8 = np.clip(g * 255, 0, 255).astype(np.uint8)
    hot = int(firefly_mask(g, g8).sum())
    clipped = int((rgb >= 254.5 / 255).all(-1).sum())
    h = max(1, round(SMALL_W * rgb.shape[0] / rgb.shape[1]))
    small = cv2.resize(g, (SMALL_W, h), interpolation=cv2.INTER_AREA)
    return size, float(g.mean()), hot, clipped, small


def residual(pair):
    """Median motion-compensated difference (8-bit levels) between two neighbouring frames, at up to 960 px wide."""
    import cv2
    import numpy as np

    cv2.setNumThreads(1)
    a, b = (read(p)[0] for p in pair)
    if a.shape != b.shape:
        return None
    if a.shape[1] > 960:
        size = (960, round(960 * a.shape[0] / a.shape[1]))
        a, b = (cv2.resize(x, size, interpolation=cv2.INTER_AREA) for x in (a, b))
    dis = cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_MEDIUM)
    moved, _ = warp(b, gray8(a), gray8(b), dis)
    return float(np.median(np.abs(moved - a).mean(-1)) * 255)


def pops(diff, skip, numbers, cuts):
    """Frames that stand out from their neighbours, away from cuts. diff[i]: frame i against i-1; skip[i]: frame i+1 against
    i-1. A jump is a step that is much bigger than the steps beside it (keep-warm's rule); a flash is one frame unlike both
    neighbours while they agree with each other (a light that blinks, a part that pops in for one frame)."""
    near_cut = {i for i, n in enumerate(numbers) for c in cuts if c - 1 <= n <= c + 1}
    out = []
    for i in range(1, len(diff) - 1):
        if i in near_cut or i - 1 in near_cut or i + 1 in near_cut:
            continue
        if min(diff[i], diff[i + 1]) > 1.5 * skip[i] + 0.6:
            out.append({"frame": numbers[i], "kind": "flash", "jump": round(min(diff[i], diff[i + 1]), 2), "around": round(skip[i], 2)})
        elif i >= 2:
            around = (diff[i - 1] + diff[i + 1]) / 2
            if diff[i] > 2.2 * around + 0.6:
                out.append({"frame": numbers[i], "kind": "jump", "jump": round(diff[i], 2), "around": round(around, 2)})
    return out


def check(folder, pattern="f_%04d.png", size=None, cuts=(), max_hot=50, flicker=False, workers=6, findings=None):
    import numpy as np

    files = frame_files(folder, pattern)
    if not files:
        return {"folder": folder, "frames": 0, "fail": [f"no frames matching {pattern}"], "warn": []}
    numbers = [n for n, _ in files]
    step = reduce(math.gcd, [b - a for a, b in zip(numbers, numbers[1:])], 0) or 1
    gaps = [n for n in range(numbers[0], numbers[-1] + 1, step) if n not in set(numbers)]
    with ProcessPoolExecutor(max(1, workers)) as pool:
        rows = list(pool.map(stats, [p for _, p in files], chunksize=8))
    want = tuple(size) if size else next((r[0] for r in rows if r[0]), None)
    damaged = [n for n, r in zip(numbers, rows) if r[0] is None]
    other = [n for n, r in zip(numbers, rows) if r[0] and r[0] != want]
    mean = np.array([r[1] for r in rows])
    hot = np.array([r[2] for r in rows])
    clipped = np.array([r[3] for r in rows])
    small = [r[4] for r in rows]
    def d(a, b):
        return float(np.abs(a - b).mean() * 255) if a is not None and b is not None and a.shape == b.shape else 0.0

    diff = [0.0] + [d(small[i], small[i - 1]) for i in range(1, len(small))]
    skip = [0.0] + [d(small[i + 1], small[i - 1]) for i in range(1, len(small) - 1)] + [0.0]
    report = {"folder": folder, "frames": len(files), "first": numbers[0], "last": numbers[-1], "step": step, "size": want,
              "gaps": gaps, "damaged": damaged, "other_size": other,
              "fireflies": {"median": int(np.median(hot)), "max": int(hot.max()), "at": numbers[int(hot.argmax())],
                            "over_limit": [n for n, h in zip(numbers, hot) if h > max_hot]},
              "clipped": {"max": int(clipped.max()), "at": numbers[int(clipped.argmax())]},
              "brightness": {"min": round(float(mean.min()), 4), "max": round(float(mean.max()), 4)},
              "black": [n for n, m, r in zip(numbers, mean, rows) if r[0] and m < 0.01],
              "pops": pops(diff, skip, numbers, list(cuts))}
    if flicker:
        pairs = [(files[i][1], files[i + 1][1]) for i in range(len(files) - 1)
                 if files[i + 1][0] not in set(cuts) and rows[i][0] and rows[i + 1][0] == rows[i][0]]
        with ProcessPoolExecutor(max(1, workers)) as pool:
            res = [r for r in pool.map(residual, pairs, chunksize=4) if r is not None]
        if res:
            worst = sorted(zip(res, [os.path.basename(p[0]) for p in pairs]), reverse=True)[:5]
            report["flicker"] = {"median": round(float(np.median(res)), 3), "p90": round(float(np.percentile(res, 90)), 3),
                                 "worst": [[name, round(v, 3)] for v, name in worst]}
    fail, warn = [], []

    def add(check_name, severity, message, frames, **data):
        (fail if severity == "error" else warn).append(message)
        if findings is not None:
            findings.append(issue(check_name, severity, message, frames, dict(frames=frames, **data)))

    if gaps:
        add("gap", "error", f"{len(gaps)} frames missing (first {gaps[0]})", gaps)
    if damaged:
        add("damaged", "error", f"{len(damaged)} damaged or unreadable (first {damaged[0]})", damaged)
    if other:
        add("size", "error", f"{len(other)} frames not {want[0]}x{want[1]} (first {other[0]})", other, size=want)
    if report["fireflies"]["over_limit"]:
        hot_report = report["fireflies"]
        add("fireflies", "error", f"{len(hot_report['over_limit'])} frames over {max_hot} fireflies (worst {hot_report['at']}: {hot_report['max']})",
            hot_report["over_limit"], limit=max_hot, worst=hot_report["at"], max=hot_report["max"])
    if report["black"]:
        add("black", "warning", f"{len(report['black'])} black frames (first {report['black'][0]})", report["black"])
    if want and report["clipped"]["max"] > 0.01 * want[0] * want[1]:
        clipped_report = report["clipped"]
        add("clipped", "warning", f"clipped white over 1% of frame {clipped_report['at']} ({clipped_report['max']} px)",
            [clipped_report["at"]], pixels=clipped_report["max"])
    if report["pops"]:
        add("pops", "warning", f"{len(report['pops'])} pops (first {report['pops'][0]['frame']})",
            [pop["frame"] for pop in report["pops"]], pops=report["pops"])
    report.update(fail=fail, warn=warn)
    return report


# ---------------------------------------------------------------- selftest
def selftest():
    import subprocess
    import tempfile

    import cv2
    import numpy as np

    rng = np.random.default_rng(3)
    with tempfile.TemporaryDirectory() as tmp:
        base = cv2.GaussianBlur(rng.random((90, 400, 3)).astype(np.float32), (0, 0), 3) * 0.5 + 0.25

        def put(n, img):
            cv2.imwrite(os.path.join(tmp, f"f_{n:04d}.png"), (np.clip(img, 0, 1)[..., ::-1] * 255 + 0.5).astype(np.uint8))

        frames = {n: base[:, 3 * n:3 * n + 160].copy() for n in range(1, 21)}
        for k in range(60):  # 60 fireflies on frame 8, some close together: a burst must not hide itself
            frames[8][rng.integers(2, 88), rng.integers(2, 158)] = 1.0
        frames[12] = frames[12] * 0.25  # a light switches off for one frame: a flash
        for n in range(18, 21):
            frames[n] = frames[n] * 0.5  # the light dims from frame 18 on and stays dim: a jump
        frames[15] = np.ones_like(frames[15])  # first frame of a new shot, all white: a cut, not a pop
        for n, img in frames.items():
            put(n, img)
        r = check(tmp, cuts=[15], workers=2, flicker=True)
        assert r["frames"] == 20 and r["step"] == 1 and not r["gaps"] and not r["damaged"], r
        assert r["fireflies"]["at"] == 8 and r["fireflies"]["max"] >= 55 and r["fireflies"]["over_limit"] == [8], r["fireflies"]
        assert [(p["frame"], p["kind"]) for p in r["pops"]] == [(12, "flash"), (18, "jump")], r["pops"]
        assert r["clipped"]["at"] == 15 and any("clipped" in w for w in r["warn"]), r
        assert "flicker" in r and r["flicker"]["median"] < 3, r.get("flicker")
        assert len(r["fail"]) == 1 and "fireflies" in r["fail"][0], r["fail"]
        # a damaged frame, a gap and a frame of another size fail
        data = open(os.path.join(tmp, "f_0003.png"), "rb").read()
        open(os.path.join(tmp, "f_0003.png"), "wb").write(data[:len(data) // 2])
        os.remove(os.path.join(tmp, "f_0005.png"))
        put(6, cv2.resize(frames[6], (80, 45)))
        put(20, np.zeros_like(frames[20]))
        findings = []
        r = check(tmp, cuts=[15], workers=2, findings=findings)
        assert r["damaged"] == [3] and r["gaps"] == [5] and r["other_size"] == [6] and len(r["fail"]) == 4, r
        assert {row["check"] for row in findings} == {"gap", "damaged", "size", "fireflies", "black", "clipped", "pops"}, findings
        issues_path = Path(tmp) / "issues.json"
        cmd = [sys.executable, os.path.abspath(__file__)]
        result = subprocess.run(cmd + [tmp, "--issues", str(issues_path), "--cuts", "15", "--workers", "1"],
                                capture_output=True, text=True, encoding="utf-8")
        report = json.loads(issues_path.read_text(encoding="utf-8"))
        assert result.returncode == 1 and json.loads(result.stdout)["fail"] == r["fail"], result
        assert report["schema"] == "blueprint/issues@1" and report["source"] == "frameqc", report
        assert json.loads(json.dumps(findings)) == report["issues"], report
        empty = Path(tmp) / "empty"
        empty.mkdir()
        for folder in (empty, empty / "missing"):
            result = subprocess.run(cmd + [str(folder)], capture_output=True, text=True, encoding="utf-8")
            assert result.returncode == 2 and not result.stdout and result.stderr.startswith("error: "), result
            assert "Traceback" not in result.stderr, result
        # a --step 3 preview has no gaps
        step = os.path.join(tmp, "step")
        os.makedirs(step)
        for n in (1, 4, 7, 10):
            cv2.imwrite(os.path.join(step, f"f_{n:04d}.png"), (frames[n] * 255).astype(np.uint8))
        r = check(step, workers=1)
        assert r["step"] == 3 and not r["gaps"] and not r["fail"], r
        # Sky through a dark canopy: an opening along the top, and 30 single-pixel gaps of the same sky under it.
        leaves = base[:, :160] * 0.4
        leaves[:10] = (0.68, 0.76, 0.86)
        leaves[16:40:5, 7:150:26] = (0.68, 0.76, 0.86)
        put(21, leaves)
        found = stats(os.path.join(tmp, "f_0021.png"))[2]
        assert found == 0, found
    print("frameqc selftest ok")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("frames", nargs="?")
    ap.add_argument("--pattern", default="f_%04d.png")
    ap.add_argument("--size", help="WxH every frame must have (default: that of the first frame)")
    ap.add_argument("--cuts", default="", help="comma-separated first frame numbers of new shots")
    ap.add_argument("--max-hot", type=int, default=50, help="fireflies allowed in one frame (default 50)")
    ap.add_argument("--flicker", action="store_true", help="also measure the motion-compensated residual (slower)")
    ap.add_argument("--text", action="store_true", help="a short summary instead of the JSON report")
    ap.add_argument("--issues", help="absolute path to write a Blueprint findings file")
    ap.add_argument("--workers", type=int, default=max(1, min(6, (os.cpu_count() or 2) - 2)))
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest or a.frames == "selftest":
        return selftest()
    if not a.frames:
        ap.error("give the frames folder")
    size = tuple(int(v) for v in a.size.lower().split("x")) if a.size else None
    cuts = [int(c) for c in a.cuts.split(",") if c.strip()]
    if not os.path.isdir(a.frames):
        print(f"error: frames folder does not exist: {a.frames}", file=sys.stderr)
        sys.exit(2)
    findings = [] if a.issues else None
    r = check(a.frames, a.pattern, size, cuts, a.max_hot, a.flicker, a.workers, findings)
    if not r["frames"]:
        print(f"error: {a.frames}: {r['fail'][0]}", file=sys.stderr)
        sys.exit(2)
    if a.text:
        print(f"{r['folder']}: {r['frames']} frames, step {r.get('step')}, size {r.get('size')}")
        if "fireflies" in r:
            print(f"  fireflies median {r['fireflies']['median']} max {r['fireflies']['max']} (frame {r['fireflies']['at']}); "
                  f"brightness {r['brightness']['min']}..{r['brightness']['max']}; pops {len(r['pops'])}")
        if "flicker" in r:
            print(f"  flicker median {r['flicker']['median']} p90 {r['flicker']['p90']} levels; worst {r['flicker']['worst'][:3]}")
        for line in r["fail"]:
            print("  FAIL", line)
        for line in r["warn"]:
            print("  warn", line)
    else:
        print(json.dumps(r, indent=1, ensure_ascii=False))
    if a.issues:
        write_issues(a.issues, "frameqc", findings)
    sys.exit(1 if r["fail"] else 0)


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    main()
