"""A walking route as one 3D map shot: a dark massing model of the streets the route passes, the route as a red line
that draws itself behind a bright head, a pin on each end, and one slow camera move from a steep, map-like view to a
lower one that leans toward the destination. Made for an upright short (the route is fitted into the part of the
frame the player leaves clear), where route_scene.py's daylight, top-down opener is the wrong picture.

No text is rendered. track.json says where the two pins are in every frame (fractions of the frame, y from the top),
so the film lays its name labels over the frames and another language needs no new render.

    blender -b --python tools/route_map.py -- --route <job>/route.json --timing <timing.json> --out <folder> \
        --res 270x480 --step 3 --samples 8          preview: look at the move before the final frames
    ... --res 1080x1920 --samples 48                final frames (about 1 s a frame on an RTX 5050)
    ... --stills 0,60,121                           only those frames
    ... --check                                     no render: the camera fit, how much of the route buildings hide, track.json

--route   route.json from tools/route.py (path, buildings with heights, osm roads and footways)
--timing  {"frames": N, "draw": [t0, t1]}: the shot's length in frames (30 fps) and the seconds at which the line starts
          and stops drawing. The film writes it from its narration; a narration in another language has other lengths,
          so every language gets its own timing file and its own frames (first made for the 더파인하우스 arrival film,
          2026-12-11: 122 frames in Korean, 149 in English).
--dest    id of the building the route ends at (route.json buildings[].id). Default: the one nearest the path's end.
--window  left,right,top,bottom of the frame the route must stay in (default: clear of a title above, captions below
          and the short-form player's buttons on the right).

The run prints CHECK lines and exits 1 when the route leaves the window by more than 3 % of the frame or buildings hide more than 12 % of it.
Buildings are lower than life on purpose (and lower still beside the route and round the destination): at true height
towers hid 9 % of the route from the lower camera.
"""
import argparse
import json
import math
import os
import sys

import bmesh
import bpy
from bpy_extras.object_utils import world_to_camera_view
from mathutils import Vector

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lookkit  # noqa: E402  (bloom: the glow round the route line)

HEIGHT_SCALE, HEIGHT_CAP = 0.6, 30.0    # a massing model, lower than life so towers do not hide the streets behind them
BY_ROUTE, ROUTE_SCALE, ROUTE_CAP = 16.0, 0.35, 7.0   # blocks standing right on the route are lower still
NEAR_HOUSE, NEAR_CAP = 45.0, 3.2        # the house's neighbours are kept lower still, so the house itself is seen
ROUTE_Z, ROUTE_R = 2.2, 1.7
HOUSE_H, PIN_Z = 7.0, 20.0
# where the route may be in the frame (x from the left, y from the top): clear of the title above, the captions below
# and the short-form player's buttons on the right. --window replaces it.
WINDOW = (0.12, 0.84, 0.275, 0.615)
POSES = [dict(pitch=68, az=0), dict(pitch=36, az=-24)]  # start and end: degrees below the horizon, degrees west of north
LENS = 30


