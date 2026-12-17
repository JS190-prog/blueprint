"""Download what the old-town alley uses into $BLUEPRINT_ASSETS (default ~/.blueprint/polyhaven) and merge it into
assets.json: Poly Haven scans and props (CC0) and two Korean display fonts (OFL, with their licences). What is on disk is skipped.

Run: python houses/alley/fetch_assets.py
"""
import json
import os
import urllib.request

ROOT = os.environ.get("BLUEPRINT_ASSETS", os.path.join(os.path.expanduser("~"), ".blueprint", "polyhaven"))
UA = {"User-Agent": "blueprint-asset-fetch"}
TEXTURES = ["factory_brick", "brick_wall_11", "grey_plaster_02", "worn_plaster_wall", "concrete_wall_007", "dirty_concrete",
            "concrete_floor_worn_001", "cracked_concrete_02", "old_planks_02", "weathered_planks", "dark_wooden_planks", "rough_wood",
            "green_metal_rust", "rusty_painted_metal", "rusty_metal_04", "hessian_230", "grey_roof_tiles_02"]
MODELS = ["planter_pot_clay", "potted_plant_01", "potted_plant_02", "potted_plant_04", "anthurium_botany_01", "calathea_orbifolia_01",
          "periwinkle_plant", "nettle_plant", "weed_plant_02", "plastic_crate_03", "wooden_crate_01", "wooden_stool_01", "wicker_basket_01",
          "food_apple_01", "lemon", "wine_bottles_01", "russian_food_cans_01", "long_life_food", "cardboard_box_01", "metal_jug", "ceramic_pot",
          "wooden_broom", "wooden_bucket_01", "watering_can_metal_01", "small_lpg_tank"]
HDRI = "kloofendal_overcast_puresky"
FONTS = {"BlackHanSans-Regular.ttf": "blackhansans", "DoHyeon-Regular.ttf": "dohyeon"}


def get(url, path):
    if os.path.exists(path) and os.path.getsize(path) > 0:
        return path
    os.makedirs(os.path.dirname(path), exist_ok=True)
    data = urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=180).read()
    with open(path + ".part", "wb") as f:
        f.write(data)
    os.replace(path + ".part", path)
    return path


def api(kind, i):
    return json.loads(urllib.request.urlopen(urllib.request.Request(f"https://api.polyhaven.com/{kind}/{i}", headers=UA), timeout=60).read())


path = os.path.join(ROOT, "assets.json")
meta = json.load(open(path, encoding="utf-8")) if os.path.exists(path) else {}
for i in TEXTURES:
    if isinstance(meta.get(i), dict) and "diff" in meta[i]:
        continue
    f, out = api("files", i), {}
    for key, name in (("Diffuse", "diff"), ("nor_gl", "nor"), ("Rough", "rough"), ("Displacement", "disp")):
        if key in f and "2k" in f[key]:
            u = f[key]["2k"].get("jpg", f[key]["2k"].get("png"))["url"]
            out[name] = get(u, os.path.join(ROOT, i, name + os.path.splitext(u)[1]))
    out["dims_mm"] = api("info", i).get("dimensions")
    meta[i] = out
    print("texture", i, out["dims_mm"])
for i in MODELS:
    if isinstance(meta.get(i), str) and os.path.exists(meta[i]):
        continue
    f = api("files", i)["gltf"]["2k"]["gltf"]
    for rel, inc in f.get("include", {}).items():
        get(inc["url"], os.path.join(ROOT, i, rel))
    meta[i] = get(f["url"], os.path.join(ROOT, i, os.path.basename(f["url"])))
    print("model", i)
if HDRI not in meta:
    u = api("files", HDRI)["hdri"]["4k"]["hdr"]["url"]
    meta[HDRI] = get(u, os.path.join(ROOT, HDRI, os.path.basename(u)))
    print("sky", HDRI)
for name, folder in FONTS.items():
    base = "https://raw.githubusercontent.com/google/fonts/main/ofl/" + folder
    meta["font_" + folder] = get(f"{base}/{name}", os.path.join(ROOT, "fonts", name))
    get(f"{base}/OFL.txt", os.path.join(ROOT, "fonts", folder + "-OFL.txt"))
with open(path + ".part", "w", encoding="utf-8") as f:
    json.dump(meta, f, indent=1)
os.replace(path + ".part", path)
print("done", len(meta), "entries")
