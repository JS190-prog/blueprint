"""Procedural Korean commuter EMU. Dimensions are metres and the leading cab faces +X.

    blender -b -P tools/korean_emu.py -- --cars 4 --out ~/.blueprint/kit/korean_emu.blend --check

Use build_train() from a Blender scene or append the Korean EMU collection.
The root is at the centre of the consist, on the top-of-rail plane (Z=0).
"""

import argparse
from math import cos, isfinite, pi, sin, sqrt
import os
from pathlib import Path
from random import Random
import sys

import bmesh
import bpy
from mathutils import Matrix, Vector

if os.path.dirname(os.path.abspath(__file__)) not in sys.path:  # kitparts sits beside this file
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kitparts  # noqa: E402


PITCH = 20.0                  # mating coupler faces, not the length of the shell
HALF_END = 9.75
HALF_WIDTH = 1.56
ROOF_Z = 3.80
FLOOR_Z = 1.15
CONTACT_Z = 5.20
TREAD_RADIUS = 0.43
GAUGE = 1.435
RAIL_HEAD = 0.070
RAIL_Y = (GAUGE + RAIL_HEAD) / 2
DOORS = (-6.52, -2.17, 2.30, 6.68)
DOOR_WIDTH = 1.32
DOOR_TRAVEL = 0.662
POCKET_LIMIT = DOOR_WIDTH / 2 + DOOR_TRAVEL + 0.036
DEFAULT_BAND = (0.018, 0.085, 0.33)  # scene-linear RGB
DEFAULT_GRIME = 0.38
DEFAULT_OUT = Path.home() / ".blueprint" / "kit" / "korean_emu.blend"


def material(name, rgb, rough=0.45, metal=0.0, coat=0.0, emission=0.0):
    mat, shader = kitparts.material(f"EMU · {name}", (*rgb, 1))
    for key, value in {
        "Base Color": (*rgb, 1), "Roughness": rough, "Metallic": metal,
        "Coat Weight": coat, "Emission Color": (*rgb, 1), "Emission Strength": emission,
    }.items():
        shader.inputs[key].default_value = value
    return mat, shader


def glaze(name, transmission, roughness):
    mat, reflection = material(name, (0.018, 0.035, 0.036), roughness, 0.25)
    return kitparts.thin_glass(mat, transmission, reflection.outputs[0], 1.46)


def weathered_finish(mat, shader, name, finish, grime):
    nodes, links = mat.node_tree.nodes, mat.node_tree.links
    coordinates = nodes.new("ShaderNodeAttribute")
    coordinates.attribute_name = "emu_rest_position"

    def stretched_noise(stretch, detail):
        scale = nodes.new("ShaderNodeVectorMath")
        scale.operation = "MULTIPLY"
        scale.inputs[1].default_value = stretch
        noise = nodes.new("ShaderNodeTexNoise")
        noise.inputs["Scale"].default_value = 1.0
        noise.inputs["Detail"].default_value = detail
        links.new(coordinates.outputs["Vector"], scale.inputs[0])
        links.new(scale.outputs[0], noise.inputs["Vector"])
        return noise.outputs["Fac"]

    steel = name == "Steel"
    rgb, roughness = finish[:2]
    base = nodes.new("ShaderNodeRGB")
    base.outputs[0].default_value = (*rgb, 1.0)
    color = base.outputs[0]
    rough = nodes.new("ShaderNodeMapRange")
    rough.inputs["To Min"].default_value = roughness - 0.042
    rough.inputs["To Max"].default_value = roughness + 0.044
    if steel:
        # Rest coordinates follow the surface when the part moves. Broad,
        # lengthwise streaks supplement the directional BRDF without screen-space noise.
        tangent = nodes.new("ShaderNodeVectorTransform")
        tangent.vector_type = "VECTOR"
        tangent.convert_from, tangent.convert_to = "OBJECT", "WORLD"
        tangent.inputs["Vector"].default_value = (1, 0, 0)
        links.new(tangent.outputs["Vector"], shader.inputs["Tangent"])
        anisotropy = shader.inputs.get("Anisotropic") or shader.inputs["Anisotropic IOR Level"]
        anisotropy.default_value = 0.52
        tint = nodes.new("ShaderNodeMixRGB")
        tint.blend_type = "MULTIPLY"
        tint.inputs[0].default_value = 1.0
        info = nodes.new("ShaderNodeAttribute")
        info.attribute_name = "emu_panel_tone"
        links.new(color, tint.inputs[1])
        links.new(info.outputs["Fac"], tint.inputs[2])
        color = tint.outputs[0]
    links.new(stretched_noise((0.65, 9, 19) if steel else (2.5, 2.5, 3.5), 0.65), rough.inputs["Value"])

    axes = nodes.new("ShaderNodeSeparateXYZ")
    links.new(coordinates.outputs["Vector"], axes.inputs[0])
    height = nodes.new("ShaderNodeMapRange")
    height.interpolation_type = "SMOOTHSTEP"
    height.inputs["From Min"].default_value = 1.10 if steel else 0.25
    height.inputs["From Max"].default_value = 2.17 if steel else 1.46
    height.inputs["To Min"].default_value = grime * (0.79 if steel else 0.93)
    height.inputs["To Max"].default_value = 0.0
    links.new(axes.outputs["Z"], height.inputs["Value"])
    dust = nodes.new("ShaderNodeMapRange")
    dust.inputs["To Min"].default_value = 0.42
    dust.inputs["To Max"].default_value = 1.0
    links.new(stretched_noise((1.7, 2.4, 2.0), 1.25), dust.inputs["Value"])
    mask = nodes.new("ShaderNodeMath")
    mask.operation = "MULTIPLY"
    links.new(height.outputs[0], mask.inputs[0])
    links.new(dust.outputs[0], mask.inputs[1])
    layer = nodes.new("ShaderNodeMixRGB")
    layer.inputs[2].default_value = (0.19, 0.151, 0.115, 1) if steel else (0.29, 0.221, 0.157, 1)
    links.new(mask.outputs[0], layer.inputs[0])
    links.new(color, layer.inputs[1])
    links.new(layer.outputs[0], shader.inputs["Base Color"])
    dusty_roughness = nodes.new("ShaderNodeMath")
    dusty_roughness.operation = "MULTIPLY_ADD"
    dusty_roughness.inputs[1].default_value = 0.30
    links.new(mask.outputs[0], dusty_roughness.inputs[0])
    links.new(rough.outputs[0], dusty_roughness.inputs[2])
    links.new(dusty_roughness.outputs[0], shader.inputs["Roughness"])


def palette(band, root, grime):
    finishes = {
        "Steel": ((0.52, 0.53, 0.54), 0.31, 0.73),
        "Bright trim": ((0.64, 0.65, 0.65), 0.24, 0.70),
        "Dark steel": ((0.125, 0.138, 0.146), 0.40, 0.69),
        "FRP silver": ((0.50, 0.53, 0.55), 0.31, 0.49, 0.22),
        "Line blue": (band, 0.30, 0.23, 0.27),
        "Mask": ((0.018, 0.023, 0.031), 0.26, 0.22, 0.40),
        "Rubber": ((0.027, 0.029, 0.031), 0.70, 0.0),
        "Painted frame": ((0.098, 0.107, 0.109), 0.54, 0.40),
        "Cast steel": ((0.17, 0.15, 0.123), 0.58, 0.57),
        "Wheel tread": ((0.43, 0.42, 0.40), 0.29, 0.87),
        "Underfloor": ((0.18, 0.181, 0.17), 0.53, 0.53),
        "Hose": ((0.042, 0.052, 0.049), 0.62, 0.04),
        "Cable jacket": ((0.119, 0.062, 0.036), 0.57, 0.03),
        "Copper": ((0.20, 0.085, 0.043), 0.39, 0.6),
        "Porcelain": ((0.22, 0.13, 0.085), 0.27, 0.06, 0.3),
        "Interior wall": ((0.61, 0.66, 0.63), 0.44, 0.08),
        "Floor": ((0.143, 0.164, 0.181), 0.77, 0.0),
        "Seat fabric": ((0.104, 0.210, 0.247), 0.83, 0.0),
        "Priority fabric": ((0.28, 0.135, 0.095), 0.83, 0.0),
        "Strap": ((0.51, 0.55, 0.54), 0.42, 0.02),
        "Headlamp": ((0.83, 0.92, 1.0), 0.21, 0.17, 0.30, 8.0),
        "Taillamp": ((0.51, 0.007, 0.003), 0.24, 0.11, 0.30, 4.0),
        "Clear unlit lens": ((0.35, 0.40, 0.44), 0.22, 0.20, 0.40),
        "Red unlit lens": ((0.19, 0.014, 0.014), 0.22, 0.20, 0.40),
        "Display glass": ((0.009, 0.010, 0.011), 0.41, 0.1, 0.15),
        "Display pixels": ((0.046, 0.033, 0.023), 0.48, 0.0, 0.0, 0.11),
        "Display route bar": (band, 0.45, 0.0, 0.0, 0.20),
        "Door pilot lamp": ((0.21, 0.031, 0.006), 0.24, 0.08, 0.24, 2.5),
        "Interior light": ((0.81, 0.92, 0.85), 0.39, 0.0, 0.0, 3.1),
    }
    mats = {}
    for name, finish in finishes.items():
        mat, shader = material(name, *finish)
        mats[name] = mat
        if name in {"Steel", "Painted frame", "Cast steel", "Underfloor", "Dark steel"}:
            weathered_finish(mat, shader, name, finish, grime)
        if len(finish) == 5:
            strength = shader.inputs["Emission Strength"]
            if name == "Door pilot lamp":
                kitparts.driver(strength, "default_value", root, ("lights", "doors_open"),
                                f"{finish[-1]} * lights * (doors_open > 0.001)")
            else:
                kitparts.driver(strength, "default_value", root, ("lights",), f"{finish[-1]} * lights")
    mats["Saloon glass"] = glaze("Saloon glass", (0.56, 0.66, 0.62), 0.17)
    mats["Cab glass"] = glaze("Cab glass", (0.53, 0.64, 0.62), 0.15)
    return mats


