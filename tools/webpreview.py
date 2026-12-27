"""The film as a browser preview, before Cycles: the scene a film script builds, its camera, its moving parts, its sun
and lamps, written into one HTML file that plays in three.js through the photoreal kit (physical sky and sky light,
sun shadows, ambient occlusion, motion blur, AgX). The person drags the time bar, plays it, steps frames and jumps to
the film's moments; nothing is rendered on the GPU and the file opens without a server.

    blender -b --factory-startup --python-exit-code 1 -P tools/webpreview.py -- \
        --out blueprint-out/courtyard/preview.html --markers houses/courtyard/timeline.json \
        houses/courtyard/film.py --no-render

Everything after the options is the film script and its own arguments (give it the flag that skips rendering; any
render it still starts is skipped here). `--blend film.blend` opens a saved scene instead of running a script.

What it is for, and what it is not (SKILL.md step 9): the camera path, the timing, the framing, the layout, the build
order and the sun's direction are the scene's own and can be approved on it. Materials are approximations (the
Principled colour, roughness and normal image of each material at `--tex` px, box mapping kept; node effects such
as a clay-to-real wave, flashes and object-attribute tints are not reproduced, the finished material shows
throughout), the sky is the kit's physical sky for the scene's sun rather than its HDRI or world nodes, and lamps
are point and spot lights without bounced light: look, glass and interior light are approved on Cycles stills.

Plants scattered by a geometry-nodes modifier are written as one mesh and a list of places (`--scatter-tris` for each
scatter, drawn instanced), read once at `--scatter-frame`: they follow their object, and a scatter that changes by
itself keeps the arrangement of that frame. A material's `preview_tint` custom property (r, g, b) multiplies its
picture, for a colour its nodes work out in a way the browser cannot follow (a hue shift); a mesh's colour attribute
multiplies it too when the material reads one. `--cuts` names the first frame of each new shot, so the camera and the
sun jump there instead of sweeping between two samples.

`--selftest` builds a small scene (a moving cube, a cut-out leaf grid, a dense sphere over the thinning budget and a scatter),
exports it and checks the file; it needs the two libraries but no GPU and no assets:

    blender -b --factory-startup --python-exit-code 1 -P tools/webpreview.py -- --selftest

Needs three.js r158 (`three.min.js`, the classic build) and the photoreal kit (`photoreal.js`, MCPWorld
`scripts/theme_video_photoreal.js`): `~/.blueprint/web/` or the paths in `~/.blueprint/webpreview.json`
{"three": ..., "kit": ...}.
"""
import argparse
import base64
import gzip
import html
import json
import math
import os
import runpy
import struct
import sys
import tempfile
import time

import bpy
import numpy as np
from mathutils import Matrix, Vector

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lookkit  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
ap = argparse.ArgumentParser(prog="webpreview.py", description=__doc__.split("\n\n")[0])
ap.add_argument("--out", help="the HTML file to write")
ap.add_argument("--selftest", action="store_true", help="export a small built-in scene and check the file")
ap.add_argument("--blend", help="open this .blend instead of running a script")
ap.add_argument("--step", type=int, default=1, help="sample every Nth frame (the viewer interpolates between)")
ap.add_argument("--tex", type=int, default=512, help="longest side of the exported images")
ap.add_argument("--tex-plane", type=int, default=2048, help="longest side of an image on a single flat sheet (the input sketch or plan)")
ap.add_argument("--lights", type=int, default=16, help="the most point/spot/area lamps to keep (strongest first)")
ap.add_argument("--mesh-tris", type=int, default=40_000, help="thin a heavier mesh to this many triangles (scanned plants)")
ap.add_argument("--scatter-tris", type=int, default=150_000, help="triangles a scatter may draw in all (its mesh is thinned to this share, 120 at least)")
ap.add_argument("--scatter-frame", type=int, help="the frame a scatter's places are read at (its object must not be scaled to nothing there)")
ap.add_argument("--cuts", default="", help="the first frame of each new shot, comma separated")
ap.add_argument("--max-tris", type=int, default=1_500_000, help="stop when the unique geometry passes this")
ap.add_argument("--markers", help="JSON of the film's moments: {'T': {name: seconds}} or [{'t': s, 'label': ...}]")
ap.add_argument("--audio", help="the narration or the mix to play with the film (wav, mp3, m4a, ogg)")
ap.add_argument("--audio-offset", type=float, default=0.0, help="seconds into the audio at the film's first frame")
ap.add_argument("--fog", type=float, default=0.0015, help="FogExp2 density of the air (per metre)")
ap.add_argument("--sky", type=float, default=1.0, help="gain of the visible sky (the kit's sky scatters once, so by day it can look like dusk beside sunlit paving; the light it gives is unchanged)")
ap.add_argument("--title", default="")
ap.add_argument("script", nargs="?", help="the film script, then its arguments")
ap.add_argument("args", nargs=argparse.REMAINDER)
a = ap.parse_args(argv)
if a.selftest:
    a.out, a.mesh_tris, a.scatter_frame = os.path.join(tempfile.mkdtemp(prefix="webpreview_test_"), "selftest.html"), 1000, 10
