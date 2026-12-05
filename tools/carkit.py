"""Get parked cars ready from a licensed car pack: one cars.blend with one mesh per kind, nose along +x, standing on z = 0.

    blender -b --factory-startup -P tools/carkit.py -- --pack cars.glb --licence cars/LICENCE.md --out parts/cars
        [--kinds kinds.json] [--lit hatch] [--wheel-prefix Wheel_] [--look]
    blender -b --factory-startup -P tools/carkit.py -- --selftest

The pack is a glTF/GLB of a few cars, each a node (an empty) with its body, glass, lamps ("optics") and trim as children
and its four wheels as separate empties near it. The tool retouches it for a film in which the camera looks at many cars:
  * every kind is turned so the nose points to +x, scaled to a length in metres (the sizes of cars sold where the film is
    set; an estimate, say so), centred and set on z = 0;
  * the paint is made to take the OBJECT's colour: the painted panels of the body texture (found by the pack's one paint
    roughness) become a mask, the base colour mixes from the texture to the object colour by that mask, with a clear coat,
    so one mesh serves every colour (`obj.color = (r, g, b, 1)` per car, with a ratio of paints written beforehand);
    trim, glass and tyres keep their own texture;
  * blank number plates (white with a dark rim, no text) are added front and rear at the heights you give, placed against
    the body by ray casts; the tool stops when a plate would hang in the air;
  * `--lit KIND` makes a second mesh `car_<KIND>_lit` whose red lamps shine (emission by the lamp texture's red), for the one
    car the camera follows at dusk; the white and orange lenses stay off. Default: `hatch` when the table has that kind
    (the finished project's choice), `--lit none` for no lit car.
Output: <out>/cars.blend with meshes named `car_<kind>` (and `car_<kind>_lit`) carrying `length`, `half_width` (with mirrors),
`wheel_back` and `wheel_front` (the distances from the middle of the car to the tyres' outer ends, to keep the tyres off a
wheel stop) as custom properties, and <out>/cars.credits.json. Load them from a scene with `bpy.data.libraries.load(blend)`
taking the meshes that start with `car_`.

LICENCE. The tool refuses to run without --licence: the licence file that came with the pack (an existing, non-empty file).
A CC BY pack may be shown in a film that is posted, but the credit has to be there: the upload description carries the pack's
title, author, link and licence, and what was changed. cars.credits.json lists the changes this tool made (scaled, repainted,
blank plates added, lamps made to light); the title, author and link are the person's to copy from the pack's page. No pack
file is part of this repository; download it yourself and keep it, with its licence, outside it.

--kinds is a JSON file {"sedan": ["Sedan Body", 4.80, 0.60, 0.42], ...}: kind -> [the pack's node name, length in metres,
height of the rear plate, height of the front plate] (a dict with node, length, rear_plate_z, front_plate_z also works). The
built-in table is that of the pack the finished project used: nodes "Sedan Body", "SUV Body", "Hatchback Body", "Compact Body",
"minivan body" and five kinds sedan 4.80 m, suv 4.85, hatch 4.30, compact 3.60, minivan 4.95. Its conventions are those of
the pack: wheels are empties called `<--wheel-prefix><x>...` (the four nearest to a body node, all sharing the first
len(prefix)+1 characters of their name), the body mesh's name ends in `_Body_0`, the lamp mesh's name has `_Optics_` in it, and
the body texture's paint has a roughness of 0.05-0.14 and metallic under 0.06 (it must cover 40-90% of the texture). A pack
that does not follow them stops with the assertion that says which one.

--look renders the cars to <out>/check_cars.png on the GPU (Cycles, OptiX); leave it out on a busy card.

The selftest builds a small pack of two cars in code (a box body with a painted texture, red tail and white head lamps, four
wheels), exports it as GLB, runs the whole tool on it and checks the result without rendering.
"""
import json
import math
import os
import shutil
import sys
import tempfile

import bpy
import numpy as np
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree

# kind: (node in the pack, length in metres, height of the rear plate, height of the front plate)
KINDS = {"sedan": ("Sedan Body", 4.80, 0.60, 0.42), "suv": ("SUV Body", 4.85, 0.62, 0.50), "hatch": ("Hatchback Body", 4.30, 0.55, 0.40),
         "compact": ("Compact Body", 3.60, 0.50, 0.38), "minivan": ("minivan body", 4.95, 0.62, 0.45)}
