"""A camera-visible new-town district, 38 m below the apartment floor."""

from math import cos, hypot, radians, sin, tan, tau
from random import Random


GROUND = -38.0
STOREY = 2.9
REACH = 1500
CENTRE = (12.0, 18.0)
HAZE = (0.40, 0.46, 0.54)


def _material(G, name, colour, haze=0.0):
    mat = G["principled"]("outside " + name, colour, rough=0.86)
    # No gloss: the camera looks toward a low sun, and a grazing highlight turns the whole ground white.
    mat.node_tree.nodes["Principled BSDF"].inputs["Specular IOR Level"].default_value = 0.0
    if haze:
        nodes, links = mat.node_tree.nodes, mat.node_tree.links
        air = nodes.new("ShaderNodeEmission")
        air.inputs["Color"].default_value = (*HAZE, 1)
        mix = nodes.new("ShaderNodeMixShader")
        mix.inputs[0].default_value = haze
        links.new(nodes["Principled BSDF"].outputs[0], mix.inputs[1])
        links.new(air.outputs[0], mix.inputs[2])
        links.new(mix.outputs[0], nodes["Material Output"].inputs["Surface"])
    return mat


def _land(G):
    mat = _material(G, "land under the city", (0.12, 0.15, 0.10), 0.10)
    nodes, links = mat.node_tree.nodes, mat.node_tree.links
    position = nodes.new("ShaderNodeNewGeometry").outputs["Position"]
    noise = nodes.new("ShaderNodeTexNoise")
    noise.inputs["Scale"].default_value = 0.008
    links.new(position, noise.inputs["Vector"])
    green = nodes.new("ShaderNodeMixRGB")
    green.inputs[1].default_value = (0.023, 0.044, 0.024, 1)
    green.inputs[2].default_value = (0.11, 0.13, 0.085, 1)
    links.new(noise.outputs["Fac"], green.inputs[0])
    links.new(green.outputs[0], nodes["Principled BSDF"].inputs["Base Color"])

    distance = nodes.new("ShaderNodeVectorMath")
    distance.operation = "DISTANCE"
    p = G["P"](*CENTRE)
    distance.inputs[1].default_value = (p.x, p.y, GROUND)
    links.new(position, distance.inputs[0])
    fade = nodes.new("ShaderNodeMapRange")
    fade.interpolation_type = "SMOOTHSTEP"
    fade.inputs["From Min"].default_value = 850
    fade.inputs["From Max"].default_value = REACH
    links.new(distance.outputs["Value"], fade.inputs["Value"])
    edge = nodes.new("ShaderNodeMixShader")
    links.new(fade.outputs[0], edge.inputs[0])
    links.new(nodes["Mix Shader"].outputs[0], edge.inputs[1])
    links.new(nodes.new("ShaderNodeBsdfTransparent").outputs[0], edge.inputs[2])
    links.new(edge.outputs[0], nodes["Material Output"].inputs["Surface"])
    return mat


def _batch():
    return [], [], []


def _surface(batch, points, slot, faces):
    verts, polygons, slots = batch
    start = len(verts)
    verts.extend(points)
    for face in faces:
        polygons.append(tuple(start + i for i in face))
        slots.append(slot)


def _quad(batch, points, slot):
    _surface(batch, points, slot, ((0, 1, 2, 3),))


def _plane(batch, x0, x1, y0, y1, z, slot):
    _quad(batch, ((x0, y0, z), (x0, y1, z), (x1, y1, z), (x1, y0, z)), slot)


def _box(batch, x0, x1, y0, y1, z0, z1, slot):
    points = [(x, y, z) for z in (z0, z1)
              for x, y in ((x0, y0), (x0, y1), (x1, y1), (x1, y0))]
    _surface(batch, points, slot, ((3, 2, 1, 0), (4, 5, 6, 7), (0, 1, 5, 4),
                                   (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)))


def _mesh(G, name, batch, materials):
    bpy = G["bpy"]
    points, faces, slots = batch
    vertices = []
    for x, y, z in points:
        p = G["P"](x, y)
        vertices.append((p.x, p.y, z))
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(vertices, [], faces)
    for mat in materials:
        mesh.materials.append(mat)
    mesh.polygons.foreach_set("material_index", slots)
    mesh.update()
    obj = bpy.data.objects.new(name, mesh)
    G["OUTSIDE"].objects.link(obj)
    # The district is scenery. Keep the original HDRI and sun on indirect rays.
    obj.visible_shadow = False
    obj.visible_diffuse = False
    obj.visible_glossy = False
    obj.visible_transmission = False
    obj.visible_volume_scatter = False
    return obj


