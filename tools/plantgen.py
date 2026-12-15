"""A species the library lacks, made from ProcThreeTree's presets: 1,362 plants (trees, shrubs, grasses, flowers,
ferns, bamboo), 25 rocks and 54 scenery pieces, each a seed and a set of numbers, so the same species comes out as
different individuals (https://github.com/SamG-Coder/ProcThreeTree, MIT; the bark and leaf maps are generated, not
scanned). It searches the catalog, writes the model as a `.blend` and adds it to a park library's manifest, which
`houses/park/build.py` and any scene script read.

    python tools/plantgen.py setup                       # once: the generator into ~/.blueprint/treegen
    python tools/plantgen.py find zelkova                # every word in the name, botanical name or a tag
    python tools/plantgen.py find korea shrub
    python tools/plantgen.py add 느티나무 --preset "Japanese Zelkova" --leaf "#3f6b2a" --tips "#6f9a3c"
    python tools/plantgen.py add 경관석 --preset "Granite Boulder" --group rocks --profile closeup
    python tools/plantgen.py --selftest

`add` writes `<library>/lod/<preset>-<profile>-s<seed>.blend` and the manifest entry `<group>.<key>` (`--group`
species, shrubs or rocks; the key is the name the drawing's quantity table uses). It does not replace an entry that
is there (`--replace` does): a scanned model already chosen for a species is the better one close to the camera.

What to ask for:
- `--profile game` (default) is the mesh thinned to 12 %, about 20,000 triangles a tree: trees and shrubs that are
  planted by the hundred. `--profile closeup` is the whole mesh (250,000-300,000 a tree, 100,000-235,000 a shrub):
  the one or two plants beside the camera. Measured 2026-12-15: 1,000 trees and 3,000 shrubs and grasses of 20
  game-profile models render at 1080p in 1.6 GB of GPU memory, because every plant shares its model's mesh.
- A deciduous preset can come in its autumn colour (Japanese Zelkova does): give `--leaf` and `--tips` for the
  season. `--habit winter` is the bare tree, `snow` the snowed one; `find` lists each preset's habits.
- `--resolution 2048` for the maps of a close plant (512 otherwise; the file grows from 4 MB to 60 MB).
- Any other recipe value as `--set name=value` (density, height, leafSize: ProcThreeTree's `src/rules.js`).

What it is not: the bark reads as drawn and conifer needles as flat sprays at arm's length, so a plant the camera
stops in front of comes from a scan (Poly Haven) when one exists. Some presets are flat cards (Japanese Forest
Grass, Kuma Bamboo: 6 triangles) and some are small (River Basalt is a 7 cm pebble): `add` prints the triangles and
the size, and refuses a model under `--min-tris` (default 200) unless `--allow-cards` is given. The browser preview
(`webpreview.py`) shows these plants' colours wrongly and stalls on a thousand of them (2026-12-15): approve
planting on Cycles stills.

Needs Node 20+, git and Blender (`BLENDER`, else `blender` on the PATH, else the Windows default path).
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
HOME = os.environ.get("BLUEPRINT_TREEGEN") or os.path.join(os.path.expanduser("~"), ".blueprint", "treegen")
REPO = os.path.join(HOME, "repo")
SOURCE = "https://github.com/SamG-Coder/ProcThreeTree"
COMMIT = "f0577bbaba9b1fcd3c9d52179bfc8e674b34e97a"  # v2.14.0 as of 2026-12-15, the one measured above
LIBRARY = os.path.join(os.path.expanduser("~"), ".blueprint", "park-library")

try:
    import bpy  # inside Blender this file turns one .ptt into a .blend
except ImportError:
    bpy = None


def in_blender(src, dst):
    import importlib.util
    from mathutils import Vector

    spec = importlib.util.spec_from_file_location("treegen", os.path.join(REPO, "plugins", "blender", "treegen.py"))
    treegen = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(treegen)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    with open(src, "rb") as f:
        root = treegen.grow(f.read())
    meshes = [o for o in root.children if o.type == "MESH"]
    pts = [o.matrix_world @ Vector(b) for o in meshes for b in o.bound_box]
    tris = 0
    for o in meshes:
        o.data.calc_loop_triangles()
        tris += len(o.data.loop_triangles)
    info = {
        "object_names": [root.name] + [o.name for o in meshes],
        "native_height_m": round(max(p.z for p in pts) - min(p.z for p in pts), 4),
        "native_crown_m": round(max(max(p.x for p in pts) - min(p.x for p in pts),
                                    max(p.y for p in pts) - min(p.y for p in pts)), 4),
        "tris_lod": tris,
        "maps_px": max(i.size[0] for i in bpy.data.images) if bpy.data.images else 0,
    }
    bpy.ops.wm.save_as_mainfile(filepath=os.path.abspath(dst), compress=True)
    print("PLANTGEN " + json.dumps(info), flush=True)


def run(cmd, **kw):
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", **kw)
    if r.returncode:
        sys.exit(f"plantgen: {os.path.basename(str(cmd[0]))} failed ({r.returncode})\n{(r.stderr or r.stdout)[-1500:]}")
    return r.stdout


def need_repo():
    if not os.path.exists(os.path.join(REPO, "node_modules", "three")):
        sys.exit(f"plantgen: the generator is not in {REPO}; run `python tools/plantgen.py setup` once")


def node(*args):
    need_repo()
    return run(["node", os.path.join(HERE, "plantgen.mjs"), REPO, *args])


def blender_exe():
    exe = os.environ.get("BLENDER") or shutil.which("blender") or r"C:\Program Files\blender 5.3\blender.exe"
    if not os.path.exists(exe):
        sys.exit("plantgen: Blender not found; set BLENDER to its path")
    return exe


def setup():
    os.makedirs(HOME, exist_ok=True)
    if not os.path.exists(os.path.join(REPO, ".git")):
        run(["git", "clone", "--quiet", SOURCE + ".git", REPO])
    run(["git", "-C", REPO, "fetch", "--quiet", "origin", COMMIT])
    run(["git", "-C", REPO, "checkout", "--quiet", "--detach", COMMIT])
    # the dependencies' install scripts are not needed to generate (three and fflate are plain JavaScript)
    run(["npm.cmd" if os.name == "nt" else "npm", "ci", "--ignore-scripts", "--no-audit", "--no-fund"], cwd=REPO)
    print(f"plantgen: ProcThreeTree {COMMIT[:8]} in {REPO}")


def find(words):
    return json.loads(node("find", *words))


def make(recipe, dst_blend):
    """One preset as a .blend; returns what Blender measured."""
    with tempfile.TemporaryDirectory(prefix="plantgen_") as tmp:
        rj, ptt = os.path.join(tmp, "recipe.json"), os.path.join(tmp, "model.ptt")
        with open(rj, "w", encoding="utf-8") as f:
            json.dump(recipe, f)
        node("make", rj, ptt)
        os.makedirs(os.path.dirname(os.path.abspath(dst_blend)), exist_ok=True)
        out = run([blender_exe(), "-b", "--factory-startup", "--python-exit-code", "1", "-P", os.path.abspath(__file__),
                   "--", "--to-blend", ptt, os.path.abspath(dst_blend)])
    return json.loads(next(l for l in out.splitlines() if l.startswith("PLANTGEN "))[9:])


def value(text):
    try:
        return json.loads(text)
    except ValueError:
        return text


def add(a):
    names = {r["name"]: r for r in find([a.preset])}
    if a.preset not in names:
        sys.exit(f"plantgen: no preset named {a.preset!r}; close ones: {', '.join(sorted(names)[:12]) or 'none'}")
    rec = names[a.preset]
    if a.habit and a.habit not in (rec.get("variants") or []):
        sys.exit(f"plantgen: {a.preset} has no habit {a.habit!r}; it has {', '.join(rec.get('variants') or [])}")
    manifest_path = os.path.join(a.library, "manifest.json")
    manifest = {}
    if os.path.exists(manifest_path):
        with open(manifest_path, encoding="utf-8") as f:
            manifest = json.load(f)
    group = manifest.setdefault(a.group, {})
    if a.key in group and not a.replace:
        sys.exit(f"plantgen: {a.group}.{a.key} is already in {manifest_path} ({group[a.key].get('asset_id')}); --replace to change it")
    recipe = {"species": a.preset, "seed": a.seed, "profile": a.profile}
    for k in ("leaf", "tips", "habit", "resolution"):
        if getattr(a, k) is not None:
            recipe[k] = getattr(a, k)
    if a.resolution is not None:
        recipe["barkResolution"] = a.resolution
    for item in a.set or []:
        k, _, v = item.partition("=")
        recipe[k] = value(v)
    slug = re.sub(r"[^a-z0-9]+", "-", a.preset.lower()).strip("-")
    extra = "".join(f"-{re.sub(r'[^a-z0-9]+', '', str(recipe[k]).lower())}" for k in ("habit", "leaf") if k in recipe)
    blend = os.path.join(a.library, "lod", f"{slug}-{a.profile}-s{a.seed}{extra}.blend")
    info = make(recipe, blend)
    if info["tris_lod"] < a.min_tris and not a.allow_cards:
        os.remove(blend)
        sys.exit(f"plantgen: {a.preset} is {info['tris_lod']} triangles (a flat card); choose another preset or give --allow-cards")
    group[a.key] = {
        "lod": blend, **info,
        "material_notes": f"ProcThreeTree preset {a.preset} ({rec.get('botanical')}), generated maps; recipe {json.dumps(recipe, ensure_ascii=False)}",
        "asset_id": f"procthreetree:{a.preset}", "source_url": SOURCE, "licence": "MIT",
    }
    with open(manifest_path, "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=1)
    licences = os.path.join(a.library, "LICENCES.md")
    line = f"| procthreetree:{a.preset} | SamG-Coder and contributors | MIT | {SOURCE} (commit {COMMIT[:8]}) | generated |"
    old = open(licences, encoding="utf-8").read() if os.path.exists(licences) else ""
    if line not in old:
        with open(licences, "a", encoding="utf-8") as f:
            f.write(("" if old.endswith("\n") or not old else "\n") + line + "\n")
    print(f"plantgen: {a.group}.{a.key} = {a.preset} ({a.profile}): {info['tris_lod']} triangles, "
          f"{info['native_height_m']:.2f} m high, {info['native_crown_m']:.2f} m wide, maps {info['maps_px']} px -> {blend}")


def selftest():
    hits = find(["zelkova"])
    assert any(r["name"] == "Japanese Zelkova" and r["kind"] == "tree" for r in hits), hits
    assert find(["granite", "rock"])[0]["kind"] == "rock"
    assert not find(["no-such-plant-xyz"])
    with tempfile.TemporaryDirectory(prefix="plantgen_test_") as lib:
        ns = dict(library=lib, group="species", seed=1, profile="game", leaf="#3f6b2a", tips=None, habit=None,
                  resolution=None, set=None, replace=False, min_tris=200, allow_cards=False)
        add(argparse.Namespace(key="느티나무", preset="Japanese Zelkova", **ns))
        add(argparse.Namespace(key="경관석", preset="Granite Boulder", **{**ns, "group": "rocks", "leaf": None}))
        with open(os.path.join(lib, "manifest.json"), encoding="utf-8") as f:
            m = json.load(f)
        tree, rock = m["species"]["느티나무"], m["rocks"]["경관석"]
        assert os.path.exists(tree["lod"]) and os.path.exists(rock["lod"])
        assert 5000 < tree["tris_lod"] < 60000 and 5 < tree["native_height_m"] < 30, tree
        assert rock["native_height_m"] < 5 and tree["maps_px"] == 512, (rock, tree)
        assert open(os.path.join(lib, "LICENCES.md"), encoding="utf-8").read().count("MIT") == 2
        try:  # an entry that is there stays
            add(argparse.Namespace(key="느티나무", preset="Japanese Zelkova", **ns))
            raise AssertionError("replaced an existing entry")
        except SystemExit as e:
            assert "already" in str(e), e
        try:  # a flat card is refused
            add(argparse.Namespace(key="조릿대", preset="Kuma Bamboo", **{**ns, "group": "shrubs", "leaf": None}))
            raise AssertionError("accepted a card")
        except SystemExit as e:
            assert "flat card" in str(e), e
    print("plantgen selftest ok")


if __name__ == "__main__":
    if bpy is not None:
        i = sys.argv.index("--to-blend")
        in_blender(sys.argv[i + 1], sys.argv[i + 2])
        sys.exit(0)
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    if "--selftest" in sys.argv:
        selftest()
        sys.exit(0)
    ap = argparse.ArgumentParser(prog="plantgen.py", description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("setup", help="fetch the generator")
    f = sub.add_parser("find", help="search the catalog")
    f.add_argument("words", nargs="+")
    f.add_argument("--json", action="store_true")
    p = sub.add_parser("add", help="make one preset and add it to a library's manifest")
    p.add_argument("key", help="the name in the manifest: the species as the drawing writes it")
    p.add_argument("--preset", required=True, help="the catalog name, from find")
    p.add_argument("--group", default="species", choices=["species", "shrubs", "rocks"])
    p.add_argument("--profile", default="game", choices=["game", "closeup"])
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--leaf", help="leaf colour, #rrggbb")
    p.add_argument("--tips", help="young leaf colour, #rrggbb")
    p.add_argument("--habit", help="a variant find lists: winter, snow, sapling, old ...")
    p.add_argument("--resolution", type=int, choices=[512, 1024, 2048], help="map size (512)")
    p.add_argument("--set", action="append", metavar="NAME=VALUE", help="any other recipe value")
    p.add_argument("--library", default=LIBRARY, help="the folder of manifest.json (default ~/.blueprint/park-library)")
    p.add_argument("--replace", action="store_true", help="replace an entry that is there")
    p.add_argument("--min-tris", type=int, default=200)
    p.add_argument("--allow-cards", action="store_true")
    a = ap.parse_args()
    if a.cmd == "setup":
        setup()
    elif a.cmd == "find":
        hits = find(a.words)
        if a.json:
            print(json.dumps(hits, ensure_ascii=False))
        else:
            for r in hits[:60]:
                print(f"{r['name']} | {r['botanical']} | {r['kind']} | {r['height_m']} m | {', '.join(r.get('variants') or [])}")
            print(f"{len(hits)} presets" + (" (first 60 shown)" if len(hits) > 60 else ""))
    else:
        add(a)
