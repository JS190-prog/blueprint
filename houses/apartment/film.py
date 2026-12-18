"""Apartment No.61, the film: the listing sheet, the flat built from small parts flying in from every side, a dive into
the living room under a closing ceiling, then a walk through the flat at eye height with a walking head.

It runs build.py in film mode (walls as blocks, floor as tiles, the sheet as ground), keys every part's flight
and the camera, and renders frames. It also writes timeline.json (landings, dive, footsteps) for the sound.

Run:
  blender -b --factory-startup -P houses/apartment/film.py -- --res 1920x1080 --samples 96 [--step 2] [--from 0 --to 27]
      [--out blueprint-out/apartment/film] [--blend] [--no-render]

--camera-json <abs path> writes the camera findings as warnings.
--strict-camera makes them errors and exits 1 before rendering if there are any.
Run Blender with --python-exit-code 1 to propagate Python failures.
"""
import json
import math
import os
import random
import sys
import time

import bpy
from mathutils import Matrix, Quaternion, Vector

HERE = os.path.dirname(os.path.abspath(__file__))
BUILD = os.path.join(HERE, "build.py")
if "--" not in sys.argv:
    sys.argv.append("--")
if "--film" not in sys.argv:
    sys.argv.append("--film")
G = {"__file__": BUILD, "__name__": "plan3d_build"}
exec(compile(open(BUILD, encoding="utf-8").read(), BUILD, "exec"), G)
scene, P, OPTS, H, M = G["scene"], G["P"], G["OPTS"], G["H"], G["M"]
t_start = time.time()

FPS = 30
T_END = 24.6
NF = int(round(T_END * FPS))
OUTDIR = os.path.abspath(str(OPTS.get("out", os.path.join(os.environ.get("BLUEPRINT_OUT", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "blueprint-out")), "apartment", "film"))))
os.makedirs(OUTDIR, exist_ok=True)


def F(t):
    return 1 + int(round(t * FPS))


def T(f):
    return (f - 1) / FPS


def clamp(x, a=0.0, b=1.0):
    return max(a, min(b, x))


def smoother(x):
    x = clamp(x)
    return x * x * x * (x * (6 * x - 15) + 10)


def bez(p0, p1, p2, p3, u):
    v = 1 - u
    return p0 * v ** 3 + p1 * 3 * v * v * u + p2 * 3 * v * u * u + p3 * u ** 3


def V3(x, y, z):
    p = P(x, y)
    return Vector((p.x, p.y, z))


# ---------------------------------------------------------------- the camera
T_PLAN, T_TILT, T_ORBIT, T_DIVE, T_SETTLE, T_WALK_END = 1.8, 7.0, 12.4, 15.4, 15.8, 23.5


def hermite(keys, t):
    """keys: [(t, value)], smooth through every key, zero speed at both ends."""
    ts = [k[0] for k in keys]
    vs = [k[1] for k in keys]
    if t <= ts[0]:
        return vs[0]
    if t >= ts[-1]:
        return vs[-1]
    i = max(j for j in range(len(ts) - 1) if ts[j] <= t)
    m = []
    for j in range(len(ts)):
        if j == 0 or j == len(ts) - 1:
            m.append(0.0)
        else:
            m.append((vs[j + 1] - vs[j - 1]) / (ts[j + 1] - ts[j - 1]))
    h = ts[i + 1] - ts[i]
    s = (t - ts[i]) / h
    h00, h10, h01, h11 = 2 * s ** 3 - 3 * s ** 2 + 1, s ** 3 - 2 * s ** 2 + s, -2 * s ** 3 + 3 * s ** 2, s ** 3 - s ** 2
    return h00 * vs[i] + h10 * h * m[i] + h01 * vs[i + 1] + h11 * h * m[i + 1]


