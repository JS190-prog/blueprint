# /// script
# requires-python = ">=3.10"
# dependencies = ["ifcopenshell>=0.8.4,<0.9", "numpy"]
# ///
"""Read IFC storeys, element geometry and construction dates.

  uv run tools/ifc_read.py summary model.ifc
  uv run tools/ifc_read.py export model.ifc --out <absolute directory> [--recentre auto|off|x,y]
  uv run tools/ifc_read.py --selftest

Meshes use engineering world coordinates in metres. CRS metadata is reported
separately; map conversion is not baked into the vertices. Auto recenter uses
the lower-left mesh bound; add the recorded XY offset to recover world XY.
Read meshes.npz with allow_pickle=False: v0/f0, v1/f1, ... are indexed by
each elements.json record's mesh_index. Vertices are float64, triangles int32.
Feature elements (openings and other modifiers) are resolved by IFC geometry,
and do not get separate meshes. Missing meshes are reported as findings.
Without a schedule the estimated order gives each part two seconds.
"""
import argparse
from collections import Counter, defaultdict
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import re
import sys

import ifcopenshell
import ifcopenshell.geom
from ifcopenshell.util import element, geolocation, placement, unit
import numpy as np


# Ordered within a storey. The next storey's slab follows the lower structure.
STAGES = (
    (("IfcFooting", "IfcPile", "IfcDeepFoundation"), "foundation"),
    (("IfcSlab",), "floor"),
    (("IfcColumn",), "frame"),
    (("IfcBeam", "IfcMember"), "frame"),
    (("IfcWall", "IfcCurtainWall"), "walls"),
    (("IfcStair", "IfcStairFlight", "IfcRamp", "IfcRampFlight"), "frame"),
    (("IfcRoof",), "roof"),
    (("IfcWindow", "IfcDoor"), "shoji"),
    (("IfcCovering", "IfcRailing"), "floor"),
    (("IfcFurnishingElement",), "furniture"),
)
ORDER_FIELDS = ("id", "name", "kind", "storey", "level", "bbox", "t_in", "t_out", "temporary", "stage")


def entities(model, kind):
    try:
        return model.by_type(kind)
    except RuntimeError:  # A class absent from the file schema (e.g. IfcTaskTime in IFC2X3).
        return ()


def metres_per_unit(model):
    if unit.get_project_unit(model, "LENGTHUNIT") is None:
        raise ValueError("IFC project has no length unit")
    scale = unit.calculate_unit_scale(model)
    if not math.isfinite(scale) or scale <= 0:
        raise ValueError("IFC project has an invalid length unit")
    return scale


def storeys(model, scale):
    rows = []
    for storey in model.by_type("IfcBuildingStorey"):
        elevation = storey.Elevation
        origin = storey.ObjectPlacement
        if elevation is None and origin and origin.is_a("IfcLocalPlacement"):
            elevation = float(placement.get_local_placement(origin)[2, 3])
        rows.append({"id": storey.GlobalId, "name": storey.Name,
                     "elevation_m": elevation * scale if elevation is not None else None})
    rows.sort(key=lambda row: (row["elevation_m"] is None, row["elevation_m"] or 0, row["id"]))
    for index, row in enumerate(rows):
        row["index"] = index
    return rows


def georeference(model):
    conversions = []
    for operation in entities(model, "IfcMapConversion"):
        values = operation.get_info()
        for key in ("id", "SourceCRS", "TargetCRS"):
            values.pop(key, None)
        crs = operation.TargetCRS
        values["target_crs"] = crs.Name
        values["map_unit"] = unit.get_full_unit_name(crs.MapUnit) if crs.MapUnit else None
        conversions.append(values)
    parameters = geolocation.get_helmert_transformation_parameters(model)
    sites = [{"name": site.Name, "latitude": site.RefLatitude, "longitude": site.RefLongitude,
              "elevation": site.RefElevation} for site in model.by_type("IfcSite")
             if any(value is not None for value in (site.RefLatitude, site.RefLongitude, site.RefElevation))]
    return {"map_conversions": conversions, "helmert": parameters._asdict() if parameters else None,
            "sites": sites}


def summary(model):
    scale = metres_per_unit(model)
    return {"schema": model.schema, "length_unit": unit.get_full_unit_name(unit.get_project_unit(model, "LENGTHUNIT")),
            "metres_per_unit": scale, "storeys": storeys(model, scale),
            "element_counts": dict(sorted(Counter(item.is_a() for item in model.by_type("IfcElement")).items())),
            "georeference": georeference(model),
            "work_schedules": len(entities(model, "IfcWorkSchedule")), "tasks": len(entities(model, "IfcTask"))}


