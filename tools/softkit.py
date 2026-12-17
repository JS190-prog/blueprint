"""Soft furnishings by cloth simulation: beds, a sofa and an armchair, each sewn into one .blend of named parts.

    blender -b --factory-startup -P tools/softkit.py -- --items items.json [--key furniture] [--out parts/soft] [--only bed_102x195] [--look]
    blender -b --factory-startup -P tools/softkit.py -- --selftest

For every item it writes <out>/<item>.blend holding one collection `<item>` of meshes, each with the custom property
`part` = "<name>/<material>" and named `<item>/<name>/<material>`. A scene loads it with `bpy.data.libraries.load`, takes the
collection, gives every object the material called after the part's second half (upholstery, sheet, linen, accent, accent2,
throw, oak, sofa: the table in `look`) and places it with `o.location`/`rotation_euler`. In the item's own frame +x points to
the headboard (a bed) or to the front (a sofa), the middle of the item is the origin and z = 0 is the floor.

Items (items.json is a list, or an object whose --key holds the list). Each entry is one of these; entries of another `type`
are ignored, so a plan's whole furniture list can be given as it is:
    {"type": "bed", "width": 1.02, "length": 1.95, "wall": 0}        wall -1 or 1: that side (y) stands against a wall
    {"type": "sofa", "depth": 0.90, "length": 2.15}                 under 1.2 m long it is an armchair-sized single seat
    {"type": "armchair", "depth": 0.78, "width": 0.80}
or a plan's own rectangle, in metres:
    {"type": "bed", "x0": 7.75, "x1": 8.77, "y0": 6.25, "y1": 8.2, "head": "+y", "wall": -1}   head: "+x" "-x" "+y" "-y"
    {"type": "sofa", "x0": .., "x1": .., "y0": .., "y1": .., "face": "+x"}
    {"type": "curved_sofa", "x0": .., "x1": .., "y0": .., "y1": .., "face": "+x", "sag": 0.13, "depth": 0.82}
                                                                    an armless crescent: its ends come sag forward of the back
The name of an item is its size in centimetres: bed_102x195 (width x length), sofa_90x215 (depth x length), armchair_78x80
(depth x width), curved_sofa_96x215 (depth x length of its footprint). Two items of one size are one file.

Pillows and cushions are closed covers blown up by pressure, then set down where they touch; the duvet is draped over
the mattress and gets the thickness of its filling afterwards; the throw is draped over the duvet. Seat cushions are foam
shapes without simulation. The sheet at the wall side of a bed is pinned, so beside a wall nothing slides off. Our own
work, no models from elsewhere. The shapes and colours are illustrations.

The simulation needs no GPU (Blender's cloth runs on the CPU): a bed takes about a minute. --look renders each item to
<out>/check_<item>.png with Cycles on the GPU: leave it out on a busy card, and check `nvidia-smi` first.
"""
import json
import math
import os
import sys
import time

import bmesh
import bpy
import numpy as np
from mathutils import Matrix, Vector, noise
from mathutils.bvhtree import BVHTree

COLOURS = {"upholstery": (0.36, 0.34, 0.31), "sheet": (0.80, 0.79, 0.76), "linen": (0.66, 0.63, 0.57), "accent": (0.20, 0.27, 0.32),
           "accent2": (0.42, 0.30, 0.22), "throw": (0.30, 0.27, 0.24), "oak": (0.35, 0.20, 0.10), "sofa": (0.55, 0.51, 0.45)}


def new_obj(name, bm, smooth=True):
    me = bpy.data.meshes.new(name)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
    bm.to_mesh(me)
    bm.free()
    for p in me.polygons:
        p.use_smooth = smooth
    o = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(o)
    return o


def rbox(name, x0, x1, y0, y1, z0, z1, r, seg=4):
    """A box with rounded edges."""
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    for v in bm.verts:
        v.co = Vector(((x0 + x1) / 2 + v.co.x * (x1 - x0), (y0 + y1) / 2 + v.co.y * (y1 - y0), (z0 + z1) / 2 + v.co.z * (z1 - z0)))
    bmesh.ops.bevel(bm, geom=bm.edges[:], offset=r, segments=seg, affect="EDGES", profile=0.5, clamp_overlap=True)
    return new_obj(name, bm)


def cover(name, w, l, t, cell, M, seed=0, round_=0.0):
    """A closed cover lying flat: two sheets w (x) by l (y) sewn together along their edge, t apart in the middle."""
    nx, ny = max(4, round(w / cell)), max(4, round(l / cell))
    bm = bmesh.new()
    rows = {}
    for s in (1, -1):
        for i in range(nx + 1):
            for j in range(ny + 1):
                rim = i in (0, nx) or j in (0, ny)
                if rim and s < 0:
                    rows[s, i, j] = rows[1, i, j]
                    continue
                u, v = 2 * i / nx - 1, 2 * j / ny - 1
                k = 1 - round_ * (abs(u) ** 4) * (abs(v) ** 4)
                h = 0 if rim else s * t / 2 * min(1.0, 6 * min(1 - abs(u), 1 - abs(v)))
                wob = 0.0 if rim else 0.004 * noise.noise(Vector((u * 5, v * 5, seed)))
                rows[s, i, j] = bm.verts.new(M @ Vector((u * w / 2 * k, v * l / 2 * k, h + wob)))
        for i in range(nx):
            for j in range(ny):
                bm.faces.new((rows[s, i, j], rows[s, i + 1, j], rows[s, i + 1, j + 1], rows[s, i, j + 1]))
    return new_obj(name, bm)


def sheet(name, x0, x1, y0, y1, z, cell, seed):
    """A flat cloth with slight ripples, so it does not fall into folds that are all alike."""
    nx, ny = round((x1 - x0) / cell), round((y1 - y0) / cell)
    bm = bmesh.new()
    g = [[bm.verts.new((x0 + (x1 - x0) * i / nx, y0 + (y1 - y0) * j / ny, z + 0.012 * noise.noise(Vector((i * cell * 5, j * cell * 5, seed))))) for j in range(ny + 1)] for i in range(nx + 1)]
    for i in range(nx):
        for j in range(ny):
            bm.faces.new((g[i][j], g[i + 1][j], g[i + 1][j + 1], g[i][j + 1]))
    return new_obj(name, bm)


