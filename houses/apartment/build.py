"""Apartment No.61 in Blender, built from the listing plan.

Walls are traced off the plan (walls.json); doors, windows, floors and furniture are read off it (plan.json).
Materials and the decor models are CC0 from Poly Haven (fetch_assets.py); sofa, beds, kitchen, wardrobes, tables
and bathroom fittings are modelled here. Daylight is a sky HDRI plus a low south-west sun through the windows.

Run:
  blender -b --factory-startup -P houses/apartment/build.py -- dollhouse living --samples 256 --res 1920x1080      (shots: dollhouse living living_b bedroom)
Interior light: --exposure 0.6 --sun 12 --sky 0.6 (the defaults). --cpu renders on half the cores instead of the GPU, for a
small comparison still (960x540, 128 samples: about 2 minutes) while another render has the card.
Stills land in blueprint-out/apartment/render_<shot>.png; --blend also saves the scene there.
--check builds without rendering and exits 1 for any detail or photo findings. Use Blender's --python-exit-code 1.
--check-json <abs path> also runs the checks and writes their findings.
"""
import json
import math
import os
import sys
import time

import bmesh
import bpy
from mathutils import Matrix, Vector

HERE = os.path.dirname(os.path.abspath(__file__))
PLAN = json.load(open(os.path.join(HERE, "plan.json")))
WALLS = json.load(open(os.path.join(HERE, "walls.json")))


def snap(o, walls=None):
    """Fit an opening to the wall gap it sits in: its ends to the wall ends, its band to the wall's thickness."""
    ax = o.get("axis") or ("x" if o["x1"] - o["x0"] >= o["y1"] - o["y0"] else "y")
    lo, hi = ("x0", "x1") if ax == "x" else ("y0", "y1")
    b0, b1 = ("y0", "y1") if ax == "x" else ("x0", "x1")
    left, right, bands = [], [], []
    for w in WALLS["walls"] if walls is None else walls:
        ov = min(w[b1], o[b1]) - max(w[b0], o[b0])
        if ov < 0.5 * (o[b1] - o[b0]) or w[b1] - w[b0] > 0.75:
            continue
        if abs(w[hi] - o[lo]) < 0.2:
            left.append(w)
        if abs(w[lo] - o[hi]) < 0.2:
            right.append(w)
    r = dict(o, axis=ax)
    if left:
        r[lo] = max(w[hi] for w in left)
    if right:
        r[hi] = min(w[lo] for w in right)
    for w in left + right:
        bands.append((w[b0], w[b1]))
    if bands:
        bands.sort(key=lambda t: t[1] - t[0])
        r[b0], r[b1] = bands[len(bands) // 2]
    return r


def wall_neighbours(walls, axis):
    lo, hi = axis + "0", axis + "1"
    side = "y" if axis == "x" else "x"
    b0, b1 = side + "0", side + "1"
    for i, a in enumerate(walls):
        for j, b in enumerate(walls):
            if i == j:
                continue
            gap = b[lo] - a[hi]
            if not -1e-8 <= gap < 0.025 - 1e-8:
                continue
            if min(a[b1], b[b1]) <= max(a[b0], b[b0]) + 1e-8:
                continue
            if min(abs(a[k] - b[k]) for k in (b0, b1)) < 0.08 - 1e-8:
                yield i, j, gap


def wall_face_runs(walls, axis, face):
    lo, hi = axis + "0", axis + "1"
    pairs = list(wall_neighbours(walls, axis))
    groups = [{i} for i in range(len(walls))]
    for i, j, gap in pairs:
        if abs(walls[i][face] - walls[j][face]) < 1e-8:
            group = groups[i] | groups[j]
            for k in group:
                groups[k] = group
    runs = {tuple(sorted(g)) for g in groups}
    return pairs, [(g, sum(walls[i][hi] - walls[i][lo] for i in g)) for g in sorted(runs)]


def wall_noise(walls):
    steps, gaps = set(), set()
    for axis, side in (("x", "y"), ("y", "x")):
        for face in (side + "0", side + "1"):
            pairs, runs = wall_face_runs(walls, axis, face)
            lengths = {i: length for group, length in runs for i in group}
            for i, j, gap in pairs:
                if gap > 1e-8:
                    gaps.add((axis, i, j))
                a, b = walls[i], walls[j]
                if max(a[side + "1"] - a[side + "0"], b[side + "1"] - b[side + "0"]) > 0.75:
                    continue
                if 1e-8 < abs(a[face] - b[face]) < 0.08 - 1e-8 and min(lengths[i], lengths[j]) < 0.25 - 1e-8:
                    steps.add((axis, face, i, j))
    return len(steps), len(gaps), len(walls)


def clean_walls(source, openings=()):
    walls = [dict(r) for r in source]
    origins = [{i} for i in range(len(source))]
    before = wall_noise(walls)
    fitted = [snap(o, source) for o in openings]

    def openings_unchanged(candidate):
        return all(all(abs(snap(o, candidate)[k] - original[k]) <= 0.01 + 1e-8 for k in ("x0", "x1", "y0", "y1"))
                   for o, original in zip(openings, fitted))

    for iteration in range(len(source) * 4):
        changed = False
        for axis, side in (("y", "x"), ("x", "y")):
            lo, hi = axis + "0", axis + "1"
            for i, j, gap in list(wall_neighbours(walls, axis)):
                if gap > 1e-8:
                    a, b = walls[i][hi], walls[j][lo]
                    joints = (b, a) if walls[i][hi] - walls[i][lo] < walls[j][hi] - walls[j][lo] else (a, b)
                    for joint in joints:
                        walls[i][hi] = walls[j][lo] = joint
                        if openings_unchanged(walls):
                            changed = True
                            break
                        walls[i][hi], walls[j][lo] = a, b
            for face in (side + "0", side + "1"):
                pairs, runs = wall_face_runs(walls, axis, face)
                for group, length in sorted(runs, key=lambda r: r[1]):
                    if length >= 0.25 - 1e-8:
                        continue
                    if any(walls[i][side + "1"] - walls[i][side + "0"] > 0.75 for i in group):
                        continue
                    neighbours = {j if i in group else i for i, j, gap in pairs if (i in group) != (j in group)}
                    candidates = []
                    for other, weight in runs:
                        if not neighbours.intersection(other) or (weight, walls[other[0]][face]) <= (length, walls[group[0]][face]):
                            continue
                        value = walls[other[0]][face]
                        if not all(abs(walls[i][face] - value) < 0.08 - 1e-8 for i in group):
                            continue
                        if not all(abs(source[k][face] - value) < 0.08 - 1e-8 for i in group for k in origins[i]):
                            continue
                        if not all(walls[i][side + "0"] < value if face.endswith("1") else value < walls[i][side + "1"] for i in group):
                            continue
                        candidates.append((weight, value))
                    if candidates:
                        value = max(candidates)[1]
                        previous = {i: walls[i][face] for i in group}
                        for i in group:
                            walls[i][face] = value
                        if openings_unchanged(walls):
                            changed = True
                        else:
                            for i in group:
                                walls[i][face] = previous[i]
            for i, j, gap in list(wall_neighbours(walls, axis)):
                if abs(gap) < 1e-8 and all(walls[i][side + end] == walls[j][side + end] for end in ("0", "1")):
                    candidate = [dict(r) for r in walls]
                    candidate[i][hi] = candidate[j][hi]
                    candidate.pop(j)
                    if not openings_unchanged(candidate):
                        continue
                    walls[i][hi] = walls[j][hi]
                    origins[i] |= origins[j]
                    walls.pop(j)
                    origins.pop(j)
                    changed = True
                    break
        if not changed:
            break
    after = wall_noise(walls)
    assert after[:2] == (0, 0), ("wall tracing noise remains", before, after)
    assert openings_unchanged(walls), "opening moved"
    for r, group in zip(walls, origins):
        for face in ("x0", "x1", "y0", "y1"):
            original = (min if face.endswith("0") else max)(source[i][face] for i in group)
            assert abs(r[face] - original) <= 0.08 + 1e-8, ("wall face moved", face, original, r)
    for axis in ("x", "y"):
        groups = [{i} for i in range(len(source))]
        for i, j, gap in wall_neighbours(source, axis):
            group = groups[i] | groups[j]
            for k in group:
                groups[k] = group
        for group in {tuple(sorted(g)) for g in groups if len(g) > 1}:
            lo, hi = axis + "0", axis + "1"
            original = max(source[i][hi] for i in group) - min(source[i][lo] for i in group)
            cleaned = [r for r, members in zip(walls, origins) if members.intersection(group)]
            length = max(r[hi] for r in cleaned) - min(r[lo] for r in cleaned)
            assert abs(length - original) <= 0.025 + 1e-8, ("wall length changed", axis, original, length)
    return walls, before, after


RAW_WALLS = WALLS["walls"]
WALLS["walls"], WALL_NOISE_BEFORE, WALL_NOISE_AFTER = clean_walls(RAW_WALLS, PLAN["openings"])


def close_strips(rects, most, keep=None):
    """The trace is strips; where two of them miss each other by a pixel or three, a dark line crossed the floor or ran up a wall.
    `keep` measures what must not move (the openings are fitted to the wall ends): a gap that would move it stays."""
    rects = [dict(r) for r in rects]
    was = keep(rects) if keep else None
    for lo, hi, a, b in (("y0", "y1", "x0", "x1"), ("x0", "x1", "y0", "y1")):
        for r in rects:
            gaps = [q[lo] - r[hi] for q in rects if 1e-6 < q[lo] - r[hi] <= most and min(q[b], r[b]) - max(q[a], r[a]) > 0.05]
            if gaps:
                old, r[hi] = r[hi], r[hi] + min(gaps)
                if keep and keep(rects) != was:
                    r[hi] = old
    return rects


WALLS["floor"] = close_strips(WALLS["floor"], 0.03)
WALLS["walls"] = close_strips(WALLS["walls"], 0.04, lambda walls: [snap(o, walls) for o in PLAN["openings"]])  # a door is never under 0.6 m
ASSETS = json.load(open(os.path.join(os.environ.get("BLUEPRINT_ASSETS", os.path.join(os.path.expanduser("~"), ".blueprint", "polyhaven")), "assets.json")))
OUT = os.path.abspath(os.path.join(os.environ.get("BLUEPRINT_OUT", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "blueprint-out")), "apartment"))
os.makedirs(OUT, exist_ok=True)

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
SHOTS, OPTS = [], {}
i = 0
while i < len(argv):
    if argv[i].startswith("--"):
        if i + 1 < len(argv) and not argv[i + 1].startswith("--"):
            OPTS[argv[i][2:]] = argv[i + 1]
            i += 2
        else:
            OPTS[argv[i][2:]] = True
            i += 1
    else:
        SHOTS.append(argv[i])
        i += 1
SHOTS = SHOTS or ["dollhouse", "living"]
SAMPLES = int(OPTS.get("samples", 256))
RES = tuple(map(int, str(OPTS.get("res", "1920x1080")).split("x")))
PLAIN = bool(OPTS.get("plain"))  # leaves out photo.py: the flat without its staging, as it was before it
FILM = bool(OPTS.get("film"))  # film.py: walls in blocks, floor in tiles, the plan sheet as ground, no stills
CHECK = OPTS.get("check") or "check-json" in OPTS
if CHECK:
    print(f"CHECK walls: steps/gaps/strips {WALL_NOISE_BEFORE} -> {WALL_NOISE_AFTER}")

H = PLAN["height"]
DOOR = PLAN["door_head"]
WIN = PLAN["window_head"]
CX, CY = 13.2, 16.3
BALC_Z = -0.05 if FILM else -0.12
t0 = time.time()


def P(x, y):
    return Vector((x - CX, CY - y))


# ---------------------------------------------------------------- scene, GPU
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o, do_unlink=True)
scene = bpy.context.scene
prefs = bpy.context.preferences
cp = prefs.addons["cycles"].preferences
CPU = bool(OPTS.get("cpu"))  # a small comparison still while another render has the card: never a film's final frames
if not CPU:
    cp.compute_device_type = "OPTIX"
    cp.get_devices()
    for d in cp.devices:
        d.use = d.type == "OPTIX"