class Parts:
    """Create independent objects directly, without scene selection or primitive operators."""

    def __init__(self, collection, mats, mesh_pipes=False):
        self.collection = collection
        self.mats = mats
        self.boxes = {}
        self.created = []
        self.mesh_pipes = mesh_pipes

    def object(self, name, data, parent, at):
        obj = bpy.data.objects.new(name, data)
        self.collection.objects.link(obj)
        obj.parent, obj.location = parent, at
        self.created.append(obj)
        return obj

    def group(self, name, parent=None, at=(0, 0, 0)):
        obj = self.object(name, None, parent, at)
        obj.empty_display_size = 0.2
        return obj

    def mesh(self, name, parent, vertices, faces, finish, at=(0, 0, 0), smooth=False):
        mesh = bpy.data.meshes.new(name)
        mesh.from_pydata(vertices, [], faces)
        mesh.update()
        mesh.materials.append(self.mats[finish])
        if smooth:
            for face in mesh.polygons:
                face.use_smooth = True
        return self.object(name, mesh, parent, at)

    def box(self, name, parent, at, size, finish, bevel=0.012):
        key = tuple(round(axis, 6) for axis in size), finish, bevel
        if key in self.boxes:
            return self.object(name, self.boxes[key], parent, at)
        obj = self.mesh(name, parent, *kitparts.box(size), finish, at)
        if bevel:
            bm = bmesh.new()
            bm.from_mesh(obj.data)
            bmesh.ops.bevel(bm, geom=list(bm.edges), offset=min(bevel, min(size) * 0.45),
                           segments=3, affect="EDGES")
            bm.to_mesh(obj.data)
            bm.free()
        self.boxes[key] = obj.data
        return obj

    def loft(self, name, parent, rings, finish, caps=True, smooth=False, closed=True):
        count = len(rings[0])
        vertices = [point for ring in rings for point in ring]
        faces = []
        for i in range(len(rings) - 1):
            for j in range(count if closed else count - 1):
                a, b = i * count + j, i * count + (j + 1) % count
                faces.append((a, b, b + count, a + count))
        if caps:
            faces.extend((tuple(reversed(range(count))), tuple(range(len(vertices) - count, len(vertices)))))
        obj = self.mesh(name, parent, vertices, faces, finish, smooth=smooth)
        if caps and smooth:
            for face in list(obj.data.polygons)[-2:]:
                face.use_smooth = False
        return obj

    def pipe(self, name, parent, points, radius, finish):
        if self.mesh_pipes:
            rings = kitparts.tube_rings(points, radius, 12, lambda direction: direction.orthogonal().normalized())
            return self.loft(name, parent, rings, finish, smooth=True)
        return self.object(name, kitparts.pipe_curve(name, points, radius, self.mats[finish], 2), parent, (0, 0, 0))

    def rod(self, name, parent, start, end, radius, finish, sides=16):
        axis = Vector(end) - Vector(start)
        transform = axis.to_track_quat("Z", "Y")
        circle = [transform @ Vector((radius * cos(i * 2 * pi / sides), radius * sin(i * 2 * pi / sides), 0))
                  for i in range(sides)]
        rings = [[tuple(Vector(point) + v) for v in circle] for point in (start, end)]
        return self.loft(name, parent, rings, finish, smooth=sides > 8)


def rounded_outline(width, height, radius, segments=6):
    """Counter-clockwise contour in the local panel plane."""
    points = []
    for j, (x, z) in enumerate(((1, 1), (-1, 1), (-1, -1), (1, -1))):
        for i in range(segments + 1):
            a = (j + i / segments) * pi / 2
            points.append((x * (width / 2 - radius) + radius * cos(a),
                           z * (height / 2 - radius) + radius * sin(a)))
    return points


def pane(parts, parent, name, at, width, height, radius, glass="Saloon glass", trim="Bright trim"):
    """A real cut-out with a lapped frame, rubber gasket and single thin pane."""
    x, y, z = at
    side = 1 if y > 0 else -1
    outlines = []
    for inset, depth, r in ((0, 0, 0.014), (0.032, 0.006, radius), (0.055, -0.004, max(radius - 0.018, 0.012))):
        outlines.append([(x + u, y + side * depth, z + v)
                         for u, v in rounded_outline(width - inset * 2, height - inset * 2, r)])
    parts.loft(f"{name} surround", parent, outlines[:2], trim, caps=False)
    parts.loft(f"{name} gasket", parent, outlines[1:], "Rubber", caps=False)
    points = outlines[-1]
    order = tuple(range(len(points)))
    parts.mesh(f"{name} glazing", parent, points, [order[::-1] if side > 0 else order], glass)


def strips(parts, parent, name, lo, hi, bottom, top, thickness, y, finish, panel_index=None):
    if hi - lo > 0.002 and top - bottom > 0.002:
        obj = parts.box(name, parent, ((lo + hi) / 2, y, (bottom + top) / 2),
                        (hi - lo, thickness, top - bottom), finish, bevel=0)
        if panel_index is not None:
            obj["steel_panel_index"] = panel_index
            tone = 0.930 + ((panel_index * 17 + 3) % 11) * 0.0061
            obj.color = (tone, tone, min(1.0, tone + 0.005), 1.0)


def aperture_panel(parts, parent, name, bounds, opening, y, finish, thickness):
    lo, hi, bottom, top = bounds
    left, right, sill, head = opening
    for a, b, c, d in ((lo, left, bottom, top), (right, hi, bottom, top),
                       (left, right, bottom, sill), (left, right, head, top)):
        strips(parts, parent, name, a, b, c, d, thickness, y, finish)


def display_grid(parts, parent, point, width, height):
    vertices, faces = [], []
    columns = 24
    for row in range(4):
        for column in range(columns):
            x = width * ((column + 0.5) / columns - 0.5)
            z = height * (0.29 - row * 0.155)
            start = len(vertices)
            vertices.extend(point(x + .0037 * cos(i * pi / 4), z + .0037 * sin(i * pi / 4)) for i in range(8))
            faces.append(tuple(range(start, start + 8)))
    parts.mesh("Uniform destination dot grid", parent, vertices, faces, "Display pixels")
    bar = [point(width * (i / 16 - .5), z) for z in (-height * .50, -height * .36) for i in range(17)]
    parts.mesh("Destination route-colour bar", parent, bar,
               [(i, i + 1, i + 18, i + 17) for i in range(16)], "Display route bar")


def sliding_door(parts, car, x, side):
    door = parts.group("Passenger double door", car, (x, 0, 0))
    door["door_side"] = side
    y = side * 1.45
    for direction in (-1, 1):
        width = DOOR_WIDTH / 2 - 0.012
        closed = direction * (DOOR_WIDTH / 4 + 0.007)
        leaf = parts.group("Sliding leaf", door, (closed, 0, 0))
        leaf["closed_x"], leaf["travel_x"] = closed, direction * DOOR_TRAVEL
        left, right = -width / 2, width / 2
        split = direction * (width / 2 - 0.20)
        inner = (left, split) if direction == 1 else (split, right)
        outer = (split, right) if direction == 1 else (left, split)
        cx = direction * 0.029
        sill, head, wx = 2.02, 2.93, 0.216
        for (a, b), finish in ((inner, "Line blue"), (outer, "Steel")):
            aperture_panel(parts, leaf, "Door leaf skin", (a, b, 1.17, 3.22),
                           (max(a, cx - wx), min(b, cx + wx), sill, head), y, finish, 0.034)
        pane(parts, leaf, "Door window", (cx, side * 1.470, (sill + head) / 2), 0.456, 0.938, 0.11)
        parts.box("Meeting seal", leaf, (-direction * width / 2, y, 2.195), (0.013, 0.058, 2.052), "Rubber")
        parts.box("Door pull recess", leaf, (-direction * 0.22, side * 1.473, 1.58),
                  (0.039, 0.014, 0.132), "Dark steel", 0.018)
        pocket_width = POCKET_LIMIT - DOOR_WIDTH / 2
        parts.box("Pocket inner liner", door, (direction * (DOOR_WIDTH / 2 + pocket_width / 2), side * 1.376, 2.19),
                  (pocket_width, 0.048, 2.07), "Interior wall", 0.014)
    for dz in (1.139, 3.249):
        parts.box("Pocket sliding guide", door, (0, y, dz), (2 * POCKET_LIMIT, 0.108, 0.035), "Bright trim")
    parts.box("Threshold", door, (0, side * 1.49, 1.14), (1.30, 0.19, 0.038), "Dark steel")
    parts.box("Door lamp housing", door, (0.38, side * 1.565, 3.31), (0.102, 0.025, 0.071), "Rubber", 0.025)
    parts.box("Door indicator", door, (0.38, side * 1.582, 3.31), (0.061, 0.020, 0.038), "Door pilot lamp", 0.016)


def sides(parts, car, cab):
    front = 9.10 if cab else HALF_END
    for side in (-1, 1):
        wall = parts.group("Left bodyside" if side > 0 else "Right bodyside", car)
        y = side * 1.533
        windows = [((a + b) / 2, 2.27, b - a - 2 * (POCKET_LIMIT + 0.045), 0.86, "Saloon window")
                   for a, b in zip(DOORS, DOORS[1:])]
        windows.append((-8.38, 2.24, 0.78, 0.81, "End window"))
        windows.append((8.46, 2.47, 0.65, 1.14, "Driver side window") if cab else
                       (8.50, 2.24, 0.78, 0.81, "End window"))
        openings = [(x - w / 2, x + w / 2, z - h / 2, z + h / 2, (x, z, w, h, name))
                    for x, z, w, h, name in windows]
        openings.extend((x - DOOR_WIDTH / 2, x + DOOR_WIDTH / 2, 1.15, 3.24, None) for x in DOORS)
        cursor = -HALF_END
        for index, (left, right, sill, head, window) in enumerate(sorted(openings)):
            panel = index * 3
            strips(parts, wall, "Stainless pilaster", cursor, left, 1.11, 3.41, 0.054, y, "Steel", panel)
            if window is None:
                x = (left + right) / 2
                strips(parts, wall, "Header stainless", left, x - 0.45, head, 3.41, 0.054, y, "Steel", panel + 1)
                strips(parts, wall, "Blue door stripe header", x - 0.45, x + 0.45, head, 3.41, 0.054, y, "Line blue")
                strips(parts, wall, "Header stainless", x + 0.45, right, head, 3.41, 0.054, y, "Steel", panel + 1)
                strips(parts, wall, "Sill valance", left, right, 1.11, sill, 0.054, y, "Steel", panel + 2)
                for jamb in (left - 0.014, right + 0.014):
                    parts.box("Door jamb", wall, (jamb, side * 1.556, 2.195), (0.043, 0.034, 2.105), "Bright trim")
                sliding_door(parts, car, x, side)
            else:
                x, z, w, h, name = window
                strips(parts, wall, "Stainless apron", left, right, 1.11, sill, 0.054, y, "Steel", panel + 1)
                strips(parts, wall, "Stainless fascia", left, right, head, 3.41, 0.054, y, "Steel", panel + 2)
                pane(parts, wall, name, (x, side * 1.564, z), w + 0.052, h + 0.052, 0.145,
                     "Cab glass" if name.startswith("Driver") else "Saloon glass")
            cursor = right
            if window and index in (2, 4, 6):
                strips(parts, wall, "Apron welded panel joint", left - 0.005, left + 0.005, 1.16, sill,
                       0.004, side * 1.561, "Dark steel")
        strips(parts, wall, "End stainless panel", cursor, front, 1.11, 3.41, 0.054, y, "Steel", 30)
        # Pressed longitudinal ribs stop at the holes for the passenger doors.
        edges = [-HALF_END, *(e for x in DOORS for e in (x - 0.70, x + 0.70)), front]
        for left, right in zip(edges[::2], edges[1::2]):
            for z in (1.28, 1.46, 1.64, 1.82, 2.94, 3.28):
                rib_end = min(right, 7.83) if cab and z > 2.9 else right
                strips(parts, wall, "Pressed stainless rib", left, rib_end, z, z + 0.016,
                       0.016, side * 1.563, "Bright trim")
        parts.box("Rain gutter", wall, ((front - HALF_END) / 2, side * 1.525, 3.453),
                  (front + HALF_END, 0.080, 0.065), "Bright trim", 0.026)
        display_x = 4.6 if cab else 0.0
        parts.box("Side display surround", wall, (display_x, side * 1.569, 3.08),
                  (0.72, 0.036, 0.194), "Dark steel", 0.071)
        parts.box("Side display glass", wall, (display_x, side * 1.590, 3.08),
                  (0.63, 0.025, 0.127), "Display glass", 0.053)
        display_grid(parts, wall, lambda u, v: (display_x + u, side * 1.604, 3.08 + v), 0.52, 0.095)
        if cab:
            for x in (8.00, 8.91):
                parts.box("Driver access door shut line", wall, (x, side * 1.562, 2.245),
                          (0.019, 0.009, 2.26), "Dark steel", 0.004)
            for z in (1.12, 3.37):
                parts.box("Driver access door shut line", wall, (8.455, side * 1.563, z),
                          (0.915, 0.009, 0.018), "Dark steel", 0.004)
            parts.box("Driver door handle", wall, (8.15, side * 1.573, 1.65),
                      (0.098, 0.036, 0.122), "Dark steel", 0.022)