def block(name, sx, sy, sz, cell, M, crown=0.0):
    """A closed box cover (a seat cushion) made of small square faces."""
    n = [max(2, round(s / cell)) for s in (sx, sy, sz)]
    bm = bmesh.new()
    vs = {}

    def vert(i, j, k):
        if (i, j, k) not in vs:
            u, v, w = 2 * i / n[0] - 1, 2 * j / n[1] - 1, 2 * k / n[2] - 1
            c = crown * (1 - u ** 4) * (1 - v ** 4) * w
            vs[i, j, k] = bm.verts.new(M @ Vector((u * sx / 2, v * sy / 2, w * sz / 2 + c)))
        return vs[i, j, k]

    for k in (0, n[2]):
        for i in range(n[0]):
            for j in range(n[1]):
                bm.faces.new((vert(i, j, k), vert(i + 1, j, k), vert(i + 1, j + 1, k), vert(i, j + 1, k)))
    for j in (0, n[1]):
        for i in range(n[0]):
            for k in range(n[2]):
                bm.faces.new((vert(i, j, k), vert(i + 1, j, k), vert(i + 1, j, k + 1), vert(i, j, k + 1)))
    for i in (0, n[0]):
        for j in range(n[1]):
            for k in range(n[2]):
                bm.faces.new((vert(i, j, k), vert(i, j + 1, k), vert(i, j + 1, k + 1), vert(i, j, k + 1)))
    bm.verts.index_update()
    order = {key: v.index for key, v in vs.items()}
    rims = []
    for k in (0, n[2]):
        rim = [(i, 0, k) for i in range(n[0])] + [(n[0], j, k) for j in range(n[1])] + [(i, n[1], k) for i in range(n[0], 0, -1)] + [(0, j, k) for j in range(n[1], 0, -1)]
        rims.append([order[q] for q in rim])
    return new_obj(name, bm), rims


def foam(o, seed):
    """Make a block look like a foam seat: full sides, and a top with the shallow dents of use. Cloth blown up here swells to half a metre."""
    lo, hi = (Vector([f(v.co[k] for v in o.data.vertices) for k in range(3)]) for f in (min, max))
    mid, half = (lo + hi) / 2, (hi - lo) / 2
    for v in o.data.vertices:
        u, w, h = ((v.co[k] - mid[k]) / half[k] for k in range(3))
        full = 0.012 * (1 - h * h)
        v.co.x += full * u ** 3
        v.co.y += full * w ** 3 * 0.3
        if h > 0.2:
            v.co.z += 0.010 * noise.noise(Vector((v.co.x * 4, v.co.y * 4, seed * 7))) + 0.003 * noise.noise(Vector((v.co.x * 14, v.co.y * 9, seed)))


def piping(name, pts, r=0.0045):
    """A round cord along a closed line of points."""
    pts = [Vector(p) for p in pts]
    for _ in range(2):
        pts = [(pts[k - 1] + 2 * pts[k] + pts[(k + 1) % len(pts)]) / 4 for k in range(len(pts))]
    bm = bmesh.new()
    rings = []
    mid = sum(pts, Vector()) / len(pts)
    for k, p in enumerate(pts):
        t = (pts[(k + 1) % len(pts)] - pts[k - 1]).normalized()
        a = (p - mid).cross(t).normalized()
        b = t.cross(a)
        rings.append([bm.verts.new(p + (a * math.cos(q * math.pi / 4) + b * math.sin(q * math.pi / 4)) * r) for q in range(8)])
    for k in range(len(rings)):
        for q in range(8):
            bm.faces.new((rings[k - 1][q], rings[k - 1][(q + 1) % 8], rings[k][(q + 1) % 8], rings[k][q]))
    return new_obj(name, bm)


def solid(o, friction=8.0, thick=0.004):
    """Make an object something cloth lands on."""
    o.modifiers.new("col", "COLLISION")
    o.collision.thickness_outer = thick
    o.collision.cloth_friction = friction
    return o


def settle(objs, frames, pressure=0.0, gravity=1.0, weight=0.3, stiff=15.0, bend=0.02, grow=0.0, selfc=True, gap=0.004, quality=8, pin=None):
    """Run the cloth of all objs together for some frames and freeze them as they lie.

    weight is in kg per square metre (None: 0.3 kg a vertex, which suits a single sheet). Blender gives its mass to every vertex whatever the size of the faces, so with
    faces this small a plain 0.3 is thousands of times too heavy and no pressure can lift the cover."""
    sc = bpy.context.scene
    sc.frame_start, sc.frame_end = 1, frames
    sc.frame_set(1)
    for o in objs:
        m = o.modifiers.new("cloth", "CLOTH")
        s, c = m.settings, m.collision_settings
        s.quality, s.air_damping = quality, 0.05 if weight else 2.0
        s.mass = weight * sum(p.area for p in o.data.polygons) / len(o.data.vertices) if weight else 0.3
        s.tension_stiffness = s.compression_stiffness = stiff
        s.shear_stiffness, s.bending_stiffness = stiff / 3, bend
        s.tension_damping = s.compression_damping = s.shear_damping = 0.5 if weight else 10
        if pin:
            vg = o.vertex_groups.new(name="pin")
            vg.add([v.index for v in o.data.vertices if pin(v.co)], 1.0, "REPLACE")
            s.vertex_group_mass = "pin"
        s.effector_weights.gravity = gravity
        s.shrink_min = -grow
        if pressure:
            s.use_pressure = True
            s.uniform_pressure_force = pressure
        c.collision_quality, c.distance_min = 4, gap
        c.use_self_collision, c.self_distance_min, c.self_friction = selfc, min(gap, 0.004), 5  # far below the cell size, or every face touches its neighbours
        m.point_cache.frame_start, m.point_cache.frame_end = 1, frames
    t0 = time.time()
    for fr in range(1, frames + 1):
        sc.frame_set(fr)
        assert time.time() - t0 < 300, ([o.name for o in objs], fr, "the cloth takes far too long: look at its collisions")
    dg = bpy.context.evaluated_depsgraph_get()
    for o in objs:
        ev = o.evaluated_get(dg)
        co = np.empty(len(ev.data.vertices) * 3, dtype=np.float32)
        ev.data.vertices.foreach_get("co", co)
        assert np.isfinite(co).all() and np.abs(co).max() < 6, (o.name, "the cloth flew away")
        o.modifiers.clear()
        o.vertex_groups.clear()
        o.data.vertices.foreach_set("co", co)
        o.data.update()
    sc.frame_set(1)
    print(f"   settled {[o.name for o in objs]} in {time.time() - t0:.0f} s", flush=True)


