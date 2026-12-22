import math


ITEMS = []
OBJECTS = []
DROPPED = []


def _inside(p, r, margin=0.0):
    return all(r[a + "0"] - margin < p[i] < r[a + "1"] + margin for i, a in enumerate("xy"))


def _overlap(a, b):
    return all(a[k + "0"] < b[k + "1"] - 0.0001 and a[k + "1"] > b[k + "0"] + 0.0001 for k in "xy")


def _rect(p, n, width, depth):
    ax, side = ("x", "y") if n[0] else ("y", "x")
    i = 0 if ax == "x" else 1
    end = p[i] + n[i] * depth
    return {ax + "0": min(p[i], end), ax + "1": max(p[i], end),
            side + "0": p[1 - i] - width / 2, side + "1": p[1 - i] + width / 2}


def _face(G, p, n, width, reach=0.22, head=False):
    ax, side = ("x", "y") if n[0] else ("y", "x")
    i = 0 if ax == "x" else 1
    sign = n[i]
    strips = list(G["WALLS"]["walls"])
    K = G["PLAN"]["kitchen"]
    x0, x1, y0, y1 = K["run"]
    if n == (0, 1) and abs(p[1] - y0) < 0.1:
        strips.append(dict(x0=K["fridge"][1], x1=x1, y0=y0, y1=y0 + 0.02))
    if head:
        strips += [G["snap"](o) for o in G["PLAN"]["openings"]]
    strips = [r for r in strips if r[side + "0"] < p[1 - i] + width / 2 - 0.0001
              and r[side + "1"] > p[1 - i] - width / 2 + 0.0001
              and abs(r[ax + ("1" if sign > 0 else "0")] - p[i]) < reach
              and r[ax + "1"] - r[ax + "0"] < 0.8]
    for fraction in (-0.499, -0.25, 0, 0.25, 0.499):
        across = p[1 - i] + width * fraction
        if not any(r[side + "0"] <= across <= r[side + "1"] for r in strips):
            return None
    faces = [r[ax + ("1" if sign > 0 else "0")] for r in strips]
    if not faces:
        return None
    q = list(p)
    q[i] = max(faces) if sign > 0 else min(faces)
    return tuple(q)


def _obstacles(G):
    out = []
    heights = {"wardrobe": (0, 2.4), "bed": (0, 1.15), "tv_console": (0, 0.5),
               "console": (0, 0.75), "shower": (0, 2.1), "vanity": (0.32, 1.9),
               "bathtub": (0, 0.56), "sofa": (0, 0.95)}
    for f in G["PLAN"]["furniture"]:
        if f["type"] in heights and "x0" in f:
            lo, hi = heights[f["type"]]
            out.append((f, lo, hi))
        elif f["type"] == "nightstand":
            x, y = f["at"]
            out.append((dict(x0=x - 0.22, x1=x + 0.22, y0=y - 0.2, y1=y + 0.2), 0.16, 0.52))
    K = G["PLAN"]["kitchen"]
    x0, x1, y0, y1 = K["run"]
    out.extend([(dict(x0=x0, x1=x1, y0=y0, y1=y1), 0, 0.9),
                (dict(x0=K["fridge"][0], x1=K["fridge"][1], y0=y0, y1=y1), 0, 2.3),
                (dict(x0=K["fridge"][1], x1=x1, y0=y0, y1=y0 + 0.36), 1.47, 2.3)])
    for ax, a0, a1, c in G["CURTAINS"]:
        side = "y" if ax == "x" else "x"
        out.append(({ax + "0": a0, ax + "1": a1, side + "0": c - 0.095, side + "1": c + 0.095}, 0.02, 2.72))
    return out


def _clear(G, r, z0, z1, probe, opening=True):
    for x in (r["x0"], (r["x0"] + r["x1"]) / 2, r["x1"]):
        for y in (r["y0"], (r["y0"] + r["y1"]) / 2, r["y1"]):
            if not any(_inside((x, y), f, 0.0002) for f in G["WALLS"]["floor"]):
                return False
    if any(_inside(probe, w, -0.0001) for w in G["WALLS"]["walls"]):
        return False
    if any(z0 < hi and z1 > lo and (_overlap(r, f) or _inside(probe, f)) for f, lo, hi in _obstacles(G)):
        return False
    if opening and any(z0 < (G["PLAN"]["door_head"] if o["kind"] in ("door", "entrance") else G["PLAN"]["window_head"])
                       and z1 > o.get("sill", 0) and _overlap(r, G["snap"](o)) for o in G["PLAN"]["openings"]):
        return False
    return True


