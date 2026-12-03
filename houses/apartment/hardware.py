import math


_items = []
_wardrobes = []
_omitted = []
_things = ((9.15, 14.56), (8.84, 14.62), (8.93, 14.50),
           (10.05, 14.55), (10.45, 14.50))


def _inside(x, y, rects):
    return any(r["x0"] <= x <= r["x1"] and r["y0"] <= y <= r["y1"] for r in rects)


def _assembly(G, name, boxes=(), cones=()):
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
    return G["_finish"](G["_obj"](name, bm, [G["M"]["steel"], G["M"]["black"]]), 0.001, 2)


def _record(o, kind, mount=None, appliance=False, wardrobe=None):
    _items.append(dict(obj=o, kind=kind, mount=mount, appliance=appliance, wardrobe=wardrobe))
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
    panel("upper_bottom_gap", (fx1 + 0.004, x1 - 0.004, y0 + 0.35, y0 + 0.351,
                               1.490, 1.494), "black", (1, 1, y0 + 0.35))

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
    }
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


def check(G):
    problems = []
    depsgraph = G["bpy"].context.evaluated_depsgraph_get()
    faces = 0
    floor, walls = G["WALLS"]["floor"], G["WALLS"]["walls"]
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
        xs.update(r[k] for r in floor for k in ("x0", "x1") if lo[0] < r[k] < hi[0])
        ys.update(r[k] for r in floor for k in ("y0", "y1") if lo[1] < r[k] < hi[1])
        xs, ys = sorted(xs), sorted(ys)
        xs += [(a + b) / 2 for a, b in zip(xs, xs[1:])]
        ys += [(a + b) / 2 for a, b in zip(ys, ys[1:])]
        if any(not _inside(x, y, floor) for x in xs for y in ys):
            problems.append(f"{o.name}: outside WALLS floor footprint")
        if item["mount"]:
            axis, sign, surface = item["mount"]
            back = lo[axis] if sign > 0 else hi[axis]
            tip = hi[axis] if sign > 0 else lo[axis]
            if abs(back - surface) > 0.003 + 1e-6:
                problems.append(f"{o.name}: back is {abs(back - surface):.4f} m off mounting surface")
            if sign * (tip - surface) > 0.060 + 1e-6:
                problems.append(f"{o.name}: protrudes over 60 mm")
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
