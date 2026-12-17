"""A camera move taken from a reference clip, put into a house: the path, the turns and the lens that the
`video-to-blender` skill recovered from one shot (camera_solve.json), started or ended at one of the house's own shots.

    blender -b --factory-startup --python-exit-code 1 -P tools/refcam.py -- --solve <abs>/camera_solve.json \
        --out blueprint-out/apartment/refmove --scale 0.4 --stills 0,2.5,5 --cpu \
        houses/apartment/build.py living --samples 32 --res 960x540

Everything after the options is the build's own command line with ONE shot: its light, its exposure and its camera's
place are kept, its still is skipped. The move starts where that camera stands, facing the same way (`--anchor end`:
it ends there, which suits a film that lands on an approved framing); `--at x,y,z` and `--yaw` (degrees, 0 looks along
+Y, left is positive) place it anywhere else. The move is turned and scaled as one piece, so what the eye reads as "that
camera" (its turns against its travel) stays: `--scale` is how many metres the house gets for each metre of the
reference, `--seconds` the new length (default: the reference's own), `--lens` another lens.

What it prints, before anything is rendered:
- REFCAM: length, travel, peak speed and peak turn after scaling. A walk is about 1.4 m/s.
- MATCH: the reference's own tracked points, carried along with the move, seen through the new camera, against where
  they were in the clip (median px at the clip's size). Over 3 px the transfer is wrong and it stops. This says the move
  is the reference's, not that the house looks like the reference. Skipped with `--lens`, which changes the framing.
- CLEARANCE: frames where the path goes through something or passes nearer than `--clear` (0.45 m) to it, with the
  object's name, and frames with over 35 % of the picture nearer than 0.8 m. It stops before rendering unless `--force`:
  lower `--scale`, move `--at`, or move the thing. Parts still flying in during a build are not known here.

`--stills 0,2.5` renders those seconds and writes compare.jpg: the clip's frame on the left, the house on the right.
Without it every `--step`th frame (of `--from`..`--to` seconds) goes to <out>/f_####.png and a stopped render resumes. `--no-render` only sets the
scene up, which is how the browser preview takes it (SKILL.md step 9):

    blender -b --factory-startup --python-exit-code 1 -P tools/webpreview.py -- --out <abs>/preview.html \
        tools/refcam.py --solve ... --out ... --no-render houses/apartment/build.py living

A film.py that mixes this move with its own takes it as a function: `refcam.Move(refcam.load(path), at, yaw, scale,
seconds).at(t)` gives (location, quaternion, lens in mm on a 36 mm wide sensor) at t seconds.

camera_solve.json needs: fps, width, height, focal_mm (36 mm wide sensor), cam [{frame, loc, rot}] in metres with Z up
and rot the camera's axes as columns; points and check (tracked pixels) for MATCH; video and start_frame for compare.jpg.

`--selftest` checks the transfer and the clearance on a made-up move: no GPU, no assets, no clip.
"""
import argparse
import bisect
import json
import math
import os
import runpy
import statistics
import subprocess
import sys

import bpy
from bpy_extras.object_utils import world_to_camera_view
from mathutils import Matrix, Quaternion, Vector

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import lookkit  # noqa: E402


def load(path):
    with open(path, encoding="utf-8") as f:
        d = json.load(f)
    missing = [k for k in ("fps", "width", "height", "focal_mm", "cam") if k not in d]
    if missing or len(d["cam"]) < 2 or "rot" not in d["cam"][0]:
        raise SystemExit(f"refcam: {path} is not a full solve (missing {missing or 'cam poses'}); run video-to-blender's "
                         "solve_camera.py again")
    return d


def heading(rot):
    """Degrees from +Y, left positive, of where a camera looks."""
    f = rot @ Vector((0, 0, -1))
    return math.degrees(math.atan2(-f.x, f.y))