ORBIT = {  # elevation, azimuth (deg), distance, target x/y on the plan, lens
    "el": [(0, 90.0), (T_PLAN, 90.0), (T_TILT, 56.0), (T_ORBIT, 50.0)],
    "az": [(0, 270.0), (T_PLAN, 270.0), (T_TILT, 257.0), (T_ORBIT, 240.0)],
    "dist": [(0, 31.0), (T_PLAN, 29.0), (T_TILT, 35.0), (T_ORBIT, 33.5)],
    "tx": [(0, 13.2), (T_PLAN, 13.25), (T_TILT, 13.3), (T_ORBIT, 12.9)],
    "ty": [(0, 14.4), (T_PLAN, 14.9), (T_TILT, 15.9), (T_ORBIT, 16.3)],
    "lens": [(0, 40.0), (T_PLAN, 40.0), (T_TILT, 46.0), (T_ORBIT, 46.0)],
}


def look(loc, tgt, roll=0.0):
    f = (tgt - loc).normalized()
    hz = Vector((f.x, f.y, 0))
    up = Vector((0, 0, 1)) + (hz.normalized() * 0.05 if hz.length > 1e-6 else Vector((0, 0.05, 0)))
    r = f.cross(up).normalized()
    u = r.cross(f).normalized()
    m = Matrix((r, u, -f)).transposed()
    q = m.to_quaternion()
    if roll:
        q = q @ Quaternion((0, 0, 1), roll)
    return q


def orbit(t):
    el = math.radians(min(hermite(ORBIT["el"], t), 89.99))  # the spline overshoots 90 on the way in: never tip over the top
    az = math.radians(hermite(ORBIT["az"], t))
    dist = hermite(ORBIT["dist"], t)
    tgt = V3(hermite(ORBIT["tx"], t), hermite(ORBIT["ty"], t), 0.0)
    off = Vector((math.cos(el) * math.cos(az), math.cos(el) * math.sin(az), math.sin(el))) * dist
    return tgt + off, tgt, hermite(ORBIT["lens"], t)


EYE = 1.62
LAND = V3(9.92, 19.06, EYE)
D_P0, D_T0, _ = orbit(T_ORBIT)
D_P1, D_P2 = V3(9.1, 24.5, 11.0), V3(9.95, 19.8, 3.4)
D_T1, D_T2, D_T3 = V3(9.4, 18.5, 0.0), V3(9.95, 17.4, 0.7), V3(7.7, 16.55, 1.35)

# up past the coffee table and the dining table to the kitchen, then a turn round to the room
WALK = [(9.92, 19.06), (9.92, 17.55), (9.98, 17.03), (10.19, 16.5),
        (10.24, 15.85), (10.19, 15.43), (10.13, 15.72), (10.22, 16.65)]
END_LOOK = V3(7.25, 19.8, 1.25)


def catmull(pts, n=24):
    """centripetal Catmull-Rom through the points, densely sampled."""
    P_ = [Vector(p) for p in pts]
    P_ = [P_[0] * 2 - P_[1]] + P_ + [P_[-1] * 2 - P_[-2]]
    out = []
    for i in range(1, len(P_) - 2):
        p0, p1, p2, p3 = P_[i - 1], P_[i], P_[i + 1], P_[i + 2]
        t0 = 0.0
        t1 = t0 + max((p1 - p0).length ** 0.5, 1e-4)
        t2 = t1 + max((p2 - p1).length ** 0.5, 1e-4)
        t3 = t2 + max((p3 - p2).length ** 0.5, 1e-4)
        for k in range(n):
            t = t1 + (t2 - t1) * k / n
            a1 = p0 * ((t1 - t) / (t1 - t0)) + p1 * ((t - t0) / (t1 - t0))
            a2 = p1 * ((t2 - t) / (t2 - t1)) + p2 * ((t - t1) / (t2 - t1))
            a3 = p2 * ((t3 - t) / (t3 - t2)) + p3 * ((t - t2) / (t3 - t2))
            b1 = a1 * ((t2 - t) / (t2 - t0)) + a2 * ((t - t0) / (t2 - t0))
            b2 = a2 * ((t3 - t) / (t3 - t1)) + a3 * ((t - t1) / (t3 - t1))
            out.append(b1 * ((t2 - t) / (t2 - t1)) + b2 * ((t - t1) / (t2 - t1)))
    out.append(P_[-2])
    return out


