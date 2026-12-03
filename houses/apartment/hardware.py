import math


_items = []
_wardrobes = []
_omitted = []
_things = ((9.15, 14.56), (8.84, 14.62), (8.93, 14.50),
           (10.05, 14.55), (10.45, 14.50))
_bath_views = {
    "bath1": ((16.82, 11.90), (17.68, 12.50), (15.96, 11.30)),
    "bath2": ((19.40, 12.22), (18.61, 12.41), (20.19, 12.03)),
}


def _inside(x, y, rects):
    return any(r["x0"] <= x <= r["x1"] and r["y0"] <= y <= r["y1"] for r in rects)


def _assembly(G, name, boxes=(), cones=(), materials=None):
    bm = G["bmesh"].new()
    V = G["Vector"]
    for bounds, material in boxes:
        x0, x1, y0, y1, z0, z1 = bounds
        p = G["P"]((x0 + x1) / 2, (y0 + y1) / 2)
        vs = G["bmesh"].ops.create_cube(bm, size=1)["verts"]
        for v in vs:
            v.co = V((p.x + v.co.x * (x1 - x0), p.y + v.co.y * (y1 - y0),
                      (z0 + z1) / 2 + v.co.z * (z1 - z0)))
        for f in {f for v in vs for f in v.link_faces}:
            f.material_index = material
    for a, b, r0, r1, material in cones:
        pa, pb = G["P"](*a[:2]), G["P"](*b[:2])
        a, b = V((pa.x, pa.y, a[2])), V((pb.x, pb.y, b[2]))
        axis = b - a
        rot = axis.to_track_quat("Z", "Y")
        vs = G["bmesh"].ops.create_cone(bm, cap_ends=True, segments=32,
                                      radius1=r0, radius2=r1, depth=axis.length)["verts"]
        for v in vs:
            v.co = (a + b) / 2 + rot @ v.co
        for f in {f for v in vs for f in v.link_faces}:
            f.material_index = material
    return G["_finish"](G["_obj"](name, bm, materials or [G["M"]["steel"], G["M"]["black"]]), 0.001, 2)


def _record(o, kind, mount=None, appliance=False, wardrobe=None, wall=False, support=None):
    _items.append(dict(obj=o, kind=kind, mount=mount, appliance=appliance, wardrobe=wardrobe,
                       wall=wall, support=support))
    return o


def _face(G, f):
    long_x = f["x1"] - f["x0"] >= f["y1"] - f["y0"]
    a0, a1 = (f["x0"], f["x1"]) if long_x else (f["y0"], f["y1"])
    scores = []
    for face in (("+y", "-y") if long_x else ("+x", "-x")):
        d = G["DIRS"][face]
        front = f[("y" if long_x else "x") + ("1" if "+" in face else "0")]
        score = 0
        for k in range(25):
            along = a0 + (a1 - a0) * (k + 0.5) / 25
            for reach in (0.03, 0.15, 0.3, 0.6):
                x, y = (along, front + d.y * reach) if long_x else (front + d.x * reach, along)
                blocked = _inside(x, y, G["WALLS"]["walls"])
                blocked |= any(g is not f and "x0" in g and g["type"] != "rug"
                               and _inside(x, y, [g]) for g in G["PLAN"]["furniture"])
                score += int(not blocked and _inside(x, y, G["WALLS"]["floor"]))
        scores.append((score, face, front))
    _, face, front = max(scores, key=lambda s: s[0])
    return face, front, long_x, a0, a1


def _tile(G, name, axes, size, color, grout, rough):
    m = G["principled"](name, color, rough=rough)
    nodes, links = m.node_tree.nodes, m.node_tree.links
    xyz = nodes.new("ShaderNodeSeparateXYZ")
    links.new(nodes.new("ShaderNodeNewGeometry").outputs["Position"], xyz.inputs[0])
    uv = nodes.new("ShaderNodeCombineXYZ")
    for axis, slot in zip(axes, "XY"):
        links.new(xyz.outputs[axis], uv.inputs[slot])
    tile = nodes.new("ShaderNodeTexBrick")
    tile.offset = 0
    for key, value in (("Scale", 1), ("Brick Width", size[0]), ("Row Height", size[1]),
                       ("Mortar Size", 0.001), ("Mortar Smooth", 0.0003),
                       ("Color1", (*color, 1)), ("Color2", (*(c * 0.94 for c in color), 1)),
                       ("Mortar", (*grout, 1))):
        tile.inputs[key].default_value = value
    links.new(uv.outputs[0], tile.inputs["Vector"])
    links.new(tile.outputs["Color"], nodes["Principled BSDF"].inputs["Base Color"])
    return m


