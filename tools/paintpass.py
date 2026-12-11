"""Geometry passes for the hand-drawn finish (tools/paintover.py), written beside a still or a film frame.

A scene script turns the passes on once and renders through `render` instead of `bpy.ops.render.render`:

    import paintpass
    paintpass.enable(scene)                                   # before the first render
    paintpass.render(scene, os.path.join(OUT, "render_aerial.png"))

`render` writes the beauty PNG exactly as `render(write_still=True)` would (same view transform) and, beside it,
`render_aerial.npz` with float32 arrays at the render's size, rows top to bottom like the PNG:
  depth (H, W)       distance along the view axis in metres, as Cycles writes it (1e10 where nothing was hit)
  normal (H, W, 3)   world-space normal
  position (H, W, 3) world-space position in metres (anchors brush strokes to surfaces, not to the screen)
  albedo (H, W, 3)   Cycles' diffuse colour, linear
  obj, mat (H, W)    object and material index (set here: 1.. in name order), not anti-aliased; 0 on the sky
                     and on scattered pixels seen through glass or translucent paper (paintover fills those)

Cycles writes every pass only when it saves the render itself as a multilayer EXR (Image.save_render keeps only
Combined), so the render is saved as EXR and the PNG is saved from the same Render Result afterwards. Blender's own
Python reads the EXR with its bundled OpenImageIO, so the painter needs no EXR library.

    blender -b --factory-startup --python-exit-code 1 -P tools/paintpass.py -- --selftest
"""
import os
import sys

import bpy
import numpy as np

PASSES = ("z", "normal", "position", "diffuse_color", "object_index", "material_index")


def enable(scene):
    """Turn the passes on and number every object and material (sorted by name, so the same scene numbers the same)."""
    vl = scene.view_layers[0]
    for p in PASSES:
        setattr(vl, f"use_pass_{p}", True)
    for i, o in enumerate(sorted(bpy.data.objects, key=lambda o: o.name), 1):
        o.pass_index = i
    for i, m in enumerate(sorted(bpy.data.materials, key=lambda m: m.name), 1):
        m.pass_index = i
    return vl


def _exr_settings(im):
    """Switch image settings to a 32-bit multilayer EXR; return a function that puts them back."""
    layered = hasattr(im, "media_type")  # Blender 5 names a multilayer EXR by media type
    keep = (im.media_type if layered else None, im.file_format, im.color_depth)

    def restore():
        if layered:
            im.media_type = keep[0]
        im.file_format, im.color_depth = keep[1], keep[2]

    if layered:
        im.media_type = "MULTI_LAYER_IMAGE"  # leaves OPEN_EXR_MULTILAYER as the only format
    im.file_format = "OPEN_EXR_MULTILAYER"
    im.color_depth = "32"
    im.exr_codec = "ZIP"
    return restore


def read_exr(exr):
    """Every channel of a (multi-part) EXR by name. Blender 5 writes one part per pass, so a reader that only looks
    at the first part sees Combined alone."""
    import OpenImageIO as oiio

    inp = oiio.ImageInput.open(exr)
    if inp is None:
        raise RuntimeError(f"cannot read {exr}: {oiio.geterror()}")
    ch, k = {}, 0
    while inp.seek_subimage(k, 0):
        spec = inp.spec()
        px = np.asarray(inp.read_image(k, 0, 0, spec.nchannels, oiio.FLOAT), np.float32)
        px = px.reshape(spec.height, spec.width, spec.nchannels)
        for i, n in enumerate(spec.channelnames):
            ch[n] = px[:, :, i]
        k += 1
    inp.close()
    return ch


def exr_to_npz(exr, path, layer):
    ch = read_exr(exr)

    def get(*names):
        missing = [f"{layer}.{n}" for n in names if f"{layer}.{n}" not in ch]
        if missing:
            raise KeyError(f"{missing} not in {sorted(ch)}")
        a = np.stack([ch[f"{layer}.{n}"] for n in names], axis=-1)
        return a[..., 0] if len(names) == 1 else a

    # the depth stays as Cycles wrote it (1e10 on the background): through glass and translucent paper the
    # index passes drop to 0 on scattered pixels, so an index of 0 does not mean sky
    depth, obj = get("Depth.Z"), get("Object Index.X")
    np.savez_compressed(
        path,
        depth=depth.astype(np.float32),
        normal=get("Normal.X", "Normal.Y", "Normal.Z"),
        position=get("Position.X", "Position.Y", "Position.Z"),
        albedo=get("Diffuse Color.R", "Diffuse Color.G", "Diffuse Color.B"),
        obj=np.rint(obj).astype(np.int32),
        mat=np.rint(get("Material Index.X")).astype(np.int32),
    )
    return path