class Move:
    """The reference's move in the house's metres. `at` is where the camera stands at the anchor and `yaw` where it faces."""

    def __init__(self, solve, at, yaw=0.0, scale=1.0, seconds=None, anchor="start", lens=None):
        self.frames = [k["frame"] for k in solve["cam"]]
        self.fps = solve["fps"]
        self.span = (self.frames[-1] - self.frames[0]) / self.fps
        self.seconds = seconds or self.span
        self.lens = lens or solve["focal_mm"]
        loc = [Vector(k["loc"]) for k in solve["cam"]]
        quat = [Matrix(k["rot"]).to_quaternion() for k in solve["cam"]]
        i = -1 if anchor == "end" else 0
        turn = Quaternion((0, 0, 1), math.radians(yaw - heading(quat[i])))
        self.matrix = Matrix.Translation(at) @ turn.to_matrix().to_4x4() @ Matrix.Scale(scale, 4) @ Matrix.Translation(-loc[i])
        self.loc = [self.matrix @ p for p in loc]
        self.quat = [turn @ q for q in quat]
        for a, b in zip(self.quat, self.quat[1:]):
            if a.dot(b) < 0:
                b.negate()

    def ref_frame(self, t):
        return self.frames[0] + min(max(t / self.seconds, 0.0), 1.0) * (self.frames[-1] - self.frames[0])

    def at(self, t):
        return self.at_frame(self.ref_frame(t))

    def at_frame(self, f):
        """Cubic through the solved frames: straight lines between them would jerk at each one."""
        fr, n = self.frames, len(self.frames)
        i = min(max(bisect.bisect_right(fr, f) - 1, 0), n - 2)
        h = fr[i + 1] - fr[i]
        u = (f - fr[i]) / h

        def cubic(v):
            def slope(k):
                a, b = max(k - 1, 0), min(k + 1, n - 1)
                return (v[b] - v[a]) * (h / (fr[b] - fr[a]))
            return (v[i] * (2 * u ** 3 - 3 * u * u + 1) + slope(i) * (u ** 3 - 2 * u * u + u)
                    + v[i + 1] * (3 * u * u - 2 * u ** 3) + slope(i + 1) * (u ** 3 - u * u))

        q = Quaternion(cubic([Vector(q) for q in self.quat]))
        q.normalize()
        return cubic(self.loc), q, self.lens


def key(scene, move, fps, base=None):
    """A camera keyed on every frame of the move, made the scene's camera."""
    cd = base.data.copy() if base else bpy.data.cameras.new("refcam")
    cd.name, cd.sensor_fit, cd.sensor_width, cd.lens, cd.shift_x, cd.shift_y = "refcam", "HORIZONTAL", 36, move.lens, 0, 0
    cam = bpy.data.objects.new("refcam", cd)
    scene.collection.objects.link(cam)
    cam.rotation_mode = "QUATERNION"
    scene.render.fps = max(1, math.ceil(fps - 1e-3))
    scene.render.fps_base = scene.render.fps / fps
    scene.frame_start, scene.frame_end = 1, max(2, 1 + round(move.seconds * fps))
    for f in range(1, scene.frame_end + 1):
        cam.location, cam.rotation_quaternion, _ = move.at((f - 1) / fps)
        cam.keyframe_insert("location", frame=f)
        cam.keyframe_insert("rotation_quaternion", frame=f)
    scene.camera = cam
    return cam


def describe(move, fps):
    n = max(2, 1 + round(move.seconds * fps))
    p = [move.at(i / fps) for i in range(n)]
    step = [(b[0] - a[0]).length for a, b in zip(p, p[1:])]
    turn = [math.degrees(2 * math.acos(min(1.0, abs(a[1].dot(b[1]))))) for a, b in zip(p, p[1:])]
    print(f"REFCAM: {move.seconds:.2f} s, {sum(step):.2f} m, peak {max(step) * fps:.2f} m/s, peak turn {max(turn) * fps:.1f} deg/s, "
          f"lens {move.lens:.1f} mm, height {min(q[0].z for q in p):.2f}-{max(q[0].z for q in p):.2f} m", flush=True)
    for name, (loc, q, _) in (("from", p[0]), ("to", p[-1])):
        print(f"  {name} {loc.x:.2f},{loc.y:.2f},{loc.z:.2f} facing {heading(q):.1f}", flush=True)


