"""Korean street-front facades on building footprints (route.json "buildings", tools/route.py), for the route guide
scene (tools/route_scene.py). A building whose wall faces the walk within REACH metres gets a dressed front on those
walls; everything else stays a massing block. No text anywhere: sign bands are blank coloured boards.

What a dressed front has, by the building's use (route.USE_GROUPS) and floor count:
  * ground floor of shops, offices and public buildings, and of about half the 2-7 storey houses and villas (the
    corner-shop 다가구 and 근린생활 ground floors): shop bays 3-4.5 m wide with glazing, aluminium mullions, a blank sign
    band per bay, an awning over some bays and a roller shutter on a few;
  * upper floors: a window grid (glass, frame, sill), offices a ribbon of wider panes; on 2-7 storey houses and villas an
    outdoor air-conditioning unit under some windows and a railing in front of some full-height windows;
  * roof: a parapet on every wall, and on 2-7 storey buildings of 60 m2 or more a rooftop water tank (FRP panels) on a
    steel stand;
  * walls: tile, face brick, painted concrete or stone panels by building (seeded by its id), UV-mapped (U along the
    wall, V up) so the pattern keeps its size on every wall.

The air-conditioning unit and the roller shutter are Poly Haven models (CC0, ~/.blueprint/polyhaven, see its
LICENCE.md; the air-conditioner's rating sticker is removed in the _notext copy). When a file is missing the same piece
is a plain box, and the scene says so.

Planning is plain Python (`plan(...)`, `front_edges(...)`, `python facade.py --selftest`); `build(...)` needs bpy.
"""
import hashlib
import math
import os
import random
import sys

RECESS = 1.4            # depth of a shop bay behind its glass (m): the glass shows a room, not a slab
REACH = 30.0            # a wall whose middle is within this of the walk, facing it, is dressed
MIN_WALL = 2.5          # shorter walls stay plain
BAY = 3.6               # target shop bay width (m)
WINDOW_PITCH = 2.8      # target window spacing on upper floors (m)
POLYHAVEN = os.path.join(os.path.expanduser("~"), ".blueprint", "polyhaven")
AIRCON = os.path.join(POLYHAVEN, "exterior_aircon_unit", "exterior_aircon_unit_notext_2k.gltf")
SHUTTER = os.path.join(POLYHAVEN, "rollershutter_door", "rollershutter_door_notext_1k.gltf")

# wall finishes: (name, rgb, texture, tile width m, tile height m)
WALLS = [("beige tile", (0.70, 0.64, 0.54), "tile", 0.60, 0.30),
         ("face brick", (0.47, 0.27, 0.21), "tile", 0.21, 0.065),
         ("white paint", (0.72, 0.71, 0.68), "paint", 0, 0),   # road views: towers read off-white, never white
         ("grey paint", (0.58, 0.58, 0.56), "paint", 0, 0),
         ("cream stone", (0.74, 0.68, 0.57), "tile", 0.90, 0.60),
         ("light brick", (0.66, 0.55, 0.45), "tile", 0.21, 0.065)]
BRICK_WEIGHTS = [0.15, 0.40, 0.10, 0.05, 0.05, 0.25]   # per WALLS entry
TOWER_WEIGHTS = [0.0, 0.0, 0.45, 0.25, 0.30, 0.0]
STATION_WALL = ("station curtain wall", (0.06, 0.08, 0.10), "curtain", 1.5, 2.2)
STATION_BAND = 3.2   # the station's ground storey: dark tinted glass between the columns (road view s85)
SIGNS = [(0.90, 0.90, 0.88), (0.10, 0.20, 0.45), (0.65, 0.10, 0.10), (0.10, 0.40, 0.25), (0.90, 0.68, 0.10),
         (0.15, 0.15, 0.16), (0.30, 0.55, 0.75)]
AWNINGS = [(0.55, 0.12, 0.10), (0.12, 0.30, 0.20), (0.20, 0.25, 0.45), (0.75, 0.70, 0.60)]


def _rng(*parts):
    return random.Random(int(hashlib.sha1("|".join(map(str, parts)).encode()).hexdigest()[:12], 16))


def area(poly):
    return sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(poly, poly[1:] + poly[:1])) / 2.0


def ccw(poly):
    poly = [tuple(p) for p in poly]
    return poly if area(poly) > 0 else poly[::-1]


def _seg_dist(p, a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    ln2 = dx * dx + dy * dy or 1e-12
    t = max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / ln2))
    q = (a[0] + t * dx, a[1] + t * dy)
    return math.hypot(p[0] - q[0], p[1] - q[1]), q


def front_edges(outline, walk, reach=REACH, min_len=MIN_WALL):
    """Walls of a footprint that face the walk: the walk passes in front of the wall's middle (on its outward side)
    within `reach`. Each is {a, b, len, u (along), n (outward), dist}."""
    poly = ccw(outline)
    probe = walk[::2] + [walk[-1]]
    out = []
    for a, b in zip(poly, poly[1:] + poly[:1]):
        ln = math.hypot(b[0] - a[0], b[1] - a[1])
        if ln < min_len:
            continue
        u = ((b[0] - a[0]) / ln, (b[1] - a[1]) / ln)
        n = (u[1], -u[0])                      # outward for a counter-clockwise ring
        m = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
        best = None
        for w in probe:
            ahead = (w[0] - m[0]) * n[0] + (w[1] - m[1]) * n[1]
            if ahead <= 0.5:
                continue
            d, _ = _seg_dist(w, a, b)
            if d < reach and (best is None or d < best):
                best = d
        if best is not None:
            out.append({"a": a, "b": b, "len": ln, "u": u, "n": n, "dist": round(best, 1)})
    return out


