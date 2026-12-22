"""The street of a route guide film, built in Blender from route.json (tools/route.py): carriageways cut into the
sidewalk with kerbs, buildings from route.json's merged footprints (VWorld GIS건물통합정보 with floor counts, OSM
where VWorld has none) with Korean street fronts on the walls facing the walk (tools/facade.py), the Korean street kit at the checkpoints the agent
filled in, street trees from the park library, a walking camera at eye height, a red chevron ribbon on the path, turn
arrows as 3D geometry, a top-down map opener in which the route draws itself, and for the upright short a metro opener
(out of a subway car, then up the start's exit). No text anywhere: distances, times and names are drawn by
tools/overlay.py from the two files this script writes beside the frames' folder.

    blender -b --factory-startup --python-exit-code 1 -P tools/route_scene.py -- --route job/route.json --out D:/out \\
        [--shot walk|opener|metro] [--res 480x270 | 1080x1920] [--samples 6] [--step 3] [--fps 24] [--cpu] [--threads 4]
        [--frames N | --frames-json frames.json --scene s03] [--opener-frames N | --opener-scene s01]
        [--stills cp00,cp07,s240] [--views views.json] [--pick 55,2026] [--check] [--dry] [--blend D:/out/route.blend]
    blender -b --factory-startup --python-exit-code 1 -P tools/route_scene.py -- --selftest

Frames go to {out}/{shot}/f_%04d.png (frame n of the shot, 1-based; with --step k, frame n shows the film's frame
1 + (n-1) k; with --pick, frame n shows the n-th picked film frame). Under tools/longrender.py (BLUEPRINT_RENDER_WORK set)
it renders only the frames the job asks for; by hand it skips frames already on disk. --dry builds the whole scene and
the camera track against the current inputs and exits before the first frame (longrender's preflight runs exactly this).
Before rendering, and in --dry, it writes one row per output frame into {out}/overlay_<shot>.json (left_m, left_min at
route.counter_pace, next_turn {direction 왼쪽|오른쪽, in_m} or null, the route's claims) and {out}/anchors_<shot>.json
(overlay.Recorder: where every checkpoint, the exit, the station, the gate and a school land on screen, and whether
something hides them; the guide ribbon and arrows never hide them). `overlay.py compose` draws them into another
folder. An upright --res (taller than wide) is a short: lens x0.72 (references/apartment-complex.md), the walk looks
9 m ahead and 9 degrees down so the red path and the next corner stay in frame; the 2D line reports how often they do. --stills renders one frame per named checkpoint, at
the camera's place when it passes it and facing the checkpoint's heading, into {out}/stills/<id>.png for the
side-by-side comparison with the street-view screenshot (`route.py compare`); an entry "s<metres>" is a view at that
distance along the walk, looking ahead (to look at street fronts between checkpoints).

--check measures the built scene and fails (exit 1) on any of:
  * the camera inside a building footprint (below its height) or inside the bounding box of a kit, gate, signal or
    tree object, on any frame;
  * the camera nearer than 0.5 m (horizontally) to anything standing between 0.15 m and 2.0 m: poles, shelters, the
    exit's canopy posts and stair void, gate pillars, tree trunks;
  * the walk line on a carriageway outside a crossing;
  * a checkpoint without a `kit` (a kit name or "none"), or with a kit that placed nothing;
  * any text object.
It prints one `CHECK route_scene {...}` JSON line. The walk line steps round kit footprints first (route.avoid, 0.6 m);
a footprint it cannot clear within 2.5 m is reported, not hidden.

Kit pieces are appended from ~/.blueprint/kit/korean_street.blend (`--kit`), whole collections, so the scene gets the
checked models as they are; only tactile rows at crossings call korean_street.tactile_field, and the scene goes on
without them (reported) when that module cannot be imported. Trees come from ~/.blueprint/park-library (`--park`), else
none (no coded trees). Flat ground unless --terrain: then the route's ground file (`route.py terrain`, NGII 1:5000
contours) drapes the slab, carriageways, markings, crossings, hoarding and barriers vertex by vertex (cut every 4 m
first), lifts kit, trees, cars and furniture to the ground under them, stands every building on a concrete plinth from
its lowest footprint corner up to its floor (the mean sidewalk 1 m in front of the wall facing the walk, so the doors
meet it; the uphill back sinks; --check fails on a doorstep over 0.3 m anywhere along a front within
30 m of the walk), keeps the gate level on its lowest corner, rings the slab
with ground out to the context buildings, and walks the camera at eye height over the ground's +-4 m average
(references/route-guide.md, "Terrain").
"""
import json
import math
import os
import re
import sys
import time

import bpy
import bmesh
from mathutils import Matrix, Vector

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import route as R  # noqa: E402
import facade  # noqa: E402
import streetscape  # noqa: E402
import terrain  # noqa: E402

KIT = os.path.join(os.path.expanduser("~"), ".blueprint", "kit", "korean_street.blend")
PARK = os.path.join(os.path.expanduser("~"), ".blueprint", "park-library", "manifest.json")
KIT_COLLECTIONS = {"subway_exit_stairs": "Subway exit | stairs",
                   "subway_exit_escalator": "Subway exit | stairs and escalator",
                   "bus_shelter": "Bus shelter | roadside", "smart_shelter": "Bus shelter | enclosed smart",
                   "bollards": "Bollard | stainless"}
ROAD_Z = -0.15           # carriageway below the sidewalk: a 15 cm kerb
EYE = 1.6
CLEAR = 0.5              # the check's clearance; the walk is planned at 0.6
CROSSWALK_W, BAR_W, BAR_PITCH = 4.0, 0.5, 1.0   # defaults: check them against the street view
TREE_PITCH, TREE_H = 9.0, 7.0
METRO_CAR = os.path.join(os.path.expanduser("~"), ".blueprint", "sketchfab", "korean_subway_interior",
                         "korean_subway_interior.blend")
METRO_CREDIT = "Subway by Monokuma_ (CC BY 4.0, Sketchfab), retouched (~/.blueprint/sketchfab/LICENCE.md)"
WALK_LENS = 24.0
SHORT_LENS = 0.72        # references/apartment-complex.md "Upright framing": the lens of an upright (short) frame
SHORT_LOOKAHEAD, SHORT_PITCH = 9.0, -9.0   # upright: turn toward a corner earlier, look down onto the red path
METRO_SPLIT = 0.4        # share of the metro opener spent stepping out of the car; the rest climbs the exit
EXPOSURE = 0.0           # stops; set from the road views' median luminance (route.py compare prints both)
DARK_LUMA, DARK_SHARE = 0.03, 0.005   # a --views still fails on a near-black patch (<3% luminance) over 0.5% of it
DRAPE_PITCH = 4.0        # --terrain: draped meshes are cut on a 4 m grid first, so long faces follow the ground
STEP_MAX = 0.3           # --terrain: --check fails when a building's floor and the sidewalk at its entrance differ more


def portrait(o):
    w, h = (int(v) for v in o.res.lower().split("x"))
    return h > w


# ------------------------------------------------------------------------------------------------ small helpers
def args():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    import argparse
    ap = argparse.ArgumentParser(prog="route_scene.py")
    ap.add_argument("--route")
    ap.add_argument("--out")
    ap.add_argument("--shot", default="walk", choices=["walk", "opener", "metro"])
    ap.add_argument("--pick", help="comma-separated film frames to render (numbered 1..n in that order), with their "
                                   "overlay and anchors rows: a few frames to check the 2D layer, not a film")
    ap.add_argument("--metro-car", default=METRO_CAR, help="the subway car interior for --shot metro")
    ap.add_argument("--res", default="480x270")
    ap.add_argument("--samples", type=int, default=6)
    ap.add_argument("--step", type=int, default=1)
    ap.add_argument("--fps", type=int, default=24)
    ap.add_argument("--frames", type=int)
    ap.add_argument("--frames-json")
    ap.add_argument("--scene")
    ap.add_argument("--spans", default="all", choices=["all", "checkpoints"],
                    help="walk the whole route, or only round the checkpoints with cuts between (route.walk_spans)")
    ap.add_argument("--opener-frames", type=int)
    ap.add_argument("--opener-scene")
    ap.add_argument("--stills")
    ap.add_argument("--expect-frames", type=int,
                    help="the frame count a render job gives this stage ({count} in a longrender command): refuse otherwise")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--cpu", action="store_true")
    ap.add_argument("--threads", type=int, default=0)
    ap.add_argument("--kit", default=KIT)
    ap.add_argument("--park", default=PARK)
    ap.add_argument("--blend")
    ap.add_argument("--views", help="JSON list of {id, x, y, z, heading_deg, lens_mm}: stills from those places and "
                                    "compass headings (a road view's position and pan), into {out}/stills/<id>.png")
    ap.add_argument("--exposure", type=float, default=EXPOSURE,
                    help="view exposure in stops (calibrated on the test route's road views, references/route-guide.md)")
    ap.add_argument("--signs", help="job sign table (signs.json): real shop sign lettering, tagged shop_sign")
    ap.add_argument("--terrain", action="store_true",
                    help="ground heights from route.json's terrain file (route.py terrain); flat without it")
    ap.add_argument("--wind", help="<m/s>[,<deg>]: the street trees move (tools/wind.py); deg is where it blows to, "
                                   "counter-clockwise from east; still without it")
    ap.add_argument("--placeholder-gate", action="store_true", help="the old two pillars instead of the 문주")
    ap.add_argument("--no-street", action="store_true", help="no markings, lamps, poles, signals, cars or hoarding")
    ap.add_argument("--massing-only", action="store_true", help="plain blocks, no street fronts (tools/facade.py)")
    ap.add_argument("--selftest", action="store_true")
    return ap.parse_args(argv)


def blds(route):
    """The buildings route.py merged (VWorld GIS건물통합정보 first, OSM where VWorld has none); older route.json
    files have only the OSM list."""
    return route.get("buildings") or route["osm"]["buildings"]


def collection(name):
    col = bpy.data.collections.get(name)
    if col is None:
        col = bpy.data.collections.new(name)
        bpy.context.scene.collection.children.link(col)
    return col


def link(obj, col):
    col.objects.link(obj)
    return obj


def mat(name, rgb, rough=0.6, emission=0.0, metal=0.0, tex=None):
    m = bpy.data.materials.get(name)
    if m:
        return m
    m = bpy.data.materials.new(name)
    m.diffuse_color = (*rgb, 1)
    if m.node_tree is None:
        m.use_nodes = True
    nodes, links = m.node_tree.nodes, m.node_tree.links
    nodes.clear()
    bsdf = nodes.new("ShaderNodeBsdfPrincipled")
    out = nodes.new("ShaderNodeOutputMaterial")
    links.new(bsdf.outputs[0], out.inputs["Surface"])
    bsdf.inputs["Base Color"].default_value = (*rgb, 1)
    bsdf.inputs["Roughness"].default_value = rough
    bsdf.inputs["Metallic"].default_value = metal
    if emission:
        bsdf.inputs["Emission Color"].default_value = (*rgb, 1)
        bsdf.inputs["Emission Strength"].default_value = emission
    if tex == "brick":  # running-bond concrete pavers 20 x 10 cm in object space
        coords = nodes.new("ShaderNodeTexCoord")
        brick = nodes.new("ShaderNodeTexBrick")
        links.new(coords.outputs["Object"], brick.inputs["Vector"])
        brick.inputs["Scale"].default_value = 1.0
        brick.inputs["Mortar Size"].default_value = 0.004
        brick.inputs["Brick Width"].default_value = 0.2
        brick.inputs["Row Height"].default_value = 0.1
        brick.inputs["Color1"].default_value = (*rgb, 1)
        brick.inputs["Color2"].default_value = (*(c * 0.86 for c in rgb), 1)
        brick.inputs["Mortar"].default_value = (*(c * 0.6 for c in rgb), 1)
        links.new(brick.outputs["Color"], bsdf.inputs["Base Color"])
    elif tex == "noise":  # asphalt, concrete: a mottled value, never one flat colour
        coords = nodes.new("ShaderNodeTexCoord")
        noise = nodes.new("ShaderNodeTexNoise")
        links.new(coords.outputs["Object"], noise.inputs["Vector"])
        noise.inputs["Scale"].default_value = 1.7
        ramp = nodes.new("ShaderNodeValToRGB")
        ramp.color_ramp.elements[0].color = (*(c * 0.8 for c in rgb), 1)
        ramp.color_ramp.elements[1].color = (*(min(1, c * 1.15) for c in rgb), 1)
        links.new(noise.outputs["Fac"], ramp.inputs["Fac"])
        links.new(ramp.outputs["Color"], bsdf.inputs["Base Color"])
    elif tex == "random":  # buildings: each a slightly different render-safe off-white
        info = nodes.new("ShaderNodeObjectInfo")
        ramp = nodes.new("ShaderNodeValToRGB")
        ramp.color_ramp.elements[0].color = (*(c * 0.82 for c in rgb), 1)
        ramp.color_ramp.elements[1].color = (*(min(1, c * 1.08) for c in rgb), 1)
        links.new(info.outputs["Random"], ramp.inputs["Fac"])
        links.new(ramp.outputs["Color"], bsdf.inputs["Base Color"])
    return m


PH_ASSETS = os.path.join(os.path.expanduser("~"), ".blueprint", "polyhaven", "assets.json")


def pbr(name, key, size_m, tint=(1.0, 1.0, 1.0), rough_add=0.0, normal=0.6, fallback=(0.4, 0.4, 0.4)):
    """A Poly Haven texture set (diffuse, normal, roughness; CC0, ~/.blueprint/polyhaven/assets.json) on world XY
    (route meshes keep their origin at 0), one tile per `size_m` metres, the colour multiplied by `tint`. Without the
    files: the plain colour `fallback` (and a warning through the caller's report)."""
    m = bpy.data.materials.get(name)
    if m:
        return m
    try:
        with open(PH_ASSETS, encoding="utf-8") as fh:
            files = json.load(fh)[key]
        if not all(os.path.exists(files[k]) for k in ("diff", "nor", "rough")):
            raise FileNotFoundError(key)
    except (OSError, KeyError, ValueError):
        return mat(name, fallback, 0.8, tex="noise")
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nodes, links = m.node_tree.nodes, m.node_tree.links
    nodes.clear()
    bsdf = nodes.new("ShaderNodeBsdfPrincipled")
    out = nodes.new("ShaderNodeOutputMaterial")
    links.new(bsdf.outputs[0], out.inputs["Surface"])
    coords = nodes.new("ShaderNodeTexCoord")
    mapping = nodes.new("ShaderNodeMapping")
    mapping.inputs["Scale"].default_value = (1 / size_m, 1 / size_m, 1 / size_m)
    links.new(coords.outputs["Object"], mapping.inputs["Vector"])

    def img(path, colour):
        t = nodes.new("ShaderNodeTexImage")
        t.image = bpy.data.images.load(path, check_existing=True)
        t.image.colorspace_settings.name = "sRGB" if colour else "Non-Color"
        links.new(mapping.outputs["Vector"], t.inputs["Vector"])
        return t

    diff, rough, nor = img(files["diff"], True), img(files["rough"], False), img(files["nor"], False)
    mul = nodes.new("ShaderNodeMix")   # colour sockets: A=6, B=7, Result=2 (by name the float ones come first)
    mul.data_type, mul.blend_type = "RGBA", "MULTIPLY"
    mul.inputs[0].default_value = 1.0
    links.new(diff.outputs["Color"], mul.inputs[6])
    mul.inputs[7].default_value = (*tint, 1)
    links.new(mul.outputs[2], bsdf.inputs["Base Color"])
    add = nodes.new("ShaderNodeMath")
    add.operation, add.use_clamp = "ADD", True
    add.inputs[1].default_value = rough_add
    links.new(rough.outputs["Color"], add.inputs[0])
    links.new(add.outputs[0], bsdf.inputs["Roughness"])
    nm = nodes.new("ShaderNodeNormalMap")
    nm.inputs["Strength"].default_value = normal
    links.new(nor.outputs["Color"], nm.inputs["Color"])
    links.new(nm.outputs["Normal"], bsdf.inputs["Normal"])
    m.diffuse_color = (*fallback, 1)
    return m


