"""Build a unit on its own plan during the dollhouse orbit (wide_model walks with "assemble": true).

2026-12-04 review: the film took the unit out of the tower and cut straight to the finished, furnished model. Now the
shot opens on the plan drawing (the walls as thin dark lines on the ground), the floors rise from under it, the
walls rise with their doors and windows, the kitchen and wardrobes arrive, then every room receives its themed
furniture one piece at a time, room after room. The unit builders tag every object with its build wave in PARTS
(link() appends (object, STAGE[0])); this module only moves objects that already exist and puts them back exactly.

Used by a unit builder whose link() records PARTS (first used by D:/tmp/gwangju-film houses/unit59d, unit84e, unit114a2):
    sched = assemble.prepare(PARTS, skip=INTERIOR)   # before the walk's frame loop
    assemble.apply(sched, u)                         # in walk_frame, u = 0..1 along the shot

A film can pass its --buildorder path as buildorder= and the shot length in seconds as seconds=.
That mode exports the rest pose and exits with the checker result before any frame is rendered.
For a saved unit with stage tags on its objects:
    blender -b unit.blend -P tools/unit_assemble.py -- --buildorder <absolute path> --seconds 6
"""
import argparse
import math
from pathlib import Path
import sys

from mathutils import Vector

LINE = 0.03          # the walls' height in the drawing, as a fraction of their real height
DROP = {"floor": -0.35, "rug": 0.6, "builtin": 1.6, "furniture": 1.8, "decor": 1.2, "light": 1.2}  # floors rise from under the drawing
TIMES = {            # (start, end) of each wave as a fraction of the shot; pieces within a wave are staggered
    "floor": (0.05, 0.20),
    "walls": (0.18, 0.36),
    "builtin": (0.33, 0.46),
    "rooms": (0.44, 0.88),  # furniture, decor and lamps, room after room
}
PIECE = 0.075        # how long one piece takes to land, as a fraction of the shot
ROOM_REACH = 7.0     # metres: pieces farther apart than this are never one room (see prepare)


def clamp(x, a=0.0, b=1.0):
    return max(a, min(b, x))


def ease_out_back(k, s=1.4):
    k -= 1.0
    return 1.0 + (s + 1.0) * k ** 3 + s * k ** 2


def smooth(k):
    return k * k * (3 - 2 * k)


def centre(o):
    box = [o.matrix_world @ Vector(c) for c in o.bound_box]
    return sum(box, Vector()) / 8.0


def prepare(parts, skip=None, *, buildorder=None, seconds=None):
    """The schedule: one entry per root object of the dollhouse that takes part in the build."""
    hidden = set(list(skip.all_objects)) if skip is not None else set()
    # only geometry is built: a sun or camera made under a late stage label (the builders link the sun while STAGE is
    # "light") stayed hidden until 70 % of the build and lit the whole model at once (lum 96 -> 154, 2026-12-04)
    roots = [(o, st) for o, st in list(parts) if o.parent is None and o not in hidden and not o.hide_render
             and o.type not in {"LIGHT", "CAMERA", "LIGHT_PROBE", "SPEAKER"}]
    floors = [o for o, st in roots if st == "floor" and o.type == "MESH"]

    sched = []

    def pieces(stage_names, reach):
        """The builders make one furniture item out of many root objects, created one after another (a sofa's frame,
        cushions and legs). Consecutive objects of one wave within `reach` metres of the first make one piece."""
        out = []
        for o, st in roots:
            if st not in stage_names:
                continue
            c = centre(o)
            if out and out[-1]["stage"] == st and (c.xy - out[-1]["at"].xy).length <= reach:
                out[-1]["objs"].append(o)
            else:
                out.append({"stage": st, "at": c, "objs": [o]})
        for p in out:
            p["size"] = max(max(o.dimensions) for o in p["objs"])
        return out

    def add(piece, kind, t0):
        for o in piece["objs"]:
            sched.append({"o": o, "kind": kind, "t0": t0, "t1": t0 + PIECE, "loc": o.location.copy(),
                          "scale": o.scale.copy(), "drop": DROP.get(kind, 1.5)})

    a, b = TIMES["floor"]
    floors_sorted = sorted(floors, key=lambda o: (centre(o).x, centre(o).y))
    for i, o in enumerate(floors_sorted):
        add({"objs": [o]}, "floor", a + (b - a - PIECE) * i / max(1, len(floors_sorted) - 1))
    a, b = TIMES["walls"]
    for o, st in roots:
        if st in ("walls", "openings", "balcony"):
            sched.append({"o": o, "kind": "rise", "t0": a, "t1": b, "loc": o.location.copy(), "scale": o.scale.copy()})
    a, b = TIMES["builtin"]
    built = sorted(pieces({"builtin"}, 1.4), key=lambda p: (p["at"].x, p["at"].y))
    for i, p in enumerate(built):
        add(p, "builtin", a + (b - a - PIECE) * i / max(1, len(built) - 1))
    # furniture, decor and lamps grouped by room, rooms in the order the floors came in
    # The floor rectangles are not rooms (one wood floor runs through the flat; only wet rooms have their own), and
    # distance alone joins the living room to the bedrooms, so two pieces share a room when a level line between them
    # just under the wall tops (above the door heads) meets no wall. Rooms then come in from left to right.
    from mathutils.bvhtree import BVHTree
    # the walls stop at the door openings; the lintels over the doors belong to the openings wave
    wall_objs = [o for o, st in roots if st in ("walls", "openings") and o.type == "MESH"]
    verts, faces = [], []
    for o in wall_objs:
        base = len(verts)
        verts += [o.matrix_world @ v.co for v in o.data.vertices]
        faces += [[base + i for i in p.vertices] for p in o.data.polygons]
    walls = BVHTree.FromPolygons(verts, faces)
    cut_z = max(v.z for v in verts) - 0.10

    def same_room(a, b):
        p, q = Vector((a.x, a.y, cut_z)), Vector((b.x, b.y, cut_z))
        d = q - p
        if d.length < 1e-6:
            return True
        hit = walls.ray_cast(p, d.normalized(), d.length)
        return hit[0] is None

    loose = pieces({"rug", "furniture", "decor", "light"}, 1.2)
    label = list(range(len(loose)))

    def find(i):
        while label[i] != i:
            label[i] = label[label[i]]
            i = label[i]
        return i
    for i in range(len(loose)):
        for j in range(i + 1, len(loose)):
            if (loose[i]["at"].xy - loose[j]["at"].xy).length <= ROOM_REACH and same_room(loose[i]["at"], loose[j]["at"]):
                label[find(i)] = find(j)
    groups = {}
    for i, p in enumerate(loose):
        groups.setdefault(find(i), []).append(p)
    seq = []
    for g in sorted(groups.values(), key=lambda ps: min(p["at"].x for p in ps)):
        # in a room: the rug, then the big pieces (bed, sofa, table), the small things and lamps last
        seq += sorted(g, key=lambda p: ({"rug": 0, "furniture": 1}.get(p["stage"], 2), -p["size"]))
    a, b = TIMES["rooms"]
    for i, p in enumerate(seq):
        add(p, p["stage"], a + (b - a - PIECE) * i / max(1, len(seq) - 1))
    print(f"assemble: {len(floors_sorted)} floors, {len(built)} built-in runs, {len(seq)} pieces in {len(groups)} rooms")
    if buildorder is not None:
        _check_buildorder(roots, sched, buildorder, seconds)
    return sched