def match(scene, cam, solve, move):
    """Worst median distance, in pixels of the clip, between the carried points seen by `cam` and the tracked pixels."""
    W, H, worst = solve["width"], solve["height"], None
    r = scene.render
    tall = (r.resolution_y * r.pixel_aspect_y) / (r.resolution_x * r.pixel_aspect_x)  # the render may have another shape
    held = cam.animation_data.action
    cam.animation_data.action = None  # pose it on the solved frames, which fall between the film's
    for c in solve.get("check", []):
        cam.location, cam.rotation_quaternion, _ = move.at_frame(c["frame"])
        bpy.context.view_layer.update()
        e = []
        for j, x, y in c["obs"]:
            q = world_to_camera_view(scene, cam, move.matrix @ Vector(solve["points"][j]))
            e.append(math.hypot((q.x - 0.5) * W - (x - W / 2), (0.5 - q.y) * tall * W - (y - H / 2)))
        if e:
            worst = max(worst or 0.0, statistics.median(e))
    cam.animation_data.action = held
    scene.frame_set(scene.frame_start)
    print("MATCH: not checked, the solve has no tracked pixels" if worst is None else
          f"MATCH: {worst:.2f} px {'OK' if worst <= 3 else 'FAILED'}", flush=True)
    return worst


def clearance(scene, cam, clear, every=3):
    """{what: [first second, last second, worst value]}: through a thing, nearer than `clear` to it, a frame filled by near things."""
    fps = scene.render.fps / scene.render.fps_base
    around = [Vector((x, y, z)).normalized() for x in (-1, 0, 1) for y in (-1, 0, 1) for z in (-1, 0, 1) if (x, y, z) != (0, 0, 0)]
    found, prev = {}, None

    def note(what, t, value, worse=min):
        t0, _, v = found.get(what, (t, t, value))
        found[what] = (t0, t, worse(v, value))

    for f in range(scene.frame_start, scene.frame_end + 1):
        scene.frame_set(f)
        dg, mw = bpy.context.evaluated_depsgraph_get(), cam.matrix_world.copy()
        org, t = mw.translation.copy(), (f - 1) / fps
        if prev is not None and (org - prev).length > 1e-6:
            hit = scene.ray_cast(dg, prev, (org - prev).normalized(), distance=(org - prev).length)
            if hit[0]:
                note(f"goes through {hit[4].name}", t, 0.0)
        prev = org
        if (f - 1) % every and f != scene.frame_end:
            continue
        for h in (scene.ray_cast(dg, org, d, distance=clear) for d in around):
            if h[0]:
                note(f"near {h[4].name}", t, (h[1] - org).length)
        tr, br, bl, _ = cam.data.view_frame(scene=scene)
        grid = [(mw.to_3x3() @ (bl + (br - bl) * ((i + .5) / 16) + (tr - br) * ((j + .5) / 9))).normalized() for i in range(16) for j in range(9)]
        share = sum(scene.ray_cast(dg, org, d, distance=0.8)[0] for d in grid) / len(grid)
        if share > 0.35:
            note("frame filled from nearer than 0.8 m", t, share, max)
    scene.frame_set(scene.frame_start)
    print(f"CLEARANCE: {len(found)} offences", flush=True)
    for what, (t0, t1, v) in sorted(found.items(), key=lambda kv: (not kv[0].startswith("goes"), kv[1][0]))[:20]:
        size = "" if what.startswith("goes") else f", {v:.0%}" if what.startswith("frame") else f", {v:.2f} m"
        print(f"  {t0:6.2f}-{t1:.2f} s  {what}{size}", flush=True)
    return found


def compare(solve, pairs, out):
    """The clip's frame beside the house's still, one row a moment."""
    if not os.path.exists(solve.get("video", "")):
        return print("compare.jpg: skipped, the clip is not where the solve says", flush=True)
    cmd, graph = [os.environ.get("FFMPEG", "ffmpeg"), "-v", "error", "-y"], ""
    for n, (f, png) in enumerate(pairs):
        cmd += ["-ss", f"{max(0.0, solve.get('start_frame', 0) + f - 1) / solve['fps']:.4f}", "-i", solve["video"], "-i", png]
        graph += f"[{2 * n}:v]scale=960:540:force_original_aspect_ratio=decrease,pad=960:540:-1:-1,setsar=1[a{n}];"
        graph += f"[{2 * n + 1}:v]scale=960:540:force_original_aspect_ratio=decrease,pad=960:540:-1:-1,setsar=1[b{n}];[a{n}][b{n}]hstack[r{n}];"
    rows = "".join(f"[r{n}]" for n in range(len(pairs)))
    graph += f"{rows}vstack=inputs={len(pairs)}[v]" if len(pairs) > 1 else "[r0]null[v]"
    path = os.path.join(out, "compare.jpg")
    subprocess.run(cmd + ["-filter_complex", graph, "-map", "[v]", "-frames:v", "1", "-update", "1", "-q:v", "3", path], check=True)
    print("compare:", path, flush=True)