def puff(name, w, l, flat, seed, round_, cell=0.0125):
    """A filled cover: blown up on its own without gravity, which would carry it off, then flattened to how full it is."""
    for again in range(4):  # a cover this light now and then folds up on itself instead of filling: sew it again
        o = cover(name, w, l, 0.05, cell, Matrix(), seed=seed + 100 * again, round_=round_)
        settle([o], 70, pressure=5.0, weight=0.25, stiff=45, bend=0.025 if l < 0.6 else 0.04, gravity=0.0, selfc=False)
        size = [max(v.co[k] for v in o.data.vertices) - min(v.co[k] for v in o.data.vertices) for k in range(3)]
        if size[0] > 0.72 * w and size[1] > 0.72 * l and size[2] < 0.75 * w:
            break
        print(f"   {name}: crumpled to {[round(q, 2) for q in size]}, sewn again", flush=True)
        bpy.data.objects.remove(o)
    else:
        raise AssertionError((name, "does not fill"))
    mid = sum((v.co for v in o.data.vertices), Vector()) / len(o.data.vertices)
    for v in o.data.vertices:
        v.co -= mid
        v.co.z *= flat
    return o


def welt(name, o, w, l, cell=0.0125, r=0.0034):
    """The cord sewn into a cushion's seam: it follows the rim of the cover (the order `cover` made its vertices in)."""
    nx, ny = max(4, round(w / cell)), max(4, round(l / cell))
    at = lambda i, j: i * (ny + 1) + j  # the upper sheet comes first, row by row
    rim = [at(i, 0) for i in range(nx)] + [at(nx, j) for j in range(ny)] + [at(i, ny) for i in range(nx, 0, -1)] + [at(0, j) for j in range(ny, 0, -1)]
    return piping(name, [o.data.vertices[k].co.copy() for k in rim], r)


def quilt(o, nx, ny, full, seed, open_edge=False):
    """Fill a draped sheet: a duvet is two covers with down between them, thick in the middle, thin at its seams, and never
    of one thickness. `open_edge`: the last row is a fold, not a seam, and stays thick."""
    me = o.data
    me.calc_loop_triangles()
    co, no = [v.co.copy() for v in me.vertices], [v.normal.copy() for v in me.vertices]
    flip = -1 if sum(n.z for n in no) < 0 else 1
    bm = bmesh.new()
    top, low = {}, {}
    for i in range(nx + 1):
        for j in range(ny + 1):
            p, n = co[i * (ny + 1) + j], no[i * (ny + 1) + j] * flip
            edge = min(i if i < nx / 2 or not open_edge else nx, nx - i if not open_edge else nx, j, ny - j) / 5
            k = min(1.0, edge) ** 0.5
            k *= 1.0 + 0.55 * noise.noise(Vector((p.x * 3.1, p.y * 3.1, seed))) + 0.22 * noise.noise(Vector((p.x * 11, p.y * 7, seed + 5)))
            crease = 0.16 * (1 - abs(noise.noise(Vector((p.x * 5 + p.y * 2, p.y * 2.2, seed + 9))))) ** 8  # a few sharp folds
            top[i, j] = bm.verts.new(p + n * max(0.0008, full * (k - crease * min(1.0, edge))))
            low[i, j] = bm.verts.new(p - n * 0.004 * min(1.0, edge + 0.1))
    for i in range(nx):
        for j in range(ny):
            q = ((i, j), (i + 1, j), (i + 1, j + 1), (i, j + 1))
            bm.faces.new([top[c] for c in q])
            bm.faces.new([low[c] for c in reversed(q)])
    rim = [(i, 0) for i in range(nx)] + [(nx, j) for j in range(ny)] + [(i, ny) for i in range(nx, 0, -1)] + [(0, j) for j in range(ny, 0, -1)]
    for a, b in zip(rim, rim[1:] + rim[:1]):
        bm.faces.new((top[a], low[a], low[b], top[b]))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
    bm.to_mesh(me)
    bm.free()
    me.update()


def tree_of(objs):
    verts, faces = [], []
    for o in objs:
        k = len(verts)
        verts += [v.co.copy() for v in o.data.vertices]
        faces += [[k + i for i in p.vertices] for p in o.data.polygons]
    return BVHTree.FromPolygons(verts, faces)


def reach(o, objs, way):
    """How far o can move along way before it touches objs."""
    a, b = tree_of([o]), tree_of(objs)
    d = [h[3] for h in (b.ray_cast(v.co, way) for v in o.data.vertices) if h[0]]
    d += [h[3] for h in (a.ray_cast(v.co, -way) for q in objs for v in q.data.vertices) if h[0]]
    assert d, (o.name, "nothing to rest on that way")
    return min(d)