def floors_of(b):
    if b.get("floors"):
        return int(b["floors"])
    return max(1, round(b["height_m"] / 3.3))


def ground_kind(b, rng):
    """'shop' (shop bays), 'plain' (windows from the ground) or 'none' (a shed: nothing)."""
    floors, kind = floors_of(b), b.get("kind", "other")
    if b["height_m"] < 3.6 and floors <= 1:
        return "none" if kind not in ("shop", "office", "public") else "shop"
    if kind in ("shop", "office", "public"):
        return "shop"
    if floors >= 10:
        return "plain"
    if 2 <= floors <= 7 and rng.random() < 0.5:
        return "shop"
    return "plain"


def plan(b, walk, reach=REACH):
    """Every facade piece of one building as data: boxes {key, edge, s, o, z, w, d, h, tilt}, where s runs along the
    wall from its start, o is out from the wall face, z up from the ground; instances {asset, edge, s, o, z, w, h};
    and the wall finish. Pure data: the selftest checks it without Blender."""
    rng = _rng(b.get("id"), b.get("source"))
    edges = front_edges(b["outline"], walk, reach)
    floors = floors_of(b)
    # 2-6 storey houses and villas in the old village are mostly face brick (street view s200, s300)
    weights = BRICK_WEIGHTS if b.get("kind") in ("house", "apartment") and floors <= 6 else None
    if b.get("kind") == "apartment" and floors >= 10:
        weights = TOWER_WEIGHTS  # the new towers are white and light grey with cream panels (street view cp06, cp07)
    wall = rng.choices(WALLS, weights=weights)[0] if weights else WALLS[rng.randrange(len(WALLS))]
    if b.get("kind") == "station":
        return {"edges": [], "wall": STATION_WALL, "ground": "station", "floors": floors, "g": 0, "f_m": 0,
                "boxes": [], "instances": [], "parapet": [], "tank": None, "station": True}
    top = b["height_m"]
    g = b.get("ground_floor_m") or 3.3
    f_m = b.get("floor_m") or 3.3
    if floors > 1:
        f_m = max(2.6, (top - g) / (floors - 1))  # fit the floors to the recorded height
    else:
        g = top
    ground = ground_kind(b, rng) if edges else "none"
    kind = b.get("kind", "other")
    low_res = kind in ("house", "apartment", "other") and 2 <= floors <= 7
    boxes, inst = [], []
    for ei, e in enumerate(edges):
        L = e["len"]
        if ground == "shop":
            nb = max(1, round(L / BAY))
            bw = L / nb
            head = min(g - 1.2, 3.0)            # top of the glazing; the sign band sits above it
            for k in range(nb):
                s0 = k * bw
                mid = s0 + bw / 2
                r = rng.random()
                if r < 0.12 and bw >= 2.0:
                    inst.append({"asset": "shutter", "edge": ei, "s": mid, "o": 0.02, "z": 0.0,
                                 "w": bw - 0.25, "h": min(2.4, head)})
                else:
                    # the bay is cut RECESS deep into the block (boolean) and glazed near the wall face; behind the
                    # glass a lit room (the cut's faces), two ceiling light strips and dark counters or shelves
                    gw = bw - 0.2
                    boxes.append({"key": "recess", "edge": ei, "s": mid, "o": -RECESS, "z": 0.0, "w": gw,
                                  "d": RECESS + 0.05, "h": head})
                    boxes.append({"key": "shop glass", "edge": ei, "s": mid, "o": -0.12, "z": 0.0,
                                  "w": gw, "d": 0.02, "h": head})
                    boxes.append({"key": "door frame", "edge": ei, "s": mid, "o": -0.14, "z": head - 0.08,
                                  "w": gw, "d": 0.08, "h": 0.08})
                    boxes.append({"key": "door frame", "edge": ei, "s": mid + rng.uniform(-0.25, 0.25) * gw,
                                  "o": -0.14, "z": 0.0, "w": 0.06, "d": 0.08, "h": head})
                    for oo in (-0.45, -1.0):
                        boxes.append({"key": "ceiling light", "edge": ei, "s": mid, "o": oo, "z": head - 0.04,
                                      "w": gw - 0.5, "d": 0.12, "h": 0.03})
                    for j in range(rng.randrange(1, 3)):
                        hh = rng.choice([0.9, 1.1, 1.6, 1.9])
                        ww = rng.uniform(0.6, min(1.4, gw / 2))
                        boxes.append({"key": "fixture", "edge": ei, "s": mid + rng.uniform(-0.5, 0.5) * (gw - ww),
                                      "o": -RECESS + 0.05, "z": 0.0, "w": ww, "d": 0.45, "h": min(hh, head - 0.3)})
                sign = f"sign {rng.randrange(len(SIGNS))}"
                boxes.append({"key": sign, "edge": ei, "s": mid, "o": 0.0, "z": head + 0.15,
                              "w": bw - 0.12, "d": 0.22, "h": min(0.85, g - head - 0.3)})
                if rng.random() < 0.25:
                    boxes.append({"key": f"awning {rng.randrange(len(AWNINGS))}", "edge": ei, "s": mid, "o": 0.0,
                                  "z": head - 0.05, "w": bw - 0.3, "d": 1.0, "h": 0.04, "tilt": -18})
            for k in range(nb + 1):
                boxes.append({"key": "mullion", "edge": ei, "s": min(max(k * bw, 0.05), L - 0.05), "o": 0.03,
                              "z": 0.0, "w": 0.1, "d": 0.1, "h": head})
            boxes.append({"key": "granite", "edge": ei, "s": L / 2, "o": 0.0, "z": 0.0, "w": L, "d": 0.06,
                          "h": 0.12})
        # window rows: above a shop floor, else from the ground floor up
        rows = []
        if ground != "none":
            first = 1 if ground == "shop" else 0
            for fl in range(first, floors):
                z0 = 0.0 if fl == 0 else g + (fl - 1) * f_m
                rows.append((fl, z0, (g if fl == 0 else f_m)))
        n_win = max(1, int((L - 0.8) / WINDOW_PITCH))
        pitch = L / n_win
        office = kind in ("office", "public") and ground == "shop"
        for fl, z0, h_fl in rows:
            tall_row = low_res and rng.random() < 0.35
            for k in range(n_win):
                mid = (k + 0.5) * pitch
                ww = min(pitch * (0.8 if office else 0.55), 2.4 if office else 1.8)
                tall = tall_row and k % 2 == 0
                sill = 0.15 if tall else 0.9
                wh = min(h_fl - sill - 0.35, 2.1 if tall else (1.8 if office else 1.4))
                if wh < 0.6:
                    continue
                boxes.append({"key": "glass", "edge": ei, "s": mid, "o": 0.015, "z": z0 + sill, "w": ww,
                              "d": 0.03, "h": wh})
                for dz, hh in ((sill - 0.06, 0.06), (sill + wh, 0.06)):
                    boxes.append({"key": "frame", "edge": ei, "s": mid, "o": 0.035, "z": z0 + dz, "w": ww + 0.12,
                                  "d": 0.07, "h": hh})
                for ds in (-ww / 2 - 0.03, ww / 2 + 0.03):
                    boxes.append({"key": "frame", "edge": ei, "s": mid + ds, "o": 0.035, "z": z0 + sill, "w": 0.06,
                                  "d": 0.07, "h": wh})
                boxes.append({"key": "sill", "edge": ei, "s": mid, "o": 0.06, "z": z0 + sill - 0.1, "w": ww + 0.2,
                              "d": 0.12, "h": 0.04})
                if low_res and tall and fl > 0:
                    for zz in (z0 + 1.1, z0 + 0.6):
                        boxes.append({"key": "rail", "edge": ei, "s": mid, "o": 0.22, "z": zz, "w": ww + 0.2,
                                      "d": 0.04, "h": 0.04})
                    for j in range(int(ww / 0.12) + 1):
                        boxes.append({"key": "rail", "edge": ei, "s": mid - ww / 2 + j * 0.12, "o": 0.22,
                                      "z": z0 + 0.15, "w": 0.02, "d": 0.02, "h": 0.97})
                elif low_res and fl > 0 and not tall and rng.random() < 0.22 and pitch - ww > 0.2:
                    inst.append({"asset": "aircon", "edge": ei, "s": mid, "o": 0.08, "z": z0 + 0.02, "w": 0.8,
                                 "h": 0.93})
                    for ds in (-0.3, 0.3):
                        boxes.append({"key": "rail", "edge": ei, "s": mid + ds, "o": 0.0, "z": z0 - 0.04, "w": 0.04,
                                      "d": 0.5, "h": 0.04})
    roof = []
    if edges and floors >= 2:
        poly = ccw(b["outline"])
        for a, c in zip(poly, poly[1:] + poly[:1]):
            roof.append({"a": a, "b": c})
    tank = None
    if edges and 2 <= floors <= 7 and abs(area(b["outline"])) >= 60 and rng.random() < 0.75:
        poly = ccw(b["outline"])
        longest = max(zip(poly, poly[1:] + poly[:1]), key=lambda e: math.dist(e[0], e[1]))
        cx = sum(p[0] for p in poly) / len(poly)
        cy = sum(p[1] for p in poly) / len(poly)
        yaw = math.atan2(longest[1][1] - longest[0][1], longest[1][0] - longest[0][0])
        tank = {"x": cx + rng.uniform(-1.0, 1.0), "y": cy + rng.uniform(-1.0, 1.0), "z": top, "yaw": yaw,
                "size": rng.choice([(2.0, 1.5, 1.5), (2.5, 2.0, 1.5), (1.5, 1.5, 1.5)])}
    return {"edges": edges, "wall": wall, "ground": ground, "floors": floors, "g": g, "f_m": f_m,
            "boxes": boxes, "instances": inst, "parapet": roof, "tank": tank}


