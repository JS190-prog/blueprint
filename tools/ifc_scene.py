"""Import meshes exported by ifc_read into Blender without IfcOpenShell.

  blender -b --factory-startup --python-exit-code 1 -P tools/ifc_scene.py -- <absolute export dir>
      [--save <absolute .blend>] [--preview <absolute .png> --cpu]

Each IFC element gets one mesh and one plain material. Import uses metres and
keeps the export's engineering coordinate frame and optional XY offset.
The optional CPU still uses a single camera, sky colour and sun.
"""
import argparse
import json
from pathlib import Path
import re
import sys

import bpy
from mathutils import Vector
import numpy as np


COLORS = {
    "foundation": (0.45, 0.44, 0.4),
    "floor": (0.57, 0.53, 0.47),
    "frame": (0.51, 0.36, 0.23),
    "walls": (0.76, 0.71, 0.65),
    "roof": (0.24, 0.29, 0.32),
    "shoji": (0.42, 0.58, 0.66),
    "furniture": (0.32, 0.44, 0.37),
}


def collection(name, parent):
    group = bpy.data.collections.new(name)
    parent.children.link(group)
    return group


def material(row, cache):
    name = ", ".join(row["materials"]) or row["kind"]
    if name not in cache:
        color = (*COLORS.get(row["stage"], (0.62, 0.62, 0.62)), 1.0)
        mat = bpy.data.materials.new(name)
        mat.diffuse_color = color
        if mat.node_tree is None:
            mat.use_nodes = True
        shader = next(node for node in mat.node_tree.nodes if node.type == "BSDF_PRINCIPLED")
        shader.inputs["Base Color"].default_value = color
        shader.inputs["Roughness"].default_value = 0.65
        cache[name] = mat
    return cache[name]


def import_scene(folder):
    metadata = json.loads((folder / "elements.json").read_text(encoding="utf-8"))
    if metadata["units"] != "m" or not metadata["elements"]:
        raise ValueError("expected a non-empty IFC export in metres")
    scene = bpy.context.scene
    for obj in list(scene.objects):
        bpy.data.objects.remove(obj, do_unlink=True)
    scene.unit_settings.system = "METRIC"
    scene.unit_settings.scale_length = 1.0
    scene["ifc_xy_offset_m"] = metadata["offset"]
    root = collection("IFC", scene.collection)
    classes, levels, materials, imported = {}, {}, {}, []
    with np.load(folder / "meshes.npz", allow_pickle=False) as meshes:
        for row in metadata["elements"]:
            level, kind, guid = row["level"], row["kind"], row["id"]
            if level not in levels:
                name = "Unassigned" if level is None else f"{level:02d} {row['storey'] or 'Storey'}"
                levels[level] = collection(name, root)
            group_key = (level, kind)
            if group_key not in classes:
                classes[group_key] = collection(kind, levels[level])
            # Escape every non-safe character without conflating '$' and '_'.
            name = "IFC_" + re.sub(r"[^A-Za-z0-9]", lambda hit: f"_{ord(hit[0]):02x}", guid)
            index = row["mesh_index"]
            verts, faces = meshes[f"v{index}"], meshes[f"f{index}"]
            center = (verts.min(axis=0) + verts.max(axis=0)) * 0.5
            mesh = bpy.data.meshes.new(name)
            mesh.from_pydata((verts - center).tolist(), [], faces.tolist())
            mesh.update()
            obj = bpy.data.objects.new(name, mesh)
            obj.location = center
            classes[group_key].objects.link(obj)
            obj["guid"], obj["ifc_class"] = guid, kind
            obj["storey"], obj["stage"] = row["storey"] or "", row["stage"]
            mesh.materials.append(material(row, materials))
            imported.append((obj, row))
    bpy.context.view_layer.update()
    return imported


def measure(imported):
    for obj, row in imported:
        if row.get("overall_height_m"):
            return (f"{row['name']} ({row['id']}) mesh Z height {obj.dimensions.z:.6f} m"
                    f" (IFC OverallHeight {row['overall_height_m']:.6f} m)")
    obj, row = next(((obj, row) for obj, row in imported if row["kind"].startswith("IfcWall")), imported[0])
    dims = ", ".join(f"{axis}={value:.6f}" for axis, value in zip("XYZ", obj.dimensions))
    return f"{row['name']} ({row['id']}) mesh dimensions {dims} m"


def preview(imported, path):
    scene = bpy.context.scene
    bounds = [row["bbox"] for _, row in imported]
    low = Vector(tuple(min(box[i] for box in bounds) for i in range(3)))
    high = Vector(tuple(max(box[i + 3] for box in bounds) for i in range(3)))
    center = (low + high) / 2
    size = max((high - low).length, 0.1)
    camera = bpy.data.objects.new("IFC Preview", bpy.data.cameras.new("IFC Preview"))
    scene.collection.objects.link(camera)
    direction = Vector((1, -1.5, 1.0)).normalized()
    camera.location = center + direction * size * 2
    camera.rotation_euler = (-direction).to_track_quat("-Z", "Y").to_euler()
    camera.data.type = "ORTHO"
    camera.data.ortho_scale = size * 1.25
    camera.data.clip_end = max(100.0, size * 4)
    scene.camera = camera
    sun = bpy.data.objects.new("Sun", bpy.data.lights.new("Sun", "SUN"))
    scene.collection.objects.link(sun)
    sun.rotation_euler = (0.45, -0.45, -0.35)
    sun.data.energy = 2.5
    scene.world = scene.world or bpy.data.worlds.new("World")
    if scene.world.node_tree is None:
        scene.world.use_nodes = True
    scene.world.node_tree.nodes["Background"].inputs[0].default_value = (0.48, 0.56, 0.67, 1.0)
    scene.world.node_tree.nodes["Background"].inputs[1].default_value = 0.45
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = 8
    scene.render.resolution_x, scene.render.resolution_y = 640, 480
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    scene.render.filepath = str(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    bpy.ops.render.render(write_still=True)


def main(argv=None) -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("directory", type=Path)
    parser.add_argument("--save", type=Path)
    parser.add_argument("--preview", type=Path)
    parser.add_argument("--cpu", action="store_true", help="render on CPU (the default)")
    args = parser.parse_args(argv)
    for path in (args.directory, args.save, args.preview):
        if path is not None and not path.is_absolute():
            parser.error("all paths must be absolute")
    if args.save and args.save.suffix.lower() != ".blend":
        parser.error("--save requires a .blend path")
    if args.preview and args.preview.suffix.lower() != ".png":
        parser.error("--preview requires a .png path")
    try:
        imported = import_scene(args.directory)
        if args.preview:
            preview(imported, args.preview)
        if args.save:
            args.save.parent.mkdir(parents=True, exist_ok=True)
            bpy.ops.wm.save_as_mainfile(filepath=str(args.save))
        print(f"imported {len(imported)} IFC mesh objects")
        print(measure(imported))
        return 0
    except Exception as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    args = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    sys.exit(main(args))