def _front_clear(G, p, n, width, depth, z0, z1):
    tangent = (-n[1], n[0])
    for fraction in (-0.5, -0.25, 0, 0.25, 0.5):
        for front in (0.003, depth):
            q = (p[0] + tangent[0] * width * fraction + n[0] * (front + 0.03),
                 p[1] + tangent[1] * width * fraction + n[1] * (front + 0.03))
            if any(_inside(q, w, -0.0001) for w in G["WALLS"]["walls"]):
                return False
            if any(z0 < hi and z1 > lo and _inside(q, f) for f, lo, hi in _obstacles(G)):
                return False
    return True


def _crosses_opening(G, p, n, width, z0, z1):
    ax, side = ("x", "y") if n[0] else ("y", "x")
    index = 0 if n[0] else 1
    for opening in G["PLAN"]["openings"]:
        o = G["snap"](opening)
        if o["axis"] != side or z0 >= (G["PLAN"]["door_head"] if o["kind"] in ("door", "entrance") else G["PLAN"]["window_head"]) or z1 <= o.get("sill", 0):
            continue
        if abs(p[index] - (o[ax + "0"] + o[ax + "1"]) / 2) < 0.4 and p[1 - index] - width / 2 < o[side + "1"] and p[1 - index] + width / 2 > o[side + "0"]:
            return True
    return False


def _remember(o, item):
    OBJECTS.append((o, item))
    return o


def _box(G, item, name, p, n, width, z0, z1, back, front, mat):
    r = _rect((p[0] + n[0] * back, p[1] + n[1] * back), n, width, front - back)
    return _remember(G["box"]("fixture_" + name, r["x0"], r["x1"], r["y0"], r["y1"], z0, z1,
                              mat, bevel=0.0007, coll=G["INTERIOR"] if item["mount"] == "ceiling" else None), item)


def _cylinder(G, item, name, p, z, normal, radius, depth, mat):
    o = G["cyl"]("fixture_" + name, p[0], p[1], radius, 0, depth, mat, verts=32,
                  bevel=0.0005, coll=G["INTERIOR"] if item["mount"] == "ceiling" else None)
    v = G["Vector"]((normal[0], -normal[1], normal[2]))
    o.rotation_euler = v.to_track_quat("Z", "Y").to_euler()
    w = G["P"](*p)
    o.location = (w.x + v.x * depth / 2, w.y + v.y * depth / 2, z + v.z * depth / 2)
    return _remember(o, item)


def _item(kind, p, n, width, z0, z1, depth, mount="wall", group=None):
    r = _rect(p, n, width, depth)
    item = dict(kind=kind, p=p, n=n, width=width, z0=z0, z1=z1, depth=depth,
                rect=r, mount=mount, group=group or str(len(ITEMS)))
    ITEMS.append(item)
    return item


def _wall_item(G, kind, p, n, z, width=0.12, height=0.07, depth=0.009, travel=0.6):
    tangent = (-n[1], n[0])
    for step in [0] + [s * k for k in range(1, int(travel / 0.025) + 1) for s in (1, -1)]:
        q = _face(G, (p[0] + tangent[0] * step * 0.025, p[1] + tangent[1] * step * 0.025), n, width)
        if q is None:
            continue
        r = _rect(q, n, width, depth)
        probe = (q[0] + n[0] * (depth + 0.03), q[1] + n[1] * (depth + 0.03))
        if not _clear(G, r, z - height / 2, z + height / 2, probe):
            continue
        if not _front_clear(G, q, n, width, depth, z - height / 2, z + height / 2):
            continue
        if _crosses_opening(G, q, n, width, z - height / 2, z + height / 2):
            continue
        if any(i["kind"].startswith("entrance_") and _overlap(r, i["rect"])
               and z - height / 2 < i["z1"] and z + height / 2 > i["z0"] for i in ITEMS):
            continue
        if any(math.dist((q[0], q[1], z), (*i["p"], (i["z0"] + i["z1"]) / 2)) < 0.15 for i in ITEMS):
            continue
        item = _item(kind, q, n, width, z - height / 2, z + height / 2, depth)
        item["reference"] = (p[0] + tangent[0] * step * 0.025, p[1] + tangent[1] * step * 0.025)
        return item
    DROPPED.append(kind + " near " + str(p) + ": no clear wall position")
    return None


