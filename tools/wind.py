"""Wind for a Blender scene: plants bend and their leaves flutter, curtains billow, buildings stay where they are.

    import wind
    wind.sway(planted_objects, mps=4, toward=60)                 # trees, shrubs, grass and flower clumps
    wind.cloth(curtains, mps=1.5, out=(0, -1))                   # a hung sheet; `out` points from the glass into the room
    blender -b --factory-startup -P tools/wind.py -- --selftest

Everything is a function of the scene's time (frame / fps): the same frame always gives the same leaves, so a render can
resume, and a loop that places the camera itself has to call scene.frame_set() for the leaves to move.

sway() takes mesh objects and collection instances, already placed. Copies of one model share a few bent versions of it
(one per compass sector, made only when used), so a hundred trees cost about as much as one of each species. Nothing is
moved, renamed or relinked: a mesh object gets one modifier, a collection instance another collection.

mps is the wind in m/s: 1.5-3 leaves rustle, 3.5-5 leaves and twigs never rest, 5.5-8 small branches move (Beaufort 2,
3 and 4). `toward` is where the wind blows to, in degrees counter-clockwise from the scene's +x. `hold` is the share of
the height that stands still, a number or f(object) -> number: a staked tree bends above its tie. How far a plant bends
at a speed was set by eye on renders, not measured on trees.
"""
import math
import sys

import bpy
from mathutils import Matrix, Vector

SECTORS = 6          # bent versions per model: the wind's direction in the model's own axes, to within 30 degrees
TOP = 10.0           # m/s: above this whole trees move and leaves come off, which this does not show
SOURCES = "wind sources"


class E:
    """A socket of a node tree that can be added, multiplied and so on, so the bend reads as a formula."""

    def __init__(self, tree, sock):
        self.t, self.s = tree, sock

    def _op(self, op, other=None, third=None):
        n = self.t.nodes.new("ShaderNodeMath")
        n.operation = op
        for k, v in enumerate((self, other, third)):
            if isinstance(v, E):
                self.t.links.new(v.s, n.inputs[k])
            elif v is not None:
                n.inputs[k].default_value = v
        return E(self.t, n.outputs[0])

    def __add__(self, o): return self._op("ADD", o)
    def __sub__(self, o): return self._op("SUBTRACT", o)
    def __mul__(self, o): return self._op("MULTIPLY", o)
    def __pow__(self, o): return self._op("POWER", o)
    __radd__, __rmul__ = __add__, __mul__

    def sin(self): return self._op("SINE")
    def clip(self): return self._op("ADD", 0.0)._clamped()

    def _clamped(self):
        self.s.node.use_clamp = True
        return self


def _vec(t, x, y, z):
    n = t.nodes.new("ShaderNodeCombineXYZ")
    for k, v in enumerate((x, y, z)):
        if isinstance(v, E):
            t.links.new(v.s, n.inputs[k])
        else:
            n.inputs[k].default_value = v
    return n.outputs[0]


def _split(t, sock):
    n = t.nodes.new("ShaderNodeSeparateXYZ")
    t.links.new(sock, n.inputs[0])
    return [E(t, s) for s in n.outputs]


def _noise(t, vector, w, scale):
    """Three independent noises, each about -1..1, smooth in space and in w."""
    n = t.nodes.new("ShaderNodeTexNoise")
    n.noise_dimensions = "4D"
    n.inputs["Scale"].default_value = scale
    n.inputs["Detail"].default_value = 1.0
    t.links.new(vector, n.inputs["Vector"])
    t.links.new(w.s, n.inputs["W"])
    return [(c - 0.5) * 3.0 for c in _split(t, n.outputs["Color"])]


def _tree(name):
    t = bpy.data.node_groups.new(name, "GeometryNodeTree")
    t.interface.new_socket("Geometry", in_out="INPUT", socket_type="NodeSocketGeometry")
    t.interface.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
    a, b = t.nodes.new("NodeGroupInput"), t.nodes.new("NodeGroupOutput")
    return t, a.outputs[0], b.inputs[0]


def _moved(t, geo, out, offset):
    n = t.nodes.new("GeometryNodeSetPosition")
    t.links.new(geo, n.inputs["Geometry"])
    t.links.new(offset, n.inputs["Offset"])
    t.links.new(n.outputs[0], out)