scene.render.engine = "CYCLES"
scene.cycles.device = "CPU" if CPU else "GPU"
if CPU:  # leave cores for the render that has the card
    scene.render.threads_mode, scene.render.threads = "FIXED", max(2, (os.cpu_count() or 4) // 2)
scene.cycles.samples = SAMPLES
scene.cycles.use_adaptive_sampling = True
scene.cycles.use_denoising = True
scene.cycles.denoiser = "OPENIMAGEDENOISE" if CPU else "OPTIX"
scene.cycles.max_bounces = 10
scene.cycles.diffuse_bounces = 5
scene.cycles.glossy_bounces = 4
scene.cycles.transmission_bounces = 8
scene.cycles.transparent_max_bounces = 16
scene.render.resolution_x, scene.render.resolution_y = RES
scene.render.resolution_percentage = 100
scene.render.image_settings.file_format = "PNG"
scene.view_settings.view_transform = "AgX"
for look in ("AgX - Medium High Contrast", "Medium High Contrast"):
    try:
        scene.view_settings.look = look
        break
    except TypeError:
        pass

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "tools"))
import lookkit  # noqa: E402

lookkit.clamp(scene, OPTS)  # --clamp: a lower ceiling on bounced light per sample (fireflies)
lookkit.bloom(scene, OPTS)  # --bloom: a lens's glow round windows and lamps

ROOT = scene.collection
INTERIOR = bpy.data.collections.new("interior_only")  # ceiling, pendant: off in the dollhouse
ROOT.children.link(INTERIOR)


STAGE = ["misc"]  # which build wave an object lands in (film.py reads PARTS)
PARTS = []


def link(o, coll=None):
    (coll or ROOT).objects.link(o)
    PARTS.append((o, STAGE[0]))
    return o


def inp(node, names, value):
    for n in names if isinstance(names, (list, tuple)) else [names]:
        if n in node.inputs:
            node.inputs[n].default_value = value
            return
    raise KeyError(names)


# ---------------------------------------------------------------- materials
def principled(name, color, rough=0.5, metal=0.0, emission=None, estr=0.0):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    b = m.node_tree.nodes["Principled BSDF"]
    inp(b, "Base Color", (*color, 1))
    inp(b, "Roughness", rough)
    inp(b, "Metallic", metal)
    if emission:
        inp(b, ["Emission Color", "Emission"], (*emission, 1))
        inp(b, "Emission Strength", estr)
    return m


def textured(name, tex, size, box=True, rot=0.0, value=1.0, sat=1.0, tint=None, rough=(1.0, 0.0), normal=1.0, coord="Object"):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree
    N, L = nt.nodes, nt.links
    b = N["Principled BSDF"]
    tc = N.new("ShaderNodeTexCoord")
    mp = N.new("ShaderNodeMapping")
    mp.inputs["Scale"].default_value = (1 / size, 1 / size, 1 / size)
    mp.inputs["Rotation"].default_value = (0, 0, rot)
    L.new(tc.outputs[coord], mp.inputs["Vector"])
    A = ASSETS[tex]

    def img(path, color):
        n = N.new("ShaderNodeTexImage")
        n.image = bpy.data.images.load(path, check_existing=True)
        if not color:
            n.image.colorspace_settings.name = "Non-Color"
        if box:
            n.projection = "BOX"
            n.projection_blend = 0.25
        L.new(mp.outputs["Vector"], n.inputs["Vector"])
        return n

    col = img(A["diff"], True).outputs["Color"]
    if value != 1.0 or sat != 1.0:
        hs = N.new("ShaderNodeHueSaturation")
        hs.inputs["Saturation"].default_value = sat
        hs.inputs["Value"].default_value = value
        L.new(col, hs.inputs["Color"])
        col = hs.outputs["Color"]
    if tint:
        vm = N.new("ShaderNodeVectorMath")
        vm.operation = "MULTIPLY"
        vm.inputs[1].default_value = tint
        L.new(col, vm.inputs[0])
        col = vm.outputs["Vector"]
    L.new(col, b.inputs["Base Color"])
    if "rough" in A:
        ma = N.new("ShaderNodeMath")
        ma.operation = "MULTIPLY_ADD"
        ma.inputs[1].default_value = rough[0]
        ma.inputs[2].default_value = rough[1]
        L.new(img(A["rough"], False).outputs["Color"], ma.inputs[0])
        L.new(ma.outputs["Value"], b.inputs["Roughness"])
    if "nor" in A and normal > 0:
        nm = N.new("ShaderNodeNormalMap")
        nm.inputs["Strength"].default_value = normal
        L.new(img(A["nor"], False).outputs["Color"], nm.inputs["Color"])
        L.new(nm.outputs["Normal"], b.inputs["Normal"])
    return m


def glass(name, tint=(0.95, 0.97, 0.97)):
    """Thin architectural glass: see-through with a fresnel reflection, no refraction, so the sun and the camera pass."""
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    N, L = m.node_tree.nodes, m.node_tree.links
    N.remove(N["Principled BSDF"])
    tr = N.new("ShaderNodeBsdfTransparent")
    tr.inputs["Color"].default_value = (*tint, 1)
    gl = N.new("ShaderNodeBsdfGlossy")
    gl.inputs["Roughness"].default_value = 0.0
    fr = N.new("ShaderNodeFresnel")
    fr.inputs["IOR"].default_value = 1.5
    # no reflection off the inner face: Fresnel there turns into total internal reflection past 42 deg, a hard mirror disc
    geo = N.new("ShaderNodeNewGeometry")
    front = N.new("ShaderNodeMath")
    front.operation = "SUBTRACT"
    front.inputs[0].default_value = 1.0
    L.new(geo.outputs["Backfacing"], front.inputs[1])
    k = N.new("ShaderNodeMath")
    k.operation = "MULTIPLY"
    L.new(fr.outputs[0], k.inputs[0])
    L.new(front.outputs[0], k.inputs[1])
    mix = N.new("ShaderNodeMixShader")
    L.new(k.outputs[0], mix.inputs[0])
    L.new(tr.outputs[0], mix.inputs[1])
    L.new(gl.outputs[0], mix.inputs[2])
    L.new(mix.outputs[0], N["Material Output"].inputs["Surface"])
    return m


def fabric(name, color, rough=0.92, bump=0.45, size=0.35):
    """Plain upholstery: a flat colour with the boucle's normal map for the pile, and a little sheen."""
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    N, L = m.node_tree.nodes, m.node_tree.links
    b = N["Principled BSDF"]
    inp(b, "Base Color", (*color, 1))
    inp(b, "Roughness", rough)
    try:
        inp(b, ["Sheen Weight", "Sheen"], 0.35)
    except KeyError:
        pass
    tc = N.new("ShaderNodeTexCoord")
    mp = N.new("ShaderNodeMapping")
    mp.inputs["Scale"].default_value = (1 / size,) * 3
    L.new(tc.outputs["Object"], mp.inputs["Vector"])
    n = N.new("ShaderNodeTexImage")
    n.image = bpy.data.images.load(ASSETS["wool_boucle"]["nor"], check_existing=True)
    n.image.colorspace_settings.name = "Non-Color"
    n.projection = "BOX"
    n.projection_blend = 0.3
    L.new(mp.outputs["Vector"], n.inputs["Vector"])
    nm = N.new("ShaderNodeNormalMap")
    nm.inputs["Strength"].default_value = bump
    L.new(n.outputs["Color"], nm.inputs["Color"])
    L.new(nm.outputs["Normal"], b.inputs["Normal"])
    return m

M = {
    "wall": principled("wall", (0.86, 0.855, 0.84), 0.85),
    "cap": principled("wall_cap", (0.075, 0.075, 0.08), 0.7),
    "slab": principled("slab", (0.42, 0.42, 0.41), 0.9),
    "parquet": textured("parquet", "herringbone_parquet", 3.4, box=False, value=1.12, sat=0.78, rough=(0.85, 0.05)),
    "parquet_uv": textured("parquet_uv", "herringbone_parquet", 3.4, box=False, value=1.12, sat=0.78, rough=(0.85, 0.05), coord="UV"),
    "marble": textured("marble", "marble_01", 1.5, rough=(0.6, 0.0)),
    "downlight": principled("downlight", (1.0, 0.95, 0.88), 0.3, emission=(1.0, 0.86, 0.68), estr=6.0),
    "deck": textured("deck", "wood_floor_deck", 1.8, box=False, rot=math.pi / 2, value=0.95, sat=0.45, rough=(1.0, 0.05)),
    "oak": textured("oak", "oak_veneer_01", 1.83, value=1.05, sat=0.85, rough=(0.8, 0.1)),
    "boucle": fabric("boucle", (0.74, 0.7, 0.63)),
    "upholstery": fabric("upholstery", (0.42, 0.4, 0.37)),
    "linen": textured("linen", "rough_linen", 0.27, value=1.15, sat=0.5, rough=(1.0, 0.1), normal=0.5),
    "linen_greige": textured("linen_greige", "rough_linen", 0.27, value=0.85, rough=(1.0, 0.1), normal=0.5),
    "throw": textured("throw", "rough_linen", 0.27, tint=(0.85, 0.5, 0.36), value=0.9, rough=(1.0, 0.1), normal=0.6),
    "teddy": textured("teddy", "curly_teddy_natural", 0.33, value=1.0, rough=(1.0, 0.1), normal=0.8),
    "rug": fabric("rug", (0.6, 0.57, 0.52), bump=0.8, size=0.5),
    "white": principled("white_matte", (0.83, 0.83, 0.81), 0.55),
    "sage": principled("sage_matte", (0.38, 0.43, 0.38), 0.6),
    "black": principled("black_metal", (0.025, 0.025, 0.027), 0.35, 0.8),
    "steel": principled("steel", (0.78, 0.78, 0.78), 0.22, 1.0),
    "ceramic": principled("ceramic", (0.9, 0.9, 0.89), 0.06),
    "tv": principled("tv_glass", (0.006, 0.006, 0.007), 0.12),
    "hob": principled("hob_glass", (0.01, 0.01, 0.012), 0.08),
    "mirror": principled("mirror", (0.92, 0.92, 0.92), 0.02, 1.0),
    "frame": principled("window_frame", (0.11, 0.11, 0.12), 0.45, 0.4),
    "door": principled("door_leaf", (0.88, 0.875, 0.86), 0.45),
    "entrance": principled("entrance_door", (0.16, 0.16, 0.17), 0.5, 0.3),
    "glass": glass("glass"),
    "shower_glass": glass("shower_glass", (0.9, 0.95, 0.95)),
    "art": principled("art_print", (0.62, 0.44, 0.33), 0.8),
    "art2": principled("art_print_2", (0.18, 0.22, 0.24), 0.8),
    "shade": principled("lamp_shade", (0.95, 0.92, 0.86), 0.8, emission=(1.0, 0.78, 0.52), estr=0.0),
}


def screen(name):
    """A television left on. With the fetched photograph (assets `tv_photo`) it shows that, as a paused film, on the
    picture's own UVs; without it, slow soft colour that drifts with the frame number."""
    m = principled(name, (0.006, 0.006, 0.007), 0.12)
    N, L = m.node_tree.nodes, m.node_tree.links
    if "tv_photo" in ASSETS:
        im = N.new("ShaderNodeTexImage")
        im.image = bpy.data.images.load(ASSETS["tv_photo"], check_existing=True)
        im.extension = "EXTEND"
        pan = N.new("ShaderNodeMapping")  # a slow push across the picture, as a documentary holds a landscape
        pan.inputs["Scale"].default_value = (0.9, 0.9, 1.0)
        pan.inputs["Location"].default_value = (0.02, 0.05, 0.0)
        pan.inputs["Location"].driver_add("default_value", 0).driver.expression = "0.02 + frame * 0.00008"
        L.new(N.new("ShaderNodeTexCoord").outputs["UV"], pan.inputs["Vector"])
        L.new(pan.outputs["Vector"], im.inputs["Vector"])
        L.new(im.outputs["Color"], N["Principled BSDF"].inputs["Emission Color"])
        inp(N["Principled BSDF"], "Emission Strength", 1.6)
        return m
    tc = N.new("ShaderNodeTexCoord")
    no = N.new("ShaderNodeTexNoise")
    no.noise_dimensions = "4D"
    no.inputs["Scale"].default_value = 2.2
    no.inputs["Detail"].default_value = 1.0
    no.inputs["W"].driver_add("default_value").driver.expression = "frame / 300"
    L.new(tc.outputs["Object"], no.inputs["Vector"])
    ramp = N.new("ShaderNodeValToRGB")
    for el, pos, col in zip(ramp.color_ramp.elements, (0.35, 0.68), ((0.02, 0.09, 0.13, 1), (0.45, 0.36, 0.22, 1))):
        el.position, el.color = pos, col
    mid = ramp.color_ramp.elements.new(0.5)
    mid.color = (0.1, 0.24, 0.1, 1)
    L.new(no.outputs[0], ramp.inputs[0])
    b = N["Principled BSDF"]
    L.new(ramp.outputs["Color"], b.inputs["Emission Color"])
    inp(b, "Emission Strength", 0.7)
    return m