def _plate(G, item):
    if item is None:
        return
    p, n, kind = item["p"], item["n"], item["kind"]
    z0, z1 = item["z0"], item["z1"]
    M = G["M"]
    _box(G, item, kind, p, n, item["width"], z0, z1, 0, item["depth"], M["tv"] if kind == "intercom" else M["white"])
    if kind == "switch":
        for s in (-1, 1):
            q = (p[0] - n[1] * s * 0.027, p[1] + n[0] * s * 0.027)
            _box(G, item, "rocker", q, n, 0.047, z0 + 0.01, z1 - 0.01, 0.009, 0.010, M["door"])
    elif kind == "intercom":
        _box(G, item, "intercom_screen", p, n, 0.137, z0 + 0.022, z1 - 0.022, 0.015, 0.0155, M["frame"])
    else:
        plate = OBJECTS[-1][0]
        for s in (-1, 1):
            q = (p[0] - n[1] * s * 0.03, p[1] + n[0] * s * 0.03)
            cutter = _cylinder(G, item, "socket_cutter", (q[0] + n[0] * 0.003, q[1] + n[1] * 0.003),
                               (z0 + z1) / 2, (*n, 0), 0.0195, 0.012, M["white"])
            mod = plate.modifiers.new("recess", "BOOLEAN")
            mod.operation, mod.object = "DIFFERENCE", cutter
            G["bpy"].context.view_layer.update()
            G["bpy"].context.view_layer.objects.active = plate
            G["bpy"].ops.object.modifier_move_up(modifier=mod.name)
            G["bpy"].context.view_layer.objects.active = plate
            G["bpy"].ops.object.modifier_apply(modifier=mod.name)
            OBJECTS.pop()
            G["PARTS"][:] = [(o, stage) for o, stage in G["PARTS"] if o != cutter]
            G["bpy"].data.objects.remove(cutter, do_unlink=True)
            _cylinder(G, item, "socket_well", (q[0] + n[0] * 0.003, q[1] + n[1] * 0.003),
                      (z0 + z1) / 2, (*n, 0), 0.0192, 0.0005, M["door"])
            for sign in (-1, 1):
                hole = (q[0] - n[1] * sign * 0.008, q[1] + n[0] * sign * 0.008)
                _cylinder(G, item, "socket_pin", (hole[0] + n[0] * 0.0035, hole[1] + n[1] * 0.0035),
                          (z0 + z1) / 2, (*n, 0), 0.0024, 0.0003, M["black"])