def roof(parts, car, cab, conductor_side=1):
    front = 9.10 if cab else HALF_END
    # A flatter centre crown and a more tightly rolled shoulder.
    profile = [(HALF_WIDTH * cos(a * pi / 48), 3.41 + (ROOF_Z - 3.41) * sin(a * pi / 48) ** 0.82)
               for a in range(49)]
    parts.loft("Rolled stainless roof", car, [[(x, y, z) for y, z in profile] for x in (-HALF_END, front)],
               "Steel", caps=False, closed=False, smooth=True)["roof_shell"] = True
    for y in (-0.93, -0.47, 0.47, 0.93):
        z = 3.41 + (ROOF_Z - 3.41) * sqrt(1 - (y / HALF_WIDTH) ** 2) ** 0.82
        parts.box("Roof sheet standing seam", car, ((front - HALF_END) / 2, y, z),
                  (front + HALF_END - 0.16, 0.022, 0.032), "Dark steel", 0.006)
    for x in (-3.4, 2.25) if cab else (-2.7, 1.5):
        unit = parts.group("HVAC package", car, (x, 0, 3.78))
        parts.box("HVAC plinth", unit, (0, 0, 0.033), (3.25, 1.55, 0.09), "Dark steel", 0.025)
        parts.box("Radiused HVAC lid", unit, (0, 0, 0.17), (3.14, 1.48, 0.29), "FRP silver", 0.137)
        for s in (-1, 1):
            parts.box("Recessed intake grille", unit, (0, s * 0.692, 0.183), (2.87, 0.060, 0.140), "Rubber", 0.025)
            for slot in range(28):
                parts.box("Intake louvre", unit, (-1.35 + slot * 0.1, s * 0.724, 0.183),
                          (0.024, 0.026, 0.120), "Bright trim", 0.007)
        for dx in (-0.81, 0.81):
            parts.rod("Fan guard rim", unit, (dx, 0, 0.311), (dx, 0, 0.331), 0.42, "Dark steel", 32)
            for i in range(-6, 7):
                dy = i * 0.06
                width = sqrt(0.40 ** 2 - dy ** 2) * 2
                parts.box("Fan grille slat", unit, (dx, dy, 0.335), (width, 0.018, 0.016), "Bright trim", 0.004)
    for s in (-1, 1):
        parts.pipe("Roof conduit", car, [(-9.25, s * 1.16, 3.69), (front - 0.55, s * 1.16, 3.69)],
                   0.018, "Dark steel")
        for x in (-8.6, -5.6, -1.2, 3.7, 7.5):
            parts.box("Conduit saddle", car, (x, s * 1.16, 3.67), (0.14, 0.10, 0.075), "Bright trim")
    y = conductor_side * 0.95
    upper = 7.6 if cab else 9.76
    for x in (-9.36, -7.0, -4.74, -0.42, 3.48, 6.88, upper - 0.39):
        insulator(parts, car, x, y, 3.726, 0.205)
        parts.box("Roof bus saddle", car, (x, y, 3.931), (0.076, 0.097, 0.053), "Dark steel")
    parts.pipe("Insulated longitudinal roof bus", car, [(-9.76, y, 3.94), (upper, y, 3.94)], 0.027, "Copper")
    for x in (-9.43, upper - 0.15):
        parts.rod("Roof bus terminal sleeve", car, (x - 0.11, y, 3.94), (x + 0.11, y, 3.94), 0.041, "Hose")


def insulator(parts, parent, x, y, z, height=0.186):
    parts.rod("Ceramic insulator core", parent, (x, y, z), (x, y, z + height), 0.038, "Porcelain")
    for i in range(5):
        at = z + (i + 0.5) * height / 5
        parts.rod("Ceramic shed", parent, (x, y, at), (x, y, at + 0.022), 0.076 - i * 0.004, "Porcelain")


def pantograph(parts, car, up, backwards):
    graph = parts.group("Single-arm pantograph", car, (-6.21 if backwards else 6.21, 0, 0))
    graph.rotation_euler.z = pi if backwards else 0
    graph["raised"] = up
    for x in (-0.83, 0.83):
        for y in (-0.52, 0.52):
            insulator(parts, graph, x, y, 3.76, 0.205)
            parts.rod("Pantograph insulator foot", graph, (x, y, 3.757), (x, y, 3.79), 0.087, "Dark steel")
    parts.box("Pantograph base frame", graph, (0, 0, 4.00), (1.96, 1.36, 0.106), "Painted frame", 0.044)
    pivot = (-0.72, 0, 4.09)
    elbow = (0.85, 0, 4.64) if up else (0.93, 0, 4.20)
    crown = (-0.32, 0, CONTACT_Z - 0.095) if up else (-0.33, 0, 4.33)
    parts.rod("Lower lifting arm", graph, pivot, elbow, 0.068, "Dark steel")
    for y in (-0.14, 0.14):
        parts.rod("Taper support on lower arm", graph, (pivot[0], y, pivot[2]),
                  (pivot[0] * 0.55 + elbow[0] * 0.45, y * 0.38, pivot[2] * 0.55 + elbow[2] * 0.45),
                  0.036, "Painted frame")
    for y in (-0.16, 0.16):
        parts.rod("Upper arm member", graph, (elbow[0], y, elbow[2]), (crown[0], y, crown[2]), 0.035, "Dark steel")
    for point in (pivot, elbow, crown):
        parts.rod("Articulation pin", graph, (point[0], -0.23, point[2]), (point[0], 0.23, point[2]), 0.064, "Cast steel")
    for sign in (-1, 1):
        y = sign * 0.257
        parts.rod("Knuckle bearing cap", graph, (elbow[0], y - 0.030, elbow[2]), (elbow[0], y + 0.030, elbow[2]),
                  0.119, "Cast steel", 24)
        parts.rod("Knuckle pivot bolt", graph, (elbow[0], y, elbow[2]), (elbow[0], y + 0.048 * sign, elbow[2]),
                  0.049, "Bright trim", 8)
    parts.rod("Lower equalising link", graph, (-0.40, 0.22, 4.055), (elbow[0] - 0.11, 0.22, elbow[2]), 0.021, "Bright trim")
    parts.rod("Upper head-levelling link", graph, (elbow[0] - 0.08, 0.22, elbow[2] - 0.066),
              (crown[0] + 0.12, 0.22, crown[2] - 0.040), 0.022, "Bright trim")
    parts.pipe("Flexible knuckle current braid", graph, [(elbow[0] - 0.32, -0.075, elbow[2] - 0.045),
                                                          (elbow[0] - 0.16, -0.244, elbow[2] - 0.104),
                                                          (elbow[0] + 0.07, -0.328, elbow[2] + 0.005),
                                                          (elbow[0] - 0.24, -0.16, elbow[2] + 0.081)], 0.024, "Copper")
    parts.rod("Lift actuator cylinder", graph, (0.60, -0.25, 4.06), (-0.05, -0.25, 4.12), 0.085, "Painted frame")
    parts.rod("Lift actuator piston", graph, (-0.05, -0.25, 4.12), (elbow[0] - 0.48, -0.25, elbow[2] - 0.14),
              0.031, "Bright trim")
    parts.box("Collector head rocker cradle", graph, (crown[0], 0, crown[2] + 0.025),
              (0.36, 0.73, 0.069), "Dark steel", 0.024)
    for y in (-0.25, 0.25):
        parts.rod("Collector head compliance mount", graph, (crown[0], y, crown[2] - 0.016),
                  (crown[0], y, crown[2] + 0.074), 0.048, "Cast steel")
    for x in (crown[0] - 0.11, crown[0] + 0.11):
        z = crown[2] + 0.080
        parts.box("Carbon contact strip", graph, (x, 0, z), (0.066, 1.38, 0.030), "Rubber")
        for s in (-1, 1):
            parts.pipe("Bowed collector end horn", graph, [(x + 0.045 * t ** 2, s * (0.67 + 0.32 * t),
                                                             z - 0.008 - 0.138 * t ** 1.6)
                                                            for t in (0, 0.16, 0.33, 0.50, 0.67, 0.83, 1)],
                       0.020, "Dark steel")
    for x in (-2.68, 2.59):
        insulator(parts, graph, x, -0.43, 3.79, 0.22)
    parts.pipe("High voltage jumper", graph, [(-2.68, -0.43, 4.015), (-2.28, -0.43, 4.015), (-1.8, -0.52, 3.9),
                                              (-0.9, -0.52, 4.02), (0.9, -0.52, 4.02), (2.59, -0.43, 4.015)],
               0.024, "Copper")
    x = graph.location.x
    side = -1 if backwards else 1
    feed_x = x + 2.59 * side
    parts.pipe("Pantograph branch to roof bus", car, [(feed_x, -0.43 * side, 4.015),
                                                       (feed_x + side * 0.14, 0.22, 4.065),
                                                       (feed_x + side * 0.24, 0.95, 3.94)], 0.023, "Copper")
    return graph