def _facade(batch, rng, along_x, lo, hi, edge, sign, floors, residential, distance, style):
    span = hi - lo
    bays = max(2, round(span / (3.15 if residential else 3.9)))
    pitch = span / bays

    def panel(a, b, bottom, top, offset, slot):
        d = edge + sign * offset
        if along_x:
            corners = ((a, d, bottom), (b, d, bottom), (b, d, top), (a, d, top))
        else:
            corners = ((d, b, bottom), (d, a, bottom), (d, a, top), (d, b, top))
        _quad(batch, corners if sign > 0 else corners[::-1], slot)

    gable = residential and span < 22 and style != 1
    core = bays // 2 + (style - 1)
    for i in range(bays):
        a = lo + i * pitch
        b = a + pitch
        if gable and i in (0, bays - 1):
            panel(a + 0.20, b - 0.18, GROUND + 0.25, GROUND + floors * STOREY - 0.45, 0.012, 2)
        elif residential and i == core:
            panel(a + 0.14, b - 0.14, GROUND + 0.25, GROUND + floors * STOREY - 0.45, 0.012, 2)
        for f in range(floors):
            z = GROUND + f * STOREY
            if gable and i == core and (f + 1) % 4 != 0:
                continue
            balcony = residential and not gable and i != core and (i + style) % 3 != 0
            inset = pitch * (0.24 if gable or i == core else 0.09)
            sill = z + (0.56 if balcony else 1.06)
            panel(a + inset, b - inset, sill, z + 2.62, 0.035, 1)
            if distance >= 450:
                continue
            mid = a + pitch * 0.55
            panel(mid - 0.041, mid + 0.041, sill, z + 2.62, 0.045, 0)
            if rng.random() < 0.17:
                panel(mid + 0.043, b - inset, sill, z + 2.62, 0.048, 4)
            if balcony and distance < 180:
                d0, d1 = sorted((edge - sign * 0.04, edge + sign * 0.36))
                if along_x:
                    _box(batch, a + inset, b - inset, d0, d1, z + 0.41, z + 0.59, 3)
                else:
                    _box(batch, d0, d1, a + inset, b - inset, z + 0.41, z + 0.59, 3)
                panel(a + inset, b - inset, z + 0.59, z + 1.17, 0.34, 5)
            elif balcony:
                panel(a + inset, b - inset, z + 0.59, z + 1.17, 0.06, 5)


def _building(G, rng, spec, materials, index, style):
    dx, dy, width, depth, floors = spec
    x, y = CENTRE[0] + dx, CENTRE[1] + dy
    x0, x1, y0, y1 = x - width / 2, x + width / 2, y - depth / 2, y + depth / 2
    roof = GROUND + floors * STOREY
    residential = floors >= 15
    distance = hypot(dx, dy)
    batch = _batch()
    _box(batch, x0, x1, y0, y1, GROUND, roof, 0)
    for f in range(1, floors + 1):
        z = GROUND + f * STOREY
        ledge = (0.38 if style == 1 else 0.20) if distance < 450 else 0.13
        _box(batch, x0 - ledge, x1 + ledge, y0 - ledge, y1 + ledge, z - 0.23, z + 0.05, 3)
    for along_x, lo, hi, side, sign in ((True, x0, x1, y0, -1), (True, x0, x1, y1, 1),
                                       (False, y0, y1, x0, -1), (False, y0, y1, x1, 1)):
        _facade(batch, rng, along_x, lo, hi, side, sign, floors, residential, distance, style)
    for a, b in ((y0, y0 + 0.20), (y1 - 0.20, y1)):
        _box(batch, x0, x1, a, b, roof, roof + 0.85, 3)
    for a, b in ((x0, x0 + 0.20), (x1 - 0.20, x1)):
        _box(batch, a, b, y0 + 0.20, y1 - 0.20, roof, roof + 0.85, 3)
    plant_x = x + rng.uniform(-0.21, 0.05) * width
    _box(batch, plant_x - 2.1, plant_x + 2.1, y - 2.3, y + 2.3, roof, roof + 2.35, 3)
    _box(batch, plant_x - 1.0, plant_x + 1.0, y - 1.0, y + 1.0, roof + 2.35, roof + 2.62, 2)
    kind = "tower" if residential else "low block"
    return _mesh(G, f"outside {kind} {index:02}", batch, materials)