if not a.out:
    ap.error("--out is required")
OUT = os.path.abspath(a.out)  # Blender saves a relative path under C:\, not the current folder
t0 = time.time()


def web_files():
    conf = os.path.join(os.path.expanduser("~"), ".blueprint", "webpreview.json")
    base = os.path.join(os.path.expanduser("~"), ".blueprint", "web")
    paths = {"three": os.path.join(base, "three.min.js"), "kit": os.path.join(base, "photoreal.js")}
    if os.path.exists(conf):
        paths.update(json.load(open(conf, encoding="utf-8")))
    missing = [p for p in paths.values() if not os.path.exists(p)]
    if missing:
        raise SystemExit(f"webpreview: missing {missing}; see this file's docstring")
    return [open(paths[k], encoding="utf-8").read() for k in ("three", "kit")]


THREE_JS, KIT_JS = web_files()  # fail before a long scene build

# ---------------------------------------------------------------- the scene
def selftest_scene():
    sc = bpy.context.scene
    cube = bpy.data.objects["Cube"]
    for f, x in ((1, 0.0), (10, 4.0)):
        cube.location.x = x
        cube.keyframe_insert("location", frame=f)
    sc.frame_start, sc.frame_end = 1, 10
    leaf_img = bpy.data.images.new("leaf", 8, 8, alpha=True)
    leaf = bpy.data.materials.new("leaf")
    nt = leaf.node_tree
    tex, bsdf = nt.nodes.new("ShaderNodeTexImage"), next(n for n in nt.nodes if n.bl_idname == "ShaderNodeBsdfPrincipled")
    tex.image = leaf_img
    nt.links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])
    nt.links.new(tex.outputs["Alpha"], bsdf.inputs["Alpha"])
    bpy.ops.mesh.primitive_grid_add(x_subdivisions=120, y_subdivisions=120, size=4, location=(0, 3, 1))
    bpy.context.object.data.materials.append(leaf)
    bpy.ops.mesh.primitive_uv_sphere_add(segments=128, ring_count=64, location=(0, -3, 1))
    bpy.ops.object.light_add(type="SUN", rotation=(0.6, 0.2, 0.4))
    bpy.context.object.data.energy = 4.0
    bpy.ops.mesh.primitive_cone_add(location=(0, 0, -50))  # 12 cones on a grid's points; the grid grows from flat
    cone = bpy.context.object
    cone.hide_render = True
    bpy.ops.mesh.primitive_grid_add(x_subdivisions=3, y_subdivisions=2, size=6, location=(9, 0, 0))
    bed = bpy.context.object
    t = bpy.data.node_groups.new("scatter", "GeometryNodeTree")
    t.interface.new_socket("Geometry", in_out="INPUT", socket_type="NodeSocketGeometry")
    t.interface.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
    gi, go, info, on = (t.nodes.new(k) for k in ("NodeGroupInput", "NodeGroupOutput", "GeometryNodeObjectInfo", "GeometryNodeInstanceOnPoints"))
    info.inputs["Object"].default_value, info.inputs["As Instance"].default_value = cone, True
    t.links.new(gi.outputs[0], on.inputs["Points"])
    t.links.new(info.outputs["Geometry"], on.inputs["Instance"])
    t.links.new(on.outputs[0], go.inputs[0])
    bed.modifiers.new("scatter", "NODES").node_group = t
    for f, z in ((1, 0.0), (10, 1.0)):
        bed.scale.z = z
        bed.keyframe_insert("scale", frame=f)


if a.selftest:
    selftest_scene()
elif a.blend:
    bpy.ops.wm.open_mainfile(filepath=os.path.abspath(a.blend))
elif a.script:
    sys.argv = [sys.argv[0], "--", *a.args]
    with lookkit.no_render(say=True):
        runpy.run_path(os.path.abspath(a.script), run_name="__main__")
else:
    raise SystemExit("give a film script or --blend")

scene = bpy.context.scene
FPS = scene.render.fps / scene.render.fps_base
FRAMES = list(range(scene.frame_start, scene.frame_end + 1, max(1, a.step)))
if FRAMES[-1] != scene.frame_end:
    FRAMES.append(scene.frame_end)
CUTS = sorted(int(c) for c in a.cuts.split(",") if c)
FRAMES = sorted({*FRAMES, *(f for c in CUTS for f in (c - 1, c) if scene.frame_start <= f <= scene.frame_end)})
N = len(FRAMES)
W, H = scene.render.resolution_x, scene.render.resolution_y
print(f"webpreview: scene ready in {time.time() - t0:.0f} s; {N} samples of frames {FRAMES[0]}-{FRAMES[-1]} at {FPS:g} fps", flush=True)