def rest(o, M, behind, floor, seat=None, sink=0.012):
    """Put o at M, lower it onto the mattress (a height) or the seat cushions and push it back against what is behind it.
    It sinks in a little, and what would go through a flat mattress is pressed flat."""
    o.data.transform(M)
    down, back = Vector((0, 0, -1)), Vector((1 if floor is not None else -1, 0, 0))
    for way in (down, back):
        if way is down:
            step = min(v.co.z for v in o.data.vertices) - floor + 2 * sink if floor is not None else reach(o, seat, down) + sink
        else:
            step = reach(o, behind, back) + sink
        for v in o.data.vertices:
            v.co += way * step
    if floor is not None:
        for v in o.data.vertices:
            v.co.z = max(v.co.z, floor + 0.001)
    lo, hi = (Vector([f(v.co[k] for v in o.data.vertices) for k in range(3)]) for f in (min, max))
    print(f"   {o.name}: x {lo.x:.2f}..{hi.x:.2f}, y {lo.y:.2f}..{hi.y:.2f}, z {lo.z:.2f}..{hi.z:.2f}", flush=True)


def smooth(o, levels=1, thick=0.0):
    if thick:
        m = o.modifiers.new("thick", "SOLIDIFY")
        m.thickness, m.offset = thick, 0.0
    if levels:
        m = o.modifiers.new("sub", "SUBSURF")
        m.levels = m.render_levels = levels
    me = bpy.data.meshes.new_from_object(o.evaluated_get(bpy.context.evaluated_depsgraph_get()))
    o.modifiers.clear()
    old, o.data = o.data, me
    bpy.data.meshes.remove(old)
    for p in me.polygons:
        p.use_smooth = True
    return o


def panel(name, x, y0, y1, z0, z1, depth, bulge):
    """One upholstered channel of a headboard, its front towards -x."""
    bm = bmesh.new()
    n, m = 14, 36
    g = [[bm.verts.new((x - bulge * (1 - abs(2 * i / n - 1) ** 3) ** 0.8 * (1 - abs(2 * j / m - 1) ** 14), y0 + (y1 - y0) * i / n, z0 + (z1 - z0) * j / m)) for j in range(m + 1)] for i in range(n + 1)]
    for i in range(n):
        for j in range(m):
            bm.faces.new((g[i][j], g[i][j + 1], g[i + 1][j + 1], g[i + 1][j]))
    ret = bmesh.ops.extrude_edge_only(bm, edges=[e for e in bm.edges if len(e.link_faces) == 1])
    for v in ret["geom"]:
        if isinstance(v, bmesh.types.BMVert):
            v.co.x = x + depth
    return new_obj(name, bm)


def tilt(x, y, z, lean, yaw=0.0, roll=0.0):
    return Matrix.Translation((x, y, z)) @ Matrix.Rotation(yaw, 4, "Z") @ Matrix.Rotation(lean, 4, "Y") @ Matrix.Rotation(roll, 4, "X")


# ---------------------------------------------------------------- the items
def bed(tag, W, L, wall=0):
    """wall: -1 or 1 when that side (y) stands against a wall."""
    hd, ft, hw = L / 2, -L / 2, W / 2
    keep = {}
    n = max(4, round(W / 0.2))
    for k in range(n):
        keep[f"head{k}/upholstery"] = panel(f"head{k}", hd - 0.085, -hw + W * k / n + 0.0015, -hw + W * (k + 1) / n - 0.0015, 0.10, 1.10, 0.02, 0.035)
    keep["headback/upholstery"] = rbox("headback", hd - 0.07, hd - 0.005, -hw, hw, 0.08, 1.105, 0.015)
    keep["frame/upholstery"] = rbox("frame", ft + 0.02, hd - 0.07, -hw + 0.005, hw - 0.005, 0.10, 0.33, 0.025)
    for sx in (ft + 0.12, hd - 0.2):
        for sy in (-hw + 0.1, hw - 0.1):
            keep[f"leg{sx:.1f}{sy:.1f}/oak"] = rbox("leg", sx - 0.025, sx + 0.025, sy - 0.025, sy + 0.025, 0.0, 0.11, 0.006, 2)
    mattress = keep["mattress/sheet"] = rbox("mattress", ft + 0.05, hd - 0.13, -hw + 0.045, hw - 0.045, 0.32, 0.57, 0.055, 6)
    body = [solid(o) for o in (mattress, keep["frame/upholstery"], keep["headback/upholstery"])]
    if wall:
        body.append(solid(rbox("wall", ft - 1, hd + 0.2, wall * hw + min(0, wall * 0.2) + 0.004 * wall, wall * hw + max(0, wall * 0.2) + 0.004 * wall, 0.0, 1.6, 0.01)))
    # two sleeping pillows lean on the headboard (one on a narrow bed), accent cushions lean on them
    pil, front = [], []
    for k, y in enumerate((-W / 4.1, W / 4.1) if W > 1.3 else (0.0,)):
        o = puff(f"pillow{k}", 0.46, 0.68, 0.72, k, 0.05)
        rest(o, tilt(hd - 0.5, y, 1.0, -0.92 - 0.05 * k, 0.04 * (-1) ** k), [keep["headback/upholstery"]] + [v for q, v in keep.items() if q.startswith("head")], 0.57)
        pil.append(o)
        keep[f"pillow{k}/sheet"] = o
    for k, y in enumerate((-W / 4.6, W / 4.6) if W > 1.3 else (0.05,)):
        o = puff(f"cushion{k}", 0.43, 0.43, 0.84, 10 + k, 0.04)
        rest(o, tilt(hd - 0.8, y, 1.0, -1.02 + 0.06 * k, 0.10 * (-1) ** k, 0.05 * (-1) ** k), pil, 0.57)
        front.append(o)
        keep[f"cushion{k}/{'accent' if k == 0 else 'accent2'}"] = o
        keep[f"cord{k}/{'accent' if k == 0 else 'accent2'}"] = welt("cord", o, 0.43, 0.43)
    # the duvet: longer and wider than the mattress, so it hangs over the foot and the sides
    drop = 0.30
    x0, x1 = ft - drop + 0.05, hd - 0.66
    y0, y1 = -hw - drop + 0.06, hw + drop - 0.06
    if wall:
        y0, y1 = (y0, hw - 0.02) if wall > 0 else (-hw + 0.02, y1)

    def tucked(v):  # beside a wall nothing hangs down to hold the cloth, so it would slide off the other side
        return bool(wall) and v.y * wall > hw - 0.045 and v.x > ft + 0.1

    duvet = keep["duvet/linen"] = sheet("duvet", x0, x1, y0, y1, 0.60, 0.018, 3)
    settle([duvet], 90, weight=None, stiff=12, bend=0.18, grow=0.065, gap=0.012, quality=6,
           pin=lambda v: v.x > x1 - 0.03 and abs(v.y) < hw - 0.2 or tucked(v))
    quilt(duvet, round((x1 - x0) / 0.018), round((y1 - y0) / 0.018), 0.034, 3)
    solid(duvet, friction=25, thick=0.006)
    # its head end turned down, so the lining shows: a band that lies on it with a soft fold towards the pillows
    fx0, fx1 = x1 - 0.36, x1 + 0.015
    # beside a wall its pinned edge stays where it starts: from 0.70 m it stood 10 cm over the duvet as a flap in the air
    # (Wangsuk 59A, 2026-12-17), so it starts where the throw does
    turn = keep["turn/sheet"] = sheet("turn", fx0, fx1, y0 + 0.004, y1 - 0.004, 0.63 if wall else 0.70, 0.018, 8)
    settle([turn], 70, weight=None, stiff=12, bend=0.2, grow=0.03, gap=0.006, quality=8, pin=tucked if wall else None)
    quilt(turn, round((fx1 - fx0) / 0.018), round((y1 - y0 - 0.008) / 0.018), 0.022, 8, open_edge=True)
    tx, yc, half = ft + 0.42, (y0 + y1) / 2, (y1 - y0) / 2 + (0.03 if not wall else 0.0)
    throw = keep["throw/throw"] = sheet("throw", tx - 0.28, tx + 0.28, yc - half, yc + half, 0.63 if wall else 0.70, 0.015, 5)
    settle([throw], 80, weight=None, stiff=12, bend=0.15, grow=0.03, gap=0.005, quality=8, pin=tucked if wall else None)
    for k, o in keep.items():
        o.modifiers.clear()
        if k.startswith(("pillow", "cushion")):
            smooth(o, 1)
        elif k.startswith(("duvet", "turn")):
            smooth(o, 1)
        elif k.startswith("throw"):
            smooth(o, 1, 0.006)
    return keep