def facade_material():
    """One material for every building without a street front, and for the context blocks: a window grid on all
    vertical walls (wall-aligned coordinates from the normal, so any wall direction works), the wall colour from the
    object's colour, and per object, packed where Object Info reads them in every renderer (custom properties through
    Attribute nodes came back 0 in Cycles): pass_index bit 1 = face-brick villa, bit 2 = tower (vertical colour bands,
    a darker crown over the top 6 m, a stone base under 4 m), bits 4-8 = which TOWER_BANDS colour; the colour's alpha
    = height / 200 m; bit 64 = shops on the ground floor. Storeys from the object's own floor: towers 2.9 m with a
    light slab edge, balcony glazing rows, frames and rails; other blocks 3.2 m with framed windows; a shop storey of
    glazed bays under a coloured sign band (no lettering). Nothing glazed above the roof line (parapets, plant).
    Roofs grey."""
    name = "Route | building facade"
    m = bpy.data.materials.get(name)
    if m:
        return m
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree
    N, L = nt.nodes, nt.links
    N.clear()
    bsdf = N.new("ShaderNodeBsdfPrincipled")
    out = N.new("ShaderNodeOutputMaterial")
    L.new(bsdf.outputs[0], out.inputs["Surface"])
    geo = N.new("ShaderNodeNewGeometry")
    info = N.new("ShaderNodeObjectInfo")

    def node(kind, op=None, a=None, b=None, **kw):
        n = N.new(kind)
        if op:
            n.operation = op
        for k, v in kw.items():
            setattr(n, k, v)
        for i, src in enumerate((a, b)):
            if src is None:
                continue
            if isinstance(src, (int, float)):
                n.inputs[i].default_value = src
            else:
                L.new(src, n.inputs[i])
        return n

    idx = info.outputs["Object Index"]
    is_brick = node("ShaderNodeMath", "MODULO", idx, 2.0)
    half = node("ShaderNodeMath", "FLOOR", node("ShaderNodeMath", "DIVIDE", idx, 2.0).outputs[0])
    is_tower = node("ShaderNodeMath", "MODULO", half.outputs[0], 2.0)
    band_i = node("ShaderNodeMath", "MODULO", node("ShaderNodeMath", "FLOOR", node(
        "ShaderNodeMath", "DIVIDE", idx, 4.0).outputs[0]).outputs[0], 16.0)   # bits 4-32; 64 is the shop bit
    band_pos = node("ShaderNodeMath", "DIVIDE", node("ShaderNodeMath", "ADD", band_i.outputs[0], 0.5).outputs[0],
                    float(len(TOWER_BANDS)))
    band_ramp = N.new("ShaderNodeValToRGB")
    band_ramp.color_ramp.interpolation = "CONSTANT"
    els = band_ramp.color_ramp.elements
    while len(els) < len(TOWER_BANDS):
        els.new(0.5)
    for k, rgb in enumerate(TOWER_BANDS):
        els[k].position = k / len(TOWER_BANDS)
        els[k].color = (*rgb, 1)
    L.new(band_pos.outputs[0], band_ramp.inputs["Fac"])
    height = node("ShaderNodeMath", "MULTIPLY", info.outputs["Alpha"], 200.0)

    def mix(fac, a, b, blend="MIX"):
        """A colour Mix node (its colour sockets are A=6, B=7, Result=2: by name the float ones come first)."""
        n = N.new("ShaderNodeMix")
        n.data_type, n.blend_type = "RGBA", blend
        for idx, src in ((0, fac), (6, a), (7, b)):
            if isinstance(src, (int, float)):
                n.inputs[idx].default_value = src
            elif isinstance(src, tuple):
                n.inputs[idx].default_value = (*src[:3], 1)
            else:
                L.new(src, n.inputs[idx])
        return n.outputs[2]

    def rng(x, lo, hi):
        """1 where lo < x < hi."""
        a = node("ShaderNodeMath", "GREATER_THAN", x, lo)
        b = node("ShaderNodeMath", "LESS_THAN", x, hi)
        return node("ShaderNodeMath", "MULTIPLY", a.outputs[0], b.outputs[0]).outputs[0]

    def mul(*xs):
        out = xs[0]
        for x in xs[1:]:
            out = node("ShaderNodeMath", "MULTIPLY", out, x).outputs[0]
        return out

    def inv(x):
        return node("ShaderNodeMath", "SUBTRACT", 1.0, x).outputs[0]

    def wrap(x, period):
        n = node("ShaderNodeMath", "WRAP", x)
        n.inputs[1].default_value, n.inputs[2].default_value = period, 0.0
        return n.outputs[0]

    # object coordinates: the meshes are built in world metres at origin 0, so these are world x, y and the height
    # above the building's own floor, also after --terrain lifts it
    tc = N.new("ShaderNodeTexCoord")
    pos = tc.outputs["Object"]
    tangent = node("ShaderNodeVectorMath", "CROSS_PRODUCT", geo.outputs["Normal"])
    tangent.inputs[1].default_value = (0, 0, 1)
    tn = node("ShaderNodeVectorMath", "NORMALIZE", tangent.outputs[0])
    u = node("ShaderNodeVectorMath", "DOT_PRODUCT", pos, tn.outputs[0]).outputs["Value"]
    sep = node("ShaderNodeSeparateXYZ", None, pos)
    z = sep.outputs[2]
    nsep = node("ShaderNodeSeparateXYZ", None, geo.outputs["Normal"])
    uv = N.new("ShaderNodeCombineXYZ")
    L.new(u, uv.inputs[0])
    L.new(z, uv.inputs[1])
    wall_only = node("ShaderNodeMath", "LESS_THAN", nsep.outputs[2], 0.5).outputs[0]
    below_top = node("ShaderNodeMath", "LESS_THAN", z, height.outputs[0]).outputs[0]   # parapets, plant: no glass
    is_shop = node("ShaderNodeMath", "MODULO", node("ShaderNodeMath", "FLOOR", node(
        "ShaderNodeMath", "DIVIDE", idx, 64.0).outputs[0]).outputs[0], 2.0).outputs[0]
    tower = is_tower.outputs[0]
    low = inv(tower)
    # wall colour: the object's colour, face brick (courses 7 cm) for villas
    brick = N.new("ShaderNodeTexBrick")
    L.new(uv.outputs[0], brick.inputs["Vector"])
    brick.inputs["Scale"].default_value = 1.0
    brick.inputs["Brick Width"].default_value = 0.21
    brick.inputs["Row Height"].default_value = 0.07
    brick.inputs["Mortar Size"].default_value = 0.008
    brick.inputs["Color1"].default_value = (1.0, 1.0, 1.0, 1)
    brick.inputs["Color2"].default_value = (0.85, 0.82, 0.8, 1)
    brick.inputs["Mortar"].default_value = (1.35, 1.35, 1.35, 1)
    toned = mix(1.0, info.outputs["Color"], brick.outputs["Color"], "MULTIPLY")
    walls = mix(is_brick.outputs[0], info.outputs["Color"], toned)
    # towers: vertical colour bands 4 m of every 14 m along the wall
    band_on = mul(node("ShaderNodeMath", "LESS_THAN", wrap(u, 14.0), 4.0).outputs[0], tower)
    banded = mix(band_on, walls, band_ramp.outputs["Color"])
    # storeys: towers 2.9 m from the floor; other blocks 3.2 m, above a 4.2 m shop storey when they have shops
    z0 = node("ShaderNodeMath", "MULTIPLY", is_shop, SHOP_STOREY).outputs[0]
    zu = node("ShaderNodeMath", "SUBTRACT", z, z0).outputs[0]
    storey = node("ShaderNodeMath", "SUBTRACT", 3.2, node("ShaderNodeMath", "MULTIPLY", tower, 0.3).outputs[0]).outputs[0]
    v = node("ShaderNodeMath", "WRAP", zu)
    L.new(storey, v.inputs[1])
    v.inputs[2].default_value = 0.0
    v = v.outputs[0]
    upper = node("ShaderNodeMath", "GREATER_THAN", zu, 0.0).outputs[0]
    # floor slab edges: a lighter band 0.25 m at every floor line
    slab = mul(node("ShaderNodeMath", "LESS_THAN", v, 0.25).outputs[0], upper)
    slabbed = mix(slab, banded, (0.86, 0.86, 0.84))
    # towers: balcony glazing rows 1.6 m tall over a 0.7 m spandrel, a 0.6 m pier every 4.2 m, a mullion at 2.4 m
    tu = wrap(u, 4.2)
    t_glass = mul(rng(v, 0.95, 2.55), rng(tu, 0.6, 4.2), tower)
    t_frame = mul(t_glass, rng(tu, 2.36, 2.44))
    t_rail = mul(rng(v, 1.42, 1.48), rng(tu, 0.6, 4.2), tower)   # the balcony rail across the glass
    # other blocks: 1.6 x 1.5 m windows every 2.6 m, 6 cm frames
    lu = wrap(u, 2.6)
    l_win = mul(rng(v, 1.0, 2.5), rng(lu, 0.5, 2.1), low)
    l_glass = mul(rng(v, 1.06, 2.44), rng(lu, 0.56, 2.04), low)
    l_frame = node("ShaderNodeMath", "SUBTRACT", l_win, l_glass).outputs[0]
    # shop storey: 3.6 m glazed bays (dark aluminium frames) under a 1 m sign band, one colour per bay; no lettering
    # here (real lettering is a signs.json text object, from a 2025 road view only)
    su = wrap(u, 3.6)
    shop_zone = mul(is_shop, low, inv(upper))
    s_glass = mul(shop_zone, rng(z, 0.15, 2.85), rng(su, 0.15, 3.45))
    s_frame = mul(shop_zone, rng(z, 0.0, 3.0), inv(s_glass))
    s_sign = mul(shop_zone, rng(z, 3.05, 4.0), rng(su, 0.1, 3.5))
    bay = node("ShaderNodeMath", "FLOOR", node("ShaderNodeMath", "DIVIDE", u, 3.6).outputs[0]).outputs[0]
    hue = N.new("ShaderNodeTexWhiteNoise")
    hue.noise_dimensions = "1D"
    L.new(bay, hue.inputs["W"])
    hsv = N.new("ShaderNodeCombineColor")
    hsv.mode = "HSV"
    L.new(hue.outputs["Value"], hsv.inputs[0])
    hsv.inputs[1].default_value, hsv.inputs[2].default_value = 0.55, 0.6
    pale = N.new("ShaderNodeTexWhiteNoise")   # about a third of the boards are white
    pale.noise_dimensions = "1D"
    L.new(node("ShaderNodeMath", "ADD", bay, 17.3).outputs[0], pale.inputs["W"])
    board = mix(node("ShaderNodeMath", "GREATER_THAN", pale.outputs["Value"], 0.66).outputs[0], hsv.outputs[0],
                (0.86, 0.86, 0.84))
    signed = mix(s_sign, slabbed, board)
    # the storey above the shops: a sign board between each pair of windows, as on Korean 근린생활시설
    s2 = mul(is_shop, low, rng(zu, 0.0, 3.2), rng(v, 0.3, 0.95), rng(lu, 0.25, 2.35))
    hue2 = N.new("ShaderNodeTexWhiteNoise")
    hue2.noise_dimensions = "1D"
    L.new(node("ShaderNodeMath", "ADD", node("ShaderNodeMath", "FLOOR", node(
        "ShaderNodeMath", "DIVIDE", u, 2.6).outputs[0]).outputs[0], 53.0).outputs[0], hue2.inputs["W"])
    hsv2 = N.new("ShaderNodeCombineColor")
    hsv2.mode = "HSV"
    L.new(hue2.outputs["Value"], hsv2.inputs[0])
    hsv2.inputs[1].default_value, hsv2.inputs[2].default_value = 0.45, 0.62
    signed = mix(s2, signed, hsv2.outputs[0])
    # towers: a darker crown over the top 6 m and a stone base under 4 m
    crown_on = mul(node("ShaderNodeMath", "GREATER_THAN", z, node("ShaderNodeMath", "SUBTRACT", height.outputs[0],
                                                                    6.0).outputs[0]).outputs[0], tower, below_top)
    base_on = mul(node("ShaderNodeMath", "LESS_THAN", z, 4.0).outputs[0], tower)
    crowned = mix(crown_on, signed, (0.20, 0.21, 0.22))
    based = mix(base_on, crowned, (0.26, 0.25, 0.24))
    # grime: a low-frequency darkening
    noise = N.new("ShaderNodeTexNoise")
    L.new(pos, noise.inputs["Vector"])
    noise.inputs["Scale"].default_value = 0.35
    grime = node("ShaderNodeMapRange", None, noise.outputs["Fac"])
    grime.inputs[1].default_value, grime.inputs[2].default_value = 0.3, 0.7
    grime.inputs[3].default_value, grime.inputs[4].default_value = 0.8, 1.0
    gcol = N.new("ShaderNodeCombineColor")
    for k in range(3):
        L.new(grime.outputs[0], gcol.inputs[k])
    dirty = mix(1.0, based, gcol.outputs[0], "MULTIPLY")
    # frames, then glass: walls only, below the roof line, not the tower base or crown
    keep = mul(wall_only, below_top, inv(base_on), inv(crown_on))
    framed = mix(mul(node("ShaderNodeMath", "ADD", t_frame, l_frame).outputs[0], keep), dirty, (0.62, 0.63, 0.64))
    framed = mix(mul(s_frame, keep), framed, (0.12, 0.12, 0.13))
    glass_raw = node("ShaderNodeMath", "ADD", node("ShaderNodeMath", "ADD", node(
        "ShaderNodeMath", "SUBTRACT", t_glass, t_frame).outputs[0], l_glass).outputs[0], s_glass).outputs[0]
    glass = mul(node("ShaderNodeMath", "MINIMUM", glass_raw, 1.0).outputs[0], keep)
    glassy = mix(glass, framed, GLASS)
    shop_glass = mul(s_glass, keep)
    glassy = mix(shop_glass, glassy, SHOP_GLASS)   # a lit shop interior behind, not the sky
    railed = mix(mul(t_rail, keep), glassy, (0.55, 0.57, 0.58))
    roof = node("ShaderNodeMath", "GREATER_THAN", nsep.outputs[2], 0.5)
    final = mix(roof.outputs[0], railed, (0.30, 0.30, 0.29))
    L.new(final, bsdf.inputs["Base Color"])
    rough = node("ShaderNodeMapRange", None, glass)
    rough.inputs[3].default_value, rough.inputs[4].default_value = 0.85, 0.06
    rough = node("ShaderNodeMath", "ADD", rough.outputs[0], node("ShaderNodeMath", "MULTIPLY", shop_glass, 0.3).outputs[0])
    L.new(rough.outputs[0], bsdf.inputs["Roughness"])
    m.diffuse_color = (0.6, 0.6, 0.6, 1)
    return m


GLASS = (0.13, 0.16, 0.19)   # tinted glass; at roughness 0.06 the sky's reflection lifts it
SHOP_GLASS = (0.17, 0.16, 0.14)   # shop windows: the warm interior shows, rougher so the sky does not
SHOP_STOREY = 4.2


# wall colours read off the 2025 road views: towers white-grey with terracotta, orange or slate bands and a dark crown;
# villas yellow-brown or red face brick, or peach render; low commercial blocks grey-beige render
TOWER_WALLS = [(0.80, 0.80, 0.78), (0.77, 0.78, 0.79), (0.82, 0.79, 0.74)]
TOWER_BANDS = [(0.55, 0.30, 0.22), (0.72, 0.42, 0.20), (0.40, 0.44, 0.50), (0.60, 0.50, 0.42)]
VILLA_WALLS = [((0.60, 0.44, 0.27), 1), ((0.46, 0.22, 0.16), 1), ((0.78, 0.57, 0.45), 0), ((0.66, 0.52, 0.36), 1)]
LOW_WALLS = [(0.62, 0.60, 0.56), (0.55, 0.54, 0.52), (0.66, 0.62, 0.55)]


def facade_look(obj, b):
    """Colour and custom properties facade_material() reads, seeded by the building id."""
    import random
    rng = random.Random(str(b.get("id")))
    floors = b.get("floors") or round(b["height_m"] / 3.0)
    kind = b.get("kind", "other")
    index = 0
    if kind in ("apartment", "apartments") and floors >= 10:
        rgb = rng.choice(TOWER_WALLS)
        index = 2 + 4 * rng.randrange(len(TOWER_BANDS))
    elif kind in ("house", "apartment", "apartments") and floors <= 6:
        rgb, brick = rng.choice(VILLA_WALLS)
        index = 1 if brick else 0
    else:
        rgb = rng.choice(LOW_WALLS)
        if floors <= 8 and (kind == "shop" or (kind in ("other", "office") and floors >= 2)):
            index += 64   # shops: glazed bays and sign boards on the ground floor
    obj.pass_index = index
    obj.color = (*rgb, min(1.0, float(b["height_m"]) / 200.0))