def steam_mat():
    """A wisp over a hot cup: thin in the middle of its box, gone at the top and the sides, rising with the frames."""
    m = bpy.data.materials.new("steam")
    m.use_nodes = True
    N, L = m.node_tree.nodes, m.node_tree.links
    N.remove(N["Principled BSDF"])
    tc = N.new("ShaderNodeTexCoord")
    mp = N.new("ShaderNodeMapping")
    mp.inputs["Scale"].default_value = (22, 22, 8)
    mp.inputs["Location"].driver_add("default_value", 2).driver.expression = "-frame / 45"
    L.new(tc.outputs["Object"], mp.inputs["Vector"])
    no = N.new("ShaderNodeTexNoise")
    no.inputs["Scale"].default_value = 1.0
    no.inputs["Detail"].default_value = 3.0
    L.new(mp.outputs["Vector"], no.inputs["Vector"])
    xyz = N.new("ShaderNodeSeparateXYZ")
    L.new(tc.outputs["Object"], xyz.inputs[0])

    def rng(src, a, b_):  # a -> 0, b_ -> 1, clamped
        r = N.new("ShaderNodeMapRange")
        for i_, v_ in ((1, a), (2, b_), (3, 0.0), (4, 1.0)):
            r.inputs[i_].default_value = v_
        L.new(src, r.inputs[0])
        return r.outputs[0]

    def mul(a, b_):
        k = N.new("ShaderNodeMath")
        k.operation = "MULTIPLY"
        L.new(a, k.inputs[0])
        if isinstance(b_, float):
            k.inputs[1].default_value = b_
        else:
            L.new(b_, k.inputs[1])
        return k.outputs[0]

    flat = N.new("ShaderNodeVectorMath")
    flat.operation = "MULTIPLY"
    flat.inputs[1].default_value = (1, 1, 0)
    L.new(tc.outputs["Object"], flat.inputs[0])
    rad = N.new("ShaderNodeVectorMath")
    rad.operation = "LENGTH"
    L.new(flat.outputs["Vector"], rad.inputs[0])
    dens = mul(mul(mul(rng(no.outputs[0], 0.48, 0.7), rng(xyz.outputs["Z"], 0.12, -0.12)), rng(rad.outputs["Value"], 0.04, 0.008)), 10.0)
    vol = N.new("ShaderNodeVolumePrincipled")
    vol.inputs["Color"].default_value = (1, 1, 1, 1)
    L.new(dens, vol.inputs["Density"])
    L.new(vol.outputs[0], N["Material Output"].inputs["Volume"])
    return m


M.update({"stone": lookkit.wear(principled("stone", (0.3, 0.275, 0.235), 0.38), smudge=0.1, mottle=0.07, mottle_size=0.3, wave=0.0002, wave_size=0.05),
          "tv_on": screen("tv_on"), "steam": steam_mat(), "paper": principled("paper", (0.9, 0.88, 0.82), 0.9),
          "coffee": principled("coffee", (0.05, 0.025, 0.012), 0.08)})
# nothing in a flat that is lived in is one flat value: paint rolled over plaster, doors that are handled, a floor
# that is walked on, glass that is wiped
WEAR = {"wall": dict(smudge=0.05, wave=0.0004, mottle=0.025),
        "white": dict(smudge=0.12, wave=0.00015, wave_size=0.15), "sage": dict(smudge=0.12, wave=0.00015, wave_size=0.15),
        "door": dict(smudge=0.1, wave=0.00015, wave_size=0.15), "parquet": dict(smudge=0.1), "parquet_uv": dict(smudge=0.1),
        "marble": dict(smudge=0.08), "tv": dict(smudge=0.07, smudge_size=0.25), "hob": dict(smudge=0.07, smudge_size=0.25),
        "ceramic": dict(smudge=0.04, smudge_size=0.2), "steel": dict(smudge=0.08, smudge_size=0.2),
        "black": dict(smudge=0.1, smudge_size=0.2)}
for k_, w_ in WEAR.items():
    lookkit.wear(M[k_], **w_)
# furniture, kitchen units, wardrobes and inner doors: beige by default, one material each so a film can still change one
if lookkit.beige_default(OPTS, PLAN):
    M.update({k_: lookkit.beige(principled, "beige_" + k_) for k_ in ("oak", "sage", "case", "leaf")})
else:
    M["case"], M["leaf"] = M["white"], M["door"]


# ---------------------------------------------------------------- geometry helpers (plan coordinates in, metres)
def _obj(name, bm, mats, coll=None):
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    for m in mats:
        me.materials.append(m)
    return link(bpy.data.objects.new(name, me), coll)


def _finish(o, bevel, seg, smooth=True):
    if bevel > 0:
        mod = o.modifiers.new("bevel", "BEVEL")
        mod.width = bevel
        mod.segments = seg
        mod.limit_method = "ANGLE"
        mod.harden_normals = True
        mod.use_clamp_overlap = True
    if smooth and bevel > 0:  # smooth shading needs the bevel's hardened normals, or flat faces bulge
        for p in o.data.polygons:
            p.use_smooth = True
    return o


def box(name, x0, x1, y0, y1, z0, z1, mat, bevel=0.004, seg=2, cap=None, coll=None):
    a, b = P(min(x0, x1), min(y0, y1)), P(max(x0, x1), max(y0, y1))
    sx, sy, sz = abs(b.x - a.x), abs(b.y - a.y), abs(z1 - z0)
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    for v in bm.verts:
        v.co.x *= sx
        v.co.y *= sy
        v.co.z *= sz
    if cap is not None:
        for f in bm.faces:
            f.normal_update()
            if f.normal.z > 0.5:
                f.material_index = 1
    o = _obj(name, bm, [mat] + ([cap] if cap is not None else []), coll)
    o.location = ((a.x + b.x) / 2, (a.y + b.y) / 2, (z0 + z1) / 2)
    return _finish(o, min(bevel, 0.45 * min(sx, sy, sz)), seg)


def cyl(name, x, y, r, z0, z1, mat, verts=64, bevel=0.004, seg=2, coll=None):
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=True, segments=verts, radius1=r, radius2=r, depth=z1 - z0)
    o = _obj(name, bm, [mat], coll)
    p = P(x, y)
    o.location = (p.x, p.y, (z0 + z1) / 2)
    return _finish(o, min(bevel, 0.45 * min(r, z1 - z0)), seg)


def extrude_rects(name, rects, z0, z1, top, side, coll=None):
    """Rectangles welded into one region and extruded: one clean solid, top faces on material 0."""
    bm = bmesh.new()
    for r in rects:
        a, b = P(r["x0"], r["y0"]), P(r["x1"], r["y1"])
        vs = [bm.verts.new((a.x, a.y, z0)), bm.verts.new((b.x, a.y, z0)), bm.verts.new((b.x, b.y, z0)), bm.verts.new((a.x, b.y, z0))]
        bm.faces.new(vs)
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=0.003)
    bm.normal_update()
    for f in bm.faces:
        if f.normal.z < 0:
            f.normal_flip()
    base = list(bm.faces)
    ret = bmesh.ops.extrude_face_region(bm, geom=base)
    nv = [e for e in ret["geom"] if isinstance(e, bmesh.types.BMVert)]
    bmesh.ops.translate(bm, vec=(0, 0, z1 - z0), verts=nv)
    bm.normal_update()
    for f in bm.faces:
        if f in base:
            continue
        f.material_index = 0 if f.normal.z > 0.5 else 1
    for f in base:
        if f.is_valid:
            f.normal_flip()
            f.material_index = 1
    return _obj(name, bm, [top, side], coll)


def poly_slab(name, pts, z0, z1, top, side):
    bm = bmesh.new()
    vs = [bm.verts.new((P(x, y).x, P(x, y).y, z0)) for x, y in pts]
    f = bm.faces.new(vs)
    bm.normal_update()
    if f.normal.z < 0:
        f.normal_flip()
    ret = bmesh.ops.extrude_face_region(bm, geom=[f])
    nv = [e for e in ret["geom"] if isinstance(e, bmesh.types.BMVert)]
    bmesh.ops.translate(bm, vec=(0, 0, z1 - z0), verts=nv)
    bm.normal_update()
    for g in bm.faces:
        g.material_index = 0 if (g.normal.z > 0.5 and abs(g.calc_center_median().z - z1) < 1e-4) else 1
    return _finish(_obj(name, bm, [top, side]), 0.01, 2)


# ---------------------------------------------------------------- Poly Haven models, imported once and instanced
_models = {}


def model_src(mid):
    if mid in _models:
        return _models[mid]
    before = set(bpy.data.objects)
    bpy.ops.import_scene.gltf(filepath=ASSETS[mid])
    new = [o for o in bpy.data.objects if o not in before]
    for o in new if "picture_frame" in mid else ():  # its glTF pane comes in as a dark slab over the photo
        for slot in o.material_slots:
            if slot.material and slot.material.name.split(".")[0].endswith("_glass"):
                slot.material = M["glass"]
    coll = bpy.data.collections.new("src_" + mid)
    for o in new:
        for c in list(o.users_collection):
            c.objects.unlink(o)
        coll.objects.link(o)
    pts = [o.matrix_world @ Vector(c) for o in new if o.type == "MESH" for c in o.bound_box]
    mn = Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts)))
    mx = Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))
    _models[mid] = (coll, mn, mx)
    return _models[mid]


def place(mid, x, y, z=0.0, yaw=0.0, scale=1.0, height=None, coll=None):
    src, mn, mx = model_src(mid)
    s = height / (mx.z - mn.z) if height else scale
    e = bpy.data.objects.new(mid, None)
    e.instance_type = "COLLECTION"
    e.instance_collection = src
    R = Matrix.Rotation(math.radians(yaw), 3, "Z")
    off = Vector(((mn.x + mx.x) / 2, (mn.y + mx.y) / 2, mn.z)) * s
    p = P(x, y)
    e.location = Vector((p.x, p.y, z)) - R @ off
    e.rotation_euler = (0, 0, math.radians(yaw))
    e.scale = (s, s, s)
    return link(e, coll)


def in_balcony(x, y):
    pts = PLAN["balcony"]["poly"]
    inside = False
    j = len(pts) - 1
    for k in range(len(pts)):
        xi, yi = pts[k]
        xj, yj = pts[j]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
            inside = not inside
        j = k
    return inside


# ---------------------------------------------------------------- shell: slab, walls, openings
def floor_tiles(step=1.0, z0=-0.06, z1=0.0):
    """The floor as 1 m tiles that fly in; UVs carry the resting position, so the parquet lines up once they land."""
    for r in WALLS["floor"]:
        for gx in range(math.floor(r["x0"] / step), math.ceil(r["x1"] / step)):
            for gy in range(math.floor(r["y0"] / step), math.ceil(r["y1"] / step)):
                x0, x1 = max(r["x0"], gx * step), min(r["x1"], (gx + 1) * step)
                y0, y1 = max(r["y0"], gy * step), min(r["y1"], (gy + 1) * step)
                if x1 - x0 < 0.005 or y1 - y0 < 0.005:
                    continue
                o = box("floor_tile", x0, x1, y0, y1, z0, z1, M["parquet_uv"], bevel=0.0)
                me = o.data
                uv = me.uv_layers.new(name="UVMap")
                for lp_ in me.loops:
                    v = me.vertices[lp_.vertex_index].co
                    uv.data[lp_.index].uv = (v.x + o.location.x, v.y + o.location.y)