# Blender is Z up, three.js Y up: (x, y, z) -> (x, z, -y). Objects take C M C^-1 and their vertices C v; a camera or a
# lamp keeps its own axes (both look down local -Z with Y up), so it takes C M.
C = Matrix(((1, 0, 0, 0), (0, 0, 1, 0), (0, -1, 0, 0), (0, 0, 0, 1)))
CI = C.inverted()


def pose(m):
    loc, q, s = m.decompose()
    return (loc.x, loc.y, loc.z, q.x, q.y, q.z, q.w, s.x, s.y, s.z)


# ---------------------------------------------------------------- binary blob
blob, BLOB_LEN = [], [0]


def put(arr):
    b = np.ascontiguousarray(arr).tobytes()
    off = BLOB_LEN[0]
    blob.append(b)
    pad = (-len(b)) % 4
    if pad:
        blob.append(b"\0" * pad)
    BLOB_LEN[0] += len(b) + pad
    return [off, len(b)]


# ---------------------------------------------------------------- materials and images
images, image_index = [], {}
tmpdir = tempfile.mkdtemp(prefix="webpreview_")


def upstream(sock, kinds, seen=None):
    """First node of one of `kinds` feeding a socket, breadth first."""
    seen = seen or set()
    queue = [l.from_node for l in sock.links]
    while queue:
        n = queue.pop(0)
        if n.name in seen:
            continue
        seen.add(n.name)
        if n.bl_idname in kinds:
            return n
        queue += [l.from_node for s in n.inputs for l in s.links]
    return None


def feeds_from(node, test):
    seen, queue = set(), [node]
    while queue:
        n = queue.pop(0)
        if n.name in seen:
            continue
        seen.add(n.name)
        if test(n):
            return True
        queue += [l.from_node for s in n.inputs for l in s.links]
    return False


def obj_attr(n):
    return n.bl_idname == "ShaderNodeAttribute" and n.attribute_type == "OBJECT"


def encode(img, alpha, size):
    """An image scaled to `size` on its longest side, as JPEG (PNG when its alpha is a cut-out): a blob reference."""
    if img.size[0] == 0:
        img.reload()
    w, h = img.size
    if not (w and h):
        return None
    k = min(1.0, size / max(w, h))
    cp = img.copy()
    cp.scale(max(1, int(w * k)), max(1, int(h * k)))
    path = os.path.join(tmpdir, f"{len(images)}_{size}.{'png' if alpha else 'jpg'}")
    cp.filepath_raw = path
    cp.file_format = "PNG" if alpha else "JPEG"
    cp.save(filepath=path, quality=82)
    bpy.data.images.remove(cp)
    return put(np.frombuffer(open(path, "rb").read(), np.uint8))


def image(tex, alpha):
    img = tex.image
    key = (img.name, alpha)
    if key in image_index:
        return image_index[key]
    idx = None
    try:
        data = encode(img, alpha, a.tex)
        if data:
            images.append({"mime": "image/png" if alpha else "image/jpeg", "data": data, "src": [img.name, alpha]})
            idx = len(images) - 1
    except Exception as e:  # a missing or unreadable image leaves the material its flat colour
        print(f"webpreview: image {img.name}: {e}", flush=True)
    image_index[key] = idx
    return idx


def mapping(tex):
    """How an image is laid on: ('uv',) or ('box', scale, offset, attribute) from object coordinates."""
    vec = tex.inputs["Vector"]
    if not vec.is_linked:
        return ("uv",)
    mp = upstream(vec, {"ShaderNodeMapping"})
    scale = list(mp.inputs["Scale"].default_value) if mp and "Scale" in mp.inputs else [1, 1, 1]
    loc = list(mp.inputs["Location"].default_value) if mp and "Location" in mp.inputs else [0, 0, 0]
    tc = upstream(vec, {"ShaderNodeTexCoord", "ShaderNodeUVMap"})
    if tc is None or tc.bl_idname == "ShaderNodeUVMap" or not any(o.is_linked for o in tc.outputs if o.name in ("Object", "Generated")):
        return ("uv",)
    at = upstream(vec, {"ShaderNodeAttribute"})  # an object attribute added to the coordinates (a part's rest offset)
    return ("box", scale, loc, at.attribute_name if at is not None and at.attribute_type == "OBJECT" else "")