def side_walls(obj, b, edges, material):
    """The walls of a street-front building that carry no street front (sides, back) take the massing facade material
    (windows, shop storey, sign boards) as a second material, so they are not blank painted walls from the walk."""
    me = obj.data
    me.materials.append(material)
    k = len(me.materials) - 1
    mw = obj.matrix_world
    n = 0
    for poly in me.polygons:
        if abs(poly.normal.z) > 0.5:
            continue
        c = mw @ poly.center
        if not any(R.seg_point((c.x, c.y), tuple(e["a"]), tuple(e["b"]))[0] < 0.05 for e in edges):
            poly.material_index = k
            n += 1
    facade_look(obj, b)
    return n


def roof_parts(b):
    """Vertices and faces of a building's roof furniture: a 0.2 m parapet along every edge (1.0 m high, towers 1.2 m)
    and, on roofs over 60 m2, a stair and lift house in the middle along the longest edge (towers 3 m, others 2.4 m
    with two outdoor units beside it)."""
    ring = [tuple(p) for p in b["outline"]]
    if len(ring) > 3 and ring[0] == ring[-1]:
        ring = ring[:-1]
    area = sum(a[0] * q[1] - q[0] * a[1] for a, q in zip(ring, ring[1:] + ring[:1])) / 2
    h = float(b["height_m"])
    tower = b.get("kind") in ("apartment", "apartments") and (b.get("floors") or 0) >= 10
    verts, faces = [], []

    def box(cx, cy, z0, z1, ux, uy, hl, hw):
        nx, ny = -uy, ux
        pts = [(cx + ux * s * hl + nx * t * hw, cy + uy * s * hl + ny * t * hw) for s, t in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
        v, f = prism(pts, z0, z1)
        base = len(verts)
        verts.extend(v)
        faces.extend([base + i for i in face] for face in f)

    longest = (0.0, 1.0, 0.0)
    for a, q in zip(ring, ring[1:] + ring[:1]):
        ln = math.dist(a, q)
        if ln < 0.5:
            continue
        ux, uy = (q[0] - a[0]) / ln, (q[1] - a[1]) / ln
        if ln > longest[0]:
            longest = (ln, ux, uy)
        nx, ny = (-uy, ux) if area > 0 else (uy, -ux)   # inward
        box((a[0] + q[0]) / 2 + nx * 0.1, (a[1] + q[1]) / 2 + ny * 0.1, h, h + (1.2 if tower else 1.0), ux, uy, ln / 2, 0.1)
    if abs(area) > 60:
        _, ux, uy = longest
        cx, cy = R.centroid(ring)
        wu = max(p[0] * ux + p[1] * uy for p in ring) - min(p[0] * ux + p[1] * uy for p in ring)
        wn = max(-p[0] * uy + p[1] * ux for p in ring) - min(-p[0] * uy + p[1] * ux for p in ring)
        hl, hw = min(3.0, 0.2 * wu), min(2.5, 0.2 * wn)
        box(cx, cy, h, h + (3.0 if tower else 2.4), ux, uy, hl, hw)
        if not tower:
            for k in (1, 2):
                box(cx + ux * (hl + 0.9 * k), cy + uy * (hl + 0.9 * k), h, h + 0.8, ux, uy, 0.4, 0.3)
    return verts, faces


def mesh_obj(name, verts, faces, material, col):
    me = bpy.data.meshes.new(name)
    me.from_pydata([tuple(v) for v in verts], [], [tuple(f) for f in faces])
    me.update()
    me.materials.append(material)
    return link(bpy.data.objects.new(name, me), col)


def prism(outline, z0, z1):
    """Vertices and faces of a closed prism over a polygon (wound counter-clockwise here)."""
    area = sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(outline, outline[1:] + outline[:1]))
    if area < 0:
        outline = outline[::-1]
    n = len(outline)
    verts = [(x, y, z0) for x, y in outline] + [(x, y, z1) for x, y in outline]
    faces = [list(range(n))[::-1], list(range(n, 2 * n))]
    faces += [(i, (i + 1) % n, n + (i + 1) % n, n + i) for i in range(n)]
    return verts, faces


def facing_wall(outline, point):
    """(a, b, outward unit normal) of the polygon edge that faces `point` and is nearest to it, or None."""
    ring = [tuple(p) for p in outline]
    area = sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(ring, ring[1:] + ring[:1]))
    best = None
    for a, b in zip(ring, ring[1:] + ring[:1]):
        ln = math.dist(a, b)
        if ln < 2.0:
            continue
        nx, ny = (b[1] - a[1]) / ln, -(b[0] - a[0]) / ln   # right of a->b: outward when the ring runs anticlockwise
        if area < 0:
            nx, ny = -nx, -ny
        mx, my = (a[0] + b[0]) / 2, (a[1] + b[1]) / 2
        if (point[0] - mx) * nx + (point[1] - my) * ny <= 0:
            continue
        d = math.dist(point, (mx, my))
        if best is None or d < best[0]:
            best = (d, a, b, (nx, ny))
    return None if best is None else best[1:]


def road_strip(line, half, z):
    """Vertices and quads of a road's top surface: left and right offsets per centreline point, one quad per segment,
    each wound to face +z."""
    left, right = R.ribbon(line, half)
    verts = [(x, y, z) for x, y in left] + [(x, y, z) for x, y in right]
    n = len(left)
    faces = []
    for i in range(n - 1):
        q = [i, i + 1, n + i + 1, n + i]
        pts = [verts[k] for k in q]
        area = sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(pts, pts[1:] + pts[:1]))
        faces.append(q if area > 0 else q[::-1])
    return verts, faces


def band_outline(line, half):
    left, right = R.ribbon(line, half)
    return left + right[::-1]


def box_at(name, centre, size, yaw, material, col):
    sx, sy, sz = (s / 2 for s in size)
    c, s = math.cos(yaw), math.sin(yaw)
    pts = [(-sx, -sy), (sx, -sy), (sx, sy), (-sx, sy)]
    outline = [(centre[0] + c * x - s * y, centre[1] + s * x + c * y) for x, y in pts]
    v, f = prism(outline, centre[2] - sz, centre[2] + sz)
    return mesh_obj(name, v, f, material, col)


# ------------------------------------------------------------------------------------------------ placements (pure data first)
def unit(v):
    ln = math.hypot(*v) or 1.0
    return (v[0] / ln, v[1] / ln)


def line_dir(line, i):
    a, b = line[max(0, i - 2)], line[min(len(line) - 1, i + 2)]
    return unit((b[0] - a[0], b[1] - a[1]))


def nearest_index(line, p):
    return min(range(len(line)), key=lambda i: R.dist(line[i], p))


def road_frame(p, roads, walker):
    """(centreline point, road unit direction, unit normal toward the walker's side, half width, road) of the nearest
    carriageway, or None."""
    near = R.road_near(p, roads, 25.0)
    if not near:
        return None
    _, _, rdir, r = near[0]
    best = min(((R.seg_point(p, a, b), a, b) for a, b in zip(r["line"], r["line"][1:])), key=lambda e: e[0][0])
    (_, t, _), a, b = best
    foot = (a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1]))
    nrm = (-rdir[1], rdir[0])
    if (walker[0] - foot[0]) * nrm[0] + (walker[1] - foot[1]) * nrm[1] < 0:
        nrm = (-nrm[0], -nrm[1])
    return foot, rdir, nrm, r["width_m"] / 2, r


def plan_placements(route):
    """Where every kit piece goes, decided before anything is built (the ground's cuts depend on it)."""
    walk, roads = route["walk"], route["osm"]["roads"]
    out = []
    for c in route["checkpoints"]:
        kit = c["observed"].get("kit")
        kits = kit if isinstance(kit, list) else ([kit] if kit else [])
        i = nearest_index(walk, (c["x"], c["y"]))
        p, d = walk[i], line_dir(walk, i)
        for k in kits:
            if k == "none":
                continue
            entry = {"cp": c["id"], "kit": k, "i": i}
            facing = c["observed"].get("facing_deg")
            if k.startswith("subway_exit"):
                if facing is not None:  # compass direction the exit's street side faces
                    f = math.radians(facing)
                    d = (math.sin(f), math.cos(f))
                # kit local -Y (its street side) along the walk; the walker starts 2.6 m in front of the opening
                entry.update(yaw=math.atan2(d[1], d[0]) + math.pi / 2,
                             loc=(p[0] - d[0] * 2.6, p[1] - d[1] * 2.6))
            elif k in ("bus_shelter", "smart_shelter", "bus_pole", "bollards"):
                fr = road_frame(p, roads, p)
                if fr is None:
                    entry["skip"] = "no carriageway within 25 m"
                else:
                    foot, rdir, nrm, hw, _ = fr
                    edge = (foot[0] + nrm[0] * hw, foot[1] + nrm[1] * hw)
                    xaxis = (nrm[1], -nrm[0])  # so that local +Y points away from the road
                    entry.update(yaw=math.atan2(xaxis[1], xaxis[0]),
                                 loc=(edge[0] + nrm[0] * 2.0, edge[1] + nrm[1] * 2.0) if "shelter" in k else
                                 (edge[0] + nrm[0] * 0.5, edge[1] + nrm[1] * 0.5))
            elif k in ("crosswalk", "crosswalk_signals"):
                cross = min(route["crossings"], key=lambda x: R.dist((x["x"], x["y"]), (c["x"], c["y"])), default=None)
                if cross is None or R.dist((cross["x"], cross["y"]), (c["x"], c["y"])) > 15:
                    entry["skip"] = "no crossing within 15 m"
                else:
                    entry["crossing"] = cross
            elif k == "gate":
                end = walk[-1]
                d = line_dir(walk, len(walk) - 1)
                if facing is not None:  # compass direction of the way in through the gate, from the street view
                    f = math.radians(facing)
                    d = (math.sin(f), math.cos(f))
                entry.update(loc=(end[0] + d[0] * 0.8, end[1] + d[1] * 0.8), dir=d)
            out.append(entry)
        for it in c["observed"].get("furniture") or []:   # a shelter read off a road view, where it stands
            if it.get("kind") != "bus_shelter":
                continue
            entry = {"cp": c["id"], "kit": it.get("kit", "smart_shelter"), "i": nearest_index(walk, (it["x"], it["y"]))}
            at = streetscape.place_shelter(it, roads)
            if at is None:
                entry["skip"] = "no carriageway within 40 m"
            else:
                entry.update(loc=at[0], yaw=at[1])
            out.append(entry)
    return out


def crosswalk_geometry(route, cross, walk):
    """Per road of a crossing: centre where the walk line meets its centreline, road direction, half width."""
    roads = {r["id"]: r for r in route["osm"]["roads"]}
    out = []
    for info in cross.get("roads", [{"id": cross["road_id"]}]):
        r = roads.get(info["id"])
        if r is None:
            continue
        hit = None
        for a, b in zip(walk, walk[1:]):
            for q1, q2 in zip(r["line"], r["line"][1:]):
                t = R._intersect(a, b, q1, q2)
                if t is not None:
                    hit = ((a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1])), unit((q2[0] - q1[0], q2[1] - q1[1])))
                    break
            if hit:
                break
        if hit is None:
            # the walk line was moved onto the sidewalk and passes the road's end: take the foot of the crossing
            # point on the centreline
            (d, t, _), a, b = min(((R.seg_point((cross["x"], cross["y"]), a, b), a, b)
                                   for a, b in zip(r["line"], r["line"][1:])), key=lambda e: e[0][0])
            hit = ((a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1])), unit((b[0] - a[0], b[1] - a[1])))
        out.append({"centre": hit[0], "dir": hit[1], "hw": r["width_m"] / 2, "road": r["id"]})
    return out