def class_order(item, predefined):
    if item.is_a("IfcSlab") and predefined == "BASESLAB":
        return 1, "foundation"
    if item.is_a("IfcSlab") and predefined == "ROOF":
        return 6, "roof"
    if item.is_a("IfcCovering"):
        return 8, {"CEILING": "ceiling", "CLADDING": "walls", "ROOFING": "roof"}.get(predefined, "floor")
    for rank, (classes, stage) in enumerate(STAGES):
        if any(item.is_a(kind) for kind in classes):
            return rank, stage
    return len(STAGES), "misc"


def assigned_tasks(model):
    tasks = defaultdict(list)
    for rel in entities(model, "IfcRelAssignsToProduct"):
        product = rel.RelatingProduct
        if product.is_a("IfcElement"):
            tasks[product.GlobalId].extend(task for task in rel.RelatedObjects if task.is_a("IfcTask"))
    return tasks


def iso_key(value):
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed


def schedule_times(tasks):
    entries, exits = [], []
    temporary = False
    for task in tasks:
        task_time = getattr(task, "TaskTime", None)
        kind = (getattr(task, "PredefinedType", None) or "").upper()
        label = " ".join(filter(None, (kind, task.Name, getattr(task, "ObjectType", None))))
        is_temporary = bool(re.search(r"\btemporar(?:y|ies)\b", label, re.I))
        temporary |= is_temporary
        if task_time is None:
            continue
        start, finish = task_time.ScheduleStart, task_time.ScheduleFinish
        if kind in {"DEMOLITION", "REMOVAL"}:
            if finish or start:
                exits.append(finish or start)
        else:
            if start or finish:
                entries.append(start or finish)
            if is_temporary and finish:
                exits.append(finish)
    return (min(entries, key=iso_key, default=None), max(exits, key=iso_key, default=None), temporary)


def mesh_records(model, info):
    settings = ifcopenshell.geom.settings()
    settings.set("use-world-coords", True)
    levels = {row["id"]: row for row in info["storeys"]}
    records, meshes, findings = [], [], []
    used_ids = set()
    for item in model.by_type("IfcElement"):
        if item.is_a("IfcFeatureElement"):
            continue
        guid = item.GlobalId
        if not guid or guid in used_ids:
            raise ValueError(f"missing or duplicate GlobalId on {item.is_a()} #{item.id()}")
        used_ids.add(guid)
        try:
            shape = ifcopenshell.geom.create_shape(settings, item)
            verts = np.array(shape.geometry.verts, dtype=np.float64).reshape(-1, 3)
            faces = np.array(shape.geometry.faces, dtype=np.int32).reshape(-1, 3)
            if not len(verts) or not len(faces) or not np.isfinite(verts).all():
                raise ValueError("no finite triangle mesh")
        except (RuntimeError, ValueError) as exc:
            finding = f"{item.is_a()} {guid}: {exc}"
            print(f"warning: {finding}", file=sys.stderr)
            findings.append(finding)
            continue
        container = element.get_container(item, ifc_class="IfcBuildingStorey")
        storey = levels.get(container.GlobalId) if container else None
        predefined = element.get_predefined_type(item)
        rank, stage = class_order(item, predefined)
        materials = sorted({m.Name for m in element.get_materials(item) if m.Name})
        scale = info["metres_per_unit"]
        height = getattr(item, "OverallHeight", None)
        # Pset_WallCommon (and the other *Common sets) say whether the element is load-bearing: tools/buildorder.py
        # counts a part as a support by its class, so a load-bearing wall must say so and a non-structural beam must not.
        load = next((p["LoadBearing"] for p in element.get_psets(item).values() if isinstance(p.get("LoadBearing"), bool)),
                    None)
        records.append({"id": guid, "name": item.Name or item.is_a(), "kind": item.is_a(),
                        "predefined_type": predefined, "storey": storey["name"] if storey else None,
                        "level": storey["index"] if storey else None, "materials": materials,
                        "stage": stage, "mesh_index": len(meshes), "rank": rank,
                        "overall_height_m": height * scale if height else None, "carries": load})
        meshes.append((verts, faces))
    return records, meshes, findings