def material(m):
    d = {"color": [0.5, 0.5, 0.5], "rough": 0.6, "metal": 0.0, "name": m.name if m else ""}
    if m is None:
        return d, ("uv",)
    d["color"] = list(m.diffuse_color[:3])
    nt = m.node_tree if m.node_tree else None
    if nt is None:
        return d, ("uv",)
    nodes = list(nt.nodes)
    kinds = {n.bl_idname for n in nodes}
    pr = [n for n in nodes if n.bl_idname == "ShaderNodeBsdfPrincipled"]

    def score(n):
        imgs = sum(1 for s in n.inputs if s.is_linked and upstream(s, {"ShaderNodeTexImage"}))
        tinted = n.inputs["Base Color"].is_linked and feeds_from(n.inputs["Base Color"].links[0].from_node, obj_attr)
        return (imgs, not tinted)

    mp = ("uv",)
    if pr:
        p = max(pr, key=score)
        bc = p.inputs["Base Color"]
        d["color"] = list(bc.default_value[:3])
        d["rough"] = float(p.inputs["Roughness"].default_value)
        d["metal"] = float(p.inputs["Metallic"].default_value)
        alpha = p.inputs["Alpha"]
        t = upstream(bc, {"ShaderNodeTexImage"}) if bc.is_linked else None
        if t is not None and t.image:
            at = upstream(alpha, {"ShaderNodeTexImage"}) if alpha.is_linked else None
            d["map"] = image(t, at == t)  # ==: bpy hands out a new wrapper for the same node, so `is` can fail
            if at is not None and at.image:
                d["alphaTest"] = 0.5
                if at != t:  # a separate cut-out image
                    d["alphaMap"] = image(at, False)
            d["color"] = list(m.get("preview_tint", (1, 1, 1)))
            if feeds_from(bc.links[0].from_node, lambda n: n.bl_idname == "ShaderNodeVertexColor" or
                          n.bl_idname == "ShaderNodeAttribute" and n.attribute_type == "GEOMETRY"):
                d["vertexColour"] = True
            mp = mapping(t)
        elif bc.is_linked:
            rgb = upstream(bc, {"ShaderNodeRGB"})
            if rgb is not None:
                d["color"] = list(rgb.outputs[0].default_value[:3])
        r = p.inputs["Roughness"]
        t = upstream(r, {"ShaderNodeTexImage"}) if r.is_linked else None
        if t is not None and t.image:
            d["roughMap"], d["rough"] = image(t, False), 1.0
        nm = upstream(p.inputs["Normal"], {"ShaderNodeNormalMap"}) if p.inputs["Normal"].is_linked else None
        if nm is not None:
            t = upstream(nm.inputs["Color"], {"ShaderNodeTexImage"})
            if t is not None and t.image:
                d["normalMap"], d["normalScale"] = image(t, False), float(nm.inputs["Strength"].default_value)
        es = p.inputs.get("Emission Strength")
        ec = p.inputs.get("Emission Color") or p.inputs.get("Emission")
        if es is not None and not es.is_linked and es.default_value > 0 and ec is not None and not ec.is_linked:
            d["emissive"] = [c * es.default_value for c in ec.default_value[:3]]
        tw = p.inputs.get("Transmission Weight") or p.inputs.get("Transmission")
        if (tw is not None and tw.default_value > 0.5) or (not alpha.is_linked and alpha.default_value < 0.5):
            d["glass"] = True
    else:
        em = next((n for n in nodes if n.bl_idname == "ShaderNodeEmission"), None)
        df = next((n for n in nodes if n.bl_idname in ("ShaderNodeBsdfDiffuse", "ShaderNodeBsdfGlossy", "ShaderNodeBsdfAnisotropic")), None)
        if em is not None and not em.inputs["Color"].is_linked and df is None:
            d["emissive"] = [c * em.inputs["Strength"].default_value for c in em.inputs["Color"].default_value[:3]]
            d["color"] = [0, 0, 0]
        elif df is not None:
            d["color"] = list(df.inputs["Color"].default_value[:3])
    if "ShaderNodeBsdfGlass" in kinds or ("ShaderNodeFresnel" in kinds and "ShaderNodeBsdfTransparent" in kinds) or "glass" in m.name.lower():
        d["glass"] = True
    elif "ShaderNodeBsdfTranslucent" in kinds and "ShaderNodeBsdfTransparent" in kinds:  # voile: daylight and the view come through
        d["opacity"] = 0.6
    return d, mp


materials, mat_index, mat_map, mat_faces = [], {}, {}, {}


def mat_id(m):
    key = m.name if m else ""
    if key not in mat_index:
        d, mp = material(m)
        materials.append(d)
        mat_index[key] = len(materials) - 1
        mat_map[key] = mp
    return mat_index[key]


# ---------------------------------------------------------------- geometry
meshes, mesh_index, tris_total = [], {}, [0]