PATH = [V3(x, y, EYE) for x, y in [(p.x, p.y) for p in catmull(WALK)]]
CUM = [0.0]
for a_, b_ in zip(PATH, PATH[1:]):
    CUM.append(CUM[-1] + (b_ - a_).length)
L_WALK = CUM[-1]


def at_s(s):
    s = clamp(s, 0, L_WALK)
    i = max(0, min(len(CUM) - 2, next((k for k in range(len(CUM) - 1) if CUM[k + 1] >= s), len(CUM) - 2)))
    seg = CUM[i + 1] - CUM[i]
    return PATH[i].lerp(PATH[i + 1], (s - CUM[i]) / seg if seg > 0 else 0)


def prof(x, a=0.13, b=0.22):
    """trapezoid speed: speed up, walk, slow down; returns (distance fraction, speed fraction)."""
    x = clamp(x)
    vmax = 1 / (1 - a / 2 - b / 2)
    if x < a:
        return vmax * x * x / (2 * a), x / a
    if x < 1 - b:
        return vmax * (a / 2 + (x - a)), 1.0
    y = 1 - x
    return 1 - vmax * y * y / (2 * b), y / b


STEP = 0.6


def cam_at(t):
    """location, rotation, lens at time t"""
    if t <= T_ORBIT:
        loc, tgt, lens = orbit(t)
        return loc, look(loc, tgt), lens, 0.0
    if t <= T_DIVE:
        u = smoother((t - T_ORBIT) / (T_DIVE - T_ORBIT))
        loc = bez(D_P0, D_P1, D_P2, LAND, u)
        tgt = bez(D_T0, D_T1, D_T2, D_T3, u)
        lens = 46 + (20 - 46) * smoother(u * 1.15 - 0.1)
        return loc, look(loc, tgt), lens, 0.0
    if t <= T_SETTLE:
        return LAND, look(LAND, D_T3), 20.0, 0.0
    x = (t - T_SETTLE) / (T_WALK_END - T_SETTLE)
    frac, sp = prof(x)
    s = frac * L_WALK
    pos = at_s(s)
    # a glance left at the dining table and the kitchen window on the way up
    start = D_T3 - LAND
    yw = math.radians(hermite([(T_SETTLE, math.degrees(math.atan2(start.y, start.x))),
                               (17.5, 123), (18.8, 111), (20.1, 117), (20.65, 131),
                               (21.3, 169), (22.0, 218), (22.75, 232)], t))
    pitch = hermite([(T_SETTLE, start.z / start.xy.length), (17.5, -0.09), (18.75, -0.10),
                     (19.45, -0.14), (20.15, -0.16), (21.3, -0.10), (22.0, -0.09), (22.75, -0.09)], t)
    d = Vector((math.cos(yw), math.sin(yw), 0))
    tgt = pos + Vector((d.x, d.y, pitch)) * 3.0
    tgt = tgt.lerp(END_LOOK, smoother((t - 22.1) / (T_WALK_END - 22.1)))
    # the head of someone walking: up and down once a step, sideways once a stride
    ph = s / STEP
    r = d.cross(Vector((0, 0, 1))).normalized()
    pos = pos + Vector((0, 0, 0.013 * math.sin(2 * math.pi * ph) * sp)) + r * (0.009 * math.sin(math.pi * ph) * sp)
    roll = math.radians(0.45) * math.sin(math.pi * ph) * sp
    return pos, look(pos, tgt, roll), 20.0, s


cd = bpy.data.cameras.new("film_cam")
cd.sensor_width = 36
cd.clip_start = 0.04
cd.clip_end = 1600  # the town outside the windows
cam = bpy.data.objects.new("film_cam", cd)
scene.collection.objects.link(cam)
cam.rotation_mode = "QUATERNION"
scene.camera = cam
CAM = [cam_at(T(f)) for f in range(1, NF + 1)]
prev = None
for f, (loc, q, lens, _) in zip(range(1, NF + 1), CAM):
    if prev is not None and prev.dot(q) < 0:
        q = -q
    prev = q
    cam.location = loc
    cam.rotation_quaternion = q
    cd.lens = lens
    cam.keyframe_insert("location", frame=f)
    cam.keyframe_insert("rotation_quaternion", frame=f)
    cd.keyframe_insert("lens", frame=f)