def _tree(batch, x, y, r, height, slot):
    _box(batch, x - 0.13, x + 0.13, y - 0.13, y + 0.13, GROUND, GROUND + height * 0.66, 5)
    for cx, cy, scale, dz in ((x, y, 1.0, 0.0), (x + r * 0.55, y - r * 0.3, 0.56, -0.52)):
        pts = [(cx + r * scale * k * cos(i * tau / 8), cy - r * scale * k * sin(i * tau / 8),
                GROUND + height * h + dz)
               for h, k in ((0.45, 0.54), (0.68, 1.0), (0.88, 0.66)) for i in range(8)]
        pts.append((cx, cy, GROUND + height + dz))
        faces = [(j + i, j + (i + 1) % 8, j + (i + 1) % 8 + 8, j + i + 8)
                 for j in (0, 8) for i in range(8)]
        faces.extend((16 + i, 16 + (i + 1) % 8, 24) for i in range(8))
        _surface(batch, pts, slot, faces)


def _street(G, rng, dx, dy, materials, buildings):
    x, y = CENTRE[0] + dx, CENTRE[1] + dy
    batch = _batch()
    z = GROUND
    _plane(batch, x - 50, x + 50, y - 50, y + 50, z + 0.02, 0)
    _plane(batch, x - 43, x + 43, y - 43, y + 43, z + 0.16, 1)
    _plane(batch, x - 39, x + 39, y - 39, y + 39, z + 0.18, 2)
    for a in range(-37, 42, 9):
        _plane(batch, x + a, x + a + 3.8, y + 46.3, y + 46.50, z + 0.03, 3)
        _plane(batch, x + 46.3, x + 46.50, y + a, y + a + 3.8, z + 0.03, 3)
    for i in range(7):
        _plane(batch, x + 43.1 + i * 0.93, x + 43.6 + i * 0.93, y + 37, y + 40.5, z + 0.032, 3)
    def clear(px, py, half_width, half_depth):
        return all(abs(px - CENTRE[0] - bx) >= half_width + w / 2 + 0.5
                   or abs(py - CENTRE[1] - by) >= half_depth + d / 2 + 0.5
                   for bx, by, w, d, _ in buildings)

    for ox, oy in ((0, 27), (0, -28), (19, 9), (-18, 6)):
        px, py = x + ox, y + oy
        if not clear(px, py, 18, 7):
            continue
        _plane(batch, px - 18, px + 18, py - 7, py + 7, z + 0.20, 0)
        for i in range(-15, 16, 3):
            _plane(batch, px + i, px + i + 0.10, py + 1.5, py + 6, z + 0.21, 3)
            if rng.random() < 0.50:
                _box(batch, px + i + 0.5, px + i + 2.3, py + 1.2, py + 5.7, z + 0.21, z + 1.24,
                     rng.choice((3, 5, 7)))
                _box(batch, px + i + 0.62, px + i + 2.18, py + 2.0, py + 4.7, z + 1.24, z + 1.55, 7)
        break
    for i in range(-34, 38, 11):
        for tx, ty in ((x + i, y + 39.7), (x - 39.7, y + i - 1.8)):
            if clear(tx, ty, 3, 3):
                _plane(batch, tx - 0.7, tx + 0.7, ty - 0.7, ty + 0.7, z + 0.19, 2)
                _tree(batch, tx + rng.uniform(-0.3, 0.3), ty, rng.uniform(1.7, 2.6),
                      rng.uniform(4.5, 7.4), rng.choice((4, 6)))
    return _mesh(G, f"outside streets {dx} {dy}", batch, materials)


def _opening_views(G):
    floor = G["WALLS"]["floor"]
    balcony = G["PLAN"]["balcony"]["poly"]
    balcony_edges = list(zip(balcony, balcony[1:] + balcony[:1]))
    for raw in G["PLAN"]["openings"]:
        if raw["kind"] not in ("window", "glazing"):
            continue
        opening = G["snap"](raw)
        x = (opening["x0"] + opening["x1"]) / 2
        y = (opening["y0"] + opening["y1"]) / 2
        along_x = opening["axis"] == "x"
        # The inboard side reaches more of the flat along the wall normal.
        def inward_score(sign):
            return sum(any(r["x0"] <= x + (0 if along_x else sign * step) <= r["x1"]
                           and r["y0"] <= y + (sign * step if along_x else 0) <= r["y1"]
                           for r in floor) for step in (0.6, 1.1, 1.8, 2.8))

        sign = -1 if inward_score(1) > inward_score(-1) else 1
        if raw["kind"] == "glazing":
            # For glazing, prefer the side that steps onto the balcony polygon.
            for side in (-1, 1):
                px = x + (0 if along_x else side * 0.6)
                py = y + (side * 0.6 if along_x else 0)
                crossings = sum((ay > py) != (by > py) and px < ax + (py - ay) * (bx - ax) / (by - ay)
                                for (ax, ay), (bx, by) in balcony_edges)
                if crossings % 2:
                    sign = side
                    break
        yield raw, x, y, (0, sign) if along_x else (sign, 0)