# ------------------------------------------------------------------------------------------------ building the scene
class Scene:
    def __init__(self, route, opts):
        self.route, self.opts = route, opts
        self.report = {"warnings": []}
        self.obstacles = []        # (name, outline polygon, side to pass on or None) the walk must clear, 0.15-2.0 m
        self.solids = []           # objects the camera must never be inside
        self.placed = {}           # checkpoint id -> number of objects placed
        self.kit_objects = {}      # checkpoint id -> the placed mesh objects (what a still must show)
        self.cutters = []          # outlines cut out of the sidewalk slab down to the carriageway or deeper
        self.ground_h = None       # --terrain: terrain.Ground (metres above the walk's start); flat when None
        self.floor = {}            # --terrain: ground key ("b:<id>", "gate") -> how far its objects were lifted
        self.steps = {}            # --terrain: building id -> largest floor-minus-sidewalk along its front, 1 m out

    def H(self, x, y):
        return self.ground_h(x, y) if self.ground_h is not None else 0.0

    # -- setup
    def reset(self):
        bpy.ops.wm.read_factory_settings(use_empty=True)
        sc = bpy.context.scene
        sc.render.fps, sc.render.fps_base = self.opts.fps, 1.0
        sc.unit_settings.system = "METRIC"
        self.scene = sc
        self.col = {k: collection(f"Route | {k}") for k in ("ground", "buildings", "kit", "trees", "guide", "cameras",
                                                             "lights")}

    def render_settings(self):
        sc, o = self.scene, self.opts
        sc.render.engine = "CYCLES"
        w, h = (int(v) for v in o.res.lower().split("x"))
        sc.render.resolution_x, sc.render.resolution_y, sc.render.resolution_percentage = w, h, 100
        sc.cycles.samples = o.samples
        sc.cycles.use_denoising = True
        sc.cycles.max_bounces = 6
        sc.render.use_persistent_data = True
        sc.view_settings.view_transform = "Khronos PBR Neutral"
        sc.view_settings.exposure = getattr(o, "exposure", EXPOSURE)
        sc.render.image_settings.file_format = "PNG"
        if o.cpu:
            sc.cycles.device = "CPU"
            if o.threads:
                sc.render.threads_mode, sc.render.threads = "FIXED", o.threads
        else:
            prefs = bpy.context.preferences.addons["cycles"].preferences
            for kind in ("OPTIX", "CUDA"):
                try:
                    prefs.compute_device_type = kind
                    prefs.get_devices()
                    if any(d.type == kind for d in prefs.devices):
                        for d in prefs.devices:
                            d.use = d.type == kind
                        sc.cycles.device = "GPU"
                        break
                except TypeError:
                    continue

    def world(self):
        sc = self.scene
        w = bpy.data.worlds.new("Route sky")
        if w.node_tree is None:
            w.use_nodes = True
        nodes, links = w.node_tree.nodes, w.node_tree.links
        nodes.clear()
        coords = nodes.new("ShaderNodeTexCoord")
        sep = nodes.new("ShaderNodeSeparateXYZ")
        links.new(coords.outputs["Normal"], sep.inputs[0])   # the view direction: Z is the elevation's sine
        ramp = nodes.new("ShaderNodeValToRGB")
        ramp.color_ramp.elements[0].position = 0.0
        ramp.color_ramp.elements[0].color = (0.25, 0.24, 0.22, 1)   # land below the horizon (Z < 0 clamps here)
        ramp.color_ramp.elements[1].position = 0.6
        ramp.color_ramp.elements[1].color = (0.25, 0.43, 0.75, 1)
        haze = ramp.color_ramp.elements.new(0.03)
        haze.color = (0.66, 0.70, 0.74, 1)
        links.new(sep.outputs["Z"], ramp.inputs["Fac"])
        bg = nodes.new("ShaderNodeBackground")
        bg.inputs["Strength"].default_value = 0.9
        links.new(ramp.outputs["Color"], bg.inputs["Color"])
        try:  # a clear blue day as in the street view: the physical sky, its sun disc off (the sun lamp lights)
            sky = nodes.new("ShaderNodeTexSky")
            for kind in ("MULTIPLE_SCATTERING", "NISHITA", "SINGLE_SCATTERING"):
                try:
                    sky.sky_type = kind
                    break
                except TypeError:
                    continue
            sky.sun_disc = False
            sky.sun_elevation = math.radians(48)
            sky.sun_rotation = math.radians(215)
            links.new(sky.outputs["Color"], bg.inputs["Color"])
            bg.inputs["Strength"].default_value = 0.18
            self.report["sky"] = sky.sky_type
        except (AttributeError, RuntimeError, TypeError) as exc:
            self.report["warnings"].append(f"no physical sky ({exc}); gradient sky")
        out = nodes.new("ShaderNodeOutputWorld")
        links.new(bg.outputs[0], out.inputs["Surface"])
        sc.world = w
        sun = bpy.data.lights.new("Route sun", "SUN")
        sun.energy, sun.angle, sun.color = 3.2, math.radians(0.6), (1.0, 0.95, 0.88)
        lamp = link(bpy.data.objects.new("Route sun", sun), self.col["lights"])
        lamp.rotation_euler = (math.radians(42), 0, math.radians(35))

    # -- ground, roads and kerbs
    def bounds(self):
        pts = list(self.route["walk"])
        for b in blds(self.route):
            pts += b["outline"]
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        return min(xs) - 80, max(xs) + 80, min(ys) - 80, max(ys) + 80

    def ground(self):
        x0, x1, y0, y1 = self.bounds()
        # Poly Haven CC0 sets (~/.blueprint/polyhaven): beige-grey block paving, worn dark asphalt, concrete kerbs
        paving = pbr("Route | concrete block paving", "rectangular_paving", 2.0, tint=(0.70, 0.75, 0.82),
                     fallback=(0.42, 0.40, 0.37))
        asphalt = pbr("Route | asphalt", "asphalt_02", 3.0, tint=(0.62, 0.62, 0.64), rough_add=0.1,
                      fallback=(0.075, 0.075, 0.08))
        kerb = pbr("Route | granite kerb", "concrete_pavement", 1.8, tint=(0.8, 0.8, 0.78), fallback=(0.50, 0.50, 0.48))
        v, f = prism([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], -0.6, 0.0)
        slab = mesh_obj("Sidewalk slab", v, f, paving, self.col["ground"])
        cut_v, cut_f = [], []
        roads = [r for r in self.route["osm"]["roads"] if not r.get("tunnel")]
        for k, r in enumerate(roads):
            outline = band_outline(r["line"], r["width_m"] / 2)
            v, f = prism(outline, ROAD_Z - 0.2, 0.5)
            base = len(cut_v)
            cut_v += v
            cut_f += [[base + i for i in face] for face in f]
            # the carriageway surface, each road a hair apart so overlapping junctions never share a plane: a strip of
            # quads along the road, every one facing up. One n-gon over a band that folds on itself at a sharp bend
            # (the roundabout at cp00, the 경충대로 slip at cp05) triangulated partly upside down, and Cycles drew
            # those triangles black (no sky reaches a back face).
            z = ROAD_Z + 0.0007 * (k % 7)
            sv, sf = road_strip(r["line"], r["width_m"] / 2, z)
            mesh_obj(f"Carriageway {r['id']}", sv, sf, asphalt, self.col["ground"])
        for name, outline, z0 in self.cutters:
            v, f = prism(outline, z0, 0.5)
            base = len(cut_v)
            cut_v += v
            cut_f += [[base + i for i in face] for face in f]
        cutter = mesh_obj("Kerb cutter", cut_v, cut_f, kerb, self.col["ground"])
        cutter.hide_render = True
        cutter.hide_viewport = True
        mod = slab.modifiers.new("Carriageways", "BOOLEAN")
        mod.operation, mod.solver, mod.object = "DIFFERENCE", "EXACT", cutter
        mod.use_self, mod.use_hole_tolerant, mod.material_mode = True, True, "TRANSFER"
        before = len(slab.data.polygons)
        bpy.context.view_layer.objects.active = slab
        try:
            bpy.ops.object.modifier_apply(modifier=mod.name)
        except RuntimeError as exc:
            self.report["warnings"].append(f"kerb boolean failed ({exc}); carriageways drawn on top without kerbs")
        if len(slab.data.polygons) <= before:
            self.report["warnings"].append("kerb boolean changed nothing")
        self.slab = slab

    def buildings(self):
        """Walls facing the walk within facade.REACH get a Korean street front (tools/facade.py); the rest stay
        massing. --massing-only keeps every building a plain block."""
        concrete = facade_material()   # windows, colour bands, brick, crowns: no plain white blocks
        dressed, pieces = 0, 0
        assets = None
        walk = [tuple(p) for p in self.route["walk"]]
        for b in blds(self.route):
            tower = b.get("kind") in ("apartment", "apartments") and (b.get("floors") or 0) >= 10
            # towers keep the massing material's window grid, colour bands and crown (as the road views show them);
            # street fronts are for the low buildings along the walk
            p = None if getattr(self.opts, "massing_only", False) or tower else facade.plan(b, walk)
            # a station has no street-front edges but its own builder (until 2026-12-06 it fell through to massing
            # here, so the round-3 station hall was never in the scene)
            if p is None or (not p["edges"] and not p.get("station")):
                v, f = prism([tuple(q) for q in b["outline"]], -0.3, b["height_m"])
                obj = mesh_obj(f"Building {b['id']}", v, f, concrete, self.col["buildings"])
                facade_look(obj, b)
                obj["ground_key"] = f"b:{b['id']}"
                self.roof(b, obj)
            else:
                if assets is None:
                    assets = facade.Assets(bpy, self.col["buildings"], self.report)
                before = set(bpy.data.objects)
                objs = facade.build(bpy, b, p, self.col["buildings"], assets, self.report)
                for o in set(bpy.data.objects) - before:   # the whole street front moves with its building
                    o["ground_key"] = f"b:{b['id']}"
                obj = objs[0]
                if p["edges"] and not p.get("station"):
                    side_walls(obj, b, p["edges"], concrete)
                dressed += 1
                pieces += len(p["boxes"]) + len(p["instances"])
            obj["height_m"] = b["height_m"]
            obj["height_from"] = b["height_from"]
            obj["source"] = b.get("source", "osm")
        self.report["buildings"] = {"total": len(blds(self.route)), "dressed": dressed, "facade_pieces": pieces,
                                    "assets": assets.used if assets else {},
                                    "sources": R.building_sources(self.route)}
        # the skyline beyond the corridor: route.json "context" (route.py context, VWorld ~300 m), massing only
        ctx = self.route.get("context", {}).get("buildings", [])
        for b in ctx:
            v, f = prism([tuple(q) for q in b["outline"]], -0.3, b["height_m"])
            obj = mesh_obj(f"Context {b['id']}", v, f, concrete, self.col["buildings"])
            facade_look(obj, b)
            obj["ground_key"] = f"b:{b['id']}"
            self.roof(b, obj)
        self.report["buildings"]["context"] = len(ctx)

    def roof(self, b, like):
        """Parapet and roof plant (roof_parts) in the building's own material and colour, lifted with it."""
        v, f = roof_parts(b)
        if f:
            r = mesh_obj(f"Roof {b['id']}", v, f, like.data.materials[0], self.col["buildings"])
            r.pass_index, r.color = like.pass_index, like.color
            r["ground_key"] = f"b:{b['id']}"

    # -- kit
    def append_kit(self, name):
        path = self.opts.kit
        if not os.path.exists(path):
            raise FileNotFoundError(f"kit file missing: {path} (build it with tools/korean_street.py)")
        with bpy.data.libraries.load(path, link=False) as (src, dst):
            if name not in src.collections:
                raise KeyError(f"{name!r} not in {path}")
            dst.collections = [name]
        col = dst.collections[0]
        self.col["kit"].children.link(col)
        roots = [o for o in col.all_objects if o.parent is None and o.type == "EMPTY"]
        assert len(roots) == 1, (name, [o.name for o in roots])
        return roots[0], col

    def kit(self, placements):
        tactile_mod = None
        for e in placements:
            if e.get("skip"):
                self.report["warnings"].append(f"{e['cp']} {e['kit']}: {e['skip']}")
                self.placed.setdefault(e["cp"], 0)
                continue
            k = e["kit"]
            before = set(bpy.data.objects)
            if k in KIT_COLLECTIONS:
                root, col = self.append_kit(KIT_COLLECTIONS[k])
                root.location = (*e["loc"], 0.0)
                root.rotation_euler = (0, 0, e["yaw"])
                if self.opts.fps != 24 and root.get("escalator_fps"):
                    try:
                        import korean_street
                        korean_street.retime(root, self.opts.fps)
                    except Exception as exc:  # noqa: BLE001
                        self.report["warnings"].append(f"escalator not retimed: {exc}")
                self.placed[e["cp"]] = self.placed.get(e["cp"], 0) + len(col.all_objects)
                e["root"] = root
            elif k in ("crosswalk", "crosswalk_signals"):
                n = self.crosswalk(e, signals=k == "crosswalk_signals" or bool(e["crossing"].get("signals")))
                self.placed[e["cp"]] = self.placed.get(e["cp"], 0) + n
            elif k == "gate":
                self.placed[e["cp"]] = self.placed.get(e["cp"], 0) + self.gate(e)
                for o in set(bpy.data.objects) - before:   # the gate stays level: lifted as one piece
                    o["ground_key"] = "gate"
            elif k == "bus_pole":
                self.report["warnings"].append(f"{e['cp']}: bus_pole has no kit piece yet")
                self.placed.setdefault(e["cp"], 0)
            self.kit_objects.setdefault(e["cp"], []).extend(
                o for o in bpy.data.objects if o not in before and o.type == "MESH")
        bpy.context.view_layer.update()
        for e in placements:
            root = e.get("root")
            if root is None:
                continue
            if "shelter" in e["kit"]:
                # one footprint for the whole shelter and its stop pole, passed behind (away from the road)
                pts = []
                for o in root.children_recursive:
                    if o.type == "MESH":
                        corners = [o.matrix_world @ Vector(c) for c in o.bound_box]
                        if max(c.z for c in corners) >= 0.15 and min(c.z for c in corners) <= 2.0:
                            pts += [(c.x, c.y) for c in corners]
                            self.solids.append(o)
                away = root.matrix_world.to_3x3() @ Vector((0, 1, 0))
                self.obstacles.append((root.name, convex_hull(pts), (away.x, away.y)))
                continue
            for o in root.children_recursive:
                if o.type != "MESH":
                    continue
                self.register(o)
            if "opening_x_min_m" in root:  # the stair void: nobody walks over it
                m = root.matrix_world
                pts = [(root["opening_x_min_m"], root["opening_y_min_m"]), (root["opening_x_max_m"], root["opening_y_min_m"]),
                       (root["opening_x_max_m"], root["opening_y_max_m"]), (root["opening_x_min_m"], root["opening_y_max_m"])]
                self.obstacles.append((f"{root.name} stair void", [tuple((m @ Vector((x, y, 0)))[:2]) for x, y in pts],
                                       None))

    def register(self, obj, solid=True):
        """Its footprint is an obstacle when it stands between 0.15 and 2.0 m; it is solid for the inside test."""
        corners = [obj.matrix_world @ Vector(c) for c in obj.bound_box]
        zs = [c.z for c in corners]
        if max(zs) < 0.15 or min(zs) > 2.0:
            return
        if solid:
            self.solids.append(obj)
        hull = convex_hull([(c.x, c.y) for c in corners])
        if len(hull) >= 3:
            self.obstacles.append((obj.name, hull, None))

    def crosswalk(self, e, signals):
        white = mat("Route | road marking", (0.80, 0.80, 0.77), 0.55)
        pole_mat = mat("Route | signal pole", (0.32, 0.33, 0.33), 0.45, metal=0.6)
        head = mat("Route | signal head", (0.03, 0.03, 0.03), 0.5)
        lens = mat("Route | signal lens green", (0.05, 0.6, 0.35), 0.3, emission=1.2)
        n = 0
        for g in crosswalk_geometry(self.route, e["crossing"], self.route["walk"]):
            (cx, cy), d, hw = g["centre"], g["dir"], g["hw"]
            nrm = (-d[1], d[0])
            yaw = math.atan2(d[1], d[0])
            count = max(1, int((2 * hw - 0.5) // BAR_PITCH))
            first = -(count - 1) * BAR_PITCH / 2
            for i in range(count):
                o = first + i * BAR_PITCH
                box_at("Crosswalk bar", (cx + nrm[0] * o, cy + nrm[1] * o, ROAD_Z + 0.004),
                       (CROSSWALK_W, BAR_W, 0.006), yaw, white, self.col["guide"])
                n += 1
            for side in (1, -1):  # tactile warning rows behind each kerb, across the crosswalk's width
                kerb = (cx + nrm[0] * side * hw, cy + nrm[1] * side * hw)
                self.tactile_row(kerb, d, (nrm[0] * side, nrm[1] * side))
                if signals:
                    px = kerb[0] + nrm[0] * side * 0.8 + d[0] * (CROSSWALK_W / 2 + 0.6)
                    py = kerb[1] + nrm[1] * side * 0.8 + d[1] * (CROSSWALK_W / 2 + 0.6)
                    pole = box_at("Pedestrian signal pole", (px, py, 1.6), (0.12, 0.12, 3.2), yaw, pole_mat,
                                  self.col["guide"])
                    hd = box_at("Pedestrian signal head", (px, py, 2.75), (0.32, 0.25, 0.62), yaw, head, self.col["guide"])
                    box_at("Pedestrian signal lens", (px - nrm[0] * side * 0.13, py - nrm[1] * side * 0.13, 2.6),
                           (0.22, 0.02, 0.22), yaw, lens, self.col["guide"])
                    self.register(pole)
                    self.register(hd, solid=False)
                    n += 3
        return n

    def tactile_row(self, kerb, along, away):
        """A KS F 4561 dot row behind a kerb, across the crosswalk, from korean_street.tactile_field."""
        try:
            import korean_street as ks
            root = ks.root_empty(f"Crossing tactile {len(self.cutters)}")
            depth = getattr(ks, "WARNING_DEPTH", 0.6)
            setback = getattr(ks, "SETBACK", 0.3)
            width = round(CROSSWALK_W / ks.TILE) * ks.TILE
            ks.tactile_field(root, -width / 2, width / 2, setback, setback + depth, "dots", 0.0, 27)
            xaxis = along
            # local +Y away from the road
            if xaxis[0] * away[1] - xaxis[1] * away[0] < 0:
                xaxis = (-xaxis[0], -xaxis[1])
            root.location = (kerb[0], kerb[1], 0.0)
            root.rotation_euler = (0, 0, math.atan2(xaxis[1], xaxis[0]))
            for c in list(root.users_collection):
                if c.name not in [x.name for x in self.col["kit"].children]:
                    try:
                        bpy.context.scene.collection.children.unlink(c)
                        self.col["kit"].children.link(c)
                    except RuntimeError:
                        pass
            outline = []
            for x, y in ((-width / 2, setback), (width / 2, setback), (width / 2, setback + depth), (-width / 2, setback + depth)):
                outline.append((kerb[0] + xaxis[0] * x + away[0] * y, kerb[1] + xaxis[1] * x + away[1] * y))
            self.cutters.append(("tactile", outline, -0.1))
            self.report.setdefault("tactile_rows", 0)
            self.report["tactile_rows"] += 1
        except Exception as exc:  # noqa: BLE001 - another session may be editing the kit module
            self.report["warnings"].append(f"tactile row skipped: {type(exc).__name__}: {exc}")

    def gate(self, e):
        """The complex's main gate (문주), tools/streetscape.build_gate; --placeholder-gate keeps the old pillars."""
        if not getattr(self.opts, "placeholder_gate", False):
            return streetscape.build_gate(bpy, self, e, mat, sys.modules[__name__])
        stone = mat("Route | gate stone", (0.10, 0.10, 0.11), 0.55, tex="noise")
        (gx, gy), d = e["loc"], e["dir"]
        nrm = (-d[1], d[0])
        yaw = math.atan2(d[1], d[0])
        n = 0
        for side in (1, -1):
            c = (gx + nrm[0] * side * 2.6, gy + nrm[1] * side * 2.6, 2.1)
            p = box_at("Gate pillar", c, (1.0, 1.4, 4.2), yaw, stone, self.col["kit"])
            self.register(p)
            n += 1
        lintel = box_at("Gate lintel", (gx, gy, 4.6), (1.0, 6.6, 0.8), yaw, stone, self.col["kit"])
        self.solids.append(lintel)
        return n + 1

    # -- trees, guide geometry
    def trees(self):
        if not self.opts.park or not os.path.exists(self.opts.park):
            self.report["warnings"].append("no park library: no street trees (none are coded)")
            return
        with open(self.opts.park, encoding="utf-8") as fh:
            manifest = json.load(fh)
        spec = next((v for v in manifest["species"].values() if "zelkova" in v.get("lod", "")), None)
        if spec is None or not os.path.exists(spec["lod"]):
            self.report["warnings"].append("park library has no zelkova LOD: no street trees")
            return
        with bpy.data.libraries.load(spec["lod"], link=False) as (src, dst):
            dst.objects = [n for n in spec["object_names"] if n in src.objects]
        source = dst.objects[0]
        zs = [v[2] for v in source.bound_box]
        scale = TREE_H / max(1e-3, max(zs) - min(zs))
        walk, step = self.route["walk"], self.route["step_m"]
        busy = [(c["x"], c["y"]) for c in self.route["checkpoints"]]
        # road-view corrections: no rule-placed tree inside a no_trees circle (none stands there), and trees placed by hand
        bare = [((it["x"], it["y"]), float(it.get("r_m", 8.0))) for it in streetscape.observed(self.route, "no_trees")]
        roads = self.route["osm"]["roads"]
        placed = 0
        s = 6.0
        total = (len(walk) - 1) * step
        while s < total - 6:
            i = int(round(s / step))
            p, d = walk[i], line_dir(walk, i)
            fr = road_frame(p, roads, p)
            if fr and R.dist(p, fr[0]) < 15 and fr[4]["highway"] in streetscape.VILLAGE:
                s += TREE_PITCH  # the village's narrow roads have no street trees (street view s200, s300)
                continue
            nrm = fr[2] if fr and R.dist(p, fr[0]) < 15 else (d[1], -d[0])
            side = -1 if fr and R.dist(p, fr[0]) < 15 else 1   # toward the kerb, else to the walker's right
            q = (p[0] + nrm[0] * side * 1.6, p[1] + nrm[1] * side * 1.6)
            ok = all(R.dist(q, b) > 8 for b in busy) and all(R.dist(q, c) > r for c, r in bare)
            ok = ok and not any(R.point_in_polygon(q, [tuple(x) for x in b["outline"]]) for b in blds(self.route))
            ok = ok and not any(dd < r["width_m"] / 2 + 0.4 for dd, _, _, r in R.road_near(q, roads, 0.4))
            ok = ok and all(R.polygon_distance(q, poly) > 1.0 for _, poly, _ in self.obstacles)
            if ok:
                t = source.copy()
                t.location = (q[0], q[1], -min(zs) * scale)
                t.scale = (scale, scale, scale)
                t.rotation_mode = "XYZ"  # the library's models come in as quaternions, which ignore the line below
                t.rotation_euler = (0, 0, (placed * 2.39996) % (2 * math.pi))
                link(t, self.col["trees"])
                trunk = [(q[0] + 0.25 * math.cos(a), q[1] + 0.25 * math.sin(a)) for a in
                         (k * math.pi / 4 for k in range(8))]
                self.obstacles.append((f"tree trunk {placed}", trunk, None))
                placed += 1
            s += TREE_PITCH
        for k, it in enumerate(streetscape.observed(self.route, "tree")):
            sp = next((v for v in manifest["species"].values() if it.get("species", "zelkova") in v.get("lod", "")), spec)
            if sp is spec:
                src_obj = source
            else:
                with bpy.data.libraries.load(sp["lod"], link=False) as (src, dst):
                    dst.objects = [n for n in sp["object_names"] if n in src.objects]
                src_obj = dst.objects[0]
            bz = [v[2] for v in src_obj.bound_box]
            sc_ = float(it.get("h_m", TREE_H)) / max(1e-3, max(bz) - min(bz))
            t = src_obj.copy()
            t.location = (it["x"], it["y"], -min(bz) * sc_)
            t.scale = (sc_, sc_, sc_)
            t.rotation_mode = "XYZ"  # the library's models come in as quaternions, which ignore the line below
            t.rotation_euler = (0, 0, (k * 2.39996) % (2 * math.pi))
            link(t, self.col["trees"])
            self.obstacles.append((f"observed tree {k}", [(it["x"] + 0.25 * math.cos(a), it["y"] + 0.25 * math.sin(a))
                                                          for a in (j * math.pi / 4 for j in range(8))], None))
            placed += 1
        self.report["trees"] = placed
        self.report["tree_licence"] = f"{spec.get('asset_id')} ({spec.get('licence')}, {spec.get('source_url')})"

    def guide(self):
        """A red chevron ribbon on the walk line and a floating arrow at every turn: geometry only, no text."""
        red = mat("Route | guide red", (0.85, 0.05, 0.03), 0.4, emission=1.4)
        walk, step, roads = self.route["walk"], self.route["step_m"], self.route["osm"]["roads"]
        verts, faces = [], []
        s, total = 2.0, (len(walk) - 1) * step
        while s < total - 1.0:
            i = int(round(s / step))
            p, d = walk[i], line_dir(walk, i)
            on_road = any(dd < r["width_m"] / 2 for dd, _, _, r in R.road_near(p, roads, 0.0))
            z = (ROAD_Z if on_road else 0.0) + 0.012
            nrm = (-d[1], d[0])
            # a flat chevron pointing along the walk: 0.5 m wide, 0.47 m deep, arms 0.12 m thick
            pts = []
            for w, a in ((0.25, -0.23), (0.0, 0.12), (-0.25, -0.23), (-0.25, -0.35), (0.0, 0.0), (0.25, -0.35)):
                pts.append((p[0] + nrm[0] * w + d[0] * a, p[1] + nrm[1] * w + d[1] * a, z))
            base = len(verts)
            verts += pts
            faces += [(base, base + 1, base + 4, base + 5), (base + 1, base + 2, base + 3, base + 4)]
            s += 2.5
        mesh_obj("Route chevrons", verts, faces, red, self.col["guide"])
        for t in self.route["turns"]:
            i = int(round(t["s"] / step))
            d_in = line_dir(walk, max(0, i - 6))
            right = (d_in[1], -d_in[0])
            sign = 1 if t["direction"] == "right" else -1
            c = (walk[i][0] + d_in[0] * 3.0, walk[i][1] + d_in[1] * 3.0, 2.6)
            outline = [(-0.6, -0.08), (0.25, -0.08), (0.25, -0.25), (0.6, 0.0), (0.25, 0.25), (0.25, 0.08), (-0.6, 0.08)]
            v3 = [(c[0] + right[0] * sign * x, c[1] + right[1] * sign * x, c[2] + y) for x, y in outline]
            back = [(x - d_in[0] * 0.04, y - d_in[1] * 0.04, z) for x, y, z in v3]
            n = len(v3)
            faces = [list(range(n)), list(range(2 * n - 1, n - 1, -1))]
            faces += [(k, (k + 1) % n, n + (k + 1) % n, n + k) for k in range(n)]
            mesh_obj(f"Turn arrow {t['s']:.0f} m", v3 + back, faces, red, self.col["guide"])

    # -- terrain (--terrain): the scene is built flat, then moved onto the ground file's heights
    def drape(self):
        """Buildings (with their street fronts and signs) and the gate are lifted as pieces: a building to the mean
        sidewalk 1 m in front of its wall facing the walk, on a plinth down to its lowest corner; the gate to its
        lowest. Meshes built in world coordinates
        (ground, roads, markings, crossings, hoarding, barriers, poles) follow the ground vertex by vertex, cut every
        DRAPE_PITCH first where an edge is longer; everything else (kit, trees, cars) is lifted to the ground under its
        origin. Then a ring of ground out to the context buildings."""
        H = self.H
        outlines = {f"b:{b['id']}": b["outline"] for b in blds(self.route) + self.route.get("context", {}).get("buildings", [])}
        groups = {}
        for o in bpy.data.objects:
            if o.get("ground_key"):
                groups.setdefault(o["ground_key"], []).append(o)
        plinth_mat = mat("Route | plinth concrete", (0.46, 0.45, 0.42), 0.85, tex="noise")
        corridor = {str(b["id"]) for b in blds(self.route)}
        done, plinths = set(), 0
        for key, objs in groups.items():
            if key == "gate":
                pts = [(c.x, c.y) for o in objs if o.type == "MESH" for c in (o.matrix_world @ Vector(v) for v in o.bound_box)]
                dz = min(H(*q) for q in pts) if pts else 0.0
            else:
                ring = outlines.get(key)
                if ring is None:
                    continue
                ring = [tuple(q) for q in ring]
                lo = min(H(*q) for q in ring)
                fr = self.front(ring)
                if fr is None:
                    dz = max(H(*q) for q in ring)
                else:
                    # the floor at the mean sidewalk 1 m in front of the wall facing the walk, so the shop doors
                    # meet it (on the wall line itself a bank rising from the pavement would set the floor below
                    # the doorsteps); a plinth fills down to lower ground elsewhere, the uphill back sinks
                    a, b, nrm, w = fr
                    n = max(2, int(math.dist(a, b)) + 1)
                    out = [H(a[0] + (b[0] - a[0]) * k / (n - 1) + nrm[0], a[1] + (b[1] - a[1]) * k / (n - 1) + nrm[1])
                           for k in range(n)]
                    dz = sum(out) / n
                    # the worst doorstep along that front, for buildings whose front is on the walk's street (within
                    # facade.REACH, the street-front reach): further back the walk's sidewalk is not at their door
                    if key[2:] in corridor and R.polygon_distance(w, ring) <= facade.REACH:
                        self.steps[key[2:]] = round(max((dz - h for h in out), key=abs), 3)
                if dz - lo > 0.02:
                    v, f = prism(ring, lo - 0.3, dz - 0.3)
                    done.add(mesh_obj(f"Plinth {key[2:]}", v, f, plinth_mat, self.col["buildings"]))
                    plinths += 1
            self.floor[key] = dz
            ids = set(objs)
            for o in objs:
                if o.parent is None or o.parent not in ids:
                    o.location.z += dz
                done.add(o)
        draped = cut = lifted = 0
        ident = Matrix.Identity(4)
        for o in list(bpy.data.objects):
            if o in done or o.parent is not None or o.type in ("CAMERA", "LIGHT") or o.name == "Kerb cutter":
                continue
            world_built = (o.type in ("MESH", "CURVE") and o.data.users == 1 and
                           all(abs(o.matrix_world[i][j] - ident[i][j]) < 1e-9 for i in range(4) for j in range(4)))
            if world_built and o.type == "MESH":
                cut += self.drape_mesh(o)
                draped += 1
            elif world_built:
                for sp in o.data.splines:
                    for pt in list(sp.points) + list(sp.bezier_points):
                        pt.co.z += H(pt.co.x, pt.co.y)
                draped += 1
            else:
                o.location.z += H(o.location.x, o.location.y)
                lifted += 1
        faces = self.far_ground()
        self.report["terrain"] = {"z_ref_m": self.ground_h.z_ref, "draped": draped, "cut": cut, "lifted": lifted,
                                  "groups": len(groups), "plinths": plinths, "gate_lift_m": round(self.floor.get("gate", 0.0), 2),
                                  "far_ground_faces": faces}

    def front(self, ring):
        """(a, b, outward normal, nearest walk point) of the wall that faces the walk, or None."""
        walk = [tuple(p) for p in self.route["walk"][::2]]
        w = min(walk, key=lambda p: R.polygon_distance(p, ring))
        wall = facing_wall(ring, w)
        return (*wall, w) if wall else None

    def drape_mesh(self, o):
        bm = bmesh.new()
        bm.from_mesh(o.data)
        long = any((e.verts[0].co.xy - e.verts[1].co.xy).length > DRAPE_PITCH * 1.5 for e in bm.edges)
        if long:
            for axis in (0, 1):
                vals = [v.co[axis] for v in bm.verts]
                c = (math.floor(min(vals) / DRAPE_PITCH) + 1) * DRAPE_PITCH
                no = Vector((1, 0, 0)) if axis == 0 else Vector((0, 1, 0))
                while c < max(vals):
                    bmesh.ops.bisect_plane(bm, geom=bm.verts[:] + bm.edges[:] + bm.faces[:], dist=1e-4,
                                           plane_co=no * c, plane_no=no)
                    c += DRAPE_PITCH
            big = [f for f in bm.faces if len(f.verts) > 4]
            if big:
                bmesh.ops.triangulate(bm, faces=big, quad_method="BEAUTY", ngon_method="BEAUTY")
        for v in bm.verts:
            v.co.z += self.H(v.co.x, v.co.y)
        bm.to_mesh(o.data)
        bm.free()
        o.data.update()
        return int(long)

    def far_ground(self):
        """Rings of ground round the slab out to the coarse grid's edge (where the context buildings stand), every
        8 m outward and along, meeting the slab's top edge."""
        x0, x1, y0, y1 = self.bounds()
        g = self.ground_h.coarse
        reach = max(x0 - g.x0, g.x0 + (g.nx - 1) * g.step - x1, y0 - g.y0, g.y0 + (g.ny - 1) * g.step - y1)
        if reach <= 0:
            return 0
        rings = [0.0, 4.0] + [float(d) for d in range(8, int(reach), 8)] + [reach]
        nxs, nys = max(2, int((x1 - x0) / 8)), max(2, int((y1 - y0) / 8))
        n = 2 * (nxs + nys)
        verts, faces = [], []
        for k, d in enumerate(rings):
            a0, a1, b0, b1 = x0 - d, x1 + d, y0 - d, y1 + d
            pts = ([(a0 + (a1 - a0) * i / nxs, b0) for i in range(nxs)] + [(a1, b0 + (b1 - b0) * i / nys) for i in range(nys)]
                   + [(a1 - (a1 - a0) * i / nxs, b1) for i in range(nxs)] + [(a0, b1 - (b1 - b0) * i / nys) for i in range(nys)])
            verts += [(x, y, self.H(x, y)) for x, y in pts]
            if k:
                a, b = (k - 1) * n, k * n
                faces += [(a + i, b + i, b + (i + 1) % n, a + (i + 1) % n) for i in range(n)]   # anticlockwise: up
        mesh_obj("Far ground", verts, faces, mat("Route | far ground", (0.30, 0.29, 0.27), 0.9, tex="noise"),
                 self.col["ground"])
        return len(faces)

    # -- camera
    def walk_camera(self, frames):
        # step round the kit, then the track
        before = list(self.route["walk"])
        line, shifts = R.avoid(before, self.route["step_m"], [{"poly": poly, "prefer": pref}
                                                               for _, poly, pref in self.obstacles], clearance=CLEAR + 0.1)
        self.report["avoid"] = shifts
        self.walk = line
        self.spans = R.walk_spans(self.route, getattr(self.opts, "spans", "all"))
        upright = portrait(self.opts)
        extra = {"lookahead": SHORT_LOOKAHEAD, "pitch_deg": SHORT_PITCH} if upright else {}
        self.track = R.camera_track(line, self.route["step_m"], self.opts.fps, frames=frames,
                                    speed=self.route["walk_speed_m_s"], spans=self.spans, **extra)
        if self.ground_h is not None:   # eye height over the ground's +-4 m average along the line walked
            step = self.route["step_m"]
            _, sm, _ = terrain.profile(line, step, self.H)
            for t in self.track:
                u = min(max(t["s"] / step, 0.0), len(sm) - 1.0)
                i = min(int(u), len(sm) - 2)
                t["z"] += sm[i] + (sm[i + 1] - sm[i]) * (u - i)
        cam_data = bpy.data.cameras.new("Walk camera")
        cam_data.lens = WALK_LENS * (SHORT_LENS if upright else 1.0)
        cam_data.clip_start, cam_data.clip_end = 0.05, 3000
        cam = link(bpy.data.objects.new("Walk camera", cam_data), self.col["cameras"])
        for t in self.track:
            cam.location = (t["x"], t["y"], t["z"])
            cam.rotation_euler = (math.pi / 2 + t["pitch"], 0, t["yaw"])
            cam.keyframe_insert("location", frame=t["f"])
            cam.keyframe_insert("rotation_euler", frame=t["f"])
        self.camera = cam
        return cam

    def opener_camera(self, frames):
        x0, x1, y0, y1 = self.bounds()
        walk = self.route["walk"]
        xs, ys = [p[0] for p in walk], [p[1] for p in walk]
        cx, cy = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
        w, h = (int(v) for v in self.opts.res.lower().split("x"))
        span = max(max(xs) - min(xs) + 60, (max(ys) - min(ys) + 60) * w / h)
        cam_data = bpy.data.cameras.new("Map camera")
        cam_data.type, cam_data.ortho_scale, cam_data.clip_end = "ORTHO", span, 2000
        cam = link(bpy.data.objects.new("Map camera", cam_data), self.col["cameras"])
        cam.location = (cx, cy, 800)
        top = max([b["height_m"] + self.floor.get(f"b:{b['id']}", 0.0) for b in blds(self.route)] + [10]) + 4
        curve = bpy.data.curves.new("Route line", "CURVE")
        curve.dimensions = "3D"
        sp = curve.splines.new("POLY")
        sp.points.add(len(walk[::2]) - 1)
        for p, q in zip(sp.points, walk[::2]):
            p.co = (q[0], q[1], top, 1)
        curve.bevel_depth = max(1.2, span / 220)
        curve.materials.append(mat("Route | guide red", (0.85, 0.05, 0.03), 0.4, emission=1.4))
        line = link(bpy.data.objects.new("Route line", curve), self.col["guide"])
        curve.bevel_factor_end = 0.0
        curve.keyframe_insert("bevel_factor_end", frame=1)
        curve.bevel_factor_end = 1.0
        curve.keyframe_insert("bevel_factor_end", frame=max(2, int(frames * 0.8)))
        self.track = [{"f": f + 1, "s": 0.0} for f in range(frames)]
        self.camera = cam
        return cam

    def metro_camera(self, frames):
        """The upright short's opener: stepping out of a subway car onto the platform (the car from --metro-car, the
        platform built here, away from the street, closed so no daylight gets in), a cut, then the last seconds up the
        start's exit (escalator or stairs, whichever kit stands there) onto the street where the walk begins."""
        exit_e = next((e for e in getattr(self, "placements", []) if e["kit"].startswith("subway_exit") and e.get("root")),
                      None)
        if exit_e is None:
            raise ValueError("--shot metro needs a subway exit kit at the start (the first checkpoint's kit)")
        if not os.path.exists(self.opts.metro_car):
            raise FileNotFoundError(f"subway car missing: {self.opts.metro_car}")
        n1 = max(1, int(round(frames * METRO_SPLIT)))
        cam_data = bpy.data.cameras.new("Metro camera")
        cam_data.lens = WALK_LENS * (SHORT_LENS if portrait(self.opts) else 1.0)
        cam_data.clip_start, cam_data.clip_end = 0.05, 3000
        cam = link(bpy.data.objects.new("Metro camera", cam_data), self.col["cameras"])
        poses = self.metro_car_poses(n1) + self.exit_climb_poses(exit_e["root"], frames - n1)
        for f, (loc, yaw, pitch) in enumerate(poses, 1):
            cam.location = loc
            cam.rotation_euler = (math.pi / 2 + pitch, 0, yaw)
            cam.keyframe_insert("location", frame=f)
            cam.keyframe_insert("rotation_euler", frame=f)
        self.track = [{"f": f, "s": 0.0, "cut": f == n1 + 1} for f in range(1, frames + 1)]
        self.report["metro"] = {"car_frames": n1, "climb_frames": frames - n1, "exit": exit_e["kit"],
                                "credit": METRO_CREDIT}
        self.camera = cam
        return cam

    def metro_car_poses(self, n):
        """Inside the car half a metre from a door, out through it and the platform screen door, 0.6 m onto the
        platform. The car stands 400 m east of the street, its floor level with the platform (z 0)."""
        with bpy.data.libraries.load(self.opts.metro_car, link=False) as (src, dst):
            dst.collections = [src.collections[0]]
        car = dst.collections[0]
        holder = collection("Route | metro")
        holder.children.link(car)
        x0, x1, y0, y1 = self.bounds()
        off = Vector((x1 + 400.0, (y0 + y1) / 2, 0.0))
        for o in car.all_objects:
            if o.parent is None:
                o.location += off
        bpy.context.view_layer.update()
        # the doors on the car's -y side: the leaves are the 'ksub_door' meshes; open the one nearest the middle
        leaves = []
        for o in car.all_objects:
            if o.type == "MESH" and any(s.material and s.material.name.startswith("ksub_door") for s in o.material_slots):
                pts = [o.matrix_world @ Vector(c) for c in o.bound_box]
                cy = sum(p.y for p in pts) / 8 - off.y
                if cy < -1.2:
                    leaves.append((sum(p.x for p in pts) / 8 - off.x, o))
        if not leaves:
            raise ValueError("no door leaves (material ksub_door) on the car's -y side")
        xs = sorted(x for x, _ in leaves)
        mid = (xs[0] + xs[-1]) / 2
        xd = min(xs, key=lambda x: abs(x - mid))
        for x, o in leaves:
            if abs(x - xd) < 1.0:
                o.hide_render = o.hide_viewport = True   # the door slid open into its pocket
        self.metro_platform(off, xd)
        p0 = (off.x + xd, off.y - 0.95, EYE)
        p1 = (off.x + xd, off.y - 2.45, EYE)
        out = []
        for i in range(n):
            u = i / max(1, n - 1)
            u = u * u * (3 - 2 * u)
            loc = tuple(a + (b - a) * u for a, b in zip(p0, p1))
            out.append((loc, -math.pi + math.radians(18) * u, math.radians(-2)))   # looking out (-y), turning a little
        return out

    def metro_platform(self, off, xd):
        """A closed platform box beside the car: floor level with the car, platform screen doors with an opening at
        the car's door, a tiled back wall, a lit ceiling, a dark tunnel wall behind the car. No signs or text."""
        col = self.col["kit"]
        tile = mat("Route | platform floor", (0.55, 0.54, 0.52), 0.35, tex="noise")
        wall = mat("Route | platform wall", (0.80, 0.80, 0.78), 0.3)
        dark = mat("Route | tunnel", (0.05, 0.05, 0.055), 0.8)
        glass = mat("Route | screen door glass", (0.6, 0.66, 0.68), 0.05)
        steel = mat("Route | screen door frame", (0.62, 0.63, 0.64), 0.3, metal=0.8)
        light = mat("Route | platform light", (1.0, 0.97, 0.92), 0.5, emission=2.0)
        X0, X1 = off.x - 22.0, off.x + 12.0
        cx, L = (X0 + X1) / 2, X1 - X0
        y = off.y
        box_at("Platform floor", (cx, y - 5.4, -0.15), (L, 7.6, 0.3), 0.0, tile, col)
        box_at("Track bed", (cx, y + 0.6, -1.25), (L, 4.4, 0.3), 0.0, dark, col)
        box_at("Station base", (cx, y - 3.2, -1.55), (L, 12.6, 0.3), 0.0, dark, col)
        box_at("Platform back wall", (cx, y - 9.3, 1.2), (L, 0.2, 5.6), 0.0, wall, col)
        box_at("Tunnel wall", (cx, y + 2.9, 1.5), (L, 0.2, 5.6), 0.0, dark, col)
        box_at("Platform ceiling", (cx, y - 3.2, 3.85), (L, 12.6, 0.3), 0.0, wall, col)
        for x in (X0, X1):
            box_at("Platform end wall", (x, y - 3.2, 1.3), (0.2, 12.6, 5.4), 0.0, dark, col)
        for k in range(int(L // 3)):   # light strips across the platform ceiling
            box_at("Platform light", (X0 + 1.5 + 3 * k, y - 5.4, 3.68), (0.25, 6.0, 0.04), 0.0, light, col)
        # platform screen doors at y - 1.85: glass panels between posts every 2 m, an opening 1.7 m wide at the door
        psd_y, x = y - 1.85, X0
        while x < X1:
            box_at("Screen door post", (x, psd_y, 1.1), (0.12, 0.16, 2.2), 0.0, steel, col)
            a, b = x + 0.06, min(X1, x + 2.0) - 0.06
            hole = (off.x + xd - 0.85, off.x + xd + 0.85)
            for lo, hi in ((a, min(b, hole[0])), (max(a, hole[1]), b)):
                if hi - lo > 0.1:
                    box_at("Screen door glass", ((lo + hi) / 2, psd_y, 1.1), (hi - lo, 0.03, 2.0), 0.0, glass, col)
            x += 2.0
        box_at("Screen door header", (cx, psd_y, 2.4), (L, 0.3, 0.4), 0.0, steel, col)
        for k in range(4):
            box_at("Platform column", (X0 + 5 + 8 * k, y - 6.2, 1.85), (0.6, 0.6, 3.7), 0.0, wall, col)
        lamp = bpy.data.lights.new("Platform fill", "AREA")
        # about 3-4 W/m2 like the street's daylight under Khronos Neutral (9000 W and 1500 W, ~55 W/m2, burnt the
        # first check frame to white)
        lamp.shape, lamp.size, lamp.size_y, lamp.energy = "RECTANGLE", L * 0.8, 6.0, 600.0
        o = link(bpy.data.objects.new("Platform fill", lamp), self.col["lights"])
        o.location = (cx, y - 5.0, 3.6)
        lamp2 = bpy.data.lights.new("Car fill", "AREA")
        lamp2.shape, lamp2.size, lamp2.size_y, lamp2.energy = "RECTANGLE", 18.0, 1.6, 100.0
        o2 = link(bpy.data.objects.new("Car fill", lamp2), self.col["lights"])
        o2.location = (off.x - 5.0, y, 2.3)

    def exit_climb_poses(self, root, n):
        """The last n frames up the start's exit, in its own frame (local -y is the street side, the opening at
        y 0, the flight down along +y): the escalator lane when the kit has one (riding at its speed), else up the
        stairs at 0.55 m/s, then off the comb plate (y 0.1) 0.7 m onto the apron at 1.2 m/s. Floor heights are
        ray-cast on the kit and smoothed over a metre."""
        esc = "escalator_speed_m_s" in root
        lane_x = (root["opening_x_max_m"] - 0.93) if esc else -0.5   # the escalator's middle; stairs: keep right
        m = root.matrix_world
        dg = bpy.context.evaluated_depsgraph_get()
        top_y, end_y = (0.1 if esc else 0.0), -0.6
        ys = [14.0 - 0.1 * i for i in range(int(round((14.0 - end_y) / 0.1)) + 1)]
        floor, z = [], -5.76 + 1.2
        for yy in ys:
            o = m @ Vector((lane_x, yy, z))
            hit, loc, *_ = self.scene.ray_cast(dg, o, Vector((0, 0, -1)), distance=2.5)
            zl = (m.inverted() @ loc).z if hit else (floor[-1] if floor else -5.76)
            if floor:   # walking up toward the street the floor never drops: a ray through a tread joint is ignored
                zl = max(zl, floor[-1])
            floor.append(zl)
            z = zl + 1.2
        sm = [sum(floor[max(0, i - 5):i + 6]) / len(floor[max(0, i - 5):i + 6]) for i in range(len(floor))]
        pts = [(lane_x, yy, zz + EYE) for yy, zz in zip(ys, sm)]
        arc = [0.0]
        for a, b in zip(pts, pts[1:]):
            arc.append(arc[-1] + math.dist(a, b))
        comb = min(range(len(ys)), key=lambda i: abs(ys[i] - top_y))   # where the steps end
        ride_v, off_v = (float(root["escalator_speed_m_s"]) if esc else 0.55), 1.2
        t_off = (arc[-1] - arc[comb]) / off_v
        t_total = n / self.opts.fps
        ride_t = max(0.0, t_total - t_off)
        s_start = arc[comb] - ride_t * ride_v
        out = []
        for i in range(n):
            t = i / self.opts.fps
            s = s_start + ride_v * t if t < ride_t else arc[comb] + (t - ride_t) * off_v
            s = min(arc[-1], max(0.0, s))
            k = max(0, min(len(arc) - 2, next((j for j in range(len(arc) - 1) if arc[j + 1] >= s), len(arc) - 2)))
            w = (s - arc[k]) / max(1e-6, arc[k + 1] - arc[k])
            p = Vector(pts[k]).lerp(Vector(pts[k + 1]), w)
            ka = min(len(pts) - 1, k + 25)   # look 2.5 m up the way
            look = Vector(pts[ka]) - p
            wp, wl = m @ p, m.to_3x3() @ look
            yaw = -math.atan2(wl.x, wl.y)
            pitch = math.atan2(wl.z, math.hypot(wl.x, wl.y)) * 0.8
            out.append((tuple(wp), yaw, pitch))
        i0 = min(range(len(arc)), key=lambda j: abs(arc[j] - max(0.0, s_start)))
        self.report["climb"] = {"kind": "escalator" if esc else "stairs", "ride_m_s": ride_v, "ride_s": round(ride_t, 2),
                                "from_y_local": round(ys[i0], 2), "rise_m": round(sm[comb] - sm[i0], 2),
                                "floor_every_2m": [(round(ys[i], 1), round(floor[i], 2)) for i in range(0, len(ys), 20)]}
        return out

    # -- shop signs (job signs.json): real lettering re-created by hand from the latest road view
    def signs(self, path):
        """Each sign of the table as a text object (tagged shop_sign; --check allows text only there) in the job's
        open-licence font, with its backing panel when it has one: on the named building's wall that faces
        `face_to` (at `along` 0..1 of that wall, `z` up, or `z_from_top`), or on the 문주 beam (`building` "gate",
        `side` left/right as seen walking in). Types: channel (letters only, 4 cm deep), panel (letters on a box),
        vertical (one letter a line, on a box when `bg`), painted (flat letters)."""
        with open(path, encoding="utf-8") as fh:
            table = json.load(fh)
        font = bpy.data.fonts.load(table["font"], check_existing=True)
        blds_by_id = {str(b["id"]): b for b in blds(self.route) + self.route.get("context", {}).get("buildings", [])}
        gate = next((e for e in getattr(self, "placements", []) if e["kit"] == "gate"), None)
        made, skipped = [], []
        for s in table["signs"]:
            if s["building"] == "gate":
                if gate is None:
                    skipped.append((s["id"], "no gate in this route"))
                    continue
                d = gate["dir"]
                nrm = (-d[1], d[0])   # left, walking in
                k = 1 if s.get("side") == "left" else -1
                off = streetscape.GATE_HALF - 2.6
                p = (gate["loc"][0] + nrm[0] * k * off - d[0] * (streetscape.PYLON_D / 2 + 0.03),
                     gate["loc"][1] + nrm[1] * k * off - d[1] * (streetscape.PYLON_D / 2 + 0.03))
                face, z = (-d[0], -d[1]), streetscape.GATE_H - streetscape.BEAM_T / 2
            else:
                b = blds_by_id.get(str(s["building"]))
                if b is None:
                    skipped.append((s["id"], f"building {s['building']} not in the scene"))
                    continue
                wall = facing_wall(b["outline"], s["face_to"])
                if wall is None:
                    skipped.append((s["id"], "no wall faces that point"))
                    continue
                a, q, face = wall
                t = s.get("along", 0.5)
                p = (a[0] + (q[0] - a[0]) * t + face[0] * 0.06, a[1] + (q[1] - a[1]) * t + face[1] * 0.06)
                z = b["height_m"] - s["z_from_top"] if "z_from_top" in s else s.get("z", 3.0)
            before = set(bpy.data.objects)
            made.append(self.sign_object(s, font, p, z, face))
            for o in set(bpy.data.objects) - before:   # lifted with its wall (or the gate)
                o["ground_key"] = "gate" if s["building"] == "gate" else f"b:{s['building']}"
        self.report["signs"] = {"made": len(made), "skipped": skipped, "font": table.get("font_licence")}

    def sign_object(self, s, font, p, z, face):
        col = self.col["kit"]
        letter = float(s["letter_m"])
        vertical = s["type"] == "vertical"
        body = "\n".join(s["text"].replace(" ", "")) if vertical else s["text"]
        cu = bpy.data.curves.new(f"Sign {s['id']}", "FONT")
        cu.body, cu.font = body, font
        cu.size = letter / 0.78                 # Pretendard's capital and Hangul height is about 0.78 em
        cu.align_x, cu.align_y = "CENTER", ("TOP" if vertical else "CENTER")
        cu.space_line = 1.0
        cu.extrude = 0.04 if s["type"] == "channel" else 0.008
        fg = mat(f"Sign | {s['id']} letters", tuple(s["fg"]), 0.4, emission=0.6 if s.get("bg") else 0.0)
        cu.materials.append(fg)
        o = link(bpy.data.objects.new(f"Sign {s['id']}", cu), col)
        yaw = math.atan2(face[1], face[0]) + math.pi / 2   # the text's front (local +Z, -Y after the tilt) faces out
        n_lines = len(body.split("\n"))
        top = z + n_lines * letter * 1.28 if vertical else z
        o.location = (p[0] + face[0] * 0.03, p[1] + face[1] * 0.03, top)
        o.rotation_euler = (math.pi / 2, 0, yaw)
        o["shop_sign"], o["sign_text"], o["letter_m"] = True, s["text"], letter
        o["centre_local"] = (0.0, -(n_lines * letter * 1.28) / 2 if vertical else 0.0, 0.0)
        width = (letter * 1.6) if vertical else (len(s["text"]) * letter * 0.95 + letter)
        height = (n_lines * letter * 1.28 + letter * 0.5) if vertical else letter * 1.7
        if s.get("bg"):
            cz = top - height / 2 + letter * 0.25 if vertical else z
            panel = box_at(f"Sign panel {s['id']}", (p[0] - face[0] * 0.02, p[1] - face[1] * 0.02, cz),
                           (0.08, width, height), math.atan2(face[1], face[0]),
                           mat(f"Sign | {s['id']} panel", tuple(s["bg"]), 0.5), col)
            panel["shop_sign_part"] = True
            for i, rgb in enumerate(s.get("stripes", [])):   # a logo as plain colour stripes beside the name
                st = box_at(f"Sign stripe {s['id']} {i}",
                            (p[0] - face[0] * 0.0 + (-face[1]) * (width / 2 + 0.25 + 0.22 * i),
                             p[1] + face[0] * (width / 2 + 0.25 + 0.22 * i), z), (0.09, 0.16, height * 0.9),
                            math.atan2(face[1], face[0]), mat(f"Sign | stripe {i} {rgb}", tuple(rgb), 0.5), col)
                st["shop_sign_part"] = True
        return o

    # -- the 2D layer's points (tools/overlay.py): no text in 3D, only where the tags go
    def anchors(self):
        spec, route = self.route["spec"], self.route
        names = {"subway_exit": spec.get("start", {}).get("name"), "gate": spec.get("end", {}).get("name")}
        # the exit and the gate carry their names on their own anchors; their checkpoints say 출발 / 도착
        words = {"subway_exit": "출발", "gate": "도착", "crossing": "횡단보도", "underpass": "지하보도", "overpass": "육교",
                 "bus_stop": "버스 정류장"}
        out = []
        line = getattr(self, "walk", route["walk"])   # the line the camera walks (the router's line can be in a block)
        for c in route["checkpoints"]:
            wx, wy = line[min(len(line) - 1, int(round(c["s"] / route["step_m"])))]
            lab = next((words[k] for k in c["kind"] if k in words), None)
            if lab is None and "turn" in c["kind"]:
                t = min(route["turns"], key=lambda u: abs(u["s"] - c["s"]), default=None)
                lab = f"{R.TURN_KO.get(t['direction'], '')}으로" if t else None
            # 1 m up: below the street trees' crowns, which overhang the footway from about 2 m (they hid 2.4 m points)
            out.append({"id": c["id"], "label": lab or c["id"], "kind": "plain", "at": (wx, wy, 1.0 + self.H(wx, wy))})
        for e in getattr(self, "placements", []):
            root = e.get("root")
            if e["kit"].startswith("subway_exit") and root is not None:
                cx = (root["opening_x_min_m"] + root["opening_x_max_m"]) / 2
                p = root.matrix_world @ Vector((cx, 2.9, 4.0))   # above the canopy
                out.append({"id": "exit", "label": names["subway_exit"] or "출구", "kind": "place", "at": tuple(p)})
            if e["kit"] == "gate":
                beam = next((o for o in self.kit_objects.get(e["cp"], []) if o.name.startswith("Gate beam")), None)
                if beam is not None:   # box_at meshes keep their origin at 0: the offset is from the object's origin
                    tgt = Vector((e["loc"][0], e["loc"][1], streetscape.GATE_H + 1.0 + self.floor.get("gate", 0.0)))
                    out.append({"id": "gate", "label": names["gate"] or "정문", "kind": "place", "obj": beam.name,
                                "offset": tuple(tgt - beam.matrix_world.translation)})
                else:
                    out.append({"id": "gate", "label": names["gate"] or "정문", "kind": "place",
                                "at": (e["loc"][0], e["loc"][1], 5.5 + self.floor.get("gate", 0.0))})
        walk = [tuple(p) for p in route["walk"][::5]]
        for b in blds(route):
            name = str(b.get("name") or "")
            if b.get("kind") != "station" and not name.endswith("학교"):
                continue
            ring = [tuple(p) for p in b["outline"]]
            best = None
            for a, q in zip(ring, ring[1:] + ring[:1]):
                for w in walk:
                    d, t, _ = R.seg_point(w, a, q)
                    if best is None or d < best[0]:
                        best = (d, (a[0] + t * (q[0] - a[0]), a[1] + t * (q[1] - a[1])), w)
            _, p, w = best
            out_d = unit((w[0] - p[0], w[1] - p[1]))
            z = ((facade.STATION_EAVE + 1.0) if b.get("kind") == "station" else b["height_m"] + 1.0) + \
                self.floor.get(f"b:{b['id']}", 0.0)
            label = re.sub(r"역사$", "역", name) if b.get("kind") == "station" else name
            out.append({"id": "station" if b.get("kind") == "station" else f"school_{b['id']}",
                        "label": label or ("역" if b.get("kind") == "station" else "학교"), "kind": "place",
                        "at": (p[0] + out_d[0], p[1] + out_d[1], z)})
        return out

    # -- checks
    def check(self):
        bpy.context.view_layer.update()
        res = {"frames": len(self.track)}
        inside, near = [], []
        buildings = [(b["id"], [tuple(p) for p in b["outline"]], b["height_m"] + self.floor.get(f"b:{b['id']}", 0.0))
                     for b in blds(self.route)]
        inv = [(o.name, o.matrix_world.inverted(), o.bound_box) for o in self.solids]
        min_clear = (1e9, None, None)
        for t in self.track:
            if "x" not in t:
                continue
            p = (t["x"], t["y"])
            for bid, poly, h in buildings:
                if t["z"] < h and R.point_in_polygon(p, poly):
                    inside.append((t["f"], f"building {bid}"))
            v = Vector((t["x"], t["y"], t["z"]))
            for name, m, bb in inv:
                lv = m @ v
                lo = [min(c[k] for c in bb) for k in range(3)]
                hi = [max(c[k] for c in bb) for k in range(3)]
                if all(lo[k] <= lv[k] <= hi[k] for k in range(3)):
                    inside.append((t["f"], name))
            for name, poly, _ in self.obstacles:
                d = R.polygon_distance(p, poly)
                if d < min_clear[0]:
                    min_clear = (d, t["f"], name)
                if d < CLEAR:
                    near.append((t["f"], name, round(d, 2)))
        res["inside"] = len(inside)
        res["inside_first"] = inside[:5]
        res["clearance_min_m"] = round(min_clear[0], 2) if min_clear[1] else None
        res["clearance_min_at"] = [min_clear[1], min_clear[2]]
        res["too_close"] = len(near)
        res["too_close_first"] = near[:5]
        off = R.on_road(self.walk if hasattr(self, "walk") else self.route["walk"], self.route["step_m"],
                        self.route["osm"]["roads"], self.route["crossings"])
        res["on_carriageway"] = len(off)
        res["on_carriageway_first"] = off[:5]
        missing = []
        for c in self.route["checkpoints"]:
            kit = c["observed"].get("kit")
            kits = kit if isinstance(kit, list) else ([kit] if kit else [])
            if not kits:
                missing.append((c["id"], "no kit named"))
            elif any(k != "none" for k in kits) and not self.placed.get(c["id"]):
                missing.append((c["id"], "kit placed nothing"))
        res["checkpoints_missing"] = missing
        # text only on shop signs re-created from the road view (job signs.json); any other text fails
        res["text_objects"] = sum(o.type == "FONT" and not o.get("shop_sign") for o in bpy.data.objects)
        res["shop_signs"] = sum(o.type == "FONT" and bool(o.get("shop_sign")) for o in bpy.data.objects)
        res["avoid"] = self.report.get("avoid", {})
        res["warnings"] = self.report["warnings"]
        res["buildings"] = self.report.get("buildings")
        if self.ground_h is not None:   # heights along the walk, buildings on a slope, the sheets' seams
            ter = terrain.report(self.route, self.ground_h)
            eye = [t["z"] - self.H(t["x"], t["y"]) for t in self.track if "x" in t]
            ter["eye_above_ground_m"] = [round(min(eye), 2), round(max(eye), 2)] if eye else None
            steps = sorted(self.steps.items(), key=lambda kv: -abs(kv[1]))
            ter["entrance_step_m"] = {"buildings": len(steps), "largest": steps[:3],
                                      "over_0_3m": [kv for kv in steps if abs(kv[1]) > STEP_MAX]}
            res["terrain"] = {**ter, **self.report.get("terrain", {})}
        res["ok"] = (not inside and not near and not off and not missing and res["text_objects"] == 0
                     and res["avoid"].get("ok", True)
                     and res.get("terrain", {}).get("route_points_without_height", 0) == 0
                     and not res.get("terrain", {}).get("entrance_step_m", {}).get("over_0_3m"))
        return res


def convex_hull(points):
    pts = sorted(set((round(x, 4), round(y, 4)) for x, y in points))
    if len(pts) < 3:
        return pts

    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    lower, upper = [], []
    for p in pts:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], p) <= 0:
            lower.pop()
        lower.append(p)
    for p in reversed(pts):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], p) <= 0:
            upper.pop()
        upper.append(p)
    return lower[:-1] + upper[:-1]