def _check_buildorder(roots, sched, path, seconds):
    import buildorder

    try:
        if type(seconds) not in (int, float) or not math.isfinite(seconds) or seconds <= 0:
            raise ValueError("build order export needs a positive shot length in seconds")
        if not isinstance(path, (str, Path)):
            raise ValueError("--buildorder needs an absolute output path")
        stages = dict(roots)
        landings = {e["o"]: e["t1"] * seconds for e in sched}
        kinds = {"floor": "slab", "walls": "wall", "openings": "opening", "balcony": "slab",
                 "builtin": "furniture"}
        buildorder.export([(e["o"], stages[e["o"]]) for e in sched], landings.get, path,
                          kind_of=lambda o: o.get("kind", kinds.get(stages[o], stages[o])),
                          level_of=lambda o: o.get("level", 0), source="unit_assemble.py")
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        sys.exit(2)
    print(f"buildorder: exported {len(sched)} landings to {path}", file=sys.stderr)
    sys.exit(buildorder.main(["check", str(path)]))


def apply(sched, u):
    """Pose every scheduled object for the shot position u (0..1); at u >= the last landing all are at rest."""
    for e in sched:
        o, k = e["o"], clamp((u - e["t0"]) / max(e["t1"] - e["t0"], 1e-6))
        if e["kind"] == "rise":  # scale about the floor (z = 0): doors and windows stay in their wall
            s = LINE + (1.0 - LINE) * smooth(k)
            o.location = (e["loc"].x, e["loc"].y, e["loc"].z * s)
            o.scale = (e["scale"].x, e["scale"].y, e["scale"].z * s)
            o.hide_render = False
            continue
        o.hide_render = k <= 0.0
        w = 1.0 - ease_out_back(k) if e["kind"] != "floor" else 1.0 - smooth(k)
        o.location = (e["loc"].x, e["loc"].y, e["loc"].z + e["drop"] * w)
        g = 0.85 + 0.15 * min(1.0, k * 2.0)
        o.scale = (e["scale"].x * g, e["scale"].y * g, e["scale"].z * g) if e["kind"] != "floor" else e["scale"]


def selftest(sched):
    """Every piece lands, waves keep their order, and at the end every object is back at rest."""
    assert sched, "nothing to assemble"
    kinds = {e["kind"] for e in sched}
    assert {"floor", "rise", "furniture"} <= kinds, kinds
    assert not [e["o"].name for e in sched if e["o"].type == "LIGHT"], "a light is scheduled: the model would light up mid-build"
    assert all(0.0 <= e["t0"] < e["t1"] <= 0.95 for e in sched), [(e["o"].name, e["t0"], e["t1"]) for e in sched if e["t1"] > 0.95]
    apply(sched, 1.0)
    for e in sched:
        o = e["o"]
        assert (o.location - e["loc"]).length < 1e-6 and (Vector(o.scale) - e["scale"]).length < 1e-6 and not o.hide_render, o.name
    apply(sched, 0.0)
    assert all(e["o"].hide_render for e in sched if e["kind"] != "rise")
    apply(sched, 1.0)
    return {k: sum(e["kind"] == k for e in sched) for k in sorted(kinds)}


if __name__ == "__main__":
    import bpy

    sys.path.insert(0, str(Path(__file__).resolve().parent))
    parser = argparse.ArgumentParser(description="Export and check a unit with stage-tagged objects")
    parser.add_argument("--buildorder", type=Path, required=True)
    parser.add_argument("--seconds", type=float, required=True, help="duration of the assembly shot")
    args = parser.parse_args(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else [])
    bpy.context.view_layer.update()
    prepare([(o, o["stage"]) for o in list(bpy.context.scene.objects) if "stage" in o],
            buildorder=args.buildorder, seconds=args.seconds)