# ------------------------------------------------------------------------------------------------ Blender
def _box_verts(e, bx):
    """Eight corners of a box placed on wall edge e (see plan): along u, out n, up z; tilt (deg) leans it about the
    wall-side bottom edge (awnings)."""
    a, u, n = e["a"], e["u"], e["n"]
    hw, d, h = bx["w"] / 2, bx["d"], bx["h"]
    t = math.radians(bx.get("tilt", 0.0))
    pts = []
    for zz in (0.0, h):
        for oo in (0.0, d):
            for ss in (-hw, hw):
                # tilt rotates (o, z) about the wall-side edge: out stays out, z drops along the slope
                o2 = oo * math.cos(t) - zz * math.sin(t)
                z2 = oo * math.sin(t) + zz * math.cos(t)
                s = bx["s"] + ss
                o = bx["o"] + o2
                pts.append((a[0] + u[0] * s + n[0] * o, a[1] + u[1] * s + n[1] * o, bx["z"] + z2))
    return pts


BOX_FACES = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]


def _uv_material(bpy, name, rgb, texture="paint", tw=0.6, th=0.3, rough=0.75, emission=0.0, metal=0.0, mortar=None,
                 transmission=0.0):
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
    if transmission:
        bsdf.inputs["Transmission Weight"].default_value = transmission
        bsdf.inputs["IOR"].default_value = 1.5
    if texture == "curtain":  # glass panes between light aluminium mullions: brick texture, mortar = mullions
        uv = nodes.new("ShaderNodeUVMap")
        brick = nodes.new("ShaderNodeTexBrick")
        links.new(uv.outputs["UV"], brick.inputs["Vector"])
        brick.inputs["Scale"].default_value = 1.0
        brick.inputs["Brick Width"].default_value = tw
        brick.inputs["Row Height"].default_value = th
        brick.inputs["Mortar Size"].default_value = 0.06
        brick.offset = 0.0
        brick.inputs["Color1"].default_value = (*rgb, 1)
        brick.inputs["Color2"].default_value = (*(c * 1.15 for c in rgb), 1)
        brick.inputs["Mortar"].default_value = (*(mortar or (0.62, 0.64, 0.66)), 1)
        links.new(brick.outputs["Color"], bsdf.inputs["Base Color"])
        # mullions rough and metallic, panes smooth: the brick's mortar mask drives roughness
        rmap = nodes.new("ShaderNodeMapRange")
        links.new(brick.outputs["Fac"], rmap.inputs["Value"])
        rmap.inputs["To Min"].default_value = rough
        rmap.inputs["To Max"].default_value = 0.4
        links.new(rmap.outputs["Result"], bsdf.inputs["Roughness"])
    elif texture in ("tile", "panel", "slats"):
        uv = nodes.new("ShaderNodeUVMap")
        brick = nodes.new("ShaderNodeTexBrick")
        links.new(uv.outputs["UV"], brick.inputs["Vector"])
        brick.inputs["Scale"].default_value = 1.0
        brick.inputs["Brick Width"].default_value = tw
        brick.inputs["Row Height"].default_value = th
        brick.inputs["Mortar Size"].default_value = 0.004 if texture == "tile" else (0.03 if texture == "slats" else 0.012)
        brick.offset = 0.5 if texture == "tile" else 0.0
        brick.inputs["Color1"].default_value = (*rgb, 1)
        brick.inputs["Color2"].default_value = (*(c * 0.9 for c in rgb), 1)
        brick.inputs["Mortar"].default_value = (*(mortar or tuple(min(1, c * 0.75 + 0.12) for c in rgb)), 1)
        links.new(brick.outputs["Color"], bsdf.inputs["Base Color"])
    elif texture == "paint":
        uv = nodes.new("ShaderNodeUVMap")
        noise = nodes.new("ShaderNodeTexNoise")
        noise.inputs["Scale"].default_value = 0.6
        links.new(uv.outputs["UV"], noise.inputs["Vector"])
        ramp = nodes.new("ShaderNodeValToRGB")
        ramp.color_ramp.elements[0].color = (*(c * 0.8 for c in rgb), 1)   # weathered render: grime in patches
        ramp.color_ramp.elements[1].color = (*(min(1, c * 1.02) for c in rgb), 1)
        links.new(noise.outputs["Fac"], ramp.inputs["Fac"])
        links.new(ramp.outputs["Color"], bsdf.inputs["Base Color"])
    return m