def recentre_arg(value):
    if value in ("auto", "off"):
        return value
    try:
        x, y = map(float, value.split(","))
        if math.isfinite(x) and math.isfinite(y):
            return [x, y]
    except ValueError:
        pass
    raise argparse.ArgumentTypeError("--recentre expects auto, off or x,y in metres")


def geometry_offset(meshes, mode):
    lower = np.min([v.min(axis=0) for v, _ in meshes], axis=0)
    upper = np.max([v.max(axis=0) for v, _ in meshes], axis=0)
    if max(np.abs(lower).max(), np.abs(upper).max()) > 10_000:
        print("warning: IFC coordinates exceed 10 km in metres; use --recentre for Blender XY precision",
              file=sys.stderr)
    if mode == "off":
        return [0.0, 0.0]
    return lower[:2].tolist() if mode == "auto" else mode


def buildorder(records, tasks, date_mode, source):
    ordered = sorted(records, key=lambda row: (row["level"] is None, row["level"] or 0,
                                               row["rank"], row["name"], row["id"]))
    for index, row in enumerate(ordered):
        times = schedule_times(tasks.get(row["id"], ())) if date_mode else (index * 2, None, False)
        row["t_in"], row["t_out"], row["temporary"] = times
    return {"schema": "blueprint/buildorder@1",
            "source": source if date_mode else source + " (derived storey/class order, 2 s per part)",
            "time": "date" if date_mode else "seconds",
            "elements": [{**{key: row[key] for key in ORDER_FIELDS},
                          **({"carries": row["carries"]} if row.get("carries") is not None else {})} for row in ordered]}


def dump_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def export(model, source, out, mode):
    info = summary(model)
    records, meshes, findings = mesh_records(model, info)
    if not meshes:
        print("error: no physical element has a triangle mesh", file=sys.stderr)
        return 1
    offset = geometry_offset(meshes, mode)
    arrays = {}
    for row, (verts, faces) in zip(records, meshes):
        verts[:, :2] -= offset
        row["bbox"] = [*verts.min(axis=0).tolist(), *verts.max(axis=0).tolist()]
        index = row["mesh_index"]
        arrays[f"v{index}"], arrays[f"f{index}"] = verts, faces
    tasks = assigned_tasks(model)
    order = buildorder(records, tasks, bool(info["work_schedules"] or tasks), f"ifc_read {source}")
    for row in records:
        del row["rank"]
    out.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(out / "meshes.npz", **arrays)
    dump_json(out / "elements.json", {"units": "m", "offset": offset,
                                    "offset_note": "Add offset [x, y] to recover IFC engineering world XY in metres.",
                                    "storeys": info["storeys"], "georeference": info["georeference"],
                                    "elements": records, "findings": findings})
    dump_json(out / "buildorder.json", order)
    print(f"wrote {len(records)} elements to {out} ({order['time']}, offset {offset}, {len(findings)} findings)")
    return int(bool(findings))