def sofa(tag, D, Lg):
    """x forward: D deep, Lg long. Seat cushions, back cushions and scatter cushions are sewn covers.
    Under 1.2 m it is the armchair of the same set: one seat, slimmer arms, one cushion."""
    fr, bk, hl = D / 2, -D / 2, Lg / 2
    single = Lg < 1.2
    arm, base = 0.12 if single else 0.17, 0.30
    keep = {}
    for sx in (bk + 0.08, fr - 0.09):
        for sy in (-hl + 0.1, hl - 0.1):
            keep[f"foot{sx:.1f}{sy:.1f}/oak"] = rbox("foot", sx - 0.022, sx + 0.022, sy - 0.022, sy + 0.022, 0.0, 0.13, 0.006, 2)
    keep["base/sofa"] = rbox("base", bk + 0.01, fr - 0.015, -hl + 0.01, hl - 0.01, 0.12, base, 0.02)
    keep["back/sofa"] = rbox("back", bk, bk + 0.17, -hl + arm - 0.02, hl - arm + 0.02, 0.14, 0.72, 0.045, 6)
    for s in (-1, 1):
        a, b = sorted((s * hl, s * (hl - arm)))
        keep[f"arm{s}/sofa"] = rbox("arm", bk, fr, a, b, 0.125, 0.585, 0.045, 6)
    for o in list(keep.values()):
        solid(o)
    n, inner = 1 if single else 2, Lg - 2 * arm
    seats, rims = [], []
    for k in range(n):
        sy = inner / n - 0.010
        y = -inner / 2 + inner * (k + 0.5) / n
        o, r = block(f"seat{k}", fr - 0.0 - (bk + 0.17), sy, 0.145, 0.022, Matrix.Translation(((fr + bk + 0.17) / 2 + 0.008, y, base + 0.085)), 0.012)
        seats.append(o)
        rims.append(r)
        keep[f"seat{k}/sofa"] = o
    for k, o in enumerate(seats):
        foam(o, k)
    for k, o in enumerate(seats):
        for q, r in enumerate(rims[k]):
            keep[f"seatcord{k}{q}/sofa"] = piping("cord", [o.data.vertices[i].co.copy() for i in r])
    backs = []
    for k in range(n):
        y = -inner / 2 + inner * (k + 0.5) / n
        o = puff(f"backc{k}", 0.42 if single else 0.50, inner / n + (0.0 if single else 0.035), 0.84, 20 + k, 0.06 if single else 0.05)
        rest(o, tilt(0.2, y, 1.0, -1.36 + 0.02 * k, 0.01 * (-1) ** k), [keep["back/sofa"]], None, seats)
        backs.append(o)
        keep[f"backc{k}/sofa"] = o
        keep[f"backcord{k}/sofa"] = welt("cord", o, 0.42 if single else 0.50, inner / n + (0.0 if single else 0.035))
    wide = 0.38 if single else 0.45
    for k, (y, yaw, mat) in enumerate(((0.0, 0.1, "accent"),) if single else ((-inner / 2 + 0.26, 0.24, "accent"), (inner / 2 - 0.28, -0.22, "accent2"))):
        o = puff(f"scatter{k}", wide, wide, 0.84, 30 + k, 0.04)
        rest(o, tilt(0.5, y, 1.0, -1.18, yaw, 0.06 * (-1) ** k), backs, None, seats)
        keep[f"scatter{k}/{mat}"] = o
        keep[f"scattercord{k}/{mat}"] = welt("cord", o, wide, wide)
    for k, o in keep.items():
        o.modifiers.clear()
        if k.startswith(("seat", "backc", "scatter")) and "cord" not in k:
            smooth(o, 1)
    return keep