def wall_blocks(seg=0.6, courses=6):
    """The walls as blocks about 0.6 m long, in 6 courses; the top course carries the dark cut."""
    hs = [H * k / courses for k in range(courses + 1)]
    for r in WALLS["walls"]:
        dx, dy = r["x1"] - r["x0"], r["y1"] - r["y0"]
        along_x = dx >= dy
        n = max(1, round((dx if along_x else dy) / seg))
        for k in range(n):
            if along_x:
                x0, x1, y0, y1 = r["x0"] + dx * k / n, r["x0"] + dx * (k + 1) / n, r["y0"], r["y1"]
            else:
                x0, x1, y0, y1 = r["x0"], r["x1"], r["y0"] + dy * k / n, r["y0"] + dy * (k + 1) / n
            for c in range(courses):
                o = box("wall_block", x0, x1, y0, y1, hs[c], hs[c + 1], M["wall"], bevel=0.0, cap=M["cap"] if c == courses - 1 else None)
                o["course"] = c


STAGE[0] = "floor"
if FILM:
    floor_tiles()
else:
    extrude_rects("floor", WALLS["floor"], -0.3, 0.0, M["parquet"], M["slab"])
STAGE[0] = "ceiling"
ceiling = extrude_rects("ceiling", WALLS["floor"], H, H + 0.2, M["wall"], M["wall"], INTERIOR)
STAGE[0] = "walls"
if FILM:
    wall_blocks()
else:
    extrude_rects("walls", WALLS["walls"], 0.0, H, M["cap"], M["wall"])
STAGE[0] = "floor"
for f in PLAN["floors"]:
    box("floor_" + f["name"], f["x0"], f["x1"], f["y0"], f["y1"], 0.0, 0.006, M[f["material"]], bevel=0.001)


def frame_member(ax, a0, a1, c, z0, z1, d=0.06, depth=0.07):
    """A window frame bar: along the wall from a0 to a1 at band centre c, from z0 to z1."""
    if ax == "x":
        return box("frame", a0, a1, c - depth / 2, c + depth / 2, z0, z1, M["frame"], bevel=0.003)
    return box("frame", c - depth / 2, c + depth / 2, a0, a1, z0, z1, M["frame"], bevel=0.003)


STAGE[0] = "openings"
SILLS = []
for o in map(snap, PLAN["openings"]):
    x0, x1, y0, y1, ax = o["x0"], o["x1"], o["y0"], o["y1"], o["axis"]
    kind = o["kind"]
    head = DOOR if kind in ("door", "entrance") else WIN
    box("lintel", x0, x1, y0, y1, head, H, M["wall"], bevel=0.002, cap=M["cap"])
    e, t = ((0.035, 0), (0, 0.004)) if ax == "x" else ((0, 0.035), (0.004, 0))  # the traced wall ends a centimetre or two off: no light through that slit
    box("lintel_core", x0 - e[0] + t[0], x1 + e[0] - t[0], y0 - e[1] + t[1], y1 + e[1] - t[1], head + 0.004, H - 0.004, M["wall"], bevel=0.0)
    if kind == "entrance":
        cyc = (y0 + y1) / 2
        box("entrance_door", x0 - 0.04, x1 + 0.04, cyc - 0.03, cyc + 0.03, 0.0, head + 0.005, M["entrance"], bevel=0.004)  # shut tight: a gap here lets the sky in where a corridor is
        continue
    if kind == "door":
        lf = o.get("leaf")
        if lf:
            (hx, hy), (tx, ty) = lf["hinge"], lf["to"]
            if abs(tx - hx) > abs(ty - hy):
                box("door_leaf", min(hx, tx), max(hx, tx), hy - 0.02, hy + 0.02, 0.01, head - 0.01, M["leaf"], bevel=0.004)
            else:
                box("door_leaf", hx - 0.02, hx + 0.02, min(hy, ty), max(hy, ty), 0.01, head - 0.01, M["leaf"], bevel=0.004)
        continue
    sill = o.get("sill", 0.0)
    if sill > 0:
        box("sill", x0, x1, y0, y1, 0.0, sill, M["wall"], bevel=0.002, cap=M["marble"])
        SILLS.append(o)
    a0, a1 = (x0, x1) if ax == "x" else (y0, y1)
    c = (y0 + y1) / 2 if ax == "x" else (x0 + x1) / 2
    zb = max(sill, 0.0)
    spans = [(a0, a1)]
    if o.get("door"):  # the balcony slider stands open, parked inside the fixed pane beside it
        d0, d1 = o["door"]
        spans = [(a0, d0), (d1, a1), (d0 - (d1 - d0) + 0.06, d0 + 0.06, -0.055)]
    for sp_ in spans:
        g0, g1 = sp_[0], sp_[1]
        cc = c + (sp_[2] if len(sp_) > 2 else 0.0)
        if ax == "x":
            box("glass", g0, g1, cc - 0.006, cc + 0.006, zb, head, M["glass"], bevel=0.0)
        else:
            box("glass", cc - 0.006, cc + 0.006, g0, g1, zb, head, M["glass"], bevel=0.0)
        if len(sp_) > 2:
            for e_ in (g0, g1):
                frame_member(ax, e_ - 0.025, e_ + 0.025, cc, zb, head, depth=0.04)
    frame_member(ax, a0, a1, c, zb, zb + 0.06)
    frame_member(ax, a0, a1, c, head - 0.06, head)
    cuts = [a0, a1] + list(o.get("door", []))
    n = max(1, round((a1 - a0) / 1.3))
    cuts += [a0 + (a1 - a0) * k / n for k in range(1, n) if all(abs(a0 + (a1 - a0) * k / n - dd) > 0.3 for dd in o.get("door", []))]
    for cc in sorted(set(round(v, 3) for v in cuts)):
        frame_member(ax, cc - 0.03 if cc > a0 else cc, cc + 0.03 if cc < a1 else cc, c, zb, head)

def skirting(h=0.08, t=0.012):
    """A skirting board round the foot of every wall inside the flat, in one piece: the wall strips and the window
    sills, each grown by the board's thickness, joined on the grid of their own edges."""
    q = lambda v: round(v / 0.005) * 0.005  # the strips are traced off pixels: slivers under 5 mm would not weld
    grown = [(q(r["x0"] - t), q(r["x1"] + t), q(r["y0"] - t), q(r["y1"] + t)) for r in WALLS["walls"] + SILLS]
    inside = [(r["x0"], r["x1"], r["y0"], r["y1"]) for r in WALLS["floor"]]
    xs = sorted({v for r in grown for v in r[:2]})
    ys = sorted({v for r in grown for v in r[2:]})
    cells = []
    for xa, xb in zip(xs, xs[1:]):
        cx = (xa + xb) / 2
        col = [r for r in grown if r[0] < cx < r[1]]
        flo = [r for r in inside if r[0] < cx < r[1]]
        for ya, yb in zip(ys, ys[1:]):
            cy = (ya + yb) / 2
            if any(r[2] < cy < r[3] for r in col) and any(r[2] < cy < r[3] for r in flo):
                cells.append({"x0": xa, "x1": xb, "y0": ya, "y1": yb})
    return _finish(extrude_rects("skirting", cells, 0.0, h, M["door"], M["door"]), 0.003, 2)


STAGE[0] = "builtin"
skirting()

# ---------------------------------------------------------------- balcony: a step down, deck, glass rail
STAGE[0] = "balcony"
B = PLAN["balcony"]
poly_slab("balcony", B["poly"], BALC_Z - 0.25, BALC_Z, M["deck"], M["slab"])
rail = B["rail"]
for (ax0, ay0), (ax1, ay1) in zip(rail, rail[1:]):
    if abs(ax1 - ax0) > abs(ay1 - ay0):
        yy = ay0 + (0.04 if ay0 < 18 else -0.04)
        box("rail_glass", min(ax0, ax1), max(ax0, ax1), yy - 0.008, yy + 0.008, BALC_Z, BALC_Z + 1.0, M["glass"], bevel=0.0)
        box("rail_top", min(ax0, ax1), max(ax0, ax1), yy - 0.025, yy + 0.025, BALC_Z + 1.0, BALC_Z + 1.04, M["black"], bevel=0.004)
    else:
        xx = ax0 + (0.04 if ax0 < 8 else -0.04)
        box("rail_glass", xx - 0.008, xx + 0.008, min(ay0, ay1), max(ay0, ay1), BALC_Z, BALC_Z + 1.0, M["glass"], bevel=0.0)
        box("rail_top", xx - 0.025, xx + 0.025, min(ay0, ay1), max(ay0, ay1), BALC_Z + 1.0, BALC_Z + 1.04, M["black"], bevel=0.004)

# ---------------------------------------------------------------- kitchen
STAGE[0] = "builtin"
K = PLAN["kitchen"]
kx0, kx1, ky0, ky1 = K["run"]
fx0, fx1 = K["fridge"]
box("fridge_column", fx0, fx1, ky0, ky1, 0.0, 2.3, M["oak"], bevel=0.004)
box("plinth", fx1, kx1, ky0, ky1 - 0.06, 0.0, 0.1, M["black"], bevel=0.002)
box("base_units", fx1, kx1, ky0, ky1 - 0.03, 0.1, 0.83, M["sage"], bevel=0.004)
box("handle_rail", fx1, kx1, ky0, ky1 - 0.055, 0.83, 0.86, M["black"], bevel=0.0)  # the shadow gap the doors are opened by
for k in range(1, int((kx1 - fx1) / 0.6) + 1):
    xx = fx1 + k * (kx1 - fx1) / (int((kx1 - fx1) / 0.6) + 1)
    box("unit_seam", xx - 0.002, xx + 0.002, ky1 - 0.032, ky1 - 0.028, 0.12, 0.83, M["black"], bevel=0.0)
    box("unit_seam", xx - 0.002, xx + 0.002, ky0 + 0.348, ky0 + 0.352, 1.5, 2.3, M["black"], bevel=0.0)
box("worktop", fx1, kx1, ky0, ky1, 0.86, 0.9, M["marble"], bevel=0.004)
box("wall_units", fx1, kx1, ky0, ky0 + 0.35, 1.48, 2.3, M["case"], bevel=0.004)
box("wall_units_shelf", fx1, kx1, ky0, ky0 + 0.36, 1.47, 1.49, M["oak"], bevel=0.002)
sx = K["sink"]
box("sink", sx - 0.25, sx + 0.25, ky0 + 0.12, ky0 + 0.52, 0.86, 0.905, M["steel"], bevel=0.01)
box("sink_bowl", sx - 0.22, sx + 0.22, ky0 + 0.15, ky0 + 0.49, 0.75, 0.906, M["black"], bevel=0.0)
cyl("tap", sx, ky0 + 0.08, 0.018, 0.9, 1.22, M["black"])
box("tap_spout", sx - 0.012, sx + 0.012, ky0 + 0.08, ky0 + 0.3, 1.2, 1.225, M["black"], bevel=0.005)
hx = K["hob"]
box("hob", hx - 0.3, hx + 0.3, ky0 + 0.08, ky0 + 0.6, 0.9, 0.906, M["hob"], bevel=0.002)


# ---------------------------------------------------------------- furniture
DIRS = {"+x": Vector((1, 0)), "-x": Vector((-1, 0)), "+y": Vector((0, 1)), "-y": Vector((0, -1))}


def local_box(name, at, d, lx0, lx1, ly0, ly1, z0, z1, mat, **kw):
    """A box in a frame that faces d (plan vector): lx forward, ly sideways."""
    p = Vector((-d.y, d.x))
    cs = [Vector(at) + d * lx + p * ly for lx in (lx0, lx1) for ly in (ly0, ly1)]
    return box(name, min(c.x for c in cs), max(c.x for c in cs), min(c.y for c in cs), max(c.y for c in cs), z0, z1, mat, **kw)


def rect_frame(f):
    """Centre, facing vector, depth (along facing) and length (across) of a rect that faces f['face']."""
    d = DIRS[f["face"]]
    c = Vector(((f["x0"] + f["x1"]) / 2, (f["y0"] + f["y1"]) / 2))
    w, h = f["x1"] - f["x0"], f["y1"] - f["y0"]
    return c, d, (w if d.x else h), (h if d.x else w)


def lean(o, d, angle, pivot_z):
    """Tip a part backwards (against the facing d) about a horizontal line at pivot_z through its own middle."""
    axis = Vector((-d.y, -d.x, 0.0))  # d is in plan coordinates, where y runs the other way
    rot = Matrix.Rotation(angle, 4, axis)
    pivot = Vector((o.location.x, o.location.y, pivot_z))
    o.location = pivot + rot @ (o.location - pivot)
    o.rotation_euler = rot.to_euler()
    return o