def geometry(ob, mats, rest, budget):
    """Triangles of an evaluated object in three.js axes, by material: positions, normals, uv, indices, groups."""
    me = ob.to_mesh()
    try:
        me.calc_loop_triangles()
        nl, nt = len(me.loops), len(me.loop_triangles)
        if nt == 0:
            return None
        co = np.empty(len(me.vertices) * 3, np.float32)
        me.vertices.foreach_get("co", co)
        vi = np.empty(nl, np.int32)
        me.loops.foreach_get("vertex_index", vi)
        cn = np.empty(nl * 3, np.float32)
        me.corner_normals.foreach_get("vector", cn)
        tl = np.empty(nt * 3, np.int32)
        me.loop_triangles.foreach_get("loops", tl)
        tm = np.empty(nt, np.int32)
        me.loop_triangles.foreach_get("material_index", tm)
        pid = np.empty(nt, np.int32)
        me.loop_triangles.foreach_get("polygon_index", pid)
        tn = np.empty(nt * 3, np.float32)
        me.loop_triangles.foreach_get("normal", tn)
        pos = co.reshape(-1, 3)[vi]
        nrm = cn.reshape(-1, 3)
        uv = np.zeros((nl, 2), np.float32)
        if me.uv_layers.active:
            me.uv_layers.active.data.foreach_get("uv", uv.reshape(-1))
        ca = me.color_attributes.active_color if any(materials[m].get("vertexColour") for m in mats) else None
        if ca is not None:
            col = np.empty(len(ca.data) * 4, np.float32)
            ca.data.foreach_get("color", col)  # scene linear
            col = col.reshape(-1, 4)[:, :3]
            col = col if ca.domain == "CORNER" else col[vi]
        tl, tn = tl.reshape(-1, 3), tn.reshape(-1, 3)
        tm = np.clip(tm, 0, max(0, len(mats) - 1))
        for slot, mid in enumerate(mats):  # box-mapped images: uv from object coordinates on the dominant axis
            mp = mat_map[materials[mid]["name"]]
            if mp[0] != "box":
                continue
            sel = tm == slot
            if not sel.any():
                continue
            _, scale, loc, attr = mp
            off = np.array(rest.get(attr, (0, 0, 0)) if attr else (0, 0, 0), np.float32)
            p = (pos + off) * np.array(scale, np.float32) + np.array(loc, np.float32)
            ax = np.abs(tn[sel]).argmax(1)
            corners = tl[sel]
            for k, (u, v) in enumerate(((1, 2), (0, 2), (0, 1))):
                c = corners[ax == k].reshape(-1)
                uv[c] = p[c][:, [u, v]]
        if nt > budget:
            tl, tm = thin(tl, tm, pid, pos, mats, budget)
        used, tl = np.unique(tl.reshape(-1), return_inverse=True)  # keep only the loops the triangles use
        tl = tl.reshape(-1, 3)
        pos, nrm, uv, nl, nt = pos[used], nrm[used], uv[used], len(used), len(tl)
        order = np.argsort(tm, kind="stable")
        tl, tm = tl[order], tm[order]
        groups = []
        for slot in np.unique(tm):
            idx = np.nonzero(tm == slot)[0]
            groups.append([int(idx[0]) * 3, int(len(idx)) * 3, int(mats[slot]) if mats else 0])
        pos3 = np.stack([pos[:, 0], pos[:, 2], -pos[:, 1]], 1).astype(np.float32)
        nrm3 = np.stack([nrm[:, 0], nrm[:, 2], -nrm[:, 1]], 1)
        nrm16 = np.clip(np.round(nrm3 * 32767), -32767, 32767).astype(np.int16)
        idx = tl.reshape(-1).astype(np.uint32 if nl > 65535 else np.uint16)
        tris_total[0] += nt
        out = {"pos": put(pos3), "nrm": put(nrm16), "uv": put(uv), "idx": put(idx), "wide": nl > 65535, "groups": groups}
        if ca is not None:
            out["col"] = put(np.round(np.clip(col[used], 0, 1) * 65535).astype(np.uint16))
        return out
    finally:
        ob.to_mesh_clear()


def thin(tl, tm, pid, pos, mats, budget):
    """A heavy mesh down to about `budget` triangles. Cut-out foliage keeps a random share of its cards, each grown
    about its centre so the crown keeps its cover; solid parts (bark, rock) are clustered on a grid. `pos` is changed
    in place; returns the triangles (loop indices) and their material slots."""
    cut = np.array([bool(materials[m].get("alphaTest")) for m in mats] or [False])
    leaf = cut[np.clip(tm, 0, len(cut) - 1)]
    n_leaf, n_solid = int(leaf.sum()), int((~leaf).sum())
    solid_budget = min(n_solid, int(budget * (0.35 if n_leaf else 1.0)))
    keep = ~leaf
    if n_leaf:
        kf = min(1.0, (budget - solid_budget) / n_leaf)
        chosen = np.random.default_rng(7).random(int(pid.max()) + 1) < kf
        keep_leaf = leaf & chosen[pid]
        loops = tl[keep_leaf].reshape(-1)
        owner = np.repeat(pid[keep_leaf], 3)
        cnt = np.bincount(owner)
        grow = min(2.5, math.sqrt(1 / max(kf, 1e-6)))
        for c in range(3):
            centre = np.bincount(owner, weights=pos[loops, c]) / np.maximum(cnt, 1)
            first = np.unique(loops, return_index=True)[1]  # a loop shared by two triangles of a card moves once
            lp, ow = loops[first], owner[first]
            pos[lp, c] = centre[ow] + (pos[lp, c] - centre[ow]) * grow
        keep = keep | keep_leaf
    if n_solid > solid_budget:
        st, sm = tl[~leaf], tm[~leaf]
        sl = np.unique(st)
        p = pos[sl]
        lo, size = p.min(0), np.ptp(p, 0).max() + 1e-6
        rep = np.arange(len(pos))
        for res in (512, 256, 128, 64, 32, 16, 8):  # the finest grid that meets the budget
            cell = np.floor((p - lo) / (size / res)).astype(np.int64)
            key = (cell[:, 0] * (res + 1) + cell[:, 1]) * (res + 1) + cell[:, 2]
            _, first, inv = np.unique(key, return_index=True, return_inverse=True)
            rep[sl] = sl[first[inv]]
            r = rep[st]
            ok = (r[:, 0] != r[:, 1]) & (r[:, 1] != r[:, 2]) & (r[:, 0] != r[:, 2])
            if ok.sum() <= solid_budget:
                break
        return np.concatenate([tl[keep & leaf], r[ok]]), np.concatenate([tm[keep & leaf], sm[ok]])
    return tl[keep], tm[keep]