def curved(tag, D, Lg, sag, depth):
    """An armless sofa bent round the sitters (a crescent), x forward: its footprint D deep and Lg long, the two ends sag forward
    of the middle of the back, the seat depth deep. The same shape the presale builders draw as hard boards (Gwangju 114A2's
    curved_sofa): here the body is an upholstered shell, the two seats foam in sewn covers bent along the arc, and the back
    and scatter cushions filled covers, each leaning on the back where it stands."""
    bt, base = 0.2, 0.30
    chord = Lg - 0.06
    Ro = (chord ** 2 / 4 + sag ** 2) / (2 * sag)
    Ri, half = Ro - depth, math.asin(chord / 2 / Ro)
    assert sag + depth <= D + 0.02, (tag, "the sofa is deeper than its place", sag + depth, D)
    cx = -(D / 2 - 0.01) + Ro  # the arc's centre: the middle of the back stands 1 cm inside the footprint

    def at(phi, r):
        return cx - r * math.cos(phi), r * math.sin(phi)

    def sweep(name, prof, phi0, phi1, n=48):
        bm = bmesh.new()
        rings = [[bm.verts.new((*at(phi0 + (phi1 - phi0) * k / n, r), z)) for r, z in prof] for k in range(n + 1)]
        for k in range(n):
            for q in range(len(prof)):
                bm.faces.new((rings[k][q], rings[k][(q + 1) % len(prof)], rings[k + 1][(q + 1) % len(prof)], rings[k + 1][q]))
        bm.faces.new(rings[0])
        bm.faces.new(rings[-1][::-1])
        bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
        bmesh.ops.bevel(bm, geom=[e for e in bm.edges if e.is_manifold and e.calc_face_angle(0) > 0.8], offset=0.04, segments=5,
                        affect="EDGES", profile=0.5, clamp_overlap=True)
        return new_obj(name, bm)

    def bend(o, phi_c, Rm):  # a straight piece made with y along the arc and x towards the centre, laid on the arc
        for v in o.data.vertices:
            x, y = at(phi_c + v.co.y / Rm, Rm - v.co.x)
            v.co.x, v.co.y = x, y

    def around(phi):  # turns the sofa so the place at phi has its back towards -x, where rest() pushes
        return Matrix.Translation((cx, 0, 0)) @ Matrix.Rotation(phi, 4, "Z") @ Matrix.Translation((-cx, 0, 0))

    def lean(o, phi, M, behind, seats):
        T, both = around(phi), list({id(q): q for q in behind + seats}.values())
        for q in both:
            q.data.transform(T)
        rest(o, M, behind, None, seats)
        for q in both + [o]:
            q.data.transform(T.inverted())

    keep = {}
    k = 0
    for phi in (-0.85 * half, 0.0, 0.85 * half):
        for r in (Ri + 0.07, Ro - 0.06):
            bm = bmesh.new()
            bmesh.ops.create_cone(bm, cap_ends=True, segments=16, radius1=0.011, radius2=0.017, depth=0.12,
                                  matrix=Matrix.Translation((*at(phi, r), 0.06)))
            keep[f"foot{k}/oak"] = new_obj("foot", bm)
            k += 1
    body = keep["body/sofa"] = sweep("body", [(Ri, 0.12), (Ro, 0.12), (Ro, 0.78), (Ro - bt, 0.78), (Ro - bt, base), (Ri, base)], -half, half)
    Rm, sd = (Ri + Ro - bt) / 2, Ro - bt - Ri  # the seats' middle radius and depth
    g = 0.005 / Rm
    seats = []
    for k, (a0, a1) in enumerate(((-half + 0.012, -g), (g, half - 0.012))):
        o, rims = block(f"seat{k}", sd - 0.01, (a1 - a0) * Rm, 0.145, 0.022, Matrix.Translation((0.0, 0.0, base + 0.085)), 0.012)
        foam(o, k)
        bend(o, (a0 + a1) / 2, Rm)
        seats.append(o)
        keep[f"seat{k}/sofa"] = o
        for q, r in enumerate(rims):
            keep[f"seatcord{k}{q}/sofa"] = piping("cord", [o.data.vertices[i].co.copy() for i in r])
    backs, n = [], 3
    for k in range(n):
        phi = -half + 2 * half * (k + 0.5) / n
        w = 2 * half / n * (Ro - bt) + 0.03
        o = puff(f"backc{k}", 0.48, w, 0.84, 20 + k, 0.05)
        lean(o, phi, tilt(cx - (Ro - bt) + 0.45, 0.0, 1.0, -1.36 + 0.02 * k, 0.0, 0.01 * (-1) ** k), [body], seats)
        backs.append(o)
        keep[f"backc{k}/sofa"] = o
        keep[f"backcord{k}/sofa"] = welt("cord", o, 0.48, w)
    for k, (f, mat, yaw) in enumerate(((-0.7, "accent2", 0.22), (-0.15, "accent", -0.1), (0.62, "accent2", -0.24))):  # the builder's three
        o = puff(f"scatter{k}", 0.44, 0.44, 0.84, 30 + k, 0.04)
        lean(o, f * half, tilt(cx - (Ro - bt) + 0.55, 0.0, 1.0, -1.18, yaw, 0.06 * (-1) ** k), backs, seats)
        keep[f"scatter{k}/{mat}"] = o
        keep[f"scattercord{k}/{mat}"] = welt("cord", o, 0.44, 0.44)
    for k, o in keep.items():
        o.modifiers.clear()
        if k.startswith(("seat", "backc", "scatter")) and "cord" not in k:
            smooth(o, 1)
    return keep


def rectangle(f):
    """(a, b): the sides of a plan rectangle along x and along y."""
    return f["x1"] - f["x0"], f["y1"] - f["y0"]