def _entrance(G):
    opening = next(o for o in G["PLAN"]["openings"] if o["kind"] == "entrance")
    o = G["snap"](opening)
    lo, hi = o["x0"], o["x1"]
    centre = (lo + hi) / 2
    band = (o["y0"] + o["y1"]) / 2
    face, n = band + 0.03, (0, 1)
    head, top, M = G["PLAN"]["door_head"], G["PLAN"]["door_head"] - 0.01, G["M"]
    leaf_lo, leaf_hi = lo + 0.02, hi - 0.02
    if opening.get("leaf"):
        hinge = min((leaf_lo, leaf_hi), key=lambda x: abs(x - opening["leaf"]["hinge"][0]))
    else:
        walls = [w for w in G["WALLS"]["walls"] if w["y1"] - w["y0"] > w["x1"] - w["x0"]]
        distance = lambda x, w: math.hypot(max(w["x0"] - x, 0, x - w["x1"]), max(w["y0"] - band, 0, band - w["y1"]))
        wall = min(walls, key=lambda w: distance(centre, w))
        hinge = min((leaf_lo, leaf_hi), key=lambda x: distance(x, wall))
    latch = leaf_hi if hinge == leaf_lo else leaf_lo
    inward = 1 if latch == leaf_lo else -1
    G["ENTRANCE_SIDES"] = dict(hinge=hinge, latch=latch)
    for along, width, z0, z1 in ((lo - 0.02, 0.04, 0, head),
                                  (hi + 0.02, 0.04, 0, head),
                                  (lo - 0.02, 0.04, head, head + 0.04),
                                  (centre, hi - lo, head, head + 0.04),
                                  (hi + 0.02, 0.04, head, head + 0.04)):
        p = (along, o["y1"])
        q = _face(G, p, n, width, head=z0 >= head)
        if q is None:
            DROPPED.append("entrance_frame: unsupported " + str(p))
            continue
        i = _item("entrance_frame", q, n, width, z0, z1, 0.015, group="entrance_frame")
        i["head"], i["reference"] = z0 >= head, p
        _box(G, i, "entrance_frame", q, n, width, z0, z1, 0, 0.015, M["frame"])
    p = (latch + inward * 0.06, face)
    i = _item("entrance_lock", p, n, 0.075, 0.905, 1.095, 0.049, mount="entrance")
    _box(G, i, "entrance_lock", p, n, 0.075, 0.905, 1.095, 0, 0.035, M["black"])
    _box(G, i, "entrance_battery_line", p, n, 0.069, 1.034, 1.035, 0.035, 0.0355, M["frame"])
    _cylinder(G, i, "entrance_thumb_turn", (p[0], face + 0.035), 0.97, (*n, 0), 0.015, 0.012, M["steel"])
    _box(G, i, "entrance_thumb_grip", (p[0], face + 0.047), n, 0.021, 0.967, 0.973, 0, 0.002, M["black"])
    p = (latch + inward * 0.15, face)
    i = _item("entrance_pull", p, n, 0.025, 0.89, 1.11, 0.055, mount="entrance")
    for z in (0.92, 1.08):
        _cylinder(G, i, "entrance_pull_standoff", p, z, (*n, 0), 0.009, 0.043, M["steel"])
    _box(G, i, "entrance_pull", p, n, 0.025, 0.89, 1.11, 0.043, 0.055, M["steel"])
    p = (centre, face)
    i = _item("entrance_peephole", p, n, 0.014, 1.493, 1.507, 0.0035, mount="entrance")
    _cylinder(G, i, "entrance_peephole_ring", p, 1.5, (*n, 0), 0.007, 0.003, M["steel"])
    _cylinder(G, i, "entrance_peephole_lens", (centre, face + 0.003), 1.5, (*n, 0), 0.0045, 0.0005, M["tv"])
    p = (latch + inward * 0.035, face)
    i = _item("entrance_latch", p, n, 0.02, 1.255, 1.345, 0.0045, mount="entrance")
    _box(G, i, "entrance_latch", p, n, 0.02, 1.255, 1.345, 0, 0.004, M["steel"])
    for z in (1.265, 1.335):
        _cylinder(G, i, "entrance_latch_screw", (p[0], face + 0.004), z, (*n, 0), 0.002, 0.0005, M["black"])
    p = (hinge - inward * 0.16, face)
    i = _item("entrance_closer", (hinge - inward * 0.23, face), n, 0.4, top - 0.1, head + 0.025, 0.16, mount="entrance")
    _box(G, i, "entrance_closer", p, n, 0.24, top - 0.1, top - 0.04, 0, 0.045, M["steel"])
    wall_face = _face(G, (hinge - inward * 0.42, o["y1"]), n, 0.02, head=True)
    points = ((p[0], face + 0.035, top - 0.04),
              (hinge - inward * 0.35, face + 0.12, top - 0.025),
              (hinge - inward * 0.42, wall_face[1] + 0.022, head + 0.015))
    for a, b in zip(points, points[1:]):
        start, end = G["P"](*a[:2]), G["P"](*b[:2])
        v = G["Vector"]((end.x - start.x, end.y - start.y, b[2] - a[2]))
        arm = _box(G, i, "entrance_closer_arm", (0, 0), n, 0.012, 0, v.length, -0.004, 0.004, M["steel"])
        arm.rotation_euler = v.to_track_quat("Z", "Y").to_euler()
        arm.location = ((start.x + end.x) / 2, (start.y + end.y) / 2, (a[2] + b[2]) / 2)
    p = (centre, face)
    i = _item("entrance_threshold", p, n, hi - lo, 0, 0.012, 0.08, mount="floor")
    _box(G, i, "entrance_threshold", p, n, hi - lo, 0, 0.012, 0, 0.08, M["steel"])
    G["SHOT"]["fixture_entrance_face"] = lambda: G["interior"]((centre, face + 1.6), (centre, face), 14, eye=1.08)


