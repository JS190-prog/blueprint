"""A camera-visible new-town district, 38 m below the apartment floor."""

from math import cos, exp, hypot, radians, sin, sqrt, tan, tau
from random import Random


GROUND = -38.0
STOREY = 2.9
REACH = 1500
CENTRE = (12.0, 18.0)
HAZE = (0.28, 0.34, 0.42)
SUN_AZ, SUN_EL = radians(238), radians(19)
TREE_SIZES = ((3.6, 10.8), (2.65, 12.0), (1.65, 12.1), (3.3, 10.4), (2.45, 7.25))


def _material(G, name, colour, haze=0.0, foliage=False, grass=False, canopy=False):
    mat = G["principled"]("outside " + name, colour, rough=0.86)
    # No gloss: the camera looks toward a low sun, and a grazing highlight turns the whole ground white.
    mat.node_tree.nodes["Principled BSDF"].inputs["Specular IOR Level"].default_value = 0.0
    if foliage or canopy:
        nodes, links = mat.node_tree.nodes, mat.node_tree.links
        coords = nodes.new("ShaderNodeTexCoord")
        noise = nodes.new("ShaderNodeTexNoise")
        noise.inputs["Scale"].default_value = 7 if canopy else 1.6
        noise.inputs["Detail"].default_value = 1 if canopy else 2
        links.new(coords.outputs["Object"], noise.inputs["Vector"])
        greens = nodes.new("ShaderNodeMixRGB")
        greens.inputs[1].default_value = (*(c * 0.28 for c in colour), 1)
        greens.inputs[2].default_value = (*(c * 1.55 for c in colour), 1)
        links.new(noise.outputs["Fac"], greens.inputs[0])
        tint = nodes.new("ShaderNodeMixRGB")
        tint.inputs[1].default_value = (0.72, 0.90, 0.89, 1)
        tint.inputs[2].default_value = (1.15, 1.01, 0.70, 1)
        links.new(nodes.new("ShaderNodeObjectInfo").outputs["Random"], tint.inputs[0])
        leaf = nodes.new("ShaderNodeMixRGB")
        leaf.blend_type = "MULTIPLY"
        leaf.inputs[0].default_value = 1
        links.new(greens.outputs[0], leaf.inputs[1])
        links.new(tint.outputs[0], leaf.inputs[2])
        bsdf = nodes["Principled BSDF"]
        if canopy:
            depth = nodes.new("ShaderNodeAttribute")
            depth.attribute_name = "canopy light"
            relative = nodes.new("ShaderNodeVectorMath")
            relative.operation = "SUBTRACT"
            links.new(nodes.new("ShaderNodeNewGeometry").outputs["Position"], relative.inputs[0])
            links.new(nodes.new("ShaderNodeObjectInfo").outputs["Location"], relative.inputs[1])
            sun = nodes.new("ShaderNodeVectorMath")
            sun.operation = "DOT_PRODUCT"
            sun.inputs[1].default_value = (cos(SUN_AZ) * 0.085, sin(SUN_AZ) * 0.085, 0)
            links.new(relative.outputs["Vector"], sun.inputs[0])
            light = nodes.new("ShaderNodeMath")
            light.operation = "ADD"
            light.use_clamp = True
            links.new(depth.outputs["Fac"], light.inputs[0])
            links.new(sun.outputs["Value"], light.inputs[1])
            shaded = nodes.new("ShaderNodeVectorMath")
            shaded.operation = "SCALE"
            links.new(leaf.outputs[0], shaded.inputs[0])
            links.new(light.outputs[0], shaded.inputs["Scale"])
            links.new(shaded.outputs["Vector"], bsdf.inputs["Base Color"])
        else:
            links.new(leaf.outputs[0], bsdf.inputs["Base Color"])
            bump = nodes.new("ShaderNodeBump")
            bump.inputs["Strength"].default_value = 0.55
            bump.inputs["Distance"].default_value = 0.22
            links.new(noise.outputs["Fac"], bump.inputs["Height"])
            links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
    if grass:
        nodes, links = mat.node_tree.nodes, mat.node_tree.links
        position = nodes.new("ShaderNodeNewGeometry").outputs["Position"]
        green = nodes.new("ShaderNodeMixRGB")
        green.inputs[1].default_value = (*(c * 0.42 for c in colour), 1)
        green.inputs[2].default_value = (colour[0] * 1.55, colour[1] * 1.28, colour[2] * 0.92, 1)
        for scale, socket in ((0.12, green.inputs[0]), (2.1, None)):
            noise = nodes.new("ShaderNodeTexNoise")
            noise.inputs["Scale"].default_value = scale
            noise.inputs["Detail"].default_value = 1
            links.new(position, noise.inputs["Vector"])
            if socket is not None:
                links.new(noise.outputs["Fac"], socket)
        grain = nodes.new("ShaderNodeMixRGB")
        grain.blend_type = "MULTIPLY"
        grain.inputs[0].default_value = 0.55
        links.new(green.outputs[0], grain.inputs[1])
        links.new(noise.outputs["Fac"], grain.inputs[2])
        links.new(grain.outputs[0], nodes["Principled BSDF"].inputs["Base Color"])
    if haze:
        _haze(G, mat)
    return mat


def _haze(G, mat):
    """Air between the flat and the surface: the further off, the more of the horizon's colour."""
    if True:
        nodes, links = mat.node_tree.nodes, mat.node_tree.links
        air = nodes.new("ShaderNodeEmission")
        air.inputs["Color"].default_value = (*HAZE, 1)
        mix = nodes.new("ShaderNodeMixShader")
        position = nodes.new("ShaderNodeNewGeometry")
        distance = nodes.new("ShaderNodeVectorMath")
        distance.operation = "DISTANCE"
        p = G["P"](*CENTRE)
        distance.inputs[1].default_value = (p.x, p.y, 0)
        links.new(position.outputs["Position"], distance.inputs[0])
        density = nodes.new("ShaderNodeMath")
        density.operation = "MULTIPLY"
        density.inputs[1].default_value = -0.0011
        links.new(distance.outputs["Value"], density.inputs[0])
        transmission = nodes.new("ShaderNodeMath")
        transmission.operation = "EXPONENT"
        links.new(density.outputs[0], transmission.inputs[0])
        extinction = nodes.new("ShaderNodeMath")
        extinction.operation = "SUBTRACT"
        extinction.inputs[0].default_value = 1
        links.new(transmission.outputs[0], extinction.inputs[1])
        links.new(extinction.outputs[0], mix.inputs[0])
        links.new(nodes["Principled BSDF"].outputs[0], mix.inputs[1])
        links.new(air.outputs[0], mix.inputs[2])
        links.new(mix.outputs[0], nodes["Material Output"].inputs["Surface"])
    return mix


# Photo-scanned trees (fetch_assets.py TREES) stand in for the modelled ones near the flat, by species.
SCANNED = ("jacaranda_tree", "jacaranda_tree", "island_tree_02", "pine_sapling_small", "fir_sapling")
_scans = {}


def _scanned(G, species):
    """The scanned tree for a species, stood on its trunk and sized to it; None when the asset is not on disk."""
    name = SCANNED[species]
    if name not in _scans:
        _scans[name] = _scan_mesh(G, name)
    mesh = _scans[name]
    if mesh is None:
        return None
    key = (name, species)
    if key not in _scans:
        bpy = G["bpy"]
        radius, height = TREE_SIZES[species]
        w, h = mesh["blueprint_size"]
        # one scale for both: a spreading tree fitted to the height alone would stand in the road
        k = sqrt((height / h) * (2 * radius / w)) * (1.18 if species < 2 else 1.0)
        obj = bpy.data.objects.new(f"outside tree scan {species}", mesh)
        obj["blueprint_fit"] = k
        _scans[key] = obj
    return _scans[key]


