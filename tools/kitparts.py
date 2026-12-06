"""Helpers shared by the code-built kit tools (korean_bus, korean_emu, korean_street).

Nodes are always found by type, never by name: a Blender that translates new data names calls a new Background
node "배경" and a Principled BSDF by its Korean name, so a lookup by the English name breaks there.
"""
from math import cos, pi, sin
from pathlib import Path
import sys

import bpy
from mathutils import Vector


def node(tree, bl_idname):
    """The first node of this type in a node tree, or None."""
    return next((n for n in tree.nodes if n.bl_idname == bl_idname), None)


def material(name, diffuse=None, bsdf="ShaderNodeBsdfPrincipled"):
    """A new material whose tree holds only a `bsdf` node wired to a Material Output; returns (material, bsdf).
    Blender 5.x gives a new material a default tree (5.3 alpha sometimes an empty one), older versions none."""
    mat = bpy.data.materials.new(name)
    if diffuse is not None:
        mat.diffuse_color = diffuse
    if mat.node_tree is None:
        mat.use_nodes = True
    nodes, links = mat.node_tree.nodes, mat.node_tree.links
    nodes.clear()
    shader = nodes.new(bsdf)
    output = nodes.new("ShaderNodeOutputMaterial")
    links.new(shader.outputs[0], output.inputs["Surface"])
    return mat, shader


def thin_glass(mat, tint, reflection, ior, front_only=False):
    """Make `mat` thin glass without refraction: a Transparent BSDF (`tint`, linear RGB) mixed by Fresnel with the
    `reflection` shader output. front_only stops the inner face from reflecting."""
    tree = mat.node_tree
    nodes, links = tree.nodes, tree.links
    clear = nodes.new("ShaderNodeBsdfTransparent")
    clear.inputs["Color"].default_value = (*tint, 1)
    fresnel = nodes.new("ShaderNodeFresnel")
    fresnel.inputs["IOR"].default_value = ior
    factor = fresnel.outputs[0]
    if front_only:
        geometry, front, scale = (nodes.new(kind) for kind in ("ShaderNodeNewGeometry", "ShaderNodeMath", "ShaderNodeMath"))
        front.operation, scale.operation = "SUBTRACT", "MULTIPLY"
        front.inputs[0].default_value = 1.0
        links.new(geometry.outputs["Backfacing"], front.inputs[1])
        links.new(factor, scale.inputs[0])
        links.new(front.outputs[0], scale.inputs[1])
        factor = scale.outputs[0]
    mix = nodes.new("ShaderNodeMixShader")
    links.new(factor, mix.inputs[0])
    links.new(clear.outputs[0], mix.inputs[1])
    links.new(reflection, mix.inputs[2])
    links.new(mix.outputs[0], node(tree, "ShaderNodeOutputMaterial").inputs["Surface"])
    return mat


def world(name):
    """A new world with an empty node tree; returns (world, nodes, links). Worlds in 5.x come with a tree, and
    World.use_nodes (deprecated there) is only touched where there is none."""
    sky = bpy.data.worlds.new(name)
    if sky.node_tree is None:
        sky.use_nodes = True
    sky.node_tree.nodes.clear()
    return sky, sky.node_tree.nodes, sky.node_tree.links


def driver(owner, path, root, names, expression, index=-1):
    """Drive owner.path (one array element when index >= 0) from the root's custom properties `names`, each read
    by a variable of the same name. Only simple expressions are allowed: they also run with Python scripts
    disabled, as in an appended kit."""
    curve = owner.driver_add(path, index)
    drv = curve.driver
    drv.type = "SCRIPTED"
    for name in names:
        variable = drv.variables.new()
        variable.name, variable.type = name, "SINGLE_PROP"
        variable.targets[0].id = root
        variable.targets[0].data_path = f'["{name}"]'
    assert len(expression) < 256, expression  # the expression field holds 255 characters
    drv.expression = expression
    assert drv.is_simple_expression, expression
    return curve


def box(size):
    """Vertices and outward faces of a box of `size` centred on the origin."""
    x, y, z = (v / 2 for v in size)
    return ([(-x, -y, -z), (x, -y, -z), (x, y, -z), (-x, y, -z), (-x, -y, z), (x, -y, z), (x, y, z), (-x, y, z)],
            [(3, 2, 1, 0), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)])


def pipe_curve(name, points, radius, mat, resolution):
    """A round, capped curve along a polyline of 3D points."""
    curve = bpy.data.curves.new(name, "CURVE")
    curve.dimensions = "3D"
    curve.bevel_depth, curve.bevel_resolution = radius, resolution
    curve.use_fill_caps = True
    spline = curve.splines.new("POLY")
    spline.points.add(len(points) - 1)
    for knot, point in zip(spline.points, points):
        knot.co = (*point, 1)
    curve.materials.append(mat)
    return curve


def tube_rings(points, radius, sides, first):
    """Rings of `sides` points round a polyline, for a mesh tube. first(direction) gives the first ring's start
    axis; it is then carried along the bends without twist (parallel transport)."""
    points = [Vector(p) for p in points]
    rings, normal = [], None
    for i, point in enumerate(points):
        direction = (points[min(i + 1, len(points) - 1)] - points[max(i - 1, 0)]).normalized()
        normal = first(direction) if normal is None else (normal - direction * normal.dot(direction)).normalized()
        binormal = direction.cross(normal)
        rings.append([point + radius * (normal * cos(2 * pi * j / sides) + binormal * sin(2 * pi * j / sides))
                      for j in range(sides)])
    return rings


def look_along(direction):
    """The Euler rotation that points a camera or a light (its -Z) along `direction`, Y up."""
    return Vector(direction).to_track_quat("-Z", "Y").to_euler()


def cpu_stills(scene, samples):
    """Cycles on 4 CPU threads, denoised 960x540 PNG stills: the kits' check renders."""
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = samples
    scene.cycles.use_denoising = True
    scene.render.threads_mode, scene.render.threads = "FIXED", 4
    scene.render.resolution_x, scene.render.resolution_y, scene.render.resolution_percentage = 960, 540, 100
    scene.render.image_settings.file_format = "PNG"


def script_args():
    """The arguments after `--` on Blender's command line."""
    return sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []


def save(path, compress=None):
    """Save the open file at the absolute form of `path`, without a .blend1 backup; returns that path.
    compress=None keeps Blender's own choice (the file-compression preference, on by default)."""
    path = Path(path).expanduser().resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    bpy.context.preferences.filepaths.save_version = 0
    options = {} if compress is None else {"compress": compress}
    bpy.ops.wm.save_as_mainfile(filepath=str(path), **options)
    return path