cam_z = [c[0].z for c in CAM]
f_inside = next(f for f in range(1, NF + 1) if T(f) > T_ORBIT and cam_z[f - 1] < 2.6)
print(f"walk {L_WALK:.1f} m in {T_WALK_END - T_SETTLE:.1f} s, inside at {T(f_inside):.2f} s")

# ---------------------------------------------------------------- the build: every part flies in from somewhere around
rng = random.Random(61)
WAVES = {"floor": (1.0, 2.8), "balcony": (3.0, 6.2), "openings": (5.9, 7.5), "rug": (6.4, 7.1), "builtin": (6.6, 8.5),
         "furniture": (7.3, 9.4), "decor": (8.7, 10.1)}
parts = [(o, st) for o, st in G["PARTS"] if st in WAVES or st == "walls"]
groups = {}
for o, st in parts:
    groups.setdefault(st, []).append(o)
sched = []
for st, objs in groups.items():
    if st == "walls":
        for o in objs:
            c = o.get("course", 0)
            ts = 2.1 + c * 0.66 + (o.location.x + 9) / 18 * 0.55 + rng.random() * 0.35
            sched.append((o, st, ts, 0.8 + rng.random() * 0.45))
        continue
    a, b = WAVES[st]
    objs = sorted(objs, key=lambda o: o.location.x + rng.uniform(-1.5, 1.5) + (0 if o.name.startswith("balcony") else 3))
    for i, o in enumerate(objs):
        ts = a + (b - a) * (i / max(1, len(objs) - 1)) + rng.uniform(-0.12, 0.12)
        dur = (0.7 + rng.random() * 0.35) if st == "floor" else (0.9 + rng.random() * 0.5)
        sched.append((o, st, max(0.6, ts), dur))


def back(u, s=1.15):
    return 1 + (s + 1) * (u - 1) ** 3 + s * (u - 1) ** 2


events = []
t_key = time.time()
for o, st, ts, dur in sched:
    rest_l, rest_r, rest_s = o.location.copy(), o.rotation_euler.copy(), o.scale.copy()
    land = ts + dur
    cam_pos = CAM[min(NF, F(land)) - 1][0]
    heavy = o.type == "EMPTY" or st == "balcony"
    if rng.random() < 0.12 and not heavy:
        off = (cam_pos - rest_l) * rng.uniform(0.45, 0.75)
    else:
        az = rng.uniform(0, 2 * math.pi)
        el = rng.uniform(0.1, 1.1)
        off = Vector((math.cos(el) * math.cos(az), math.cos(el) * math.sin(az), math.sin(el))) * rng.uniform(9, 24)
    lift = Vector((0, 0, rng.uniform(1.2, 3.5)))
    axis = Vector((rng.uniform(-1, 1), rng.uniform(-1, 1), rng.uniform(-1, 1))).normalized()
    spin = axis * rng.uniform(0.6, 1.4)
    f0, f1 = F(ts), F(land)
    o.scale = (0, 0, 0)
    o.location = rest_l + off
    o.keyframe_insert("scale", frame=f0 - 1)
    o.keyframe_insert("location", frame=f0 - 1)
    for f in range(f0, f1 + 1):
        u = clamp((T(f) - ts) / dur)
        w = 1 - back(u)
        o.location = rest_l + off * (w * w) + lift * (2 * w * (1 - w))
        o.rotation_euler = (rest_r.x + spin.x * w, rest_r.y + spin.y * w, rest_r.z + spin.z * w)
        k = 0.55 + 0.45 * (1 - w)
        o.scale = (rest_s.x * k, rest_s.y * k, rest_s.z * k)
        o.keyframe_insert("location", frame=f)
        o.keyframe_insert("rotation_euler", frame=f)
        o.keyframe_insert("scale", frame=f)
    o.location, o.rotation_euler, o.scale = rest_l, rest_r, rest_s
    events.append({"t": round(land, 3), "launch": round(ts, 3), "stage": st, "name": o.name.split(".")[0],
                   "size": round(max(o.dimensions) if o.type == "MESH" else 0.8, 3)})