def _gap(x, y, r):
    return math.hypot(max(r["x0"] - x, 0, x - r["x1"]), max(r["y0"] - y, 0, y - r["y1"]))


def _bath_side(name, x, y):
    if name == "bath1":
        return (15.20 if y < 12.21 else 16.37) < x < 17.99 and 10.85 < y < 13.17
    return 18.44 < x < 20.93 and 10.85 < y < 13.17


def _wall_surface(walls, axis, sign, at, width):
    cross = ("x", "y")[1 - axis]
    edge = ("x", "y")[axis] + ("1" if sign > 0 else "0")
    return max((r[edge] for r in walls if abs(r[edge] - at[axis]) < 0.18
                and r[cross + "0"] < at[1 - axis] + width / 2
                and r[cross + "1"] > at[1 - axis] - width / 2), key=lambda v: sign * v)


def _wall_panel(G, name, axis, sign, surface, a, b, z0, z1, mat, start=0, depth=0.002):
    band = sorted((surface + sign * start, surface + sign * depth))
    bounds = (*band, a, b) if axis == 0 else (a, b, *band)
    o = G["box"](name, *bounds, z0, z1, mat, bevel=0)
    return _record(o, name, (axis, sign, surface), wall=True)


def _bath_tiles(G, walls, sizes):
    mats = [_tile(G, "bath_wall_" + a, (a, "Z"), (0.60, 0.30), (0.57, 0.52, 0.46),
                  (0.32, 0.29, 0.26), 0.36) for a in "YX"]
    floor_mat = _tile(G, "bath_floor_tile", "XY", (0.30, 0.30), (0.21, 0.19, 0.17), (0.12, 0.11, 0.10), 0.67)
    for f in sizes:
        name = f["name"]
        floor = G["bpy"].data.objects["floor_" + name]
        if floor.data.materials[0] == G["M"][f["material"]]:
            floor.data.materials[0] = floor_mat
        for axis in (0, 1):
            normal, along = ("x", "y")[axis], ("x", "y")[1 - axis]
            cuts = sorted({r[along + k] for r in walls for k in "01"} | {12.21, 16.37})
            for sign in (-1, 1):
                edge = normal + ("1" if sign > 0 else "0")
                for face in sorted({r[edge] for r in walls if f[normal + "0"] - 0.10 < r[edge] < f[normal + "1"] + 0.10}):
                    runs = []
                    for a, b in zip(cuts, cuts[1:]):
                        u = (a + b) / 2
                        p = lambda off: (face + sign * off, u) if axis == 0 else (u, face + sign * off)
                        if _bath_side(name, *p(0.002)) and _inside(*p(-0.0001), walls) and not _inside(*p(0.0001), walls):
                            if runs and runs[-1][1] == a:
                                runs[-1] = (runs[-1][0], b)
                            else:
                                runs.append((a, b))
                    for a, b in runs:
                        _wall_panel(G, "bath_wall_tile", axis, sign, face, a, b, 0.006, G["H"], mats[axis])
        door = next(G["snap"](o) for o in G["PLAN"]["openings"] if o.get("name") == name)
        _wall_panel(G, "bath_head_tile", 1, -1, door["y0"], door["x0"], door["x1"], G["DOOR"], G["H"], mats[1])


def _task_light(G, bar, width, energy, direction, offset):
    bpy = G["bpy"]
    d = bpy.data.lights.new(bar.name + "_light", "AREA")
    d.energy, d.color = energy, (1, 0.83, 0.66)
    d.shape, d.size, d.size_y = "RECTANGLE", width, 0.012
    o = bpy.data.objects.new(d.name, d)
    G["ROOT"].objects.link(o)
    o.parent, o.location = bar, offset
    o.rotation_euler = G["Vector"](direction).to_track_quat("-Z", "Y").to_euler()