def _mesh(bpy, name, verts, faces, uvs, materials, mat_idx, col):
    me = bpy.data.meshes.new(name)
    me.from_pydata(verts, [], faces)
    me.update()
    for m in materials:
        me.materials.append(m)
    if mat_idx:
        me.polygons.foreach_set("material_index", mat_idx)
    if uvs:
        layer = me.uv_layers.new(name="UVMap")
        flat = [c for face_uv in uvs for uv in face_uv for c in uv]
        layer.data.foreach_set("uv", flat)
    obj = bpy.data.objects.new(name, me)
    col.objects.link(obj)
    return obj


def body(bpy, b, material, col, z0=-0.3):
    """The building block with UVs: walls U = distance along the ring, V = height; roof and floor U, V = x, y."""
    poly = ccw(b["outline"])
    n = len(poly)
    z1 = b["height_m"]
    verts = [(x, y, z0) for x, y in poly] + [(x, y, z1) for x, y in poly]
    faces, uvs = [], []
    faces.append(list(range(n))[::-1])
    uvs.append([(poly[i][0], poly[i][1]) for i in range(n)][::-1])
    faces.append(list(range(n, 2 * n)))
    uvs.append([(x, y) for x, y in poly])
    s = 0.0
    for i in range(n):
        j = (i + 1) % n
        ln = math.dist(poly[i], poly[j])
        faces.append((i, j, n + j, n + i))
        uvs.append([(s, z0), (s + ln, z0), (s + ln, z1), (s, z1)])
        s += ln
    return _mesh(bpy, f"Building {b['id']}", verts, faces, uvs, [material], None, col)