def chair(f):
    """A spindle-back dining chair: round legs, a wooden seat frame with a pad on it, a back that leans 9 degrees."""
    at, d = f["at"], DIRS[f["face"]]
    side = Vector((-d.y, d.x))

    def xy(lx, ly):
        return Vector(at) + d * lx + side * ly

    back = math.radians(9)
    for sx_ in (-1, 1):
        for sy_ in (-1, 1):
            p = xy(sx_ * 0.185, sy_ * 0.185)
            cyl("chair_leg", p.x, p.y, 0.016, 0.0, 0.435, M["oak"], verts=20, bevel=0.003)
    local_box("chair_frame", at, d, -0.215, 0.215, -0.215, 0.215, 0.425, 0.452, M["oak"], bevel=0.008, seg=3)
    local_box("chair_seat", at, d, -0.2, 0.205, -0.2, 0.2, 0.45, 0.492, M["boucle"], bevel=0.02, seg=5)
    for sy_ in (-1, 1):
        p = xy(-0.2, sy_ * 0.185)
        lean(cyl("chair_post", p.x, p.y, 0.015, 0.45, 0.83, M["oak"], verts=20, bevel=0.003), d, back, 0.45)
    for k in range(5):
        p = xy(-0.2, -0.12 + 0.06 * k)
        lean(cyl("chair_spindle", p.x, p.y, 0.0075, 0.45, 0.78, M["oak"], verts=12, bevel=0.0), d, back, 0.45)
    lean(local_box("chair_back", at, d, -0.216, -0.184, -0.21, 0.21, 0.75, 0.84, M["oak"], bevel=0.013, seg=4), d, back, 0.45)


def sofa(f):
    c, d, D, Lg = rect_frame(f)
    at = (c.x, c.y)
    fr, bk = D / 2, -D / 2
    for sx_ in (bk + 0.06, fr - 0.06):
        for sy_ in (-Lg / 2 + 0.08, Lg / 2 - 0.08):
            local_box("sofa_foot", at, d, sx_ - 0.025, sx_ + 0.025, sy_ - 0.025, sy_ + 0.025, 0.0, 0.08, M["black"], bevel=0.004)
    local_box("sofa_base", at, d, bk, fr, -Lg / 2, Lg / 2, 0.08, 0.36, M["boucle"], bevel=0.035, seg=4)
    local_box("sofa_back", at, d, bk, bk + 0.2, -Lg / 2, Lg / 2, 0.36, 0.76, M["boucle"], bevel=0.06, seg=5)
    for s_ in (-1, 1):
        local_box("sofa_arm", at, d, bk, fr, s_ * Lg / 2 - (0.2 if s_ > 0 else 0), s_ * Lg / 2 + (0.2 if s_ < 0 else 0), 0.36, 0.6, M["boucle"], bevel=0.06, seg=5)
    inner0, inner1 = -Lg / 2 + 0.2, Lg / 2 - 0.2
    n = 2
    for k in range(n):
        a0 = inner0 + (inner1 - inner0) * k / n + 0.008
        a1 = inner0 + (inner1 - inner0) * (k + 1) / n - 0.008
        local_box("sofa_seat", at, d, bk + 0.2, fr - 0.01, a0, a1, 0.36, 0.52, M["boucle"], bevel=0.07, seg=6)
        local_box("sofa_cushion", at, d, bk + 0.18, bk + 0.42, a0, a1, 0.5, 0.88, M["boucle"], bevel=0.09, seg=6)
    for a0, mat in ((inner0 + 0.06, M["throw"]), (inner1 - 0.5, M["linen_greige"])):
        local_box("sofa_pillow", at, d, bk + 0.38, bk + 0.52, a0, a0 + 0.44, 0.52, 0.94, mat, bevel=0.06, seg=5)


def bed(f):
    head = f["head"]
    d = DIRS[head]  # points at the headboard
    c = Vector(((f["x0"] + f["x1"]) / 2, (f["y0"] + f["y1"]) / 2))
    Lb = (f["x1"] - f["x0"]) if d.x else (f["y1"] - f["y0"])
    Wb = (f["y1"] - f["y0"]) if d.x else (f["x1"] - f["x0"])
    at = (c.x, c.y)
    hd, ft = Lb / 2, -Lb / 2
    local_box("bed_frame", at, d, ft, hd - 0.08, -Wb / 2, Wb / 2, 0.08, 0.34, M["upholstery"], bevel=0.03, seg=4)
    local_box("bed_plinth", at, d, ft + 0.08, hd - 0.16, -Wb / 2 + 0.08, Wb / 2 - 0.08, 0.0, 0.09, M["black"], bevel=0.004)
    local_box("headboard", at, d, hd - 0.1, hd, -Wb / 2 - 0.04, Wb / 2 + 0.04, 0.08, 1.15, M["upholstery"], bevel=0.05, seg=5)
    local_box("mattress", at, d, ft + 0.03, hd - 0.12, -Wb / 2 + 0.03, Wb / 2 - 0.03, 0.34, 0.58, M["linen"], bevel=0.05, seg=5)
    local_box("duvet", at, d, ft - 0.02, hd - 0.68, -Wb / 2 - 0.02, Wb / 2 + 0.02, 0.3, 0.64, M["linen"], bevel=0.06, seg=6)
    local_box("duvet_fold", at, d, hd - 0.82, hd - 0.62, -Wb / 2 - 0.02, Wb / 2 + 0.02, 0.6, 0.67, M["linen"], bevel=0.035, seg=5)
    local_box("throw", at, d, ft + 0.12, ft + 0.62, -Wb / 2 - 0.035, Wb / 2 + 0.035, 0.62, 0.66, M["throw"], bevel=0.02, seg=4)
    gap = 0.04
    pw = (Wb - 0.16 - gap) / 2
    for s_ in (-1, 1):
        a0 = (gap / 2) if s_ > 0 else -(gap / 2) - pw
        local_box("pillow", at, d, hd - 0.58, hd - 0.14, a0, a0 + pw, 0.58, 0.76, M["linen"], bevel=0.07, seg=6)
    local_box("pillow_front", at, d, hd - 0.66, hd - 0.46, -0.32, 0.32, 0.58, 0.9, M["linen_greige"], bevel=0.07, seg=6)


def nightstand(f, interior=False):
    x, y = f["at"]
    box("nightstand", x - 0.22, x + 0.22, y - 0.2, y + 0.2, 0.16, 0.52, M["oak"], bevel=0.006)
    box("nightstand_seam", x - 0.2, x + 0.2, y - 0.205, y + 0.205, 0.34, 0.343, M["black"], bevel=0.0)
    cyl("lamp_base", x, y, 0.07, 0.52, 0.7, M["ceramic"], bevel=0.02, seg=4)
    cyl("lamp_shade", x, y, 0.15, 0.68, 0.9, M["shade"], bevel=0.004)


def wardrobe(f):
    box("wardrobe", f["x0"], f["x1"], f["y0"], f["y1"], 0.0, 2.4, M["case"], bevel=0.004)
    long_x = f["x1"] - f["x0"] >= f["y1"] - f["y0"]
    a0, a1 = (f["x0"], f["x1"]) if long_x else (f["y0"], f["y1"])
    n = max(1, round((a1 - a0) / 0.5))
    for k in range(1, n):
        a = a0 + (a1 - a0) * k / n
        if long_x:
            box("wardrobe_seam", a - 0.002, a + 0.002, f["y0"] - 0.002, f["y1"] + 0.002, 0.02, 2.38, M["black"], bevel=0.0)
        else:
            box("wardrobe_seam", f["x0"] - 0.002, f["x1"] + 0.002, a - 0.002, a + 0.002, 0.02, 2.38, M["black"], bevel=0.0)


def tv_console(f):
    c, d, D, Lg = rect_frame(f)
    at = (c.x, c.y)
    local_box("tv_console", at, d, -D / 2, D / 2, -Lg / 2, Lg / 2, 0.18, 0.5, M["oak"], bevel=0.006)
    for k in (-1, 0, 1):
        local_box("console_seam", at, d, D / 2 - 0.004, D / 2 + 0.002, k * Lg / 3 - 0.002, k * Lg / 3 + 0.002, 0.2, 0.48, M["black"], bevel=0.0)
    if f.get("tv"):
        w = min(1.45, Lg - 0.2)
        # on the face of the wall behind it: where a pier stands out from the wall, a screen hung at the console's back is inside it
        ax_, ay_ = ("x", "y") if d.x else ("y", "x")
        sgn = d.x or d.y
        back = -D / 2
        for r in WALLS["walls"]:
            face = r[ax_ + "0"] if sgn < 0 else r[ax_ + "1"]
            reach = sgn * (face - (c.x if d.x else c.y))
            if r[ay_ + "1"] > (c.y if d.x else c.x) - w / 2 and r[ay_ + "0"] < (c.y if d.x else c.x) + w / 2 and abs(reach + D / 2) < 0.3:
                back = max(back, reach)
        local_box("tv", at, d, back + 0.002, back + 0.037, -w / 2, w / 2, 1.0, 1.0 + w * 0.5625, M["tv"], bevel=0.004)
        if f["tv"] == "on":  # the picture, inside a 12 mm bezel
            fwd = Vector((d.x, -d.y, 0.0))  # plan to world: y runs the other way
            right = Vector((-fwd.y, fwd.x, 0.0))  # the viewer's right, looking at the screen
            mid = Vector((P(*at).x, P(*at).y, 0.0)) + fwd * (back + 0.038)
            hw, z0_, z1_ = w / 2 - 0.012, 1.012, 1.0 + w * 0.5625 - 0.012
            bm = bmesh.new()
            uvl = bm.loops.layers.uv.new("UVMap")
            quad = bm.faces.new([bm.verts.new(mid + right * (sx * hw) + Vector((0, 0, zz))) for sx, zz in ((-1, z0_), (1, z0_), (1, z1_), (-1, z1_))])
            for lp_, uv_ in zip(quad.loops, ((0, 0), (1, 0), (1, 1), (0, 1))):
                lp_[uvl].uv = uv_
            _obj("tv_picture", bm, [M["tv_on"]])


def rug(f):
    box("rug", f["x0"], f["x1"], f["y0"], f["y1"], 0.006, 0.02, M[f.get("material", "rug")], bevel=0.006, seg=2)


def coffee_table(f, top="stone"):
    x, y = f["at"]
    cyl("table_top", x, y, f["r"], f["h"] - 0.035, f["h"], M[top], bevel=0.008, seg=3)
    cyl("table_base", x, y, f["r"] * 0.62, 0.0, f["h"] - 0.035, M["oak"], bevel=0.006)


def side_table(f):
    x, y = f["at"]
    cyl("side_top", x, y, f["r"], f["h"] - 0.025, f["h"], M["oak"], bevel=0.006)
    cyl("side_stem", x, y, 0.02, 0.012, f["h"] - 0.025, M["black"], bevel=0.0)
    cyl("side_foot", x, y, f["r"] * 0.6, 0.0, 0.014, M["black"], bevel=0.003)


def dining_table(f):
    box("dining_top", f["x0"], f["x1"], f["y0"], f["y1"], 0.725, 0.76, M["oak"], bevel=0.008, seg=3)
    box("dining_apron", f["x0"] + 0.09, f["x1"] - 0.09, f["y0"] + 0.09, f["y1"] - 0.09, 0.655, 0.725, M["oak"], bevel=0.003)
    for x in (f["x0"] + 0.1, f["x1"] - 0.1):
        for y in (f["y0"] + 0.1, f["y1"] - 0.1):
            box("dining_leg", x - 0.02, x + 0.02, y - 0.02, y + 0.02, 0.0, 0.72, M["black"], bevel=0.004)


def console(f):
    box("console", f["x0"], f["x1"], f["y0"], f["y1"], 0.0, f.get("h", 0.75), M["oak"], bevel=0.006)


def shower(f):
    box("shower_tray", f["x0"], f["x1"], f["y0"], f["y1"], 0.0, 0.035, M["ceramic"], bevel=0.006)
    g = f["glass"]
    if g in ("y0", "y1"):
        y = f[g]
        box("shower_glass", f["x0"], f["x1"], y - 0.005, y + 0.005, 0.035, 2.0, M["shower_glass"], bevel=0.0)
    else:
        x = f[g]
        box("shower_glass", x - 0.005, x + 0.005, f["y0"], f["y1"], 0.035, 2.0, M["shower_glass"], bevel=0.0)