def mesh_id(ob_eval, src, budget=a.mesh_tris):
    mats = [mat_id(s.material) for s in src.material_slots] or [mat_id(None)]
    for m in mats:  # the most faces of any mesh a material is on: a single sheet gets its picture sharper
        mat_faces[m] = max(mat_faces.get(m, 0), len(ob_eval.data.polygons))
    box = any(mat_map[materials[m]["name"]][0] == "box" for m in mats)
    rest = {k: tuple(src[k]) for k in src.keys() if box and hasattr(src[k], "__len__") and len(src[k]) == 3}
    key = (ob_eval.data.name, tuple(mats), tuple(sorted(rest.items())) if box else (), budget)
    if key not in mesh_index:
        if tris_total[0] > a.max_tris:
            raise SystemExit(f"webpreview: over {a.max_tris} triangles of unique geometry; hide heavy objects or raise --max-tris")
        mesh_index[key] = len(meshes)
        meshes.append(geometry(ob_eval, mats, rest, budget))
    return mesh_index[key]


def hidden(ob):
    return ob.hide_render or any(c.hide_render for c in ob.users_collection)


# ---------------------------------------------------------------- sample the film
tracks, obj_mesh = {}, {}
cam_track = np.zeros((N, 11), np.float32)  # pose (10) + vertical fov in degrees
exposure = np.zeros(N, np.float32)
suns = [o for o in scene.objects if o.type == "LIGHT" and o.data.type == "SUN"]
lamps = [o for o in scene.objects if o.type == "LIGHT" and o.data.type in ("POINT", "SPOT", "AREA")]
sun_track = np.zeros((len(suns), N, 7), np.float32)  # direction to the sun (3), strength, colour (3)
lamp_track = np.zeros((len(lamps), N, 11), np.float32)  # pose (10), power
clip = [0.1, 1000.0]


def scatter_instances():
    """(evaluated instance, its scatter object, its source object) of every geometry-nodes instance of a mesh."""
    for inst in bpy.context.evaluated_depsgraph_get().object_instances:
        par = inst.parent.original if inst.is_instance and inst.parent else None
        if par is not None and par.type == "MESH" and inst.object.type == "MESH":
            yield inst, par, inst.object.original


# A scatter's plants keep their places about their object: read once here, then only the object is sampled.
scatters = {}  # (scatter object, source object) -> {"places", "mesh"}
scene.frame_set(a.scatter_frame if a.scatter_frame is not None else FRAMES[0])
faces = {}
for inst, par, src in scatter_instances():
    s = scatters.setdefault((par.name, src.name), {"places": [], "mesh": None})
    s["places"].append(C @ inst.parent.matrix_world.inverted() @ inst.matrix_world @ CI)
    faces[par.name, src.name] = len(inst.object.data.polygons)
for inst, par, src in scatter_instances():
    s = scatters[par.name, src.name]
    if s["mesh"] is None:
        whole = sum(n for (p, _), n in faces.items() if p == par.name)
        share = faces[par.name, src.name] / max(1, whole)
        s["mesh"] = mesh_id(inst.object, src, max(120, int(a.scatter_tris * share / len(s["places"]))))
dg = bpy.context.evaluated_depsgraph_get()
# with its modifier off, a scatter would show the points or the ground it is spread on: skip it unless it showed that too
bare = {p for p, _ in scatters if not len(bpy.data.objects[p].evaluated_get(dg).data.polygons)}
for p in {p for p, _ in scatters}:
    for m in bpy.data.objects[p].modifiers:
        if m.type == "NODES":
            m.show_viewport = False
    tracks[p, "", "scatter"] = np.full((N, 10), np.nan, np.float32)
if scatters:
    print(f"webpreview: {len(scatters)} scattered meshes, {sum(len(s['places']) for s in scatters.values())} places, "
          f"{sum(len(s['places']) * sum(g[1] for g in meshes[s['mesh']]['groups']) // 3 for s in scatters.values() if meshes[s['mesh']])} triangles drawn", flush=True)