# Front-Elevation stations: (z, half-width at the shoulder, foremost x).
# At a given height the cab wraps rearwards towards both sides.
NOSE = ((1.11, 1.43, 9.66), (1.35, 1.51, 9.74), (1.66, 1.55, 9.75),
        (2.05, 1.56, 9.75), (2.51, 1.56, 9.72), (2.99, 1.55, 9.62),
        (3.23, 1.48, 9.55), (3.41, 1.38, 9.48), (3.56, 1.25, 9.40),
        (3.69, 0.98, 9.29), (3.77, 0.58, 9.22), (3.80, 0.006, 9.15))
BLUE_BIB = ((1.72, 0.37), (1.78, 0.62), (1.87, 0.84), (2.02, 1.02), (2.23, 1.18),
            (2.59, 1.29), (2.95, 1.31), (3.21, 1.25), (3.39, 1.14), (3.52, 0.94), (3.55, 0.59))
BLACK_MASK = ((2.18, 0.48), (2.23, 0.68), (2.31, 0.87), (2.47, 1.04), (2.76, 1.14),
              (3.05, 1.14), (3.22, 1.08), (3.38, 0.96), (3.47, 0.80), (3.49, 0.54))
WINDSCREEN = ((2.35, 0.55), (2.37, 0.67), (2.42, 0.80), (2.55, 0.95), (2.70, 1.01),
              (2.85, 1.03), (2.96, 1.01), (3.005, 0.94), (3.022, 0.84))


def section(rows, z):
    """Interpolate each station with bounded, continuous tangents at the joins."""
    def tangent(previous, current):
        return 2 * previous * current / (previous + current) if previous * current > 0 else 0

    for i, (a, b) in enumerate(zip(rows, rows[1:])):
        if z <= b[0]:
            left, right = rows[max(0, i - 1)], rows[min(len(rows) - 1, i + 2)]
            dz = b[0] - a[0]
            t = (z - a[0]) / dz
            values = []
            for l, v, w, r in zip(left[1:], a[1:], b[1:], right[1:]):
                slope = (w - v) / dz
                m0 = tangent((v - l) / (a[0] - left[0]), slope) if i else slope
                m1 = tangent(slope, (r - w) / (right[0] - b[0])) if i < len(rows) - 2 else slope
                values.append((1 - 3 * t * t + 2 * t ** 3) * v + (3 * t * t - 2 * t ** 3) * w
                              + dz * t * (1 - t) * ((1 - t) * m0 - t * m1))
            return tuple(values)
    return rows[-1][1:]


def nose_point(y, z, offset=0.0):
    width, centre = section(NOSE, z)
    return (centre - (centre - 9.13) * (abs(y) / width) ** 3.7 + offset, y, z)


def cab_joint(z):
    rise = max(0, z - 3.41) / (ROOF_Z - 3.41)
    return HALF_WIDTH * sqrt(max(0, 1 - rise ** (2 / 0.82)))


def front_surface(parts, car, name, profile, finish, offset, hollow=False):
    bottom, top = profile[0][0], profile[-1][0]
    levels = {row[0] for spec in (profile, NOSE, WINDSCREEN) for row in spec if bottom <= row[0] <= top}
    levels.update(bottom + (top - bottom) * i / 60 for i in range(61))
    wind_bottom, wind_top = WINDSCREEN[0][0], WINDSCREEN[-1][0]
    for lo, hi, hole in ((bottom, min(top, wind_bottom), False),
                         (max(bottom, wind_bottom), min(top, wind_top), hollow),
                         (max(bottom, wind_top), top, False)):
        if hi - lo < 1e-6:
            continue
        for side in (-1, 1) if hole else (0,):
            rings = []
            for z in sorted({lo, hi, *(v for v in levels if lo < v < hi)}):
                width = section(profile, z)[0]
                inside = section(WINDSCREEN, z)[0] if hole else 0
                left = inside if side == 1 else -width
                right = -inside if side == -1 else width
                ring = [nose_point(left + (right - left) * i / 44, z, offset) for i in range(45)]
                if profile is NOSE:
                    # The silver shoulder is an extension of the nose mesh, so
                    # there is no second overlapping surface along the corner.
                    joint = cab_joint(z)
                    if side != 1:
                        ring.insert(0, (9.099, -joint, z))
                    if side != -1:
                        ring.append((9.099, joint, z))
                rings.append(ring)
            parts.loft(name, car, rings, finish, caps=False, smooth=True, closed=False)


def embedded_panel(parts, car, name, y, z, size, finish, offset, radius=0.06):
    outline = rounded_outline(*size, radius)
    inner = [nose_point(y + dy, z + dz, offset) for dy, dz in outline]
    center = nose_point(y, z, offset)
    return parts.mesh(name, car, [center, *inner], [(0, i + 1, (i + 1) % len(inner) + 1)
                                                   for i in range(len(inner))], finish, smooth=True)


def nose(parts, car, leading):
    front_surface(parts, car, "Sculpted silver FRP nose", NOSE, "FRP silver", 0, hollow=True)
    front_surface(parts, car, "Tapered blue face surround", BLUE_BIB, "Line blue", 0.006, hollow=True)
    front_surface(parts, car, "Dark windscreen mask", BLACK_MASK, "Mask", 0.012, hollow=True)
    front_surface(parts, car, "Swept windscreen", WINDSCREEN, "Cab glass", 0.016)
    edge = [nose_point(-w, z, 0.020) for z, w in WINDSCREEN]
    edge.extend(nose_point(w, z, 0.020) for z, w in reversed(WINDSCREEN))
    parts.pipe("Windscreen perimeter seal", car, edge + edge[:1], 0.014, "Rubber")
    for s in (-1, 1):
        pivot = (s * 0.65, 2.363)
        elbow = (s * 0.47, 2.56)
        tip = (s * 0.24, 2.72)
        parts.pipe("Wiper articulated arm", car, [nose_point(*p, 0.055) for p in (pivot, elbow, tip)], 0.012, "Dark steel")
        parts.pipe("Wiper rubber blade", car, [nose_point(s * (0.12 + t * 0.30), 2.80 - t * 0.20, 0.055)
                                               for t in (0.0, 0.33, 0.66, 1.0)], 0.019, "Rubber")
        y = s * 0.960
        for name, size, finish, off in (("Oval lamp bezel", (0.34, 0.30), "Mask", 0.024),
                                         ("Lamp reflector", (0.27, 0.25), "Bright trim", 0.032)):
            embedded_panel(parts, car, name, y, 2.14, size, finish, off, 0.12)
        embedded_panel(parts, car, "Headlamp lens", y - s * 0.055, 2.11, (0.116, 0.114),
                       "Headlamp" if leading else "Clear unlit lens", 0.043, 0.054)
        embedded_panel(parts, car, "Tail marker lens", y + s * 0.059, 2.18, (0.098, 0.096),
                       "Red unlit lens" if leading else "Taillamp", 0.043, 0.045)
    embedded_panel(parts, car, "Destination display bezel", 0.0, 3.245, (1.54, 0.235), "Rubber", 0.050, 0.083)
    for y, w in ((-0.39, 0.50), (0.39, 0.50)):
        embedded_panel(parts, car, "Destination display glass", y, 3.245, (w, 0.131), "Display glass", 0.062, 0.037)
        display_grid(parts, car, lambda u, v: nose_point(y + u, 3.245 + v, 0.0645), 0.41, 0.092)
    embedded_panel(parts, car, "Upper headlamp", 0.0, 3.245, (0.17, 0.13),
                   "Headlamp" if leading else "Clear unlit lens", 0.066, 0.060)
    embedded_panel(parts, car, "Recessed drawgear pocket", 0, 1.38, (0.95, 0.38), "Mask", 0.027, 0.15)
    for y in (-0.73, 0.73):
        for z in (1.27, 1.34, 1.41, 1.48):
            parts.box("Anti-climber rib", car, (9.70, y, z), (0.18, 0.36, 0.035), "Dark steel")
    rings = [[(x - 0.09 * abs(y), y, z) for y in (-w, -w * 0.7, 0, w * 0.7, w)]
             for z, w, x in ((0.28, 1.23, 9.34), (0.39, 1.36, 9.51), (0.63, 1.49, 9.59),
                             (0.94, 1.51, 9.62), (1.115, 1.48, 9.65))]
    parts.loft("Swept obstacle deflector", car, rings, "Dark steel", caps=False, closed=False, smooth=True)
    for y in (-1.1, 1.1):
        parts.box("Low access plate", car, (9.535, y, 0.83), (0.114, 0.27, 0.18), "FRP silver", 0.027)
    coupler(parts, car, 1, exposed=True)


def coupler(parts, car, end, exposed):
    group = parts.group("Exposed automatic coupler" if exposed else "Inter-car coupler", car)
    group.rotation_euler.z = 0 if end > 0 else pi
    z = 1.27 if exposed else 0.77
    parts.rod("Drawgear shank", group, (9.37, 0, z), (9.94, 0, z), 0.094, "Dark steel")
    parts.box("Energy absorber casting", group, (9.67, 0, z), (0.26, 0.35, 0.24), "Cast steel", 0.054)
    parts.box("Coupler mating face", group, (9.94, 0, z), (0.12, 0.32, 0.195), "Dark steel", 0.038)["coupling_face"] = end
    if exposed:
        parts.box("Locking jaw", group, (9.988, -0.052, z + 0.035), (0.024, 0.151, 0.085), "Bright trim")
        for s in (-1, 1):
            parts.pipe("Brake hose", group, [(9.58, s * 0.28, z - 0.08), (9.64, s * 0.39, z - 0.24),
                                             (9.80, s * 0.30, z - 0.29), (9.84, s * 0.22, z - 0.17)], 0.026, "Rubber")


