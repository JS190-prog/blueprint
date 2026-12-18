"""Check when building parts land, in plain Python.

    python tools/buildorder.py check schedule.json [--format table|json]
    python tools/buildorder.py --selftest

A blueprint/buildorder@1 file has a source, a time mode (seconds or date), and
elements with id, name, kind, storey, level, bbox, t_in, t_out, temporary and
stage. The bounding boxes are world-space metres. Dates use YYYY-MM-DD.
Optional cranes have id, xy, radius and t_in/t_out (null means no time limit).
Optional accept entries give an issue key and a reason.

A part needs an arrival time, a unique ID and an exit at or after arrival.
Missing exits on temporary parts are warnings. Boxes suggest a support where
their bottoms and tops are within 5 cm and their XY overlap exceeds the
tolerance on both axes (default 1 cm), the lower one is of a kind that
carries (footings, piles, columns, posts, beams, joists, slabs and their IFC
classes, or any element marked "carries": true; "carries": false takes one
out) and the upper one rises above it. Furniture, loose decor and rugs on
floors are excluded from this test. Bounding boxes can imply contacts that
the meshes do not have. In seconds, a part landing less than --visible-lead
(0.25 s) before its support is a warning, not an error: while both fly in it
is not seen. In dates every such landing is an error. Same-kind storey order uses the first arrival on
each lower level. Crane reach uses the box centre in XY, at landing, above
--crane-min-z (default 3 m). Equal times and the edge of crane reach are allowed.

JSON reports use blueprint/issues@1. Keys are the first 12 SHA-1 hex digits
of the UTF-8 compact JSON array [check, *sorted_element_ids]. Accepted issues
keep their severity and carry the acceptance reason in data.
"""
import argparse
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from datetime import date, datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import sys


SCHEMA = "blueprint/buildorder@1"
SUPPORT_GAP = 0.05
XY_TOLERANCE = 0.01
CRANE_MIN_Z = 3.0
# A part that lands less than this before what holds it up is not seen as wrong while both fly in (seconds only): six
# frames at 24 fps. On the courtyard 34 of 37 such landings were 0.01-0.22 s early; the three over it are 0.25-0.47 s.
VISIBLE_LEAD = 0.25
FLOORS = {"floor", "slab", "ifcslab", "ifcslabstandardcase", "ifccovering"}
LOOSE = {"furniture", "ifcfurniture", "ifcfurnishingelement", "decor", "rug"}
# What can carry a part landing on it. A wall, a shoji, a ceiling or a plant whose box top meets a beam's underside does
# not hold the beam up (the courtyard's walls are infill fitted after its frame): counting every touching box gave 507
# "support" errors on the courtyard, most of them infill. An element's own "carries": true/false overrides its kind
# (a load-bearing IFC wall, a sill that does carry posts).
CARRIERS = {"footing", "foundation", "pile", "column", "post", "beam", "joist", "slab",
            "ifcfooting", "ifcpile", "ifccolumn", "ifcbeam", "ifcmember", "ifcslab", "ifcslabstandardcase"}


def _expect(condition, message):
    if not condition:
        raise ValueError(message)


def _number(value):
    return type(value) in (int, float) and math.isfinite(value)


def _rows(doc, field, optional=False):
    rows = doc.get(field, [] if optional else None)
    _expect(isinstance(rows, list) and all(isinstance(row, dict) for row in rows),
            f"{field} must be an array of objects")
    return rows


def _times(row, mode, label):
    def parse(field):
        _expect(field in row, f"{label} is missing {field}")
        raw = row[field]
        if raw is None:
            return None
        if mode == "seconds" and _number(raw):
            return raw
        if mode == "date" and isinstance(raw, str):
            try:
                parsed = date.fromisoformat(raw)
                if parsed.isoformat() == raw:
                    return parsed
            except ValueError:
                pass
        raise ValueError(f"{label} has an invalid {field} for {mode}")

    return parse("t_in"), parse("t_out")


def supports(elements, tolerance=XY_TOLERANCE):
    """For each element (a dict with kind, bbox and optionally carries), the indices of the elements it rests on: the
    rule of the support check, without the times. A film uses it to land nothing before what holds it up."""
    order = sorted(range(len(elements)), key=lambda i: elements[i]["bbox"][5])
    tops = [elements[i]["bbox"][5] for i in order]
    out = []
    for e in elements:
        x0, y0, z0, x1, y1, z1 = e["bbox"]
        kind = e["kind"].casefold()
        below = []
        for j in order[bisect_left(tops, z0 - SUPPORT_GAP):bisect_right(tops, z0 + SUPPORT_GAP)]:
            s = elements[j]
            skind = s["kind"].casefold()
            if s is e or (kind in LOOSE and skind in FLOORS):
                continue
            if not s.get("carries", skind in CARRIERS) or z1 <= s["bbox"][5]:
                continue  # it cannot hold anything up, or the part does not stand above it
            sx0, sy0, _, sx1, sy1, _ = s["bbox"]
            if min(x1, sx1) - max(x0, sx0) > tolerance and min(y1, sy1) - max(y0, sy0) > tolerance:
                below.append(j)
        out.append(below)
    return out