def selftest():
    scene = bpy.context.scene
    for o in list(scene.objects):
        bpy.data.objects.remove(o)
    scene.render.resolution_x, scene.render.resolution_y = 960, 540
    W, H, mm, pts = 720, 1280, 35.0, [(x, y, z) for x in (-2, 0, 2) for y in (9, 12, 16) for z in (0.2, 1.5, 3)]

    def pose(f):
        u = (f - 1) / 96
        return Vector((0.3 * math.sin(u * 3), 6 * u, 1.6 + 0.2 * u)), Matrix.Rotation(math.radians(12 * (u - 1)), 3, "Z") @ Matrix.Rotation(math.radians(88 + 3 * u), 3, "X")

    def seen(f):
        loc, rot = pose(f)
        for j, p in enumerate(pts):
            q = rot.transposed() @ (Vector(p) - loc)
            yield j, W / 2 + q.x / -q.z * mm / 36 * W, H / 2 - q.y / -q.z * mm / 36 * W

    solve = dict(fps=24, width=W, height=H, focal_mm=mm, points=pts, check=[dict(frame=f, obs=list(seen(f))) for f in (1, 49, 97)],
                 cam=[dict(frame=f, loc=list(pose(f)[0]), rot=[list(r) for r in pose(f)[1]]) for f in range(1, 98, 6)])
    for anchor, t in (("start", 0.0), ("end", 5.0)):
        mv = Move(solve, Vector((7, -3, 1.2)), yaw=130, scale=0.5, seconds=5, anchor=anchor)
        loc, q, _ = mv.at(t)
        assert (loc - Vector((7, -3, 1.2))).length < 1e-5 and abs(heading(q) - 130) < 1e-3, (anchor, loc, heading(q))
        cam = key(scene, mv, 30)
        assert scene.frame_end == 151 and match(scene, cam, solve, mv) < 0.05
        scene.frame_set(76)
        assert (cam.matrix_world.translation - mv.at(2.5)[0]).length < 1e-5  # keys and function agree after the check
    for f in (4, 52, 94):  # between solved frames: against the true move
        mv = Move(solve, pose(1)[0], yaw=heading(pose(1)[1]))
        loc, q, _ = mv.at_frame(f)
        assert (loc - pose(f)[0]).length < 0.005 and q.rotation_difference(pose(f)[1].to_quaternion()).angle < math.radians(0.1), f
    broken = dict(solve, focal_mm=mm * 1.2)
    assert match(scene, cam, broken, Move(broken, Vector((7, -3, 1.2)), seconds=5)) < 0.05  # the keyed lens decides, not the JSON's
    cam.data.lens = mm * 1.2
    assert match(scene, cam, solve, mv) > 3
    cam = key(scene, Move(solve, Vector((0, 0, 1.6)), scale=0.5), 24)
    assert clearance(scene, cam, 0.45) == {}
    bpy.ops.mesh.primitive_cube_add(size=1, location=(0, 2, 1.5))
    bpy.context.object.name, bpy.context.object.scale = "wall", (6, 0.1, 3)
    assert set(clearance(scene, cam, 0.45)) == {"goes through wall", "near wall", "frame filled from nearer than 0.8 m"}
    print("refcam selftest OK")