def items(entries):
    """{item name: function(name) -> {part: object}} for the beds, sofas and armchairs among the entries."""
    out = {}
    for f in entries:
        if f.get("type") == "bed":
            if "width" in f:
                W, L = f["width"], f["length"]
            else:
                a, b = rectangle(f)
                L, W = (a, b) if f["head"][1] == "x" else (b, a)
            out[f"bed_{round(W * 100)}x{round(L * 100)}"] = lambda t, W=W, L=L, wall=f.get("wall", 0): bed(t, W, L, wall)
        elif f.get("type") == "sofa":
            if "depth" in f:
                D, Lg = f["depth"], f["length"]
            else:
                a, b = rectangle(f)
                D, Lg = (a, b) if f["face"][1] == "x" else (b, a)
            out[f"sofa_{round(D * 100)}x{round(Lg * 100)}"] = lambda t, D=D, Lg=Lg: sofa(t, D, Lg)
        elif f.get("type") == "armchair":
            out[f"armchair_{round(f['depth'] * 100)}x{round(f['width'] * 100)}"] = lambda t, f=f: sofa(t, f["depth"], f["width"])
        elif f.get("type") == "curved_sofa":
            a, b = rectangle(f)
            D, Lg = (a, b) if f["face"][1] == "x" else (b, a)
            out[f"curved_sofa_{round(D * 100)}x{round(Lg * 100)}"] = lambda t, D=D, Lg=Lg, f=f: curved(t, D, Lg, f.get("sag", 0.16), f.get("depth", 0.84))
    return out


def load_items(path, key=None):
    data = json.load(open(path, encoding="utf-8"))
    if isinstance(data, dict):
        data = data[key or "items"]
    return data


def build(tag, make, out):
    """Make one item and write <out>/<tag>.blend; returns the collection's objects."""
    bpy.ops.wm.read_factory_settings(use_empty=True)
    t0 = time.time()
    coll = bpy.data.collections.new(tag)
    for part, o in make(tag).items():
        o["part"] = part
        o.name = o.data.name = f"{tag}/{part}"
        coll.objects.link(o)
    print(f"{tag}: {len(coll.objects)} parts, {sum(len(o.data.polygons) for o in coll.objects)} faces, {time.time() - t0:.0f} s", flush=True)
    bpy.data.libraries.write(os.path.join(out, f"{tag}.blend"), {coll}, fake_user=True, compress=True)
    return list(coll.objects)


def look(tag, out, cols=COLOURS):
    sc = bpy.context.scene
    mats = {}
    for o in [o for o in sc.objects if o.type == "MESH"]:
        if not o.get("part"):
            o.hide_render = True
            continue
        k = o["part"].split("/")[1]
        if k not in mats:
            m = mats[k] = bpy.data.materials.new(k)
            m.use_nodes = True
            m.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (*cols[k], 1)
            m.node_tree.nodes["Principled BSDF"].inputs["Roughness"].default_value = 0.9
        o.data.materials.clear()
        o.data.materials.append(mats[k])
    bpy.ops.mesh.primitive_plane_add(size=30)
    bpy.context.object["part"] = "x/y"
    sun = bpy.data.objects.new("s", bpy.data.lights.new("s", "SUN"))
    sun.data.energy, sun.data.angle = 3.0, 0.1
    sun.rotation_euler = (math.radians(55), 0, math.radians(-50))
    sc.collection.objects.link(sun)
    w = sc.world = bpy.data.worlds.new("w")
    w.use_nodes = True
    w.node_tree.nodes["Background"].inputs[0].default_value = (0.9, 0.93, 1, 1)
    w.node_tree.nodes["Background"].inputs[1].default_value = 0.5
    cam = sc.camera = bpy.data.objects.new("c", bpy.data.cameras.new("c"))
    cam.data.lens = 35
    sc.collection.objects.link(cam)
    s = -1 if tag.startswith("bed") else 1
    cam.location = (s * 2.7, -1.7, 1.75)
    cam.rotation_euler = (Vector((0, 0, 0.42)) - cam.location).to_track_quat("-Z", "Y").to_euler()
    sc.render.engine = "CYCLES"
    p = bpy.context.preferences.addons["cycles"].preferences
    p.compute_device_type = "OPTIX"
    p.get_devices()
    for d in p.devices:
        d.use = d.type == "OPTIX"
    sc.cycles.device, sc.cycles.samples, sc.cycles.use_denoising = "GPU", 64, True
    sc.view_settings.view_transform = "AgX"
    sc.render.resolution_x, sc.render.resolution_y = 1200, 800
    sc.render.filepath = os.path.join(out, f"check_{tag}.png")
    bpy.ops.render.render(write_still=True)