def _time(t):
    return E(t, t.nodes.new("GeometryNodeInputSceneTime").outputs["Seconds"])


def _bend(name, foot, height, scale, mps, local, phase, hold):
    """The bend of one model: foot (x, y, z) and height in its own units, `scale` metres to a unit as planted."""
    t, geo, out = _tree(name)
    x, y, z = _split(t, t.nodes.new("GeometryNodeInputPosition").outputs[0])
    s, metres = _time(t), height * scale
    x, y = x - foot[0], y - foot[1]
    up = ((z - foot[2]) * (1 / height)).clip()
    free = ((up - hold) * (1 / (1 - hold))).clip()
    # the trunk leans with the gusts and swings at its own pace: a tall tree slowly, a flower stem quickly
    pace = min(2.2, 1.2 / metres ** 0.7)
    here = _vec(t, phase, 0.0, 0.0)
    gust = _noise(t, here, s * 0.22, 1.0)[0]
    swing = (s * (math.tau * pace) + phase + gust * 1.4).sin()
    flex = min(4.0, max(0.6, (5 / metres) ** 0.6))  # a stem of grass gives far more than a trunk does
    lean = (free ** 1.7) * (min(0.35, 0.0013 * flex * mps ** 2) * height) * (0.75 + gust * 0.6 + swing * 0.5)
    # limbs and leaves move by themselves, the more the further they are from the trunk; a low clump has no trunk
    if metres > 1.2:
        far = (((x * x + y * y) ** 0.5) * (1 / height) * 7.0 - 0.2).clip()
    else:
        far = up
    loose = far * (up * 4.0).clip()
    pos = _vec(t, x + phase * 3.0, y, z)
    limb = _noise(t, pos, s * (0.5 + pace), 1.1 / height * max(1.0, metres / 2.5))
    leaf = _noise(t, pos, s * (1.0 + 0.35 * mps), scale / 0.16)
    a = loose * (0.004 * mps * height)
    b = loose * (min(0.006 * mps, 0.04 * metres) / scale)
    cx, cy = math.cos(local), math.sin(local)
    _moved(t, geo, out, _vec(t, lean * cx + limb[0] * a + leaf[0] * b, lean * cy + limb[1] * a + leaf[1] * b,
                             limb[2] * a * 0.6 + leaf[2] * b))
    return t


def option(text):
    """A builder's --wind <m/s>[,<deg>] as (mps, toward)."""
    mps, _, toward = str(text).partition(",")
    return float(mps), float(toward or 0)


def _still(o):
    """Leaves move millimetres a frame: no deformation blur, which costs a second copy of every mesh on the card."""
    if hasattr(o, "cycles") and hasattr(o.cycles, "use_deform_motion"):
        o.cycles.use_deform_motion = False


def _sources():
    c = bpy.data.collections.get(SOURCES)
    if c is None:
        c = bpy.data.collections.new(SOURCES)
        bpy.context.scene.collection.children.link(c)
    layer = bpy.context.view_layer.layer_collection.children.get(SOURCES)
    if layer:
        layer.exclude = True  # only their copies are seen
    return c


def _shape(parts):
    """Foot, height of a model made of (object, matrix) parts: the trunk is what stands in the lowest 3% of it."""
    pts = [m @ v.co for o, m in parts for v in o.data.vertices]
    lo, hi = min(p.z for p in pts), max(p.z for p in pts)
    low = [p for p in pts if p.z <= lo + 0.03 * (hi - lo)]
    return (sum(p.x for p in low) / len(low), sum(p.y for p in low) / len(low), lo), hi - lo