class Assets:
    """The two Poly Haven pieces, imported once into a hidden collection; instances share their meshes."""

    def __init__(self, bpy, col, report):
        self.bpy, self.col, self.report = bpy, col, report
        self.mesh = {}
        for key, path, keep in (("aircon", AIRCON, "exterior_aircon_unit"), ("shutter", SHUTTER, "rollershutter_door")):
            if not os.path.exists(path):
                report.setdefault("warnings", []).append(f"facade asset missing ({path}): plain boxes instead")
                continue
            before = set(bpy.data.objects)
            bpy.ops.import_scene.gltf(filepath=path)
            new = [o for o in bpy.data.objects if o not in before]
            obj = next((o for o in new if o.name == keep and o.type == "MESH"), None)
            for o in new:
                if o is not obj:
                    bpy.data.objects.remove(o, do_unlink=True)
            if obj is None:
                report.setdefault("warnings", []).append(f"facade asset {key}: no mesh named {keep}")
                continue
            # bake the importer's object transform into a copy of the mesh: instances place it from scratch
            me = obj.data.copy()
            me.transform(obj.matrix_world)
            bpy.data.objects.remove(obj, do_unlink=True)
            xs = [v.co.x for v in me.vertices]
            ys = [v.co.y for v in me.vertices]
            zs = [v.co.z for v in me.vertices]
            self.mesh[key] = (me, (min(xs), max(xs), min(ys), max(ys), min(zs), max(zs)))
        self.used = {"aircon": 0, "shutter": 0}

    def place(self, key, e, it, name):
        """An instance on wall e: its front (-Y in the glTF's Blender frame: glTF +Z) faces out of the wall."""
        bpy = self.bpy
        if key not in self.mesh:
            return None
        me, (x0, x1, y0, y1, z0, z1) = self.mesh[key]
        u, n, a = e["u"], e["n"], e["a"]
        sx = it["w"] / (x1 - x0)
        sz = it["h"] / (z1 - z0) if key == "shutter" else sx
        sy = sx if key == "aircon" else 1.0
        cx = (x0 + x1) / 2
        o = it["o"] + y1 * sy                  # the back (max Y) against the wall plus the offset
        s = it["s"]
        obj = bpy.data.objects.new(name, me)
        obj.scale = (sx, sy, sz)
        obj.rotation_euler = (0.0, 0.0, math.atan2(u[1], u[0]))
        # local +X runs along the wall (u); local -Y is out of the wall when u x n points up (counter-clockwise ring)
        obj.location = (a[0] + u[0] * (s - cx * sx) + n[0] * o, a[1] + u[1] * (s - cx * sx) + n[1] * o,
                        it["z"] - z0 * sz)
        self.col.objects.link(obj)
        self.used[key] += 1
        return obj


def build(bpy, b, p, col, assets, report):
    """Blender objects for one building from its plan p: the body (UV-mapped, its wall finish), one mesh of all its
    facade boxes (materials by key), asset instances, the parapet and the water tank."""
    if p.get("station"):
        return build_station(bpy, b, col)
    name, rgb, tex, tw, th = p["wall"]
    wall = _uv_material(bpy, f"Facade | wall {name}", rgb, tex, tw, th, 0.8)
    obj = body(bpy, b, wall, col)
    obj["facade_ground"] = p["ground"]
    if not p["edges"]:
        return [obj]
    recesses = [bx for bx in p["boxes"] if bx["key"] == "recess"]
    if recesses:
        cut(bpy, obj, [_box_verts(p["edges"][bx["edge"]], bx) for bx in recesses],
            _piece_material(bpy, "recess"), col, report)
    keys, verts, faces, mats, uvs = [], [], [], [], []
    for bx in p["boxes"]:
        if bx["key"] == "recess":
            continue
        e = p["edges"][bx["edge"]]
        if bx["key"] not in keys:
            keys.append(bx["key"])
        base = len(verts)
        pts = _box_verts(e, bx)
        verts += pts
        for f in BOX_FACES:
            faces.append(tuple(base + i for i in f))
            mats.append(keys.index(bx["key"]))
            uvs.append([(0, 0), (1, 0), (1, 1), (0, 1)])
    for it in p["instances"]:
        e = p["edges"][it["edge"]]
        if assets is None or assets.place(it["asset"], e, it, f"{it['asset']} {b['id']}") is None:
            key = "aircon box" if it["asset"] == "aircon" else "shutter box"
            if key not in keys:
                keys.append(key)
            base = len(verts)
            d = 0.35 if it["asset"] == "aircon" else 0.08
            verts += _box_verts(e, {"s": it["s"], "o": it["o"], "z": it["z"], "w": it["w"], "d": d, "h": it["h"]})
            for f in BOX_FACES:
                faces.append(tuple(base + i for i in f))
                mats.append(keys.index(key))
                uvs.append([(0, 0), (1, 0), (1, 1), (0, 1)])
    parts = []
    if faces:
        materials = [_piece_material(bpy, k) for k in keys]
        parts.append(_mesh(bpy, f"Facade {b['id']}", verts, faces, None, materials, mats, col))
    if p["parapet"]:
        pv, pf, pu = [], [], []
        top = b["height_m"]
        for w_ in p["parapet"]:
            a, c = w_["a"], w_["b"]
            ln = math.dist(a, c)
            if ln < 0.3:
                continue
            u = ((c[0] - a[0]) / ln, (c[1] - a[1]) / ln)
            e = {"a": a, "u": u, "n": (u[1], -u[0])}
            base = len(pv)
            pv += _box_verts(e, {"s": ln / 2, "o": -0.2, "z": top, "w": ln, "d": 0.2, "h": 0.8})
            pf += [tuple(base + i for i in f) for f in BOX_FACES]
            pu += [[(0, 0), (ln, 0), (ln, 0.8), (0, 0.8)]] * 6
        parts.append(_mesh(bpy, f"Parapet {b['id']}", pv, pf, pu, [wall], None, col))
    if p["tank"]:
        t = p["tank"]
        sx, sy, sz = t["size"]
        u = (math.cos(t["yaw"]), math.sin(t["yaw"]))
        n = (u[1], -u[0])
        e = {"a": (t["x"] - u[0] * sx / 2 - n[0] * sy / 2, t["y"] - u[1] * sx / 2 - n[1] * sy / 2), "u": u, "n": n}
        stand = _uv_material(bpy, "Facade | steel stand", (0.18, 0.19, 0.2), "paint", rough=0.5, metal=0.6)
        panel = _uv_material(bpy, "Facade | FRP tank panels", (0.62, 0.70, 0.74), "panel", 1.0, 1.0, 0.55)
        v1 = _box_verts(e, {"s": sx / 2, "o": -0.1, "z": t["z"], "w": sx + 0.2, "d": sy + 0.2, "h": 0.45})
        v2 = _box_verts(e, {"s": sx / 2, "o": 0.0, "z": t["z"] + 0.45, "w": sx, "d": sy, "h": sz})
        tank_uv = [[(0, 0), (sx, 0), (sx, sz), (0, sz)]] * 6
        parts.append(_mesh(bpy, f"Water tank stand {b['id']}", v1, BOX_FACES, tank_uv, [stand], None, col))
        parts.append(_mesh(bpy, f"Water tank {b['id']}", v2, BOX_FACES, tank_uv, [panel], None, col))
    return [obj] + parts