def end_wall(parts, car, end):
    wall = parts.group("Vestibule end wall", car)
    wall.rotation_euler.z = 0 if end > 0 else pi
    x = HALF_END - 0.038
    for s in (-1, 1):
        parts.box("Vestibule end panel", wall, (x, s * 1.09, 2.22), (0.076, 0.93, 2.22), "Steel")
        parts.box("End grab handle", wall, (x + 0.054, s * 1.30, 2.56), (0.047, 0.033, 0.38), "Bright trim")
        parts.pipe("Inter-car electrical hose", wall, [(9.74, s * 0.94, 1.68), (9.93, s * 1.06, 1.51),
                                                         (10.0, s * 0.93, 1.41)], 0.024, "Rubber")
    parts.box("Vestibule header", wall, (x, 0, 3.24), (0.076, 1.22, 0.38), "Steel")
    parts.box("Vestibule threshold", wall, (x, 0, 1.16), (0.076, 1.22, 0.17), "Dark steel")
    crown = [(x, HALF_WIDTH * cos(i * pi / 24), 3.41 + (ROOF_Z - 3.41) * sin(i * pi / 24) ** 0.82)
             for i in range(25)]
    parts.mesh("Vestibule roof end cap", wall, crown, [tuple(range(len(crown)))], "Steel")
    coupler(parts, car, end, exposed=False)


def gangway(parts, root, x):
    bridge = parts.group("Inter-car gangway", root, (x, 0, 0))
    for fold in range(7):
        at = (fold - 3) * 0.078
        rings = [[(at + dx, u, 2.22 + v) for u, v in rounded_outline(w, h, r)]
                 for dx, w, h, r in ((-0.039, 1.40, 2.05, 0.20), (0, 1.58, 2.19, 0.23), (0.039, 1.40, 2.05, 0.20))]
        parts.loft("Gangway bellows pleat", bridge, rings, "Rubber", caps=False)
    parts.box("Gangway bridge plate", bridge, (0, 0, 1.18), (0.52, 1.18, 0.050), "Dark steel")
    jumper = parts.pipe("Inter-car flexible roof conductor", bridge, [(-0.245, 0.95, 3.94),
                                                                           (-0.13, 0.96, 3.968),
                                                                           (0.0, 0.99, 3.995),
                                                                           (0.13, 0.96, 3.968),
                                                                           (0.245, 0.95, 3.94)], 0.031, "Hose")
    jumper["roof_bus_bridge"] = True


def wheel(parts, axle, side):
    # Inner flange is below the rail top, but the cylindrical running tread touches Z=0.
    profile = ((0.675, 0.31), (0.685, 0.455), (0.704, 0.455), (0.719, TREAD_RADIUS),
               (0.806, TREAD_RADIUS), (0.815, 0.421), (0.817, 0.33), (0.794, 0.30),
               (0.785, 0.12), (0.674, 0.12), (0.675, 0.31))
    rings = [[(r * cos(i * pi / 32), side * y, r * sin(i * pi / 32)) for i in range(64)] for y, r in profile]
    obj = parts.loft("Flanged steel wheel", axle, rings, "Cast steel", caps=False, smooth=True)
    obj.data.materials.append(parts.mats["Wheel tread"])
    for face in obj.data.polygons:
        if 64 <= face.index < 6 * 64:
            face.material_index = 1
    obj["running_tread"] = True
    parts.rod("Wheel hub", axle, (0, side * 0.64, 0), (0, side * 0.84, 0), 0.17, "Painted frame")
    parts.rod("Brake rotor", axle, (0, side * 0.48, 0), (0, side * 0.54, 0), 0.261, "Wheel tread", 32)


def spring(parts, parent, x, y):
    points = [(x + 0.095 * cos(i * pi / 8), y + 0.095 * sin(i * pi / 8), 0.48 + 0.247 * i / 72) for i in range(73)]
    parts.pipe("Primary coil spring", parent, points, 0.021, "Cast steel")
    for z in (0.46, 0.736):
        parts.rod("Spring seat", parent, (x, y, z), (x, y, z + 0.027), 0.117, "Dark steel")


def bogie(parts, car, x, motor):
    truck = parts.group("Motor bogie" if motor else "Trailer bogie", car, (x, 0, 0))
    for s in (-1, 1):
        y = s * 1.01
        sections = ((-1.58, 0.47, 0.68), (-1.32, 0.45, 0.69), (-0.72, 0.53, 0.82),
                    (0.72, 0.53, 0.82), (1.32, 0.45, 0.69), (1.58, 0.47, 0.68))
        rings = [[(u, y + dy, z) for dy, z in ((-0.10, high), (-0.10, low), (0.10, low), (0.10, high))]
                 for u, low, high in sections]
        parts.loft("Welded bogie side frame", truck, rings, "Painted frame")
        parts.rod("Secondary air spring", truck, (0, y, 0.76), (0, y, 1.00), 0.253, "Rubber", 32)
        for z in (0.776, 0.825, 0.972):
            parts.rod("Airbag flange", truck, (0, y, z), (0, y, z + 0.029), 0.27, "Dark steel", 24)
        parts.rod("Yaw damper", truck, (s * 0.75, s * 1.20, 0.69), (s * 1.37, s * 1.20, 0.86), 0.047, "Cast steel")
        parts.pipe("Air spring feed", truck, [(-0.11, s * 0.99, 1.01), (-0.38, s * 1.12, 0.92),
                                               (-0.58, s * 1.15, 0.84), (-0.62, s * 1.13, 0.70)], 0.021, "Rubber")
        parts.rod("Air spring height linkage", truck, (-0.34, s * 1.12, 0.96), (-0.54, s * 1.13, 0.66), 0.019, "Bright trim")
        for ax in (-1.05, 1.05):
            spring(parts, truck, ax + 0.21, y)
            parts.rod("Axlebox cover", truck, (ax, s * 0.89, TREAD_RADIUS), (ax, s * 1.18, TREAD_RADIUS),
                      0.157, "Cast steel", 20)
            for j in range(5):
                u = ax + 0.12 * cos(j * 2 * pi / 5)
                z = TREAD_RADIUS + 0.12 * sin(j * 2 * pi / 5)
                parts.rod("Axlebox bolt", truck, (u, s * 1.18, z), (u, s * 1.200, z), 0.022, "Dark steel", 6)
            parts.box("Brake caliper", truck, (ax + 0.214, s * 0.50, 0.48), (0.19, 0.16, 0.176), "Cast steel", 0.024)
            parts.pipe("Axle sensor lead", truck, [(ax, s * 1.18, 0.57), (ax - 0.14, s * 1.17, 0.66),
                                                   (ax - 0.21, s * 1.15, 0.69)], 0.012, "Rubber")
            toward = -1 if ax > 0 else 1
            cx = ax + toward * 0.33
            cy = s * 1.165
            parts.rod("Brake cylinder body", truck, (cx - 0.12, cy, 0.649), (cx + 0.12, cy, 0.649),
                      0.092, "Cast steel", 24)
            parts.rod("Brake cylinder cap", truck, (cx + toward * 0.12, cy, 0.649),
                      (cx + toward * 0.157, cy, 0.649), 0.105, "Dark steel", 24)
            parts.rod("Brake cylinder push rod", truck, (cx - toward * 0.12, cy, 0.649),
                      (ax, cy, 0.605), 0.033, "Bright trim")
            parts.pipe("Brake cylinder air hose", truck, [(cx, cy, 0.716), (cx, s * 1.27, 0.773),
                                                            (cx + toward * 0.16, s * 1.27, 0.813),
                                                            (cx + toward * 0.27, s * 1.12, 0.82)], 0.018, "Hose")
        xout = s * 1.43
        parts.box("Sanding equipment case", truck, (xout, s * 0.84, 0.575), (0.24, 0.26, 0.24), "Underfloor", 0.035)
        parts.pipe("Sanding hose to rail", truck, [(xout, s * 0.84, 0.49), (xout + s * 0.10, s * 0.85, 0.34),
                                                    (xout + s * 0.17, s * RAIL_Y, 0.15)], 0.026, "Hose")
        parts.box("Axle grounding contact case", truck, (-xout * 0.76, s * 1.216, 0.405),
                  (0.14, 0.095, 0.095), "Dark steel", 0.018)
        parts.pipe("Axle grounding braid", truck, [(-xout * 0.76, s * 1.27, 0.42), (-xout * 0.53, s * 1.26, 0.38),
                                                   (-xout * 0.34, s * 1.19, 0.53), (-xout * 0.28, s * 1.10, 0.56)],
                   0.018, "Copper")
    parts.box("Bogie transom", truck, (0, 0, 0.65), (0.45, 1.87, 0.24), "Painted frame", 0.035)
    for ax in (-1.05, 1.05):
        axle = parts.group("Wheelset · rotate local Y", truck, (ax, 0, TREAD_RADIUS))
        axle["spin_axis"] = "Y"
        parts.rod("Axle", axle, (0, -1.05, 0), (0, 1.05, 0), 0.086, "Dark steel")
        for side in (-1, 1):
            wheel(parts, axle, side)
        if motor:
            parts.box("Traction motor case", truck, (ax * 0.75, 0.18, 0.48), (0.43, 0.70, 0.34), "Underfloor", 0.09)


def underframe_services(parts, car, side):
    for dy, z, radius, finish in ((0, 0.855, 0.027, "Cast steel"), (0.055, 0.800, 0.022, "Dark steel"),
                                  (0.092, 0.745, 0.016, "Cable jacket")):
        y = side * (1.31 + dy)
        parts.pipe("Longitudinal underframe service run", car,
                   [(-8.9, side * (1.19 + dy), 0.91), (-7.6, y, z + 0.09), (-5.15, y, z), (5.15, y, z),
                    (7.6, y, z + 0.09), (8.9, side * (1.19 + dy), 0.91)], radius, finish)
    for x in (-5.0, -3.9, -2.4, -0.93, 0.43, 1.92, 3.45, 4.92):
        parts.box("Service conduit retaining clamp", car, (x, side * 1.37, 0.808),
                  (0.093, 0.126, 0.17), "Dark steel", 0.014)
    for x in (-2.7, 2.65):
        parts.box("Lower electrical cable tray", car, (x, side * 1.20, 0.45), (2.8, 0.18, 0.080), "Underfloor", 0.02)
        for i in range(3):
            y = side * (1.14 + i * 0.055)
            parts.pipe("Cable loom in tray", car, [(x - 1.42, y, 0.455), (x - 1.24, y, 0.515),
                                                  (x + 1.26, y, 0.515), (x + 1.55, y, 0.569)],
                       0.014, "Cable jacket" if i == 1 else "Hose")
    for x in (-4.5, 4.47):
        parts.box("Sealed cable junction box", car, (x, side * 1.28, 0.61), (0.31, 0.17, 0.24), "Underfloor", 0.032)
        parts.box("Junction box faceplate", car, (x, side * 1.37, 0.61), (0.245, 0.022, 0.173), "Dark steel", 0.019)
        parts.pipe("Junction-to-tray cable drop", car, [(x, side * 1.47, 0.78), (x + 0.19, side * 1.47, 0.66),
                                                        (x + 0.15, side * 1.43, 0.54),
                                                        (x - 0.03, side * 1.23, 0.49)], 0.023, "Hose")
    for x in (-5.22, 5.09):
        y = side * 1.075
        parts.rod("Compressed-air reservoir", car, (x - 0.39, y, 0.47), (x + 0.39, y, 0.47), 0.164, "Underfloor", 24)
        for d in (-1, 1):
            parts.rod("Air reservoir end cap", car, (x + d * 0.37, y, 0.47), (x + d * 0.428, y, 0.47),
                      0.152, "Dark steel", 24)
            parts.rod("Air reservoir mounting strap", car, (x + d * 0.24 - 0.028, y, 0.47),
                      (x + d * 0.24 + 0.028, y, 0.47), 0.171, "Dark steel", 24)
        parts.pipe("Reservoir pressure line", car, [(x + 0.40, y, 0.47), (x + 0.51, y, 0.56),
                                                     (x + 0.49, side * 1.22, 0.75), (x + 0.39, side * 1.32, 0.85)],
                   0.017, "Cast steel")