# ------------------------------------------------------------------------------------------------ main
def frame_count(o, route):
    if o.shot in ("opener", "metro"):
        if o.opener_frames:
            return o.opener_frames
        if o.frames_json and o.opener_scene:
            with open(o.frames_json, encoding="utf-8") as fh:
                return int(json.load(fh)["scenes"][o.opener_scene])
        return 3 * o.fps if o.shot == "opener" else int(round(2.5 * o.fps))
    if o.frames:
        return o.frames
    if o.frames_json:
        with open(o.frames_json, encoding="utf-8") as fh:
            data = json.load(fh)
        if data.get("fps") and int(data["fps"]) != o.fps:
            raise ValueError(f"frames.json is at {data['fps']} fps, the scene at {o.fps}")
        return int(data["scenes"][o.scene])
    return None


def build(route, o):
    sc = Scene(route, o)
    sc.reset()
    sc.render_settings()
    sc.world()
    placements = plan_placements(route)
    sc.placements = placements
    if getattr(o, "views", None):
        with open(o.views, encoding="utf-8") as fh:
            sc.view_points = [(v["x"], v["y"]) for v in json.load(fh)]
    t0 = time.time()
    sc.kit(placements)          # also queues the tactile cuts
    for e in placements:        # the exit's stair void goes through the slab
        root = e.get("root")
        if root is not None and "opening_x_min_m" in root:
            m = root.matrix_world
            pts = [(root["opening_x_min_m"], root["opening_y_min_m"]), (root["opening_x_max_m"], root["opening_y_min_m"]),
                   (root["opening_x_max_m"], root["opening_y_max_m"]), (root["opening_x_min_m"], root["opening_y_max_m"])]
            sc.cutters.append(("stair void", [tuple((m @ Vector((x, y, 0)))[:2]) for x, y in pts], -1.0))
    for isl in streetscape.plan_islands(route):   # a hatched island is painted carriageway, not raised sidewalk
        sc.cutters.append(("hatched island", isl["outline"], ROAD_Z - 0.2))
    sc.ground()
    sc.buildings()
    if not getattr(o, "no_street", False):
        sc.report["street"] = streetscape.build(bpy, sc, facade, mat, sys.modules[__name__])
    if getattr(o, "signs", None):
        sc.signs(o.signs)
    sc.trees()
    sc.guide()
    if getattr(o, "ground", None) is not None or getattr(o, "terrain", False):
        sc.ground_h = getattr(o, "ground", None) or terrain.Ground.load(terrain_file(route, o))
        sc.drape()
    if getattr(o, "wind", None):  # after the terrain: draping lifts the trees by their origin
        import wind
        sc.report["wind"] = wind.sway(sc.col["trees"].objects, *wind.option(o.wind))
    frames = frame_count(o, route)
    cam = {"walk": sc.walk_camera, "opener": sc.opener_camera, "metro": sc.metro_camera}[o.shot](frames)
    sc.scene.camera = cam
    sc.scene.frame_start, sc.scene.frame_end = 1, len(sc.track)
    sc.report["build_s"] = round(time.time() - t0, 1)
    return sc