PLATE = (0.26, 0.055)  # half width, half height
WHEEL = "Wheel_"
CHANGES = ["scaled to the length of cars sold in the film's country (an estimate)", "repainted: the body colour is the object's colour",
           "blank number plates added", "tail lamps made to light on one car"]


def pixels(img):
    a = np.empty(img.size[0] * img.size[1] * 4, dtype=np.float32)
    img.pixels.foreach_get(a)
    return a.reshape(img.size[1], img.size[0], 4)


def textures(m):
    """(base colour, roughness and metal) images of a body material."""
    base = mr = None
    for n in m.node_tree.nodes:
        if n.type == "TEX_IMAGE":
            if any(l.to_socket.name == "Base Color" for l in n.outputs["Color"].links):
                base = n.image
            else:
                mr = n.image
    return base, mr


def paint(m, name):
    """Body material: the painted panels take the object's colour under clear coat, the trim keeps its own."""
    base, mr = textures(m)
    a, r = pixels(base), pixels(mr)
    body = (r[..., 1] > 0.05) & (r[..., 1] < 0.14) & (r[..., 2] < 0.06)  # the pack gives its paint one roughness of its own
    assert 0.4 < body.mean() < 0.9, (name, body.mean())
    v = a[..., :3].max(2)
    t = np.clip((v / np.percentile(v[body], 90) - 0.05) / 0.15, 0, 1)  # the gaps between the panels stay dark
    out = a.copy()
    out[body, :3] = 0.06
    out[..., 3] = np.where(body, t * t * (3 - 2 * t), 0.0)
    img = bpy.data.images.new(f"{name}_paint", base.size[0], base.size[1], alpha=True)
    img.alpha_mode = "CHANNEL_PACKED"
    img.pixels.foreach_set(out.astype(np.float32).ravel())
    img.pack()
    new = bpy.data.materials.new(f"car_{name}_body")
    new.use_nodes = True
    N, L = new.node_tree.nodes, new.node_tree.links
    b = N["Principled BSDF"]
    ti, tr, oi, sep = N.new("ShaderNodeTexImage"), N.new("ShaderNodeTexImage"), N.new("ShaderNodeObjectInfo"), N.new("ShaderNodeSeparateColor")
    ti.image, tr.image = img, mr
    mr.colorspace_settings.name = "Non-Color"
    L.new(tr.outputs["Color"], sep.inputs[0])

    def mix(kind, fac, x, y, to):
        n = N.new("ShaderNodeMix")
        n.data_type = kind
        s = {"RGBA": (6, 7, 2), "FLOAT": (2, 3, 0)}[kind]
        L.new(fac, n.inputs[0])
        for q, k in ((x, s[0]), (y, s[1])):
            if isinstance(q, float):
                n.inputs[k].default_value = q
            else:
                L.new(q, n.inputs[k])
        L.new(n.outputs[s[2]], to)

    fac = ti.outputs["Alpha"]
    mix("RGBA", fac, ti.outputs["Color"], oi.outputs["Color"], b.inputs["Base Color"])
    mix("FLOAT", fac, sep.outputs["Green"], 0.38, b.inputs["Roughness"])
    mix("FLOAT", fac, sep.outputs["Blue"], 0.25, b.inputs["Metallic"])
    L.new(fac, b.inputs["Coat Weight"])
    b.inputs["Coat Roughness"].default_value = 0.04
    return new


def plain(name, rgb, rough, metal=0.0):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    b = m.node_tree.nodes["Principled BSDF"]
    b.inputs["Base Color"].default_value = (*rgb, 1)
    b.inputs["Roughness"].default_value, b.inputs["Metallic"].default_value = rough, metal
    return m


def glow(m):
    """A copy of the lamp material whose red lenses shine; the white and orange ones stay off."""
    m = m.copy()
    m.name = "car_lamps_on"
    N, L = m.node_tree.nodes, m.node_tree.links
    b = N["Principled BSDF"]
    sep, k3, sub, up = N.new("ShaderNodeSeparateColor"), N.new("ShaderNodeMath"), N.new("ShaderNodeMath"), N.new("ShaderNodeMath")
    L.new(b.inputs["Base Color"].links[0].from_socket, sep.inputs[0])
    k3.operation, sub.operation, up.operation = "MULTIPLY", "SUBTRACT", "MULTIPLY"
    k3.inputs[1].default_value, up.inputs[1].default_value = 3.0, 3.5
    sub.use_clamp = True
    L.new(sep.outputs["Green"], k3.inputs[0])
    L.new(sep.outputs["Red"], sub.inputs[0])
    L.new(k3.outputs[0], sub.inputs[1])
    L.new(sub.outputs[0], up.inputs[0])
    L.new(up.outputs[0], b.inputs["Emission Strength"])
    b.inputs["Emission Color"].default_value = (1.0, 0.03, 0.015, 1)
    return m