def underfloor(parts, car, motor):
    for x in (-6.9, 6.9):
        bogie(parts, car, x, motor)
    parts.box("Underframe spine", car, (0, 0, 1.04), (19.08, 2.66, 0.20), "Painted frame", 0.031)
    for side in (-1, 1):
        for x, width in ((-4.17, 1.50), (-1.97, 2.10), (0.88, 2.55), (3.72, 1.72)):
            unit = parts.group("Traction cabinet" if motor else "Auxiliary equipment", car, (x, side * 0.89, 0.73))
            parts.box("Underfloor cabinet", unit, (0, 0, 0), (width, 0.80, 0.57), "Underfloor", 0.049)
            parts.box("Service panel seam", unit, (0, side * 0.399, 0), (width - 0.10, 0.026, 0.45), "Dark steel", 0.021)
            parts.box("Inset service lid", unit, (0, side * 0.419, 0), (width - 0.17, 0.024, 0.39), "Underfloor", 0.019)
            for d in (-1, 1):
                parts.box("Cabinet lock", unit, (d * (width / 2 - 0.16), side * 0.436, 0),
                          (0.048, 0.028, 0.102), "Dark steel")
            if x < 0:
                for k in range(8):
                    parts.box("Cooling grille slit", unit, (0, side * 0.438, -0.141 + k * 0.039),
                              (width - 0.39, 0.019, 0.016), "Dark steel", 0.004)
        for x, run in ((-8.96, 1.39), (0, 8.78), (8.95, 1.36)):
            parts.box("Lower equipment valance", car, (x, side * 1.439, 0.97), (run, 0.14, 0.26), "Dark steel", 0.037)
        underframe_services(parts, car, side)


def interior(parts, car, cab):
    end = 7.82 if cab else 9.72
    centre, length = (end - 9.72) / 2, end + 9.72
    inside = parts.group("Passenger saloon", car)
    parts.box("Saloon floor", inside, (centre, 0, FLOOR_Z - 0.024), (length, 2.98, 0.048), "Floor")
    parts.box("Saloon ceiling liner", inside, (centre, 0, 3.367), (length, 2.95, 0.057), "Interior wall", 0.025)
    for side in (-1, 1):
        parts.box("Continuous diffuser", inside, (centre, side * 0.54, 3.326), (length - 0.45, 0.101, 0.027), "Interior light")
        parts.box("Ceiling ventilation duct", inside, (centre, side * 1.245, 3.303), (length, 0.39, 0.11), "Interior wall", 0.052)
        for x in DOORS:
            for d in (-1, 1):
                u = x + d * 0.777
                parts.pipe("Doorway grab pole", inside, [(u, side * 1.20, 1.17), (u, side * 1.20, 2.69),
                                                          (u, side * 1.06, 3.08), (u, side * 1.06, 3.32)], 0.022, "Bright trim")
        bays = [(a + 0.78, b - 0.78, "Seat fabric") for a, b in zip(DOORS, DOORS[1:])]
        bays.extend(((-9.34, DOORS[0] - 0.78, "Priority fabric"), (DOORS[-1] + 0.78, end - 0.23, "Priority fabric")))
        for lo, hi, finish in bays:
            span = hi - lo
            if span < 0.25:
                continue
            x = (lo + hi) / 2
            parts.box("Interior wall liner under windows", inside, (x, side * 1.349, 1.48),
                      (span, 0.046, 0.65), "Interior wall")
            parts.box("Bench pedestal", inside, (x, side * 1.25, 1.35), (span - 0.13, 0.295, 0.39), "Interior wall", 0.040)
            count = max(1, round(span / 0.46))
            for i in range(count):
                step = span / count
                u = lo + step * (i + 0.5)
                parts.box("Longitudinal seat cushion", inside, (u, side * 1.177, 1.595),
                          (step - 0.007, 0.425, 0.095), finish, 0.038)
                parts.box("Longitudinal upholstered back", inside, (u, side * 1.31, 1.80),
                          (step - 0.007, 0.123, 0.37), finish, 0.045).rotation_euler.x = -side * 0.13
            parts.pipe("Overhead handrail", inside, [(lo, side * 0.93, 3.06), (hi, side * 0.93, 3.06)], 0.023, "Bright trim")
            for i in range(count):
                u = lo + span * (i + 0.5) / count
                y = side * 0.93
                parts.pipe("Hanging strap", inside, [(u, y, 3.058), (u, y, 2.89), (u - 0.076, y, 2.755),
                                                       (u + 0.076, y, 2.755), (u, y, 2.89)], 0.014, "Strap")
    if cab:
        driver = parts.group("Driver cab fittings", car)
        parts.box("Driver bulkhead", driver, (7.82, 0, 2.25), (0.105, 2.80, 2.195), "Interior wall")
        parts.box("Driver cab deck", driver, (8.70, 0, 1.213), (1.70, 2.80, 0.14), "Floor")
        parts.box("Driver control desk", driver, (9.25, 0.30, 2.16), (0.56, 2.34, 0.22), "Mask", 0.09)
        # The FRP shoulder wraps inside the rectangular glazing plan at the front.
        # Keep the liner's foremost edge behind the rollover even at the full width.
        parts.box("Driver cab ceiling liner", driver, (8.445, 0, 3.347), (1.23, 2.69, 0.07), "Interior wall", 0.03)
        parts.box("Driver cab diffuser", driver, (8.49, 0, 3.302), (0.54, 0.28, 0.027), "Interior light", 0.011)
        parts.box("Driver seat", driver, (8.49, 0.53, 1.78), (0.55, 0.55, 0.14), "Seat fabric", 0.06)
        parts.box("Driver seat back", driver, (8.28, 0.53, 2.10), (0.13, 0.55, 0.62), "Seat fabric", 0.06)


def build_cab_car(parts, parent, x, leading=True):
    """Create one driving trailer. The trailing car is turned 180 degrees."""
    car = parts.group("Leading cab car" if leading else "Trailing cab car", parent, (x, 0, 0))
    car.rotation_euler.z = 0 if leading else pi
    sides(parts, car, True)
    roof(parts, car, True, conductor_side=1 if leading else -1)
    end_wall(parts, car, -1)
    nose(parts, car, leading)
    interior(parts, car, True)
    underfloor(parts, car, False)
    return car


def build_intermediate_car(parts, parent, x, powered=True, pantograph_up=True, backwards=False):
    """Create one intermediate motor or trailer car, with an optional pantograph."""
    car = parts.group("Intermediate motor car" if powered else "Intermediate trailer car", parent, (x, 0, 0))
    sides(parts, car, False)
    roof(parts, car, False)
    for end in (-1, 1):
        end_wall(parts, car, end)
    interior(parts, car, False)
    underfloor(parts, car, powered)
    if powered:
        pantograph(parts, car, pantograph_up, backwards)
    return car


def local_bounds(obj, transform):
    corners = [transform @ Vector(corner) for corner in obj.bound_box]
    return tuple(min(p[i] for p in corners) for i in range(3)) + tuple(max(p[i] for p in corners) for i in range(3))


def check_door_sweeps(car, leaves):
    """Conservative AABB sweep. Pocket leaves translate only on the X axis."""
    obstacles = car["pocket_obstacles"]
    clearance = float("inf")
    for leaf in leaves:
        lo_x, lo_y, lo_z, hi_x, hi_y, hi_z = leaf["closed_leaf_bounds"]
        travel = leaf["travel_x"]
        swept = (lo_x + min(0, travel), lo_y, lo_z, hi_x + max(0, travel), hi_y, hi_z)
        for i in range(0, len(obstacles), 6):
            gap = max(max(swept[axis] - obstacles[i + axis + 3], obstacles[i + axis] - swept[axis + 3])
                      for axis in range(3))
            assert gap >= -1e-6, f"{car.name}: pocket leaf intersects a static component by {-gap:.4f} m"
            clearance = min(clearance, gap)
        door_x = leaf.parent.location.x
        inside_edge = lo_x + travel - door_x if travel > 0 else door_x - hi_x - travel
        assert inside_edge > DOOR_WIDTH / 2, f"{car.name}: open leaf remains visible inside doorway"
    return clearance


def rest_attributes(mesh, coords, tones):
    rest = mesh.attributes.new("emu_rest_position", "FLOAT_VECTOR", "POINT")
    rest.data.foreach_set("vector", coords)
    tone = mesh.attributes.new("emu_panel_tone", "FLOAT", "POINT")
    tone.data.foreach_set("value", tones)


def merge_meshes(parts, name, anchor, objects, rest):
    """Preserve face materials and smooth flags while baking a single rigid mesh."""
    vertices, faces, slots, smooth, coords, tones = [], [], [], [], [], []
    materials = {}
    to_anchor = rest[anchor].inverted()
    for obj in objects:
        mesh = obj.data
        src_slots = [materials.setdefault(mat, len(materials)) for mat in mesh.materials]
        offset = len(vertices)
        anchor_matrix = to_anchor @ rest[obj]
        vertices.extend(anchor_matrix @ v.co for v in mesh.vertices)
        coords.extend(component for v in mesh.vertices for component in rest[obj] @ v.co)
        tones.extend([obj.color[0]] * len(mesh.vertices))
        for face in mesh.polygons:
            faces.append(tuple(offset + index for index in face.vertices))
            slots.append(src_slots[face.material_index])
            smooth.append(face.use_smooth)
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(vertices, [], faces)
    for material_slot in materials:
        mesh.materials.append(material_slot)
    mesh.polygons.foreach_set("material_index", slots)
    mesh.polygons.foreach_set("use_smooth", smooth)
    rest_attributes(mesh, coords, tones)
    return parts.object(name, mesh, anchor, (0, 0, 0))