def cut(bpy, obj, boxes, material, col, report):
    """Cut boxes (8 corners each) out of obj with one exact boolean; the cut faces take `material`."""
    verts, faces = [], []
    for pts in boxes:
        base = len(verts)
        verts += pts
        faces += [tuple(base + i for i in f) for f in BOX_FACES]
    cutter = _mesh(bpy, f"{obj.name} shop recesses", verts, faces, None, [material], None, col)
    mod = obj.modifiers.new("Shop recesses", "BOOLEAN")
    mod.operation, mod.solver, mod.object = "DIFFERENCE", "EXACT", cutter
    mod.use_self, mod.use_hole_tolerant, mod.material_mode = True, True, "TRANSFER"
    before = len(obj.data.polygons)
    with bpy.context.temp_override(object=obj, active_object=obj):
        try:
            bpy.ops.object.modifier_apply(modifier=mod.name)
        except RuntimeError as exc:
            report.setdefault("warnings", []).append(f"{obj.name}: shop recess boolean failed ({exc})")
            obj.modifiers.remove(mod)
    bpy.data.objects.remove(cutter, do_unlink=True)
    if len(obj.data.polygons) <= before:
        report.setdefault("warnings", []).append(f"{obj.name}: shop recess boolean changed nothing")
    return obj


def obb(poly):
    """Minimum-area rectangle round a polygon: (centre, u along the long side, n across, length, width)."""
    pts = sorted(set((round(x, 3), round(y, 3)) for x, y in poly))

    def turn(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])
    lower, upper = [], []
    for q in pts:
        while len(lower) >= 2 and turn(lower[-2], lower[-1], q) <= 0:
            lower.pop()
        lower.append(q)
    for q in reversed(pts):
        while len(upper) >= 2 and turn(upper[-2], upper[-1], q) <= 0:
            upper.pop()
        upper.append(q)
    hull = lower[:-1] + upper[:-1]
    best = None
    for a, b in zip(hull, hull[1:] + hull[:1]):
        ln = math.dist(a, b)
        if ln < 1e-6:
            continue
        u = ((b[0] - a[0]) / ln, (b[1] - a[1]) / ln)
        n = (-u[1], u[0])
        su = [q[0] * u[0] + q[1] * u[1] for q in hull]
        sn = [q[0] * n[0] + q[1] * n[1] for q in hull]
        ar = (max(su) - min(su)) * (max(sn) - min(sn))
        if best is None or ar < best[0]:
            cu, cn = (max(su) + min(su)) / 2, (max(sn) + min(sn)) / 2
            centre = (u[0] * cu + n[0] * cn, u[1] * cu + n[1] * cn)
            best = (ar, centre, u, n, max(su) - min(su), max(sn) - min(sn))
    _, c, u, n, L, W = best
    if W > L:
        u, n, L, W = n, (-u[0], -u[1]), W, L
    return c, u, n, L, W


STATION_EAVE = 7.0      # m: the glazed concourse below the roof (street view cp00, pan 131)
STATION_OVERHANG = 1.0


def station_roof(c, u, n, L, W, eave=STATION_EAVE, segments=24):
    """A barrel roof over the station's rectangle: a parabolic arch across the width (rise 0.28 W, at most 8 m) run
    along the length. Returns (verts, faces, uvs) of the shell, (verts, faces) of the two glazed gables and the flat
    soffit that closes it at the eaves."""
    rise = min(0.28 * W, 8.0)
    prof = []
    for i in range(segments + 1):
        tt = i / segments
        lat = -W / 2 + W * tt
        prof.append((lat, eave + rise * (1 - (2 * tt - 1) ** 2)))
    arc = [0.0]
    for a, b in zip(prof, prof[1:]):
        arc.append(arc[-1] + math.dist(a, b))
    verts = []
    for along in (-L / 2, L / 2):
        for lat, z in prof:
            verts.append((c[0] + u[0] * along + n[0] * lat, c[1] + u[1] * along + n[1] * lat, z))
    m = segments + 1
    faces, uvs = [], []
    for i in range(segments):
        faces.append((i, i + 1, m + i + 1, m + i))
        uvs.append([(arc[i], 0), (arc[i + 1], 0), (arc[i + 1], L), (arc[i], L)])
    gable_faces = [tuple(range(m))[::-1], tuple(range(m, 2 * m))]
    soffit = (0, m, 2 * m - 1, m - 1)
    return verts, faces, uvs, gable_faces, soffit, rise