def red_side(o, img):
    """Where the red lamps are, on average (world), and where all the lamps are."""
    px, uv = pixels(img), o.data.uv_layers[0].data
    red, every = [], []
    for p in o.data.polygons:
        u = sum((uv[k].uv for k in p.loop_indices), Vector((0, 0))) / len(p.loop_indices)
        c = px[int(u.y % 1 * px.shape[0]) % px.shape[0], int(u.x % 1 * px.shape[1]) % px.shape[1]]
        w = o.matrix_world @ p.center
        every.append(w)
        if c[0] > 0.25 and c[1] < 0.5 * c[0] and c[2] < 0.5 * c[0]:
            red.append(w)
    assert len(red) >= 4, (o.name, "no red lamps")
    return sum(red, Vector()) / len(red), sum(every, Vector()) / len(every)


def plate_at(tree, side, z):
    """Distance from the middle of the car to just outside its body behind an upright plate at height z (side -1: rear, 1: front)."""
    hits = [tree.ray_cast(Vector((side * 6, y * PLATE[0] / 10, z + h * PLATE[1] / 4)), Vector((-side, 0, 0)))[0] for y in range(-11, 12) for h in range(-5, 6)]
    assert all(hits), (side, z, "the plate would hang in the air")
    return max(side * h.x for h in hits)


def check_licence(path):
    """The licence file of the pack must exist and say something: the credit in the description depends on it."""
    if not path or not os.path.isfile(path) or os.path.getsize(path) == 0:
        sys.exit(f"carkit: no licence file ({path!r}). Download the pack with its licence, keep the licence file and give it with --licence: "
                 "the upload description has to carry the pack's title, author, link and licence, and what was changed.")
    return os.path.abspath(path)


def read_kinds(path):
    if not path:
        return dict(KINDS)
    raw = json.load(open(path, encoding="utf-8"))
    return {k: tuple(v) if isinstance(v, list) else (v["node"], v["length"], v["rear_plate_z"], v["front_plate_z"]) for k, v in raw.items()}