def main():
    for s in (sys.stdout, sys.stderr):
        s.reconfigure(encoding="utf-8", errors="replace")
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    if argv[:1] == ["--selftest"]:
        return selftest()
    ap = argparse.ArgumentParser(prog="refcam.py", description=__doc__.split("\n\n")[0])
    ap.add_argument("--solve", required=True, help="camera_solve.json")
    ap.add_argument("--out", required=True)
    ap.add_argument("--anchor", choices=("start", "end"), default="start", help="which end of the move stands at the shot's camera")
    ap.add_argument("--at", help="x,y,z of the camera at the anchor instead of the shot's")
    ap.add_argument("--yaw", type=float, help="where it faces at the anchor instead of the shot's")
    ap.add_argument("--scale", type=float, default=1.0, help="metres in the house for each metre of the reference")
    ap.add_argument("--seconds", type=float, help="length of the move (default: the reference's)")
    ap.add_argument("--lens", type=float, help="mm on a 36 mm wide sensor (default: the reference's)")
    ap.add_argument("--fps", type=float, default=30)
    ap.add_argument("--clear", type=float, default=0.45, help="least distance to anything, metres")
    ap.add_argument("--force", action="store_true", help="go on with clearance offences")
    ap.add_argument("--stills", help="seconds to render, e.g. 0,2.5,5")
    ap.add_argument("--step", type=int, default=1)
    ap.add_argument("--from", type=float, default=0.0, dest="start", help="first second to render")
    ap.add_argument("--to", type=float, help="last second to render")
    ap.add_argument("--cpu", action="store_true", help="half the cores, while another job has the GPU")
    ap.add_argument("--no-render", action="store_true")
    ap.add_argument("build", help="the house's build.py, then its arguments with one shot")
    ap.add_argument("args", nargs=argparse.REMAINDER)
    a = ap.parse_args(argv)
    if a.scale <= 0 or (a.seconds is not None and a.seconds <= 0) or a.fps <= 0:
        ap.error("--scale, --seconds and --fps are above zero")
    out, solve = os.path.abspath(a.out), load(a.solve)  # Blender saves a relative path under C:\, not the current folder

    sys.argv = [sys.argv[0], "--", *a.args]
    with lookkit.no_render():  # the build's own still
        runpy.run_path(os.path.abspath(a.build), run_name="__main__")
    scene = bpy.context.scene
    if scene.camera is None:
        raise SystemExit("refcam: the build set no camera: give it one shot")
    bpy.context.view_layer.update()
    shot = scene.camera.matrix_world.copy()
    at = Vector([float(v) for v in a.at.split(",")]) if a.at else shot.translation
    move = Move(solve, at, heading(shot.to_3x3()) if a.yaw is None else a.yaw, a.scale, a.seconds, a.anchor, a.lens)
    cam = key(scene, move, a.fps, scene.camera)
    cam.data.dof.use_dof = False  # the still's focus distance means nothing on a move
    describe(move, a.fps)
    if a.lens is None and (match(scene, cam, solve, move) or 0.0) > 3:
        raise SystemExit("refcam: the move did not carry over")
    if clearance(scene, cam, a.clear) and not (a.force or a.no_render):
        raise SystemExit("refcam: not rendered, see CLEARANCE (--force renders anyway)")
    if a.no_render:
        return
    os.makedirs(out, exist_ok=True)
    if a.cpu:
        scene.cycles.device = "CPU"
        scene.cycles.denoiser = "OPENIMAGEDENOISE"  # OptiX's denoiser needs the GPU
        scene.render.threads_mode, scene.render.threads = "FIXED", max((os.cpu_count() or 2) // 2, 1)
    scene.render.use_motion_blur, scene.render.motion_blur_shutter = True, 0.5
    scene.render.use_persistent_data = True
    scene.render.image_settings.file_format = "PNG"
    if a.stills:
        pairs = []
        for t in (float(v) for v in a.stills.split(",")):
            f = min(max(1 + round(t * a.fps), 1), scene.frame_end)
            scene.frame_set(f)
            scene.render.filepath = os.path.join(out, f"still_{t:05.2f}.png")
            bpy.ops.render.render(write_still=True)
            pairs.append((move.ref_frame((f - 1) / a.fps), scene.render.filepath))
        return compare(solve, pairs, out)
    import longrender

    scene.frame_step = a.step
    last = scene.frame_end
    scene.frame_start = min(last, 1 + round(a.start * a.fps))
    scene.frame_end = last if a.to is None else min(last, max(scene.frame_start, 1 + round(a.to * a.fps)))
    scene.render.filepath = os.path.join(out, "f_")
    longrender.resume_frames(scene, out)
    bpy.ops.render.render(animation=True)


if __name__ == "__main__":
    main()
