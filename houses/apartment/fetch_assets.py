"""Download the CC0 assets the apartment scene uses from Poly Haven into ~/.blueprint/polyhaven/<id>/ and merge them
into ~/.blueprint/polyhaven/assets.json (the other houses' entries stay; anything already on disk is skipped).
The town's cars are Kenney's Car Kit (CC0, kenney.nl/assets/car-kit) in kenney_car_kit/.

Models come as glTF 2k with their textures, textures as 2k jpg maps (diffuse, GL normal, roughness), the sky as a 2k HDR.
Run: python houses/apartment/fetch_assets.py
"""
import json
import os
import subprocess
import urllib.request

ROOT = os.environ.get("BLUEPRINT_ASSETS", os.path.join(os.path.expanduser("~"), ".blueprint", "polyhaven"))
UA = {"User-Agent": "plan3d-asset-fetch"}
MODELS = ["modern_arm_chair_01", "mid_century_lounge_chair", "modern_wooden_cabinet", "coffee_table_round_01",
          "modern_ceiling_lamp_01", "potted_plant_01", "potted_plant_02", "potted_plant_04", "ceramic_vase_01",
          "decorative_book_set_01", "exterior_aircon_unit", "outdoor_table_chair_set_01", "hanging_picture_frame_02",
          "wooden_cutting_board", "lemon", "food_apple_01", "wooden_bowl_01", "wicker_basket_01",
          "pachira_aquatica_01", "ceramic_vase_02", "ceramic_vase_04"]  # photo.py
# scanned trees for the town outside the windows, at 1k: they are seen from 60 m and more
TREES = ["jacaranda_tree", "island_tree_02", "fir_sapling", "pine_sapling_small"]
TEXTURES = ["herringbone_parquet", "marble_01", "wood_floor_deck", "oak_veneer_01", "wool_boucle", "rough_linen",
            "curly_teddy_natural", "long_white_tiles",
            "laminate_floor_02", "jogging_melange", "poly_wool_herringbone", "cotton_jersey", "hessian_380",
            "waffle_pique_cotton", "walnut_veneer"]  # photo.py
HDRI = ["kloofendal_48d_partly_cloudy_puresky"]
# what is on the television: a 16:9 view cut out of a CC0 panorama (id, the crop in its 8192x4096 tonemapped JPG)
KENNEY_CARS = "https://kenney.nl/download-link/6173736574732f6361722d6b6974"  # hex of "assets/car-kit"
SCREEN = ("kiara_1_dawn", "crop=1638:922:3277:1541,scale=1280:720")


def get(url, path):
    if os.path.exists(path) and os.path.getsize(path) > 0:
        return
    os.makedirs(os.path.dirname(path), exist_ok=True)
    data = urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=120).read()
    open(path, "wb").write(data)


def files(i):
    return json.loads(urllib.request.urlopen(urllib.request.Request(f"https://api.polyhaven.com/files/{i}", headers=UA), timeout=60).read())


manifest = os.path.join(ROOT, "assets.json")
meta = json.load(open(manifest)) if os.path.exists(manifest) else {}
for i in MODELS + TREES:
    f = files(i).get("gltf", {}).get("1k" if i in TREES else "2k", {}).get("gltf")
    if not f:
        print("model", i, "has no glTF, skipped")
        continue
    d = os.path.join(ROOT, i)
    get(f["url"], os.path.join(d, os.path.basename(f["url"])))
    for rel, inc in f.get("include", {}).items():
        get(inc["url"], os.path.join(d, rel))
    meta[i] = os.path.join(d, os.path.basename(f["url"]))
    print("model", i)
for i in TEXTURES:
    f = files(i)
    d = os.path.join(ROOT, i)
    out = {}
    for key, name in [("Diffuse", "diff"), ("nor_gl", "nor"), ("Rough", "rough")]:
        if key in f:
            u = f[key]["2k"]["jpg"]["url"]
            p = os.path.join(d, f"{name}.jpg")
            get(u, p)
            out[name] = p
    info = json.loads(urllib.request.urlopen(urllib.request.Request(f"https://api.polyhaven.com/info/{i}", headers=UA), timeout=60).read())
    out["dims_mm"] = info.get("dimensions")
    meta[i] = out
    print("texture", i, out.get("dims_mm"))
for i in HDRI:
    u = files(i)["hdri"]["2k"]["hdr"]["url"]
    p = os.path.join(ROOT, i, os.path.basename(u))
    get(u, p)
    meta[i] = p
    print("hdri", i)
# cars for the town's streets and car parks: Kenney's Car Kit (CC0), the download link is signed per request
d = os.path.join(ROOT, "kenney_car_kit")
if not os.path.exists(os.path.join(d, "sedan.glb")):
    import io
    import zipfile
    page = {**UA, "Referer": "https://kenney.nl/assets/car-kit"}
    link = json.loads(urllib.request.urlopen(urllib.request.Request(KENNEY_CARS, headers=page), timeout=60).read())["url"]
    kit = zipfile.ZipFile(io.BytesIO(urllib.request.urlopen(urllib.request.Request(link, headers=page), timeout=300).read()))
    for name in kit.namelist():
        base = os.path.basename(name)
        if name.startswith("Models/GLB format/") and base and "debris" not in base and "kart" not in base:
            out = os.path.join(d, "Textures", base) if "/Textures/" in name else os.path.join(d, base)
            os.makedirs(os.path.dirname(out), exist_ok=True)
            open(out, "wb").write(kit.read(name))
        elif base == "License.txt":
            os.makedirs(d, exist_ok=True)
            open(os.path.join(d, base), "wb").write(kit.read(name))
meta["kenney_car_kit"] = d
print("cars kenney_car_kit")
i, crop = SCREEN
big, small = os.path.join(ROOT, i, "tonemapped.jpg"), os.path.join(ROOT, i, "tv.jpg")
if not (os.path.exists(small) and os.path.getsize(small) > 0):
    get(files(i)["tonemapped"]["url"], big)
    subprocess.run([os.environ.get("FFMPEG", "ffmpeg"), "-y", "-loglevel", "error", "-i", big, "-vf", crop, "-q:v", "2", small], check=True)
    os.remove(big)
meta["tv_photo"] = small
print("screen", i)
json.dump(meta, open(manifest, "w"), indent=1)
print("done")