def _bath_details(G, walls, glow):
    M = G["M"]
    for f in G["PLAN"]["furniture"]:
        kind = f["type"]
        if kind == "vanity":
            c, d, depth, length = G["rect_frame"](f)
            axis, sign = (0, int(d.x)) if d.x else (1, int(d.y))
            y = c[1 - axis]
            surface = _wall_surface(walls, axis, sign, c - d * depth / 2, 0.60)
            mirror = _wall_panel(G, "vanity_mirror", axis, sign, surface, y - 0.30, y + 0.30,
                                 1.09, 1.89, M["mirror"], start=0.002, depth=0.012)
            bar = _wall_panel(G, "vanity_light_bar", axis, sign, surface, y - 0.275, y + 0.275,
                              1.94, 1.962, glow, start=0.002, depth=0.032)
            _task_light(G, bar, 0.55, 5, (d.x, -d.y, -0.75), (0.017 * d.x, -0.017 * d.y, -0.008))
            top = G["bpy"].data.objects["vanity_top" + mirror.name.removeprefix("vanity_mirror")]
            G["STAGE"][0] = "decor"
            side = G["Vector"]((-d.y, d.x))
            x, y = c - d * (depth / 2 - 0.09) + side * (length / 2 - 0.075)
            cones = [((x, y, 0.85), (x, y, 0.956), 0.028, 0.024, 0),
                     ((x, y, 0.956), (x, y, 0.982), 0.009, 0.009, 1),
                     ((x, y, 0.98), (x + 0.029 * d.x, y + 0.029 * d.y, 0.98), 0.007, 0.007, 1)]
            _record(_assembly(G, "soap_dispenser", cones=cones, materials=[M["sage"], M["steel"]]),
                    "vanity_accessory", support=top)
            x, y = c - d * (depth / 2 - 0.10) - side * (length / 2 - 0.075)
            cones = [((x, y, 0.85), (x, y, 0.939), 0.027, 0.034, 0),
                     ((x, y, 0.939), (x, y, 0.940), 0.028, 0.028, 1)]
            _record(_assembly(G, "vanity_tumbler", cones=cones, materials=[M["ceramic"], M["black"]]),
                    "vanity_accessory", support=top)
            G["STAGE"][0] = "builtin"
        elif kind == "toilet":
            x, y = f["at"][0] - 0.34, f["at"][1]
            face = _wall_surface(walls, 1, 1, (x, y - 0.20), 0.15)
            b = [((x - 0.022, x + 0.022, face + 0.002, face + 0.063, 0.66, 0.685), 0)]
            cones = [((x, face + 0.063, 0.672), (x + 0.122, face + 0.063, 0.672), 0.009, 0.009, 0),
                     ((x + 0.012, face + 0.063, 0.672), (x + 0.115, face + 0.063, 0.672), 0.050, 0.050, 1)]
            _record(_assembly(G, "toilet_roll_holder", b, cones, [M["steel"], M["paper"]]),
                    "toilet_roll_holder", (1, 1, face), wall=True)
        elif kind == "shower":
            x, y = (f["x0"] + f["x1"]) / 2, (f["y0"] + f["y1"]) / 2
            axis, sign = (1, 1) if f["glass"] == "y1" else (0, -1)
            at = (x, f["y0"]) if axis == 1 else (f["x1"] - 0.10, y)
            face = _wall_surface(walls, axis, sign, at, 0.18)
            p = lambda reach, side, z: (x + side, face + reach, z) if axis == 1 else (face - reach, y + side, z)
            cones = [(p(0.002, s, 1.05), p(0.065, s, 1.05), 0.022, 0.016, 0) for s in (-0.065, 0.065)]
            cones += [(p(0.065, -0.105, 1.05), p(0.065, 0.105, 1.05), 0.026, 0.026, 0),
                      (p(0.065, 0, 1.05), p(0.065, 0, 2.12), 0.011, 0.011, 0),
                      (p(0.002, 0, 1.81), p(0.065, 0, 1.81), 0.016, 0.016, 0),
                      (p(0.065, 0, 2.12), p(0.28, 0, 2.12), 0.011, 0.011, 0),
                      (p(0.28, 0, 2.10), p(0.28, 0, 2.126), 0.083, 0.083, 0)]
            _record(_assembly(G, "shower_mixer_rail_head", cones=cones), "shower_fitting", (axis, sign, face), wall=True)
            tray = G["bpy"].data.objects["shower_tray" + (".001" if axis == 0 else "")]
            bars = [((x - 0.044, x + 0.044, y - 0.044, y + 0.044, 0.035, 0.036), 1)]
            bars += [((x + n * 0.011 - 0.003, x + n * 0.011 + 0.003, y - 0.044, y + 0.044,
                       0.036, 0.038), 0) for n in range(-4, 5)]
            _record(_assembly(G, "shower_floor_drain", bars), "shower_drain", support=tray)