def toilet(f):
    at, d = f["at"], DIRS[f["face"]]
    local_box("toilet", at, d, -0.22, 0.32, -0.185, 0.185, 0.3, 0.42, M["ceramic"], bevel=0.07, seg=5)
    local_box("toilet_seat", at, d, -0.2, 0.3, -0.18, 0.18, 0.42, 0.44, M["ceramic"], bevel=0.015, seg=3)
    local_box("flush_plate", at, d, -0.26, -0.245, -0.12, 0.12, 0.98, 1.14, M["steel"], bevel=0.003)


def vanity(f):
    c, d, D, Lg = rect_frame(f)
    at = (c.x, c.y)
    local_box("vanity", at, d, -D / 2, D / 2, -Lg / 2, Lg / 2, 0.32, 0.82, M["oak"], bevel=0.005)
    local_box("vanity_top", at, d, -D / 2, D / 2 + 0.01, -Lg / 2, Lg / 2, 0.82, 0.85, M["marble"], bevel=0.003)
    local_box("basin", at, d, -D / 2 + 0.17, D / 2 - 0.08, -0.2, 0.2, 0.85, 0.98, M["ceramic"], bevel=0.04, seg=4)


def bathtub(f):
    x0, x1, y0, y1 = f["x0"], f["x1"], f["y0"], f["y1"]
    t = 0.08
    box("tub_bottom", x0, x1, y0, y1, 0.0, 0.14, M["ceramic"], bevel=0.02)
    for a in ((x0, x0 + t, y0, y1), (x1 - t, x1, y0, y1), (x0, x1, y0, y0 + t), (x0, x1, y1 - t, y1)):
        box("tub_rim", *a, 0.0, 0.56, M["ceramic"], bevel=0.025, seg=3)


def washer(f):
    x, y = f["at"]
    box("washer", x - 0.3, x + 0.3, y - 0.3, y + 0.3, 0.0, 0.85, M["ceramic"], bevel=0.02, seg=3)
    door = cyl("washer_door", x, y + 0.3, 0.2, -0.015, 0.015, M["tv"], bevel=0.006)
    door.rotation_euler = (math.pi / 2, 0, 0)
    door.location.z = 0.45


def pendant(f):
    x, y = f["at"]
    src, mn, mx = model_src("modern_ceiling_lamp_01")
    hgt = mx.z - mn.z
    low = 1.82  # the shade's underside: above a standing eye (the film walks at 1.62), or it hangs in every view
    place("modern_ceiling_lamp_01", x, y, z=low, coll=INTERIOR)
    cyl("pendant_cord", x, y, 0.004, low + hgt, H, M["black"], bevel=0.0, coll=INTERIOR)
    ld = bpy.data.lights.new("pendant_light", "POINT")
    ld.energy = 35
    ld.color = (1.0, 0.8, 0.58)
    ld.shadow_soft_size = 0.08
    lo = link(bpy.data.objects.new("pendant_light", ld), INTERIOR)
    p = P(x, y)
    lo.location = (p.x, p.y, low + 0.08)


SOFT = os.environ.get("BLUEPRINT_SOFT", os.path.join(os.path.expanduser("~"), ".blueprint", "soft"))
SOFT_MAT = {"upholstery": "upholstery", "sheet": "linen", "linen": "linen_greige", "accent": "throw", "accent2": "linen_greige",
            "throw": "throw", "oak": "oak", "sofa": "boucle"}
_soft = {}


def soft(f):
    """The sofa or bed of this rectangle as tools/softkit.py sewed it (cushions and bedding are cloth simulations), set
    down as one piece; None when it has not been sewn, and the boxes above stand in."""
    c, d, D, Lg = rect_frame(dict(f, face=f.get("face") or f["head"]))
    tag = f"sofa_{round(D * 100)}x{round(Lg * 100)}" if f["type"] == "sofa" else f"bed_{round(Lg * 100)}x{round(D * 100)}"
    path = os.path.join(SOFT, tag + ".blend")
    if not os.path.exists(path):
        print(f"{tag}: not sewn, boxes instead (blender -b --factory-startup -P tools/softkit.py -- --items houses/apartment/plan.json --key furniture --out {SOFT})")
        return None
    if tag not in _soft:
        with bpy.data.libraries.load(path) as (src, dst):
            dst.collections = [tag]
        _soft[tag] = dst.collections[0]
        for o in _soft[tag].objects:
            o.data.materials.clear()
            o.data.materials.append(M[SOFT_MAT[o["part"].split("/")[1]]])
    e = bpy.data.objects.new(tag, None)
    e.instance_type = "COLLECTION"
    e.instance_collection = _soft[tag]
    p = P(c.x, c.y)
    e.location = (p.x, p.y, 0.0)
    e.rotation_euler = (0, 0, math.atan2(-d.y, d.x))  # the item's +x is its front (a sofa) or its head (a bed)
    return link(e)


BUILD = {"chair": chair, "sofa": sofa, "bed": bed, "nightstand": nightstand, "wardrobe": wardrobe, "tv_console": tv_console,
         "rug": rug, "coffee_table": coffee_table, "side_table": side_table, "dining_table": dining_table, "console": console,
         "shower": shower, "toilet": toilet, "vanity": vanity, "bathtub": bathtub, "washer": washer, "pendant": pendant}
STAGE_OF = {"wardrobe": "builtin", "shower": "builtin", "toilet": "builtin", "vanity": "builtin", "bathtub": "builtin",
            "washer": "builtin", "tv_console": "builtin", "console": "builtin", "rug": "rug", "pendant": "ceiling",
            "plant": "decor", "model": "decor", "armchair": "decor"}
for f in PLAN["furniture"]:
    t = f["type"]
    STAGE[0] = STAGE_OF.get(t, "furniture")
    if t in ("sofa", "bed") and soft(f):
        continue
    if t in BUILD:
        BUILD[t](f)
    elif t in ("plant", "model", "armchair"):
        x, y = f["at"]
        z = BALC_Z if in_balcony(x, y) else 0.0
        if t == "plant":
            place(f["model"], x, y, z=z, yaw=f.get("yaw", (x * 37 + y * 53) % 360), height=f["size"])
        else:
            place(f["model"], x, y, z=z, yaw=f.get("yaw", 0), scale=f.get("size", 1.0))
# ---------------------------------------------------------------- soft furnishings: sheer curtains, art, a vase
STAGE[0] = "decor"
def sheer_mat():
    m = bpy.data.materials.new("sheer")
    m.use_nodes = True
    N, L = m.node_tree.nodes, m.node_tree.links
    b = N["Principled BSDF"]
    inp(b, "Base Color", (0.9, 0.88, 0.84, 1))
    inp(b, "Roughness", 0.95)
    tl = N.new("ShaderNodeBsdfTranslucent")
    tl.inputs["Color"].default_value = (0.95, 0.9, 0.82, 1)
    mix = N.new("ShaderNodeMixShader")
    mix.inputs[0].default_value = 0.6
    L.new(b.outputs[0], mix.inputs[1])
    L.new(tl.outputs[0], mix.inputs[2])
    L.new(mix.outputs[0], N["Material Output"].inputs["Surface"])
    return m


SHEER = sheer_mat()


def curtain(ax, a0, a1, c, amp=0.045, period=0.16, z0=0.02, z1=2.72):
    """A gathered sheer panel along the wall (ax = 'x' or 'y') from a0 to a1, hanging at c off the glass."""
    bm = bmesh.new()
    n = max(8, int((a1 - a0) / period * 8))
    rows = []
    levels = 14
    for zz in (z0 + (z1 - z0) * j / levels for j in range(levels + 1)):
        row = []
        for k in range(n + 1):
            a = a0 + (a1 - a0) * k / n
            w = c + amp * math.sin(2 * math.pi * (a - a0) / period)
            p = P(a, w) if ax == "x" else P(w, a)
            row.append(bm.verts.new((p.x, p.y, zz)))
        rows.append(row)
    for j in range(levels):
        for k in range(n):
            bm.faces.new((rows[j][k], rows[j][k + 1], rows[j + 1][k + 1], rows[j + 1][k]))
    o = _obj("curtain", bm, [SHEER])
    # the hem hangs a little out of line and moves in the air from the open balcony door; the rail holds the top
    hem = o.vertex_groups.new(name="hem")
    for v in o.data.vertices:
        hem.add([v.index], max(0.0, (z1 - v.co.z) / (z1 - z0)) ** 1.5, "REPLACE")
    air = o.modifiers.new("breeze", "DISPLACE")
    air.texture, air.texture_coords, air.texture_coords_object = BREEZE_TEX, "OBJECT", BREEZE
    air.direction, air.vertex_group, air.strength, air.mid_level = ("Y" if ax == "x" else "X"), "hem", 0.16, 0.5
    sol = o.modifiers.new("thick", "SOLIDIFY")
    sol.thickness = 0.004
    for p in o.data.polygons:
        p.use_smooth = True
    return o


BREEZE = bpy.data.objects.new("breeze", None)  # the air: it drifts up with the frames and the curtains follow
ROOT.objects.link(BREEZE)
BREEZE.driver_add("location", 2).driver.expression = "frame / 55"
BREEZE_TEX = bpy.data.textures.new("breeze", "CLOUDS")
BREEZE_TEX.noise_scale = 0.7
CURTAINS = [("y", 14.75, 15.2, 7.16), ("y", 16.35, 16.8, 7.16), ("y", 18.85, 19.3, 7.1), ("x", 8.95, 9.4, 19.98),
            ("x", 11.65, 12.0, 20.08), ("x", 12.95, 13.3, 20.08), ("x", 15.4, 15.75, 18.2), ("x", 16.75, 17.1, 18.2),
            ("x", 18.35, 18.7, 18.2), ("x", 19.65, 20.0, 18.2)]
for ax_, a0_, a1_, c_ in CURTAINS:
    curtain(ax_, a0_, a1_, c_)

# a framed photograph over the sofa, on the pillar's inner face: clouds, cut from the sky the flat is lit by
def photo_mat():
    m = principled("art_photo", (0.5, 0.5, 0.5), 0.5)
    N, L = m.node_tree.nodes, m.node_tree.links
    tc = N.new("ShaderNodeTexCoord")
    xyz = N.new("ShaderNodeSeparateXYZ")  # the print hangs in the y-z plane of its own box: 1.04 m by 0.56 m
    L.new(tc.outputs["Object"], xyz.inputs[0])
    uv = N.new("ShaderNodeCombineXYZ")
    for axis_, slot_, at_ in (("Y", "X", 0.62), ("Z", "Y", 0.6)):  # a sixth of the panorama across, just above the horizon
        k_ = N.new("ShaderNodeMath")
        k_.operation = "MULTIPLY_ADD"
        k_.inputs[1].default_value, k_.inputs[2].default_value = 0.16, at_
        L.new(xyz.outputs[axis_], k_.inputs[0])
        L.new(k_.outputs[0], uv.inputs[slot_])
    im = N.new("ShaderNodeTexImage")
    im.image = bpy.data.images.load(ASSETS["kloofendal_48d_partly_cloudy_puresky"], check_existing=True)
    L.new(uv.outputs[0], im.inputs["Vector"])
    hs = N.new("ShaderNodeHueSaturation")  # a print has no highlights brighter than its paper
    hs.inputs["Saturation"].default_value = 0.75
    hs.inputs["Value"].default_value = 0.45
    L.new(im.outputs["Color"], hs.inputs["Color"])
    cl = N.new("ShaderNodeMixRGB")
    cl.blend_type, cl.use_clamp = "MIX", True
    cl.inputs[0].default_value = 0.0
    L.new(hs.outputs["Color"], cl.inputs[1])
    L.new(cl.outputs[0], N["Principled BSDF"].inputs["Base Color"])
    return m


box("art_frame", 7.08, 7.115, 17.75, 19.05, 1.3, 2.12, M["black"], bevel=0.004)
box("art_mount", 7.115, 7.119, 17.79, 19.01, 1.34, 2.08, M["paper"], bevel=0.0)
box("art_print", 7.119, 7.1205, 17.88, 18.92, 1.43, 1.99, photo_mat(), bevel=0.0)
place("ceramic_vase_01", 8.95, 16.07, z=0.76, height=0.26)
place("potted_plant_04", 10.45, 14.5, z=0.9, height=0.28)