def pack_car(parts, car, objects, root, rest):
    to_car = rest[car].inverted()
    leaves = {obj for obj in objects if "travel_x" in obj}
    buckets = {}
    old_objects, old_data = [], set()
    leaf_bounds = {obj: [] for obj in leaves}
    obstacles = []
    for obj in objects:
        if obj.type != "MESH":
            continue
        anchor = obj.parent
        while anchor != car and anchor not in leaves and not any(anchor.name.startswith(s) for s in (
            "Single-arm pantograph", "Wheelset", "Motor bogie", "Trailer bogie"
        )):
            anchor = anchor.parent
        if anchor in leaves:
            leaf_bounds[anchor].append(local_bounds(obj, to_car @ rest[obj]))
        else:
            bounds = local_bounds(obj, to_car @ rest[obj])
            if bounds[5] >= 1.15 and bounds[2] <= 3.24 and max(abs(bounds[1]), abs(bounds[4])) >= 1.40:
                obstacles.extend(bounds)
        keep = (anchor.name.startswith("Single-arm pantograph") or any(key in obj for key in (
            "roof_shell", "coupling_face", "running_tread"
        )) or obj.name.startswith("Driver cab ceiling liner"))
        if keep:
            if obj.data.users > 1:
                old_data.add(obj.data)
                obj.data = obj.data.copy()
            matrix = rest[obj]
            rest_attributes(obj.data, [c for v in obj.data.vertices for c in matrix @ v.co],
                            [obj.color[0]] * len(obj.data.vertices))
        else:
            buckets.setdefault(anchor, []).append(obj)
            old_objects.append(obj)
            old_data.add(obj.data)
    car["pocket_obstacles"] = obstacles
    for leaf, boxes in leaf_bounds.items():
        leaf["closed_leaf_bounds"] = [min(box[i] for box in boxes) for i in range(3)] + [
            max(box[i] for box in boxes) for i in range(3, 6)]
        kitparts.driver(leaf, "location", root, ("doors_open",),
                        f"{leaf['closed_x']} + {leaf['travel_x']} * min(max(doors_open, 0.0), 1.0)", index=0)
    car["pocket_clearance_m"] = check_door_sweeps(car, leaves)
    for anchor, items in buckets.items():
        merge_meshes(parts, "Rigid car assembly" if anchor == car else f"{anchor.name} geometry", anchor, items, rest)
    empties = [obj for obj in objects if obj.type == "EMPTY" and obj != car and obj not in leaves and
               not any(tag in obj for tag in ("door_side", "spin_axis", "raised")) and
               not obj.name.startswith(("Motor bogie", "Trailer bogie"))]
    # Some kept validation/rig meshes still sit below one of those Empty objects.
    # Keep their immediate ancestor chain up to the car.
    keep_parents = set()
    removed = set(old_objects)
    for obj in objects:
        if obj.type == "MESH" and obj not in removed:
            ancestor = obj.parent
            while ancestor != car:
                keep_parents.add(ancestor)
                ancestor = ancestor.parent
    return old_objects + [obj for obj in empties if obj not in keep_parents], old_data


def set_doors(root, t):
    """Set the animated door aperture for the entire consist (0 closed, 1 open)."""
    if not isfinite(t) or not 0 <= t <= 1:
        raise ValueError("doors_open must be in [0, 1]")
    root["doors_open"] = float(t)
    root.update_tag(refresh={"OBJECT"})


def build_train(n_cars=4, band=DEFAULT_BAND, doors_open=0.0, lights=1.0, pantograph_up=True, grime=DEFAULT_GRIME):
    """Build a 4/6/8-car consist and return its sole root Empty.

    band is scene-linear RGB and doors_open ranges from 0 to 1. Raised gear
    reaches Z=5.20 m. Grime ranges from 0 (clean) to 1 (heaviest weathering).
    Wheelset pivots and sliding leaves can be keyed separately.
    """
    if type(n_cars) is not int or n_cars not in (4, 6, 8):
        raise ValueError("n_cars must be 4, 6 or 8")
    band = tuple(band)
    if len(band) != 3 or not all(isfinite(v) and 0 <= v <= 1 for v in band):
        raise ValueError("band must contain three linear RGB components in [0, 1]")
    if not isfinite(doors_open) or not 0 <= doors_open <= 1:
        raise ValueError("doors_open must be in [0, 1]")
    if not isfinite(lights) or lights < 0:
        raise ValueError("lights must be finite and non-negative")
    if not isfinite(grime) or not 0 <= grime <= 1:
        raise ValueError("grime must be in [0, 1]")
    collection = bpy.data.collections.new("Korean EMU")
    # Keep the construction objects outside the scene dependency graph. Link
    # the final collection only after its temporary geometry has been released.
    parts = Parts(collection, {}, mesh_pipes=True)
    root = parts.group("Korean commuter EMU")
    root["doors_open"], root["lights"] = 0.0, float(lights)
    root.id_properties_ui("doors_open").update(min=0.0, max=1.0)
    root.id_properties_ui("lights").update(min=0.0, soft_max=2.0)
    parts.mats = palette(band, root, grime)
    root.empty_display_size = 0.65
    root["grime"] = grime
    root["car_count"], root["car_pitch_m"], root["gauge_m"] = n_cars, PITCH, GAUGE
    root["coupler_length_m"], root["pantograph_up"] = n_cars * PITCH, pantograph_up
    batches = []
    for index in range(n_cars):
        x = ((n_cars - 1) / 2 - index) * PITCH
        start = len(parts.created)
        if index in (0, n_cars - 1):
            car = build_cab_car(parts, root, x, leading=index == 0)
        else:
            # Powered cars flank the trailers in extended fictional formations.
            powered = min(index, n_cars - 1 - index) % 2 == 1
            car = build_intermediate_car(parts, root, x, powered, pantograph_up, index >= n_cars / 2)
        car["car_index"] = index
        batches.append((car, parts.created[start:]))
        if index:
            gangway(parts, root, x + PITCH / 2)
    rest = {root: Matrix.Identity(4)}
    for obj in parts.created[1:]:
        rest[obj] = rest[obj.parent] @ Matrix.LocRotScale(obj.location, obj.rotation_euler, obj.scale)
    old_objects, old_data = [], set()
    for car, objects in batches:
        removed, data = pack_car(parts, car, objects, root, rest)
        old_objects.extend(removed)
        old_data.update(data)
    for obj in parts.created:
        if obj not in rest or obj.type != "MESH" or not obj.parent.name.startswith("Inter-car gangway"):
            continue
        if obj.data.users > 1:
            old_data.add(obj.data)
            obj.data = obj.data.copy()
        rest_attributes(obj.data, [c for v in obj.data.vertices for c in rest[obj] @ v.co],
                        [obj.color[0]] * len(obj.data.vertices))
    bpy.data.batch_remove(old_objects)
    bpy.data.batch_remove([data for data in old_data if data.users == 0])
    bpy.context.scene.collection.children.link(collection)
    set_doors(root, doors_open)
    return root


def verify_train(root):
    """Check the Blender geometry and hierarchy via the root returned by the public API."""
    bpy.context.view_layer.update()
    collection = root.users_collection[0]
    members = set(root.children_recursive)
    assert set(collection.objects) == members | {root} and root.parent is None
    assert not any(obj.type == "FONT" for obj in members)
    cars = sorted((obj for obj in root.children if "car_index" in obj), key=lambda obj: obj["car_index"])
    assert len(cars) == root["car_count"]
    assert sum(obj.name.startswith("Inter-car gangway") for obj in root.children) == len(cars) - 1
    assert sum(bool(obj.get("roof_bus_bridge")) for obj in members) == len(cars) - 1
    world_to_train = root.matrix_world.inverted()
    wheelsets = 0
    for car in cars:
        children = car.children_recursive
        bounds = lambda obj: [world_to_train @ obj.matrix_world @ Vector(point) for point in obj.bound_box]
        coupling = [point.x for obj in children if "coupling_face" in obj for point in bounds(obj)]
        shell = [point for obj in children if "roof_shell" in obj for point in bounds(obj)]
        wheels = [obj for obj in children if "running_tread" in obj]
        doors = [obj for obj in children if "door_side" in obj]
        length = max(coupling) - min(coupling)
        width, height = max(p.y for p in shell) - min(p.y for p in shell), max(p.z for p in shell)
        assert 19.5 <= length <= 20.001 and abs(width - 3.12) < 1e-4 and abs(height - 3.80) < 1e-4
        assert len(wheels) == 8 and len({obj.parent for obj in wheels}) == 4
        wheelsets += 4
        for obj in wheels:
            points = [world_to_train @ obj.matrix_world @ vertex.co for vertex in obj.data.vertices
                      if 0.719 - 1e-4 <= abs(vertex.co.y) <= 0.806 + 1e-4]
            assert abs(min(p.z for p in points)) < 1e-5
            assert any(abs(abs(p.y) - RAIL_Y) < RAIL_HEAD / 2 and abs(p.z) < 1e-5 for p in points)
        assert all(sum(obj["door_side"] == s for obj in doors) == 4 for s in (-1, 1))
        assert all(len([leaf for leaf in obj.children if "travel_x" in leaf]) == 2 for obj in doors)
        leaves = [obj for obj in children if "travel_x" in obj]
        assert len(leaves) == 16 and check_door_sweeps(car, leaves) >= 0
        for leaf in leaves:
            expected = leaf["closed_x"] + leaf["travel_x"] * root["doors_open"]
            assert abs(leaf.location.x - expected) < 1e-5 and abs(leaf.location.y) < 1e-6
        for liner in (obj for obj in children if obj.name.startswith("Driver cab ceiling liner")):
            to_car = car.matrix_world.inverted() @ liner.matrix_world
            for vertex in liner.data.vertices:
                x, y, z = to_car @ vertex.co
                assert nose_point(y, z)[0] - x > 0.06, "Driver ceiling liner protrudes through FRP nose"
        print(f"EMU car {car['car_index'] + 1}: {length:.3f} m couplers, {width:.3f} m body, {height:.3f} m roof; 4+4 doors")
    span = max(car.location.x for car in cars) - min(car.location.x for car in cars) + PITCH
    assert abs(span - root["coupler_length_m"]) < 1e-5
    for strip in (obj for obj in members if obj.name.startswith("Carbon contact strip")):
        height = max((world_to_train @ strip.matrix_world @ Vector(corner)).z for corner in strip.bound_box)
        assert abs(height - (CONTACT_Z if root["pantograph_up"] else 4.425)) < 1e-4
    print(f"EMU checked: {len(cars)} cars, {span:.3f} m, {wheelsets} wheelsets, {len(members)} parented parts")