def terrain_file(route, o):
    if not route.get("terrain"):
        raise SystemExit("--terrain: route.json has no terrain (python tools/route.py terrain route.json --sheets ...)")
    return os.path.join(os.path.dirname(os.path.abspath(o.route)), route["terrain"]["file"])


def film_frames(sc, o):
    """The film frames the shot's output frames 1..n show: every step-th, or --pick's list."""
    total_film = len(sc.track)
    if getattr(o, "pick", None):
        fs = [int(x) for x in str(o.pick).split(",") if x.strip()]
        bad = [f for f in fs if not 1 <= f <= total_film]
        if bad:
            raise ValueError(f"--pick {bad}: the {o.shot} shot has film frames 1..{total_film}")
        return fs
    return list(range(1, total_film + 1, max(1, o.step)))


def write_2d(sc, o, fs):
    """overlay_<shot>.json (counter rows) and anchors_<shot>.json (where the tags go) next to the frames' folder, one
    row per output frame. tools/overlay.py compose draws them onto the frames in another folder."""
    import overlay
    out = os.path.abspath(o.out)
    os.makedirs(out, exist_ok=True)
    pace, pace_from = R.counter_pace(sc.route)
    ov = R.overlay(sc.track, sc.route)   # the opener's rows say the whole walk is still ahead
    rows = [dict(ov[f - 1], f=n) for n, f in enumerate(fs, 1)]
    assert len(rows) == len(fs)
    meta = {"fps": o.fps, "step": max(1, o.step), "frames": len(fs), "film_frames": len(sc.track),
            "picked": fs if getattr(o, "pick", None) else None, "pace_m_s": round(pace, 3), "pace_from": pace_from,
            "claims": sc.route.get("claims", {}), "attribution": sc.route.get("attribution", [])}
    with open(os.path.join(out, f"overlay_{o.shot}.json"), "w", encoding="utf-8") as fh:
        json.dump({**meta, "per_frame": rows}, fh, ensure_ascii=False)
    ignore = [ob.name for ob in sc.col["guide"].all_objects]
    rec = overlay.Recorder(sc.scene, sc.camera, sc.anchors(), ignore=ignore, step=max(1, o.step))
    from bpy_extras.object_utils import world_to_camera_view
    walk_s = [i * sc.route["step_m"] for i in range(len(sc.route["walk"]))]
    seen = {"path": 0, "turn": 0, "turn_frames": 0}
    t0 = time.time()
    for n, f in enumerate(fs, 1):
        sc.scene.frame_set(f)
        rec.capture(n)
        t = sc.track[f - 1]
        if o.shot == "walk" and "x" in t:   # the framing check: the path 6 m ahead, the next turn within 30 m
            line = getattr(sc, "walk", sc.route["walk"])
            p = R.at(line, walk_s, min(walk_s[-1], t["s"] + 6.0))
            v = world_to_camera_view(sc.scene, sc.camera, Vector((p[0], p[1], 0.0)))
            seen["path"] += 0 <= v.x <= 1 and 0 <= v.y <= 1 and v.z > 0
            nt = ov[f - 1]["next_turn"]
            if nt and 5 <= nt["in_m"] <= 30:
                q = R.at(line, walk_s, min(walk_s[-1], t["s"] + nt["in_m"]))
                v = world_to_camera_view(sc.scene, sc.camera, Vector((q[0], q[1], 1.0)))
                seen["turn_frames"] += 1
                seen["turn"] += 0 <= v.x <= 1 and 0 <= v.y <= 1 and v.z > 0
    path = rec.save(os.path.join(out, f"anchors_{o.shot}.json"))
    framing = None
    if o.shot == "walk":
        framing = {"path_ahead_in_frame": round(seen["path"] / max(1, len(fs)), 3),
                   "next_turn_in_frame": round(seen["turn"] / seen["turn_frames"], 3) if seen["turn_frames"] else None,
                   "turn_frames": seen["turn_frames"]}
    print("2D " + json.dumps({"overlay": os.path.join(out, f"overlay_{o.shot}.json"), "anchors": path,
                              "frames": len(fs), "anchors_ids": [a["id"] for a in rec.anchors],
                              "framing": framing, "seconds": round(time.time() - t0, 1)}, ensure_ascii=False))