def build_station(bpy, b, col):
    """A station hall: the footprint glazed to the eaves (curtain wall), and a silver barrel roof over the footprint's
    rectangle with glazed gables (경기광주역 on the test route: a long low concourse under a curved metal roof)."""
    name, rgb, tex, tw, th = STATION_WALL
    curtain = _uv_material(bpy, "Facade | station curtain wall", rgb, tex, tw, th, rough=0.15,
                           mortar=(0.40, 0.42, 0.45))
    lower = _uv_material(bpy, "Facade | station ground glass", (0.025, 0.03, 0.035), "curtain", 2.4, STATION_BAND,
                         rough=0.08, mortar=(0.16, 0.17, 0.18))
    fascia_m = _uv_material(bpy, "Facade | station roof edge", (0.14, 0.15, 0.16), "paint", rough=0.45, metal=0.5)
    roof_m = _uv_material(bpy, "Facade | station roof standing seam", (0.74, 0.76, 0.78), "slats", 0.6, 400.0,
                          rough=0.32, metal=0.85, mortar=(0.55, 0.57, 0.6))
    hall = body(bpy, dict(b, height_m=STATION_EAVE), curtain, col, z0=STATION_BAND)
    hall["facade_ground"] = "station"
    base = body(bpy, dict(b, height_m=STATION_BAND), lower, col)   # dark glass band, so the hall is not one mass
    c, u, n, L, W = obb(b["outline"])
    L, W = L + 2 * STATION_OVERHANG, W + 2 * STATION_OVERHANG
    verts, faces, uvs, gables, soffit, rise = station_roof(c, u, n, L, W)
    roof = _mesh(bpy, f"Station roof {b['id']}", verts, faces, uvs, [roof_m], None, col)
    gab = _mesh(bpy, f"Station gables {b['id']}", verts, gables + [soffit], None, [curtain], None, col)
    # a dark roof edge (fascia) round the roof's rectangle at the eaves: the line that parts roof from glass
    fv, ff = [], []
    corners = [(-L / 2, -W / 2), (L / 2, -W / 2), (L / 2, W / 2), (-L / 2, W / 2)]
    for (a1, b1), (a2, b2) in zip(corners, corners[1:] + corners[:1]):
        p1 = (c[0] + u[0] * a1 + n[0] * b1, c[1] + u[1] * a1 + n[1] * b1)
        p2 = (c[0] + u[0] * a2 + n[0] * b2, c[1] + u[1] * a2 + n[1] * b2)
        k = len(fv)
        for z in (STATION_EAVE - 0.35, STATION_EAVE + 0.55):
            fv += [(p1[0], p1[1], z), (p2[0], p2[1], z)]
        ff.append((k, k + 1, k + 3, k + 2))
    fascia = _mesh(bpy, f"Station roof edge {b['id']}", fv, ff, None, [fascia_m], None, col)
    for o in (hall, roof):
        o["station_rect_m"] = [round(L, 1), round(W, 1), round(STATION_EAVE + rise, 1)]
    return [hall, roof, gab, base, fascia]


def _piece_material(bpy, key):
    if key.startswith("sign "):
        rgb = SIGNS[int(key.split()[1])]
        return _uv_material(bpy, f"Facade | blank sign {key.split()[1]}", rgb, "flat", rough=0.35, emission=0.15)
    if key.startswith("awning "):
        return _uv_material(bpy, f"Facade | awning {key.split()[1]}", AWNINGS[int(key.split()[1])], "flat", rough=0.8)
    if key == "shop glass":  # clear glass: reflects the street, shows the lit room behind it
        return _uv_material(bpy, "Facade | shop glass", (0.80, 0.86, 0.88), "flat", rough=0.02, transmission=1.0)
    if key == "ceiling light":
        return _uv_material(bpy, "Facade | ceiling light", (1.0, 0.95, 0.85), "flat", rough=0.5, emission=6.0)
    if key == "recess":       # the faces the boolean leaves: a dim warm room
        return _uv_material(bpy, "Facade | shop interior", (0.40, 0.36, 0.31), "flat", rough=0.8, emission=0.08)
    table = {"glass": ((0.03, 0.045, 0.06), 0.04, 0.0, 0.0),
             "fixture": ((0.10, 0.09, 0.09), 0.6, 0.0, 0.0),
             "door frame": ((0.55, 0.56, 0.57), 0.35, 0.0, 0.8),
             "mullion": ((0.55, 0.56, 0.57), 0.35, 0.0, 0.8),
             "frame": ((0.78, 0.78, 0.76), 0.4, 0.0, 0.2),
             "sill": ((0.55, 0.53, 0.50), 0.7, 0.0, 0.0),
             "rail": ((0.15, 0.15, 0.16), 0.4, 0.0, 0.7),
             "granite": ((0.22, 0.21, 0.21), 0.5, 0.0, 0.0),
             "aircon box": ((0.80, 0.80, 0.78), 0.5, 0.0, 0.0),
             "shutter box": ((0.62, 0.63, 0.64), 0.45, 0.0, 0.6)}
    rgb, rough, emi, metal = table.get(key, ((0.5, 0.5, 0.5), 0.6, 0.0, 0.0))
    return _uv_material(bpy, f"Facade | {key}", rgb, "flat", rough=rough, emission=emi, metal=metal)