print(f"keyed {len(sched)} parts in {time.time() - t_key:.1f} s")

# ---------------------------------------------------------------- the ceiling closes over the camera as it drops in
ceil = G["ceiling"]
for o, st in G["PARTS"]:
    if st == "ceiling" and o is not ceil and o.parent is None:
        o.parent = ceil
        o.matrix_parent_inverse = ceil.matrix_world.inverted()
for f in range(1, NF + 1):
    t = T(f)
    z = cam_z[f - 1]
    show = t > T_ORBIT and z < 7.5
    ceil.location = (0, 0, max(0.0, z - H + 0.45) if show else 30.0)
    ceil.scale = (1, 1, 1) if show else (0, 0, 0)
    ceil.keyframe_insert("location", frame=f)
    ceil.keyframe_insert("scale", frame=f)

# ---------------------------------------------------------------- light: from the dollhouse's high sun to the low afternoon sun inside
ground, aim_sun, sun, bg, inside = G["ground"], G["aim_sun"], G["sun"], G["bg"], G["inside"]
M["shade"].node_tree.nodes["Principled BSDF"].inputs["Emission Strength"].default_value = 3.0
for f in range(1, NF + 1):
    t = T(f)
    k = smoother((6.0 - cam_z[f - 1]) / 4.2) if t > T_ORBIT else 0.0
    aim_sun(228 + (inside("az") - 228) * k, 47 + (inside("el") - 47) * k)
    G["so"].keyframe_insert("rotation_euler", frame=f)
    sun.energy = 4.6 + (inside("sun") - 4.6) * k
    sun.keyframe_insert("energy", frame=f)
    bg.inputs["Strength"].default_value = 0.55 + (inside("sky") - 0.55) * k
    bg.inputs["Strength"].keyframe_insert("default_value", frame=f)
    # out on the balcony the eye adjusts back to daylight
    out_ = smoother((-CAM[f - 1][0].y - (20.15 - G["CY"])) / 0.9) if t > T_SETTLE else 0.0
    scene.view_settings.exposure = inside("exposure") * k - 1.6 * out_
    scene.view_settings.keyframe_insert("exposure", frame=f)
ground.hide_render = False
ground.keyframe_insert("hide_render", frame=1)
ground.hide_render = True
ground.keyframe_insert("hide_render", frame=f_inside)
for o in list(G["OUTSIDE"].all_objects):  # the town appears with the room, when the plan sheet goes
    o.hide_render = True
    o.keyframe_insert("hide_render", frame=1)
    o.hide_render = False
    o.keyframe_insert("hide_render", frame=f_inside)