def add(G):
    ITEMS.clear()
    OBJECTS.clear()
    DROPPED.clear()
    old_stage = G["STAGE"][0]
    G["STAGE"][0] = "builtin"
    M, head = G["M"], G["PLAN"]["door_head"]
    room_normal = {"wardrobe": (0, -1), "laundry": (0, -1), "bath1": (0, -1), "bath2": (0, -1),
                   "master": (1, 0), "bedroom2": (0, 1), "bedroom3": (0, 1)}
    for opening in G["PLAN"]["openings"]:
        if opening["kind"] != "door":
            continue
        o = G["snap"](opening)
        ax = o["axis"]
        lo, hi = o[ax + "0"], o[ax + "1"]
        cross = "y" if ax == "x" else "x"
        group = "door_" + o["name"]
        for sign in (-1, 1):
            n = (0, sign) if ax == "x" else (sign, 0)
            band = o[cross + ("1" if sign > 0 else "0")]
            for along, width, z0, z1 in ((lo - 0.03, 0.06, 0.01, head),
                                         (hi + 0.03, 0.06, 0.01, head),
                                         ((lo + hi) / 2, hi - lo + 0.12, head, head + 0.06)):
                p = (along, band) if ax == "x" else (band, along)
                q = _face(G, p, n, width, head=z0 >= head)
                if q is None:
                    DROPPED.append(group + ": unsupported casing " + str(p))
                    continue
                i = _item("casing", q, n, width, z0, z1, 0.012, group=group)
                i["head"] = z0 >= head
                i["reference"] = p
                probe = (q[0] + n[0] * 0.042, q[1] + n[1] * 0.042)
                if not _clear(G, i["rect"], z0, z1, probe, opening=False):
                    ITEMS.pop()
                    DROPPED.append(group + ": obstructed casing " + str(p))
                    continue
                if any(j["group"] != group and math.dist((*q, (z0 + z1) / 2),
                       (*j["p"], (j["z0"] + j["z1"]) / 2)) < 0.15 for j in ITEMS[:-1]):
                    ITEMS.pop()
                    DROPPED.append(group + ": casing too close to adjacent fixture " + str(p))
                    continue
                _box(G, i, "casing", q, n, width, z0, z1, 0, 0.012, M.get("leaf", M["door"]))
        leaf = opening.get("leaf")
        if leaf:
            hx, hy = leaf["hinge"]
            tx, ty = leaf["to"]
            horizontal = abs(tx - hx) > abs(ty - hy)
            tangent = ((1 if tx > hx else -1), 0) if horizontal else (0, (1 if ty > hy else -1))
            free = (tx - tangent[0] * 0.06, hy) if horizontal else (hx, ty - tangent[1] * 0.06)
            for sign in (-1, 1):
                n = (0, sign) if horizontal else (sign, 0)
                p = (free[0] + n[0] * 0.02, free[1] + n[1] * 0.02)
                i = _item("handle", p, n, 0.145, 0.975, 1.025, 0.04, mount="leaf", group=group)
                i["leaf"] = leaf
                i["rect"] = _rect((p[0] - tangent[0] * 0.051, p[1] - tangent[1] * 0.051), n, 0.152, 0.04)
                if not _clear(G, i["rect"], 0.975, 1.025, (p[0] + n[0] * 0.07, p[1] + n[1] * 0.07), opening=False):
                    ITEMS.pop()
                    DROPPED.append(group + ": obstructed handle face " + str(p))
                    continue
                if not _front_clear(G, (p[0] - tangent[0] * 0.051, p[1] - tangent[1] * 0.051), n, 0.152, 0.04, 0.975, 1.025):
                    ITEMS.pop()
                    DROPPED.append(group + ": obstructed handle front clearance " + str(p))
                    continue
                _cylinder(G, i, "handle_rose", p, 1.0, (*n, 0), 0.025, 0.004, M["steel"])
                _cylinder(G, i, "handle_neck", (p[0] + n[0] * 0.004, p[1] + n[1] * 0.004),
                          1.0, (*n, 0), 0.009, 0.02, M["steel"])
                q = (p[0] + n[0] * 0.031, p[1] + n[1] * 0.031)
                _cylinder(G, i, "handle_lever", q, 1.0, (-tangent[0], -tangent[1], 0), 0.007, 0.12, M["steel"])
        n = room_normal[o["name"]]
        hinge = leaf["hinge"][0 if ax == "x" else 1] if leaf else lo
        latch = hi if abs(hinge - lo) < abs(hinge - hi) else lo
        along = latch + (0.27 if latch == hi else -0.27)
        band = o[cross + ("1" if (n[0] or n[1]) > 0 else "0")]
        p = (along, band) if ax == "x" else (band, along)
        _plate(G, _wall_item(G, "switch", p, n, 1.2))
    _plate(G, _wall_item(G, "switch", (11.7, 13.3), (0, 1), 1.2, travel=0.9))
    _entrance(G)
    _plate(G, _wall_item(G, "intercom", (12.1, 13.3), (0, 1), 1.4, 0.18, 0.13, 0.015, travel=0.9))
    for p in ((10.75, 17.02), (10.75, 19.73)):
        _plate(G, _wall_item(G, "socket_living", p, (-1, 0), 0.3, travel=0.25))
    for p, n in (((14.1, 17.12), (-1, 0)), ((14.2, 15.37), (1, 0)), ((20.9, 17.52), (-1, 0))):
        _plate(G, _wall_item(G, "socket_bed", p, n, 0.3, travel=0.7))
    for x in (7.98, 9.16):
        i = _wall_item(G, "socket_kitchen", (x, 14.2), (0, 1), 1.1, travel=0.12)
        if i:
            i["splashback"] = True
            _plate(G, i)
    G["STAGE"][0] = "ceiling"
    ceiling_specs = [("cassette", 8.8, 19.85), ("cassette", 12.4, 19.65),
                     ("cassette", 16.1, 17.9), ("cassette", 19.2, 17.9),
                     ("detector", 8.8, 18.4), ("detector", 9.0, 15.5), ("detector", 12.5, 18.3),
                     ("detector", 15.6, 16.7), ("detector", 19.3, 16.5),
                     ("detector", 16.65, 11.9), ("detector", 19.6, 11.8),
                     ("detector", 15.9, 12.7), ("detector", 13.9, 12.0), ("detector", 12.7, 15.1),
                     ("diffuser", 10.1, 14.95), ("diffuser", 16.75, 12.5), ("diffuser", 19.6, 12.55)]
    for kind, x, y in ceiling_specs:
        w, d, depth = (1.2, 0.36, 0.025) if kind == "cassette" else ((0.09, 0.09, 0.03) if kind == "detector" else (0.15, 0.15, 0.025))
        p, n = (x, y - d / 2), (0, 1)
        i = _item(kind, p, n, w, G["H"] - depth, G["H"], d, mount="ceiling")
        if kind == "cassette":
            _box(G, i, kind, p, n, w, i["z0"], i["z1"], 0, d, M["white"])
            _box(G, i, "cassette_slot", (x, y + 0.135), n, 1.04, G["H"] - 0.026, G["H"] - 0.025, 0, 0.02, M["black"])
            _box(G, i, "cassette_intake", (x, y - 0.12), n, 0.9, G["H"] - 0.026, G["H"] - 0.025, 0, 0.16, M["frame"])
            for k in range(9):
                _box(G, i, "cassette_slat", (x, y - 0.116 + k * 0.018), n, 0.9,
                     G["H"] - 0.027, G["H"] - 0.026, 0, 0.009, M["white"])
        else:
            _cylinder(G, i, kind, (x, y), G["H"], (0, 0, -1), w / 2, depth, M["white"])
            if kind == "diffuser":
                _cylinder(G, i, "diffuser_shadow", (x, y), G["H"] - depth, (0, 0, -1), 0.059, 0.001, M["frame"])
                _cylinder(G, i, "diffuser_disc", (x, y), G["H"] - depth - 0.001, (0, 0, -1), 0.05, 0.002, M["white"])
            else:
                _cylinder(G, i, "detector_sensor", (x, y), G["H"] - depth, (0, 0, -1), 0.013, 0.001, M["paper"])
    G["STAGE"][0] = old_stage
    for name, p0, p1, lens, eye in (("fixture_door", (11.65, 18.3), (11.45, 16.15), 18, 1.1),
                                    ("fixture_door_reverse", (11.7, 14.9), (11.45, 16.15), 26, 1.15),
                                    ("fixture_tv", (8.7, 18.37), (10.7, 18.37), 20, 0.7),
                                    ("fixture_tv_oblique", (8.7, 19.7), (10.7, 18.5), 23, 0.7),
                                    ("fixture_kitchen", (9.1, 16.0), (9.1, 14.2), 23, 1.1),
                                    ("fixture_kitchen_oblique", (10.4, 16.1), (8.8, 14.2), 23, 1.1),
                                    ("fixture_entrance", (12.4, 15.1), (12.0, 13.25), 28, 1.3)):
        G["SHOT"][name] = lambda p0=p0, p1=p1, lens=lens, eye=eye: G["interior"](p0, p1, lens, eye=eye)
    def ceiling_view(p0, p1, exposure=None):
        cam = G["interior"](p0, p1, 18, eye=1.15)
        if exposure is not None:
            G["scene"].view_settings.exposure = exposure
        target = G["P"](*p1)
        cam.rotation_euler = (G["Vector"]((target.x, target.y, G["H"])) - cam.location).to_track_quat("-Z", "Y").to_euler()
        return cam
    G["SHOT"]["fixture_ceiling"] = lambda: ceiling_view((10.0, 17.0), (8.8, 19.2))
    G["SHOT"]["fixture_ceiling_reverse"] = lambda: ceiling_view((7.7, 18.0), (8.8, 19.85))
    G["SHOT"]["fixture_bed_ceiling"] = lambda: ceiling_view((11.5, 17.0), (12.4, 19.6))
    for name, p0, p1 in (("bed3_reverse", (13.3, 18.0), (12.4, 19.65)),
                          ("bed2", (15.1, 15.5), (16.1, 17.7)),
                          ("bed2_reverse", (16.6, 16.4), (16.1, 17.9)),
                          ("master", (19.8, 15.4), (19.2, 17.7)),
                          ("master_reverse", (18.7, 16.3), (19.2, 17.9)),
                          ("bath1", (16.9, 12.8), (16.7, 11.9)),
                          ("bath1_reverse", (16.7, 11.3), (16.75, 12.4)),
                          ("bath2", (19.55, 12.8), (19.6, 11.8)),
                          ("bath2_reverse", (19.6, 11.3), (19.6, 12.5)),
                          ("laundry", (15.8, 12.8), (15.9, 12.7)),
                          ("laundry_reverse", (15.5, 12.8), (15.9, 12.7)),
                          ("wardrobe", (14.0, 12.7), (13.9, 12.0)),
                          ("wardrobe_reverse", (13.9, 11.6), (13.9, 12.0)),
                          ("hall", (12.6, 14.1), (12.7, 15.1)),
                          ("hall_reverse", (12.8, 15.8), (12.7, 15.1)),
                          ("kitchen", (9.8, 16.0), (10.1, 14.95)),
                          ("kitchen_reverse", (9.4, 14.9), (10.1, 14.95))):
        exposure = 4.0 if name.startswith(("bath", "laundry")) else (2.5 if name.startswith(("wardrobe", "hall")) else None)
        G["SHOT"]["fixture_ceiling_" + name] = lambda p0=p0, p1=p1, exposure=exposure: ceiling_view(p0, p1, exposure)
    for index, item in enumerate(i for i in ITEMS if i["kind"] == "socket_bed"):
        p, n = item["p"], item["n"]
        for suffix, offset in (("", 0), ("_oblique", 0.05 if index == 2 else -0.1)):
            p0 = (p[0] + n[0] * 0.85, p[1] + n[1] * 0.85 + offset)
            G["SHOT"]["fixture_bedsocket_" + str(index) + suffix] = lambda p0=p0, p=p: G["interior"](p0, p, 35, eye=0.3)
    for index, item in enumerate(i for i in ITEMS if i["kind"] == "socket_kitchen"):
        p = item["p"]
        for suffix, offset in (("", 0), ("_oblique", 0.25)):
            p0 = (p[0] + offset, p[1] + 0.85)
            G["SHOT"]["fixture_kitchensocket_" + str(index) + suffix] = lambda p0=p0, p=p: G["interior"](p0, p, 35, eye=1.1)