# ------------------------------------------------------------------------------------------------ selftest
def selftest():
    walk = [(float(x), -6.0) for x in range(1, 12)]            # a walk 6 m south of the shop, along its front
    side = plan({"id": "c", "kind": "shop", "floors": 2, "height_m": 7.5, "outline": [(0, 0), (12, 0), (12, 10), (0, 10)]},
                [(float(x), -6.0) for x in range(-20, 60)])
    assert len(side["edges"]) == 3  # walked past the corners too: both side walls are seen and dressed
    shop = {"id": "s", "source": "vworld", "kind": "shop", "floors": 3, "height_m": 10.8, "ground_floor_m": 4.2,
            "floor_m": 3.3, "outline": [(0, 0), (12, 0), (12, 10), (0, 10)]}
    p = plan(shop, walk)
    # only the south wall (y = 0) faces the walk; the ring is turned counter-clockwise first
    assert len(p["edges"]) == 1 and abs(p["edges"][0]["n"][1] + 1) < 1e-9 and p["edges"][0]["dist"] == 6.0, p["edges"]
    assert p["ground"] == "shop"
    bays = round(12 / BAY)
    glass = [x for x in p["boxes"] if x["key"] == "shop glass"]
    shut = [x for x in p["instances"] if x["asset"] == "shutter"]
    assert len(glass) + len(shut) == bays
    assert sum(1 for x in p["boxes"] if x["key"].startswith("sign ")) == bays
    # two upper floors of windows, all inside the wall and below the roof
    wins = [x for x in p["boxes"] if x["key"] == "glass"]
    assert len(wins) == 2 * int((12 - 0.8) / WINDOW_PITCH), len(wins)
    for x in p["boxes"]:
        assert -0.01 <= x["s"] - x["w"] / 2 and x["s"] + x["w"] / 2 <= 12.01, x
        assert x["z"] >= 0 and x["z"] + x["h"] <= shop["height_m"] + 1e-6, x
    # nothing on a building whose walls all face away or are too far
    far = dict(shop, id="f", outline=[(0, 40), (12, 40), (12, 50), (0, 50)])
    assert plan(far, walk)["edges"] == [] and plan(far, walk)["boxes"] == []
    # a tower: windows from the ground, no shop bays, no tank
    tower = dict(shop, id="t", kind="apartment", floors=25, height_m=75.0, ground_floor_m=3.0, floor_m=3.0)
    pt = plan(tower, walk)
    assert pt["ground"] == "plain" and pt["tank"] is None and not any(x["key"] == "shop glass" for x in pt["boxes"])
    # the same id gives the same facade
    assert plan(shop, walk) == p
    # box corners: a 1 m wide, 0.2 m deep, 1 m high box at s=2 on the south wall sits at x 1.5..2.5, y 0..-0.2
    e = p["edges"][0]
    pts = _box_verts(e, {"s": 2.0, "o": 0.0, "z": 0.0, "w": 1.0, "d": 0.2, "h": 1.0})
    xs, ys, zs = [q[0] for q in pts], [q[1] for q in pts], [q[2] for q in pts]
    assert abs(min(xs) - 1.5) < 1e-9 and abs(max(xs) - 2.5) < 1e-9 and abs(min(ys) + 0.2) < 1e-9 and max(ys) < 1e-9
    assert min(zs) == 0 and max(zs) == 1.0
    # every glazed bay is a recess with its glass just behind the wall face and lights inside it
    rec = [x for x in p["boxes"] if x["key"] == "recess"]
    assert len(rec) == len(glass) and all(abs(x["o"] + RECESS) < 1e-9 for x in rec)
    assert all(-RECESS < x["o"] < 0 for x in p["boxes"] if x["key"] in ("shop glass", "ceiling light", "fixture"))
    # a station is built as a hall, not dressed as a shop row
    st = plan(dict(shop, id="st", kind="station", floors=2, height_m=14.0), walk)
    assert st.get("station") and st["boxes"] == [] and st["ground"] == "station"
    # the rectangle round a rotated 100 x 20 m footprint, and the barrel roof over it
    ang = math.radians(30)
    rect = [(math.cos(ang) * x - math.sin(ang) * y, math.sin(ang) * x + math.cos(ang) * y)
            for x, y in ((0, 0), (100, 0), (100, 20), (60, 20), (60, 12), (0, 12))]
    c, u, n, L, W = obb(rect)
    assert abs(L - 100) < 0.01 and abs(W - 20) < 0.01 and abs(abs(u[0]) - math.cos(ang)) < 1e-4, (L, W, u)
    v, f, uv, gab, soffit, rise = station_roof(c, u, n, L, W)
    zs = [q[2] for q in v]
    assert abs(min(zs) - STATION_EAVE) < 1e-9 and abs(max(zs) - (STATION_EAVE + 0.28 * W)) < 1e-6 and len(f) == 24
    print("facade selftest ok")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if "--selftest" in sys.argv:
        selftest()