def render(scene, png):
    """Render once; write the beauty PNG and the passes beside it (`<png stem>.npz`). Returns the .npz path."""
    png = os.path.abspath(png)
    stem = os.path.splitext(png)[0]
    exr = stem + ".passes.exr"
    keep_path = scene.render.filepath
    restore = _exr_settings(scene.render.image_settings)
    try:
        scene.render.filepath = exr
        bpy.ops.render.render(write_still=True)
    finally:
        restore()
        scene.render.filepath = keep_path
    bpy.data.images["Render Result"].save_render(png, scene=scene)
    out = exr_to_npz(exr, stem + ".npz", scene.view_layers[0].name)
    os.remove(exr)
    return out


def _selftest():
    import tempfile

    for o in list(bpy.data.objects):
        bpy.data.objects.remove(o, do_unlink=True)
    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = 4
    scene.cycles.seed = 3
    scene.render.resolution_x, scene.render.resolution_y = 64, 48
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    scene.view_settings.view_transform = "Khronos PBR Neutral"
    bpy.ops.mesh.primitive_cube_add(size=2, location=(0, 0, 1))
    cube = bpy.context.active_object
    m = bpy.data.materials.new("red")
    m.diffuse_color = (0.8, 0.1, 0.1, 1)
    cube.data.materials.append(m)
    cam = bpy.data.objects.new("cam", bpy.data.cameras.new("cam"))
    scene.collection.objects.link(cam)
    cam.location = (0, -8, 1)
    cam.rotation_euler = (1.5708, 0, 0)
    scene.camera = cam
    tmp = tempfile.mkdtemp(prefix="paintpass-")
    # the plain render, for comparison
    scene.render.filepath = os.path.join(tmp, "plain.png")
    bpy.ops.render.render(write_still=True)
    enable(scene)
    out = render(scene, os.path.join(tmp, "t.png"))
    assert scene.render.image_settings.file_format == "PNG" and scene.render.filepath.endswith("plain.png")
    d = np.load(out)
    h, w = 48, 64
    assert d["depth"].shape == (h, w) and d["normal"].shape == (h, w, 3) and d["position"].shape == (h, w, 3)
    # the cube's front face fills the middle: hit, ~7 m away, facing -y; the top corners are sky
    assert d["obj"][h // 2, w // 2] == cube.pass_index > 0, d["obj"][h // 2, w // 2]
    assert 6.5 < d["depth"][h // 2, w // 2] < 7.5, d["depth"][h // 2, w // 2]
    assert d["normal"][h // 2, w // 2, 1] < -0.9, d["normal"][h // 2, w // 2]
    assert abs(d["position"][h // 2, w // 2, 1] + 1.0) < 0.05, d["position"][h // 2, w // 2]
    # rows run top to bottom like the PNG: the top row is above the cube (sky), the cube's middle is not
    assert d["obj"][0, 0] == 0 and d["depth"][0, 0] >= 1e9
    assert d["mat"][h // 2, w // 2] == m.pass_index
    assert not os.path.exists(os.path.join(tmp, "t.passes.exr"))
    # the beauty PNG matches a plain write_still render (same view transform, same pixels)
    a, b = bpy.data.images.load(os.path.join(tmp, "plain.png")), bpy.data.images.load(os.path.join(tmp, "t.png"))
    pa, pb = np.empty(w * h * 4, np.float32), np.empty(w * h * 4, np.float32)
    a.pixels.foreach_get(pa)
    b.pixels.foreach_get(pb)
    diff = np.abs(pa - pb).max() * 255
    assert diff <= 1.5, diff
    print(f"paintpass selftest ok (beauty differs from a plain render by at most {diff:.2f}/255)")


if __name__ == "__main__" and "--selftest" in sys.argv:
    _selftest()