def srgb(hex_):
    c = [int(hex_[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    return [x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4 for x in c] + [1.0]


def material(name, colour, emission=0.0, rough=0.9):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    b = m.node_tree.nodes["Principled BSDF"]
    b.inputs["Base Color"].default_value = colour
    b.inputs["Roughness"].default_value = rough
    if emission:
        b.inputs["Emission Color"].default_value = colour
        b.inputs["Emission Strength"].default_value = emission
    return m


def obj(name, mesh_or_curve, mats):
    o = bpy.data.objects.new(name, mesh_or_curve)
    bpy.context.scene.collection.objects.link(o)
    for m in mats:
        o.data.materials.append(m)
    return o


def ccw(outline):
    pts = [tuple(p) for p in outline]
    if pts[0] == pts[-1]:
        pts.pop()
    area = sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(pts, pts[1:] + pts[:1]))
    return pts if area > 0 else pts[::-1]


def prisms(name, items, mats):
    """items: (outline, height). One mesh; walls take material 0, roofs material 1."""
    bm = bmesh.new()
    for outline, h in items:
        pts = ccw(outline)
        if len(pts) < 3:
            continue
        lo = [bm.verts.new((x, y, 0)) for x, y in pts]
        hi = [bm.verts.new((x, y, h)) for x, y in pts]
        try:
            bm.faces.new(hi).material_index = 1
        except ValueError:
            continue
        n = len(pts)
        for i in range(n):
            j = (i + 1) % n
            bm.faces.new((lo[i], lo[j], hi[j], hi[i]))
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    return obj(name, me, mats)


def strips(name, lines, z, mat):
    """lines: (points, width). Flat ribbons with a disc on every vertex so bends and ends are round."""
    bm = bmesh.new()
    for pts, w in lines:
        r = w / 2
        for (ax, ay), (bx, by) in zip(pts, pts[1:]):
            d = math.hypot(bx - ax, by - ay)
            if d < 1e-6:
                continue
            nx, ny = -(by - ay) / d * r, (bx - ax) / d * r
            bm.faces.new([bm.verts.new(p) for p in ((ax + nx, ay + ny, z), (ax - nx, ay - ny, z), (bx - nx, by - ny, z), (bx + nx, by + ny, z))])
        for x, y in pts:
            bm.faces.new([bm.verts.new((x + r * math.cos(a), y + r * math.sin(a), z)) for a in [k * math.tau / 14 for k in range(14)]])
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    return obj(name, me, [mat])


def sphere(name, r, mat, seg=24):
    me = bpy.data.meshes.new(name)
    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=seg, v_segments=seg // 2, radius=r)
    for f in bm.faces:
        f.smooth = True
    bm.to_mesh(me)
    bm.free()
    return obj(name, me, [mat])


def cylinder(name, r, h, mat):
    me = bpy.data.meshes.new(name)
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=True, segments=12, radius1=r, radius2=r, depth=h)
    bmesh.ops.translate(bm, verts=bm.verts, vec=(0, 0, h / 2))
    bm.to_mesh(me)
    bm.free()
    return obj(name, me, [mat])


def ease(x):
    x = max(0.0, min(1.0, x))
    return x * x * (3 - 2 * x)


def pop(x):
    """0 -> 1 with a small overshoot (a pin landing)."""
    x = max(0.0, min(1.0, x))
    return 1 + 0.35 * math.sin(x * math.pi) * (1 - x) - (1 - x) ** 3 if x < 1 else 1.0


class Shot:
    def __init__(self, o):
        self.o = o
        self.R = json.load(open(os.path.abspath(o.route), encoding="utf-8"))
        self.T = json.load(open(os.path.abspath(o.timing), encoding="utf-8"))
        self.path = self.R["path"]
        self.window = tuple(float(v) for v in o.window.split(",")) if o.window else WINDOW
        mid = lambda b: (sum(p[0] for p in b["outline"]) / len(b["outline"]), sum(p[1] for p in b["outline"]) / len(b["outline"]))
        ex, ey = self.path[-1]
        self.dest = (next(b for b in self.R["buildings"] if b["id"] == o.dest) if o.dest else
                     min(self.R["buildings"], key=lambda b: math.hypot(mid(b)[0] - ex, mid(b)[1] - ey)))
        self.n = self.T["frames"]
        bpy.ops.wm.read_factory_settings(use_empty=True)
        self.scene = sc = bpy.context.scene
        w, h = (int(v) for v in o.res.lower().split("x"))
        sc.render.resolution_x, sc.render.resolution_y, sc.render.resolution_percentage = w, h, 100
        sc.render.fps = 30
        sc.frame_start, sc.frame_end = 0, self.n - 1
        sc.render.engine = "BLENDER_EEVEE" if "BLENDER_EEVEE" in {e.identifier for e in type(sc.render).bl_rna.properties["engine"].enum_items} else "BLENDER_EEVEE_NEXT"
        sc.eevee.taa_render_samples = o.samples
        if hasattr(sc.eevee, "use_raytracing"):   # contact shading between the blocks
            sc.eevee.use_raytracing = True
        sc.view_settings.view_transform = "Standard"
        sc.render.image_settings.file_format = "JPEG"
        sc.render.image_settings.quality = 95
        self.world()
        self.camera()   # first: the blocks' heights depend on where the camera looks from
        self.town()
        self.guide()
        lookkit.bloom(sc, {"bloom": 0.55, "bloom_over": 1.6})

    def world(self):
        wd = bpy.data.worlds.new("Night model")
        wd.use_nodes = True
        bg = wd.node_tree.nodes["Background"]
        bg.inputs["Color"].default_value = srgb("#2a2f3e")
        bg.inputs["Strength"].default_value = 1.0
        self.scene.world = wd
        sun = bpy.data.lights.new("Sun", "SUN")
        sun.energy, sun.angle, sun.color = 3.4, math.radians(4), (0.8, 0.87, 1.0)
        so = bpy.data.objects.new("Sun", sun)
        self.scene.collection.objects.link(so)
        # light from the north-west, 48 degrees up: shadows fall toward the camera and give the blocks depth
        so.rotation_euler = (math.radians(42), 0, math.radians(140))

    def town(self):
        R = self.R
        me = bpy.data.meshes.new("Ground")
        bm = bmesh.new()
        xs, ys = [p[0] for p in self.path], [p[1] for p in self.path]
        gx0, gx1, gy0, gy1 = min(xs) - 1500, max(xs) + 1500, min(ys) - 1500, max(ys) + 1500   # past every horizon the camera sees
        bm.faces.new([bm.verts.new(p) for p in ((gx0, gy0, 0), (gx1, gy0, 0), (gx1, gy1, 0), (gx0, gy1, 0))])
        bm.to_mesh(me)
        bm.free()
        obj("Ground", me, [material("Ground", srgb("#1c1e26"))])
        strips("Roads", [(r["line"], max(6.0, r.get("width_m") or 6.0)) for r in R["osm"]["roads"]], 0.06, material("Road", srgb("#333746")))
        strips("Footways", [(f["line"], 2.6) for f in R["osm"]["footways"]], 0.04, material("Footway", srgb("#2a2d39")))
        walls, roofs = material("Wall", srgb("#3f4558")), material("Roof", srgb("#626a88"))
        house = self.dest
        mid = lambda o: (sum(p[0] for p in o) / len(o), sum(p[1] for p in o) / len(o))
        self.house_xy = hx, hy = mid(house["outline"])

        def height(b):
            x, y = mid(b["outline"])
            if math.hypot(x - hx, y - hy) < NEAR_HOUSE:
                return min(NEAR_CAP, max(2.5, b["height_m"] * ROUTE_SCALE))
            near, (qx, qy) = min((math.hypot(px - qx, py - qy), (qx, qy)) for px, py in b["outline"] for qx, qy in self.path[::3])
            if near < BY_ROUTE:
                return min(ROUTE_CAP, max(3.0, b["height_m"] * ROUTE_SCALE))
            return max(2.5, min(HEIGHT_CAP, max(3.0, b["height_m"] * HEIGHT_SCALE), self.sight_cap(b["outline"])))

        self.blocks = prisms("Buildings", [(b["outline"], height(b)) for b in R["buildings"] if b is not house], [walls, roofs])
        self.house_h = HOUSE_H
        # the house is a block like the others until the route arrives; then it glows (emission keyed in guide())
        self.gold = material("House", srgb("#626a88"), emission=0.001, rough=0.6)
        self.gold.node_tree.nodes["Principled BSDF"].inputs["Emission Color"].default_value = srgb("#ffc21a")
        self.house = prisms("House", [(house["outline"], self.house_h)], [self.gold, self.gold])

    def sight_cap(self, outline):
        """The tallest a block with this footprint may be without hiding the route from the camera (start, middle, end)."""
        xs, ys = [p[0] for p in outline], [p[1] for p in outline]
        box = (min(xs), max(xs), min(ys), max(ys))
        n = len(outline)

        def inside(x, y):
            if not (box[0] <= x <= box[1] and box[2] <= y <= box[3]):
                return False
            c = False
            for i in range(n):
                (x1, y1), (x2, y2) = outline[i], outline[(i + 1) % n]
                if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
                    c = not c
            return c

        cap = 1e9
        for eye in (self.eyes[0], self.eyes[self.n // 2], self.eyes[-1]):
            for qx, qy in self.path[::4]:
                dx, dy = eye.x - qx, eye.y - qy
                d = math.hypot(dx, dy)
                slope = (eye.z - ROUTE_Z) / d
                if not (min(qx, qx + dx / d * 90) <= box[1] and max(qx, qx + dx / d * 90) >= box[0]
                        and min(qy, qy + dy / d * 90) <= box[3] and max(qy, qy + dy / d * 90) >= box[2]):
                    continue
                L = 1.0
                while L < 90:
                    if inside(qx + dx / d * L, qy + dy / d * L):
                        cap = min(cap, ROUTE_Z + L * slope - 1.0)
                        break
                    L += 1.5
        return cap

    def guide(self):
        P, T, n = self.path, self.T, self.n
        f0, f1 = T["draw"][0] * 30, T["draw"][1] * 30
        red = material("Route", srgb("#e23030"), emission=5.0, rough=0.5)
        cu = bpy.data.curves.new("Route", "CURVE")
        cu.dimensions = "3D"
        sp = cu.splines.new("POLY")
        sp.points.add(len(P) - 1)
        for p, q in zip(sp.points, P):
            p.co = (q[0], q[1], ROUTE_Z, 1)
        cu.bevel_depth, cu.bevel_resolution, cu.use_fill_caps = ROUTE_R, 4, True
        obj("Route", cu, [red])
        white = material("Head", (1, 1, 1, 1), emission=9.0)
        head = sphere("Head", ROUTE_R * 1.9, white)
        yellow = material("Exit", srgb("#ffd01e"), emission=4.0)
        ex = sphere("Exit pin", 4.2, yellow)
        ex.location = (P[0][0], P[0][1], 9)
        stem = cylinder("Exit stem", 0.7, 9, yellow)
        stem.location = (P[0][0], P[0][1], 0)
        hx, hy = self.house_xy
        self.pin_z = PIN_Z
        pin = sphere("House pin", 5.0, material("Pin", srgb("#ffd01e"), emission=5.0))
        pstem = cylinder("House stem", 0.8, 13, yellow)
        em = self.gold.node_tree.nodes["Principled BSDF"].inputs["Emission Strength"]
        for k in range(n):
            g = max(0.0, min(1.0, (k - f0) / (f1 - f0)))          # how much of the route is drawn
            cu.bevel_factor_end = max(g, 1e-4)
            cu.keyframe_insert("bevel_factor_end", frame=k)
            i = min(len(P) - 1, int(round(g * (len(P) - 1))))
            head.location = (P[i][0], P[i][1], ROUTE_Z)
            s = pop(k / 8) * (1 - ease((k - f1 - 4) / 8))          # the head is there from the start and melts into the pin
            head.scale = (s, s, s)
            head.keyframe_insert("location", frame=k)
            head.keyframe_insert("scale", frame=k)
            a = pop((k - f1) / 10)                                 # the house lights up and its pin lands as the line arrives
            a = 0.0 if k < f1 else a
            pin.location = (hx, hy, self.pin_z + (1 - ease((k - f1) / 8)) * 30)
            pin.scale = pstem.scale = (max(a, 1e-3),) * 3
            pstem.location = (hx, hy, self.house_h)
            for ob in (pin, pstem):
                ob.keyframe_insert("location", frame=k)
                ob.keyframe_insert("scale", frame=k)
            em.default_value = 0.001 + 3.0 * ease((k - f1 + 3) / 9)
            em.keyframe_insert("default_value", frame=k)
        for ob in (cu, head, pin, pstem, self.gold.node_tree):
            ad = ob.animation_data
            for fc in (ad.action.fcurves if ad and ad.action and hasattr(ad.action, "fcurves") else []):
                for kp in fc.keyframe_points:
                    kp.interpolation = "LINEAR"
        glow = bpy.data.lights.new("House glow", "POINT")   # the lit house spills a little gold on its neighbours
        glow.color, glow.shadow_soft_size = (1.0, 0.72, 0.2), 4
        go = bpy.data.objects.new("House glow", glow)
        self.scene.collection.objects.link(go)
        go.location = (hx, hy, self.house_h + 9)
        for k in range(n):
            glow.energy = 9000 * ease((k - f1 + 3) / 9)
            glow.keyframe_insert("energy", frame=k)
        self.anchors = {"exit": lambda k: Vector((P[0][0], P[0][1], 9)), "house": lambda k: Vector((hx, hy, self.pin_z))}

    # ----- camera -----
    def fit_points(self):
        P = self.path
        o = self.dest["outline"]
        hx, hy = sum(p[0] for p in o) / len(o), sum(p[1] for p in o) / len(o)
        return [Vector((x, y, ROUTE_Z)) for x, y in P[::4]] + [Vector((P[0][0], P[0][1], 13)), Vector((hx, hy, PIN_Z + 5))]

    def place(self, pitch, az, target, dist):
        p, a = math.radians(pitch), math.radians(az)
        fwd = Vector((math.sin(a), math.cos(a), 0))           # az 0 looks north; negative leans west
        self.cam.location = Vector((target[0], target[1], 0)) - fwd * dist * math.cos(p) + Vector((0, 0, dist * math.sin(p)))
        look = Vector((target[0], target[1], 0)) - self.cam.location
        self.cam.rotation_euler = look.to_track_quat("-Z", "Y").to_euler()
        bpy.context.view_layer.update()
        return fwd

    def frame_of(self, pts):
        uv = [world_to_camera_view(self.scene, self.cam, p) for p in pts]
        us, vs = [q.x for q in uv], [1 - q.y for q in uv]
        return min(us), max(us), min(vs), max(vs)

    def fit(self, pitch, az):
        """Target and distance that put the route in the window for this view direction."""
        pts = self.fit_points()
        x0, x1, y0, y1 = self.window
        tx = sum(p.x for p in pts) / len(pts)
        ty = sum(p.y for p in pts) / len(pts)
        dist = 500.0
        cd = self.cam.data
        vfov = 2 * math.atan(18 / cd.lens)
        w, h = self.scene.render.resolution_x, self.scene.render.resolution_y
        hfov = 2 * math.atan(18 * w / h / cd.lens)
        for _ in range(40):
            fwd = self.place(pitch, az, (tx, ty), dist)
            u0, u1, v0, v1 = self.frame_of(pts)
            dist *= max((u1 - u0) / (x1 - x0), (v1 - v0) / (y1 - y0)) ** 0.8
            right = Vector((fwd.y, -fwd.x, 0))
            du, dv = (u0 + u1) / 2 - (x0 + x1) / 2, (v0 + v1) / 2 - (y0 + y1) / 2
            shift = right * du * 2 * dist * math.tan(hfov / 2) * 0.8 - fwd * dv * 2 * dist * math.tan(vfov / 2) / math.sin(math.radians(pitch)) * 0.8
            tx, ty = tx + shift.x, ty + shift.y
        return (tx, ty), dist

    def camera(self):
        cd = bpy.data.cameras.new("Map camera")
        cd.lens, cd.clip_start, cd.clip_end = LENS, 5, 6000
        self.cam = bpy.data.objects.new("Map camera", cd)
        self.scene.collection.objects.link(self.cam)
        self.scene.camera = self.cam
        ends = [self.fit(q["pitch"], q["az"]) for q in POSES]
        self.margins, self.eyes = [], []
        for k in range(self.n):
            e = ease(k / (self.n - 1))
            mix = lambda a, b: a + (b - a) * e
            (ta, da), (tb, db) = ends
            self.place(mix(POSES[0]["pitch"], POSES[1]["pitch"]), mix(POSES[0]["az"], POSES[1]["az"]),
                       (mix(ta[0], tb[0]), mix(ta[1], tb[1])), mix(da, db))
            self.cam.keyframe_insert("location", frame=k)
            self.cam.keyframe_insert("rotation_euler", frame=k)
            self.margins.append(self.frame_of(self.fit_points()))
            self.eyes.append(self.cam.location.copy())
        for fc in getattr(self.cam.animation_data.action, "fcurves", []):
            for kp in fc.keyframe_points:
                kp.interpolation = "LINEAR"

    # ----- checks and output -----
    def hidden(self, k):
        """Share of the route's points that a building hides from the camera in frame k."""
        self.scene.frame_set(k)
        dg = bpy.context.evaluated_depsgraph_get()
        eye = self.cam.matrix_world.translation
        miss = 0
        pts = [Vector((x, y, ROUTE_Z + ROUTE_R)) for x, y in self.path[::3]]
        for p in pts:
            d = p - eye
            hit, loc, _n, _i, ob, _m = self.scene.ray_cast(dg, eye, d.normalized(), distance=d.length - 0.5)
            miss += bool(hit and ob.name in ("Buildings", "House"))
        return miss / len(pts)

    def track(self):
        rows = []
        for k in range(self.n):
            self.scene.frame_set(k)
            bpy.context.view_layer.update()
            row = {}
            for name, at in self.anchors.items():
                q = world_to_camera_view(self.scene, self.cam, at(k))
                row[name] = [round(q.x, 4), round(1 - q.y, 4)]
            rows.append(row)
        return rows

    def check(self):
        x0, x1, y0, y1 = self.window
        u0 = min(m[0] for m in self.margins)
        u1 = max(m[1] for m in self.margins)
        v0 = min(m[2] for m in self.margins)
        v1 = max(m[3] for m in self.margins)
        print(f"CHECK frame of the route over {self.n} frames: x {u0:.3f}..{u1:.3f} (window {x0}..{x1}), y {v0:.3f}..{v1:.3f} (window {y0}..{y1})")
        ok = u0 >= x0 - 0.03 and u1 <= x1 + 0.03 and v0 >= y0 - 0.03 and v1 <= y1 + 0.03
        hid = [self.hidden(k) for k in (0, self.n // 2, self.n - 1)]
        print("CHECK route hidden by buildings at start / middle / end: " + " / ".join(f"{h:.1%}" for h in hid))
        print("CHECK", "ok" if ok and max(hid) < 0.12 else "FAILED")
        return ok and max(hid) < 0.12

    def render(self):
        o = self.o
        out = os.path.abspath(o.out)
        os.makedirs(out, exist_ok=True)
        json.dump({"frames": self.n, "step": o.step, "res": o.res, "track": self.track()},
                  open(os.path.join(out, "track.json"), "w", encoding="utf-8"))
        if o.check:
            return
        frames = [int(v) for v in o.stills.split(",")] if o.stills else range(0, self.n, o.step)
        for k in frames:
            self.scene.frame_set(k)
            self.scene.render.filepath = os.path.join(out, f"{k:04d}.jpg")
            bpy.ops.render.render(write_still=True)
        if o.blend:
            bpy.ops.wm.save_as_mainfile(filepath=os.path.abspath(o.blend))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--res", default="270x480")
    ap.add_argument("--samples", type=int, default=8)
    ap.add_argument("--step", type=int, default=1)
    ap.add_argument("--stills")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--blend")
    ap.add_argument("--route", required=True)
    ap.add_argument("--timing", required=True)
    ap.add_argument("--dest")
    ap.add_argument("--window")
    opts = ap.parse_args(sys.argv[sys.argv.index("--") + 1:])
    shot = Shot(opts)
    good = shot.check()
    shot.render()
    if not good:
        sys.exit(1)