def sway(objs, mps, toward=0.0, hold=0.0):
    """Bend the planted objects in the wind; -> how many plants and how many bent versions they share."""
    mps = min(float(mps), TOP)
    if mps <= 0:
        return {"plants": 0, "versions": 0}
    bpy.context.view_layer.update()  # an object just placed has a stale matrix until this
    groups = {}
    for o in objs:
        if o.type == "MESH" and len(o.data.vertices):
            key = ("mesh", o.data.name, tuple(m.name for m in o.modifiers))
        elif o.type == "EMPTY" and o.instance_type == "COLLECTION" and o.instance_collection:
            key = ("set", o.instance_collection.name)
        else:
            continue
        groups.setdefault((*key, round(hold(o) if callable(hold) else hold, 2)), []).append(o)
    made = plants = 0
    for g, (key, planted) in enumerate(sorted(groups.items(), key=lambda kv: str(kv[0]))):
        stands = key[-1]
        first, old = planted[0], planted[0].instance_collection  # kept: the first plant's own set is swapped below
        if key[0] == "mesh":
            parts = [(first, Matrix())]
        else:
            shift = Matrix.Translation(-old.instance_offset)
            parts = [(o, shift @ o.matrix_world) for o in old.all_objects if o.type == "MESH" and len(o.data.vertices)]
        if not parts:
            continue
        # models are planted upright: height along their z, and a mesh turned on its side is not a plant
        foot, height = _shape(parts)
        if height <= 0:
            continue
        scale = sum(o.matrix_world.to_scale().z for o in planted) / len(planted)
        stood = {}  # a part stored on its side: its mesh once more, turned upright, standing at a plain offset
        for q, m in parts if key[0] == "set" else ():
            if abs(m.to_3x3().normalized()[2][2]) < 0.999:
                me = q.data.copy()
                me.transform(Matrix.Translation(-m.translation) @ m)
                stood[q.name] = me, Matrix.Translation(m.translation)
        versions = {}
        for o in planted:
            ax = o.matrix_world.to_3x3() @ Vector((1, 0, 0))
            local = math.radians(toward) - math.atan2(ax.y, ax.x)
            k = round(local / math.tau * SECTORS) % SECTORS
            if k not in versions:
                angle, phase = math.tau * k / SECTORS, 1.7 * k + 2.9 * g
                if key[0] == "mesh":
                    src = first.copy()  # keeps its materials and modifiers; made before any plant gets its own below
                    src.animation_data_clear()
                    src.parent = None
                    src.matrix_world = Matrix()
                    src.hide_render = src.hide_viewport = False
                    src.name = f"wind {first.data.name} {k}"
                    src.data = first.data.copy()  # a name of its own: webpreview.py tells meshes apart by it, and the plant's is now empty
                    _sources().objects.link(src)
                    src.modifiers.new("wind", "NODES").node_group = _bend(src.name, foot, height, scale, mps, angle, phase, stands)
                    _still(src)
                    t, _, out = _tree(src.name + " copy")
                    n = t.nodes.new("GeometryNodeObjectInfo")
                    n.inputs["Object"].default_value = src
                    n.inputs["As Instance"].default_value = True
                    t.links.new(n.outputs["Geometry"], out)
                    versions[k] = t
                else:
                    new = bpy.data.collections.new(f"wind {old.name} {k}")
                    new.instance_offset = old.instance_offset
                    twin = {q.name: q.copy() for q in list(old.all_objects)}
                    for c in twin.values():
                        c.parent = twin.get(c.parent.name, c.parent) if c.parent else None
                        new.objects.link(c)
                    for q, m in parts:
                        # the bend is written in the set's axes; a part keeps its own, so its foot and heading are brought there
                        if q.name in stood:
                            c, (c.data, m) = twin[q.name], stood[q.name]
                            c.parent = None
                            c.matrix_world = shift.inverted() @ m
                        inv, sc = m.inverted(), m.to_scale()
                        turn = m.to_euler().z
                        twin[q.name].modifiers.new("wind", "NODES").node_group = _bend(
                            f"{new.name} {q.name}", inv @ Vector(foot), height / sc.z, scale * sc.z, mps, angle - turn, phase, stands)
                        _still(twin[q.name])
                    versions[k] = new
                made += 1
            if key[0] == "mesh":
                o["wind_version"] = k
            else:
                o.instance_collection = versions[k]
            plants += 1
        if key[0] == "mesh":
            for o in planted:  # after every version was copied from an untouched plant
                o.modifiers.new("wind", "NODES").node_group = versions[o["wind_version"]]
    print(f"wind: {mps:g} m/s toward {toward:g} deg, {plants} plants from {made} bent models", flush=True)
    return {"plants": plants, "versions": made}