def _far_view(shot):
    def view():
        cam = shot()
        cam.data.clip_end = 1600
        return cam

    return view


def add(G):
    rng = Random(61)
    coll = G["bpy"].data.collections.new("outside")
    G["ROOT"].children.link(coll)
    G["OUTSIDE"] = coll
    cx, cy = CENTRE
    land = _land(G)
    # The four land tiles stop short of the footprint in plan as well as in z.
    for i, (x0, x1, y0, y1) in enumerate((
        (-REACH, -58, -REACH, REACH), (58, REACH, -REACH, REACH),
        (-58, 58, -REACH, -58), (-58, 58, 58, REACH),
    )):
        batch = _batch()
        _plane(batch, cx + x0, cx + x1, cy + y0, cy + y1, GROUND, 0)
        _mesh(G, f"outside land {i + 1}", batch, [land])

    # Darker than paint-chart values: the exposure is set for the room, and paler walls burn out to a white model.
    concrete = ((0.30, 0.275, 0.225), (0.30, 0.315, 0.30), (0.36, 0.32, 0.27))
    accents = ((0.24, 0.26, 0.28), (0.34, 0.20, 0.16), (0.23, 0.28, 0.23))
    palettes = {}
    streets = {}
    # Clusters open around the southwest sun line and follow 100 m street blocks.
    lots = {
        (-104, 4): [(-108, -29, 29, 17, 23), (-125, 33, 21, 18, 18), (-85, 31, 26, 15, 4)],
        (-104, -96): [(-86, -77, 32, 18, 23), (-123, -110, 18, 23, 27), (-127, -71, 22, 14, 4)],
        (-104, 104): [(-128, 91, 30, 17, 18), (-83, 120, 28, 16, 5)],
        (-4, 104): [(30, 91, 24, 20, 20), (-31, 120, 24, 16, 4), (22, 131, 22, 15, 5)],
        (96, 104): [(84, 84, 20, 22, 17), (121, 102, 30, 16, 27), (70, 124, 34, 18, 6)],
        (-204, -96): [(-187, -83, 36, 18, 26), (-220, -118, 21, 21, 29)],
        (-204, 4): [(-190, -36, 32, 17, 22), (-228, 15.5, 19, 21, 30)],
        (-204, 104): [(-216, 88, 34, 16, 28), (-186, 120, 20, 19, 24)],
        (-104, 204): [(-128, 188, 25, 19, 6), (-84, 224, 32, 15, 7)],
        (-4, 204): [(31, 172, 22, 19, 24), (-29, 224, 25, 22, 6)],
        (96, 204): [(77, 181, 30, 16, 24), (110, 224, 23, 24, 31)],
        (196, 104): [(177, 84, 29, 19, 22), (218, 118, 24, 20, 26)],
        (-304, 4): [(-315, -11, 34, 17, 26), (-287, 18, 22, 20, 30)],
        (-304, 104): [(-312, 82, 29, 17, 29), (-282, 120, 20, 21, 23)],
        (-204, 204): [(-190, 184, 32, 16, 23), (-226, 222, 20, 19, 27)],
        (-104, 304): [(-122, 288, 27, 19, 21), (-103, 322, 34, 16, 25)],
        (-4, 304): [(-19, 289, 20, 20, 7), (20, 327, 31, 18, 5)],
        (96, 304): [(87, 290, 31, 17, 23), (119, 325, 20, 21, 30)],
        (-404, -96): [(-384, -104, 32, 20, 24), (-428, -68, 26, 18, 27)],
        (-404, 104): [(-421, 93, 30, 18, 30), (-386, 124, 22, 19, 26)],
    }
    specs = []
    for (dx, dy), buildings in lots.items():
        tier = min(3, int(hypot(dx, dy) / 135))
        if tier not in streets:
            palette = ((0.039, 0.043, 0.047), (0.20, 0.18, 0.15), (0.067, 0.105, 0.041),
                       (0.26, 0.245, 0.215), (0.065, 0.13, 0.036), (0.20, 0.12, 0.075),
                       (0.093, 0.16, 0.060), (0.062, 0.083, 0.10))
            streets[tier] = [_material(G, f"street {tier}-{i}", rgb, 0.03 + tier * 0.10)
                             for i, rgb in enumerate(palette)]
        _street(G, rng, dx, dy, streets[tier], buildings)
        specs.extend(buildings)
    specs.extend((x, y, rng.uniform(20, 36), rng.uniform(15, 23), rng.randrange(17, 31))
                 for x, y in ((-490, -145), (-511, -85), (-545, 50), (-580, 129), (-581, 181),
                              (-699, 247), (-719, 282), (-905, 213), (-947, 251), (-770, 529),
                              (-565, 639), (-513, 672), (-424, 806), (-363, 858), (-268, 766),
                              (-275, 855), (-124, 702), (-166, 730), (21, 651), (108, 707),
                              (166, 810), (226, 854), (371, 775), (424, 812)))
    for i, b in enumerate(specs, 1):
        tier = min(6, int(hypot(*b[:2]) / 142))
        style = rng.randrange(3)
        key = tier, style
        if key not in palettes:
            colours = (concrete[style], (0.073, 0.10, 0.13), accents[style],
                       (0.32, 0.32, 0.30), (0.27, 0.28, 0.27), (0.13, 0.18, 0.21))
            palettes[key] = [_material(G, f"facade {tier}-{style}-{j}", rgb, 0.02 + tier * 0.10)
                             for j, rgb in enumerate(colours)]
        _building(G, rng, b, palettes[key], i, style)

    # The stock bedroom shot looks at the headboard. Give its window a separate view.
    for raw, x, y, (dx, dy) in _opening_views(G):
        if raw["name"] == "living_south":
            G["SHOT"]["outside_straight"] = _far_view(
                lambda x=x, y=y: G["interior"]((x + 0.16, y - 0.56), (x + 0.16, y + 10), 25, eye=1.48))
        if raw["name"] == "bedroom3":
            G["SHOT"]["outside_bedroom"] = _far_view(
                lambda x=x, y=y: G["interior"]((x - 0.30, y - 0.51), (x - 0.30, y + 10), 30, eye=1.47))