for i, f in enumerate(FRAMES):
    scene.frame_set(f)
    dg = bpy.context.evaluated_depsgraph_get()
    for inst in dg.object_instances:
        ob = inst.object
        if ob.type != "MESH":
            continue
        src, par = ob.original, inst.parent.original if inst.is_instance and inst.parent else None
        if (hidden(src) or src.name in bare) and not inst.is_instance or (par is not None and hidden(par)):
            continue
        key = (par.name if par else "", src.name, tuple(inst.persistent_id) if inst.is_instance else ())
        if key not in obj_mesh:
            m = mesh_id(ob, src)
            if meshes[m] is None:
                obj_mesh[key] = None
                continue
            obj_mesh[key] = m
            tracks[key] = np.full((N, 10), np.nan, np.float32)
        if obj_mesh[key] is None:
            continue
        tracks[key][i] = pose(C @ inst.matrix_world @ CI)
    for p in {p for p, _ in scatters}:
        if not hidden(bpy.data.objects[p]):
            tracks[p, "", "scatter"][i] = pose(C @ bpy.data.objects[p].evaluated_get(dg).matrix_world @ CI)
    cam = scene.camera
    cd = cam.data
    sx = cd.sensor_width if cd.sensor_fit != "VERTICAL" else cd.sensor_height * W / H
    fov_h = 2 * math.atan(sx / 2 / cd.lens) if cd.type == "PERSP" else math.radians(30)
    if cd.sensor_fit == "VERTICAL" or (cd.sensor_fit == "AUTO" and H > W):
        fov_v = 2 * math.atan((cd.sensor_height if cd.sensor_fit == "VERTICAL" else cd.sensor_width) / 2 / cd.lens)
    else:
        fov_v = 2 * math.atan(math.tan(fov_h / 2) * H / W)
    cam_track[i, :10] = pose(C @ cam.matrix_world)
    cam_track[i, 10] = math.degrees(fov_v)
    clip = [min(clip[0], cd.clip_start), max(clip[1], cd.clip_end)]
    exposure[i] = scene.view_settings.exposure
    for k, s in enumerate(suns):
        d = (C @ s.matrix_world).to_3x3() @ Vector((0, 0, 1))
        sun_track[k, i] = (*d.normalized(), 0 if hidden(s) else s.data.energy, *s.data.color)
    for k, l in enumerate(lamps):
        lamp_track[k, i] = (*pose(C @ l.matrix_world), 0 if hidden(l) else l.data.energy)
    if i % 60 == 0:
        print(f"webpreview: frame {f} ({i + 1}/{N}), {len(tracks)} objects, {tris_total[0]} triangles, {time.time() - t0:.0f} s", flush=True)

# ---------------------------------------------------------------- write
for m, d in enumerate(materials):
    if mat_faces.get(m, 99) > 2:
        continue
    d["sheet"] = True  # a sheet lying a few mm over a desk: the viewer draws it in front so the depth buffer cannot lose it
    if d.get("map") is not None:
        im = images[d["map"]]
        im["data"] = encode(bpy.data.images[im["src"][0]], im["src"][1], a.tex_plane) or im["data"]
objects = []
for key, tr in tracks.items():
    seen = ~np.isnan(tr[:, 0])
    if not seen.any():
        continue
    vis = np.diff(np.concatenate([[0], seen.astype(np.int8), [0]]))
    runs = np.stack([np.nonzero(vis == 1)[0], np.nonzero(vis == -1)[0]], 1).tolist()  # [first, end) samples shown
    rows = np.nonzero(seen)[0]
    filled = tr.copy()  # hold the pose before the first and after the last sample it is seen
    for c in range(10):
        filled[:, c] = np.interp(np.arange(N), rows, tr[rows, c])
    moving = np.nonzero(np.abs(np.diff(filled, axis=0)).max(1) > 1e-6)[0]
    o = {"mesh": obj_mesh.get(key), "vis": runs if runs != [[0, N]] else None}
    if len(moving):
        lo, hi = int(moving[0]), int(moving[-1]) + 2
        o["from"], o["track"] = lo, put(filled[lo:hi])
    else:
        o["pose"] = [round(float(v), 5) for v in filled[0]]
    if key[2] == "scatter":  # one object for each mesh of the scatter; three.js reads matrices column by column
        objects += [{**o, "mesh": s["mesh"], "places": put(np.array([m.transposed() for m in s["places"]], np.float32))}
                    for (p, _), s in scatters.items() if p == key[0] and meshes[s["mesh"]]]
    else:
        objects.append(o)

keep = sorted(range(len(lamps)), key=lambda k: -float(lamp_track[k, :, 10].max()))[:a.lights]
lights = [{"type": lamps[k].data.type, "color": list(lamps[k].data.color), "track": put(lamp_track[k]),
           "angle": float(getattr(lamps[k].data, "spot_size", math.radians(160))), "blend": float(getattr(lamps[k].data, "spot_blend", 0.5)),
           "radius": float(getattr(lamps[k].data, "shadow_soft_size", 0.1))}
          for k in keep if lamp_track[k, :, 10].max() > 0]