def selftest():
    """One narrow bed beside a wall, a two-seat sofa and an armchair, sewn for real (cloth on the CPU), checked by their numbers."""
    import tempfile

    tmp = tempfile.mkdtemp(prefix="softkit-selftest-")
    entries = [{"type": "bed", "width": 0.9, "length": 1.9, "wall": 1},
               {"type": "sofa", "x0": 0, "x1": 0.9, "y0": 0, "y1": 2.0, "face": "+x"},
               {"type": "armchair", "depth": 0.78, "width": 0.8},
               {"type": "curved_sofa", "x0": 0, "x1": 0.96, "y0": 0, "y1": 2.15, "face": "+x", "sag": 0.13, "depth": 0.82},  # 114A2's
               {"type": "table", "width": 1}]  # not one of ours: ignored
    todo = items(entries)
    assert sorted(todo) == ["armchair_78x80", "bed_90x190", "curved_sofa_96x215", "sofa_90x200"], sorted(todo)
    assert sorted(items([{"type": "bed", "x0": 7.75, "x1": 8.77, "y0": 6.25, "y1": 8.2, "head": "+y", "wall": -1},
                         {"type": "bed", "x0": 0, "x1": 2.1, "y0": 0, "y1": 1.6, "head": "-x"}])) == ["bed_102x195", "bed_160x210"]
    got = {}
    for tag, make in todo.items():
        objs = build(tag, make, tmp)
        bpy.ops.wm.read_factory_settings(use_empty=True)
        with bpy.data.libraries.load(os.path.join(tmp, tag + ".blend")) as (src, to):
            assert list(src.collections) == [tag], src.collections
            to.collections = [tag]
        loaded = list(to.collections[0].objects)
        assert len(loaded) == len(objs) > 8, (tag, len(objs))
        got[tag] = []  # (part, vertices): copied now, the next item resets the scene
        for o in loaded:
            co = np.empty(len(o.data.vertices) * 3, dtype=np.float32)
            o.data.vertices.foreach_get("co", co)
            assert np.isfinite(co).all() and np.abs(co).max() < 3.0, (o.name, "geometry flew away")
            assert o.get("part") and o["part"].split("/")[1] in COLOURS and o.name.startswith(tag + "/"), (o.name, o.get("part"))
            assert len(o.data.polygons) > 0
            got[tag].append((o["part"], co.reshape(-1, 3)))

    def box(tag, prefix):
        pts = np.concatenate([co for part, co in got[tag] if part.startswith(prefix)])
        return pts.min(0), pts.max(0)

    # the bed: 1.9 long (x), 0.9 wide (y), +x the headboard; z = 0 the floor
    lo, hi = box("bed_90x190", "")
    assert lo[2] > -0.01 and 1.0 < hi[2] < 1.2, (lo, hi)  # the headboard is the tallest thing
    assert lo[0] > -0.95 - 0.40 and hi[0] < 0.95 + 0.01 and abs(lo[1]) < 0.45 + 0.35 and hi[1] < 0.45 + 0.05, (lo, hi)  # the duvet hangs 0.3 m at the foot and the free side; the wall side holds at the mattress
    mat_top = box("bed_90x190", "mattress")[1][2]
    assert 0.55 < mat_top < 0.58, mat_top
    for p in ("pillow0", "cushion0"):
        l, h = box("bed_90x190", p)
        assert l[2] > mat_top - 0.04 and h[2] < 0.95 and l[0] > 0.0, (p, l, h)  # on the mattress, by the headboard
    d_lo, d_hi = box("bed_90x190", "duvet")
    assert 0.58 < d_hi[2] < 0.80 and 0.0 < d_lo[2] < 0.45 and d_lo[0] < -0.5 and d_hi[0] < 0.5, (d_lo, d_hi)  # lies over the mattress, hangs over the foot and the free side
    # the sofa: 0.9 deep (x), 2.0 long (y), +x the front
    lo, hi = box("sofa_90x200", "")
    assert lo[2] > -0.01 and hi[2] < 1.0 and abs(lo[0]) < 0.5 and abs(hi[0]) < 0.5 and abs(hi[1]) < 1.01, (lo, hi)
    names = {part.split("/")[0] for part, _ in got["sofa_90x200"]}
    seats = [p for p in names if p.startswith("seat") and "cord" not in p]
    assert len(seats) == 2 and any(p.startswith("scatter") for p in names), names
    s_lo, s_hi = box("sofa_90x200", "seat0")
    assert 0.30 < s_hi[2] < 0.55 and s_lo[2] > 0.25, (s_lo, s_hi)  # a seat cushion sits on the base
    b_lo, b_hi = box("sofa_90x200", "backc0")
    assert b_hi[2] > 0.5 and b_lo[0] < 0.0, (b_lo, b_hi)  # the back cushion leans on the back, above the seat
    # the armchair is the single-seat sofa
    assert len({part.split("/")[0] for part, _ in got["armchair_78x80"] if part.startswith("seat") and "cord" not in part}) == 1
    # the curved sofa: inside its 0.96 x 2.15 footprint, its ends 0.13 m forward of the middle of its back, cushions where a straight one has them
    lo, hi = box("curved_sofa_96x215", "")
    assert lo[2] > -0.01 and hi[2] < 1.0 and lo[0] > -0.49 and hi[0] < 0.5 and abs(lo[1]) < 1.08 and hi[1] < 1.08, (lo, hi)
    body = next(co for part, co in got["curved_sofa_96x215"] if part.startswith("body/"))
    mid, end = body[np.abs(body[:, 1]) < 0.05, 0].min(), body[np.abs(body[:, 1]) > 1.0, 0].min()
    assert 0.08 < end - mid < 0.18, (mid, end)
    s_lo, s_hi = box("curved_sofa_96x215", "seat0")
    assert 0.30 < s_hi[2] < 0.55 and s_lo[2] > 0.25, (s_lo, s_hi)
    b_lo, b_hi = box("curved_sofa_96x215", "backc1")
    assert b_hi[2] > 0.6 and b_lo[0] < 0.0 and abs(b_lo[1] + b_hi[1]) < 0.1, (b_lo, b_hi)  # the middle back cushion leans on the middle of the back
    import shutil

    shutil.rmtree(tmp, ignore_errors=True)
    print("softkit selftest ok:", {t: len(v) for t, v in got.items()})


def main(argv):
    import argparse

    ap = argparse.ArgumentParser(prog="softkit.py", description=__doc__.split("\n\n")[0])
    ap.add_argument("--items", help="JSON file of the items")
    ap.add_argument("--key", help="the key of the list inside an object (default: items)")
    ap.add_argument("--out", help="folder for the .blend files (default: $BLUEPRINT_OUT/soft or SKILL_DIR/blueprint-out/soft)")
    ap.add_argument("--only", help="one item name, e.g. bed_102x195")
    ap.add_argument("--colours", help="JSON {material: [r, g, b]} for --look (default: grey-brown illustration colours)")
    ap.add_argument("--look", action="store_true", help="render each item to <out>/check_<item>.png (GPU)")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args(argv)
    if a.selftest:
        return selftest()
    if not a.items:
        ap.error("--items is required")
    out = os.path.abspath(a.out or os.path.join(os.environ.get("BLUEPRINT_OUT", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "blueprint-out")), "soft"))
    os.makedirs(out, exist_ok=True)
    todo = items(load_items(a.items, a.key))
    assert not a.only or a.only in todo, (a.only, sorted(todo))
    cols = {**COLOURS, **{k: tuple(v) for k, v in json.load(open(a.colours, encoding="utf-8")).items()}} if a.colours else COLOURS
    for tag, make in todo.items():
        if a.only and tag != a.only:
            continue
        build(tag, make, out)
        if a.look:
            look(tag, out, cols)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    main(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else [])