def check(doc, crane_min_z=CRANE_MIN_Z, tolerance=XY_TOLERANCE, visible_lead=VISIBLE_LEAD):
    """Return all findings, including accepted ones."""
    _expect(isinstance(doc, dict) and doc.get("schema") == SCHEMA, f"expected schema {SCHEMA}")
    _expect(isinstance(doc.get("source"), str), "source must be a string")
    mode = doc.get("time")
    _expect(mode in ("seconds", "date"), "time must be seconds or date")
    _expect(_number(crane_min_z), "crane minimum z must be finite")
    _expect(_number(tolerance) and tolerance >= 0, "tolerance must be finite and non-negative")
    accepted = {}
    for row in _rows(doc, "accept", optional=True):
        _expect(all(isinstance(row.get(k), str) and row[k].strip() for k in ("key", "reason")),
                "accept entries need a key and reason")
        accepted[row["key"]] = row["reason"]

    issues = []

    def issue(name, severity, message, *ids, **data):
        ids = sorted(ids)
        content = json.dumps([name, *ids], ensure_ascii=False, separators=(",", ":"))
        key = hashlib.sha1(content.encode("utf-8")).hexdigest()[:12]
        data["ids"] = ids
        if key in accepted:
            data["accepted"] = True
            data["reason"] = accepted[key]
        issues.append(dict(key=key, check=name, severity=severity, message=message, data=data))

    elements = _rows(doc, "elements")
    scheduled = []
    for i, e in enumerate(elements):
        label = f"elements[{i}]"
        _expect(all(isinstance(e.get(k), str) for k in ("id", "name", "kind")) and e["id"] and e["kind"],
                f"{label} needs string id, name and kind")
        eid = e["id"]
        for field in ("storey", "stage"):
            _expect(field in e and (e[field] is None or isinstance(e[field], str)),
                    f"{label}.{field} must be a string or null")
        _expect("level" in e and (e["level"] is None or type(e["level"]) is int),
                f"{label}.level must be an integer or null")
        _expect(type(e.get("temporary")) is bool, f"{label}.temporary must be a boolean")
        box = e.get("bbox")
        _expect(isinstance(box, list) and len(box) == 6 and all(map(_number, box))
                and all(lo <= hi for lo, hi in zip(box[:3], box[3:])),
                f"{label}.bbox must have six finite coordinates with minima before maxima")
        start, end = _times(e, mode, label)
        if start is None:
            issue("unscheduled", "error", f"{eid} has no arrival time", eid)
        else:
            scheduled.append((e, start, e["kind"].casefold()))
            if end is not None and end < start:
                issue("out_before_in", "error", f"{eid} exits at {e['t_out']} before arriving at {e['t_in']}",
                      eid, t_in=e["t_in"], t_out=e["t_out"])
        if e["temporary"] and end is None:
            issue("temporary_not_removed", "warning", f"{eid} has no removal time", eid)

    for eid, count in Counter(e["id"] for e in elements).items():
        if count > 1:
            issue("duplicate_id", "error", f"{eid} occurs {count} times", eid, count=count)

    cranes = []
    for i, crane in enumerate(_rows(doc, "cranes", optional=True)):
        label = f"cranes[{i}]"
        xy, radius = crane.get("xy"), crane.get("radius")
        _expect(isinstance(crane.get("id"), str) and crane["id"], f"{label} needs a string id")
        _expect(isinstance(xy, list) and len(xy) == 2 and all(map(_number, xy)),
                f"{label}.xy must have two finite coordinates")
        _expect(_number(radius) and radius >= 0, f"{label}.radius must be finite and non-negative")
        start, end = _times(crane, mode, label)
        _expect(start is None or end is None or start <= end, f"{label} exits before it arrives")
        cranes.append((xy, radius, start, end))

    rests_on = supports([e for e, _, _ in scheduled], tolerance)
    earliest = defaultdict(dict)
    for e, start, kind in scheduled:
        if e["level"] is not None:
            levels = earliest[kind]
            level = e["level"]
            if level not in levels or (start, e["id"]) < (levels[level][1], levels[level][0]["id"]):
                levels[level] = (e, start)

    for (e, start, kind), below in zip(scheduled, rests_on):
        x0, y0, z0, x1, y1, _ = e["bbox"]
        eid = e["id"]
        for j in below:
            support, support_start, _ = scheduled[j]
            if support_start <= start:
                continue
            sid = support["id"]
            seen = mode == "date" or support_start - start >= visible_lead
            issue("support", "error" if seen else "warning",
                  f"{eid} lands at {e['t_in']} before support {sid} at {support['t_in']}",
                  eid, sid, element=eid, support=sid, t_in=e["t_in"], support_t_in=support["t_in"])

        level = e["level"]
        if level is not None:
            for lower, (first, first_start) in sorted(earliest[kind].items()):
                if lower < level and start < first_start:
                    issue("storey_order", "warning",
                          f"{eid} (level {level}) lands at {e['t_in']} before the first {kind} "
                          f"on level {lower}, {first['id']} at {first['t_in']}",
                          eid, first["id"], element=eid, level=level, lower_level=lower,
                          t_in=e["t_in"], lower_t_in=first["t_in"])

        if cranes and z0 > crane_min_z:
            x, y = x0 / 2 + x1 / 2, y0 / 2 + y1 / 2
            if not any((a is None or a <= start) and (b is None or start <= b)
                       and math.hypot(x - cx, y - cy) <= radius for (cx, cy), radius, a, b in cranes):
                issue("crane_reach", "warning", f"{eid} lands at {e['t_in']} outside active crane reach",
                      eid, t_in=e["t_in"], xy=[x, y], zmin=z0)

    return issues


