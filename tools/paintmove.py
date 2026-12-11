"""A short camera move with the paint passes, to check that the hand-drawn finish holds still on the house
(tools/paintover.py persist). Builds the scene with a house's build.py (its own still is skipped), then moves the
camera sideways a set distance a frame, so near things slide past far ones, and renders each frame through
tools/paintpass.py:

    blender -b --factory-startup --python-exit-code 1 -P tools/paintmove.py -- \
        --out blueprint-out/courtyard/move_test --frames 6 --truck 0.3 --target 8,8.5,1.4 --cpu \
        houses/courtyard/build.py corner --samples 32 --res 960x540
    python tools/paintover.py persist blueprint-out/courtyard/move_test/render_0?.png

Everything after the options is the build's own command line (one shot); `--passes` is added. `--target` re-aims
the camera at a point each frame (a truck round it); without it the camera keeps its direction. `--cpu` renders on
half the cores, for when another job has the GPU.
"""
import argparse
import os
import runpy
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import paintpass  # noqa: E402

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
ap = argparse.ArgumentParser(prog="paintmove.py", description=__doc__.split("\n\n")[0])
ap.add_argument("--out", required=True)
ap.add_argument("--frames", type=int, default=6)
ap.add_argument("--truck", type=float, default=0.3, help="metres the camera moves right each frame")
ap.add_argument("--target", default="", help="x,y,z the camera turns to face each frame (default: keep direction)")
ap.add_argument("--cpu", action="store_true")
ap.add_argument("build", help="the house's build.py, then its arguments")
ap.add_argument("args", nargs=argparse.REMAINDER)
a = ap.parse_args(argv)
out = os.path.abspath(a.out)  # Blender saves a relative path under C:\, not the current folder

real_render = paintpass.render
paintpass.render = lambda scene, path: None  # the build renders its shot through this: skip it, keep the scene
sys.argv = [sys.argv[0], "--", *a.args, *([] if "--passes" in a.args else ["--passes"])]
runpy.run_path(os.path.abspath(a.build), run_name="__main__")

import bpy  # noqa: E402
from mathutils import Vector  # noqa: E402

scene = bpy.context.scene
if scene.camera is None:
    raise SystemExit("the build set no camera: give it one shot")
if a.cpu:
    scene.cycles.device = "CPU"
    scene.cycles.denoiser = "OPENIMAGEDENOISE"  # OptiX's denoiser needs the GPU
    scene.render.threads_mode = "FIXED"
    scene.render.threads = max((os.cpu_count() or 2) // 2, 1)
paintpass.enable(scene)
cam = scene.camera
start, rot = cam.location.copy(), cam.rotation_euler.copy()
right = cam.matrix_world.to_3x3() @ Vector((1, 0, 0))
target = Vector([float(v) for v in a.target.split(",")]) if a.target else None
os.makedirs(out, exist_ok=True)
for i in range(a.frames):
    cam.location = start + right * (a.truck * i)
    cam.rotation_euler = (target - cam.location).to_track_quat("-Z", "Y").to_euler() if target else rot
    path = os.path.join(out, f"render_{i:02d}.png")
    real_render(scene, path)
    print(f"frame {i} -> {path}", flush=True)