def cloth(objs, mps, out, reach=None):
    """Billow hung sheets into the room. `out` is the world (x, y) direction from the glass to the room. The rail edge
    stays; the hem travels up to `reach` metres (4 cm per m/s, 20 cm at most). Sheets of one window take the same air at the
    same place, so a drape never passes through the voile behind it."""
    mps = min(float(mps), TOP)
    if mps <= 0:
        return
    reach = min(0.2, 0.04 * mps) if reach is None else reach
    bpy.context.view_layer.update()
    d = Vector((out[0], out[1], 0)).normalized()
    side = Vector((-d.y, d.x, 0))
    for o in objs:
        m = o.matrix_world
        zs = [(m @ v.co).z for v in o.data.vertices]
        top, drop = max(zs), max(zs) - min(zs)
        inv = m.inverted().to_3x3()
        local = inv @ d
        t, geo, end = _tree("wind " + o.name)
        # world position, so neighbouring sheets agree
        n = t.nodes.new("GeometryNodeInputPosition")
        x, y, z = _split(t, n.outputs[0])
        r, at = m.to_3x3(), m.translation
        world = [x * r[i][0] + y * r[i][1] + z * r[i][2] + at[i] for i in range(3)]
        along = world[0] * side.x + world[1] * side.y
        s = _time(t)
        low = ((world[2] * -1.0 + top) * (1 / drop)).clip()
        swell = _noise(t, _vec(t, along * 0.5, world[2] * 0.25, 0.0), s * 0.28, 1.0)[0]
        ripple = _noise(t, _vec(t, along * 1.6, world[2] * 0.7 + s * 0.35, 4.0), s * 0.5, 1.0)[0]
        push = (low ** 1.5) * (0.45 + swell * 0.4 + ripple * 0.15).clip() * reach  # never below zero: the glass is there
        _moved(t, geo, end, _vec(t, push * local.x, push * local.y, push * local.z))
        mod = o.modifiers.new("wind", "NODES")
        mod.node_group = t
        o.modifiers.move(len(o.modifiers) - 1, 0)  # before a solidify, as cloth bends before it has a thickness
        _still(o)


# ---------------------------------------------------------------- selftest
def _points(o, frame):
    """World points of an object as rendered at a frame, its instances included, and every copy's mesh by its plant."""
    sc = bpy.context.scene
    sc.frame_set(int(frame), subframe=frame - int(frame))
    dg = bpy.context.evaluated_depsgraph_get()
    pts, meshes = [], {}
    for i in dg.object_instances:
        owner = i.parent.original if i.is_instance and i.parent else i.object.original
        if i.is_instance and i.object.type == "MESH":
            meshes[owner.name] = i.object.data.as_pointer()
        if owner == o and i.object.type == "MESH":
            pts += [i.matrix_world @ v.co for v in i.object.data.vertices]
    return pts, meshes


