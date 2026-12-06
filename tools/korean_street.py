"""Procedural Seoul/Gyeonggi street furniture, in metres, for Blender.

Import the builders in Blender or run:
    blender -b -P tools/korean_street.py -- --out ~/.blueprint/kit/korean_street.blend [--check] [--escalator-preview]

Each builder returns an empty in a separate, appendable collection. Sidewalk top
is z=0. Subway users enter toward +Y; cut an opening in the host ground using
the root's opening bounds. The road is on the -Y side of a shelter or sidewalk.
Subway canopy colors are linear RGB triples. Displays contain only geometry.
Set scene FPS before building or call retime(root, fps) after Append.
Subway and shelter roots have a keyable lights property (0 = daylight/off).
Tactile blocks follow KS F 4561 and their layout the 교통약자 이동편의시설 설치·관리 매뉴얼
(국토교통부 2016.12) with the drawings of the former 도로안전시설 지침 장애인 안전시설 편;
sources and page numbers are in ~/.blueprint/kit/check/tactile_refs/rules.md. Blocks sit
flush at z=0: cut the host paving under the footprints stored on each "Tactile tile" object.
"""

import argparse
from bisect import bisect_right
from hashlib import blake2s
from math import ceil, cos, floor, hypot, isfinite, pi, sin
import os
from pathlib import Path
import random
import sys
import warnings

import bpy
from mathutils import Vector

if os.path.dirname(os.path.abspath(__file__)) not in sys.path:  # kitparts sits beside this file
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kitparts  # noqa: E402


RISER = 0.16
TREAD = 0.30
RAIL = 0.85
LOWER_RAIL = 0.65
RAIL_RADIUS = 0.0175
RAIL_EXTENSION = 0.34
MID_LANDING = 1.20
ROOF_HEIGHT = 2.78
TILE = 0.30
# KS F 4561 standard blocks (drawing of 시각장애인편의시설지원센터; heights 별표1 2.차.2)).
DOT_PITCH, DOT_BASE_D, DOT_TOP_D, DOT_H, DOT_MARGIN = 0.050, 0.035, 0.023, 0.006, 0.0075
BAR_PITCH, BAR_BASE_W, BAR_TOP_W, BAR_H, BAR_LEN, BAR_MARGIN = 0.075, 0.035, 0.025, 0.005, 0.285, 0.020
TILE_JOINT = 0.002
# Layout (도로안전시설 지침 장애인 안전시설 4.6.5, 교통약자 이동편의시설 매뉴얼 p.63·72·74·116).
SETBACK = 0.30          # dot blocks start 0.3 m in front of a stair edge, landing plate or bollard
WARNING_DEPTH = 0.30    # one dot row: the manuals' minimum (30–90 cm), what Seoul exits and stops show
GUIDE_WIDTH = 0.30      # one line block wide, leading to an entrance or boarding point
APRON_FRONT = -1.80     # street side of a subway exit apron
ESC_TREAD_WIDTH = 1.0
ESC_ENTRY_WIDTH = ESC_TREAD_WIDTH + 0.006  # between the skirt panels
ESC_APPROACH = -0.55
ESC_LANDING_END = 1.01
ESC_TOP_COMB = 0.09
ESC_BOTTOM_COMB_INSET = 0.08
ESC_FLAT_RUN = 1.23


def solid(name, rgb, roughness=0.5, metal=0, emission=0, grain=None, crevice=None):
    """crevice=(grime rgb, distance) darkens the colour toward grime where the surface is occluded within
    distance metres (dirt round stud bases and in joints)."""
    recipe = repr((1, name, tuple(rgb), roughness, metal, emission, grain) + ((crevice,) if crevice else ()))
    recipe = recipe.encode("utf-8")
    version = blake2s(recipe, digest_size=5).hexdigest()
    name = f"Street | {name[:42]} [{version}]"
    mat = bpy.data.materials.get(name)
    if mat is not None:
        return mat
    mat, shader = kitparts.material(name, (*rgb, 1))
    nodes, links = mat.node_tree.nodes, mat.node_tree.links
    shader.inputs["Base Color"].default_value = (*rgb, 1)
    shader.inputs["Roughness"].default_value = roughness
    shader.inputs["Metallic"].default_value = metal
    shader.inputs["Emission Color"].default_value = (*rgb, 1)
    shader.inputs["Emission Strength"].default_value = emission
    if grain:
        scale, contrast, relief = grain
        noise = nodes.new("ShaderNodeTexNoise")
        coords = nodes.new("ShaderNodeTexCoord")
        links.new(coords.outputs["Object"], noise.inputs["Vector"])
        noise.inputs["Scale"].default_value = scale
        noise.inputs["Detail"].default_value = 2
        ramp = nodes.new("ShaderNodeValToRGB")
        for element, multiplier, position in zip(ramp.color_ramp.elements,
                                                 (1 - contrast, 1 + contrast), (0.27, 0.73)):
            element.position = position
            element.color = (*(min(1, c * multiplier) for c in rgb), 1)
        links.new(noise.outputs["Fac"], ramp.inputs["Fac"])
        links.new(ramp.outputs[0], shader.inputs["Base Color"])
        bump = nodes.new("ShaderNodeBump")
        bump.inputs["Strength"].default_value = 0.24
        bump.inputs["Distance"].default_value = relief
        links.new(noise.outputs["Fac"], bump.inputs["Height"])
        links.new(bump.outputs[0], shader.inputs["Normal"])
    if crevice:
        grime, distance = crevice
        occlusion = nodes.new("ShaderNodeAmbientOcclusion")
        occlusion.inputs["Distance"].default_value = distance
        soiled = nodes.new("ShaderNodeMix")
        soiled.data_type = "RGBA"
        base = shader.inputs["Base Color"]
        links.new(occlusion.outputs["AO"], soiled.inputs[0])
        soiled.inputs[6].default_value = (*grime, 1)
        if base.is_linked:
            links.new(base.links[0].from_socket, soiled.inputs[7])
        else:
            soiled.inputs[7].default_value = (*rgb, 1)
        links.new(soiled.outputs[2], base)
    return mat


def glass():
    name = "Street | clear architectural glass"
    mat = bpy.data.materials.get(name)
    if mat is not None:
        return mat
    mat, glossy = kitparts.material(name, (0.73, 0.86, 0.85, 0.25), "ShaderNodeBsdfAnisotropic")
    glossy.inputs["Color"].default_value = (0.85, 0.92, 0.93, 1)
    glossy.inputs["Roughness"].default_value = 0.026
    return kitparts.thin_glass(mat, (0.95, 0.984, 0.975), glossy.outputs[0], 1.30)


def finishes():
    return {
        "steel": solid("satin stainless", (0.48, 0.50, 0.51), 0.29, 0.83),
        "dark": solid("graphite powder coat", (0.058, 0.067, 0.072), 0.36, 0.57),
        "rubber": solid("rubber and gaskets", (0.011, 0.013, 0.015), 0.74),
        "pale": solid("warm grey vitreous lining", (0.50, 0.49, 0.455), 0.43, grain=(48, 0.14, 0.001)),
        "stone": solid("flamed grey granite", (0.30, 0.294, 0.278), 0.76, grain=(164, 0.54, 0.002)),
        "riser": solid("grey stair granite", (0.236, 0.232, 0.218), 0.70, grain=(145, 0.48, 0.0015)),
        "wood": solid("oiled timber slats", (0.295, 0.138, 0.065), 0.46, grain=(38, 0.33, 0.001)),
        "light": solid("opal linear light", (1, 0.91, 0.74), 0.38, emission=3.2),
        "glass": glass(),
    }


def root_empty(name):
    collection = bpy.data.collections.new(name)
    bpy.context.scene.collection.children.link(collection)
    root = bpy.data.objects.new(name, None)
    collection.objects.link(root)
    root.empty_display_type = "PLAIN_AXES"
    root.empty_display_size = 0.35
    return root


def part(root, name, data):
    obj = bpy.data.objects.new(name, data)
    root.users_collection[0].objects.link(obj)
    obj.parent = root
    return obj


def action_curve(owner, path, index=0):
    animation = owner.animation_data_create()
    if animation.action is None:
        animation.action = bpy.data.actions.new(f"{owner.name} motion")
    return animation.action.fcurve_ensure_for_datablock(owner, path, index=index)


def set_keys(curve, values, interpolation="LINEAR"):
    points = curve.keyframe_points
    points.clear()
    points.add(len(values))
    points.foreach_set("co", [number for pair in values for number in pair])
    for point in points:
        point.interpolation = interpolation
        if interpolation == "BEZIER":
            point.handle_left_type = point.handle_right_type = "AUTO_CLAMPED"
    curve.update()


def light_driver(owner, path, root, full_output):
    kitparts.driver(owner, path, root, ("lights",), f"min(max(lights, 0), 1) * {full_output:.8g}")


def set_lights(root, value):
    """Set or key the asset's 0–1 lighting master after Append."""
    if "lights" not in root or not 0 <= value <= 1:
        raise ValueError("The asset lighting master needs a value in [0, 1]")
    root["lights"] = float(value)
    root.update_tag()
    return root


def bind_lights(root, value):
    root["lights"] = 0.0
    root.id_properties_ui("lights").update(min=0, max=1, soft_min=0, soft_max=1)
    set_lights(root, value)
    data_blocks = {obj.data for obj in root.children_recursive if obj.type in {"MESH", "CURVE", "LIGHT"}}
    local_materials = {}
    for data in data_blocks:
        if isinstance(data, bpy.types.Light):
            light_driver(data, "energy", root, data.energy)
            continue
        for i, material in enumerate(data.materials):
            tree = material.node_tree
            shader = kitparts.node(tree, "ShaderNodeBsdfPrincipled") if tree is not None else None
            emission = shader.inputs["Emission Strength"] if shader is not None else None
            if emission is None or emission.default_value <= 0:
                continue
            if material not in local_materials:
                copy = material.copy()
                strength = kitparts.node(copy.node_tree, "ShaderNodeBsdfPrincipled").inputs["Emission Strength"]
                light_driver(copy.node_tree, strength.path_from_id("default_value"), root, emission.default_value)
                local_materials[material] = copy
            data.materials[i] = local_materials[material]


def mesh(root, name, vertices, faces, material, bevel=0):
    data = bpy.data.meshes.new(name)
    data.from_pydata(vertices, [], faces)
    data.update()
    obj = part(root, name, data)
    data.materials.append(material)
    if bevel:
        modifier = obj.modifiers.new("Rounded edges", "BEVEL")
        modifier.width = bevel
        modifier.segments = 2
        modifier.harden_normals = True
    return obj


def prism(root, name, outline, height, material, bevel=0):
    count = len(outline)
    vertices = [(x, y, z + offset) for offset in (0, height) for x, y, z in outline]
    faces = [tuple(reversed(range(count))), tuple(range(count, 2 * count))]
    faces.extend((i, (i + 1) % count, (i + 1) % count + count, i + count) for i in range(count))
    return mesh(root, name, vertices, faces, material, bevel)


def box(root, name, location, size, mat, bevel=0.008):
    obj = mesh(root, name, *kitparts.box(size), mat, bevel)
    obj.location = location
    return obj


def beam(root, name, a, b, width, height, mat, bevel=0.006):
    a, b = Vector(a), Vector(b)
    delta = b - a
    obj = box(root, name, (a + b) / 2, (delta.length, width, height), mat, bevel)
    obj.rotation_euler = delta.to_track_quat("X", "Z").to_euler()
    return obj


def round_part(root, name, location, radius, height, mat, bevel=0.002, sides=24, top_radius=None):
    # Model one cast or turned part, with smooth sides and flat ends.
    radii = (radius, radius if top_radius is None else top_radius)
    verts = [(r * cos(2 * pi * i / sides), r * sin(2 * pi * i / sides), z)
             for r, z in zip(radii, (-height / 2, height / 2)) for i in range(sides)]
    faces = [tuple(reversed(range(sides))), tuple(range(sides, 2 * sides))]
    faces.extend((i, (i + 1) % sides, (i + 1) % sides + sides, i + sides) for i in range(sides))
    obj = mesh(root, name, verts, faces, mat, bevel)
    for face in list(obj.data.polygons)[2:]:
        face.use_smooth = True
    obj.location = location
    return obj


def rail(root, name, points, radius, mat):
    return part(root, name, kitparts.pipe_curve(name, points, radius, mat, 4))


def pane(root, name, vertices, mat):
    return mesh(root, name, vertices, [(0, 1, 2, 3)], mat)


def block(root, name, x, y, length, width, material, z=0, chip=None):
    dx, dy = length / 2, width / 2
    c = min(0.006, dx * 0.22, dy * 0.22)
    corners = [c] * 4
    if chip is not None:
        corners[chip] += min(0.017, dx * 0.30, dy * 0.30)
    sw, se, ne, nw = corners
    outline = [(-dx + sw, -dy), (dx - se, -dy), (dx, -dy + se), (dx, dy - ne),
               (dx - ne, dy), (-dx + nw, dy), (-dx, dy - nw), (-dx, -dy + sw)]
    obj = prism(root, name, [(px, py, -0.06) for px, py in outline], 0.06, material, 0.0015)
    obj.location = (x, y, z)
    return obj