def export(objects, t_in_of, path, t_out_of=None, kind_of=None, level_of=None, source="Blender"):
    """Write the rest-pose schedule in seconds to an absolute path.

    Pass objects or (object, stage) pairs. Callbacks take the object. With no
    callbacks for kind or level, use the object's tags, then stage/type for
    kind. Storey and temporary are optional object tags. Plain empties have
    point bounds; collection instances enclose the geometry they instance.
    """
    path = Path(path)
    _expect(path.is_absolute(), "build order output path must be absolute")
    items = [item if isinstance(item, tuple) else (item, item.get("stage")) for item in objects]
    elements = []
    for (o, stage), bbox in zip(items, world_boxes([o for o, _ in items])):
        elements.append(dict(id=o.name, name=o.name, stage=stage, bbox=bbox,
                             kind=kind_of(o) if kind_of else o.get("kind", stage or o.type.lower()),
                             level=level_of(o) if level_of else o.get("level"), storey=o.get("storey"),
                             t_in=t_in_of(o), t_out=t_out_of(o) if t_out_of else None,
                             temporary=bool(o.get("temporary", False))))
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as stream:
        json.dump(dict(schema=SCHEMA, source=source, time="seconds", elements=elements), stream,
                  ensure_ascii=False, allow_nan=False, indent=2)
        stream.write("\n")


def world_boxes(objects):
    """[xmin, ymin, zmin, xmax, ymax, zmax] in metres of each Blender object where it stands now (its rest pose before
    any keying). Plain empties have point bounds; collection instances enclose the geometry they instance."""
    import bpy
    from mathutils import Matrix, Vector

    bpy.context.view_layer.update()
    depsgraph = bpy.context.evaluated_depsgraph_get()
    metres = bpy.context.scene.unit_settings.scale_length

    def corners(o, matrix):
        collection = o.instance_collection
        if o.instance_type == "COLLECTION" and collection is not None:
            offset = Matrix.Translation(-collection.instance_offset)
            for child in list(collection.all_objects):
                if child.type != "EMPTY" or child.instance_type == "COLLECTION":
                    yield from corners(child, matrix @ offset @ child.matrix_world)
        else:
            box = [tuple(c) for c in o.bound_box]
            if all(c == (-1.0, -1.0, -1.0) for c in box):
                yield matrix.translation
            else:
                yield from (matrix @ Vector(c) for c in box)

    boxes = []
    for o in objects:
        evaluated = o.evaluated_get(depsgraph)
        points = list(corners(evaluated, evaluated.matrix_world)) or [evaluated.matrix_world.translation]
        axes = list(zip(*points))
        boxes.append([measure(axis) * metres for measure in (min, max) for axis in axes])
    return boxes


class Parser(argparse.ArgumentParser):
    def error(self, message):
        self.exit(2, f"error: {message}\n")