def add(G):
    _items.clear()
    _wardrobes.clear()
    _omitted.clear()
    stage = G["STAGE"][0]
    G["STAGE"][0] = "builtin"
    M, box = G["M"], G["box"]
    K = G["PLAN"]["kitchen"]
    x0, x1, y0, y1 = K["run"]
    fx0, fx1 = K["fridge"]
    hx, front = K["hob"], y1 - 0.03
    oven_front = front + 0.0022

    def panel(name, bounds, material, mount):
        return _record(box(name, *bounds, M[material], bevel=0.0005), name, mount)

    panel("oven_door", (hx - 0.2975, hx + 0.2975, front, oven_front,
                        0.2025, 0.7375), "tv", (1, 1, front))
    panel("oven_controls", (hx - 0.2975, hx + 0.2975, front, oven_front,
                            0.7375, 0.7975), "steel", (1, 1, front))
    pieces = [((hx - 0.23, hx + 0.23, oven_front + 0.030, oven_front + 0.050, 0.696, 0.716), 0)]
    for x in (hx - 0.21, hx + 0.21):
        pieces.append(((x - 0.01, x + 0.01, oven_front, oven_front + 0.030, 0.696, 0.716), 0))
    _record(_assembly(G, "oven_handle", pieces), "oven_handle", (1, 1, oven_front))
    for x in (hx - 0.195, hx + 0.195):
        _record(_assembly(G, "oven_knob", cones=[((x, oven_front, 0.7675),
                 (x, oven_front + 0.018, 0.7675), 0.015, 0.015, 1)]), "oven_knob", (1, 1, oven_front))
    hood_front = y0 + 0.37
    panel("extractor", (hx - 0.30, hx + 0.30, hood_front - 0.28, hood_front,
                        1.43, 1.47), "steel", (2, -1, 1.47))
    panel("extractor_filter", (hx - 0.27, hx + 0.27, hood_front - 0.25, hood_front - 0.02,
                               1.428, 1.43), "black", (2, -1, 1.43))
    fridge = G["bpy"].data.objects["fridge_column"]
    recesses = [("fridge_split", fx0 + 0.004, fx1 - 0.004, 1.248, 1.252)]
    recesses += [("fridge_handle_groove", fx1 - 0.055, fx1 - 0.035, z, z + 0.5) for z in (0.65, 1.55)]
    for name, a, b, z0, z1 in recesses:
        cutter = _record(box(name + "_cut", a, b, y1 - 0.010, y1 + 0.003, z0, z1,
                             M["black"], bevel=0), "fridge_recess_cutter")
        cutter.hide_render = True
        cutter.hide_set(True)
        modifier = fridge.modifiers.new(name, "BOOLEAN")
        modifier.operation, modifier.solver, modifier.object = "DIFFERENCE", "EXACT", cutter
        panel(name, (a, b, y1 - 0.010, y1 - 0.009, z0, z1), "black", (1, 1, y1 - 0.010))
    upper_front = y0 + 0.35
    panel("upper_top_gap", (fx1 + 0.004, x1 - 0.004, upper_front, upper_front + 0.001,
                            2.278, 2.281), "black", (1, 1, upper_front))
    count = int((x1 - fx1) / 0.6) + 1
    for k in range(count):
        a, b = (fx1 + j * (x1 - fx1) / count for j in (k, k + 1))
        panel("upper_finger_pull", (a + 0.012, b - 0.012, upper_front, upper_front + 0.001,
                                    1.496, 1.504), "frame", (1, 1, upper_front))
    walls = G["WALLS"]["walls"]
    face = _wall_surface(walls, 1, 1, ((fx1 + x1) / 2, y0), x1 - fx1)
    tile = _tile(G, "kitchen_tile", "XZ", (0.15, 0.075), (0.74, 0.71, 0.65), (0.42, 0.41, 0.38), 0.24)
    _wall_panel(G, "splashback_tile", 1, 1, face, fx1, x1, 0.90, 1.48, tile)
    glow = G["principled"]("warm_light_bar", (0.84, 0.77, 0.65), rough=0.32,
                            emission=(1.0, 0.80, 0.61), estr=3.0)
    for a, b in ((fx1, hx - 0.30), (hx + 0.30, x1)):
        bar = _record(box("under_cabinet_strip", a, b, upper_front - 0.058, upper_front - 0.042,
                          1.459, 1.470, glow, bevel=0.001), "under_cabinet_strip", (2, -1, 1.47))
        _task_light(G, bar, b - a, 2.4 * (b - a), (0, 0, -1), (0, 0, -0.0065))
    _bath_tiles(G, walls, G["PLAN"]["floors"])
    _bath_details(G, walls, glow)

    for index, f in enumerate((g for g in G["PLAN"]["furniture"] if g["type"] == "wardrobe"), 1):
        face, surface, long_x, a0, a1 = _face(G, f)
        d = G["DIRS"][face]
        n = max(1, round((a1 - a0) / 0.5))
        entry = dict(index=index, face=face, rect=f, handles=[], omitted=[])
        _wardrobes.append(entry)
        for k in range(n):
            lo, hi = a0 + (a1 - a0) * k / n, a0 + (a1 - a0) * (k + 1) / n
            along = hi - 0.04 if k % 2 == 0 and k + 1 < n else lo + 0.04
            x, y = (along, surface) if long_x else (surface, along)
            blocked = any(g is not f and "x0" in g and g["type"] != "rug"
                          and _inside(x + d.x * 0.03, y + d.y * 0.03, [g])
                          for g in G["PLAN"]["furniture"])
            if blocked:
                entry["omitted"].append(k + 1)
                _omitted.append(f"wardrobe {index} door {k + 1}: existing furniture covers its opening face")
                continue
            pieces = []
            for b0, b1, z0, z1 in ((0.018, 0.030, 0.95, 1.23),
                                    (0.0, 0.018, 0.965, 0.977), (0.0, 0.018, 1.203, 1.215)):
                if long_x:
                    ys = sorted((surface + d.y * b0, surface + d.y * b1))
                    bounds = (along - 0.006, along + 0.006, *ys, z0, z1)
                else:
                    xs = sorted((surface + d.x * b0, surface + d.x * b1))
                    bounds = (*xs, along - 0.006, along + 0.006, z0, z1)
                pieces.append((bounds, 1))
            axis, sign = (1, int(d.y)) if long_x else (0, int(d.x))
            _record(_assembly(G, f"wardrobe_{index}_handle_{k + 1}", pieces),
                    "wardrobe_handle", (axis, sign, surface), wardrobe=entry)
            entry["handles"].append((round(x, 4), round(y, 4)))

    G["STAGE"][0] = "decor"
    blocked = [(K["sink"] - 0.35, K["sink"] + 0.35), (hx - 0.35, hx + 0.35)]
    blocked += [(x - 0.18, x + 0.18) for x, y in _things]
    stretches, left = [], fx1 + 0.02
    for lo, hi in sorted(blocked):
        if lo > left:
            stretches.append((left, min(lo, x1 - 0.02)))
        left = max(left, hi)
    if left < x1 - 0.02:
        stretches.append((left, x1 - 0.02))
    clear = [(a, b) for a, b in stretches if b - a >= 0.35]
    if clear:
        x, y = sum(clear[0]) / 2, y0 + 0.28
        boxes = [((x + 0.070, x + 0.135, y - 0.012, y + 0.012, 0.957, 0.975), 1),
                 ((x + 0.070, x + 0.135, y - 0.012, y + 0.012, 1.077, 1.095), 1),
                 ((x + 0.117, x + 0.135, y - 0.012, y + 0.012, 0.975, 1.077), 1)]
        cones = [((x, y, 0.900), (x, y, 0.915), 0.083, 0.083, 1),
                 ((x, y, 0.915), (x, y, 1.100), 0.080, 0.068, 0),
                 ((x, y, 1.100), (x, y, 1.113), 0.068, 0.068, 0),
                 ((x, y, 1.113), (x, y, 1.130), 0.019, 0.019, 1),
                 ((x - 0.060, y, 1.041), (x - 0.130, y, 1.095), 0.025, 0.014, 0)]
        _record(_assembly(G, "electric_kettle", boxes, cones), "electric_kettle", appliance=True)
    else:
        _omitted.append("kettle: no clear 0.35 m worktop stretch")
    _omitted.append("toaster: no second clear 0.35 m worktop stretch")
    G["STAGE"][0] = stage

    shots = {
        "kitchen_hardware": ((8.91, y1 + 2), (8.91, y1), 19, 1.25),
        "kitchen_hardware_b": ((10.35, 15.35), (8.6, 14.55), 19, 1.05),
        "fridge_hardware": ((7.425, 16.63), (7.425, y1), 14, 1.15),
        "oven_hardware": ((hx, 15.5), (hx, front), 20, 0.52),
        "rooms_hall": ((12.0, 13.83), (16.8, 13.85), 18, 1.4),
        "rooms_dressing": ((14.03, 12.7), (13.95, 11.3), 14, 1.4),
        "rooms_kitchen_close": ((9.05, y1 + 1.10), (9.05, 14.32), 24, 1.4),
    }
    for name, (at, target, reverse) in _bath_views.items():
        shift = -0.20 if name == "bath2" else 0
        G["SHOT"]["rooms_" + name] = lambda at=at, target=target: G["interior"](at, target, 14, eye=1.4)
        G["SHOT"]["rooms_" + name + "_b"] = lambda at=at, reverse=reverse, shift=shift: G["interior"](at, reverse, 14, shift_y=shift, eye=1.4)
    for entry in _wardrobes:
        f, face = entry["rect"], entry["face"]
        cx, cy = (f["x0"] + f["x1"]) / 2, (f["y0"] + f["y1"]) / 2
        d = G["DIRS"][face]
        surface = f[("x" if d.x else "y") + ("1" if "+" in face else "0")]
        target = (surface, cy) if d.x else (cx, surface)
        for suffix, side in (("", 0), ("_b", 0.22)):
            at = (target[0] + d.x * 0.60 - d.y * side,
                  target[1] + d.y * 0.60 + d.x * side)
            shots[f"wardrobe_{entry['index']}{suffix}"] = (at, target, 10, 1.15)
    for name, (at, target, lens, eye) in shots.items():
        G["SHOT"][name] = lambda at=at, target=target, lens=lens, eye=eye: G["interior"](at, target, lens, eye=eye)