def _scan_mesh(G, name):
    bpy, Vector, Matrix = G["bpy"], G["Vector"], G["Matrix"]
    path = G["ASSETS"].get(name)
    if not isinstance(path, str) or not G["os"].path.exists(path):
        return None
    before = set(bpy.data.objects)
    bpy.ops.import_scene.gltf(filepath=path)
    new = [o for o in bpy.data.objects if o not in before]
    bpy.context.view_layer.update()
    # saplings come several to a file: the tallest one
    obj = max((o for o in new if o.type == "MESH"), key=lambda o: o.dimensions.z)
    mesh = obj.data
    mesh.transform(obj.matrix_world)
    for o in new:
        bpy.data.objects.remove(o)
    n = len(mesh.vertices)
    co = [0.0] * (3 * n)
    mesh.vertices.foreach_get("co", co)
    xs, ys, zs = co[0::3], co[1::3], co[2::3]
    z0, z1 = min(zs), max(zs)
    foot = [i for i in range(n) if zs[i] < z0 + 0.03 * (z1 - z0)]
    cx, cy = sum(xs[i] for i in foot) / len(foot), sum(ys[i] for i in foot) / len(foot)
    mesh.transform(Matrix.Translation((-cx, -cy, -z0)))
    mesh["blueprint_size"] = (max(max(xs) - min(xs), max(ys) - min(ys)), z1 - z0)
    for mat in mesh.materials:
        nodes, links = mat.node_tree.nodes, mat.node_tree.links
        bsdf = nodes["Principled BSDF"]
        bsdf.inputs["Specular IOR Level"].default_value = 0.0
        colour = bsdf.inputs["Base Color"]
        if colour.is_linked:  # scanned greens are pale for a room's exposure
            source = colour.links[0].from_socket
            dim = nodes.new("ShaderNodeMixRGB")
            dim.blend_type = "MULTIPLY"
            dim.inputs[0].default_value = 1
            dim.inputs[2].default_value = (0.50, 0.56, 0.46, 1)
            tint = nodes.new("ShaderNodeMixRGB")  # no two trees the same green
            tint.inputs[1].default_value = (0.78, 0.92, 0.86, 1)
            tint.inputs[2].default_value = (1.12, 1.02, 0.74, 1)
            links.new(nodes.new("ShaderNodeObjectInfo").outputs["Random"], tint.inputs[0])
            vary = nodes.new("ShaderNodeMixRGB")
            vary.blend_type = "MULTIPLY"
            vary.inputs[0].default_value = 1
            links.new(source, dim.inputs[1])
            links.new(dim.outputs[0], vary.inputs[1])
            links.new(tint.outputs[0], vary.inputs[2])
            links.new(vary.outputs[0], colour)
        alpha = bsdf.inputs["Alpha"]
        cut = alpha.links[0].from_socket if alpha.is_linked else None
        if cut is not None:
            links.remove(alpha.links[0])
        mix = _haze(G, mat)
        if cut is not None:  # leaf cards: the haze must not fill in what the leaf's alpha cuts away
            clear = nodes.new("ShaderNodeMixShader")
            links.new(cut, clear.inputs[0])
            links.new(nodes.new("ShaderNodeBsdfTransparent").outputs[0], clear.inputs[1])
            links.new(mix.outputs[0], clear.inputs[2])
            links.new(clear.outputs[0], nodes["Material Output"].inputs["Surface"])
    return mesh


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


def _patch(batch, x, y, z, length, width, dx, dy, slot=0):
    _quad(batch, [(x + dx * u * length - dy * v * width, y + dy * u * length + dx * v * width, z)
                  for u, v in ((-1, -1), (-1, 1), (1, 1), (1, -1))], slot)


def _tree_contact(batch, x, y, z, size, height_scale, species=None):
    radius, height = TREE_SIZES[species] if species is not None else (2.8, 9.0)
    dx, dy = -cos(SUN_AZ), sin(SUN_AZ)
    offset = 0.085 * height * height_scale / tan(SUN_EL)
    _patch(batch, x + dx * offset, y + dy * offset, z, radius * size + offset * 1.25,
           (radius * 0.98 + 0.42) * size, dx, dy)


def _contact_material(G):
    mat = _material(G, "canopy contact", (0.015, 0.019, 0.013), 0.03)
    nodes, links = mat.node_tree.nodes, mat.node_tree.links
    distance = nodes.new("ShaderNodeVectorMath")
    distance.operation = "DISTANCE"
    distance.inputs[1].default_value = (0, 0, 0)
    links.new(nodes.new("ShaderNodeTexCoord").outputs["UV"], distance.inputs[0])
    feather = nodes.new("ShaderNodeMapRange")
    feather.interpolation_type = "SMOOTHSTEP"
    feather.inputs["From Min"].default_value = 0.12
    feather.inputs["To Min"].default_value = 0.78
    feather.inputs["To Max"].default_value = 0
    links.new(distance.outputs["Value"], feather.inputs["Value"])
    layer = nodes.new("ShaderNodeMixShader")
    links.new(feather.outputs[0], layer.inputs[0])
    links.new(nodes.new("ShaderNodeBsdfTransparent").outputs[0], layer.inputs[1])
    links.new(nodes["Mix Shader"].outputs[0], layer.inputs[2])
    links.new(layer.outputs[0], nodes["Material Output"].inputs["Surface"])
    return mat


def _contacts(G, name, batch, material):
    if batch[1]:
        obj = _mesh(G, name, batch, [material])
        uv = obj.data.uv_layers.new()
        uv.uv.foreach_set("vector", (-1, -1, -1, 1, 1, 1, 1, -1) * len(batch[1]))


def _box(batch, x0, x1, y0, y1, z0, z1, slot):
    points = [(x, y, z) for z in (z0, z1)
              for x, y in ((x0, y0), (x0, y1), (x1, y1), (x1, y0))]
    _surface(batch, points, slot, ((3, 2, 1, 0), (4, 5, 6, 7), (0, 1, 5, 4),
                                   (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)))


def _mesh(G, name, batch, materials, origin=None):
    bpy = G["bpy"]
    points, faces, slots = batch
    vertices = []
    anchor = G["P"](*origin) if origin is not None else (0, 0)
    for x, y, z in points:
        p = G["P"](x, y)
        vertices.append((p.x - anchor[0], p.y - anchor[1], z - (GROUND if origin is not None else 0)))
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