def check_camera():
    nx, ny = 16, 9
    total = nx * ny
    lamp_meshes = set(G["_models"]["modern_ceiling_lamp_01"][0].all_objects)
    plan = G["PLAN"]
    lamps = [P(*item["at"]) for item in plan["furniture"] if item["type"] == "pendant"]
    rects = [tuple(r[k] for k in ("x0", "x1", "y0", "y1")) for r in
             G["WALLS"]["walls"] + [item for item in plan["furniture"] if "x0" in item and item["type"] != "rug"]]
    rects.append(plan["kitchen"]["run"])
    origin = P(0, 0)
    offences = []
    min_clear, min_lamp = math.inf, math.inf
    for f in range(f_inside, NF + 1):
        pos = CAM[f - 1][0]
        x, y = pos.x - origin.x, origin.y - pos.y
        clear = min(math.hypot(max(x0 - x, 0, x - x1), max(y0 - y, 0, y - y1)) for x0, x1, y0, y1 in rects)
        lamp = min((pos.xy - p).length for p in lamps)
        min_clear, min_lamp = min(min_clear, clear), min(min_lamp, lamp)
        if clear < 0.45 or lamp < 0.9:
            offences.append((f, "clearance", f"{T(f):.2f}s clearance {clear:.3f}m, pendant {lamp:.3f}m",
                             dict(clearance_m=clear, pendant_m=lamp)))

    peak = [0, 0, 0]
    saved_frame = scene.frame_current
    settled = False
    for f in range(f_inside, NF + 1, 6):
        if not settled:
            scene.frame_set(f)
            dg = bpy.context.evaluated_depsgraph_get()
            tr, br, bl, tl = cd.view_frame(scene=scene)
            settled = T(f) >= T_DIVE
        pos, q, _, _ = CAM[f - 1]
        hits = [0, 0, 0]
        edge = [False, False, False]
        tv_face_on = True
        for i in range(nx):
            u = (i + 0.5) / nx
            top, bottom = tl.lerp(tr, u), bl.lerp(br, u)
            for j in range(ny):
                ray = q @ top.lerp(bottom, (j + 0.5) / ny).normalized()
                hit, at, normal, _, obj, matrix = scene.ray_cast(dg, pos, ray)
                if not hit:
                    continue
                hits[0] += (at - pos).length < 0.8
                if obj.name.startswith("pendant") or obj in lamp_meshes:
                    k = 1
                elif obj.name.split(".")[0] in ("tv_picture", "stage_tv_glass"):
                    k = 2
                    if not hits[k]:
                        centre = matrix @ ((Vector(obj.bound_box[0]) + Vector(obj.bound_box[6])) / 2)
                        tv_face_on = abs(normal.dot((pos - centre).normalized())) >= math.cos(math.pi / 4)
                else:
                    continue
                hits[k] += 1
                edge[k] |= i in (0, nx - 1) or j in (0, ny - 1)
        near, pendant, tv = (n / total for n in hits)
        peak = [max(a, b) for a, b in zip(peak, (near, pendant, tv))]
        # The pendant hangs at eye height: walking past, it crosses the frame whole or leaves by a corner, and only
        # a lamp filling the view is a fault. Looking down to avoid it tilted every wall (tried, dropped).
        if near > 0.35 or pendant > 0.10 or (tv > 0.04 and (edge[2] or not tv_face_on)):
            offences.append((f, "framing", f"{T(f):.2f}s near {near:.1%}, pendant {pendant:.1%}, TV {tv:.1%}",
                             dict(near=near, pendant=pendant, tv=tv, tv_at_edge=edge[2], tv_face_on=tv_face_on)))
    scene.frame_set(saved_frame)
    print(f"CAMERA CHECK: {len(offences)} offences; peak near {peak[0]:.1%}, pendant {peak[1]:.1%}, TV {peak[2]:.1%}; "
          f"minimum clearance {min_clear:.3f}m, pendant distance {min_lamp:.3f}m")
    for _, _, message, _ in offences:
        print(f"  {message}")
    return offences


camera_offences = check_camera()
if "camera-json" in OPTS:
    from frameqc import issue, write_issues

    severity = "error" if OPTS.get("strict-camera") else "warning"
    findings = [issue("camera", severity, message, (kind, frame), dict(frame=frame, kind=kind, **measurements))
                for frame, kind, message, measurements in camera_offences]
    write_issues(OPTS["camera-json"], "apartment.film", findings)
if camera_offences and OPTS.get("strict-camera"):
    sys.exit(1)

# ---------------------------------------------------------------- timeline for the sound
steps = []
last = 0
for f in range(1, NF + 1):
    s = CAM[f - 1][3]
    n = int(s / STEP)
    if n > last:
        steps.append(round(T(f), 3))
        last = n