def _bounds(G, o, depsgraph):
    evaluated = o.evaluated_get(depsgraph)
    origin = G["P"](0, 0)
    points = [evaluated.matrix_world @ G["Vector"](c) for c in evaluated.bound_box]
    points = [(p.x - origin.x, origin.y - p.y, p.z) for p in points]
    return tuple(min(p[i] for p in points) for i in range(3)), tuple(max(p[i] for p in points) for i in range(3))


def _check_rooms(G, depsgraph):
    problems = []
    floor, walls = G["WALLS"]["floor"], G["WALLS"]["walls"]
    bath = {r["name"]: r for r in G["PLAN"]["floors"]}
    rooms = {**bath, "hall": dict(x0=11.5, x1=17.43, y0=13.30, y1=14.55),
             "dressing": dict(x0=13.5, x1=14.90, y0=10.85, y1=12.99),
             "laundry": dict(x0=15.3372, x1=16.2326, y0=12.3605, y1=13.0)}
    from fixtures import ITEMS
    fixtures = [i["rect"] for i in ITEMS if i["mount"] == "ceiling"]
    pendants = [f["at"] for f in G["PLAN"]["furniture"] if f["type"] == "pendant"]
    for room, points in G["ROOM_DOWN"].items():
        for x, y in points:
            label = f"{room} downlight at {(x, y)}"
            trim, lens, spot = G["ROOM_DOWN_OBJECTS"][x, y]
            lo, hi = _bounds(G, trim, depsgraph)
            if (any(not _inside(a, b, floor) or not _inside(a, b, [rooms[room]])
                    or (room in bath and not _bath_side(room, a, b)) for a in (lo[0], hi[0]) for b in (lo[1], hi[1]))
                    or any(_gap(x, y, r) < 0.055 for r in walls)):
                problems.append(label + ": outside its room or intersects wall")
            if (any(_gap(x, y, r) < 0.355 for r in fixtures)
                    or any(math.dist((x, y), p) < 0.41 for p in G["DOWN"] if p != (x, y))
                    or any(math.dist((x, y), p) < 0.575 for p in pendants)):
                problems.append(label + ": less than 0.30 m edge clearance")
            lens_lo, lens_hi = _bounds(G, lens, depsgraph)
            if (abs(hi[2] - G["H"]) > 0.003 or abs(lens_hi[2] - lo[2]) > 0.003
                    or abs(spot.location.z - lens_lo[2] + 0.016) > 0.003
                    or any(G["INTERIOR"] not in o.users_collection or (o, "ceiling") not in G["PARTS"]
                           for o in (trim, lens, spot))):
                problems.append(label + ": not seated at ceiling or wrong stage/collection")
    obstacles = list(walls)
    for f in G["PLAN"]["furniture"]:
        if f["type"] in ("vanity", "shower", "bathtub"):
            obstacles.append(f)
        elif f["type"] == "toilet":
            x, y = f["at"]
            obstacles.append(dict(x0=x - 0.185, x1=x + 0.185, y0=y - 0.22, y1=y + 0.32))
    for o in G["PLAN"]["openings"]:
        if o.get("name") in bath:
            (x, y), (_, end) = o["leaf"]["hinge"], o["leaf"]["to"]
            obstacles.append(dict(x0=x - 0.02, x1=x + 0.02, y0=min(y, end), y1=max(y, end)))
    for name, (at, _, _) in _bath_views.items():
        if (not _inside(*at, floor) or not _bath_side(name, *at)
                or any(_gap(*at, r) < 0.35 for r in obstacles)):
            problems.append(name + ": camera not on bathroom free floor with 0.35 m clearance")
    return problems