# recessed downlights: living room, kitchen, the hall and the master bedroom (interior shots only)
STAGE[0] = "ceiling"
DOWN = ((7.9, 15.2), (9.6, 15.2), (8.0, 17.6), (9.6, 17.6), (8.0, 19.3), (9.6, 19.3), (12.3, 14.45), (13.9, 13.85),
        (15.5, 13.85), (17.0, 13.85), (18.35, 13.95), (18.25, 16.0), (18.25, 17.6))
ROOM_DOWN = {"bath1": ((17.35, 12.30), (15.80, 11.45)), "bath2": ((19.10, 12.17), (20.23, 12.68)),
             "dressing": ((13.80, 11.48),), "laundry": ((15.47, 12.64),), "hall": ((11.70, 13.85),)}
DOWN += tuple(p for points in ROOM_DOWN.values() for p in points)
ROOM_DOWN_OBJECTS = {}
for dx, dy in DOWN:
    trim = cyl("downlight_trim", dx, dy, 0.055, H - 0.012, H - 0.002, M["white"], bevel=0.002, coll=INTERIOR)
    lens = cyl("downlight", dx, dy, 0.038, H - 0.014, H - 0.011, M["downlight"], bevel=0.0, coll=INTERIOR)
    sl = bpy.data.lights.new("downlight_spot", "SPOT")
    sl.energy = 22
    sl.color = (1.0, 0.84, 0.64)
    sl.spot_size = math.radians(110)
    sl.spot_blend = 0.7
    sl.shadow_soft_size = 0.04
    so_ = link(bpy.data.objects.new("downlight_spot", sl), INTERIOR)
    pp = P(dx, dy)
    so_.location = (pp.x, pp.y, H - 0.03)
    if any((dx, dy) in points for points in ROOM_DOWN.values()):
        ROOM_DOWN_OBJECTS[dx, dy] = (trim, lens, so_)
STAGE[0] = "decor"

# books and a vase on the living-room console
for k, (h_, mat) in enumerate(((0.035, M["art"]), (0.03, M["linen_greige"]), (0.04, M["art2"]))):
    z_ = 0.5 + sum(v for v, _ in ((0.035, 0), (0.03, 0), (0.04, 0))[:k])
    box("book", 10.45, 10.68, 18.75 - 0.01 * k, 19.05 + 0.01 * k, z_, z_ + h_, mat, bevel=0.003)
place("ceramic_vase_01", 10.56, 17.75, z=0.5, height=0.34)
# someone was here a minute ago: coffee still steaming on the low table beside an open book
cyl("mug", 9.2, 17.82, 0.04, 0.36, 0.455, M["ceramic"], bevel=0.004)
cyl("mug_coffee", 9.2, 17.82, 0.034, 0.452, 0.4565, M["coffee"], bevel=0.0)
box("mug_handle", 9.236, 9.262, 17.814, 17.826, 0.385, 0.435, M["ceramic"], bevel=0.005)
box("steam", 9.155, 9.245, 17.775, 17.865, 0.46, 0.7, M["steam"], bevel=0.0)
for s_ in (-1, 1):
    bx_, by_ = 9.44 + s_ * 0.078 * math.cos(0.5), 18.08 + s_ * 0.078 * math.sin(0.5)
    for nm_, w_, t_, zz_, mat_ in (("book_cover", 0.158, 0.004, 0.0, M["art2"]), ("book_pages", 0.15, 0.014, 0.004, M["paper"])):
        bo_ = box(nm_, bx_ - w_ / 2, bx_ + w_ / 2, by_ - 0.11, by_ + 0.11, 0.36 + zz_, 0.36 + zz_ + t_, mat_, bevel=0.002)
        bo_.rotation_euler = (0, s_ * 0.05 if nm_ == "book_pages" else 0.0, -0.5)
        bo_.location.z += 0.004 if nm_ == "book_pages" else 0.0
# what a kitchen in use has out: a board and lemons by the sink, a bowl of apples; a basket by the sofa
for mid_, x_, y_, z_, yaw_ in (("wooden_cutting_board", 9.15, 14.56, 0.9, 8), ("lemon", 8.84, 14.62, 0.9, 40), ("lemon", 8.93, 14.5, 0.9, 200),
                               ("wooden_bowl_01", 10.05, 14.55, 0.9, 0), ("food_apple_01", 10.01, 14.53, 0.925, 0),
                               ("food_apple_01", 10.1, 14.58, 0.925, 130), ("food_apple_01", 10.06, 14.5, 0.93, 250),
                               ("wicker_basket_01", 7.5, 16.98, 0.0, 20)):
    if mid_ in ASSETS:  # fetched since: an older asset folder simply has a barer room
        place(mid_, x_, y_, z=z_, yaw=yaw_)

STAGE[0] = "ground"
PLAN_IMG = os.environ.get("BLUEPRINT_PLAN", os.path.join(HERE, "plan.png")) if FILM else None
if FILM and os.path.exists(PLAN_IMG):
    # the listing sheet itself is the ground: the building grows out of its own drawing
    IMW, IMH, PXM = 2262, 3200, 86.0
    bm = bmesh.new()
    corners = [(-30, -30), (60, -30), (60, 70), (-30, 70)]
    vs = [bm.verts.new((P(x, y).x, P(x, y).y, -0.062)) for x, y in corners]
    face = bm.faces.new(vs)
    bm.normal_update()
    if face.normal.z < 0:
        face.normal_flip()
    uvl = bm.loops.layers.uv.new("UVMap")
    for lp_ in face.loops:
        x, y = lp_.vert.co.x + CX, CY - lp_.vert.co.y
        lp_[uvl].uv = (x * PXM / IMW, 1 - y * PXM / IMH)
    pm = bpy.data.materials.new("plan_sheet")
    pm.use_nodes = True
    PN, PL = pm.node_tree.nodes, pm.node_tree.links
    pb = PN["Principled BSDF"]
    inp(pb, "Roughness", 0.8)
    ptc = PN.new("ShaderNodeTexCoord")
    pim = PN.new("ShaderNodeTexImage")
    pim.image = bpy.data.images.load(PLAN_IMG)
    pim.extension = "CLIP"
    pim.interpolation = "Cubic"
    PL.new(ptc.outputs["UV"], pim.inputs["Vector"])
    sub = PN.new("ShaderNodeVectorMath")
    sub.operation = "SUBTRACT"
    PL.new(pim.outputs["Color"], sub.inputs[0])
    sub.inputs[1].default_value = (1, 1, 1)
    scl = PN.new("ShaderNodeVectorMath")
    scl.operation = "SCALE"
    PL.new(sub.outputs[0], scl.inputs[0])
    PL.new(pim.outputs["Alpha"], scl.inputs["Scale"])
    add = PN.new("ShaderNodeVectorMath")
    add.operation = "ADD"
    PL.new(scl.outputs[0], add.inputs[0])
    add.inputs[1].default_value = (1, 1, 1)
    dim = PN.new("ShaderNodeVectorMath")
    dim.operation = "SCALE"
    PL.new(add.outputs[0], dim.inputs[0])
    dim.inputs["Scale"].default_value = 0.9
    PL.new(dim.outputs[0], pb.inputs["Base Color"])
    ground = _obj("plan_sheet", bm, [pm])
elif FILM:
    desk = principled("plan_desk", (0.13, 0.112, 0.094), 0.82)
    dn, dl = desk.node_tree.nodes, desk.node_tree.links
    noise = dn.new("ShaderNodeTexNoise")
    dl.new(dn.new("ShaderNodeTexCoord").outputs["Object"], noise.inputs["Vector"])
    noise.inputs["Scale"].default_value = 3.0
    rough = dn.new("ShaderNodeMapRange")
    rough.inputs["To Min"].default_value = 0.73
    rough.inputs["To Max"].default_value = 0.89
    dl.new(noise.outputs["Fac"], rough.inputs["Value"])
    dl.new(rough.outputs[0], dn["Principled BSDF"].inputs["Roughness"])
    materials = [desk, principled("plan_paper", (0.62, 0.59, 0.53), 0.9),
                 principled("plan_room_tint", (0.55, 0.52, 0.46), 0.9),
                 principled("plan_wet_room_tint", (0.43, 0.49, 0.49), 0.9),
                 principled("plan_linework", (0.075, 0.095, 0.105), 0.85),
                 principled("plan_poche", (0.023, 0.031, 0.037), 0.85)]
    heights = (-0.075, -0.062, -0.0616, -0.0612, -0.0608, -0.0604)
    verts, faces, indices = [], [], []

    def sheet_face(points, layer):
        i = len(verts)
        verts.extend((x - CX, CY - y, heights[layer]) for x, y in points)
        faces.append(tuple(reversed(range(i, len(verts)))))
        indices.append(layer)

    def sheet_rect(x0, x1, y0, y1):
        return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]

    def sheet_stroke(points, width=0.055, closed=False):
        for (x, y), (u, v) in zip(points, points[1:] + (points[:1] if closed else [])):
            length = math.hypot(u - x, v - y)
            if length:
                a, b = (u - x) * width / (2 * length), (v - y) * width / (2 * length)
                sheet_face([(x - a + b, y - b - a), (u + a + b, v + b - a),
                            (u + a - b, v + b + a), (x - a - b, y - b + a)], 4)

    def sheet_arc(x, y, radius, start, sweep, steps):
        return [(x + radius * math.cos(start + sweep * i / steps),
                 y + radius * math.sin(start + sweep * i / steps)) for i in range(steps + 1)]

    balcony = PLAN["balcony"]["poly"]
    walls = WALLS["walls"]
    x0 = min(min(r["x0"] for r in walls), min(x for x, y in balcony))
    x1 = max(max(r["x1"] for r in walls), max(x for x, y in balcony))
    y0 = min(min(r["y0"] for r in walls), min(y for x, y in balcony))
    y1 = max(max(r["y1"] for r in walls), max(y for x, y in balcony))
    sheet_face(sheet_rect(-30, 60, -30, 70), 0)
    sheet_face(sheet_rect(x0 - 3.5, x1 + 3.5, y0 - 3.5, y1 + 3.5), 1)
    sheet_stroke(sheet_rect(x0 - 3.05, x1 + 3.05, y0 - 3.05, y1 + 3.05), 0.065, closed=True)
    tx, ty = x1 + 2.65, y0 - 2.65
    sheet_stroke(sheet_rect(tx - 4.2, tx, ty, ty + 1.25), closed=True)
    sheet_stroke([(tx - 4.2, ty + 0.75), (tx, ty + 0.75)])
    for dx in (1.0, 2.15, 3.1):
        sheet_stroke([(tx - dx, ty + 0.75), (tx - dx, ty + 1.25)])

    for layer, rects in ((2, WALLS["floor"]), (3, PLAN["floors"]), (5, walls)):
        for r in rects:
            sheet_face(sheet_rect(r["x0"], r["x1"], r["y0"], r["y1"]), layer)
    sheet_stroke(balcony, 0.075, closed=True)

    for o in map(snap, PLAN["openings"]):
        along_x = o["axis"] == "x"
        lo, hi, b0, b1 = (o[k] for k in (("x0", "x1", "y0", "y1") if along_x else ("y0", "y1", "x0", "x1")))
        if o["kind"] in ("window", "glazing"):
            for frac in (0.28, 0.72):
                c = b0 + (b1 - b0) * frac
                sheet_stroke([(lo, c), (hi, c)] if along_x else [(c, lo), (c, hi)])
        else:
            leaf = o.get("leaf")
            if leaf:
                (hx, hy), (ex, ey) = leaf["hinge"], leaf["to"]
            else:
                c = (b0 + b1) / 2
                hx, hy, ex, ey = (lo, c, lo, c - (hi - lo)) if along_x else (c, lo, c + (hi - lo), lo)
            hinge = hx if along_x else hy
            toward_hi = abs(hinge - lo) <= abs(hinge - hi)
            shut = (0 if toward_hi else math.pi) if along_x else (math.pi / 2 if toward_hi else -math.pi / 2)
            opened = math.atan2(ey - hy, ex - hx)
            sweep = math.copysign(math.pi / 2, math.sin(shut - opened))
            sheet_stroke([(hx, hy), (ex, ey)], 0.075)
            sheet_stroke(sheet_arc(hx, hy, math.hypot(ex - hx, ey - hy), opened, sweep, 16))

    mark_sizes = {"chair": 0.22, "nightstand": 0.19, "washer": 0.26}
    for f in PLAN["furniture"]:
        if "x0" in f:
            points = sheet_rect(f["x0"], f["x1"], f["y0"], f["y1"])
        else:
            x, y = f["at"]
            if f["type"] in mark_sizes:
                s = mark_sizes[f["type"]]
                points = sheet_rect(x - s, x + s, y - s, y + s)
            else:
                points = sheet_arc(x, y, f.get("r", 0.24 * f.get("size", 1)), 0, math.tau, 24)[:-1]
        sheet_stroke(points, closed=True)

    dy, dx = y0 - 0.85, x0 - 0.85
    sheet_stroke([(x0 - 0.18, dy), (x1 + 0.18, dy)])
    sheet_stroke([(dx, y0 - 0.18), (dx, y1 + 0.18)])
    for i in range(5):
        x, y = x0 + (x1 - x0) * i / 4, y0 + (y1 - y0) * i / 4
        sheet_stroke([(x - 0.12, dy + 0.12), (x + 0.12, dy - 0.12)])
        sheet_stroke([(dx - 0.12, y + 0.12), (dx + 0.12, y - 0.12)])
    nx, ny = x0 - 1.95, y0 + 0.6
    sheet_stroke([(nx, ny + 0.85), (nx, ny)], 0.08)
    sheet_face([(nx, ny - 0.35), (nx + 0.2, ny + 0.15), (nx - 0.2, ny + 0.15)], 4)
    sx, sy = x0 - 2.65, y0 - 1.72
    sheet_stroke(sheet_rect(sx, sx + 3, sy, sy + 0.21), closed=True)
    for i in (0, 2):
        sheet_face(sheet_rect(sx + i, sx + i + 1, sy, sy + 0.21), 4)

    mesh = bpy.data.meshes.new("plan_sheet")
    mesh.from_pydata(verts, [], faces)
    for m in materials:
        mesh.materials.append(m)
    for poly, layer in zip(mesh.polygons, indices):
        poly.material_index = layer
    ground = bpy.data.objects.new("plan_sheet", mesh)
    ROOT.objects.link(ground)