def make(pack, licence, out, kinds=None, lit=None, wheel=WHEEL):
    """Retouch every kind of the pack and write <out>/cars.blend; returns the cars (objects)."""
    licence = check_licence(licence)
    kinds = kinds or dict(KINDS)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=pack)
    bpy.context.view_layer.update()
    wheels = [o for o in bpy.data.objects if o.type == "EMPTY" and o.name.startswith(wheel)]
    white, rim = plain("car_plate", (0.80, 0.80, 0.78), 0.4), plain("car_plate_rim", (0.02, 0.02, 0.02), 0.5)
    taken, made = set(), []
    for kind, (node, length, zr, zf) in kinds.items():
        body = bpy.data.objects[node]
        at = body.matrix_world.translation.copy()
        mine = sorted(wheels, key=lambda w: (w.matrix_world.translation - at).length)[:4]
        assert not taken & {w.name for w in mine} and len({w.name.split(".")[0][:len(wheel) + 1] for w in mine}) == 1, (kind, [w.name for w in mine])
        taken |= {w.name for w in mine}
        parts = [o for r in [body] + mine for o in r.children_recursive if o.type == "MESH"]
        shell = next(o for o in body.children_recursive if o.name.endswith("_Body_0"))
        optics = next(o for o in body.children_recursive if "_Optics_" in o.name)
        red, lamps = red_side(optics, textures(optics.data.materials[0])[0])
        ahead = lamps - red
        ax = max((body.matrix_world.to_3x3() @ Vector(v) * s for v in ((1, 0, 0), (0, 1, 0), (0, 0, 1)) for s in (1, -1)),
                 key=lambda v: v.normalized().dot(ahead.normalized()))  # the node's own axis that points to the nose
        assert ax.normalized().dot(Vector((ahead.x, ahead.y, 0)).normalized()) > 0.97, (kind, ax, ahead)
        turn = Matrix.Rotation(-math.atan2(ax.y, ax.x), 4, "Z")
        pts = [turn @ shell.matrix_world @ v.co for v in shell.data.vertices]
        lo, hi = (Vector([f(p[k] for p in pts) for k in range(3)]) for f in (min, max))
        zmin = min((w.matrix_world @ Vector(c)).z for r in mine for w in r.children_recursive if w.type == "MESH" for c in w.bound_box)
        k = length / (hi.x - lo.x)
        fit = Matrix.Scale(k, 4) @ Matrix.Translation((-(lo.x + hi.x) / 2, -(lo.y + hi.y) / 2, -zmin)) @ turn
        coat = paint(shell.data.materials[0], kind)
        objs = []
        for o in parts:
            d = bpy.data.objects.new("part", o.data.copy())
            bpy.context.scene.collection.objects.link(d)
            for n, m in enumerate(d.data.materials):
                if m == shell.data.materials[0]:
                    d.data.materials[n] = coat
            d.matrix_world = fit @ o.matrix_world
            objs.append(d)
        bpy.context.view_layer.update()
        verts, faces = [], []
        for d in objs:
            base = len(verts)
            verts += [d.matrix_world @ v.co for v in d.data.vertices]
            faces += [[base + q for q in p.vertices] for p in d.data.polygons]
        tree = BVHTree.FromPolygons(verts, faces)
        for side, z in ((-1, zr), (1, zf)):
            face = plate_at(tree, side, z)
            for more, proud, m in ((0.008, 0.006, rim), (0.0, 0.010, white)):
                x, y, h = side * (face + proud), PLATE[0] + more, PLATE[1] + more
                pm = bpy.data.meshes.new("plate")
                q = [(x, -y, z - h), (x, y, z - h), (x, y, z + h), (x, -y, z + h)]
                pm.from_pydata(q, [], [(0, 1, 2, 3) if side > 0 else (3, 2, 1, 0)])
                pm.uv_layers.new(name=objs[0].data.uv_layers[0].name)
                pm.materials.append(m)
                d = bpy.data.objects.new("plate", pm)
                bpy.context.scene.collection.objects.link(d)
                objs.append(d)
        bpy.ops.object.select_all(action="DESELECT")
        for d in objs:
            d.select_set(True)
        bpy.context.view_layer.objects.active = objs[0]
        bpy.ops.object.join()
        car = bpy.context.view_layer.objects.active
        car.data.transform(car.matrix_world)
        car.matrix_world = Matrix()
        car.name, car.data.name = f"car_{kind}", f"car_{kind}"
        tyre = [(fit @ w.matrix_world.translation) for w in mine]
        r = max(p.z for p in tyre)
        co = np.array([v.co for v in car.data.vertices])
        car.data["wheel_back"], car.data["wheel_front"] = r - min(p.x for p in tyre), r + max(p.x for p in tyre)
        car.data["half_width"], car.data["length"] = float(np.abs(co[:, 1]).max()), float(np.ptp(co[:, 0]))
        assert abs(co[:, 2].min()) < 0.02 and car.data["length"] < max(5.0, length + 0.2) and car.data["half_width"] < 1.15, (kind, co.min(0), co.max(0))
        print(f"{kind}: scale {k:.3f}, {car.data['length']:.2f} x {2 * car.data['half_width']:.2f} (with mirrors) x {co[:, 2].max():.2f} m, "
              f"wheels {-car.data['wheel_back']:.2f}..{car.data['wheel_front']:.2f}, {len(car.data.polygons)} faces")
        made.append(car)
        if kind == lit:  # the car the camera follows has its tail lamps on
            lit_obj = bpy.data.objects.new(f"car_{kind}_lit", car.data.copy())
            lit_obj.data.name = f"car_{kind}_lit"
            for n, m in enumerate(lit_obj.data.materials):
                if m and m.name.startswith("Optics"):
                    lit_obj.data.materials[n] = glow(m)
            bpy.context.scene.collection.objects.link(lit_obj)
    assert lit is None or f"car_{lit}_lit" in bpy.data.meshes, f"--lit {lit}: no such kind"
    os.makedirs(out, exist_ok=True)
    blend = os.path.join(out, "cars.blend")
    keep = {c.data for c in made} | ({bpy.data.meshes[f"car_{lit}_lit"]} if lit else set())
    bpy.data.libraries.write(blend, keep, fake_user=True, compress=True)
    with open(os.path.join(out, "cars.credits.json"), "w", encoding="utf-8") as f:
        json.dump({"pack": os.path.basename(pack), "licence_file": licence, "changes": CHANGES if lit else CHANGES[:3],
                   "note": "copy the pack's title, author, link and licence from its page into the upload description, with these changes"}, f, indent=1)
    print("cars ->", blend, "| the description must carry the pack's title, author, link, licence and:", "; ".join(CHANGES))
    return made