def check(G):
    depsgraph = G["bpy"].context.evaluated_depsgraph_get()
    problems = _check_rooms(G, depsgraph)
    faces = 0
    floor, walls = G["WALLS"]["floor"], G["WALLS"]["walls"]
    lintels = [G["snap"](o) for o in G["PLAN"]["openings"] if o.get("name") in _bath_views]
    K = G["PLAN"]["kitchen"]
    for item in _items:
        o = item["obj"]
        lo, hi = _bounds(G, o, depsgraph)
        evaluated = o.evaluated_get(depsgraph)
        mesh = evaluated.to_mesh()
        faces += len(mesh.polygons)
        evaluated.to_mesh_clear()
        xs = {lo[0], hi[0], (lo[0] + hi[0]) / 2}
        ys = {lo[1], hi[1], (lo[1] + hi[1]) / 2}
        footprint = floor + G["PLAN"]["floors"] if item["kind"].startswith("bath_") else floor
        xs.update(r[k] for r in footprint for k in ("x0", "x1") if lo[0] < r[k] < hi[0])
        ys.update(r[k] for r in footprint for k in ("y0", "y1") if lo[1] < r[k] < hi[1])
        xs, ys = sorted(xs), sorted(ys)
        xs += [(a + b) / 2 for a, b in zip(xs, xs[1:])]
        ys += [(a + b) / 2 for a, b in zip(ys, ys[1:])]
        if any(not _inside(x, y, footprint) for x in xs for y in ys):
            problems.append(f"{o.name}: outside WALLS floor footprint")
        if item["mount"]:
            axis, sign, surface = item["mount"]
            back = lo[axis] if sign > 0 else hi[axis]
            tip = hi[axis] if sign > 0 else lo[axis]
            if abs(back - surface) > 0.003 + 1e-6:
                problems.append(f"{o.name}: back is {abs(back - surface):.4f} m off mounting surface")
            if not item["wall"] and sign * (tip - surface) > 0.060 + 1e-6:
                problems.append(f"{o.name}: protrudes over 60 mm")
            if item["wall"]:
                normal, along = ("x", "y")[axis], ("x", "y")[1 - axis]
                edge = normal + ("1" if sign > 0 else "0")
                side = (lo[1 - axis] + hi[1 - axis]) / 2
                candidates = lintels if item["kind"] == "bath_head_tile" else walls
                if not any(abs(r[edge] - back) <= 0.00301 and r[along + "0"] <= side <= r[along + "1"]
                           for r in candidates):
                    problems.append(f"{o.name}: no actual wall face within 3 mm of mount")
                if item["kind"].endswith("tile") and abs(tip - surface) > 0.00301:
                    problems.append(f"{o.name}: tile surface projects over 3 mm")
            if item["wardrobe"]:
                f = item["wardrobe"]["rect"]
                side = 1 - axis
                for r in walls:
                    if min(hi[side], r[("x", "y")[side] + "1"]) <= max(lo[side], r[("x", "y")[side] + "0"]):
                        continue
                    a, b = sorted((sign * (r[("x", "y")[axis] + "0"] - surface),
                                   sign * (r[("x", "y")[axis] + "1"] - surface)))
                    if b > 0 and a < 0.3:
                        problems.append(f"{o.name}: wall strip within 0.3 m in front")
                        break
                x, y = (lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2
                if axis == 0:
                    x = surface + sign * 0.06
                else:
                    y = surface + sign * 0.06
                if any(g is not f and "x0" in g and g["type"] != "rug" and _inside(x, y, [g])
                       for g in G["PLAN"]["furniture"]):
                    problems.append(f"{o.name}: existing furniture blocks the handle")
        if item["support"]:
            a, b = _bounds(G, item["support"], depsgraph)
            if abs(lo[2] - b[2]) > 0.003 or any(lo[k] < a[k] - 0.001 or hi[k] > b[k] + 0.001 for k in (0, 1)):
                problems.append(f"{o.name}: not resting on {item['support'].name}")
        if item["kind"] in ("under_cabinet_strip", "vanity_light_bar"):
            children = [child for child in o.children if child.type == "LIGHT"]
            if len(children) != 1:
                problems.append(f"{o.name}: missing task light")
            for child in children:
                p = child.evaluated_get(depsgraph).matrix_world.translation
                origin = G["P"](0, 0)
                x, y, z = p.x - origin.x, origin.y - p.y, p.z
                if item["kind"] == "under_cabinet_strip":
                    a, b, c, d = K["run"]
                    in_room = a < x < b and c < y < d
                else:
                    in_room = any(_bath_side(name, x, y) for name in _bath_views)
                if (not in_room or not _inside(x, y, floor) or _inside(x, y, walls)
                        or any(not lo[k] - 0.003 <= v <= hi[k] + 0.003 for k, v in enumerate((x, y, z)))):
                    problems.append(f"{child.name}: outside its room or not seated at light bar")
        if item["appliance"]:
            if abs(lo[2] - 0.90) > 0.002:
                problems.append(f"{o.name}: not resting on z=0.90")
            x, y = (lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2
            if any(math.hypot(x - a, y - b) < 0.12 for a, b in _things):
                problems.append(f"{o.name}: within 0.12 m of existing worktop decor")
            for a in (K["sink"], K["hob"]):
                if abs(x - a) - 0.35 < 0.12:
                    problems.append(f"{o.name}: within 0.12 m of sink/hob keep-out")
            if lo[0] < K["fridge"][1] or hi[0] > K["run"][1] or lo[1] < K["run"][2] or hi[1] > K["run"][3]:
                problems.append(f"{o.name}: overhangs worktop")
            if any(_inside(x, y, walls) for x in (lo[0], hi[0]) for y in (lo[1], hi[1])):
                problems.append(f"{o.name}: intersects wall strip")
    if faces > 40000:
        problems.append(f"hardware: {faces} evaluated faces exceeds 40000")
    print("HARDWARE FACES", faces)
    print("HARDWARE WARDROBES", [(w["index"], w["face"], w["handles"], w["omitted"]) for w in _wardrobes])
    print("HARDWARE OMITTED", _omitted)
    print("HARDWARE INVENTORY", [(i["obj"].name, i["kind"],
          tuple(tuple(round(v, 4) for v in p) for p in _bounds(G, i["obj"], depsgraph))) for i in _items])
    return problems