markers = [{"t": (m.frame - FRAMES[0]) / FPS, "label": m.name} for m in scene.timeline_markers]
if a.markers:
    mk = json.load(open(a.markers, encoding="utf-8"))
    if isinstance(mk, dict) and isinstance(mk.get("T"), dict):
        markers += [{"t": float(v), "label": k} for k, v in mk["T"].items()]
    elif isinstance(mk, list):
        markers += [{"t": float(m["t"]), "label": str(m.get("label", ""))} for m in mk]
markers.sort(key=lambda m: m["t"])

head = {"title": a.title or os.path.splitext(os.path.basename(bpy.data.filepath or a.script or "film"))[0],
        "fps": FPS, "frames": FRAMES, "cuts": CUTS, "size": [W, H], "clip": clip, "fog": a.fog, "sky": a.sky,
        "materials": materials, "images": images, "meshes": meshes, "objects": objects,
        "camera": put(cam_track), "exposure": exposure.round(3).tolist(),
        "suns": [{"track": put(sun_track[k])} for k in range(len(suns))], "lights": lights, "markers": markers}
if a.audio:
    ext = os.path.splitext(a.audio)[1].lower().lstrip(".")
    head["audio"] = {"mime": {"mp3": "audio/mpeg", "m4a": "audio/mp4", "ogg": "audio/ogg"}.get(ext, "audio/wav"),
                     "data": put(np.frombuffer(open(os.path.abspath(a.audio), "rb").read(), np.uint8)), "offset": a.audio_offset}
hb = json.dumps(head, separators=(",", ":")).encode("utf-8")
hb += b" " * ((-len(hb)) % 4)
payload = gzip.compress(struct.pack("<I", len(hb)) + hb + b"".join(blob), 6)
page = open(os.path.join(HERE, "webpreview.html"), encoding="utf-8").read().replace("__TITLE__", html.escape(head["title"]))
for mark, text in (("/*THREE*/", THREE_JS), ("/*KIT*/", KIT_JS), ("__DATA__", base64.b64encode(payload).decode("ascii"))):
    before, after = page.split(mark, 1)  # split, not replace: the inserted libraries must not be searched again
    page = before + text + after
os.makedirs(os.path.dirname(OUT), exist_ok=True)
with open(OUT, "w", encoding="utf-8", newline="\n") as fh:
    fh.write(page)
moving = sum(1 for o in objects if "track" in o)
print(f"webpreview: {OUT} ({os.path.getsize(OUT) / 1e6:.1f} MB): {len(objects)} objects ({moving} moving), {len(meshes)} meshes, "
      f"{tris_total[0]} triangles, {len(materials)} materials, {len(images)} images, {len(suns)} suns, {len(lights)} lamps, "
      f"{len(markers)} markers, {time.time() - t0:.0f} s", flush=True)

if a.selftest:  # read the file back the way the viewer does
    text = open(OUT, encoding="utf-8").read()
    raw = gzip.decompress(base64.b64decode(text.split("const DATA = '", 1)[1].split("'", 1)[0]))
    hl = struct.unpack("<I", raw[:4])[0]
    h = json.loads(raw[4:4 + hl])
    moving = [o for o in h["objects"] if "track" in o]
    beds = [o for o in h["objects"] if "places" in o]
    assert len(h["objects"]) == 4 and len(moving) == 2 and len(beds) == 1, h["objects"]
    assert all(o["track"][1] == 10 * 10 * 4 and o["from"] == 0 for o in moving), moving
    ref = beds[0]["places"]  # one 4x4 matrix a cone, about the bed, unscaled although the bed starts flat
    pl = np.frombuffer(raw, np.float32, ref[1] // 4, 4 + hl + ref[0]).reshape(-1, 4, 4)
    n = len(bpy.data.objects["Grid.001"].data.vertices)
    assert len(pl) == n and np.allclose(pl[:, :3, :3], np.eye(3), atol=1e-5) and np.ptp(pl[:, 3, 0]) > 5.9, pl
    tris = sorted(sum(g[1] for g in m["groups"]) // 3 for m in h["meshes"] if m)
    tris.remove(62)  # the cone
    assert tris[0] == 12 and all(t <= 1100 for t in tris), tris  # the cube whole, the grid and the sphere thinned
    assert h["camera"][1] == len(h["frames"]) * 11 * 4 and len(h["suns"]) == 1, h["camera"]
    leaf = next(m for m in h["materials"] if m["name"] == "leaf")
    assert leaf["alphaTest"] and "alphaMap" not in leaf and h["images"][leaf["map"]]["mime"] == "image/png", leaf
    assert any(m.get("alphaTest") for m in h["materials"]) and "/*THREE*/" not in text and "__DATA__" not in text
    print(f"webpreview selftest ok: {tris} triangles after thinning", flush=True)