def _selftest():
    import bmesh
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sc = bpy.context.scene
    sc.render.fps = 24

    def mesh(name, h, r):
        bm = bmesh.new()
        for j in range(21):  # a trunk line with four arms, enough to see lean and flutter
            z = h * j / 20
            bm.verts.new((0, 0, z))
            if j > 8:
                for a in range(4):
                    bm.verts.new((r * math.cos(a * math.pi / 2), r * math.sin(a * math.pi / 2), z))
        me = bpy.data.meshes.new(name)
        bm.to_mesh(me)
        bm.free()
        return me

    def put(name, data, x, yaw=0.0, s=1.0):
        o = bpy.data.objects.new(name, data)
        o.location, o.rotation_euler, o.scale = (x, 0, 0.08), (0, 0, yaw), (s, s, s)
        sc.collection.objects.link(o)
        return o

    tree = mesh("tree", 5.0, 1.5)
    assert option("4") == (4.0, 0.0) and option("3.5,30") == (3.5, 30.0)
    trees = [put(f"t{i}", tree, 10 * i, yaw=i * 1.1) for i in range(9)]
    staked = put("staked", tree, 200)
    house = put("house", mesh("house", 5.0, 1.5), 300)
    inner = bpy.data.objects.new("in", mesh("inner", 2.5, 0.75))
    inner.scale, inner.location = (2, 2, 2), (1, 2, 0)
    box = bpy.data.collections.new("set")
    box.objects.link(inner)
    sets = []
    for i in range(3):
        e = put(f"s{i}", None, 400 + 10 * i, yaw=i * 2.0)
        e.instance_type, e.instance_collection = "COLLECTION", box
        sets.append(e)
    # the same model stored on its side and stood up by its object, as some downloaded shrubs are
    flat = bpy.data.objects.new("flat", mesh("flat", 2.5, 0.75))
    flat.data.transform(Matrix.Rotation(-math.pi / 2, 4, "X"))
    flat.rotation_euler, flat.scale = (math.pi / 2, 0, 0), (2, 2, 2)
    rack = bpy.data.collections.new("lying")
    sc.collection.objects.link(flat)
    bpy.context.view_layer.update()
    sc.collection.objects.unlink(flat)
    rack.objects.link(flat)
    lying = put("lying", None, 440, yaw=2.0)
    lying.instance_type, lying.instance_collection = "COLLECTION", rack
    everything = [*trees, staked, *sets, lying]
    rest = {o.name: _points(o, 1)[0] for o in [*everything, house]}
    assert sway(everything, 0) == {"plants": 0, "versions": 0}
    got = sway(everything, 5, toward=90, hold=lambda o: 0.5 if o is staked else 0.0)
    assert got["plants"] == 14 and got["versions"] <= 2 * SECTORS + 2, got

    def travel(o, frame):
        p, _ = _points(o, frame)
        assert len(p) == len(rest[o.name]), (o.name, len(p), len(rest[o.name]))
        return [(b - a) for a, b in zip(rest[o.name], p)]

    frames = [1, 25.5, 60, 97, 140, 200]
    tips = []
    for o in everything:
        z0 = min(p.z for p in rest[o.name])
        for f in frames:
            for a, d in zip(rest[o.name], travel(o, f)):
                h = (a.z - z0) / 5.0
                assert d.length < 0.6, (o.name, f, d.length)           # nothing flies off
                if h < 0.01:
                    assert d.length < 1e-4, (o.name, f, d.length)      # the foot stands still
                if o is staked and h < 0.5 and abs(a.x - 200) + abs(a.y) < 0.01:
                    assert d.length < 1e-4, (o.name, f, h, d.length)   # and a staked trunk up to its tie
        top = [travel(o, f)[-5] for f in frames]
        mean = sum(top, Vector()) / len(top)
        tips.append((o.name, mean))
        assert mean.y > 0.02 and mean.y > abs(mean.x), (o.name, mean)  # every plant leans the wind's way, however it is turned
        assert max((p - q).length for p in top for q in top) > 0.02, o.name  # and keeps moving
    assert all(d.length == 0 for d in travel(house, 60)), "a thing not asked for moved"
    again = _points(trees[3], 60)[0]
    _points(trees[3], 200)
    assert all((a - b).length < 1e-6 for a, b in zip(again, _points(trees[3], 60)[0])), "a frame is not repeatable"
    seen = _points(house, 60)[1]
    shared = {seen[o.name] for o in trees}
    assert all(q.data.name != tree.name for q in bpy.data.collections[SOURCES].objects), "webpreview would take the plants for empty"
    assert len(shared) <= SECTORS, f"{len(shared)} meshes for nine copies of one tree"

    bm = bmesh.new()
    bmesh.ops.create_grid(bm, x_segments=20, y_segments=20, size=1.0)
    sheet = bpy.data.meshes.new("sheet")
    bm.to_mesh(sheet)
    bm.free()
    hung = []
    for y in (0.04, 0.13):  # a voile and the drape in front of it; the glass is at y = 0 and the room at +y
        o = put(f"sheet{y}", sheet, 500)
        o.location, o.rotation_euler = (500, y, 1.0), (math.pi / 2, 0, 0)
        hung.append(o)
    before = [_points(o, 1)[0] for o in hung]
    cloth(hung, 3, out=(0, 1))
    far = 0
    for f in frames:
        now = [_points(o, f)[0] for o in hung]
        for a, b in zip(before, now):
            for p, q in zip(a, b):
                assert abs(q.x - p.x) < 1e-5 and abs(q.z - p.z) < 1e-5 and -1e-5 <= q.y - p.y <= 0.1201, (f, p, q)
                if p.z > 1.99:
                    assert (q - p).length < 1e-5, "the rail moved"
                far = max(far, q.y - p.y)
        assert min(q.y - p.y for p, q in zip(*now)) > 0.08, "the voile came through the drape"
    assert far > 0.03, far
    print("wind selftest ok", got, "hem", round(far, 3))


if __name__ == "__main__" and "--selftest" in sys.argv:
    try:
        _selftest()
    except BaseException:
        import traceback
        traceback.print_exc()
        sys.stderr.flush()
        sys.exit(1)