else:
    # the dollhouse stands on an invisible floor that only catches its shadow
    gp = P(13.2, 16.3)
    bpy.ops.mesh.primitive_plane_add(size=80, location=(gp.x, gp.y, -0.42))
    ground = bpy.context.active_object
    ground.name = "shadow_catcher"
    ground.is_shadow_catcher = True
STAGE[0] = "light"
print(f"built in {time.time() - t0:.1f} s, {len(bpy.data.objects)} objects")

# ---------------------------------------------------------------- light: sky HDRI, low south-west sun
world = bpy.data.worlds.new("sky")
scene.world = world
world.use_nodes = True
WN, WL = world.node_tree.nodes, world.node_tree.links
bg = WN["Background"]
env = WN.new("ShaderNodeTexEnvironment")
env.image = bpy.data.images.load(ASSETS["kloofendal_48d_partly_cloudy_puresky"])
wtc = WN.new("ShaderNodeTexCoord")
wmp = WN.new("ShaderNodeMapping")
wmp.inputs["Rotation"].default_value = (0, 0, math.radians(110))
# no vector input: the sky is looked up by ray direction alone, so it cannot shift with the camera
# the sky HDRI has no ground: below the horizon the flat would hang in blue. Land instead, pale with haze at the
# horizon and darker towards the foot of the building.
wdir = WN.new("ShaderNodeSeparateXYZ")
WL.new(wtc.outputs["Generated"], wdir.inputs[0])
down = WN.new("ShaderNodeMapRange")  # 0 at the horizon, 1 from 25 degrees below it
for i_, v_ in ((1, 0.0), (2, -0.42), (3, 0.0), (4, 1.0)):
    down.inputs[i_].default_value = v_
WL.new(wdir.outputs["Z"], down.inputs[0])
land = WN.new("ShaderNodeMixRGB")
land.inputs[1].default_value = (0.62, 0.68, 0.74, 1)
land.inputs[2].default_value = (0.13, 0.15, 0.13, 1)
root_ = WN.new("ShaderNodeMath")
root_.operation = "SQRT"
WL.new(down.outputs[0], root_.inputs[0])
WL.new(root_.outputs[0], land.inputs[0])
below = WN.new("ShaderNodeMapRange")  # the sky gives way to the land over one degree
for i_, v_ in ((1, 0.01), (2, -0.01), (3, 0.0), (4, 1.0)):
    below.inputs[i_].default_value = v_
WL.new(wdir.outputs["Z"], below.inputs[0])
sky_land = WN.new("ShaderNodeMixRGB")
WL.new(below.outputs[0], sky_land.inputs[0])
WL.new(env.outputs["Color"], sky_land.inputs[1])
WL.new(land.outputs[0], sky_land.inputs[2])
WL.new(sky_land.outputs[0], bg.inputs["Color"])
bg.inputs["Strength"].default_value = 0.7
studio = WN.new("ShaderNodeBackground")
studio.inputs["Color"].default_value = (0.84, 0.83, 0.81, 1)
lp = WN.new("ShaderNodeLightPath")
cam_mix = WN.new("ShaderNodeMixShader")
WL.new(bg.outputs[0], cam_mix.inputs[1])
WL.new(studio.outputs[0], cam_mix.inputs[2])
WL.new(cam_mix.outputs[0], WN["World Output"].inputs["Surface"])


def backdrop(studio_bg):
    """The dollhouse floats on a plain warm grey; from inside, the windows look out at the sky."""
    for lk in list(cam_mix.inputs[0].links):
        WL.remove(lk)
    if studio_bg:  # the camera and the glass reflections both see the backdrop
        mx_ = WN.new("ShaderNodeMath")
        mx_.operation = "MAXIMUM"
        WL.new(lp.outputs["Is Camera Ray"], mx_.inputs[0])
        WL.new(lp.outputs["Is Glossy Ray"], mx_.inputs[1])
        WL.new(mx_.outputs[0], cam_mix.inputs[0])
    else:
        cam_mix.inputs[0].default_value = 0.0

sun = bpy.data.lights.new("sun", "SUN")
sun.energy = 3.6
sun.angle = math.radians(1.2)
sun.color = (1.0, 0.9, 0.78)
so = link(bpy.data.objects.new("sun", sun))


def aim_sun(az_deg, el_deg):
    az, el = math.radians(az_deg), math.radians(el_deg)
    to_sun = Vector((math.cos(el) * math.cos(az), math.cos(el) * math.sin(az), math.sin(el)))
    so.rotation_euler = (-to_sun).to_track_quat("-Z", "Y").to_euler()


# ---------------------------------------------------------------- cameras and shots
def camera(name, loc, target, lens, shift_y=0.0):
    cd = bpy.data.cameras.new(name)
    cd.lens = lens
    cd.sensor_width = 36
    cd.shift_y = shift_y
    cd.clip_start = 0.05
    cd.clip_end = 200
    o = link(bpy.data.objects.new(name, cd))
    o.location = loc
    o.rotation_euler = (Vector(target) - Vector(loc)).to_track_quat("-Z", "Y").to_euler()
    lookkit.focus(o, target, OPTS)  # --fstop: focus where the camera looks
    return o


def dollhouse():
    tgt = Vector((0.7, 0.9, 0.0))
    az_, el_, dist = math.radians(252), math.radians(55), 33.0
    loc = tgt + dist * Vector((math.cos(el_) * math.cos(az_), math.cos(el_) * math.sin(az_), math.sin(el_)))
    INTERIOR.hide_render = True
    OUTSIDE.hide_render = True  # the model stands on a studio backdrop, not in its town
    backdrop(True)
    scene.render.film_transparent = True
    ground.hide_render = False
    scene.view_settings.exposure = 0.0
    sun.energy = 4.6
    aim_sun(228, 47)
    bg.inputs["Strength"].default_value = 0.55
    return camera("cam_dollhouse", loc, tgt, 46)


INSIDE = dict(exposure=0.6, sun=12.0, sky=0.6, az=238.0, el=19.0)  # the light of every inside shot and of the film's walk; photo.py sets its own
INSIDE_OPTS = dict(exposure="exposure", sun="sun", sky="sky", az="sun_az", el="sun_el")
if "sun_at" in OPTS:
    # The site's own sun: --sun_at "lat,lon,2026-12-21T14:00+09:00" with --north, the degrees clockwise from the plan's +y to
    # true north (from the site plan's north arrow). It sets the inside shots' azimuth and elevation (tools/sun.py); an
    # explicit --sun_az or --sun_el still wins. A presale film puts `sun.py at ... --basis` in its facts for the claim.
    import datetime as _dt
    import sun as sunpos  # noqa: E402
    if "north" not in OPTS:
        sys.exit("--sun_at needs --north: the angle from the plan's +y to true north, clockwise, read off the site plan")
    _lat, _lon, _when = str(OPTS["sun_at"]).split(",", 2)
    _az, _el = sunpos.scene_angles(float(_lat), float(_lon), _dt.datetime.fromisoformat(_when), float(OPTS["north"]))
    if _el <= 0:
        sys.exit(f"--sun_at: the sun is {_el:.1f} deg below the horizon then")
    OPTS.setdefault("sun_az", _az)
    OPTS.setdefault("sun_el", _el)
    print(f"SUN {OPTS['sun_at']} north {OPTS['north']}: --sun_az {float(OPTS['sun_az']):.1f} --sun_el {float(OPTS['sun_el']):.1f}")


def inside(key):
    return float(OPTS.get(INSIDE_OPTS[key], INSIDE[key]))


def interior(p0, p1, lens, shift_y=0.0, eye=1.32):
    a, b = P(*p0), P(*p1)
    INTERIOR.hide_render = False
    OUTSIDE.hide_render = False
    backdrop(False)
    scene.render.film_transparent = False
    ground.hide_render = True
    scene.view_settings.exposure = inside("exposure")
    sun.energy = inside("sun")
    aim_sun(inside("az"), inside("el"))
    bg.inputs["Strength"].default_value = inside("sky")
    cam = camera("cam_interior", (a.x, a.y, eye), (b.x, b.y, eye), lens, shift_y=shift_y)
    cam.data.clip_end = 1600  # the town outside the windows runs out to 1.5 km
    return cam


def living():
    return interior((10.12, 19.72), (7.45, 15.1), 19, -0.04)


def living_b():
    return interior((10.62, 15.02), (7.0, 19.9), 18, -0.03)

def bedroom():
    return interior((11.4, 19.5), (13.6, 17.9), 20, -0.03)


SHOT = {"dollhouse": dollhouse, "living": living, "living_b": living_b, "bedroom": bedroom}
# Detail modules: each adds one kind of thing a real flat has (add) and can measure that it sits right (check).
# They also register close, face-on views of what they add (outside_*, fixture_*, hardware_*).
sys.path.insert(0, HERE)
import fixtures  # noqa: E402  door casings and handles, switches, sockets, ceiling cassettes, detectors
import hardware  # noqa: E402  oven, extractor, fridge doors, wardrobe handles, kettle
import outside  # noqa: E402  the town seen through the windows: collection OUTSIDE
checks = {}
for mod in (outside, fixtures, hardware):
    mod.add(globals())
    if CHECK:
        checks[mod.__name__] = mod.check(globals())
        print(f"CHECK {mod.__name__}: {checks[mod.__name__]}")
if not PLAIN:  # the flat staged and lit for a photograph
    import photo  # noqa: E402

    photo.add(globals())
    SHOT.update(photo.shots(globals()))
    if CHECK:
        checks["photo"] = photo.check(globals())
        print(f"CHECK photo: {checks['photo']}")
if "check-json" in OPTS:
    from frameqc import listed_issues, write_issues

    findings = [finding for name, messages in checks.items() for finding in listed_issues(name, messages)]
    write_issues(OPTS["check-json"], "apartment.build", findings)
if any(checks.values()):
    sys.exit(1)
if OPTS.get("blend"):
    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(OUT, "apartment.blend"))
for s in ([] if FILM or CHECK else SHOTS):
    cam = SHOT[s]()
    scene.camera = cam
    for o in scene.objects:  # outside_* look out through the window: the curtains are drawn back for them
        if o.name.startswith(("stage_voile", "stage_drape")):
            o.hide_render = s.startswith("outside_")
    scene.render.filepath = os.path.join(OUT, f"render_{s}.png")
    t1 = time.time()
    bpy.ops.render.render(write_still=True)
    print(f"rendered {s} in {time.time() - t1:.1f} s -> {scene.render.filepath}")