def stadium_bar(root, name, location, length, width, height, mat, crown):
    """One flat-topped guide bar with rounded ends and 45-degree flanks, running along Y."""
    rb, rt = width / 2, width / 2 - height
    s = length / 2 - rb

    def ring(r, z):
        return [(r * cos(a), c + r * sin(a), z) for c, a0 in ((s, 0), (-s, pi))
                for a in (a0 + pi * i / 8 for i in range(9))]

    n = 18
    faces = [tuple(reversed(range(n))), tuple(range(n, 2 * n))]
    faces.extend((i, (i + 1) % n, (i + 1) % n + n, i + n) for i in range(n))
    obj = mesh(root, name, ring(rb, 0) + ring(rt, height), faces, mat, 0.0008)
    obj.data.materials.append(crown)
    obj.data.polygons[1].material_index = 1
    for face in list(obj.data.polygons)[2:]:
        face.use_smooth = True
    obj.location = location
    return obj


def tactile_tile(root, x, y, kind="dots", z=0, *, seed=27, width=TILE, cut=0):
    """Add one KS F 4561 block centred at (x, y); bars run along +Y.

    A narrower end block is site-cut: cut=-1 removes its -X side, cut=+1 its +X side.
    It keeps the full block's stud grid and drops studs or bars that would cross the cut."""
    if kind not in {"dots", "bars"}:
        raise ValueError("Tactile tile kind must be dots or bars")
    if not 0.02 <= width <= TILE + 1e-9 or (width < TILE - 1e-9) != (cut != 0) or cut not in (-1, 0, 1):
        raise ValueError("A cut block needs 0.02 m <= width < 0.30 m and cut=-1 or +1")
    rng = random.Random(f"{seed}:{x:.4f}:{y:.4f}")
    roll = rng.random()
    shade = 5 if roll < 0.11 else rng.randrange(5)
    # Linear RGB of weathered blocks, checked against daylight photos of Seoul exits and stops (refs in
    # tactile_refs/sources.md): faded but still plainly yellow on grey paving, the last one a newer
    # replacement block. Rendered block / paving ratio about 1.35 / 1.15 / 0.42 (R / G / B).
    shades = ((0.585, 0.415, 0.068), (0.616, 0.449, 0.075), (0.566, 0.408, 0.077),
              (0.635, 0.460, 0.071), (0.548, 0.394, 0.072), (0.697, 0.517, 0.058))
    rgb = shades[shade]
    worn = shade != 5
    face = (rgb[0] * 1.035, rgb[1] * 1.04, rgb[2] * 1.05)

    def grime(base):  # soil round the stud bases and in the joints, 65 % soil so the face stays yellow
        return tuple(0.65 * s + 0.35 * c for s, c in zip((0.200, 0.160, 0.105), base)), 0.008

    dirt = solid(f"tactile {shade} field and grooves", rgb, 0.78, grain=(97, 0.24 if worn else 0.14, 0.0010),
                 crevice=grime(rgb))
    crown = solid(f"tactile {shade} abraded crowns", face, 0.70 if worn else 0.74,
                  grain=(145, 0.12, 0.0006), crevice=grime(face))
    chip = rng.randrange(4) if 0.11 <= roll < 0.23 else None
    tile = block(root, f"Tactile tile | {kind}", x, y, width - TILE_JOINT, TILE - TILE_JOINT, dirt, z, chip)
    tile["finish"] = "replacement" if not worn else "chipped corner" if chip is not None else "weathered"
    lo, hi = x - width / 2, x + width / 2
    tile["footprint_m"] = (lo, hi, y - TILE / 2, y + TILE / 2)
    tile["cut"] = cut
    full_lo = lo if cut >= 0 else hi - TILE  # -X edge of the block before cutting
    # Studs and bars are children of their block, in its local frame (top face at z=0).
    if kind == "dots":
        for col in range(6):
            cx = full_lo + DOT_MARGIN + DOT_BASE_D / 2 + col * DOT_PITCH
            if cx - DOT_BASE_D / 2 < lo + TILE_JOINT or cx + DOT_BASE_D / 2 > hi - TILE_JOINT:
                continue
            for row in range(6):
                # Wear lowers the crown and widens it; the 45-degree flank stays.
                h = rng.uniform(0.0051, DOT_H) if worn else DOT_H
                dot = round_part(tile, "Tactile warning stud", (cx - x, (row - 2.5) * DOT_PITCH, h / 2),
                                 DOT_BASE_D / 2, h, dirt, bevel=0.001, sides=20, top_radius=DOT_BASE_D / 2 - h)
                dot.data.materials.append(crown)
                dot.data.polygons[1].material_index = 1
    else:
        for col in range(4):
            cx = full_lo + BAR_MARGIN + BAR_BASE_W / 2 + col * BAR_PITCH
            if cx - BAR_BASE_W / 2 < lo + TILE_JOINT or cx + BAR_BASE_W / 2 > hi - TILE_JOINT:
                continue
            h = rng.uniform(0.0047, BAR_H) if worn else BAR_H
            stadium_bar(tile, "Tactile guide rib", (cx - x, 0, 0),
                        BAR_LEN - (rng.uniform(0, 0.004) if worn else 0), BAR_BASE_W, h, dirt, crown)
    check_tactile_tile(tile)
    return tile


def check_tactile_tile(tile):
    """Assert one block against KS F 4561 and 교통약자법 시행규칙 별표1 2.차.2)."""
    lo, hi, y0, y1 = tile["footprint_m"]
    kind = "dots" if "| dots" in tile.name else "bars"
    full = hi - lo > TILE - 1e-6
    assert abs(y1 - y0 - TILE) < 1e-6 and hi - lo <= TILE + 1e-6, tile.name
    parts = tile.children
    spans = []
    for p in parts:
        xs = [v.co.x for v in p.data.vertices]
        ys = [v.co.y for v in p.data.vertices]
        zs = [v.co.z for v in p.data.vertices]
        top = [v.co for v in p.data.vertices if v.co.z > max(zs) - 1e-7]
        h = max(zs) - min(zs)
        if kind == "dots":
            assert p.name.startswith("Tactile warning stud")
            assert abs(max(xs) - min(xs) - DOT_BASE_D) < 1e-6 and 0.005 <= h <= 0.007, p.name
            assert abs(2 * max(v.x for v in top) - (DOT_BASE_D - 2 * h)) < 1e-6  # 45-degree flank
            if abs(h - DOT_H) < 1e-9:
                assert abs(2 * max(v.x for v in top) - DOT_TOP_D) < 1e-6
        else:
            assert p.name.startswith("Tactile guide rib")
            assert abs(max(xs) - min(xs) - BAR_BASE_W) < 1e-6 and 0.004 <= h <= 0.006, p.name
            assert BAR_LEN - 0.005 <= max(ys) - min(ys) <= BAR_LEN + 1e-6
            assert abs(max(v.x for v in top) - min(v.x for v in top) - (BAR_BASE_W - 2 * h)) < 1e-6
        spans.append(p.location.x)
    columns = sorted({round(x, 6) for x in spans})
    pitch = DOT_PITCH if kind == "dots" else BAR_PITCH
    assert all(abs(b - a - pitch) < 1e-6 for a, b in zip(columns, columns[1:])), tile.name
    if full:
        assert len(parts) == (36 if kind == "dots" else 4), tile.name
        margin = DOT_MARGIN + DOT_BASE_D / 2 if kind == "dots" else BAR_MARGIN + BAR_BASE_W / 2
        assert abs(columns[0] + TILE / 2 - margin) < 1e-6 and abs(TILE / 2 - columns[-1] - margin) < 1e-6
        if kind == "dots":
            rows = sorted({round(p.location.y, 6) for p in parts})
            assert len(rows) == 6 and all(abs(b - a - DOT_PITCH) < 1e-6 for a, b in zip(rows, rows[1:]))