def _selftest():
    def part(eid, kind, t, z0, z1, **kw):
        e = dict(id=eid, name=eid, kind=kind, storey=None, level=None, stage=None,
                 t_in=t, t_out=None, temporary=False, bbox=[0, 0, z0, 1, 1, z1])
        e.update(kw)
        return e

    doc = dict(schema=SCHEMA, source="selftest", time="seconds", elements=[
        part("base", "slab", 5, 0, 1),
        part("column", "column", 3, 1, 3, level=0),
        part("upper", "column", 2, 4, 5, level=1),
        part("tie", "beam", 5, 1, 2),
        part("seat", "IfcFurniture", 2, 1, 1.4),
        part("post", "prop", None, 10, 11, temporary=True),
        part("hoist", "hoist", 4, 20, 21, t_out=3),
        part("hoist", "hoist", 4, 30, 31),
    ], cranes=[dict(id="c", xy=[0, 0], radius=1, t_in=3, t_out=4)])
    issues = check(doc)
    assert Counter(i["check"] for i in issues) == {
        "support": 1, "storey_order": 1, "unscheduled": 1, "temporary_not_removed": 1,
        "out_before_in": 1, "duplicate_id": 1, "crane_reach": 1,
    }, issues
    support = next(i for i in issues if i["check"] == "support")
    assert support["data"]["ids"] == ["base", "column"], support
    doc["accept"] = [dict(key=support["key"], reason="Preassembled")]
    doc["elements"].reverse()
    assert next(i for i in check(doc) if i["key"] == support["key"])["data"]["accepted"]
    doc = dict(schema=SCHEMA, source="selftest", time="date", elements=[
        part("a", "slab", "2026-10-02", 0, 1), part("b", "wall", "2026-10-01", 1.05, 2),
        part("c", "wall", "2026-10-01", 1, 2, bbox=[1, 0, 1, 2, 1, 2]),
    ])
    assert [i["check"] for i in check(doc)] == ["support"]
    # A wall is not a support unless marked so; a support landing 0.1 s late is a warning, 0.5 s late an error.
    doc = dict(schema=SCHEMA, source="selftest", time="seconds", elements=[
        part("infill", "wall", 4, 0, 2), part("beam", "beam", 3, 2, 2.3),
        part("sill", "wall", 4, 10, 11, carries=True), part("post", "column", 3.9, 11, 13),
        part("joist", "joist", 3.5, 20, 21), part("board", "floor", 3.0, 21, 21.1),
    ])
    found = {tuple(i["data"]["ids"]): i["severity"] for i in check(doc)}
    assert found == {("post", "sill"): "warning", ("board", "joist"): "error"}, found
    return 0


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    parser = Parser(description=__doc__.splitlines()[0])
    parser.add_argument("--selftest", action="store_true")
    commands = parser.add_subparsers(dest="command")
    command = commands.add_parser("check", help="check a schedule JSON file")
    command.add_argument("file", type=Path)
    command.add_argument("--format", choices=("table", "json"), default="table")
    command.add_argument("--crane-min-z", type=float, default=CRANE_MIN_Z)
    command.add_argument("--tolerance", type=float, default=XY_TOLERANCE, help="minimum XY overlap in metres")
    command.add_argument("--visible-lead", type=float, default=VISIBLE_LEAD,
                         help="seconds early a part must land on screen before its support for an error (else a warning)")
    try:
        args = parser.parse_args(argv)
        if args.selftest and args.command is None:
            _selftest()
            print("buildorder selftest: OK")
            return 0
        if args.command != "check" or args.selftest:
            parser.error("use check <file.json> or --selftest")
    except SystemExit as exc:
        return exc.code

    try:
        with args.file.open(encoding="utf-8-sig") as stream:
            issues = check(json.load(stream), args.crane_min_z, args.tolerance, args.visible_lead)
    except (OSError, ValueError, OverflowError, RecursionError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    if args.format == "json":
        print(json.dumps(dict(schema="blueprint/issues@1", source="buildorder",
                              generated=datetime.now(timezone.utc).isoformat(), issues=issues), ensure_ascii=False))
    else:
        print(f"{'KEY':12}  {'RESULT':8}  {'CHECK':21}  MESSAGE")
        for i in issues:
            data = i["data"]
            status = "accepted" if data.get("accepted") else i["severity"]
            reason = f" (accepted: {data['reason']})" if data.get("accepted") else ""
            print(f"{i['key']:12}  {status:8}  {i['check']:21}  {i['message']}{reason}")
        counts = Counter("accepted" if i["data"].get("accepted") else i["severity"] for i in issues)
        print(f"{counts['error']} errors, {counts['warning']} warnings, {counts['accepted']} accepted")
    return int(any(i["severity"] == "error" and not i["data"].get("accepted") for i in issues))


if __name__ == "__main__":
    sys.exit(main())