def look(made, out):
    sc = bpy.context.scene
    for o in bpy.data.objects:
        o.hide_render = o not in made
    for k, c in enumerate(made):
        for turn, y in ((math.pi / 2, 0.0), (-math.pi / 2 + 0.5, 7.5)):
            o = bpy.data.objects.new("view", c.data)
            o.location, o.rotation_euler = (k * 3.0, y, 0), (0, 0, turn)
            o.color = [(0.75, 0.75, 0.73, 1), (0.012, 0.012, 0.014, 1), (0.30, 0.31, 0.32, 1), (0.75, 0.75, 0.73, 1), (0.06, 0.065, 0.07, 1)][k % 5]
            sc.collection.objects.link(o)
        c.hide_render = True
    bpy.ops.mesh.primitive_plane_add(size=200)
    bpy.context.object.data.materials.append(plain("floor", (0.3, 0.33, 0.33), 0.35))
    for x in range(-2, 16, 4):
        for y in (-4, 2, 9):
            l = bpy.data.lights.new("a", "AREA")
            l.shape, l.size, l.size_y, l.energy = "RECTANGLE", 0.2, 2.4, 110
            o = bpy.data.objects.new("a", l)
            o.location = (x, y, 2.8)
            sc.collection.objects.link(o)
    w = sc.world = bpy.data.worlds.new("w")
    w.use_nodes = True
    w.node_tree.nodes["Background"].inputs[0].default_value = (0.1, 0.11, 0.12, 1)
    cd = bpy.data.cameras.new("c")
    cam = sc.camera = bpy.data.objects.new("c", cd)
    sc.collection.objects.link(cam)
    cd.lens = 50
    cam.location = (6, -20, 3.4)
    cam.rotation_euler = (Vector((6, 2, 0.6)) - cam.location).to_track_quat("-Z", "Y").to_euler()
    sc.render.engine = "CYCLES"
    p = bpy.context.preferences.addons["cycles"].preferences
    p.compute_device_type = "OPTIX"
    p.get_devices()
    for d in p.devices:
        d.use = d.type == "OPTIX"
    sc.cycles.device, sc.cycles.samples, sc.cycles.use_denoising = "GPU", 64, True
    sc.view_settings.view_transform = "AgX"
    sc.render.resolution_x, sc.render.resolution_y = 1920, 800
    sc.render.filepath = os.path.join(out, "check_cars.png")
    bpy.ops.render.render(write_still=True)


# ---------------------------------------------------------------- selftest
def _image(name, width, height, fill, colourspace="sRGB"):
    img = bpy.data.images.new(name, width, height)
    img.colorspace_settings.name = colourspace  # before the pixels: changing it afterwards regenerates (blanks) the image
    px = np.zeros((height, width, 4), np.float32)
    fill(px)
    img.pixels.foreach_set(px.ravel())
    img.pack()
    return img


def _material(name, base, mr=None):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    N, L = m.node_tree.nodes, m.node_tree.links
    b = N["Principled BSDF"]
    t = N.new("ShaderNodeTexImage")
    t.image = base
    L.new(t.outputs["Color"], b.inputs["Base Color"])
    if mr:
        s, tm = N.new("ShaderNodeSeparateColor"), N.new("ShaderNodeTexImage")
        tm.image = mr
        L.new(tm.outputs["Color"], s.inputs[0])
        L.new(s.outputs["Green"], b.inputs["Roughness"])
        L.new(s.outputs["Blue"], b.inputs["Metallic"])
    return m


def _boxes(name, boxes, material):
    """boxes: [(centre, size, (u, v))] -> one mesh object with a UV map, every face of box k at the pixel (u, v)."""
    import bmesh

    bm = bmesh.new()
    uvl = bm.loops.layers.uv.new("UVMap")
    for (cx, cy, cz), (sx, sy, sz), uv in boxes:
        ret = bmesh.ops.create_cube(bm, size=1.0, calc_uvs=True)
        for v in ret["verts"]:
            v.co = Vector((cx + v.co.x * sx, cy + v.co.y * sy, cz + v.co.z * sz))
        if uv:
            for f in bm.faces:
                if all(v in ret["verts"] for v in f.verts):
                    for loop in f.loops:
                        loop[uvl].uv = uv
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    me.materials.append(material)
    o = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(o)
    return o