def tactile_field(root, left, right, y0, y1, kind, z, seed, *, anchor="centre"):
    """Pave a rectangle with whole 300 mm blocks; only end blocks are cut.

    anchor="centre" cuts both ends evenly, "left" starts whole blocks at left (to line up with a
    guide strip there). A leftover under 20 mm each side is left as a wider joint."""
    rows = round((y1 - y0) / TILE)
    assert rows >= 1 and abs(rows * TILE - (y1 - y0)) < 1e-6, "Tactile fields are whole rows deep"
    width = right - left
    count = int((width + 1e-6) // TILE)
    spare = max(0.0, width - count * TILE)
    pieces = []
    if anchor == "left":
        pieces = [(left + i * TILE, left + (i + 1) * TILE, 0) for i in range(count)]
        if spare >= 0.02:
            pieces.append((right - spare, right, 1))
    else:
        end = spare / 2 if spare >= 0.04 else 0
        start = left + (end or spare / 2)
        if end:
            pieces.append((left, left + end, -1))
        pieces.extend((start + i * TILE, start + (i + 1) * TILE, 0) for i in range(count))
        if end:
            pieces.append((right - end, right, 1))
    box(root, f"Tactile {kind} joint bedding", ((left + right) / 2, (y0 + y1) / 2, z - 0.055),
        (right - left, y1 - y0, 0.08), joint_sand(), 0)
    for r in range(rows):
        for a, b, cut in pieces:
            tactile_tile(root, (a + b) / 2, y0 + (r + 0.5) * TILE, kind, z, seed=seed, width=b - a, cut=cut)


def tactile_tiles(root, kind=None):
    return [o for o in root.children_recursive if o.name.startswith("Tactile tile |")
            and (kind is None or f"| {kind}" in o.name)]


def assert_tactile_area(root, kind, x0, x1, y0, y1, label):
    """Every point of the rectangle lies on a block of this kind (joints count as covered)."""
    origin = root.matrix_world.inverted()
    rects = []
    for tile in tactile_tiles(root, kind):
        a, b, c, d = tile["footprint_m"]
        shift = origin @ tile.parent.matrix_world
        rects.append((a + shift.translation.x, b + shift.translation.x,
                      c + shift.translation.y, d + shift.translation.y))
    nx, ny = max(2, ceil((x1 - x0) / 0.05)), max(2, ceil((y1 - y0) / 0.05))
    for i in range(nx + 1):
        for j in range(ny + 1):
            px = x0 + 0.01 + (x1 - x0 - 0.02) * i / nx
            py = y0 + 0.01 + (y1 - y0 - 0.02) * j / ny
            assert any(a - 1e-6 <= px <= b + 1e-6 and c - 1e-6 <= py <= d + 1e-6 for a, b, c, d in rects), \
                f"{label}: no {kind} block at ({px:.3f}, {py:.3f})"


def assert_no_tactile(root, x0, x1, y0, y1, label):
    for tile in tactile_tiles(root):
        a, b, c, d = tile["footprint_m"]
        assert b <= x0 + 1e-6 or a >= x1 - 1e-6 or d <= y0 + 1e-6 or c >= y1 - 1e-6, f"{label}: {tile.name}"


def free_rects(area, occupied):
    """Split area into rectangles that avoid every occupied rectangle."""
    ax0, ax1, ay0, ay1 = area
    clip = [(max(ax0, a), min(ax1, b), max(ay0, c), min(ay1, d)) for a, b, c, d in occupied]
    clip = [r for r in clip if r[0] < r[1] - 1e-6 and r[2] < r[3] - 1e-6]
    xs = sorted({round(v, 6) for v in (ax0, ax1, *[v for r in clip for v in r[:2]])})
    ys = sorted({round(v, 6) for v in (ay0, ay1, *[v for r in clip for v in r[2:]])})
    out = []
    for y0, y1 in zip(ys, ys[1:]):
        run = None
        for x0, x1 in zip(xs, xs[1:]):
            mx, my = (x0 + x1) / 2, (y0 + y1) / 2
            if any(a < mx < b and c < my < d for a, b, c, d in clip):
                if run:
                    out.append((*run, y0, y1))
                run = None
            else:
                run = (run[0], x1) if run else (x0, x1)
        if run:
            out.append((*run, y0, y1))
    return out


def bollard(kind="stainless", *, warning=False, seed=27):
    """Build a moveable bollard anchored at the sidewalk surface.

    교통약자 매뉴얼 p.116: 0.8–1.0 m tall, 0.1–0.2 m across, about 1.5 m apart, dot blocks 0.3 m
    in front. warning=True lays one dot block there on the +Y (pedestrian) side: the manual sets
    no size, and one 300 mm block covers the post."""
    if kind not in {"stainless", "stone"}:
        raise ValueError("Bollard kind must be stainless or stone")
    root = root_empty(f"Bollard | {kind}")
    m = finishes()
    reflector = solid("amber reflector", (0.87, 0.46, 0.026), 0.36, 0.15)
    if kind == "stainless":
        round_part(root, "Anchor collar", (0, 0, 0.014), 0.082, 0.027, m["steel"], 0.003)
        segments = [(0.02, 0.631, 0.056, m["steel"]), (0.631, 0.705, 0.057, m["rubber"]),
                    (0.705, 0.747, 0.057, reflector), (0.747, 0.82, 0.056, m["steel"])]
        for a, b, radius, material in segments:
            round_part(root, "Stainless bollard sleeve", (0, 0, (a + b) / 2), radius, b - a, material, 0.004)
        post = 0.057
    else:
        post = 0.098
        round_part(root, "Granite post", (0, 0, 0.35), post, 0.70, m["stone"], 0.013, sides=12)
        round_part(root, "Reflective recessed ring", (0, 0, 0.71), post - 0.007, 0.020, reflector, sides=12)
        round_part(root, "Chamfered granite cap", (0, 0, 0.762), post, 0.076, m["stone"], 0.015, sides=12)
    top = max(o.location.z + max(v.co.z for v in o.data.vertices) for o in root.children)
    assert 0.80 <= top <= 1.00 and 0.10 <= 2 * post <= 0.20
    root["height_m"], root["diameter_m"], root["spacing_m"] = top, 2 * post, 1.5
    if warning:
        y0 = post + SETBACK
        tactile_field(root, -TILE / 2, TILE / 2, y0, y0 + TILE, "dots", 0, seed)
        assert_tactile_area(root, "dots", -post, post, y0, y0 + TILE, "bollard warning")
        assert_no_tactile(root, -TILE / 2, TILE / 2, -post, y0, "bollard set-back")
        assert len(tactile_tiles(root)) == 1
    return root


def joint_sand():
    return solid("soiled paving joint sand", (0.105, 0.091, 0.073), 0.96, grain=(102, 0.40, 0.0015))


def lay_blocks(root, x0, x1, y0, y1, rng, origin=None, band=True):
    """Lay 200 x 100 mm running bond; origin fixes the bond grid shared by neighbouring areas.

    band puts the darker accent course in rows 2-3 from the origin (the curb edge of a sidewalk)."""
    ox, oy = origin if origin is not None else (x0, y0)
    grey = [(0.32, 0.309, 0.285), (0.279, 0.274, 0.255), (0.298, 0.29, 0.281),
            (0.338, 0.329, 0.308), (0.357, 0.351, 0.33)]
    mats = [solid(f"concrete paver {i}", rgb, 0.89, grain=(115, 0.24, 0.002)) for i, rgb in enumerate(grey)]
    edge = solid("smoked paver band", (0.219, 0.205, 0.189), 0.87, grain=(95, 0.27, 0.0015))
    sand = joint_sand()
    box(root, "Compacted paver bedding and joint sand", ((x0 + x1) / 2, (y0 + y1) / 2, -0.101),
        (x1 - x0, y1 - y0, 0.173), sand, 0)
    for row in range(floor((y0 - oy) / 0.10 + 1e-6), ceil((y1 - oy) / 0.10 - 1e-6)):
        a = max(y0, oy + row * 0.10)
        b = min(y1, oy + (row + 1) * 0.10)
        start = ox - (row % 2) * 0.10
        for col in range(floor((x0 - start) / 0.20 + 1e-6), ceil((x1 - start) / 0.20 - 1e-6)):
            lo = max(x0, start + col * 0.20)
            hi = min(x1, start + (col + 1) * 0.20)
            if hi - lo > 0.006 and b - a > 0.006:
                roll = rng.random()
                material = edge if band and row in (2, 3) else mats[-1] if roll < 0.042 else rng.choice(mats[:4])
                block(root, "Interlocking concrete paver", (lo + hi) / 2, (a + b) / 2,
                      hi - lo - 0.003, b - a - 0.003, material, z=rng.uniform(-0.0015, 0.0003),
                      chip=rng.randrange(4) if 0.042 <= roll < 0.075 else None)


def sidewalk(length, width, *, seed=27):
    """Build an X-aligned interlocking-block sidewalk with a curb on -Y."""
    if not all(isfinite(v) and v > 0 for v in (length, width)) or width < 0.25:
        raise ValueError("Sidewalk requires a positive length and width >= 0.25 m")
    root = root_empty("Sidewalk | interlocking block and granite curb")
    y0 = -width / 2
    lay_blocks(root, -length / 2, length / 2, y0 + 0.16, width / 2, random.Random(seed))
    granite = finishes()["stone"]
    for i in range(ceil(length / 0.80)):
        a = 0.80 * i
        b = min(a + 0.80, length)
        box(root, "Granite curb stone", ((a + b - length) / 2, y0 + 0.08, -0.105),
            (b - a - min(0.004, (b - a) / 8), 0.16, 0.21), granite, 0.008)
    return root


def exit_layout(left, stair_right, escalator_entry):
    """Tactile fields of the street approach, as (x0, x1, y0, y1, kind) in root space.

    Every field is the manuals' minimum, one 300 mm block deep or wide, as at Seoul exits.
    - Stair top: one dot row across the stair width, 0.3 m in front of the first nosing at y=0
      (매뉴얼 p.63·74; 별표1 2.차.3)가)).
    - Guide: one line block wide from the apron's street edge (where the sidewalk's walking line
      runs) to the dot row, starting with a dot block (도로 지침 그림 4.28·4.29). It runs on the
      left-hand rail side, not the middle (매뉴얼 p.63·72).
    - Escalator: one dot row across the entry width between the skirts, 0.3 m before the landing
      plate (별표1 2.차.3)가), 시각장애인편의시설지원센터 "내부시설 점형블록 설치"). The plate stands
      0.55 m proud of the stair nosing, so this row lies 0.55 m nearer the street than the stair row;
      one straight row would need the escalator 0.55 m further in, which leaves 2.04 m over the
      steps under the passage soffit (2.41 m now)."""
    top = (-SETBACK - WARNING_DEPTH, -SETBACK)
    fields = [(left, stair_right, *top, "dots"),
              (left, left + GUIDE_WIDTH, APRON_FRONT + TILE, top[0], "bars"),
              (left, left + GUIDE_WIDTH, APRON_FRONT, APRON_FRONT + TILE, "dots")]
    if escalator_entry is not None:
        a, b = escalator_entry
        fields.append((a, b, ESC_APPROACH - SETBACK - WARNING_DEPTH, ESC_APPROACH - SETBACK, "dots"))
    return fields


def exit_apron(root, left, right, stair_right, m, seed, escalator_entry, plate=None):
    """Lay the street approach: tactile fields from exit_layout, then pavers around them.

    plate is the (x0, x1) span of the escalator landing plate, which starts at ESC_APPROACH;
    pavers and the threshold drain stop at its edges instead of overlapping it."""
    rng = random.Random(seed)
    fields = exit_layout(left, stair_right, escalator_entry)
    drain_right = right if plate is None else plate[0]
    occupied = [f[:4] for f in fields] + [(left, drain_right, -0.112, 0)]
    if plate is not None:
        occupied.append((plate[0], plate[1], ESC_APPROACH, 0))
    area = (left - 0.44, right + 0.44, APRON_FRONT, 0)
    for rect in free_rects(area, occupied):
        lay_blocks(root, *rect, rng, origin=area[::2], band=False)
    for x0, x1, y0, y1, kind in fields:
        tactile_field(root, x0, x1, y0, y1, kind, 0, seed)
    for x0, x1, y0, y1, kind in fields:
        assert_tactile_area(root, kind, x0, x1, y0, y1, f"exit {kind}")
    # Set-backs stay plain paving, and line blocks butt onto the dot field with no gap.
    assert_no_tactile(root, left, stair_right, -SETBACK, 0, "stair top set-back")
    assert abs(fields[1][3] - fields[0][2]) < 1e-9 and abs(fields[1][2] - fields[2][3]) < 1e-9
    # One row 0.3 m before the nosing, across the stair; a one-block guide from the apron's street edge.
    assert abs(fields[0][3] + SETBACK) < 1e-9 and abs(fields[0][3] - fields[0][2] - WARNING_DEPTH) < 1e-9
    assert fields[0][:2] == (left, stair_right) and abs(fields[2][2] - APRON_FRONT) < 1e-9
    assert abs(fields[1][1] - fields[1][0] - GUIDE_WIDTH) < 1e-9 and fields[1][0] == left
    if escalator_entry is not None:
        assert_no_tactile(root, *escalator_entry, ESC_APPROACH - SETBACK, ESC_APPROACH, "escalator set-back")
        assert escalator_entry[1] - escalator_entry[0] >= ESC_ENTRY_WIDTH - 1e-9
        assert abs(fields[3][3] - (ESC_APPROACH - SETBACK)) < 1e-9 and abs(fields[3][3] - fields[3][2] - TILE) < 1e-9
    right = drain_right
    box(root, "Threshold drainage channel", ((left + right) / 2, -0.06, -0.026),
        (right - left, 0.10, 0.047), m["rubber"], 0.002)
    sections = ceil((right - left) / 0.64)
    panel_width = (right - left) / sections
    for panel in range(sections):
        x0 = left + panel * panel_width
        for y in (-0.106, -0.014):
            box(root, "Threshold drain grate frame rail", (x0 + panel_width / 2, y, -0.005),
                (panel_width - 0.004, 0.010, 0.014), m["steel"], 0.001)
        for i in range(ceil(panel_width / 0.019)):
            x = x0 + (i + 0.5) * panel_width / ceil(panel_width / 0.019)
            box(root, "Threshold drain grate bar", (x, -0.06, -0.004), (0.009, 0.087, 0.009), m["steel"], 0.001)


def profile_height(profile, y):
    for (y0, z0), (y1, z1) in zip(profile, profile[1:]):
        if y <= y1 + 1e-6:
            return z0 + (z1 - z0) * (y - y0) / (y1 - y0)
    raise ValueError(f"{y:.6f} m lies beyond the profile")


def staircase(root, left, right, steps, landing_after, m, seed):
    first_end = landing_after * TREAD
    run = steps * TREAD + MID_LANDING
    drop = steps * RISER
    treads = []
    lines = [(-RAIL_EXTENSION, 0), (0, 0), (first_end, -landing_after * RISER),
             (first_end + MID_LANDING, -landing_after * RISER), (run, -drop), (run + RAIL_EXTENSION, -drop)]
    width = right - left
    center = (left + right) / 2
    divisions = ceil(width / 1.0)
    for i in range(steps):
        y = i * TREAD + (MID_LANDING if i >= landing_after else 0)
        z = -(i + 1) * RISER
        treads.append((y, z, []))
        for j in range(divisions):
            tile_w = width / divisions
            x = left + (j + 0.5) * tile_w
            tread = box(root, "Granite stair tread", (x, y + TREAD / 2, z - 0.027),
                        (tile_w - 0.003, TREAD - 0.002, 0.054), m["stone"], 0.0025)
            treads[-1][2].append(tread)
            box(root, "Granite stair riser", (x, y - 0.016, z + (RISER - 0.054) / 2),
                (tile_w - 0.003, 0.029, RISER - 0.055), m["riser"], 0.002)
        for offset, size, material in ((0.020, 0.013, m["steel"]), (0.038, 0.006, m["dark"]), (0.052, 0.006, m["dark"])):
            box(root, "Recessed stair nosing insert", (center, y + TREAD - offset, z + 0.001),
                (width - 0.037, size, 0.003), material, 0.0008)
        path_length = TREAD + (MID_LANDING if i == landing_after - 1 else 0)
        for x in (left - 0.047, right + 0.047):
            bottom = -drop - 0.17
            top = z + 0.027
            box(root, "Stepped granite stringer skirt", (x, y + path_length / 2, (bottom + top) / 2),
                (0.161, path_length - 0.001, top - bottom), m["riser"], 0.001)
    for a, b, z in ((first_end, first_end + MID_LANDING, -landing_after * RISER),
                    (run, run + TILE, -drop), (run + 2 * TILE, run + 3.5, -drop)):
        rows = ceil((b - a) / 0.45)
        for i in range(rows):
            h = (b - a) / rows
            for j in range(divisions):
                w = width / divisions
                block(root, "Granite landing tile", left + (j + 0.5) * w, a + (i + 0.5) * h,
                      w - 0.003, h - 0.003, m["stone"], z)
    # Foot of the stair, inside the passage: one 30 cm row 0.3 m past the last nosing (매뉴얼 p.74).
    tactile_field(root, left, right, run + SETBACK, run + SETBACK + TILE, "dots", -drop, seed)
    assert_tactile_area(root, "dots", left, right, run + SETBACK, run + SETBACK + TILE, "stair foot")
    assert_no_tactile(root, left, right, run, run + SETBACK, "stair foot set-back")
    for x in (left - 0.055, right + 0.055):
        box(root, "Lower landing edge coping", (x, run + 1.75, -drop - 0.03), (0.18, 3.5, 0.095), m["riser"], 0.003)
    handrails = []
    for x in (left + 0.085, right - 0.085):
        for height in (RAIL, LOWER_RAIL):
            points = [(x, y, z + height - RAIL_RADIUS) for y, z in lines]
            rounded_ends = [(x, lines[0][0] - 0.10, height - 0.10), *points,
                            (x, lines[-1][0] + 0.10, -drop + height - 0.10)]
            grip = rail(root, "Stainless stair handrail", rounded_ends, RAIL_RADIUS, m["steel"])
            handrails.append((grip, height))
        supports = [(-0.23, 0), *[(y + 0.035, z) for y, z, _ in treads[1::4]], (run + 0.19, -drop)]
        for y, z in supports:
            top = profile_height(lines, y) + RAIL - RAIL_RADIUS * 1.4
            rail(root, "Stair handrail stanchion", [(x, y, z + 0.02), (x, y, top)], 0.016, m["steel"])
            round_part(root, "Rail floor flange", (x, y, z + 0.009), 0.035, 0.018, m["steel"], sides=16)
    return treads, handrails


def escalator_profile(run, drop):
    a = ESC_TOP_COMB + ESC_FLAT_RUN
    b = run - ESC_BOTTOM_COMB_INSET - ESC_FLAT_RUN
    transition = 0.84
    slope = drop / (b - a - transition)
    depth = [(-0.35, 0), (a, 0)]
    for i in range(1, 9):
        d = transition * i / 8
        depth.append((a + d, -slope * d * d / (2 * transition)))
    for i in range(9):
        d = transition * (8 - i) / 8
        depth.append((b - d, -drop + slope * d * d / (2 * transition)))
    depth.append((run + 0.39, -drop))
    return depth, slope


def closed_track(profile, radius, *, projected=False):
    """Sample the working run, two sprockets, and the inverted return run."""
    samples = [(y, z, 0.0) for y, z in profile]
    bottom_y, bottom_z = profile[-1]
    top_y, top_z = profile[0]
    for i in range(1, 17):
        angle = pi * i / 16
        samples.append((bottom_y + radius * sin(angle), bottom_z + radius * (cos(angle) - 1), -angle))
    samples.extend((y, z - 2 * radius, -pi) for y, z in reversed(profile[:-1]))
    for i in range(1, 17):
        angle = pi * i / 16
        samples.append((top_y - radius * sin(angle), top_z - radius * (1 + cos(angle)), -pi - angle))
    samples[-1] = (top_y, top_z, -2 * pi)
    track = [(0.0, *samples[0])]
    for (y0, z0, a0), (y, z, angle) in zip(samples, samples[1:]):
        distance = abs(y - y0) if projected and a0 == angle else hypot(y - y0, z - z0)
        track.append((track[-1][0] + distance, y, z, angle))
    return track


def chain_step(pivot, track, distances, phase, speed_per_frame, direction):
    length = distances[-1]
    index = min(bisect_right(distances, phase) - 1, len(track) - 2)
    p, q = track[index], track[index + 1]
    ratio = (phase - p[0]) / (q[0] - p[0])
    start = tuple(a + (b - a) * ratio for a, b in zip(p[1:], q[1:]))
    points = [(0, *start)]
    points.extend((s - phase, y, z, angle) for s, y, z, angle in track if s > phase + 1e-7)
    points.extend((length + s - phase, y, z, angle - 2 * pi)
                  for s, y, z, angle in track if 1e-7 < s < phase - 1e-7)
    # Phase zero already ends at the same pose after the last sprocket.
    if phase > 1e-7:
        points.append((length, start[0], start[1], start[2] - 2 * pi))
    if direction == "up":
        points = [(length - s, y, z, angle + 2 * pi) for s, y, z, angle in reversed(points)]
    for path, axis, column in (("location", 1, 1), ("location", 2, 2), ("rotation_euler", 0, 3)):
        curve = action_curve(pivot, path, axis)
        set_keys(curve, [(1 + p[0] / speed_per_frame, p[column]) for p in points])
        curve.modifiers.new("CYCLES")


def scale_escalator_action(owner, channels, ratio):
    animation = owner.animation_data
    if animation.action.users > 1:
        slot_id = animation.action_slot.identifier
        animation.action = animation.action.copy()
        animation.action_slot = next(slot for slot in animation.action.slots if slot.identifier == slot_id)
    for path, index in channels:
        curve = action_curve(owner, path, index)
        for point in curve.keyframe_points:
            frame, left, right = point.co.x, point.handle_left.x, point.handle_right.x
            point.co.x = 1 + (frame - 1) * ratio
            point.handle_left.x = 1 + (left - 1) * ratio
            point.handle_right.x = 1 + (right - 1) * ratio
        curve.update()


def retime(root, fps):
    """Rescale this escalator's native actions around frame 1 after Append."""
    if "escalator_fps" not in root or not isfinite(fps) or fps <= 0:
        raise ValueError("An escalator and a positive target FPS are required")
    ratio = fps / root["escalator_fps"]
    if ratio == 1:
        return root
    belt_meshes = {obj.data for obj in root.children if obj.name.startswith("Escalator continuous rubber handrail")}
    belts = {data.materials[0] for data in belt_meshes}
    for material in belts:
        local_meshes = [data for data in belt_meshes if data.materials[0] == material]
        if material.users > len(local_meshes):
            material = material.copy()
            for data in local_meshes:
                data.materials[0] = material
        tree = material.node_tree
        travel = next(n for n in tree.nodes if n.bl_idname == "ShaderNodeMath" and n.operation == "ADD")
        path = travel.inputs[1].path_from_id("default_value")
        scale_escalator_action(tree, [(path, 0)], ratio)
    for pivot in root.children:
        if pivot.name.startswith("Escalator tread carrier"):
            scale_escalator_action(pivot, [("location", 1), ("location", 2), ("rotation_euler", 0)], ratio)
    root["escalator_fps"] = float(fps)
    root["escalator_cycle_frames"] *= ratio
    root["escalator_belt_cycle_frames"] *= ratio
    scene = bpy.context.scene
    scene.frame_set(scene.frame_current, subframe=scene.frame_subframe)
    return root


def escalator_belt(root, x, track, material):
    sides = 12
    vertices, faces = [], []
    for i, (_, y, z, _) in enumerate(track[:-1]):
        previous = track[i - 1] if i else track[-2]
        following = track[i + 1]
        dy, dz = following[1] - previous[1], following[2] - previous[2]
        norm = hypot(dy, dz)
        for j in range(sides):
            angle = 2 * pi * j / sides
            vertices.append((x + 0.046 * cos(angle), y - dz / norm * 0.033 * sin(angle),
                             z + dy / norm * 0.033 * sin(angle)))
    ring_count = len(track) - 1
    for i in range(ring_count):
        for j in range(sides):
            next_j, next_ring = (j + 1) % sides, (i + 1) % ring_count
            faces.append((i * sides + j, next_ring * sides + j,
                          next_ring * sides + next_j, i * sides + next_j))
    obj = mesh(root, "Escalator continuous rubber handrail", vertices, faces, material)
    uv = obj.data.uv_layers.new(name="Belt distance (m)")
    for face in obj.data.polygons:
        face.use_smooth = True
        i, j = divmod(face.index, sides)
        u, next_u = track[i][0], track[i + 1][0]
        for loop, xy in zip(face.loop_indices, ((u, j / sides), (next_u, j / sides),
                                               (next_u, (j + 1) / sides), (u, (j + 1) / sides))):
            uv.data[loop].uv = xy


def handrail_finish(root, length, speed, direction, fps):
    material, bsdf = kitparts.material(f"{root.name} | moving rubber belt")
    tree = material.node_tree
    uv = tree.nodes.new("ShaderNodeTexCoord")
    separate = tree.nodes.new("ShaderNodeSeparateXYZ")
    tree.links.new(uv.outputs["UV"], separate.inputs[0])
    # The belt's geometry follows the guide; its surface travels in metres along the closed UV
    # (retime() finds this node as the tree's only Math ADD).
    offset = tree.nodes.new("ShaderNodeMath")
    offset.name = "Belt travel (m)"
    offset.operation = "ADD"
    tree.links.new(separate.outputs["X"], offset.inputs[0])
    curve = action_curve(tree, offset.inputs[1].path_from_id("default_value"))
    sign = 1 if direction == "up" else -1
    root["escalator_belt_cycle_frames"] = length * fps / speed
    set_keys(curve, [(1, 0), (1 + root["escalator_belt_cycle_frames"], sign * length)])
    curve.modifiers.new("CYCLES")

    wave = tree.nodes.new("ShaderNodeMath")
    wave.operation = "MULTIPLY"
    root["escalator_belt_waves"] = round(length / 0.46)
    wave.inputs[1].default_value = 2 * pi * root["escalator_belt_waves"] / length
    tree.links.new(offset.outputs[0], wave.inputs[0])
    sine = tree.nodes.new("ShaderNodeMath")
    sine.operation = "SINE"
    tree.links.new(wave.outputs[0], sine.inputs[0])
    ramp = tree.nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.elements[0].position = 0.76
    ramp.color_ramp.elements[0].color = (0.013, 0.015, 0.017, 1)
    ramp.color_ramp.elements[1].position = 0.99
    ramp.color_ramp.elements[1].color = (0.031, 0.033, 0.035, 1)
    tree.links.new(sine.outputs[0], ramp.inputs[0])
    bsdf.inputs["Roughness"].default_value = 0.53
    tree.links.new(ramp.outputs[0], bsdf.inputs["Base Color"])
    return material


def escalator_ribs(pivot, width, pitch, material):
    """The grooves are cast into a single escalator tread insert."""
    vertices, faces = [], []
    half_length = (pitch - 0.041) / 2
    for col in range(25):
        x = (col - 12) * (width - 0.041) / 25
        base = len(vertices)
        vertices.extend((xx, y, 0.0018) for xx, y in ((x - 0.006, -half_length), (x + 0.006, -half_length),
                                                      (x + 0.006, half_length), (x - 0.006, half_length)))
        faces.append(tuple(range(base, base + 4)))
    return mesh(pivot, "Grooved escalator tread insert", vertices, faces, material)


def escalator_glazing(root, x, profile, material):
    start, end = profile[0][0], profile[-1][0]
    y_values = [y for y, _ in profile]
    panels = ceil((end - start) / 1.42)
    for i in range(panels):
        front = start + (end - start) * i / panels + 0.004
        rear = start + (end - start) * (i + 1) / panels - 0.004
        section = []
        for y in (front, *[y for y in y_values if front < y < rear], rear):
            index = bisect_right(y_values, y) - 1
            a, b = profile[index:index + 2]
            z = a[1] + (b[1] - a[1]) * (y - a[0]) / (b[0] - a[0])
            section.append((y, z))
        outline = [(x, y, z + 0.06) for y, z in section]
        outline.extend((x, y, z + 0.89) for y, z in reversed(section))
        mesh(root, "Escalator glass balustrade", outline, [tuple(range(len(outline)))], material)


def escalator_lane(root, left, right, run, drop, m, speed, direction, seed):
    center = (left + right) / 2
    width = right - left
    profile, slope = escalator_profile(run, drop)
    fps = bpy.context.scene.render.fps / bpy.context.scene.render.fps_base
    working_run = [(y, z - 0.018) for y, z in profile]
    track = closed_track(working_run, 0.30, projected=True)
    distances = [p[0] for p in track]
    length = distances[-1]
    count = round(length / 0.394)
    pitch = length / count
    speed_per_frame = speed / (hypot(1.0, slope) * fps)
    root["escalator_speed_m_s"], root["escalator_direction"] = speed, direction
    root["escalator_fps"] = fps
    root["escalator_cycle_frames"] = length / speed_per_frame
    root["escalator_tread_pitch_m"] = pitch
    root["escalator_flat_limits_m"] = (profile[1][0], profile[-2][0])
    root["escalator_flat_run_m"] = ESC_FLAT_RUN
    root["escalator_horizontal_speed_m_s"] = speed_per_frame * fps
    comb = solid("escalator yellow nosing", (0.64, 0.45, 0.025), 0.44)
    step_metal = solid("ribbed escalator aluminium", (0.19, 0.208, 0.218), 0.43, 0.69)
    tread_width = ESC_TREAD_WIDTH
    assert 0.38 <= pitch - 0.004 <= 0.40 and ESC_FLAT_RUN >= max(0.80, 3 * pitch)
    for k in range(count):
        pivot = part(root, "Escalator tread carrier", None)
        pivot.empty_display_size = 0.035
        pivot.location.x = center
        chain_step(pivot, track, distances, k * pitch, speed_per_frame, direction)
        if k == 0:
            casting = box(pivot, "Escalator step casting", (0, 0, -0.022),
                          (tread_width, pitch - 0.004, 0.044), step_metal, 0.002)
            riser = box(pivot, "Escalator ribbed riser casting", (0, pitch / 2 - 0.014, -0.093),
                        (tread_width - 0.009, 0.022, 0.162), step_metal, 0.002)
            nosing = box(pivot, "Escalator yellow step edge", (0, pitch / 2 - 0.014, 0.0015),
                         (tread_width - 0.014, 0.018, 0.004), comb, 0.001)
            parts = [casting, riser, nosing, escalator_ribs(pivot, tread_width, pitch, m["dark"])]
        else:
            for original in parts:
                part(pivot, original.name, original.data).location = original.location
    first, last = ESC_TOP_COMB, run - ESC_BOTTOM_COMB_INSET
    for y0, y1, z in ((ESC_APPROACH, first, 0), (last, run + ESC_LANDING_END, -drop)):
        box(root, "Escalator grooved landing plate", (center, (y0 + y1) / 2, z - 0.027),
            (width - 0.19, y1 - y0, 0.052), m["steel"], 0.005)
    for y, z in ((first, 0), (last, -drop)):
        box(root, "Escalator yellow comb carrier", (center, y, z - 0.003), (tread_width, 0.045, 0.010), comb, 0.001)
        for i in range(37):
            x = center + (i - 18) * (tread_width - 0.022) / 37
            tooth_y = y + 0.028 if y == first else y - 0.028
            box(root, "Escalator comb tooth", (x, tooth_y, z - 0.004), (0.014, 0.029, 0.008), comb, 0.001)
    # Enclose the inverted return and screen the sprockets below the comb plates.
    for (y0, z0), (y1, z1) in zip(profile, profile[1:]):
        prism(root, "Escalator truss bottom enclosure", [(left, y0, z0 - 0.79), (right, y0, z0 - 0.79),
              (right, y1, z1 - 0.79), (left, y1, z1 - 0.79)], 0.052, m["dark"])
    for y, z in ((-0.68, 0), (run + 0.72, -drop)):
        box(root, "Escalator drive well end cover", (center, y, z - 0.38),
            (width, 0.062, 0.77), m["riser"], 0.005)
    handrail_path = [(max(-0.47, y), z + 0.91) for y, z in profile]
    # Moving handrail runs level for >= 1.2 m at both ends (교통약자법 시행규칙 별표1 2.사.3)나)).
    flats = (handrail_path[1][0] - handrail_path[0][0], handrail_path[-1][0] - handrail_path[-2][0])
    assert min(flats) >= 1.2 and handrail_path[0][1] == handrail_path[1][1] and handrail_path[-2][1] == handrail_path[-1][1]
    root["escalator_handrail_flat_m"] = flats
    handrail_track = closed_track(handrail_path, 0.43)
    belt = handrail_finish(root, handrail_track[-1][0], speed, direction, fps)
    inset = (width - ESC_ENTRY_WIDTH - 0.17) / 2  # skirts 0.17 m wide either side of the entry
    for x in (left + inset, right - inset):
        for (y0, z0), (y1, z1) in zip(profile, profile[1:]):
            beam(root, "Stainless escalator skirt", (x, y0, z0 - 0.025), (x, y1, z1 - 0.025), 0.17, 0.23, m["steel"])
            x0, x1 = x - 0.083, x + 0.083
            # Raised skirt and the closed structural fascia follow the escalator's independent slope.
            prism(root, "Escalator folded truss fascia",
                  [(x0, y0, z0 - 0.76), (x1, y0, z0 - 0.76), (x1, y1, z1 - 0.76), (x0, y1, z1 - 0.76)],
                  0.64, m["riser"], 0.003)
        escalator_glazing(root, x, profile, m["glass"])
        escalator_belt(root, x, handrail_track, belt)
        for y, z in ((-0.46, 0), (run + 0.48, -drop)):
            box(root, "Escalator newel and return", (x, y, z + 0.38), (0.165, 0.49, 0.78), m["steel"], 0.036)
            led = solid("escalator direction light", (0.062, 0.67, 0.28), 0.33, emission=1.4)
            box(root, "Escalator direction indicator", (x, y - 0.247, z + 0.53), (0.08, 0.007, 0.047), led, 0.006)
    warning_left, warning_right = escalator_warning_width(center)
    landing = run + ESC_LANDING_END
    front, rear = landing + TILE, landing + 2 * TILE
    for a, b, y0, y1 in ((left, right, landing, front), (left, warning_left, front, rear),
                          (warning_right, right, front, rear), (left, right, rear, run + 3.5)):
        box(root, "Escalator lower maintenance deck", ((a + b) / 2, (y0 + y1) / 2, -drop - 0.045),
            (b - a, y1 - y0, 0.09), m["stone"], 0.003)
    tactile_field(root, warning_left, warning_right, front, rear, "dots", -drop, seed)
    assert_tactile_area(root, "dots", warning_left, warning_right, front, rear, "escalator foot")
    assert abs(front - landing - SETBACK) < 1e-9 and warning_right - warning_left >= ESC_ENTRY_WIDTH - 1e-9


def escalator_warning_width(center):
    """The escalator's entry width (between its skirt panels), which its one dot row covers."""
    return center - ESC_ENTRY_WIDTH / 2, center + ESC_ENTRY_WIDTH / 2


def subway_canopy(root, left, right, rear, paint, m):
    stone, steel = m["stone"], m["steel"]
    border = left - 0.13, right + 0.13
    roof_left, roof_right = border[0] - 0.14, border[1] + 0.14
    middle = (left + right) / 2

    def eave(y):
        return 2.59 - 0.092 * y

    stations = [rear * i / ceil(rear / 1.18) for i in range(ceil(rear / 1.18) + 1)]
    for x in border:
        for y in stations:
            box(root, "Canopy glazing upright", (x, y, (0.61 + eave(y)) / 2),
                (0.074, 0.064, eave(y) - 0.61), paint, 0.004)
        for lo, hi in zip(stations, stations[1:]):
            box(root, "Jointed granite canopy plinth", (x, (lo + hi) / 2, 0.309),
                (0.255, hi - lo - 0.006, 0.618), stone, 0.008)
            box(root, "Glazing sill shoe", (x, (lo + hi) / 2, 0.641), (0.09, hi - lo, 0.039), steel, 0.003)
            pane(root, "Laminated canopy side pane", [(x, lo + 0.025, 0.647), (x, hi - 0.025, 0.647),
                 (x, hi - 0.025, eave(hi)), (x, lo + 0.025, eave(lo))], m["glass"])
            for y in (lo + 0.11, hi - 0.11):
                box(root, "Glazing saddle clamp", (x, y, 0.668), (0.104, 0.044, 0.055), steel, 0.003)
        beam(root, "Sloping canopy upper box beam", (x, -0.46, eave(-0.46)), (x, rear + 0.16, eave(rear + 0.16)),
             0.115, 0.135, paint)
    roof_stations = [-0.49, *stations, rear + 0.19]
    for x0, x1, c0, c1 in ((roof_left, middle, 0, 0.23), (middle, roof_right, 0.23, 0)):
        for lo, hi in zip(roof_stations, roof_stations[1:]):
            outline = [(x0, lo, eave(lo) + c0), (x1, lo, eave(lo) + c1),
                       (x1, hi, eave(hi) + c1), (x0, hi, eave(hi) + c0)]
            pane(root, "Canopy overhead glazing", outline, m["glass"])
            beam(root, "Canopy glazing rafter", outline[0], outline[1], 0.058, 0.071, paint)
        beam(root, "Canopy ridge or edge capping", (x0, roof_stations[0], eave(roof_stations[0]) + c0),
             (x0, roof_stations[-1], eave(roof_stations[-1]) + c0), 0.063, 0.081, paint)
    for x in (roof_left, roof_right):
        for offset in (-0.041, 0.041):
            beam(root, "Roof gutter raised lip", (x + offset, -0.51, eave(-0.51) + 0.037),
                 (x + offset, rear + 0.19, eave(rear + 0.19) + 0.037), 0.014, 0.043, steel, 0.003)
        beam(root, "Roof gutter trough", (x, -0.51, eave(-0.51)), (x, rear + 0.19, eave(rear + 0.19)),
             0.094, 0.017, steel, 0.003)
        rail(root, "Rainwater downpipe", [(x, rear + 0.06, eave(rear)), (x, rear + 0.10, eave(rear) - 0.15),
             (x, rear + 0.10, 0.18), (x - 0.08, rear + 0.10, 0.07)], 0.031, steel)
    for x0, x1 in ((border[0], middle), (middle, border[1])):
        mid_rise = 0.20
        high0 = eave(rear) + (mid_rise if x0 == middle else 0)
        high1 = eave(rear) + (mid_rise if x1 == middle else 0)
        pane(root, "Canopy rear closure glass", [(x0, rear, 0.64), (x1, rear, 0.64),
             (x1, rear, high1), (x0, rear, high0)], m["glass"])
        beam(root, "Rear canopy glazing rail", (x0, rear, high0), (x1, rear, high1), 0.06, 0.065, paint)
    box(root, "Rear canopy granite upstand", (middle, rear, 0.31), (right - left + 0.25, 0.16, 0.62), stone)
    box(root, "Canopy rear center mullion", (middle, rear, (eave(rear) + 0.20 + 0.64) / 2),
        (0.062, 0.067, eave(rear) + 0.20 - 0.64), paint)
    box(root, "Blank backlit entrance fascia housing", (middle, -0.435, 2.565), (right - left + 0.52, 0.126, 0.26), paint)
    blank = solid("silvery blank opal fascia", (0.69, 0.76, 0.72), 0.42, emission=0.25)
    box(root, "Blank entrance fascia face", (middle, -0.503, 2.565), (right - left + 0.36, 0.012, 0.133), blank, 0.003)
    for y in (0.62, rear * 0.48, rear * 0.85):
        box(root, "Canopy linear fixture extrusion", (middle, y, eave(y) + 0.105), (0.098, 0.95, 0.076), paint)
        box(root, "Canopy fixture diffuser", (middle, y, eave(y) + 0.062), (0.065, 0.89, 0.011), m["light"], 0.002)


def exit_pylon(root, x, y, m):
    opal = solid("station pylon illuminated ivory", (0.88, 0.91, 0.76), 0.40, emission=0.55)
    accent = solid("station abstract green roundel", (0.025, 0.45, 0.178), 0.38, emission=0.76)
    box(root, "Exit pylon anchor shoe", (x, y, 0.041), (0.45, 0.29, 0.082), m["steel"])
    box(root, "Exit pylon lower stainless cladding", (x, y, 1.19), (0.34, 0.17, 2.35), m["steel"], 0.021)
    box(root, "Exit pylon dark extruded cap", (x, y, 2.56), (0.45, 0.195, 0.78), m["dark"], 0.022)
    for direction in (-1, 1):
        box(root, "Exit pylon blank light box", (x, y + direction * 0.100, 2.56), (0.37, 0.012, 0.68), opal, 0.012)
        emblem = round_part(root, "Exit pylon abstract line roundel", (x, y + direction * 0.108, 2.67),
                           0.117, 0.007, accent, 0.001, sides=48)
        emblem.rotation_euler.x = pi / 2


def underground(root, left, right, roof_end, run, drop, m):
    # Walls divide into real ceramic courses so the street opening reads from close range.
    box(root, "Subway buried floor slab", ((left + right) / 2, (run + 3.5) / 2, -drop - 0.136),
        (right - left + 0.50, run + 3.5, 0.145), m["riser"], 0.003)
    for x in (left - 0.21, right + 0.21):
        box(root, "Retaining structure", (x, (run + 3.5) / 2, -drop / 2 - 0.103),
            (0.235, run + 3.5, drop + 0.2), m["riser"], 0.003)
        for col in range(ceil((run + 3.5) / 0.62)):
            y0, y1 = col * 0.62, min((col + 1) * 0.62, run + 3.5)
            for row in range(ceil(drop / 0.39)):
                z0, z1 = -(row + 1) * 0.39, -row * 0.39
                if z1 < -min(drop, 0.54 * y0) - 0.39:
                    break
                tile = m["riser"] if row % 6 == 5 else m["pale"]
                tile_x = x + (0.13 if x < 0 else -0.13)
                box(root, "Underground wall ceramic tile", (tile_x, (y0 + y1) / 2, (z0 + z1) / 2),
                    (0.026, y1 - y0 - 0.005, 0.385), tile, 0.002)
    center = (left + right) / 2
    soffit_start = roof_end - 0.03
    z0, z1 = 2.48 - drop * soffit_start / run, 2.48 - drop
    b = run + 3.5
    box(root, "Rear portal spandrel below glass canopy", (center, roof_end - 0.042, (z0 + 0.37) / 2),
        (right - left + 0.19, 0.185, 0.37 - z0), m["riser"], 0.008)
    for y in (roof_end, roof_end + 2.2, roof_end + 4.4):
        if y < run + 2.0:
            z = 2.48 - drop * min((y + 0.3) / run, 1)
            box(root, "Lower passage fixture mount", (center, y + 0.3, z + 0.014),
                (right - left - 0.56, 0.11, 0.113), m["dark"], 0.005)
            box(root, "Lower passage ceiling light", (center, y + 0.3, z - 0.045),
                (right - left - 0.65, 0.083, 0.022), m["light"], 0.004)
            lamp = bpy.data.lights.new("Lower passage light bounce", "AREA")
            lamp.energy, lamp.shape, lamp.size = 52, "DISK", 1.1
            lamp.color = (1.0, 0.88, 0.72)
            part(root, "Lower passage light bounce", lamp).location = (center, y + 0.3, z - 0.12)
    prism(root, "Sloped underground soffit", [(left - 0.22, soffit_start, z0), (right + 0.22, soffit_start, z0),
          (right + 0.22, run, z1), (left - 0.22, run, z1)],
          0.19, m["pale"], 0)
    box(root, "Lower landing ceiling slab", (center, (run + b) / 2, z1 + 0.095),
        (right - left + 0.44, b - run, 0.19), m["pale"], 0)
    for a, b_, at, end in ((soffit_start, run, z0, z1), (run, b, z1, z1)):
        for x in (left - 0.118, right + 0.118):
            outline = [(x, a, 0), (x, b_, 0), (x, b_, end + 0.06), (x, a, at + 0.06)]
            pane(root, "Underground upper wall return", outline, m["pale"])
    box(root, "Passage dark return wall", (center, b - 0.06, -drop + 1.25),
        (right - left + 0.34, 0.18, 2.51), m["riser"], 0.005)


def subway_exit(stair_width=2.7, steps=36, escalator=False, canopy_colour=(0.19, 0.245, 0.235),
                *, speed=0.5, direction="up", seed=27, lights=0.0):
    """Build an exit. Escalator speed is in m/s on the incline at the scene FPS."""
    if not isfinite(stair_width) or stair_width < 1.2:
        raise ValueError("Stair width must be at least 1.2 m")
    if type(steps) is not int or steps < 18:
        raise ValueError("Use at least 18 whole stairs to clear the buried passage")
    if len(canopy_colour) != 3 or not all(0 <= c <= 1 for c in canopy_colour):
        raise ValueError("Canopy colour must be a linear RGB triple in [0, 1]")
    if escalator and (not isfinite(speed) or speed <= 0 or direction not in {"up", "down"}):
        raise ValueError("Escalator needs a positive speed in m/s and direction 'up' or 'down'")
    if not 0 <= lights <= 1:
        raise ValueError("Lighting master must be in [0, 1]")
    root = root_empty("Subway exit | stairs and escalator" if escalator else "Subway exit | stairs")
    m = finishes()
    paint = solid(f"canopy {tuple(canopy_colour)!s}", canopy_colour, 0.34, 0.58)
    left = -stair_width / 2
    stair_right = stair_width / 2
    extra = 1.52 if escalator else 0
    right = stair_right + extra
    run, drop = steps * TREAD + MID_LANDING, steps * RISER
    roof_end = max(5.80, 2.70 * run / drop)
    lane_left = stair_right + 0.095
    escalator_entry = escalator_warning_width((lane_left + right) / 2) if escalator else None
    # Same span as the "Escalator grooved landing plate" in escalator_lane (width - 0.19, centred).
    plate = (lane_left + 0.095, right - 0.095) if escalator else None
    exit_apron(root, left, right, stair_right, m, seed, escalator_entry, plate)
    treads, handrails = staircase(root, left, stair_right, steps, steps // 2, m, seed)
    underground(root, left, right, roof_end, run, drop, m)
    subway_canopy(root, left, right, roof_end, paint, m)
    exit_pylon(root, left - 0.77, -0.66, m)
    if escalator:
        escalator_lane(root, lane_left, right, run, drop, m, speed, direction, seed)
        for obj in root.children:
            if obj.name.startswith(("Interlocking concrete paver", "Compacted paver bedding", "Threshold drain")):
                xs = [obj.location.x + v.co.x for v in obj.data.vertices]
                ys = [obj.location.y + v.co.y for v in obj.data.vertices]
                assert (max(ys) <= ESC_APPROACH + 1e-6 or max(xs) <= plate[0] + 1e-6
                        or min(xs) >= plate[1] - 1e-6), obj.name
    root["opening_x_min_m"], root["opening_x_max_m"] = left - 0.22, right + 0.22
    root["opening_y_min_m"], root["opening_y_max_m"] = 0.0, roof_end
    root["stair_width_m"], root["stair_count"] = stair_width, len(treads)
    root["total_drop_m"], root["run_with_mid_landing_m"] = drop, run

    measured = [(parts[0].location.y, parts[0].location.z + 0.027) for _, _, parts in treads]
    for i, ((previous_y, previous_z), (y, z)) in enumerate(zip(measured, measured[1:]), 1):
        assert 0.15 <= previous_z - z <= 0.17
        assert abs(y - previous_y - (MID_LANDING if i == steps // 2 else 0) - 0.30) < 1e-5
    assert abs(measured[-1][1] + drop) < 1e-5
    for grip, nominal in handrails:
        radius = grip.data.bevel_depth
        assert 0.032 <= 2 * radius <= 0.038
        line = [(point.co.y, point.co.z) for point in grip.data.splines[0].points[1:-1]]
        for y, z in measured:
            edge_y = y + TREAD / 2
            assert abs(profile_height(line, edge_y) + radius - z - nominal) < 1e-5
        for p, q, floor in ((line[0], line[1], 0.0), (line[-2], line[-1], -drop)):
            assert q[0] - p[0] >= 0.30 and abs(q[1] - p[1]) < 1e-5
            assert abs(q[1] + radius - floor - nominal) < 1e-5
    root["riser_m"], root["tread_m"], root["handrail_m"] = RISER, TREAD, RAIL
    root["lower_handrail_m"], root["handrail_extension_m"] = LOWER_RAIL, RAIL_EXTENSION
    bind_lights(root, lights)
    assert_asset(root)
    return root


def bus_stop_pole(root, x, y, paint, m):
    round_part(root, "Stop pole footing cover", (x, y, 0.043), 0.115, 0.086, m["steel"], 0.007)
    round_part(root, "Separate round stop pole", (x, y, 1.208), 0.047, 2.415, paint, 0.003)
    frame = solid("bus pole blue green", (0.027, 0.25, 0.26), 0.38, 0.39)
    white = solid("blank stop sign enamel", (0.83, 0.86, 0.82), 0.33)
    box(root, "Blank stop sign frame", (x, y, 2.28), (0.455, 0.104, 0.529), frame, 0.032)
    for direction in (-1, 1):
        box(root, "Blank stop sign enamel insert", (x, y + direction * 0.056, 2.24),
            (0.387, 0.009, 0.357), white, 0.014)


def bus_bench(root, x, y, width, m, timber):
    for leg in (x - width * 0.34, x + width * 0.34):
        beam(root, "Bench inverted steel support", (leg, y - 0.10, 0.06), (leg, y + 0.035, 0.418), 0.047, 0.057, m["dark"])
        box(root, "Bench foot plate", (leg, y - 0.10, 0.028), (0.136, 0.101, 0.053), m["steel"])
        box(root, "Bench seat cross rail", (leg, y, 0.408), (0.07, 0.47, 0.052), m["dark"])
        box(root, "Bench back support", (leg, y + 0.204, 0.57), (0.04, 0.051, 0.38), m["dark"])
    finish, label = (m["wood"], "timber") if timber else (m["steel"], "stainless")
    for i in range(5):
        box(root, f"Seat {label} slat", (x, y + (i - 2) * 0.087, 0.454), (width, 0.079, 0.038), finish, 0.006)
    for z in (0.62, 0.704):
        box(root, f"Backrest {label} slat", (x, y + 0.184, z), (width, 0.031, 0.067), finish, 0.006)


def bus_information(root, x, y, m, paint):
    board = solid("blank ivory route display", (0.76, 0.77, 0.72), 0.52)
    green = solid("BIS mint LED", (0.10, 0.84, 0.41), 0.41, emission=2.25)
    amber = solid("BIS amber LED", (1, 0.52, 0.036), 0.40, emission=2.0)
    box(root, "BIS roof bracket", (x, y + 0.052, 2.41), (0.58, 0.096, 0.37), m["dark"])
    box(root, "BIS cast aluminum cabinet", (x, y, 2.20), (1.02, 0.128, 0.338), m["dark"], 0.022)
    box(root, "BIS black screen gasket", (x, y - 0.067, 2.20), (0.943, 0.012, 0.253), m["rubber"], 0.008)
    for z in (2.061, 2.339):
        box(root, "BIS recessed horizontal bezel", (x, y - 0.073, z), (0.981, 0.028, 0.027), m["dark"], 0.005)
    for dx in (-0.478, 0.478):
        box(root, "BIS recessed side bezel", (x + dx, y - 0.073, 2.20), (0.024, 0.028, 0.259), m["dark"], 0.004)
    for row in range(3):
        z = 2.271 - row * 0.071
        for offset, length, color in ((-0.349, 0.129, amber), (-0.048, 0.376 - row * 0.045, green),
                                      (0.332, 0.146 - row * 0.022, green)):
            box(root, "BIS abstract illuminated bar", (x + offset, y - 0.074, z),
                (length, 0.003, 0.014), color, 0.0012)
    for dx in (-0.27, 0.27):
        box(root, "Route map suspension upright", (x + dx, y + 0.032, 1.865), (0.042, 0.064, 1.34), paint, 0.003)
        box(root, "Route map stand-off", (x + dx, y + 0.025, 1.44), (0.052, 0.15, 0.65), m["steel"], 0.004)
    box(root, "Blank route map housing", (x, y - 0.045, 1.44), (0.782, 0.081, 0.753), paint, 0.013)
    box(root, "Blank route map insert", (x, y - 0.089, 1.425), (0.713, 0.008, 0.645), board, 0.004)


def bus_doors(root, lo, hi, y, m, paint):
    center = (lo + hi) / 2
    door_lo, door_hi = center - 0.66, center + 0.66
    track_y = y + 0.142
    travel = min(door_lo - lo, hi - door_hi) - 0.008
    box(root, "Automatic door operator housing", (center, y + 0.040, 2.29),
        (hi - lo, 0.30, 0.185), paint, 0.013)
    box(root, "Flush stainless door threshold", (center, y + 0.057, 0.006), (1.40, 0.30, 0.018), m["steel"], 0.003)
    box(root, "Automatic door overhead rail", (center, track_y, 2.186), (hi - lo - 0.08, 0.08, 0.024), m["steel"], 0.003)
    for a, b in ((lo, door_lo), (door_hi, hi)):
        bus_glazing(root, a, b, y, 0.085, 2.42, m, paint, "Smart front fixed glazing")
    for sign, a, b in ((-1, door_lo, center - 0.009), (1, center + 0.009, door_hi)):
        leaf = part(root, "Left sliding door" if sign < 0 else "Right sliding door", None)
        leaf.empty_display_size = 0.06
        leaf["travel_m"] = sign * travel
        leaf.location.x = sign * travel * root["door_open"]
        bus_glazing(leaf, a, b, track_y, 0.042, 2.18, m, paint, "Sliding door leaf")
        x = center + sign * 0.115
        rail(leaf, "Door pull handle", [(x, track_y - 0.021, 0.95), (x, track_y - 0.081, 0.95),
             (x, track_y - 0.081, 1.30), (x, track_y - 0.021, 1.30)], 0.012, m["steel"])
        kitparts.driver(leaf, "location", root, ("door_open",), f"min(max(door_open, 0), 1) * {sign * travel:.9f}", 0)
    sensor = solid("entry sensor indicator", (0.08, 0.39, 0.27), 0.37, emission=1.1)
    box(root, "Automatic-door sensor with dark window", (center, y - 0.117, 2.32), (0.133, 0.041, 0.044), m["rubber"])
    box(root, "Automatic-door sensor light", (center, y - 0.139, 2.32), (0.023, 0.006, 0.008), sensor, 0.001)


def animate_doors(root, frames):
    """Set the opening curve of one smart shelter from (frame, 0..1) pairs."""
    if "door_open" not in root:
        raise ValueError("Automatic doors belong to a smart shelter")
    keys = sorted(frames)
    if (not keys or any(not isfinite(frame) or not 0 <= amount <= 1 for frame, amount in keys)
            or any(a[0] == b[0] for a, b in zip(keys, keys[1:]))):
        raise ValueError("Door keys need distinct finite frames and fractions in [0, 1]")
    set_keys(action_curve(root, '["door_open"]'), keys, "BEZIER")
    scene = bpy.context.scene
    scene.frame_set(scene.frame_current, subframe=scene.frame_subframe)
    return root


def bus_glazing(root, lo, hi, y, z0, z1, m, paint, name):
    for x in (lo + 0.022, hi - 0.022):
        box(root, f"{name} jamb extrusion", (x, y, (z0 + z1) / 2), (0.038, 0.069, z1 - z0), paint, 0.003)
    for z in (z0 + 0.019, z1 - 0.019):
        box(root, f"{name} horizontal extrusion", ((lo + hi) / 2, y, z), (hi - lo - 0.005, 0.069, 0.037), paint, 0.003)
    pane(root, f"{name} glass pane", [(lo + 0.027, y, z0 + 0.027), (hi - 0.027, y, z0 + 0.027),
         (hi - 0.027, y, z1 - 0.027), (lo + 0.027, y, z1 - 0.027)], m["glass"])


def climate_unit(root, x, y, bottom, m):
    enamel = solid("HVAC ivory molded cover", (0.69, 0.70, 0.67), 0.46)
    box(root, "HVAC cassette inside ceiling plenum", (x, y, bottom + 0.091), (0.75, 0.71, 0.168), enamel, 0.015)
    box(root, "Ceiling HVAC air return recess", (x, y, bottom + 0.009), (0.50, 0.48, 0.009), m["dark"], 0.005)
    for dx in (-0.322, 0.322):
        box(root, "Flush HVAC side trim molding", (x + dx, y, bottom + 0.005), (0.121, 0.72, 0.012), enamel, 0.004)
    for dy in (-0.302, 0.302):
        box(root, "Flush HVAC end trim molding", (x, y + dy, bottom + 0.005), (0.524, 0.116, 0.012), enamel, 0.004)
    for i in range(13):
        box(root, "HVAC air return grille louver", (x, y + (i - 6) * 0.034, bottom + 0.001),
            (0.48, 0.015, 0.007), enamel, 0.001)
    for offset in (-0.285, 0.285):
        box(root, "HVAC air outlet diffuser", (x + offset, y, bottom - 0.002),
            (0.023, 0.47, 0.004), m["dark"], 0.002)


def bus_shelter(bays=2, smart=False, *, doors_open=None, lights=0.0, curb=2.0, guide=0.0, seed=27, **legacy):
    """Build a 2.55 m/bay shelter. The front, bus and pole face -Y.

    Buses keep right, so they run toward -X; the stop pole and boarding point are at the -X end.
    curb is the distance from the shelter origin to the back edge of the curb (the dot strip
    starts there). The boarding position is one row of dot blocks along the curb (도로 지침 그림 4.31,
    a narrow sidewalk). On a wide sidewalk pass guide, the length (a multiple of 0.3 m) of a one-block
    line from the row past the shelter to the walking line, beside the pole (그림 4.30)."""
    if type(bays) is not int or bays < 1:
        raise ValueError("Shelter needs at least one whole bay")
    if not isfinite(curb) or curb < 1.30 + WARNING_DEPTH or guide < 0 or abs(round(guide / TILE) * TILE - guide) > 1e-6:
        raise ValueError("curb must leave the strip clear of the shelter front; guide is whole 0.3 m rows")
    if legacy:
        if legacy.keys() != {"open"} or doors_open is not None:
            raise TypeError("Use doors_open=; open= is its deprecated alias")
        warnings.warn("bus_shelter(open=...) is deprecated; use doors_open=...", DeprecationWarning, stacklevel=2)
        doors_open = legacy["open"]
    if doors_open is None:
        doors_open = 0.0
    if not 0 <= doors_open <= 1:
        raise ValueError("Door opening must be in [0, 1]")
    if not 0 <= lights <= 1:
        raise ValueError("Lighting master must be in [0, 1]")
    root = root_empty("Bus shelter | enclosed smart" if smart else "Bus shelter | roadside")
    if smart:
        root["door_open"] = float(doors_open)
        root.id_properties_ui("door_open").update(min=0, max=1, soft_min=0, soft_max=1)
    m = finishes()
    paint = solid("smart shelter anodized charcoal" if smart else "bus shelter anodized green grey",
                  (0.080, 0.093, 0.10) if smart else (0.13, 0.169, 0.16), 0.39, 0.52)
    accent = solid("Seongdong-inspired crimson rim", (0.35, 0.028, 0.038), 0.46, 0.30)
    length = 2.55 * bays
    left, right = -length / 2, length / 2
    front, back = (-1.10 if smart else -0.69), 0.86
    roof_back, roof_front = 1.105, -1.24
    head_bottom = ROOF_HEIGHT - 0.23
    positions = [left + i * 2.55 for i in range(bays + 1)]
    hvac_x, hvac_y, hvac_bottom = left + (1.275 if bays == 1 else 3.825), -0.08, head_bottom - 0.005
    for x in positions:
        box(root, "Back structural post", (x, back, head_bottom / 2), (0.098, 0.118, head_bottom), paint, 0.012)
        box(root, "Stainless base shoe", (x, back, 0.055), (0.169, 0.176, 0.11), m["steel"], 0.006)
        beam(root, "Under-roof transverse rib", (x, roof_front + 0.09, head_bottom + 0.04),
             (x, roof_back - 0.04, head_bottom + 0.04), 0.083, 0.127, paint)
    for x in (left, right):
        box(root, "Front windscreen post", (x, front, head_bottom / 2), (0.068, 0.084, head_bottom), paint, 0.009)
        for z in (0.20, 2.45):
            box(root, "Side glazing channel", (x, (front + back) / 2, z), (0.061, back - front, 0.054), paint, 0.004)
        pane(root, "Side tempered safety glass", [(x, front + 0.024, 0.195), (x, back - 0.029, 0.195),
             (x, back - 0.029, 2.466), (x, front + 0.024, 2.466)], m["glass"])
        band = solid("frosted grey glass safety band", (0.43, 0.46, 0.44), 0.57)
        box(root, "Side-pane visibility stripe", (x - 0.002, (front + back) / 2, 1.14), (0.009, back - front - 0.102, 0.019), band, 0.001)
    for i, (a, b) in enumerate(zip(positions, positions[1:])):
        bus_glazing(root, a + 0.047, b - 0.047, back, 0.19, 2.51, m, paint, "Back shelter glazing")
        center = (a + b) / 2
        box(root, "Blank stop-name band along rear glass", (center, back - 0.041, 2.392),
            (b - a - 0.153, 0.075, 0.165), paint, 0.006)
        box(root, "Formed roof cassette", (center, (roof_front + roof_back) / 2, ROOF_HEIGHT - 0.09),
            (b - a - 0.008, roof_back - roof_front, 0.18), paint, 0.03)
        if smart:
            soffit = solid("smart shelter light satin soffit", (0.46, 0.48, 0.47), 0.52, 0.28)
            x0, x1, y0, y1 = a + 0.057, b - 0.057, -1.052, 0.852
            areas = [(x0, x1, y0, y1)]
            if a < hvac_x < b:
                lo, hi = hvac_x - 0.376, hvac_x + 0.376
                front_cut, rear_cut = hvac_y - 0.345, hvac_y + 0.345
                areas = [(x0, lo, y0, y1), (hi, x1, y0, y1),
                         (lo, hi, y0, front_cut), (lo, hi, rear_cut, y1)]
            for xa, xb, ya, yb in areas:
                box(root, "Smart ceiling plenum soffit panel", ((xa + xb) / 2, (ya + yb) / 2, hvac_bottom + 0.014),
                    (xb - xa - 0.002, yb - ya - 0.002, 0.029), soffit, 0.002)
        else:
            box(root, "Under-roof aluminum soffit panel", (center, -0.10, head_bottom + 0.017),
                (b - a - 0.115, 1.91, 0.047), m["steel"], 0.012)
        box(root, "Recessed shelter linear light body", (center, -0.56, head_bottom - 0.017),
            (2.09, 0.125, 0.042), m["dark"], 0.005)
        box(root, "Recessed shelter opal diffuser", (center, -0.56, head_bottom - 0.043),
            (1.98, 0.064, 0.014), m["light"], 0.003)
        if not smart:
            for slat in range(11):
                box(root, "Soffit rib", (center, 0.04 + slat * 0.077, head_bottom - 0.011),
                    (b - a - 0.12, 0.030, 0.019), paint, 0.002)
        if i != 0 or bays == 1:
            bus_bench(root, center + (0.48 if bays == 1 else 0), 0.42, 1.15 if bays == 1 else 2.06, m, smart)
    rim = accent if smart else paint
    for y in (roof_front, roof_back):
        box(root, "Continuous roof edge fascia", (0, y, ROOF_HEIGHT - 0.135), (length + 0.28, 0.115, 0.198), rim, 0.028)
    for x in (left - 0.09, right + 0.09):
        box(root, "Formed roof end trim", (x, (roof_front + roof_back) / 2, ROOF_HEIGHT - 0.135),
            (0.114, roof_back - roof_front, 0.198), rim, 0.021)
    bus_information(root, left + (0.61 if bays == 1 else 0.76), 0.65, m, paint)
    # Boarding position (도로 지침 그림 4.30·4.31, 별표1 2.버.3)): one dot row along the curb for the
    # shelter length; on a wide sidewalk a one-block line leads in beside the pole, capped by a dot block.
    # The line keeps 20 cm clear of the pole footing and the shelter side (4.6.5 나 3)).
    line = (left - 0.95, left - 0.95 + GUIDE_WIDTH)
    pole_x = line[0] - 0.205 - 0.115
    bus_stop_pole(root, pole_x, -0.97, paint, m)
    kerb = -curb
    strip = (line[0] if guide else left, right, kerb, kerb + WARNING_DEPTH)
    tactile_field(root, *strip, "dots", 0, seed, anchor="left")
    assert_tactile_area(root, "dots", *strip, "boarding strip")
    assert strip[3] <= front - 0.20 and abs(strip[3] - strip[2] - WARNING_DEPTH) < 1e-9 and strip[1] == right
    if guide:
        y0, y1 = strip[3], strip[3] + guide
        tactile_field(root, *line, y0, y1, "bars", 0, seed)
        tactile_field(root, *line, y1, y1 + TILE, "dots", 0, seed)
        assert_tactile_area(root, "bars", *line, y0, y1, "boarding guide")
        assert_tactile_area(root, "dots", *line, y1, y1 + TILE, "guide end")
        assert abs(line[1] - line[0] - GUIDE_WIDTH) < 1e-9
        assert line[0] - (pole_x + 0.115) >= 0.20 - 1e-9 and left - line[1] >= 0.20
    root["boarding_x_m"], root["curb_y_m"] = sum(line) / 2 if guide else left + 0.3, kerb
    if smart:
        for i, (a, b) in enumerate(zip(positions, positions[1:])):
            if i == 0:
                bus_doors(root, a + 0.031, b - 0.024, front, m, paint)
            else:
                bus_glazing(root, a + 0.024, b - 0.030, front, 0.087, 2.47, m, paint, "Smart front fixed glazing")
        # Toe plates close the floor gap on the sides and the rear.
        for x in (left, right):
            box(root, "Smart shelter side sill", (x, (front + back) / 2, 0.098),
                (0.072, back - front, 0.196), paint, 0.004)
        box(root, "Smart shelter rear sill", (0, back, 0.098), (length, 0.07, 0.196), paint, 0.004)
        climate_unit(root, hvac_x, hvac_y, hvac_bottom, m)
        panel = solid("smart shelter turquoise side accent", (0.036, 0.20, 0.37), 0.43, 0.22)
        box(root, "Blank smart shelter corner panel", (left + 0.169, front - 0.028, 1.25), (0.255, 0.07, 2.38), panel, 0.011)
        box(root, "Smart shelter glazed front transom", (0, front, 2.488), (length - 0.09, 0.085, 0.17), paint, 0.005)
        door_center = (positions[0] + 0.031 + positions[1] - 0.024) / 2
        for lo, hi in ((left + 0.054, door_center - 0.70), (door_center + 0.70, right - 0.054)):
            box(root, "Smart shelter blue toe trim", ((lo + hi) / 2, front, 0.041),
                (hi - lo, 0.055, 0.073), panel, 0.005)
        deck = solid("smart charcoal wood flooring", (0.155, 0.112, 0.079), 0.64, grain=(60, 0.33, 0.0014))
        for i in range(ceil((length - 0.124) / 0.122)):
            lo = left + 0.061 + i * 0.122
            hi = min(lo + 0.119, right - 0.061)
            if hi > lo + 0.003:
                box(root, "Smart shelter floor plank", ((lo + hi) / 2, (front + back) / 2, 0.001),
                    (hi - lo, back - front - 0.075, 0.014), deck, 0.002)
    roof_top = max(obj.location.z + max(v.co.z for v in obj.data.vertices)
                   for obj in root.children if obj.name.startswith("Formed roof cassette"))
    assert 2.60 <= roof_top <= 2.90
    root["roof_height_m"], root["bay_count"], root["bay_pitch_m"] = roof_top, bays, 2.55
    bind_lights(root, lights)
    assert_asset(root)
    return root


def assert_asset(root):
    objects = root.users_collection[0].objects
    descendants = set(root.children_recursive)
    assert root.type == "EMPTY" and root.parent is None and len(objects) > 1
    for obj in objects:
        if obj != root:
            assert obj in descendants, obj.name
            assert obj.type in {"EMPTY", "MESH", "CURVE", "LIGHT"}, obj.name


def preview_tree(root, x, y, seed):
    rng = random.Random(seed)
    bark = solid("preview plane tree bark", (0.16, 0.124, 0.078), 0.93, grain=(13, 0.53, 0.010))
    greens = [solid(f"preview leaf {i}", rgb, 0.86) for i, rgb in enumerate(
        [(0.061, 0.105, 0.029), (0.116, 0.183, 0.046), (0.146, 0.212, 0.052), (0.088, 0.145, 0.031)])]
    tip = (x + 0.16, y + 0.02, 2.35)
    trunk = round_part(root, "Preview tree trunk", (x + 0.08, y + 0.01, 1.18), 0.145, 2.36, bark,
                       bevel=0.014, sides=10, top_radius=0.075)
    trunk.rotation_euler.y = 0.068
    for i in range(8):
        angle = i * (pi * (3 - 5 ** 0.5))
        radius, z = rng.uniform(0.56, 1.22), rng.uniform(3.10, 4.57)
        center = (x + radius * cos(angle), y + radius * sin(angle), z)
        rail(root, "Preview tree branch", [tip, (x + 0.42 * cos(angle), y + 0.42 * sin(angle), 2.94), center],
             rng.uniform(0.023, 0.042), bark)
        verts, faces, shades = [], [], []
        for _ in range(600):
            while True:
                u, v, w = (rng.uniform(-1, 1) for _ in range(3))
                if u * u + v * v + w * w < 1:
                    break
            a, b, c = center[0] + 1.09 * u, center[1] + 1.0 * v, z + 0.76 * w
            angle = rng.uniform(0, 2 * pi)
            length, width = rng.uniform(0.045, 0.12), rng.uniform(0.029, 0.058)
            dx, dy = cos(angle) * length, sin(angle) * length
            wx, wy = -sin(angle) * width, cos(angle) * width
            faces.append(tuple(range(len(verts), len(verts) + 4)))
            verts.extend(((a - dx, b - dy, c), (a + wx, b + wy, c + width * 0.5),
                          (a + dx, b + dy, c + width * rng.uniform(-1, 1)), (a - wx, b - wy, c + width * 0.32)))
            shades.append(rng.randrange(len(greens)))
        foliage = mesh(root, "Preview tree leaf cluster", verts, faces, greens[0])
        for green in greens[1:]:
            foliage.data.materials.append(green)
        foliage.data.polygons.foreach_set("material_index", shades)


def context_pavers(root, x0, x1, y0, y1, material):
    box(root, "Preview sidewalk field", ((x0 + x1) / 2, (y0 + y1) / 2, -0.089),
        (x1 - x0, y1 - y0, 0.177), material, 0)


def context_paver_material():
    mat = solid("preview running bond pavers", (0.31, 0.30, 0.28), 0.89)
    nodes, links = mat.node_tree.nodes, mat.node_tree.links
    shader = kitparts.node(mat.node_tree, "ShaderNodeBsdfPrincipled")
    pattern = nodes.new("ShaderNodeTexBrick")
    position = nodes.new("ShaderNodeNewGeometry")
    links.new(position.outputs["Position"], pattern.inputs["Vector"])
    pattern.inputs["Scale"].default_value = 1
    pattern.inputs["Brick Width"].default_value = 0.20
    pattern.inputs["Row Height"].default_value = 0.10
    pattern.inputs["Mortar Size"].default_value = 0.003
    pattern.inputs["Mortar Smooth"].default_value = 0.0018
    pattern.inputs["Color1"].default_value = (0.29, 0.28, 0.26, 1)
    pattern.inputs["Color2"].default_value = (0.34, 0.33, 0.30, 1)
    pattern.inputs["Mortar"].default_value = (0.14, 0.132, 0.119, 1)
    pattern.offset = 0.5
    pattern.offset_frequency = 2
    links.new(pattern.outputs["Color"], shader.inputs["Base Color"])
    bump = nodes.new("ShaderNodeBump")
    bump.inputs["Distance"].default_value = 0.003
    bump.inputs["Strength"].default_value = 0.32
    bump.invert = True
    links.new(pattern.outputs["Fac"], bump.inputs["Height"])
    links.new(bump.outputs[0], shader.inputs["Normal"])
    return mat


def showcase_context(exits):
    root = root_empty("Showcase | preview surroundings")
    m = finishes()
    asphalt = solid("coarse dark asphalt", (0.063, 0.066, 0.071), 0.97, grain=(108, 0.51, 0.004))
    concrete = solid("warm preview concrete", (0.35, 0.333, 0.30), 0.85, grain=(77, 0.28, 0.0024))
    soil = solid("street tree bed soil", (0.107, 0.080, 0.049), 0.98, grain=(38, 0.68, 0.010))
    brick = solid("preview cream apartment cladding", (0.52, 0.493, 0.426), 0.83, grain=(76, 0.25, 0.0017))
    white = solid("worn road marking", (0.54, 0.55, 0.53), 0.86, grain=(91, 0.44, 0.001))
    pavers = context_paver_material()
    box(root, "Road bed", (2, -9.78, -0.31), (67, 14.66, 0.27), asphalt, 0)
    for x in range(-28, 34, 3):
        box(root, "Road lane paint dash", (x, -5.97, -0.173), (1.73, 0.113, 0.003), white, 0.001)
    curb_y = -2.43
    for k in range(67):
        box(root, "Showcase curb granite segment", (-29.5 + k * 0.95, curb_y, -0.10), (0.945, 0.158, 0.20), m["stone"])
    context_pavers(root, -25, 25, curb_y + 0.080, -1.8, pavers)
    start = -25
    for asset in exits:
        x = asset.location.x
        a, b = asset["opening_x_min_m"], asset["opening_x_max_m"]
        context_pavers(root, start, x + a - 0.22, -1.8, 7.0, pavers)
        # Small surface patches alongside the apron and glass plinth.
        context_pavers(root, x + a - 0.22, x + a, 0, 7.0, pavers)
        context_pavers(root, x + b, x + b + 0.22, 0, 7.0, pavers)
        # Keep the pylon base on paving and the stair aperture clear.
        context_pavers(root, x + a, x + b, asset["opening_y_max_m"], 7.0, pavers)
        start = x + b + 0.22
    context_pavers(root, start, 25, -1.8, 7.0, pavers)
    # Set-back apartment frontage gives glass and brushed metal an outdoor reflection.
    box(root, "Planting strip top", (2, 8.11, 0.043), (53, 2.20, 0.12), soil, 0.006)
    for i in range(53):
        x = i - 24
        box(root, "Roadside planting strip granite front", (x, 7.06, 0.157), (0.991, 0.14, 0.314), m["stone"], 0.009)
    for x, shift in ((-23.4, 0.04), (-16.9, 0.32), (-10.4, -0.15), (-3.1, 0.3), (5.6, 0), (11.4, -0.33), (18.6, 0.1), (25.4, 0.2)):
        preview_tree(root, x, 8.12 + shift, int(x * 10))
    for x in range(-28, 35, 7):
        box(root, "Preview apartment wall", (x, 13.1, 3.0), (6.82, 2.8, 6.0), brick, 0.022)
        box(root, "Preview apartment grey stone plinth", (x, 11.67, 0.53), (6.82, 0.10, 1.06), concrete, 0.006)
        for dx in (-2.34, 0, 2.34):
            for z in (1.91, 4.55):
                box(root, "Preview window recessed surround", (x + dx, 11.66, z), (1.73, 0.14, 1.36), m["pale"], 0.011)
                box(root, "Preview window dark sash", (x + dx, 11.56, z), (1.58, 0.08, 1.22), m["dark"], 0.013)
                box(root, "Preview window vertical mullion", (x + dx - 0.26, 11.51, z), (0.046, 0.037, 1.20), m["steel"], 0.004)
    return root


def camera(root, name, pos, target, lens):
    data = bpy.data.cameras.new(name)
    data.lens = lens
    data.clip_start = 0.035
    obj = part(root, name, data)
    obj.location = pos
    obj.rotation_euler = kitparts.look_along(Vector(target) - Vector(pos))
    return obj


def setup_preview(scene):
    scene.unit_settings.system = "METRIC"
    scene.unit_settings.scale_length = 1.0
    kitparts.cpu_stills(scene, 16)
    scene.cycles.max_bounces = 5
    scene.cycles.transparent_max_bounces = 12
    scene.view_settings.view_transform = "Khronos PBR Neutral"
    assert scene.render.engine == "CYCLES" and scene.cycles.device == "CPU"

    root = root_empty("Showcase | lighting and cameras")
    world, nodes, links = kitparts.world("Clear afternoon sky")
    coords = nodes.new("ShaderNodeTexCoord")
    axis = nodes.new("ShaderNodeSeparateXYZ")
    links.new(coords.outputs["Normal"], axis.inputs[0])
    gradient = nodes.new("ShaderNodeValToRGB")
    gradient.color_ramp.elements[0].position = 0
    gradient.color_ramp.elements[0].color = (0.75, 0.80, 0.91, 1)
    gradient.color_ramp.elements[1].position = 0.85
    gradient.color_ramp.elements[1].color = (0.23, 0.43, 0.77, 1)
    links.new(axis.outputs["Z"], gradient.inputs["Fac"])
    background = nodes.new("ShaderNodeBackground")
    background.inputs["Strength"].default_value = 0.65
    links.new(gradient.outputs[0], background.inputs["Color"])
    output = nodes.new("ShaderNodeOutputWorld")
    links.new(background.outputs[0], output.inputs["Surface"])
    scene.world = world
    sun = bpy.data.lights.new("Afternoon sun", "SUN")
    sun.energy, sun.angle, sun.color = 2.10, 0.070, (1.0, 0.93, 0.83)
    lamp = part(root, "Afternoon sun", sun)
    lamp.rotation_euler = kitparts.look_along((0.46, 0.51, -0.74))
    return root


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--escalator-preview", action="store_true", help="Render 48 CPU frames at 480x270")
    opts = parser.parse_args(kitparts.script_args())
    if opts.out.suffix.lower() != ".blend":
        parser.error("--out must end in .blend")
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.name = "Korean street furniture kit"
    scene.render.fps, scene.render.fps_base = 24, 1.0
    studio = setup_preview(scene)
    stair = subway_exit()
    stair.location.x = -15.0
    escalator = subway_exit(escalator=True, canopy_colour=(0.13, 0.20, 0.19))
    escalator.location.x = -6.1
    # Shelter origin 2.0 m (default curb=) behind the showcase curb's back edge at y=-2.351.
    bus = bus_shelter(guide=2.4)  # the showcase sidewalk is wide: the line reaches behind the shelter
    bus.location = (4.0, -0.351, 0)
    smart = bus_shelter(bays=2, smart=True)
    smart.location = (13.2, -0.351, 0)
    animate_doors(smart, [(1, 0), (9, 0), (25, 1), (41, 1), (57, 0)])
    walk = sidewalk(4.5, 2.2)
    walk.location = (27.34, -1.25, 0)
    for kind, x in (("stainless", -19.2), ("stone", -17.7)):
        post = bollard(kind, warning=True)
        post.location = (x, -2.13, 0)
        assert_asset(post)
    assert_asset(walk)
    showcase_context((stair, escalator))
    views = {
        "exit_street": camera(studio, "Exit from street", (-20.6, -7.55, 2.29), (-15.28, 1.52, 1.08), 45),
        "exit_stairs": camera(studio, "Stairs and escalator descent", (-5.65, -1.65, 1.68), (-5.40, 4.70, -0.51), 21),
        "bus_shelter": camera(studio, "Open shelter and BIS", (0.12, -7.82, 2.13), (4.22, -0.46, 1.41), 40),
        "smart_shelter": camera(studio, "Glass enclosure and sliding door", (9.55, -7.73, 1.64), (13.45, -0.32, 1.41), 38),
        "tactile": camera(studio, "Tactile dots and guide ribs", (-15.05, -1.95, 0.62), (-16.05, -0.95, 0.02), 37),
        "exit_plan": camera(studio, "Exit approach from above", (-5.4, -5.6, 7.4), (-5.45, -0.75, 0), 26),
        "stair_bottom": camera(studio, "Stair foot warning row", (-14.85, 10.6, -3.75), (-15.0, 12.47, -5.56), 29),
        "escalator_entry": camera(studio, "Escalator entry warning field", (-3.9, -2.5, 2.3), (-4.15, 0.2, -0.5), 24),
        "bus_tactile": camera(studio, "Boarding strip and guide from above", (1.6, -7.9, 5.6), (2.55, -1.4, 0), 27),
    }
    motion_view = camera(studio, "Escalator tread and belt motion", (-3.95, -1.45, 1.74), (-4.0, 2.88, -0.82), 25)
    scene.camera = camera(studio, "Kit overview", (0.5, -37.4, 22.1), (3.8, 1.5, 0.5), 27)
    scene.frame_set(1)
    assert all(obj.type != "FONT" for obj in scene.objects)
    print(f"CHECK subway: {stair['stair_count']} steps, rise {stair['riser_m']:.2f} m, tread {stair['tread_m']:.2f} m, "
          f"rail {stair['handrail_m']:.2f} m, drop {stair['total_drop_m']:.2f} m, run {stair['run_with_mid_landing_m']:.2f} m")
    print(f"CHECK shelter: roof {bus['roof_height_m']:.2f} m, smart roof {smart['roof_height_m']:.2f} m; "
          f"all asset parts parented, zero FONT objects, CPU / {scene.render.threads} threads / {scene.cycles.samples} samples")
    output = kitparts.save(opts.out)
    folder = output.parent / "check"
    if opts.check:
        folder.mkdir(exist_ok=True)
        for slug, view in views.items():
            set_lights(escalator, 0.45 if slug == "exit_stairs" else 0.0)
            set_lights(stair, 0.64 if slug == "stair_bottom" else 0.0)
            scene.frame_set(25 if slug == "smart_shelter" else 1)
            scene.camera = view
            scene.render.filepath = str(folder / f"street_{slug}.png")
            bpy.ops.render.render(write_still=True)
        scene.camera = motion_view
        set_lights(escalator, 0.45)
        for frame in (1, 9, 17):
            scene.frame_set(frame)
            scene.render.filepath = str(folder / f"street_escalator_f{frame:03}.png")
            bpy.ops.render.render(write_still=True)
    if opts.escalator_preview:
        frames_dir = folder / "escalator"
        frames_dir.mkdir(parents=True, exist_ok=True)
        set_lights(escalator, 0.45)
        scene.camera = motion_view
        scene.frame_start, scene.frame_end = 1, 48
        scene.render.resolution_x, scene.render.resolution_y = 480, 270
        scene.render.use_persistent_data = True
        scene.cycles.samples = 8
        scene.render.filepath = str(frames_dir / "frame_")
        bpy.ops.render.render(animation=True)


if __name__ == "__main__":
    main()