def selftest():
    from ifcopenshell.api import aggregate, context, geometry, project, root, spatial
    from ifcopenshell.api import unit as units

    model = project.create_file(version="IFC4")
    project_entity = root.create_entity(model, ifc_class="IfcProject")
    units.assign_unit(model, units=[units.add_si_unit(model, unit_type="LENGTHUNIT", prefix="MILLI")])
    model_context = context.add_context(model, context_type="Model")
    project_entity.RepresentationContexts = [model_context]
    body = context.add_context(model, context_type="Model", context_identifier="Body",
                               target_view="MODEL_VIEW", parent=model_context)
    crs = model.create_entity("IfcProjectedCRS", Name="TEST CRS",
                              MapUnit=units.add_si_unit(model, unit_type="LENGTHUNIT"))
    model.create_entity("IfcMapConversion", SourceCRS=model_context, TargetCRS=crs,
                        Eastings=1000000.0, Northings=2000000.0, OrthogonalHeight=0.0, Scale=0.001)
    lower = root.create_entity(model, ifc_class="IfcBuildingStorey", name="Ground")
    upper = root.create_entity(model, ifc_class="IfcBuildingStorey", name="Upper")
    lower.Elevation, upper.Elevation = 0.0, 3000.0
    building = root.create_entity(model, ifc_class="IfcBuilding")
    aggregate.assign_object(model, products=[lower, upper], relating_object=building)

    def part(kind, storey, length, height, z):
        item = root.create_entity(model, ifc_class=kind)
        rep = geometry.add_wall_representation(model, context=body, length=length, height=height, thickness=0.2)
        geometry.assign_representation(model, product=item, representation=rep)
        spatial.assign_container(model, products=[item], relating_structure=storey)
        matrix = np.eye(4)
        matrix[:3, 3] = [200000, -400000, z]
        geometry.edit_object_placement(model, product=item, matrix=matrix)
        return item

    window = part("IfcWindow", lower, 1.2, 1.4, 1)
    wall = part("IfcWall", lower, 4, 3, 0)
    part("IfcColumn", upper, 0.3, 3, 3)
    part("IfcColumn", lower, 0.3, 3, 0)
    slab = part("IfcSlab", lower, 4, 0.2, 0)
    schedule = root.create_entity(model, ifc_class="IfcWorkSchedule", name="Build")
    for kind, item, start, finish in (
        ("CONSTRUCTION", wall, "2026-01-02", "2026-01-03"),
        ("DEMOLITION", wall, "2026-02-01", "2026-02-02"),
    ):
        task = root.create_entity(model, ifc_class="IfcTask", predefined_type=kind, name="Temporary wall")
        rel = root.create_entity(model, ifc_class="IfcRelAssignsToControl")
        rel.RelatingControl, rel.RelatedObjects = schedule, [task]
        task_time = model.create_entity("IfcTaskTime")
        task_time.ScheduleStart, task_time.ScheduleFinish = start, finish
        task.TaskTime = task_time
        rel = root.create_entity(model, ifc_class="IfcRelAssignsToProduct")
        rel.RelatingProduct, rel.RelatedObjects = item, [task]
    info = summary(model)
    assert info["metres_per_unit"] == 0.001 and info["tasks"] == 2 and info["work_schedules"] == 1
    assert info["georeference"]["map_conversions"][0]["Eastings"] == 1000000.0
    assert [(row["name"], row["elevation_m"]) for row in info["storeys"]] == [("Ground", 0), ("Upper", 3)]
    records, meshes, findings = mesh_records(model, info)
    assert len(records) == 5 and not findings
    offset = geometry_offset(meshes, "auto")
    assert np.allclose(offset, [200000, -400000], atol=1e-7, rtol=0)
    for row, (verts, _) in zip(records, meshes):
        verts[:, :2] -= offset
        row["bbox"] = [*verts.min(axis=0).tolist(), *verts.max(axis=0).tolist()]
        if row["id"] == window.GlobalId:
            assert np.allclose(row["bbox"], [0, 0, 1, 1.2, 0.2, 2.4])
    dated = buildorder(records, assigned_tasks(model), True, "selftest")
    timed_wall = next(row for row in dated["elements"] if row["id"] == wall.GlobalId)
    assert timed_wall["t_in"] == "2026-01-02" and timed_wall["t_out"] == "2026-02-02"
    assert timed_wall["temporary"]
    default = buildorder(records, {}, False, "selftest")
    assert [row["kind"] for row in default["elements"]] == [
        "IfcSlab", "IfcColumn", "IfcWall", "IfcWindow", "IfcColumn"]
    assert default["elements"][0]["id"] == slab.GlobalId and default["elements"][-1]["t_in"] == 8
    print("selftest ok: mm to m, 2 storeys, 5 meshes, map conversion, survey offset, 2 task dates and derived order")


def main(argv=None) -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--selftest", action="store_true")
    commands = parser.add_subparsers(dest="command")
    commands.add_parser("summary").add_argument("ifc", type=Path)
    exporter = commands.add_parser("export")
    exporter.add_argument("ifc", type=Path)
    exporter.add_argument("--out", type=Path, required=True)
    exporter.add_argument("--recentre", default="off", type=recentre_arg)
    args = parser.parse_args(argv)
    try:
        if args.selftest:
            if args.command:
                parser.error("--selftest cannot be combined with a command")
            selftest()
            return 0
        if not args.command:
            parser.error("choose summary, export or --selftest")
        if args.command == "export" and not args.out.is_absolute():
            parser.error("--out must be absolute")
        model = ifcopenshell.open(str(args.ifc))
        if args.command == "summary":
            print(json.dumps(summary(model), ensure_ascii=False, indent=2, allow_nan=False))
            return 0
        return export(model, args.ifc, args.out, args.recentre)
    except AssertionError as exc:
        print(f"error: IFC assertion failed {exc}", file=sys.stderr)
        return 1
    except Exception as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