def check(G):
    problems = []
    door = G["bpy"].data.objects["entrance_door"]
    door_bounds = [door.matrix_world @ G["Vector"](c) for c in door.bound_box]
    entrance_face = G["P"](0, 0).y - min(v.y for v in door_bounds)
    for i in ITEMS:
        p, n, r = i["p"], i["n"], i["rect"]
        name = i["kind"] + " at " + str(tuple(round(v, 4) for v in p))
        z = (i["z0"] + i["z1"]) / 2
        if i["mount"] == "wall":
            face = _face(G, i.get("reference", p), n, i["width"], head=i.get("head", False))
            if face is None or math.dist(face, p) > 0.003:
                problems.append(name + ": back not on outermost wall face")
            if i["kind"] not in ("casing", "entrance_frame") and _crosses_opening(G, p, n, i["width"], i["z0"], i["z1"]):
                problems.append(name + ": projects over an opening")
        elif i["mount"] == "entrance":
            if abs(p[1] - entrance_face) > 0.003 or n != (0, 1):
                problems.append(name + ": back not on inside entrance door face")
        elif i["mount"] == "floor":
            if abs(i["z0"]) > 0.003:
                problems.append(name + ": back not on floor")
        elif i["mount"] == "ceiling":
            if abs(i["z1"] - G["H"]) > 0.003:
                problems.append(name + ": back not on ceiling underside")
            sources = [(x, y, 0.055) for x, y in G["DOWN"]] + [(*f["at"], 0.22) for f in G["PLAN"]["furniture"] if f["type"] == "pendant"]
            for x, y, radius in sources:
                distance = math.hypot(max(r["x0"] - x, 0, x - r["x1"]), max(r["y0"] - y, 0, y - r["y1"]))
                if distance < 0.3 + radius:
                    problems.append(name + ": less than 0.3 m edge clearance from light " + str((x, y)))
        else:
            leaf = i["leaf"]
            ax = 0 if n[0] else 1
            if abs(p[ax] - leaf["hinge"][ax] - n[ax] * 0.02) > 0.003:
                problems.append(name + ": back not on actual open leaf")
        probe = (p[0] + n[0] * (i["depth"] + 0.03), p[1] + n[1] * (i["depth"] + 0.03))
        if i["mount"] == "ceiling":
            probe = ((r["x0"] + r["x1"]) / 2, (r["y0"] + r["y1"]) / 2)
        if not _clear(G, r, i["z0"], i["z1"], probe, opening=i["kind"] not in ("casing", "handle") and not i["kind"].startswith("entrance_")):
            problems.append(name + ": footprint/probe obstructed or outside floor")
    for a, i in enumerate(ITEMS):
        for j in ITEMS[a + 1:]:
            if i["kind"].startswith("entrance_") or j["kind"].startswith("entrance_"):
                continue
            if i["group"] == j["group"]:
                continue
            centre = lambda k: ((k["rect"]["x0"] + k["rect"]["x1"]) / 2, (k["rect"]["y0"] + k["rect"]["y1"]) / 2, (k["z0"] + k["z1"]) / 2)
            if math.dist(centre(i), centre(j)) < 0.15:
                problems.append(i["kind"] + " / " + j["kind"] + ": centres closer than 0.15 m")
    deps = G["bpy"].context.evaluated_depsgraph_get()
    faces = 0
    supports = []
    for obj, i in OBJECTS:
        evaluated = obj.evaluated_get(deps)
        mesh = evaluated.to_mesh()
        faces += len(mesh.polygons)
        bounds = [obj.matrix_world @ G["Vector"](c) for c in obj.bound_box]
        origin = G["P"](0, 0)
        pts = [(v.x - origin.x, origin.y - v.y) for v in bounds]
        if any(not any(_inside(p, f, 0.0002) for f in G["WALLS"]["floor"]) for p in pts):
            problems.append(obj.name + ": object outside floor footprint")
        if i["mount"] == "ceiling" and (i["z1"] != G["H"] or G["INTERIOR"] not in obj.users_collection):
            problems.append(obj.name + ": ceiling collection/back mismatch")
        if i["mount"] == "floor":
            direct = abs(min(v.z for v in bounds)) <= 0.003
            if max(v.z for v in bounds) > 0.08:
                problems.append(obj.name + ": exceeds entrance floor projection limit 0.08")
        elif i["mount"] != "ceiling":
            world_n = G["Vector"]((i["n"][0], -i["n"][1], 0))
            anchor = G["P"](*i["p"])
            distances = [(v - G["Vector"]((anchor.x, anchor.y, 0))).dot(world_n) for v in bounds]
            if min(distances) < -0.003:
                problems.append(obj.name + ": behind mounting surface")
            direct = abs(min(distances)) <= 0.003
            if i["kind"].startswith("entrance_"):
                limit = 0.16 if obj.name.startswith("fixture_entrance_closer_arm") else 0.08
                if max(distances) > limit + 0.0001:
                    problems.append(obj.name + ": exceeds entrance projection limit " + str(limit))
        else:
            direct = abs(max(v.z for v in bounds) - G["H"]) <= 0.003
        low = [min(v[k] for v in bounds) for k in range(3)]
        high = [max(v[k] for v in bounds) for k in range(3)]
        attached = any(parent is i and math.sqrt(sum(max(lo[k] - high[k], low[k] - hi[k], 0) ** 2
                       for k in range(3))) <= 0.003 for parent, lo, hi in supports)
        if not direct and not attached:
            problems.append(obj.name + ": component back not within 3 mm of mount or attached fixture surface")
        for parent, lo, hi in supports:
            if parent is i or not (i["kind"].startswith("entrance_") or parent["kind"].startswith("entrance_")):
                continue
            if all(low[k] < hi[k] - 0.0001 and high[k] > lo[k] + 0.0001 for k in range(3)):
                problems.append(obj.name + " / " + parent["kind"] + ": overlapping fixtures")
        supports.append((i, low, high))
        r = dict(x0=min(p[0] for p in pts), x1=max(p[0] for p in pts),
                 y0=min(p[1] for p in pts), y1=max(p[1] for p in pts))
        probe = ((r["x0"] + r["x1"]) / 2, (r["y0"] + r["y1"]) / 2)
        if i["mount"] != "ceiling":
            ax = "x" if i["n"][0] else "y"
            index = 0 if ax == "x" else 1
            sign = i["n"][index]
            probe = list(probe)
            probe[index] = r[ax + ("1" if sign > 0 else "0")] + sign * 0.03
        if not _clear(G, r, low[2], high[2], probe, opening=i["kind"] not in ("casing", "handle") and not i["kind"].startswith("entrance_")):
            problems.append(obj.name + ": actual object footprint/front probe obstructed at " + str(tuple(round(v, 4) for v in probe)))
        evaluated.to_mesh_clear()
    G["FIXTURE_INVENTORY"] = ITEMS
    G["FIXTURE_DROPPED"] = DROPPED
    G["FIXTURE_FACES"] = faces
    if faces > 40000:
        problems.append("fixture face budget exceeded: " + str(faces))
    return problems