def render(sc, o, fs):
    folder = os.path.join(os.path.abspath(o.out), o.shot)
    os.makedirs(folder, exist_ok=True)
    scene = sc.scene

    def set_frame(n):
        scene.frame_set(fs[n - 1])

    if os.environ.get("BLUEPRINT_RENDER_WORK"):
        import longrender
        longrender.render_frames(scene, len(fs), folder, "f_%04d.png", set_frame)
        return
    for n in range(1, len(fs) + 1):
        path = os.path.join(folder, f"f_{n:04d}.png")
        if os.path.exists(path) and os.path.getsize(path) > 0:
            continue
        set_frame(n)
        scene.render.filepath = path
        bpy.ops.render.render(write_still=True)


STILL_BACK = 9.0   # metres between the still's camera and the checkpoint it looks at


def still_pose(sc, c):
    """Where a checkpoint's still is taken: 9 m before it on the walk, looking at it (at 1.4 m); for the start, 9 m
    after it looking back, so the exit the walker comes out of is in the frame."""
    walk, step = sc.walk, sc.route["step_m"]
    s_line = [i * step for i in range(len(walk))]
    target = R.at(walk, s_line, c["s"])
    s = c["s"] + STILL_BACK if c["s"] < STILL_BACK else c["s"] - STILL_BACK
    p = R.at(walk, s_line, max(0.0, min(s_line[-1], s)))
    yaw = -math.atan2(target[0] - p[0], target[1] - p[1])
    pitch = math.atan2(1.4 - EYE, max(0.5, R.dist(p, target)))
    return (p[0], p[1], EYE + sc.H(*p)), (math.pi / 2 + pitch, 0, yaw)