def _facade(batch, rng, along_x, lo, hi, edge, sign, floors, residential, distance, style, detailed):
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

    def solid(a, b, bottom, top, back, front, slot):
        d0, d1 = sorted((edge + sign * back, edge + sign * front))
        if along_x:
            _box(batch, a, b, d0, d1, bottom, top, slot)
        else:
            _box(batch, d0, d1, a, b, bottom, top, slot)

    gable = residential and not along_x
    balcony_side = residential and along_x and distance < 250
    core = max(0, min(bays - 1, bays // 2 + style - 1))
    for i in range(bays):
        a = lo + i * pitch
        b = a + pitch
        if gable and i in (0, bays - 1):
            panel(a + 0.20, b - 0.18, GROUND + 0.25, GROUND + floors * STOREY - 0.45, 0.012, 2)
        elif residential and i == core:
            panel(a + 0.14, b - 0.14, GROUND + 0.25, GROUND + floors * STOREY - 0.45, 0.012, 2)
        for f in range(1 if residential else 0, floors):
            z = GROUND + f * STOREY
            if gable and i != core and (f + i) % 3 == 0:
                continue
            service = residential and i == core
            balcony = balcony_side and not service and i % 4 != 0
            inset = pitch * (0.31 if service or gable else 0.12 if balcony else 0.17)
            lo_pane, hi_pane = a + inset, b - inset
            sill = z + (0.61 if balcony else 1.10 if service or gable else 0.85)
            head = z + (2.28 if service else 2.50)
            if service:
                sill += 0.30 * (f % 2)
            pane = rng.choices((1, 6, 7, 8, 9, 10), (32, 20, 24, 8, 10, 6))[0]
            if distance >= 250:
                panel(lo_pane, hi_pane, sill, head, 0.055, pane)
                continue
            mid = lo_pane + (hi_pane - lo_pane) * (0.44 if (f + i) % 3 else 0.58)
            panel(lo_pane - 0.035, hi_pane + 0.035, sill - 0.035, head + 0.035, 0.041, 5)
            panel(lo_pane, mid - 0.022, sill, head, 0.055, rng.choice((1, 6, 7, pane)))
            panel(mid + 0.022, hi_pane, sill, head, 0.055, pane if pane < 8 else 1)
            if pane == 8:
                end = mid + (hi_pane - mid) * rng.uniform(0.42, 0.86)
                panel(mid + 0.022, end, sill, head, 0.061, 8)
                panel(end - 0.09, end, sill, head, 0.063, 9)
            elif pane in (9, 10):
                drop = head - (head - sill) * rng.uniform(0.29, 0.78)
                panel(mid + 0.022, hi_pane, drop, head, 0.061, pane)
                if detailed:
                    panel(mid + 0.022, hi_pane, drop, drop + 0.034, 0.065, 5)
            if balcony:
                projection = 1.02 if detailed else 0.72
                l, r = a + 0.11, b - 0.11
                if detailed:
                    solid(l, r, z + 0.12, z + 0.32, 0.02, projection, 3)
                    solid(l, r, z + 1.24, z + 1.30, projection - 0.075, projection, 5)
                    for t in (l + 0.03, mid, r - 0.08):
                        solid(t, t + 0.05, z + 0.32, z + 1.26, projection - 0.075, projection, 5)
                    for t in (l, r - 0.06):
                        solid(t, t + 0.06, z + 1.24, z + 1.30, 0.04, projection, 5)
                else:
                    panel(l, r, z + 0.12, z + 0.32, projection, 3)
                    panel(l, r, z + 1.24, z + 1.29, projection, 5)
                panel(l + 0.07, r - 0.07, z + 0.42, z + 1.02, projection - 0.02, 2 if style == 1 else 7)
    if gable:
        panel(lo + 0.8, lo + min(4.4, span * 0.30), GROUND + (floors - 4) * STOREY,
              GROUND + (floors - 2) * STOREY, 0.035, 2)


def _building(G, rng, spec, materials, index, style, detailed):
    dx, dy, width, depth, floors = spec
    x, y = CENTRE[0] + dx, CENTRE[1] + dy
    x0, x1, y0, y1 = x - width / 2, x + width / 2, y - depth / 2, y + depth / 2
    roof = GROUND + floors * STOREY
    residential = floors >= 15
    distance = hypot(dx, dy)
    batch = _batch()
    _box(batch, x0, x1, y0, y1, GROUND, roof, 0)
    _box(batch, x0 - 0.12, x1 + 0.12, y0 - 0.12, y1 + 0.12, GROUND, GROUND + 2.85, 2)
    for px in range(1, max(2, int(width)), 4):
        _box(batch, x0 + px, min(x0 + px + 2.6, x1), y1 + 0.13, y1 + 0.16,
             GROUND + 0.35, GROUND + 2.45, 1)
    for f in range(1, floors + 1):
        z = GROUND + f * STOREY
        ledge = (0.38 if style == 1 else 0.20) if distance < 450 else 0.13
        _box(batch, x0 - ledge, x1 + ledge, y0 - ledge, y1 + ledge, z - 0.23, z + 0.05, 3)
    for along_x, lo, hi, side, sign in ((True, x0, x1, y0, -1), (True, x0, x1, y1, 1),
                                       (False, y0, y1, x0, -1), (False, y0, y1, x1, 1)):
        _facade(batch, rng, along_x, lo, hi, side, sign, floors, residential, distance, style, detailed)
    for a, b in ((y0, y0 + 0.20), (y1 - 0.20, y1)):
        _box(batch, x0, x1, a, b, roof, roof + 0.85, 3)
    for a, b in ((x0, x0 + 0.20), (x1 - 0.20, x1)):
        _box(batch, a, b, y0 + 0.20, y1 - 0.20, roof, roof + 0.85, 3)
    plant_x = x + rng.uniform(-0.21, 0.05) * width
    _box(batch, plant_x - 2.1, plant_x + 2.1, y - 2.3, y + 2.3, roof, roof + 2.35, 3)
    _box(batch, plant_x - 1.0, plant_x + 1.0, y - 1.0, y + 1.0, roof + 2.35, roof + 2.62, 2)
    _box(batch, x + width * 0.22, x + width * 0.22 + 2.4, y - 1.6, y + 1.6,
         roof + 0.2, roof + 2.1, 4)
    _box(batch, x - 0.06, x + 0.06, y + 2.0, y + 2.12, roof, roof + 5.2, 2)
    _box(batch, x - 1.0, x + 1.0, y + 1.98, y + 2.14, roof + 4.25, roof + 4.32, 2)
    if not residential:
        _plane(batch, x0 + 1.0, x1 - 1.0, y0 + 1.0, y1 - 1.0, roof + 0.06, 11)
        for j in (-1, 1):
            _box(batch, x0 + 1.2, x1 - 1.2, y + j * depth * 0.32, y + j * depth * 0.32 + 0.7,
                 roof + 0.06, roof + 0.45, 11)
    kind = "tower" if residential else "low block"
    return _mesh(G, f"outside {kind} {index:02}", batch, materials)


def _limb(batch, start, end, base, tip):
    dx, dy, dz = (b - a for a, b in zip(start, end))
    length = sqrt(dx * dx + dy * dy + dz * dz)
    across = hypot(dx, dz)
    u = (dz / across, 0, -dx / across)
    v = (-dx * dy / (length * across), across / length, -dy * dz / (length * across))
    points = [tuple(p + radius * (a * cos(i * tau / 6) - b * sin(i * tau / 6))
                    for p, a, b in zip(centre, u, v))
              for centre, radius in ((start, base), (end, tip)) for i in range(6)]
    faces = [(i, (i + 1) % 6, (i + 1) % 6 + 6, i + 6) for i in range(6)]
    _surface(batch, points, 5, faces + [(6, 7, 8, 9, 10, 11)])


def _lobe(batch, rng, x, y, z, rx, ry, rz, slot, sides, rings):
    phase = rng.uniform(0, tau)
    pts = []
    for j in range(1, rings + 1):
        latitude = (j / (rings + 1) - 0.5) * tau / 2
        for i in range(sides):
            t = phase + i * tau / sides + 0.18 * (j % 2)
            k = 1 + 0.13 * sin(3 * t + j) + 0.09 * sin(5 * t - j * 0.8) + rng.uniform(-0.10, 0.10)
            pts.append((x + rx * k * cos(latitude) * cos(t), y - ry * k * cos(latitude) * sin(t),
                        z + rz * k * sin(latitude)))
    bottom, top = len(pts), len(pts) + 1
    pts.extend(((x - rx * 0.13, y, z - rz), (x + rx * 0.11, y - ry * 0.13, z + rz)))
    faces = [(j + i, j + (i + 1) % sides, j + (i + 1) % sides + sides, j + i + sides)
             for j in range(0, sides * (rings - 1), sides) for i in range(sides)]
    rim = sides * (rings - 1)
    faces.extend((bottom, (i + 1) % sides, i) for i in range(sides))
    faces.extend((rim + i, rim + (i + 1) % sides, top) for i in range(sides))
    _surface(batch, pts, slot, faces)


def _distant_tree(batch, x, y, species):
    rng = Random(171 + species)
    radius, height, slot, lobes, low = (
        (3.7, 10.0, 6, 6, 0.55), (3.1, 11.2, 4, 6, 0.52),
        (2.13, 11.7, 6, 5, 0.55), (3.25, 8.65, 14, 6, 0.67),
        (2.8, 9.0, 14, 16, 0.60),
    )[species]
    fork = (x + 0.13, y - 0.09, GROUND + height * 0.39)
    _limb(batch, (x, y, GROUND), fork, 0.25 if species != 2 else 0.19, 0.15)
    _limb(batch, fork, (x - 0.19, y + 0.18, GROUND + height * 0.80), 0.16, 0.055)
    sides, rings = (6, 2) if species == 4 else (10, 4)
    core = 0.42 if species == 4 else 0.62
    _lobe(batch, rng, x - 0.18, y + 0.15, GROUND + height * 0.77,
          radius * core, radius * (core - 0.04), height * (0.16 if species == 3 else 0.23), slot, sides, rings)
    for j in range(lobes - 1):
        t = j * tau / (lobes - 1) + rng.uniform(-0.25, 0.25)
        offset = rng.uniform(0.39, 0.60) * radius
        cx, cy = x + offset * cos(t), y + offset * sin(t)
        h = GROUND + height * (low + rng.uniform(0, 0.19))
        r = radius * rng.uniform(0.43, 0.61)
        if species == 4:
            offset = rng.uniform(0.19, 0.74)
            cx, cy = x + radius * offset * cos(t), y + radius * offset * sin(t)
            h = GROUND + height * (0.88 - 0.37 * offset + rng.uniform(-0.09, 0.06))
            r = radius * rng.uniform(0.24, 0.40)
        _lobe(batch, rng, cx, cy, h, r, r * rng.uniform(0.75, 1.04),
              height * rng.uniform(0.095, 0.145) * (1.55 if species == 2 else 1), slot, sides, rings)
        if j in (0, 2, 4):
            _limb(batch, fork, (cx, cy, h), 0.13, 0.045)


def _tree(batch, x, y, species, near):
    rng = Random(179 + species)
    radius, height = TREE_SIZES[species]
    clouds = (
        ((0, 0, 8.1, 2.1, 1.9, 1.95, 40), (1.9, 0.9, 7.1, 1.75, 1.4, 1.5, 29),
         (-1.7, -1.0, 7.4, 1.75, 1.4, 1.7, 29), (0.9, -1.7, 6.5, 1.6, 1.4, 1.2, 24),
         (-1.1, 1.6, 6.9, 1.55, 1.45, 1.3, 25)),
        ((0.1, 0, 9.9, 1.4, 1.38, 1.85, 38), (0.84, -0.65, 7.8, 1.55, 1.22, 1.95, 33),
         (-0.95, -0.25, 6.95, 1.42, 1.25, 1.7, 27), (0.12, 1.1, 7.05, 1.45, 1.4, 1.65, 26)),
        ((0.05, 0.12, 9.8, 0.98, 0.88, 2.1, 33), (-0.21, 0.1, 7.6, 1.09, 1.3, 2.05, 39),
         (0.25, -0.2, 5.6, 1.28, 1.33, 1.6, 36)),
        ((0.34, -0.35, 9.37, 1.47, 1.07, 1.06, 29), (-0.61, 0.18, 8.02, 2.38, 1.47, 1.17, 39),
         (0.79, -0.42, 6.77, 2.23, 1.63, 1.09, 36), (-1.22, 0.62, 5.59, 1.81, 1.27, 0.92, 26)),
        ((0.1, 0.12, 5.52, 1.63, 1.57, 1.38, 37), (-1.2, 0.45, 4.72, 1.18, 1.48, 1.1, 27),
         (1.11, -0.45, 4.55, 1.45, 1.17, 1.04, 27)),
    )[species]
    base = (x, y, GROUND)
    fork = (x + 0.15, y - 0.15, GROUND + height * 0.36)
    _limb(batch, base, fork, 0.25 if species in (0, 3) else 0.18, 0.14)
    _limb(batch, fork, (x - 0.12, y + 0.18, GROUND + height * 0.86), 0.14, 0.035)
    for ox, oy, z, rx, ry, rz, _ in clouds:
        end = (x + ox, y + oy, GROUND + z)
        elbow = (x + 0.48 * ox, y + 0.44 * oy, GROUND + z - (1.55 if species == 3 else 1.0))
        _limb(batch, fork, elbow, 0.115, 0.06)
        _limb(batch, elbow, end, 0.06, 0.024)

    light = [0.0] * len(batch[0])
    if species == 3:
        clouds += ((-0.36, 0.14, 8.73, 1.14, 0.88, 0.75, 12), (0.24, 0.66, 7.42, 1.40, 0.93, 0.77, 16),
                   (-0.58, -0.45, 6.15, 1.13, 1.01, 0.71, 14))
    for ox, oy, z, rx, ry, rz, count in clouds:
        count = count if near else round(count * 0.78)
        phase = rng.uniform(0, tau)
        if species == 3:
            yaw = rng.uniform(0, tau)
            c, s = cos(yaw), sin(yaw)
        for i in range(count):
            u = 1 - 2 * (i + rng.random()) / count
            t = phase + i * 2.399963 + rng.uniform(-0.32, 0.32)
            r = rng.uniform(0.54, 0.99) * (0.92 + 0.1 * sin(3 * t + u * 4))
            span = sqrt(1 - u * u) * r
            px, py, pz = ox + rx * span * cos(t), oy + ry * span * sin(t), z + rz * u * r
            if species == 3:
                dx, dy = px - ox, py - oy
                px, py = ox + dx * c - dy * s, oy + dx * s + dy * c
                pz -= 0.52 * span * span
            a = rng.uniform(0.31, 0.49) * (1 if near else 1.08)
            spin = rng.uniform(0, tau)
            points = [(x + px + a * cos(s) * rng.uniform(0.76, 1.16),
                       y + py - a * sin(s) * rng.uniform(0.76, 1.16), GROUND + pz + a * rng.uniform(-0.46, 0.46))
                      for j in range(5) for s in (spin + j * tau / 5,)]
            points.extend((x + px + a * rng.uniform(-0.48, 0.48), y + py + a * rng.uniform(-0.48, 0.48),
                            GROUND + pz + sign * a * rng.uniform(0.52, 0.96))
                          for sign in (-1, 1))
            _surface(batch, points, 22 + species,
                     [(i, (i + 1) % 5, 6) for i in range(5)] + [(5, (i + 1) % 5, i) for i in range(5)])
            edge = min(1, hypot(px, py) / radius)
            depth = 0.11 + 0.24 * edge + 0.14 * r + 0.54 * (pz / height) ** 2 + rng.uniform(-0.08, 0.10)
            light.extend([depth] * len(points))
    return light


# Cars from Kenney's Car Kit (CC0, fetch_assets.py): a real silhouette, bonnet, mirrors, wheels in their arches. The kit
# is toy-proportioned and pastel, so each is stretched to a real car's size and repainted. (model, length, width, height)
KIT_CARS = (("sedan", 4.55, 1.98, 1.45), ("hatchback-sports", 4.05, 1.94, 1.47), ("suv", 4.70, 2.06, 1.74),
            ("suv-luxury", 4.85, 2.08, 1.70), ("van", 4.95, 2.08, 1.90), ("sedan-sports", 4.45, 1.96, 1.38))
# what a Korean car park looks like from a tower: white, silver and grey, some black, the odd colour
KIT_PAINT = ((0.24, 0.24, 0.235), (0.24, 0.24, 0.235), (0.23, 0.235, 0.24), (0.13, 0.135, 0.14), (0.125, 0.13, 0.14),
             (0.07, 0.072, 0.075), (0.065, 0.068, 0.07), (0.012, 0.012, 0.013), (0.014, 0.014, 0.015),
             (0.012, 0.022, 0.055), (0.075, 0.011, 0.011), (0.13, 0.115, 0.09))  # dark: the room's exposure is high
_kit = {}


# Better than the kit when the person has it: a licensed car pack retouched by tools/carkit.py into cars.blend (paint by
# object colour, blank plates). Kept outside the repository; a CC BY pack's credit goes in the film's description.
PACK_CARS = ("sedan", "hatch", "suv", "minivan", "compact", "sedan")


def _pack_car(G, kind):
    """The pack's car for a kind, nose along +y, matte and hazed like the rest of the town; None without cars.blend."""
    if "pack" not in _kit:
        bpy, os = G["bpy"], G["os"]
        path = os.environ.get("BLUEPRINT_CARS", os.path.join(os.path.expanduser("~"), ".blueprint", "cars", "cars.blend"))
        _kit["pack"] = {}
        if os.path.exists(path):
            with bpy.data.libraries.load(path) as (src, dst):
                dst.meshes = [m for m in src.meshes if m.startswith("car_") and not m.endswith("_lit")]
            for mesh in dst.meshes:
                _kit["pack"][mesh.name[4:]] = mesh
                mesh.transform(G["Matrix"].Rotation(tau / 4, 4, "Z"))
                mesh.name = "outside car " + mesh.name[4:]
                for mat in mesh.materials:
                    if mat.node_tree.nodes.get("air") is not None:
                        continue  # shared between kinds: already done
                    bsdf = mat.node_tree.nodes["Principled BSDF"]
                    bsdf.inputs["Specular IOR Level"].default_value = 0.0
                    bsdf.inputs["Coat Weight"].default_value = 0.0
                    if mat.name.startswith("Glass"):  # from a tower a car's glass is dark, never a view of its seats
                        bsdf.inputs["Base Color"].default_value = (0.012, 0.016, 0.022, 1)
                        bsdf.inputs["Transmission Weight"].default_value = 0.0
                        bsdf.inputs["Alpha"].default_value = 1.0
                    _haze(G, mat).name = "air"
    return _kit["pack"].get(PACK_CARS[kind % len(PACK_CARS)])


def _kit_car(G, kind):
    """The car for a kind as one mesh at real size, front along +y, standing on z=0: the licensed pack when it is on
    disk, else the kit car; None without either."""
    pack = _pack_car(G, kind)
    if pack is not None:
        return pack
    model, length, width, height = KIT_CARS[kind % len(KIT_CARS)]
    if model in _kit:
        return _kit[model]
    bpy, Matrix, Vector, os = G["bpy"], G["Matrix"], G["Vector"], G["os"]
    root = G["ASSETS"].get("kenney_car_kit")
    path = os.path.join(root, model + ".glb") if isinstance(root, str) else ""
    if not os.path.exists(path):
        _kit[model] = None
        return None
    import bmesh
    before = set(bpy.data.objects)
    bpy.ops.import_scene.gltf(filepath=path)
    new = [o for o in bpy.data.objects if o not in before]
    bpy.context.view_layer.update()
    parts = [o for o in new if o.type == "MESH"]
    corners = [o.matrix_world @ Vector(c) for o in parts for c in o.bound_box]
    lo = Vector([min(c[i] for c in corners) for i in range(3)])
    hi = Vector([max(c[i] for c in corners) for i in range(3)])
    sx, sy, sz = width / (hi.x - lo.x), length / (hi.y - lo.y), height / (hi.z - lo.z)
    fit = Matrix.Diagonal((sx, sy, sz, 1)) @ Matrix.Translation((-(lo.x + hi.x) / 2, -(lo.y + hi.y) / 2, -lo.z))
    bm = bmesh.new()
    for o in parts:
        piece = o.data.copy()
        piece.transform(o.matrix_world)
        if o.name.startswith("wheel"):  # wheels stay round: moved with the stretch, sized by the height alone
            box = [o.matrix_world @ Vector(c) for c in o.bound_box]
            c = sum(box, Vector()) / 8
            piece.transform(Matrix.Translation(fit @ c) @ Matrix.Diagonal((sx, sz, sz, 1)) @ Matrix.Translation(-c))
        else:
            piece.transform(fit)
        bm.from_mesh(piece)
        bpy.data.meshes.remove(piece)
    mesh = bpy.data.meshes.new("outside car " + model)
    bm.to_mesh(mesh)
    bm.free()
    source = parts[0].data.materials[0]
    for o in new:
        bpy.data.objects.remove(o)
    if "paint" not in _kit:
        mat = _kit["paint"] = source.copy()
        mat.name = "outside car paint"
        nodes, links = mat.node_tree.nodes, mat.node_tree.links
        bsdf = nodes["Principled BSDF"]
        bsdf.inputs["Specular IOR Level"].default_value = 0.0
        bsdf.inputs["Roughness"].default_value = 0.6
        swatch = bsdf.inputs["Base Color"].links[0].from_socket
        hsv = nodes.new("ShaderNodeSeparateColor")
        hsv.mode = "HSV"
        links.new(swatch, hsv.inputs[0])
        # the kit's palette: saturated swatches are bodywork, pale grey is glass, dark grey is bumpers and tyres
        trim = nodes.new("ShaderNodeMixRGB")
        trim.blend_type = "MULTIPLY"
        trim.inputs[0].default_value = 1
        trim.inputs[2].default_value = (0.16, 0.16, 0.17, 1)
        links.new(swatch, trim.inputs[1])
        pale = nodes.new("ShaderNodeMath")
        pale.operation = "GREATER_THAN"
        pale.inputs[1].default_value = 0.55
        links.new(hsv.outputs[2], pale.inputs[0])
        glass = nodes.new("ShaderNodeMixRGB")
        glass.inputs[2].default_value = (0.012, 0.016, 0.022, 1)
        links.new(pale.outputs[0], glass.inputs[0])
        links.new(trim.outputs[0], glass.inputs[1])
        vivid = nodes.new("ShaderNodeMath")
        vivid.operation = "GREATER_THAN"
        vivid.inputs[1].default_value = 0.22
        links.new(hsv.outputs[1], vivid.inputs[0])
        body = nodes.new("ShaderNodeMixRGB")
        links.new(vivid.outputs[0], body.inputs[0])
        links.new(glass.outputs[0], body.inputs[1])
        links.new(nodes.new("ShaderNodeObjectInfo").outputs["Color"], body.inputs[2])
        links.new(body.outputs[0], bsdf.inputs["Base Color"])
        _haze(G, mat)
    mesh.materials.clear()
    mesh.materials.append(_kit["paint"])
    _kit[model] = mesh
    return mesh


def _car(batch, x, y, paint, kind):
    """A saloon, a hatchback or an SUV seen from a tower: a body with a bonnet and a boot, a glazed cabin that leans
    in, four wheels. Boxes read as boxes even at 200 m; the leaning glass is what says car."""
    half, belt, roof, nose, tail = ((2.25, 0.86, 1.43, 1.05, 0.75), (2.0, 0.88, 1.50, 0.95, 0.12),
                                    (2.35, 1.02, 1.74, 1.05, 0.15))[kind % 3]
    w = 0.90
    # the body's side profile, front at +y: sill, nose, bonnet, belt line, boot, tail
    side = ((-half, 0.34), (half, 0.34), (half, 0.62), (half - 0.12, belt - 0.14), (half - nose, belt),
            (-half + tail, belt), (-half + 0.04, belt - 0.10), (-half, 0.60))
    n = len(side)
    points = [(x + sx * w, y + a, GROUND + z) for sx in (-1, 1) for a, z in side]
    faces = [tuple(range(n - 1, -1, -1)), tuple(range(n, 2 * n))]
    faces += [(i, (i + 1) % n, n + (i + 1) % n, n + i) for i in range(n)]
    _surface(batch, points, paint, faces)
    # the cabin: a windscreen and a rear window that lean, sides that lean in a little, a painted roof
    a0, a1 = -half + tail + 0.05, half - nose - 0.05
    b0, b1 = a0 + (0.18 if kind % 3 else 0.55), a1 - 0.62
    low = [(x - w + 0.04, y + a0, GROUND + belt), (x + w - 0.04, y + a0, GROUND + belt),
           (x + w - 0.04, y + a1, GROUND + belt), (x - w + 0.04, y + a1, GROUND + belt)]
    top = [(x - w + 0.20, y + b0, GROUND + roof), (x + w - 0.20, y + b0, GROUND + roof),
           (x + w - 0.20, y + b1, GROUND + roof), (x - w + 0.20, y + b1, GROUND + roof)]
    _surface(batch, low + top, 7, [(i, (i + 1) % 4, 4 + (i + 1) % 4, 4 + i) for i in range(4)])
    _surface(batch, [(px, py, pz + 0.012) for px, py, pz in top], paint, [(0, 1, 2, 3)])
    for axle in (-half + 0.78, half - 0.82):
        for sx in (-1, 1):
            rim = [(x + sx * (w + 0.02 - d), y + axle + 0.33 * cos(i * tau / 10), GROUND + 0.33 + 0.33 * sin(i * tau / 10))
                   for d in (0, 0.22) for i in range(10)]
            _surface(batch, rim, 5, [tuple(range(10)), tuple(range(19, 9, -1))] +
                     [(i, (i + 1) % 10, 10 + (i + 1) % 10, 10 + i) for i in range(10)])


def _instance(G, templates, key, x, y, materials, scale=(1, 1, 1), yaw=0):
    scan = _scanned(G, key[1]) if key[0] == "tree" and len(key) == 3 else None
    if scan is not None:
        if scan.users_collection:
            obj = scan.copy()
        else:
            obj = scan
            for flag in ("visible_shadow", "visible_diffuse", "visible_glossy", "visible_transmission",
                         "visible_volume_scatter"):
                setattr(obj, flag, False)
        G["OUTSIDE"].objects.link(obj)
        k = scan["blueprint_fit"]
        p = G["P"](x, y)
        obj.scale = (scale[0] * k, scale[1] * k, scale[2] * k)
        obj.location = (p.x, p.y, GROUND)
        obj.rotation_euler.z = yaw
        return obj
    if key not in templates:
        batch = _batch()
        kit = _kit_car(G, key[1]) if key[0] == "car" else None
        if key[0] == "tree":
            if len(key) == 2:
                _distant_tree(batch, x, y, key[1])
            else:
                light = _tree(batch, x, y, key[1], key[2])
        elif kit is None:
            _car(batch, x, y, 8 + key[1], key[1])
        obj = _mesh(G, f"outside {key[0]} {key[1]}", batch, materials, origin=(x, y))
        if kit is not None:
            obj.data = kit
        if key[0] == "tree":
            if len(key) == 3:
                attr = obj.data.attributes.new("canopy light", "FLOAT", "POINT")
                attr.data.foreach_set("value", light)
            for face in obj.data.polygons:
                face.use_smooth = True
        templates[key] = obj
    else:
        obj = templates[key].copy()
        G["OUTSIDE"].objects.link(obj)
    p = G["P"](x, y)
    obj.scale = scale
    obj.location = (p.x, p.y, GROUND)
    obj.rotation_euler.z = yaw
    if key[0] == "car":  # read by the kit cars' paint; the same bay always gets the same colour
        obj.color = (*KIT_PAINT[int(abs(x) * 7.3 + abs(y) * 3.1) % len(KIT_PAINT)], 1)
    return obj


def _track(batch, x, y, z):
    def ring(radius):
        return [(x + side * 6 + radius * cos(t), y + radius * sin(t))
                for side, start in ((1, -tau / 4), (-1, tau / 4))
                for i in range(17) for t in (start + tau * i / 32,)]

    _plane(batch, x - 15.2, x + 15.2, y - 9.2, y + 9.2, z + 0.005, 18)
    for inner, outer, slot, h in ((5.7, 8.8, 15, z + 0.012),
                                  *((r, r + 0.09, 3, z + 0.018) for r in (5.72, 6.68, 7.68, 8.66))):
        a, b = ring(inner), ring(outer)
        for i in range(len(a)):
            j = (i + 1) % len(a)
            _quad(batch, ((*a[i], h), (*a[j], h), (*b[j], h), (*b[i], h)), slot)
    _plane(batch, x - 0.05, x + 0.05, y + 5.7, y + 8.8, z + 0.021, 3)


def _street(G, rng, dx, dy, materials, buildings, templates, contact):
    x, y = CENTRE[0] + dx, CENTRE[1] + dy
    batch = _batch()
    z = GROUND
    _plane(batch, x - 50, x + 50, y - 50, y + 50, z + 0.02, 0)
    _plane(batch, x - 43, x + 43, y - 43, y + 43, z + 0.16, 1)
    _plane(batch, x - 39, x + 39, y - 39, y + 39, z + 0.18, 2)
    for a in range(-37, 42, 9):
        _plane(batch, x + a, x + a + 3.8, y + 46.3, y + 46.50, z + 0.03, 3)
        _plane(batch, x + 46.3, x + 46.50, y + a, y + a + 3.8, z + 0.03, 3)
    main_x, main_y = dx in (-104, -4), dy in (104, 204)
    if main_x:
        for edge in (43.5, 49.2):
            _plane(batch, x + edge, x + edge + 0.12, y - 40, y + 38, z + 0.031, 3)
        for off in (-28, 1, 30):
            _box(batch, x + 41.7, x + 41.87, y + off, y + off + 0.17, z + 0.16, z + 7.1, 9)
            _box(batch, x + 41.7, x + 44.1, y + off, y + off + 0.16, z + 6.94, z + 7.09, 9)
            _box(batch, x + 43.72, x + 44.34, y + off - 0.14, y + off + 0.31, z + 6.85, z + 7.1, 19)
    if main_y:
        for edge in (43.5, 49.2):
            _plane(batch, x - 40, x + 38, y + edge, y + edge + 0.12, z + 0.031, 3)
        for off in (-30, -1, 28):
            _box(batch, x + off, x + off + 0.17, y + 41.7, y + 41.87, z + 0.16, z + 7.1, 9)
            _box(batch, x + off, x + off + 0.16, y + 41.7, y + 44.1, z + 6.94, z + 7.09, 9)
            _box(batch, x + off - 0.14, x + off + 0.31, y + 43.72, y + 44.34, z + 6.85, z + 7.1, 19)
    if (dx, dy) in ((-4, 104), (96, 204), (-104, 204), (-204, 104)):
        px, py = x + 16, y + 41.3
        _box(batch, px - 3.2, px + 3.2, py - 1.12, py + 1.12, z + 2.8, z + 3.0, 20)
        for off in (-2.9, 0, 2.9):
            _box(batch, px + off, px + off + 0.12, py - 0.87, py - 0.75, z + 0.16, z + 2.8, 9)
        _box(batch, px - 2.9, px + 2.9, py - 0.86, py - 0.82, z + 0.65, z + 2.7, 7)
        _box(batch, px - 2.3, px + 1.75, py - 0.77, py - 0.24, z + 0.60, z + 0.73, 5)
        _box(batch, px + 2.15, px + 2.78, py - 0.75, py - 0.67, z + 0.79, z + 2.49, 19)
        _instance(G, templates, ("car", 2), x - 16, y + 47.8, materials, yaw=-tau / 4)
        _patch(batch, x - 15.82, y + 47.68, z + 0.034, 2.34, 1.10, 1, 0, 21)
    for i in range(7):
        for sign in (-1, 1):
            _plane(batch, x + 43.1 + i * 0.93, x + 43.6 + i * 0.93,
                   y + sign * 38 - 1.75, y + sign * 38 + 1.75, z + 0.032, 3)
            _plane(batch, x + sign * 38 - 1.75, x + sign * 38 + 1.75,
                   y + 43.1 + i * 0.93, y + 43.6 + i * 0.93, z + 0.032, 3)
    school = (dx, dy) == (-4, 104)
    retail = (dx, dy) == (-104, 204)
    occupied = [(CENTRE[0] + bx, CENTRE[1] + by, w / 2, d / 2) for bx, by, w, d, _ in buildings]

    def clear(px, py, half_width, half_depth):
        return all(abs(px - bx) >= half_width + w + 0.5 or abs(py - by) >= half_depth + d + 0.5
                   for bx, by, w, d in occupied)

    if school:
        _track(batch, x, y - 4, z + 0.185)
        occupied.append((x, y - 4, 15.2, 9.2))
        _plane(batch, x - 1.1, x + 1.1, y - 40, y - 13.2, z + 0.191, 18)
    if retail:
        _box(batch, x - 36, x - 12, y - 6.45, y - 3.4, z + 3.0, z + 3.42, 20)
        _box(batch, x - 31, x - 17, y - 3.42, y - 3.36, z + 3.42, z + 4.18, 19)

    parking = ((-21, 10), (0, 27), (0, -28), (19, 9)) if retail else ((0, 27), (0, -28), (19, 9), (-18, 6))
    for ox, oy in parking:
        px, py = x + ox, y + oy
        if not clear(px, py, 18, 7):
            continue
        occupied.append((px, py, 18, 7))
        _plane(batch, px - 18, px + 18, py - 7, py + 7, z + 0.20, 0)
        for i in range(-15, 16, 3):
            _plane(batch, px + i, px + i + 0.10, py + 1.5, py + 6, z + 0.21, 3)
            _plane(batch, px + i, px + i + 0.10, py - 6, py - 1.5, z + 0.21, 3)
            for side in (-1, 1):
                if rng.random() < 0.79:
                    car_x, car_y = px + i + 1.5, py + side * 4
                    car = _instance(G, templates, ("car", rng.randrange(6)), car_x, car_y,
                                    materials, (1, rng.uniform(0.90, 1.08), rng.uniform(0.90, 1.04)))
                    _patch(batch, car_x + 0.13, car_y - 0.08, z + 0.212, 2.36 * car.scale.y, 1.08, 0, 1, 21)
    for ox, oy in ((19, -18), (-18, -18), (0, 12), (16, 22)):
        px, py = x + ox, y + oy
        if clear(px, py, 12, 7):
            occupied.append((px, py, 12, 7))
            _plane(batch, px - 12, px + 12, py - 7, py + 7, z + 0.22, 15)
            _plane(batch, px - 10, px + 10, py - 5.5, py + 5.5, z + 0.23, 16)
            for sy in (-5.1, 5.1):
                _plane(batch, px - 9.5, px + 9.5, py + sy, py + sy + 0.10, z + 0.24, 3)
            for sx in (-9.5, 0, 9.5):
                _plane(batch, px + sx, px + sx + 0.10, py - 5.1, py + 5.1, z + 0.24, 3)
            break
    contacts = _batch()
    tree_rng = Random(8171 + 31 * dx + dy)

    def plant(tx, ty, species):
        distance = hypot(tx - CENTRE[0], ty - CENTRE[1])
        key = ("tree", species, distance < 155) if distance <= 350 else ("tree", species)
        size, height = tree_rng.uniform(0.8, 1.2), tree_rng.uniform(0.8, 1.2)
        _instance(G, templates, key, tx, ty, materials, (size, size, height), tree_rng.uniform(0, tau))
        _tree_contact(contacts, tx, ty, z + 0.183, size, height, species)

    for along_x, edge, shift in ((True, 39.7, 0), (False, -39.7, -1.8),
                                 (True, -39.7, 0), (False, 39.7, 0)):
        row = []
        for i in range(-35, 38, 9):
            along = i + shift + tree_rng.uniform(-2.7, 2.7)
            across = edge + tree_rng.uniform(-0.6, 0.6)
            tx, ty = (x + along, y + across) if along_x else (x + across, y + along)
            if clear(tx, ty, 3.5, 3.5) and tree_rng.randrange(7):
                row.append((tx, ty))
        species = None
        while row:
            species = tree_rng.choice([s for s in range(5) if s != species])
            count = tree_rng.choice([len(row), *range(4, len(row) - 3)])
            for tx, ty in row[:count]:
                plant(tx, ty, species)
            del row[:count]
    for _ in range(2):
        count = tree_rng.randint(3, 7)
        for _ in range(12):
            cx, cy = x + tree_rng.uniform(-30, 30), y + tree_rng.uniform(-30, 30)
            group = []
            for _ in range(count * 5):
                angle, radius = tree_rng.uniform(0, tau), tree_rng.uniform(2, 11)
                tx, ty = cx + radius * cos(angle), cy + radius * sin(angle)
                if (max(abs(tx - x), abs(ty - y)) <= 35 and clear(tx, ty, 4.5, 4.5)
                        and all(hypot(tx - gx, ty - gy) >= 4.5 for gx, gy in group)):
                    group.append((tx, ty))
                    if len(group) == count:
                        for gx, gy in group:
                            occupied.append((gx, gy, 2, 2))
                            plant(gx, gy, tree_rng.randrange(5))
                        break
            if len(group) == count:
                break
    shrubs = _batch()
    for off in (-36, 35):
        for a in range(-35, 36, 8):
            if not clear(x + a, y + off, 4, 1.4) or rng.random() < 0.34:
                continue
            _plane(batch, x + a - 4.1, x + a + 4.2, y + off - 2.25, y + off - 1.1, z + 0.187, 18)
            for t in (-2.7, -0.9, 0.9, 2.7):
                _lobe(shrubs, rng, x + a + t, y + off + rng.uniform(-0.25, 0.25),
                      z + 0.68, 1.26, 0.88, rng.uniform(0.60, 0.83), 14, 7, 3)
    if shrubs[1]:
        obj = _mesh(G, f"outside hedges {dx} {dy}", shrubs, materials)
        for face in obj.data.polygons:
            face.use_smooth = True
    _contacts(G, f"outside tree contacts {dx} {dy}", contacts, contact)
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


def _ridge(G, materials, radius, height, phase):
    batch = _batch()
    rows, columns = 12, 100
    for i in range(columns + 1):
        angle = -1.25 + i * 4.25 / columns
        high = height * (0.64 + 0.20 * sin(angle * 9 + phase) + 0.13 * cos(angle * 16 - phase))
        crest = radius + 47 * sin(7 * angle + phase) + 22 * cos(13 * angle)
        falloff = min(1, i / 8, (columns - i) / 8)
        for j in range(rows + 1):
            offset = j / rows * 2 - 1
            span = crest + offset * 133
            z = GROUND + high * falloff * (exp(-4 * offset * offset) - exp(-4))
            batch[0].append((CENTRE[0] - span * sin(angle), CENTRE[1] + span * cos(angle), z))
    for i in range(columns):
        for j in range(rows):
            k = i * (rows + 1) + j
            batch[1].append((k, k + 1, k + rows + 2, k + rows + 1))
            batch[2].append(0)
    obj = _mesh(G, f"outside wooded ridge {radius}", batch, materials)
    for face in obj.data.polygons:
        face.use_smooth = True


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
    concrete = ((0.22, 0.205, 0.18), (0.235, 0.25, 0.235), (0.27, 0.24, 0.205))
    accents = ((0.24, 0.26, 0.28), (0.34, 0.20, 0.16), (0.23, 0.28, 0.23))
    palettes = {}
    templates = {}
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
    palette = ((0.039, 0.043, 0.047), (0.15, 0.13, 0.108), (0.070, 0.105, 0.036),
               (0.245, 0.225, 0.181), (0.072, 0.107, 0.024), (0.045, 0.032, 0.022),
               (0.039, 0.083, 0.025), (0.034, 0.049, 0.065),
               (0.205, 0.195, 0.171), (0.047, 0.052, 0.056), (0.12, 0.14, 0.155),
               (0.12, 0.035, 0.027), (0.035, 0.07, 0.12), (0.19, 0.14, 0.075),
               (0.021, 0.052, 0.031), (0.17, 0.059, 0.036), (0.035, 0.105, 0.095),
               (0.034, 0.067, 0.083), (0.13, 0.115, 0.079), (0.23, 0.146, 0.061), (0.064, 0.081, 0.079))
    streets = [_material(G, f"street {i}", rgb, 0.03, foliage=i in (4, 6, 14), grass=i == 2)
               for i, rgb in enumerate(palette)]
    streets.append(_material(G, "vehicle contact", (0.014, 0.016, 0.017), 0.03))
    for name, rgb in (("zelkova", (0.038, 0.086, 0.020)), ("ginkgo", (0.066, 0.105, 0.022)),
                      ("columnar", (0.027, 0.075, 0.026)), ("pine", (0.018, 0.050, 0.035)),
                      ("ornamental", (0.055, 0.078, 0.024))):
        streets.append(_material(G, name, rgb, 0.03, canopy=True))
    contact = _contact_material(G)
    for (dx, dy), buildings in lots.items():
        _street(G, rng, dx, dy, streets, buildings, templates, contact)
        specs.extend(buildings)
    park = _batch()
    park_contacts = _batch()
    park_rng = Random(613)

    def park_y(t):
        return 426 + cy + 13 * sin(t / 125) + 6 * cos(t / 68)

    for dx in range(-550, 550, 22):
        a, b = park_y(dx), park_y(dx + 22)
        for l, r, h, slot in ((-29, 52, 0.03, 2), (-13, -10, 0.09, 18),
                              (-3, 30, 0.07, 17), (35, 37, 0.09, 18)):
            z = GROUND + h
            _quad(park, ((cx + dx, a + l, z), (cx + dx, a + r, z),
                         (cx + dx + 22, b + r, z), (cx + dx + 22, b + l, z)), slot)
    for edge in (-24, 43):
        centre = park_rng.uniform(-530, -510)
        while centre <= 530:
            count = park_rng.randint(3, 7)
            gaps = [park_rng.uniform(3.6, 6.0) for _ in range(count - 1)]
            dx = centre - sum(gaps) / 2
            for gap in (0, *gaps):
                dx += gap
                size, height = park_rng.uniform(0.8, 1.2), park_rng.uniform(0.8, 1.2)
                tx, ty = cx + dx, park_y(dx) + edge + park_rng.uniform(-4.5, 4.5)
                _instance(G, templates, ("tree", 4), tx, ty, streets, (size, size, height), park_rng.uniform(0, tau))
                _tree_contact(park_contacts, tx, ty, GROUND + 0.035, size, height)
            centre += park_rng.uniform(43, 66)
    _mesh(G, "outside riverside park", park, streets)
    _contacts(G, "outside riverside tree contacts", park_contacts, contact)
    woods = [_material(G, "wooded hillside", (0.027, 0.052, 0.025), 0.03, grass=True)]
    _ridge(G, woods, 865, 39, 0.8)
    _ridge(G, woods, 1095, 56, 2.7)
    specs.extend((x, y, width, depth, floors)
                 for (x, y), (width, depth, floors) in zip(
                     ((-490, -145), (-511, -85), (-545, 50), (-580, 129), (-581, 181),
                               (-699, 247), (-719, 282), (-905, 213), (-947, 251), (-770, 529),
                               (-565, 639), (-513, 672), (-424, 806), (-363, 858), (-268, 766),
                               (-275, 855), (-124, 702), (-166, 730), (21, 651), (108, 707),
                               (166, 810), (226, 854), (371, 775), (424, 812)),
                     ((20.994, 15.308, 17), (25.697, 22.629, 22), (35.961, 16.004, 29),
                      (23.154, 22.767, 20), (29.520, 20.410, 30), (33.146, 17.758, 27),
                      (23.514, 16.833, 25), (27.066, 16.533, 21), (33.194, 21.250, 28),
                      (22.366, 22.499, 19), (35.815, 18.726, 18), (21.269, 15.077, 25),
                      (21.283, 18.504, 28), (30.605, 18.419, 27), (29.730, 21.289, 28),
                      (28.220, 21.794, 20), (23.719, 16.748, 19), (34.021, 15.813, 27),
                      (25.808, 18.707, 21), (28.068, 17.251, 28), (29.023, 17.484, 25),
                      (26.863, 19.606, 27), (20.868, 19.388, 23), (34.570, 19.687, 19))))
    rng = Random(6161)
    for i, b in enumerate(specs, 1):
        style = rng.randrange(3)
        if style not in palettes:
            colours = ((0.042, 0.057, 0.074), (0.11, 0.114, 0.108), (0.17, 0.151, 0.126),
                       (0.021, 0.027, 0.031), (0.022, 0.033, 0.046), (0.063, 0.080, 0.092), (0.082, 0.096, 0.102),
                       (0.189, 0.165, 0.128), (0.150, 0.151, 0.129), (0.124, 0.114, 0.097),
                       (0.045, 0.085, 0.03))
            palettes[style] = [_material(G, f"facade {style}-{j}", rgb, 0.02)
                               for j, rgb in enumerate(colours, 1)]
        tone = rng.uniform(0.72, 1.03)
        tint = tuple(tone * rng.uniform(0.86, 1.14) for _ in range(3))
        paint = tuple(c * t for c, t in zip(concrete[style], tint))
        core = tuple(c * t * 0.45 for c, t in zip(accents[style], tint))
        band = tuple(c * 0.64 for c in paint)
        materials = [_material(G, f"tower paint {i}", paint, 0.02), *palettes[style]]
        materials[2] = _material(G, f"tower core {i}", core, 0.02)
        materials[3] = _material(G, f"tower floor band {i}", band, 0.02)
        _building(G, rng, b, materials, i, style, hypot(*b[:2]) < 118)

    # The stock bedroom shot looks at the headboard. Give its window a separate view.
    for raw, x, y, (dx, dy) in _opening_views(G):
        if raw["name"] == "living_south":
            G["SHOT"]["outside_straight"] = _far_view(
                lambda x=x, y=y: G["interior"]((x + 0.16, y - 0.56), (x + 0.16, y + 10), 25, eye=1.48))
        if raw["name"] == "bedroom3":
            G["SHOT"]["outside_bedroom"] = _far_view(
                lambda x=x, y=y: G["interior"]((x - 0.30, y - 0.51), (x - 0.30, y + 10), 30, eye=1.47))

    def outside_trees():
        p = G["P"](14, 83)
        cam = G["interior"]((8.3, 21.55), (14, 83), 36, eye=1.75)
        target = G["Vector"]((p.x, p.y, GROUND + 6))
        cam.rotation_euler = (target - cam.location).to_track_quat("-Z", "Y").to_euler()
        G["lookkit"].focus(cam, target, G["OPTS"])
        return cam

    G["SHOT"]["outside_trees"] = outside_trees


def check(G):
    problems = []
    coll = G.get("OUTSIDE")
    if coll is None or coll.name != "outside" or G["ROOT"].children.get("outside") != coll:
        return ["outside collection missing from ROOT"]
    G["bpy"].context.view_layer.update()  # copies placed by location have a stale matrix_world until this
    obj_set = set(coll.objects)
    # scanned trees are instances of a few heavy meshes: count those once, everything else per object
    scans = {obj.data for obj in obj_set if obj.name.startswith("outside tree scan")}
    scans |= {obj.data for obj in obj_set if obj.data.name.startswith("outside car ")}  # kit cars: six shared meshes
    faces = sum(len(obj.data.polygons) for obj in obj_set if obj.data not in scans)
    if sum(len(mesh.polygons) for mesh in scans) > 8000000:
        problems.append("scanned tree meshes exceed 8,000,000 faces")
    if faces > 1200000:
        problems.append(f"outside mesh budget exceeded: {faces} faces")
    if any(name not in G["SHOT"] for name in ("outside_straight", "outside_bedroom", "outside_trees")):
        problems.append("outside close shots missing")
    for mat in {mat for obj in obj_set for mat in obj.data.materials}:
        bsdf = mat.node_tree.nodes.get("Principled BSDF")
        if bsdf is None or bsdf.inputs["Specular IOR Level"].default_value != 0:
            problems.append(f"{mat.name} is not matte")
        if not any(node.type == "VECT_MATH" and node.operation == "DISTANCE"
                   for node in mat.node_tree.nodes):
            problems.append(f"{mat.name} lacks distance haze")
    flat = [(G["P"](r["x0"], r["y1"]), G["P"](r["x1"], r["y0"])) for r in G["WALLS"]["floor"]]
    nearest = float("inf")
    for obj in sorted(obj_set, key=lambda item: item.name):
        if obj.visible_shadow:
            problems.append(f"{obj.name} casts shadows")
        if obj.visible_diffuse or obj.visible_glossy or obj.visible_transmission or obj.visible_volume_scatter:
            problems.append(f"{obj.name} affects indirect lighting")
        if len(obj.users_collection) != 1 or obj.users_collection[0] != coll:
            problems.append(f"{obj.name} is linked outside OUTSIDE")
        bounds = [obj.matrix_world @ G["Vector"](p) for p in obj.bound_box]
        x0, x1 = min(p.x for p in bounds), max(p.x for p in bounds)
        y0, y1 = min(p.y for p in bounds), max(p.y for p in bounds)
        distance = min(hypot(max(a.x - x1, x0 - b.x, 0), max(a.y - y1, y0 - b.y, 0)) for a, b in flat)
        nearest = min(nearest, distance)
        if distance < 45 and not obj.name.startswith("outside wooded ridge"):  # a ring of hills: its box holds the flat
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
                hits += bool(hit and obj in obj_set and not obj.name.startswith("outside wooded ridge") and  # hills are horizon, not town
                             (not obj.name.startswith("outside land") or
                              hypot(point.x - anchor.x, point.y - anchor.y) <= REACH))
                total += 1
        share = hits / total
        views[raw["name"]] = {"hits": hits, "rays": total, "share": round(share, 4), "plan_normal": (dx, dy)}
        if (raw["kind"] == "glazing" and not 0.60 <= share <= 0.90) or share < 0.60:
            problems.append(f"{raw['name']} exterior coverage: {hits}/{total} ({share:.1%})")
    G["OUTSIDE_METRICS"] = {"views": views, "faces": faces, "nearest_m": round(nearest, 2)}
    return problems