def grain(name, low, high, scale, bump_distance):
    mat, shader = material(name, low, 0.86)
    nodes, links = mat.node_tree.nodes, mat.node_tree.links
    coords = nodes.new("ShaderNodeTexCoord")
    noise = nodes.new("ShaderNodeTexNoise")
    noise.inputs["Scale"].default_value = scale
    ramp = nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.elements[0].position = 0.19
    ramp.color_ramp.elements[0].color = (*low, 1)
    ramp.color_ramp.elements[1].position = 0.79
    ramp.color_ramp.elements[1].color = (*high, 1)
    bump = nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = 0.47
    bump.inputs["Distance"].default_value = bump_distance
    links.new(coords.outputs["Object"], noise.inputs["Vector"])
    links.new(noise.outputs["Fac"], ramp.inputs[0])
    links.new(noise.outputs["Fac"], bump.inputs["Height"])
    links.new(ramp.outputs[0], shader.inputs["Base Color"])
    links.new(bump.outputs[0], shader.inputs["Normal"])
    return mat


def inspection_scene(root):
    """Temporary test track and lighting, added only after saving the asset."""
    scene = bpy.context.scene
    collection = bpy.data.collections.new("EMU inspection set")
    scene.collection.children.link(collection)
    track_mats = {
        "Ballast": grain("Track ballast", (0.098, 0.084, 0.074), (0.43, 0.39, 0.34), 23, 0.045),
        "Ground": grain("Ground", (0.054, 0.075, 0.028), (0.255, 0.23, 0.12), 0.81, 0.065),
        "Hills": grain("Wooded hills", (0.055, 0.092, 0.064), (0.126, 0.165, 0.103), 0.44, 0.21),
        "Concrete": grain("Weathered concrete", (0.19, 0.18, 0.159), (0.36, 0.34, 0.30), 13, 0.011),
        "Rail head": material("Polished rail head", (0.43, 0.43, 0.40), 0.29, 0.85)[0],
        "Rail web": grain("Weathered rail web", (0.10, 0.057, 0.036), (0.26, 0.16, 0.096), 15, 0.003),
        "Rail clip": material("Rail fastener", (0.087, 0.07, 0.056), 0.42, 0.65)[0],
        "Paving": grain("Platform pavers", (0.20, 0.20, 0.195), (0.39, 0.40, 0.40), 17, 0.013),
        "Tactile tile": material("Ochre platform tactile tile", (0.61, 0.36, 0.045), 0.65)[0],
    }
    p = Parts(collection, track_mats)
    ground = p.group("Track set")
    extent = root["coupler_length_m"] / 2 + 27
    p.box("Green verge", ground, (0, 0, -0.77), (520, 390, 0.24), "Ground")
    for depth, height, phase in ((49, 9, 1.3), (80, 15, 0.5), (122, 24, 2.6)):
        rings = []
        for i in range(13):
            y = depth + i * 3.5
            ring = []
            for j in range(120):
                x = -260 + j * 4.4
                ridge = 0.52 + 0.19 * sin(x / 23 + phase) + 0.14 * cos(x / 11) + 0.08 * sin(x / 5.4 + phase)
                ring.append((x, y, -0.67 + height * sin(i * pi / 12) ** 1.4 * ridge))
            rings.append(ring)
        p.loft("Rolling green ridge", ground, rings, "Hills", caps=False, smooth=True, closed=False)
    for centre in (0, 4.4):
        rings = [[(x, centre + y, z) for y, z in ((-2.12, -0.60), (2.12, -0.60), (1.54, -0.24), (-1.54, -0.24))]
                 for x in (-extent, extent)]
        p.loft("Ballast shoulder", ground, rings, "Ballast")
        for s in (-1, 1):
            y = centre + s * RAIL_Y
            p.box("Rail crown", ground, (0, y, -0.019), (2 * extent, RAIL_HEAD, 0.038), "Rail head", 0.006)
            p.box("Rail web", ground, (0, y, -0.086), (2 * extent, 0.031, 0.103), "Rail web", 0.007)
            p.box("Rail foot", ground, (0, y, -0.142), (2 * extent, 0.136, 0.028), "Rail web", 0.006)
        for i in range(-int(extent / 0.63), int(extent / 0.63) + 1):
            x = i * 0.63
            p.box("Concrete sleeper", ground, (x, centre, -0.203), (0.235, 2.59, 0.109), "Concrete", 0.025)
            for y in (centre - RAIL_Y, centre + RAIL_Y):
                p.box("Rail seat", ground, (x, y, -0.146), (0.163, 0.21, 0.024), "Rail clip")

    # A sparse layer of real silhouette along the near ballast, under both close-ups.
    rng = Random(371000)
    for x0 in (root["coupler_length_m"] / 2 - 4, (root["coupler_length_m"] / 2 - 30) + 6.9):
        for _ in range(180):
            x, y = x0 + rng.uniform(-5, 5), rng.uniform(-1.67, 1.67)
            size = rng.uniform(0.025, 0.067)
            if abs(y) < 1.30 and abs(x / 0.63 - round(x / 0.63)) < 0.22:
                continue
            p.box("Ballast chip", ground, (x, y, -0.239), (size, size * 0.8, size * 0.58),
                  "Ballast", size / 4).rotation_euler.z = rng.uniform(0, 2 * pi)

    platform = p.group("Inspection platform")
    front = root["coupler_length_m"] / 2
    p.box("Platform retaining edge", platform, (front - 11, 8.25, 0.12), (32, 3.2, 1.46), "Concrete", 0.04)
    for i in range(44):
        x = front + 4.6 - i * 0.715
        p.box("Platform edge coping", platform, (x, 6.705, 0.88), (0.704, 0.49, 0.118), "Concrete", 0.011)
        p.box("Tactile strip tile", platform, (x, 7.13, 0.931), (0.702, 0.354, 0.056), "Tactile tile", 0.009)
        p.box("Platform paving", platform, (x, 8.54, 0.899), (0.708, 2.46, 0.100), "Paving", 0.007)

    overhead = p.group("Catenary over test track")
    for y in (0, 4.4):
        p.pipe("Contact wire", overhead, [(-extent, y, CONTACT_Z), (extent, y, CONTACT_Z)], 0.012, "Rail clip")
        for x in range(-int(extent), int(extent), 26):
            p.box("Catenary mast foundation", overhead, (x, 7.03, -0.18), (0.68, 0.68, 0.87), "Concrete", 0.046)
            p.rod("Galvanised catenary mast", overhead, (x, 7.03, 0.18), (x, 7.03, 6.92), 0.103, "Rail head")
            p.rod("Catenary registration arm", overhead, (x, 7.03, 6.45), (x, -0.25, 5.65), 0.032, "Rail head")
            p.rod("Dropper", overhead, (x, y, 5.18), (x, y, 5.88), 0.009, "Rail clip")

    scene.world, nodes, links = kitparts.world("Inspection daylight")
    sky = nodes.new("ShaderNodeTexSky")
    sky.sky_type = "HOSEK_WILKIE"
    sky.sun_direction = (0.40, -0.65, 0.63)
    background = nodes.new("ShaderNodeBackground")
    background.inputs["Strength"].default_value = 0.76
    output = nodes.new("ShaderNodeOutputWorld")
    links.new(sky.outputs[0], background.inputs[0])
    links.new(background.outputs[0], output.inputs[0])
    daylight = bpy.data.lights.new("Afternoon key", "SUN")
    daylight.energy, daylight.angle = 2.35, 0.075
    sun = p.object("Afternoon key", daylight, None, (0, 0, 0))
    sun.rotation_euler = kitparts.look_along((-0.40, 0.65, -0.63))
    camera = p.object("Inspection camera", bpy.data.cameras.new("Inspection camera"), None, (0, 0, 0))
    scene.camera = camera
    kitparts.cpu_stills(scene, 24)
    scene.view_settings.view_transform = "AgX"
    scene.view_settings.exposure = 0.50
    return camera, platform, overhead


def render_checks(root, folder, selected=None):
    camera, platform, overhead = inspection_scene(root)
    folder.mkdir(parents=True, exist_ok=True)
    end = root["coupler_length_m"] / 2
    car = end - 30
    shots = (
        ("cab", (end + 10.7, -8.35, 3.0), (end - 4.55, -0.10, 1.84), 47),
        ("side", (car, -26.3, 2.19), (car, 0, 1.72), 41),
        ("roof", (car + 11.0, -7.9, 7.18), (car + 4.5, 0, 4.10), 51),
        ("bogie", (car + 9.1, -4.60, 1.11), (car + 6.9, -0.51, 0.58), 49),
        ("passing", (end + 44.0, -53.0, 8.2), (9.0, 0, 1.95), 60),
        ("corner_front", (end + 3.55, -2.65, 3.93), (end - 0.62, -1.21, 3.35), 83),
        ("corner_side", (end + 0.83, -4.98, 4.23), (end - 0.63, -1.25, 3.34), 80),
    )
    scene = bpy.context.scene
    for name, pos, target, lens in shots:
        if selected is not None and name not in selected:
            continue
        for asset, visible in ((platform, name == "cab"), (overhead, name == "passing")):
            for obj in asset.children_recursive:
                obj.hide_render = not visible
        # The side check isolates one whole car, with its coupling ends visible.
        for car_obj in root.children:
            hidden = name == "side" and car_obj.get("car_index") != 1
            for obj in car_obj.children_recursive:
                obj.hide_render = hidden
        camera.location = pos
        camera.rotation_euler = kitparts.look_along(Vector(target) - camera.location)
        camera.data.lens = lens
        scene.render.filepath = str(folder / f"emu_{name}.png")
        print(f"EMU rendering {name} on CPU at 960×540, 4 threads, 24 samples", flush=True)
        bpy.ops.render.render(write_still=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cars", type=int, choices=(4, 6, 8), default=4)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--grime", type=float, default=DEFAULT_GRIME, help="surface weathering strength from 0 to 1")
    parser.add_argument("--check", action="store_true", help="render seven CPU inspection stills beside the blend")
    args = parser.parse_args(kitparts.script_args())
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.unit_settings.system = "METRIC"
    root = build_train(args.cars, grime=args.grime)
    verify_train(root)
    bpy.context.view_layer.objects.active = root
    root.select_set(True)
    for screen in bpy.data.screens:
        for area in screen.areas:
            if area.type == "VIEW_3D":
                area.spaces.active.clip_end = 1100
                region = area.spaces.active.region_3d
                region.view_distance = 55
                region.view_location = (args.cars * PITCH / 2 - 12, 0, 1.9)
                region.view_rotation = Vector((-0.68, 1, -0.35)).to_track_quat("-Z", "Y")
    out = kitparts.save(args.out, compress=True)
    if args.check:
        render_checks(root, out.parent / "check")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    main()