def _synthetic_pack(path):
    """Two cars as a glTF pack: a box body with a painted texture, a red lamp at the tail and a white one at the nose, four wheels."""
    bpy.ops.wm.read_factory_settings(use_empty=True)
    w = h = 32

    def base(px):
        px[..., :3] = 0.10
        for j in range(h):
            for i in range(w):
                if j < int(h * 0.7):
                    px[j, i, :3] = 0.65 if (i % 8) else 0.05  # painted panels with dark gaps between them
        px[..., 3] = 1

    def mr(px):
        px[..., 0], px[..., 1], px[..., 2], px[..., 3] = 0.0, 0.7, 0.9, 1.0  # trim: rough, metallic
        px[:int(h * 0.7), :, 1], px[:int(h * 0.7), :, 2] = 0.09, 0.02  # the paint

    def lamps(px):
        px[...] = (0.9, 0.9, 0.9, 1.0)
        px[:h // 2, :w // 2] = (0.9, 0.04, 0.03, 1.0)  # red where u, v < 0.5

    for letter, (kind, centre, yaw, length, height) in zip("AB", (("Sedan", (0, 0), 0.0, 4.5, 1.1), ("Hatch", (10, 0), -math.pi / 2, 4.0, 1.2))):
        body = bpy.data.objects.new(f"{kind} Body", None)
        bpy.context.scene.collection.objects.link(body)
        body.location, body.rotation_euler = (centre[0], centre[1], 0), (0, 0, yaw)
        shell = _boxes(f"{kind}_Body_0", [((0, 0, 0.25 + height / 2), (length, 1.8, height), (0.5, 0.5))],
                       _material(f"Paint_{kind}", _image(f"base_{kind}", w, h, base), _image(f"mr_{kind}", w, h, mr, "Non-Color")))
        optics = _boxes(f"{kind}_Optics_0", [((-length / 2 + 0.05, 0, 0.7), (0.1, 0.8, 0.2), (0.25, 0.25)), ((length / 2 - 0.05, 0, 0.7), (0.1, 0.8, 0.2), (0.75, 0.75))],
                        _material(f"Optics_{kind}", _image(f"lamps_{kind}", w, h, lamps)))
        shell.parent = optics.parent = body
        c, s = math.cos(yaw), math.sin(yaw)
        for pos, (wx, wy) in zip(("FL", "FR", "RL", "RR"), ((1.4, 0.8), (1.4, -0.8), (-1.4, 0.8), (-1.4, -0.8))):
            e = bpy.data.objects.new(f"Wheel_{letter}_{pos}", None)
            bpy.context.scene.collection.objects.link(e)
            e.location = (centre[0] + wx * c - wy * s, centre[1] + wx * s + wy * c, 0.33)
            bpy.ops.mesh.primitive_cylinder_add(vertices=16, radius=0.33, depth=0.22, rotation=(math.pi / 2, 0, yaw), location=e.location)
            tyre = bpy.context.object
            tyre.name = f"Tyre_{letter}_{pos}"
            tyre.parent = e
            tyre.matrix_parent_inverse = e.matrix_world.inverted()
    bpy.context.view_layer.update()
    bpy.ops.export_scene.gltf(filepath=path, export_format="GLB")


def selftest():
    tmp = tempfile.mkdtemp(prefix="carkit-selftest-")
    pack, out = os.path.join(tmp, "pack.glb"), os.path.join(tmp, "out")
    licence = os.path.join(tmp, "LICENCE.md")
    # no licence file, no cars
    for bad in (None, os.path.join(tmp, "missing.md")):
        try:
            check_licence(bad)
            raise AssertionError("a missing licence was accepted")
        except SystemExit:
            pass
    open(licence, "w").close()
    try:
        check_licence(licence)
        raise AssertionError("an empty licence was accepted")
    except SystemExit:
        pass
    open(licence, "w").write("Creative Commons Attribution 4.0 (a test text)\n")
    _synthetic_pack(pack)
    kinds = {"sedan": ("Sedan Body", 4.80, 0.60, 0.42), "hatch": ("Hatch Body", 4.30, 0.55, 0.40)}
    made = make(pack, licence, out, kinds, lit="hatch")
    assert [c.name for c in made] == ["car_sedan", "car_hatch"]
    blend = os.path.join(out, "cars.blend")
    bpy.ops.wm.read_factory_settings(use_empty=True)  # as a scene would see it: nothing but the file
    with bpy.data.libraries.load(blend) as (src, to):
        assert sorted(src.meshes) == ["car_hatch", "car_hatch_lit", "car_sedan"], src.meshes
        to.meshes = list(src.meshes)
    got = {m.name: m for m in to.meshes}
    for kind, (_, length, zr, zf) in kinds.items():
        m = got[f"car_{kind}"]
        co = np.array([v.co for v in m.vertices])
        assert abs(m["length"] - length) < 0.1 and 0.85 < m["half_width"] < 1.15 and abs(co[:, 2].min()) < 0.02, (kind, dict(m.items()))
        assert m["wheel_front"] > 0 and m["wheel_back"] > 0, dict(m.items())
        names = [x.name if x else None for x in m.materials]
        assert "car_plate" in names and "car_plate_rim" in names and f"car_{kind}_body" in names, names
        # the nose points to +x, in both cars (the second one was built facing -y): the rear plate (z of the table) sits behind the middle
        plate = names.index("car_plate")
        plates = [p for p in m.polygons if p.material_index == plate]
        assert len(plates) == 2, len(plates)
        for p in plates:
            x = sum(m.vertices[i].co.x for i in p.vertices) / 4
            z = sum(m.vertices[i].co.z for i in p.vertices) / 4
            assert (x < 0 and abs(z - zr) < 0.01) or (x > 0 and abs(z - zf) < 0.01), (kind, x, z)
        paint_mat = m.materials[names.index(f"car_{kind}_body")]
        kinds_of_nodes = {n.bl_idname for n in paint_mat.node_tree.nodes}
        assert "ShaderNodeObjectInfo" in kinds_of_nodes, kinds_of_nodes  # the paint takes the object's colour
    lit = got["car_hatch_lit"]
    lamp = next(m for m in lit.materials if m and m.name == "car_lamps_on")
    assert lamp.node_tree.nodes["Principled BSDF"].inputs["Emission Strength"].links, "the tail lamps do not light"
    plain_lamp = next(m for m in got["car_hatch"].materials if m and m.name.startswith("Optics"))
    assert not plain_lamp.node_tree.nodes["Principled BSDF"].inputs["Emission Strength"].links
    credits = json.load(open(os.path.join(out, "cars.credits.json"), encoding="utf-8"))
    assert credits["licence_file"].endswith("LICENCE.md") and len(credits["changes"]) == 4, credits
    shutil.rmtree(tmp, ignore_errors=True)  # kept when a check fails, to look at
    print("carkit selftest ok:", {k: (round(v["length"], 2), round(v["half_width"], 2)) for k, v in ((n, got[f"car_{n}"]) for n in kinds)})


def main(argv):
    import argparse

    ap = argparse.ArgumentParser(prog="carkit.py", description=__doc__.split("\n\n")[0])
    ap.add_argument("--pack", help="the car pack (.glb or .gltf)")
    ap.add_argument("--licence", help="the pack's licence file (required)")
    ap.add_argument("--out", type=os.path.abspath, help="folder for cars.blend and cars.credits.json")
    ap.add_argument("--kinds", help="JSON table of kinds (default: the built-in one)")
    ap.add_argument("--lit", help="the kind that also gets a car_<kind>_lit mesh with its tail lamps on (default: hatch when the table has it; none = no lit car)")
    ap.add_argument("--wheel-prefix", default=WHEEL)
    ap.add_argument("--look", action="store_true", help="render the cars to <out>/check_cars.png (GPU)")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args(argv)
    if a.selftest:
        return selftest()
    if not (a.pack and a.out):
        ap.error("--pack and --out are required")
    kinds = read_kinds(a.kinds)
    lit = a.lit if a.lit is not None else "hatch" if "hatch" in kinds else None  # the finished project's car with its tail lamps on
    made = make(a.pack, a.licence, a.out, kinds, None if lit == "none" else lit, a.wheel_prefix)
    if a.look:
        look(made, a.out)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    main(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else sys.argv[1:])