def in_view(sc, objs):
    """Share of the objects' bounding-box corners inside the camera frame (0..1)."""
    from bpy_extras.object_utils import world_to_camera_view
    pts = [o.matrix_world @ Vector(c) for o in objs for c in o.bound_box]
    if not pts:
        return 0.0
    inside = 0
    for p in pts:
        v = world_to_camera_view(sc.scene, sc.camera, p)
        inside += 0 <= v.x <= 1 and 0 <= v.y <= 1 and v.z > 0
    return inside / len(pts)


def view_pose(v):
    """Camera location and rotation for a view {x, y, z, heading_deg (compass), pitch_deg}."""
    h = math.radians(v["heading_deg"])
    yaw = -h  # compass (clockwise from north) -> Blender yaw (counter-clockwise from +y for a camera looking -z)
    return (v["x"], v["y"], v.get("z", EYE)), (math.pi / 2 + math.radians(v.get("pitch_deg", 0.0)), 0, yaw)


def views(sc, o, render=True):
    with open(o.views, encoding="utf-8") as fh:
        vs = json.load(fh)
    out = os.path.join(os.path.abspath(o.out), "stills")
    os.makedirs(out, exist_ok=True)
    cam = sc.camera
    cam.animation_data_clear()
    lens = cam.data.lens
    done, dark, median, signs = [], {}, {}, {}
    for v in vs:
        cam.location, cam.rotation_euler = view_pose(v)
        cam.location.z += sc.H(v["x"], v["y"])   # a view's z is above the ground
        cam.data.lens = v.get("lens_mm", lens)
        bpy.context.view_layer.update()
        signs[v["id"]] = signs_in_view(sc)
        if render:
            path = os.path.join(out, f"{v['id']}.png")
            sc.scene.render.filepath = path
            bpy.ops.render.render(write_still=True)
            done.append(path)
            dark[v["id"]], median[v["id"]] = image_stats(path)
    cam.data.lens = lens
    bad = {k: s for k, s in dark.items() if s > DARK_SHARE}
    print("VIEWS " + json.dumps({"rendered": done, "views": [v["id"] for v in vs], "dark_patch_share": dark,
                                 "median_luma": median, "signs_expected": signs, "dark_fail": bad},
                                ensure_ascii=False))
    if bad:
        raise RuntimeError(f"near-black patches (<{DARK_LUMA:.0%} luminance) over {DARK_SHARE:.1%} of the frame in "
                           f"{sorted(bad)}: a hole or a face drawn from behind; ray-cast through those pixels")


def image_stats(path):
    """(largest near-black connected patch as a share of the frame, median luminance 0..1) of a rendered PNG."""
    import numpy as np
    img = bpy.data.images.load(path, check_existing=False)
    w, h = img.size
    px = np.empty(w * h * 4, dtype=np.float32)
    img.pixels.foreach_get(px)
    bpy.data.images.remove(img)
    px = px.reshape(h, w, 4)
    luma = 0.2126 * px[..., 0] + 0.7152 * px[..., 1] + 0.0722 * px[..., 2]   # display values, as the PNG stores them
    mask = luma < DARK_LUMA
    seen = np.zeros_like(mask)
    best = 0
    ys, xs = np.nonzero(mask)
    for y0, x0 in zip(ys, xs):
        if seen[y0, x0]:
            continue
        stack, n = [(y0, x0)], 0
        seen[y0, x0] = True
        while stack:
            y, x = stack.pop()
            n += 1
            for yy, xx in ((y + 1, x), (y - 1, x), (y, x + 1), (y, x - 1)):
                if 0 <= yy < h and 0 <= xx < w and mask[yy, xx] and not seen[yy, xx]:
                    seen[yy, xx] = True
                    stack.append((yy, xx))
        best = max(best, n)
    return round(best / (w * h), 4), round(float(np.median(luma)), 3)


def signs_in_view(sc, min_px=10):
    """Shop signs whose text is in frame, not hidden, and at least `min_px` pixels tall: what OCR should read."""
    from bpy_extras.object_utils import world_to_camera_view
    out = []
    h_px = sc.scene.render.resolution_y
    eye = sc.camera.matrix_world.translation
    dg = bpy.context.evaluated_depsgraph_get()
    for o in bpy.data.objects:
        if not o.get("shop_sign") or o.type != "FONT":
            continue
        c = o.matrix_world @ Vector(o.get("centre_local", (0, 0, 0)))
        co = world_to_camera_view(sc.scene, sc.camera, c)
        if not (0 <= co.x <= 1 and 0 <= co.y <= 1 and co.z > 0):
            continue
        top = world_to_camera_view(sc.scene, sc.camera, c + Vector((0, 0, o["letter_m"])))
        tall = abs(top.y - co.y) * h_px
        d = c - eye
        hit, loc, _n, _i, ob, _m = sc.scene.ray_cast(dg, eye, d.normalized(), distance=d.length - 0.3)
        hidden = hit and not (ob.original if hasattr(ob, "original") else ob).get("shop_sign_part")
        if tall >= min_px and not hidden:
            out.append(o["sign_text"])
    return out


def stills(sc, o, render=True):
    out = os.path.join(os.path.abspath(o.out), "stills")
    os.makedirs(out, exist_ok=True)
    cps = {c["id"]: c for c in sc.route["checkpoints"]}
    done, seen = [], {}
    cam = sc.camera
    cam.animation_data_clear()
    for cid in o.stills.split(","):
        cid = cid.strip()
        if cid in cps:
            c = cps[cid]
            cam.location, cam.rotation_euler = still_pose(sc, c)
        else:  # "s240": a view at 240 m along the walk, looking STILL_BACK metres ahead (no checkpoint, no kit)
            s = float(cid[1:])
            c = {"id": cid, "s": s + STILL_BACK}
            cam.location, cam.rotation_euler = still_pose(sc, c)
        bpy.context.view_layer.update()
        objs = sc.kit_objects.get(c["id"], [])
        seen[c["id"]] = round(in_view(sc, objs), 2) if objs else None
        if render:
            path = os.path.join(out, f"{c['id']}.png")
            sc.scene.render.filepath = path
            bpy.ops.render.render(write_still=True)
            done.append(path)
    print("STILLS " + json.dumps({"rendered": done, "kit_corners_in_frame": seen}))


def selftest():
    """Synthetic route and OSM fixture from route.py, the real kit when it is on disk (else stand-in boxes), no render:
    the clean scene passes --check; a shelter dropped on the line is stepped round; a pole that cannot be cleared and a
    text object fail it."""
    import types
    fr = R.Frame(37.3993, 127.2530)
    route_xy = [(0, 10), (0, 0.2), (150, 0.2), (150, 90)]
    ll = [fr.ll(*p) for p in route_xy]
    spec = {"name": "selftest", "start": {"lat": ll[0][0], "lon": ll[0][1], "kind": "subway_exit"},
            "end": {"lat": ll[-1][0], "lon": ll[-1][1], "kind": "gate"}, "walk_speed_m_s": 1.3}
    route = R.build(spec, ll, {"router": "manual waypoints"}, R._fixture(fr), fr)
    kits = {"subway_exit": "subway_exit_stairs", "crossing": "crosswalk_signals", "bus_stop": "bus_shelter",
            "gate": "gate"}
    for c in route["checkpoints"]:
        c["observed"].update(kit=next((kits[k] for k in c["kind"] if k in kits), "none"), looked=True)
    R.refresh_walk(route)
    o = types.SimpleNamespace(shot="walk", res="320x180", samples=1, step=1, fps=24, frames=None, frames_json=None,
                              scene=None, opener_frames=None, opener_scene=None, cpu=True, threads=2, kit=KIT, park=PARK,
                              out=None, stills=None)
    if not os.path.exists(KIT):
        raise SystemExit(f"selftest needs the kit file {KIT}")
    sc = build(route, o)
    res = sc.check()
    print("SELFTEST clean " + json.dumps(res, ensure_ascii=False, default=str))
    assert res["ok"], res
    assert res["clearance_min_m"] >= CLEAR and res["frames"] > 100
    # both fixture buildings face the walk within reach: they get street fronts, and no piece is text
    assert res["buildings"]["dressed"] == 2 and res["buildings"]["facade_pieces"] > 0, res["buildings"]
    assert any(o.name.startswith("Facade ") for o in bpy.data.objects)
    assert sc.placed["cp00"] > 100 and sc.placed["cp05"] >= 7  # the exit's parts; the gate's pylons, beam, guard house
    assert res["avoid"]["moved_m"] > 0, "the bus shelter should have pushed the walk aside"
    # a 6 m wide wall across the line cannot be stepped round within 2.5 m
    wall = box_at("Selftest wall", (100.0, 8.0, 1.0), (0.4, 9.0, 2.0), 0.0, mat("x", (1, 0, 0)), sc.col["kit"])
    bpy.context.view_layer.update()
    sc.register(wall)
    sc.walk_camera(None)
    res = sc.check()
    assert not res["ok"] and not res["avoid"]["ok"] and res["avoid"]["moved_m"] > 2.5, res
    txt = bpy.data.objects.new("Selftest text", bpy.data.curves.new("t", "FONT"))
    sc.col["guide"].objects.link(txt)
    assert sc.check()["text_objects"] == 1
    # a narration far too short for the route is refused, not stretched
    try:
        R.camera_track(sc.walk, route["step_m"], 24, frames=100)
        raise AssertionError("a 30 m/s walk was accepted")
    except ValueError:
        pass
    # --terrain: a 1.5% slope up to the north, across the street. The slab's top follows it, the buildings' floors meet
    # the sidewalk along their fronts (on a plinth where the ground falls away behind), and the camera keeps eye
    # height above the ground
    def plane(box, step):
        g = terrain.Grid.over(box, step)
        g.z = [40.0 + 0.015 * (g.y0 + (k // g.nx) * step) for k in range(g.nx * g.ny)]
        return g.to_json()
    bx = [p[0] for p in route["walk"]] + [q[0] for b in blds(route) for q in b["outline"]]
    by = [p[1] for p in route["walk"]] + [q[1] for b in blds(route) for q in b["outline"]]
    box = (min(bx) - 100, max(bx) + 100, min(by) - 100, max(by) + 100)
    o.ground = terrain.Ground({"fine": plane(box, 2.0), "coarse": plane((box[0] - 300, box[1] + 300, box[2] - 300,
                                                                          box[3] + 300), 8.0),
                               "z_ref_m": 40.0 + 0.015 * route["walk"][0][1]})
    sc = build(route, o)
    res = sc.check()
    print("SELFTEST terrain " + json.dumps(res["terrain"], default=str))
    assert res["ok"], res
    lo, hi = res["terrain"]["eye_above_ground_m"]
    assert abs(lo - EYE) < 0.15 and abs(hi - EYE) < 0.15, (lo, hi)
    assert abs(res["terrain"]["climb_m"] - 0.015 * 90) < 0.3, res["terrain"]
    slab = bpy.data.objects["Sidewalk slab"]
    top = [v.co for v in slab.data.vertices if v.co.z > sc.H(v.co.x, v.co.y) - 0.05]
    assert len(top) > 100 and max(abs(c.z - sc.H(c.x, c.y)) for c in top) < 0.01
    for b in blds(route):   # a plinth exactly where some corner lies below the floor
        hs = [sc.H(*q) for q in b["outline"]]
        assert (f"Plinth {b['id']}" in bpy.data.objects) == (sc.floor[f"b:{b['id']}"] - min(hs) > 0.02), b["id"]
    assert any(o.name.startswith("Plinth ") for o in bpy.data.objects)
    assert max(abs(s) for s in sc.steps.values()) <= STEP_MAX, sc.steps
    sc.steps["x"] = STEP_MAX + 0.1   # a doorstep over 0.3 m fails the check
    assert not sc.check()["ok"]
    print("route_scene selftest ok")


def main():
    o = args()
    if o.selftest:
        selftest()
        return
    if not o.route or not o.out:
        raise SystemExit("--route and --out are required")
    o.out = os.path.abspath(o.out)
    with open(o.route, encoding="utf-8") as fh:
        route = json.load(fh)
    sc = build(route, o)
    print(f"BUILT {o.shot}: {len(sc.track)} frames, spans {getattr(sc, 'spans', None)}, "
          f"{len(blds(route))} buildings ({sc.report.get('buildings', {}).get('dressed', 0)} with street fronts), "
          f"placed {sc.placed}, {sc.report.get('trees', 0)} trees, {sc.report.get('tactile_rows', 0)} tactile rows, "
          f"build {sc.report['build_s']} s; street {sc.report.get('street')}; sky {sc.report.get('sky')}; "
          f"terrain {sc.report.get('terrain')}; warnings: {sc.report['warnings']}")
    if sc.report.get("metro"):
        print("METRO " + json.dumps({**sc.report["metro"], "climb": sc.report.get("climb")}, ensure_ascii=False))
    fs = film_frames(sc, o)
    if o.expect_frames is not None:
        have = len(fs)
        if have != o.expect_frames:
            raise RuntimeError(f"{o.shot}: the scene has {have} frames at step {o.step}, the job says {o.expect_frames}")
    if o.blend:
        os.makedirs(os.path.dirname(os.path.abspath(o.blend)), exist_ok=True)
        bpy.ops.wm.save_as_mainfile(filepath=os.path.abspath(o.blend))
    if o.check:
        res = sc.check()
        print("CHECK route_scene " + json.dumps(res, ensure_ascii=False, default=str))
        if not res["ok"]:
            raise RuntimeError("route_scene check failed")
    if o.stills or o.views:
        if o.stills:
            stills(sc, o, render=not (o.dry or o.check))
        if o.views:
            views(sc, o, render=not (o.dry or o.check))
        return
    if o.dry or not o.check:
        write_2d(sc, o, fs)
    if o.dry or o.check:
        return
    render(sc, o, fs)


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except AttributeError:
            pass
    main()