def check(G):
    problems = []
    coll = G.get("OUTSIDE")
    if coll is None or coll.name != "outside" or G["ROOT"].children.get("outside") != coll:
        return ["outside collection missing from ROOT"]
    obj_set = set(coll.objects)
    faces = sum(len(obj.data.polygons) for obj in obj_set)
    if faces >= 150000:
        problems.append(f"outside mesh budget exceeded: {faces} faces")
    flat = [(G["P"](r["x0"], r["y1"]), G["P"](r["x1"], r["y0"])) for r in G["WALLS"]["floor"]]
    nearest = float("inf")
    for obj in sorted(obj_set, key=lambda item: item.name):
        if obj.visible_shadow:
            problems.append(f"{obj.name} casts shadows")
        bounds = [obj.matrix_world @ G["Vector"](p) for p in obj.bound_box]
        x0, x1 = min(p.x for p in bounds), max(p.x for p in bounds)
        y0, y1 = min(p.y for p in bounds), max(p.y for p in bounds)
        distance = min(hypot(max(a.x - x1, x0 - b.x, 0), max(a.y - y1, y0 - b.y, 0)) for a, b in flat)
        nearest = min(nearest, distance)
        if distance < 45:
            problems.append(f"{obj.name} is {distance:.2f} m from the footprint")
        if abs(min(p.z for p in bounds) - GROUND) > 0.25:
            problems.append(f"{obj.name} does not meet the ground datum")

    deps = G["bpy"].context.evaluated_depsgraph_get()
    scene, vector = G["scene"], G["Vector"]
    views = {}
    for raw, x, y, (dx, dy) in _opening_views(G):
        anchor = G["P"](x, y)
        origin = vector((anchor.x, anchor.y, 1.4))
        hits = total = 0
        for az in range(-28, 29, 7):
            c, s = cos(radians(az)), sin(radians(az))
            for down in (0, 1, 2, 4, 6, 8, 10, 12):
                ray = vector((dx * c + dy * s, dx * s - dy * c, -tan(radians(down)))).normalized()
                # Start on the opening's ray, past its own glass and rail.
                hit, point, _, _, obj, _ = scene.ray_cast(deps, origin + ray * 40, ray, distance=1460)
                hits += bool(hit and obj in obj_set and
                             (not obj.name.startswith("outside land") or
                              hypot(point.x - anchor.x, point.y - anchor.y) <= REACH))
                total += 1
        share = hits / total
        views[raw["name"]] = {"hits": hits, "rays": total, "share": round(share, 4), "plan_normal": (dx, dy)}
        if (raw["kind"] == "glazing" and not 0.60 <= share <= 0.90) or share < 0.60:
            problems.append(f"{raw['name']} exterior coverage: {hits}/{total} ({share:.1%})")
    G["OUTSIDE_METRICS"] = {"views": views, "faces": faces, "nearest_m": round(nearest, 2)}
    return problems