TL = {"duration": T_END, "fps": FPS, "T": {"plan": T_PLAN, "tilt": T_TILT, "orbit": T_ORBIT, "dive": T_DIVE, "settle": T_SETTLE,
                                          "walk_end": T_WALK_END, "inside": round(T(f_inside), 3)},
      "parts": sorted(events, key=lambda e: e["t"]), "steps": steps}
json.dump(TL, open(os.path.join(HERE, "timeline.json"), "w"), indent=0)
print(f"timeline: {len(events)} landings, {len(steps)} steps")

# ---------------------------------------------------------------- render
scene.render.fps = FPS
scene.frame_start = 1
scene.frame_end = NF
if "from" in OPTS:
    scene.frame_start = F(float(OPTS["from"]))
if "to" in OPTS:
    scene.frame_end = min(NF, F(float(OPTS["to"])))
scene.frame_step = int(OPTS.get("step", 1))
scene.render.use_motion_blur = True
scene.render.motion_blur_shutter = 0.5
scene.render.use_persistent_data = True
scene.render.film_transparent = False
scene.render.filepath = os.path.join(OUTDIR, "f_")
scene.render.image_settings.file_format = "PNG"
print(f"set up in {time.time() - t_start:.1f} s; frames {scene.frame_start}-{scene.frame_end} step {scene.frame_step}")
G["lookkit"].autofocus(scene, cam, OPTS)  # --fstop: the lens follows the middle of the frame
if OPTS.get("blend"):
    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(os.path.join(os.environ.get("BLUEPRINT_OUT", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "blueprint-out")), "apartment"), "film.blend"))
if OPTS.get("debug-cam"):
    for tt in (0.3, 1.0, 2.6, 4.0):
        scene.frame_set(F(tt))
        mw = cam.matrix_world
        print("cam", tt, "loc", tuple(round(v, 2) for v in mw.translation), "up", tuple(round(v, 3) for v in mw.to_3x3() @ Vector((0, 1, 0))),
              "fwd", tuple(round(v, 3) for v in mw.to_3x3() @ Vector((0, 0, -1))))
if OPTS.get("no-ground"):
    bpy.data.objects.remove(ground, do_unlink=True)
if OPTS.get("debug-ray"):
    # what sits under a pixel: --debug-ray "t:u:v,t:u:v" with u, v in 0..1 from the top-left
    dg = bpy.context.evaluated_depsgraph_get()
    for spec in str(OPTS["debug-ray"]).split(","):
        tt, uu, vv = map(float, spec.split(":"))
        scene.frame_set(F(tt))
        dg = bpy.context.evaluated_depsgraph_get()
        mw = cam.matrix_world
        fr = [mw @ c for c in cam.data.view_frame(scene=scene)]  # top-right, bottom-right, bottom-left, top-left
        top = fr[3].lerp(fr[0], uu)
        bot = fr[2].lerp(fr[1], uu)
        tgt_ = top.lerp(bot, vv)
        org = mw.translation
        dirv = (tgt_ - org).normalized()
        chain = []
        for _ in range(6):  # step through glass to the first opaque thing
            hit, loc_, nor_, idx_, ob_, _ = scene.ray_cast(dg, org, dirv)
            if not hit:
                chain.append("sky")
                break
            chain.append(f"{ob_.name}@{tuple(round(v, 2) for v in loc_)}")
            if "glass" not in ob_.name:
                break
            org = loc_ + dirv * 0.002
        print("ray", spec, " -> ".join(chain))
if OPTS.get("stills"):
    for tt in str(OPTS["stills"]).split(","):
        scene.frame_set(F(float(tt)))
        scene.render.filepath = os.path.join(OUTDIR, f"still_{float(tt):05.2f}.png")
        bpy.ops.render.render(write_still=True)
    print(f"stills in {time.time() - t_start:.1f} s")
elif not OPTS.get("no-render"):
    sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
    import longrender  # noqa: E402

    longrender.resume_frames(scene, OUTDIR, OPTS.get("overwrite"))  # frames on disk are skipped, damaged ones rendered again
    bpy.ops.render.render(animation=True)
    print(f"rendered in {time.time() - t_start:.1f} s")
