"""An old Korean back alley after rain: brick, plaster and tiled eaves, a corner shop with its lamps on, puddles.

The photoreal exterior at eye height, where nothing is far enough away to hide: every surface is a scan that has been
out in the weather (tools/lookkit.py weather), the ground is wet (lookkit.wet), a cold overcast sky stands against a few
warm lamps, and the things people leave outside their doors fill the edges. Walls, roofs, gates, lamps, signs, the
shop and the bicycle are code; pots, crates, fruit, tins and the surfaces are CC0 scans (fetch_assets.py).

  blender -b --factory-startup -P houses/alley/build.py -- start mid end [--samples 128] [--res 1920x1080] [--cpu]
      [--water 0.46] [--rain 1] [--seconds 15] [--sky 1.35] [--lamps 1.0] [--exposure 0.0] [--blend]

The film is its own move (move.json) through tools/refcam.py; --seconds makes the rain and the drops' rings run:

  blender -b --factory-startup --python-exit-code 1 -P tools/refcam.py -- --solve houses/alley/move.json \
      --clear 0.3 --out blueprint-out/alley/film houses/alley/build.py start --seconds 15 --samples 96

Axes: the alley runs along +y from the camera, x is right, the shop front stands across it at y = 16. A wall's face is
at X[side]; e is how far something stands out of it into the alley (negative: into the house).
"""
import math
import os
import random
import sys
import time

import bmesh
import bpy
from mathutils import Matrix, Vector

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "kit"))
import bkit as K  # noqa: E402

t0 = time.time()
OPTS, SHOTS = K.args(("start", "mid", "end"))
OPTS.setdefault("bloom", 0.12)
OPTS.setdefault("vt", "AgX")  # cold sky against warm lamps: AgX rolls the lamps off instead of clipping them
scene = K.setup(OPTS, samples=128)
if OPTS["vt"] == "AgX":
    scene.view_settings.look = OPTS.get("look", "AgX - High Contrast")  # plain AgX leaves the blacks of a wet street grey
if OPTS.get("cpu"):
    scene.cycles.device, scene.cycles.denoiser = "CPU", "OPENIMAGEDENOISE"
    scene.render.threads_mode, scene.render.threads = "FIXED", max((os.cpu_count() or 2) // 2, 1)
OUT = os.path.abspath(os.path.join(os.environ.get("BLUEPRINT_OUT", os.path.join(HERE, "..", "..", "blueprint-out")), "alley"))
os.makedirs(OUT, exist_ok=True)
SECONDS, FPS = float(OPTS.get("seconds", 0)), float(OPTS.get("fps", 30))
look = K.lookkit
X = {-1: -1.55, 1: 2.15}
SHOP_Y = 16.0
R = random.Random(11)


def px(s, e):
    return X[s] - s * e


# ---------------------------------------------------------------- materials
def scan(name, tex, size, soak=0.55, ao=0.12, streak=0.5, damp=0.5, base=0.0, moss=0.35, **kw):
    return look.weather(K.textured(name, tex, size, **kw), ao=ao, streak=streak, damp=damp, base=base, soak=soak, moss=moss)


def paint(name, rgb, rough=0.45, metal=0.0, soak=0.5, streak=0.6, ao=0.05, damp=0.0):
    """Painted metal or wood: the colour over a scan's scratches and dents."""
    m = K.textured(name, "green_metal_rust", 0.9, sat=0.0, value=13.0, tint=rgb, rough=(0.7, rough - 0.25), normal=0.6)
    K.inp(m.node_tree.nodes["Principled BSDF"], "Metallic", metal)
    return look.weather(m, ao=ao, streak=streak, damp=damp, soak=soak, moss=0.0)


M = {
    "brick": scan("brick", "factory_brick", 1.5, value=1.5, sat=0.9, damp=0.55),
    "brick2": scan("brick2", "factory_brick", 1.35, value=1.3, sat=0.7, damp=0.5),
    "plaster": scan("plaster", "grey_plaster_02", 2.3, value=0.95, sat=0.85, streak=0.95, damp=0.8, normal=1.4),
    "ochre": scan("ochre", "concrete_wall_007", 2.2, value=1.1, sat=1.0, streak=0.95, damp=0.9, tint=(1.0, 0.88, 0.68), normal=1.6),
    "plinth": scan("plinth", "dirty_concrete", 2.4, value=0.65, streak=0.8, damp=0.5, moss=0.6),
    "curb": scan("curb", "concrete_wall_007", 1.7, value=0.85, sat=0.8, damp=0.0, streak=0.2, soak=0.75),
    "wood": scan("wood", "weathered_planks", 1.3, value=1.5, sat=1.15, damp=0.0, soak=0.4, rough=(0.8, 0.0)),
    "timber": scan("timber", "rough_wood", 0.8, value=0.85, sat=1.2, damp=0.0, soak=0.3, ao=0.08, tint=(1.0, 0.62, 0.40), normal=0.7),
    "pole": scan("pole", "rough_wood", 0.9, value=0.42, sat=0.7, damp=0.6, streak=0.8),
    "tile": scan("tile", "dirty_concrete", 1.1, value=0.17, damp=0.0, streak=0.2, soak=0.8, ao=0.07),
    "rust": scan("rust", "rusty_metal_04", 1.3, value=0.6, damp=0.0, soak=0.4),
    "bars": paint("bars", (0.035, 0.036, 0.04), 0.5),
    "pipe": paint("pipe", (0.11, 0.13, 0.155), 0.42),
    "green": paint("green", (0.022, 0.075, 0.042), 0.42),
    "oxide": paint("oxide", (0.12, 0.035, 0.022), 0.5),
    "red": paint("red", (0.42, 0.018, 0.015), 0.38, streak=0.35),
    "meter": paint("meter", (0.10, 0.115, 0.13), 0.45),
    "enamel": paint("enamel", (0.03, 0.09, 0.05), 0.3, streak=0.2),
    "white": paint("white", (0.62, 0.60, 0.54), 0.45, streak=0.7),
    "plate": paint("plate", (0.012, 0.028, 0.065), 0.35, streak=0.25),
    "brass": K.principled("brass", (0.55, 0.36, 0.12), 0.35, 1.0),
    "chrome": K.principled("chrome", (0.5, 0.52, 0.54), 0.22, 1.0),
    "rubber": K.principled("rubber", (0.012, 0.012, 0.013), 0.6),
    "leather": K.textured("leather", "hessian_230", 0.5, value=0.35, tint=(0.7, 0.35, 0.2), rough=(0.5, 0.1)),
    "onggi": look.weather(K.principled("onggi", (0.045, 0.022, 0.013), 0.22), ao=0.05, streak=0.3, damp=0.0, soak=0.4),
    "sack": look.weather(K.textured("sack", "hessian_230", 0.35, value=1.25, sat=0.55, rough=(0.5, 0.5)), ao=0.06, streak=0.2, damp=0.2, soak=0.2, moss=0),
    "cloth": K.fabric("cloth", (0.5, 0.3, 0.24)),
    "paper": look.weather(K.principled("paper", (0.60, 0.49, 0.33), 0.8), ao=0.0, streak=0.35, damp=0.0),
    "redcloth": look.weather(K.principled("redcloth", (0.42, 0.022, 0.018), 0.8), ao=0.0, streak=0.3, damp=0.0),
    "ink_blue": K.principled("ink_blue", (0.022, 0.06, 0.12), 0.5),
    "ink_red": K.principled("ink_red", (0.42, 0.022, 0.025), 0.5),
    "ink_white": K.principled("ink_white", (0.7, 0.68, 0.6), 0.5),
    "ink_black": K.principled("ink_black", (0.015, 0.014, 0.013), 0.6),
    "glass": K.glass("glass", (0.86, 0.90, 0.88)),
    "dark": K.principled("dark", (0.008, 0.008, 0.009), 0.9),
    "room": K.principled("room", (0.22, 0.16, 0.10), 0.9),
    "bulb": K.emissive("bulb", (1.0, 0.62, 0.28), 60.0),
    "tube": K.emissive("tube", (1.0, 0.86, 0.66), 14.0),
}
for dull in ("plaster", "ochre"):
    look.wear(M[dull], wave=0.004, wave_size=0.7, mottle=0.16, mottle_size=1.1)
for part in ("curb", "plinth"):
    look.wear(look.wear(M[part], mottle=0.35, mottle_size=0.28, smudge=0.15, smudge_size=0.2), mottle=0.25, mottle_size=0.03)
ground_mat = look.wear(look.wear(K.textured("ground", "concrete_floor_worn_001", 2.6, value=2.1, normal=2.2), mottle=0.2, mottle_size=0.9), mottle=0.3, mottle_size=0.02, wave=0.0007, wave_size=0.025)


def cracks(m):
    """The second scan's cracks, laid over the first so neither repeats in step with the other."""
    N, L = m.node_tree.nodes, m.node_tree.links
    b = N["Principled BSDF"]
    col, _, nor = K.tex_maps(N, L, "cracked_concrete_02", 2.9, K.ocoord(N, L), rot=0.7)
    bw = N.new("ShaderNodeRGBToBW")
    L.new(col, bw.inputs[0])
    k = K.ramp(N, L, bw.outputs[0], [(0.03, (0.25, 0.25, 0.25)), (0.075, (1, 1, 1))])
    L.new(K.mix_rgb(N, L, 0.85, b.inputs["Base Color"].links[0].from_socket, k, "MULTIPLY"), b.inputs["Base Color"])
    return m


look.wet(cracks(ground_mat), water=float(OPTS.get("water", 0.46)), size=1.0, ripple=0.2, seconds=SECONDS, fps=FPS, shift=float(OPTS.get("puddles", 2.0)),
         pools=((-0.35, 13.75, 0.7, 0.2), (1.4, 13.7, 0.55, 0.18), (0.4, 11.3, 0.9, 0.06), (0.1, 15.3, 0.9, -0.1)))


# ---------------------------------------------------------------- shapes
def keep(o):
    o["rest"] = tuple(o.location)  # scans run on across parts cut from one wall
    return o


def box(x0, x1, y0, y1, z0, z1, mat, bevel=0.006, name="part"):
    return keep(K.box(name, x0, x1, y0, y1, z0, z1, M[mat] if isinstance(mat, str) else mat, bevel))


def sbox(s, e0, e1, y0, y1, z0, z1, mat, bevel=0.006, name="part"):
    return box(px(s, e0), px(s, e1), y0, y1, z0, z1, mat, bevel, name)


def pipe(pts, r, mat, name="pipe", smooth=False, res=6):
    cu = bpy.data.curves.new(name, "CURVE")
    cu.dimensions, cu.bevel_depth, cu.bevel_resolution, cu.use_fill_caps = "3D", r, res, True
    sp = cu.splines.new("NURBS" if smooth else "POLY")
    sp.points.add(len(pts) - 1)
    for p, q in zip(sp.points, pts):
        p.co = (*q, 1)
    if smooth:
        sp.use_endpoint_u, sp.order_u, sp.resolution_u = True, 3, 8
    cu.materials.append(M[mat] if isinstance(mat, str) else mat)
    return K.link(bpy.data.objects.new(name, cu))


def lathe(prof, mat, at, name="lathe", seg=48, tilt=(0, 0, 0)):
    """A turned shape from (radius, height) pairs."""
    bm = bmesh.new()
    rings = [[bm.verts.new((r * math.cos(2 * math.pi * i / seg), r * math.sin(2 * math.pi * i / seg), z)) for i in range(seg)] for r, z in prof]
    for a, b in zip(rings, rings[1:]):
        for i in range(seg):
            bm.faces.new((a[i], a[(i + 1) % seg], b[(i + 1) % seg], b[i])).smooth = True
    o = K._obj(name, bm, [M[mat] if isinstance(mat, str) else mat])
    o.location, o.rotation_euler = at, tilt
    return o


def sheet(f, nu, nv, mats, pick=None, name="sheet", thick=0.0):
    """A surface f(u, v) -> point over the unit square."""
    bm = bmesh.new()
    V = [[bm.verts.new(f(i / nu, j / nv)) for j in range(nv + 1)] for i in range(nu + 1)]
    for i in range(nu):
        for j in range(nv):
            q = bm.faces.new((V[i][j], V[i + 1][j], V[i + 1][j + 1], V[i][j + 1]))
            q.smooth, q.material_index = True, pick(i / nu, j / nv) if pick else 0
    o = K._obj(name, bm, [M[m] if isinstance(m, str) else m for m in mats])
    if thick:
        o.modifiers.new("thick", "SOLIDIFY").thickness = thick
    return o


_fonts = {}


def text(body, at, size, mat, facing="shop", font="font_blackhansans", depth=0.002, space=1.0):
    """Lettering centred on a point: facing 'shop' (towards the camera), or the side wall (-1 / 1) it hangs on."""
    cu = bpy.data.curves.new("text", "FONT")
    if font not in _fonts:
        _fonts[font] = bpy.data.fonts.load(K.ASSETS[font])
    cu.font, cu.body, cu.size, cu.extrude, cu.space_character = _fonts[font], body, size, depth, space
    cu.align_x, cu.align_y = "CENTER", "CENTER"
    cu.materials.append(M[mat])
    o = K.link(bpy.data.objects.new("text", cu))
    o.location = at
    o.rotation_euler = (math.pi / 2, 0, {"shop": 0, -1: math.pi / 2, 1: -math.pi / 2}[facing])
    return o


def wall(s, y0, y1, z0, z1, mat, holes=(), thick=0.28, e=0.0):
    """A wall along the alley with rectangular holes (ya, yb, za, zb), in y order."""
    y = y0
    for ya, yb, za, zb in holes:
        sbox(s, e, e - thick, y, ya, z0, z1, mat, 0.004, "wall")
        sbox(s, e, e - thick, ya, yb, z0, za, mat, 0.004, "wall")
        sbox(s, e, e - thick, ya, yb, zb, z1, mat, 0.004, "wall")
        y = yb
    sbox(s, e, e - thick, y, y1, z0, z1, mat, 0.004, "wall")


def lamp(at, arm_from=None, watts=32, r=0.17):
    """An enamel shade, a bare bulb in it and its light."""
    x, y, z = at
    lathe([(0.025, 0.10), (0.03, 0.06), (0.06, 0.045), (r, -0.02), (r + 0.004, -0.028), (r - 0.004, -0.026), (0.055, 0.036), (0.02, 0.04)], "enamel", at, "shade")
    lathe([(0.0, -0.085), (0.018, -0.08), (0.029, -0.055), (0.026, -0.03), (0.014, 0.0), (0.013, 0.03)], "bulb", at, "bulb", 24)
    pipe([(x, y, z + 0.09), (x, y, z + 0.16)] + ([arm_from] if arm_from else []), 0.011, "bars", "arm")
    K.light("lamp", "POINT", (x, y, z - 0.13), watts * float(OPTS.get("lamps", 1.0)), (1.0, 0.66, 0.34), 0.035)


# ---------------------------------------------------------------- what stands on the walls
def window(s, ya, yb, za, zb, lit=0.0, cols=3):
    """In a hole of wall(): frame, glazing bars, glass, a room behind, a concrete sill and an iron grille."""
    f = 0.06
    for a, b, c, d in ((ya, yb, za, za + f), (ya, yb, zb - f, zb), (ya, ya + f, za, zb), (yb - f, yb, za, zb)):
        sbox(s, -0.06, -0.14, a, b, c, d, "timber", 0.004, "frame")
    for i in range(1, cols):
        y = ya + (yb - ya) * i / cols
        sbox(s, -0.075, -0.125, y - 0.02, y + 0.02, za, zb, "timber", 0.003, "glazing")
    z = za + (zb - za) * 0.68
    sbox(s, -0.075, -0.125, ya, yb, z - 0.018, z + 0.018, "timber", 0.003, "glazing")
    sbox(s, -0.098, -0.102, ya, yb, za, zb, "glass", 0, "pane")
    for e0, e1, a, b, c, d in ((-1.3, -1.32, ya - 0.6, yb + 0.6, za - 0.8, zb + 0.5), (-0.3, -1.3, ya - 0.62, ya - 0.6, za - 0.8, zb + 0.5),
                               (-0.3, -1.3, yb + 0.6, yb + 0.62, za - 0.8, zb + 0.5), (-0.3, -1.3, ya - 0.6, yb + 0.6, zb + 0.5, zb + 0.52),
                               (-0.3, -1.3, ya - 0.6, yb + 0.6, za - 0.82, za - 0.8)):
        sbox(s, e0, e1, a, b, c, d, "room", 0, "room")
    if lit:
        K.light("window", "POINT", (px(s, -0.95), (ya + yb) / 2 + 0.2, zb - 0.25), lit * float(OPTS.get("lamps", 1.0)), (1.0, 0.7, 0.4), 0.08)
    w = M["cloth_pale"]
    sheet(lambda u, v: (px(s, -0.2 - 0.025 * math.sin(u * 40)), ya + (yb - ya) * 0.36 * u, za + (zb - za) * v), 40, 4, [w], name="curtain")
    sbox(s, 0.13, -0.02, ya - 0.12, yb + 0.12, za - 0.11, za, "curb", 0.012, "sill")
    g = 0.1
    for i in range(int((yb - ya + 0.1) / 0.115) + 1):
        y = ya - 0.04 + i * 0.115
        pipe([(px(s, g), y, za - 0.02), (px(s, g), y, zb + 0.08)], 0.0075, "bars", "bar", res=3)
    for z in (za + 0.12, (za + zb) / 2 + 0.1, zb - 0.06):
        sbox(s, g - 0.004, g + 0.014, ya - 0.08, yb + 0.06, z - 0.013, z + 0.013, "bars", 0.002, "band")
        for y in (ya - 0.07, yb + 0.05):
            sbox(s, 0, g, y - 0.01, y + 0.01, z - 0.01, z + 0.01, "bars", 0.002, "stay")


def downpipe(s, y, top, r=0.055, foot=0.16, e=0.11):
    """A rain pipe with collars, brackets and a shoe that throws the water into the alley."""
    x = px(s, e)
    pipe([(x, y, top), (x, y, foot + 0.17)], r, "pipe", "downpipe", res=8)
    pipe([(x, y, foot + 0.2), (x, y, foot + 0.1), (px(s, e + 0.06), y - 0.01, foot + 0.02), (px(s, e + 0.2), y - 0.03, foot - 0.05)], r * 1.02, "pipe", "shoe", True, 8)
    z = foot + 0.22
    while z < top:
        lathe([(r, -0.03), (r + 0.011, -0.026), (r + 0.011, 0.026), (r, 0.03)], "pipe", (x, y, z), "collar", 32)
        sbox(s, 0, e, y - 0.012, y + 0.012, z + 0.05, z + 0.075, "bars", 0.002, "bracket")
        lathe([(r + 0.002, 0.045), (r + 0.007, 0.047), (r + 0.007, 0.078), (r + 0.002, 0.08)], "bars", (x, y, z), "strap", 32)
        z += 0.95


def eave(s, y0, y1, z, out=0.5, pitch=0.42, rows=4):
    """The overhang of a tiled roof: a board soffit on rafters, round tiles in courses, a gutter at the lip."""
    def at(e, lift=0.0):
        return z + (out - e) * pitch + lift
    for k in range(int((y1 - y0) / 0.42) + 1):
        y = y0 + 0.06 + k * 0.42
        if y < y1:
            K.beam("rafter", (px(s, out - 0.06), y, at(out - 0.06, -0.06)), (px(s, -0.3), y, at(-0.3, -0.06)), 0.055, 0.075, M["timber"])
    sheet(lambda u, v: (px(s, out - u * (out + rows * 0.3 - 0.3)), y0 + (y1 - y0) * v, at(out - u * (out + rows * 0.3 - 0.3), -0.015)), 2, 2, ["wood"], name="soffit", thick=0.02)
    sbox(s, out - 0.01, out + 0.02, y0, y1, at(out) - 0.07, at(out) + 0.03, "timber", 0.005, "fascia")
    me = bpy.data.meshes.get("giwa_tile")
    if not me:
        bm = bmesh.new()
        n, ln = 10, 0.33
        for sign, rad in ((1, 0.072), (-1, 0.1)):  # the cover tile, and the trough tile beside it
            V = []
            for i in range(n + 1):
                a = math.pi * i / n if sign > 0 else math.pi * (0.2 + 0.6 * i / n)
                for x, k in ((0, 1.0), (ln, 0.9)):
                    V.append(bm.verts.new((x, rad * k * math.cos(a) + (0 if sign > 0 else 0.125), sign * rad * k * math.sin(a) + (0.0 if sign > 0 else 0.085))))
            for i in range(n):
                bm.faces.new((V[2 * i], V[2 * i + 2], V[2 * i + 3], V[2 * i + 1])).smooth = True
        me = bpy.data.meshes.new("giwa_tile")
        bm.to_mesh(me)
        bm.free()
        me.materials.append(M["tile"])
    slope = math.atan(pitch)
    for k in range(int((y1 - y0) / 0.25)):
        for j in range(rows):
            o = K.link(bpy.data.objects.new("giwa", me))
            o.modifiers.new("thick", "SOLIDIFY").thickness = 0.014
            e = out + 0.05 - j * 0.28
            o.location = (px(s, e), y0 + 0.08 + k * 0.25 + R.uniform(-0.006, 0.006), at(e, 0.035 + R.uniform(0, 0.007)))
            o.rotation_euler = Matrix.Rotation(0 if s > 0 else math.pi, 3, "Z").to_euler()
            o.rotation_euler.y = -slope + R.uniform(-0.02, 0.02)
        lathe([(0.0, -0.006), (0.066, -0.006), (0.07, 0.0), (0.066, 0.008), (0.045, 0.003), (0.0, 0.006)], "tile",
              (px(s, out + 0.055), y0 + 0.08 + k * 0.25, at(out + 0.05, 0.04)), "end tile", 24, (0, math.pi / 2, 0))
    zg = at(out) - 0.045
    sheet(lambda u, v: (px(s, out + 0.075 - 0.055 * math.cos(math.pi * v)), y0 - 0.03 + (y1 - y0 + 0.06) * u, zg - 0.055 * math.sin(math.pi * v)), 1, 12, ["pipe"], name="gutter", thick=0.004)


def meter(s, y, z):
    """An electricity meter in its tin box, with a hood and the cable down to it."""
    sbox(s, 0, 0.15, y - 0.11, y + 0.11, z - 0.2, z + 0.16, "meter", 0.012, "meter")
    sbox(s, -0.01, 0.2, y - 0.15, y + 0.15, z + 0.16, z + 0.18, "meter", 0.004, "hood")
    tilt = (0, s * -math.pi / 2, 0)
    lathe([(0.0, 0.045), (0.05, 0.043), (0.066, 0.03), (0.07, 0.0)], "ink_white", (px(s, 0.15), y, z + 0.03), "dial", 32, tilt)
    lathe([(0.07, -0.004), (0.08, -0.002), (0.08, 0.016), (0.07, 0.02)], "chrome", (px(s, 0.15), y, z + 0.03), "rim", 32, tilt)
    sbox(s, 0.194, 0.198, y - 0.032, y + 0.032, z + 0.035, z + 0.055, "ink_black", 0, "digits")
    for i in range(4):
        sbox(s, 0.149, 0.153, y - 0.07, y + 0.07, z - 0.15 + i * 0.02, z - 0.142 + i * 0.02, "dark", 0, "louvre")
    for d in (-0.03, 0.02):
        pipe([(px(s, 0.08), y + d, z + 0.17), (px(s, 0.09), y + d, z + 0.3), (px(s, 0.03), y + d + 0.05, z + 0.45), (px(s, 0.02), y + d + 0.06, z + 1.4)], 0.007, "rubber", "cable", True, 3)


def gate(s, y0, y1, mat, h=2.0, e=-0.1):
    """A pair of iron leaves: ribbed sheet below, a spiked grille above, rivets and a brass pull."""
    mid = (y0 + y1) / 2
    for a, b in ((y0, mid - 0.006), (mid + 0.006, y1)):
        sbox(s, e, e - 0.03, a, b, 0.16, 1.45, mat, 0.003, "leaf")
        for c, d, zz0, zz1 in ((a, a + 0.05, 0.12, h), (b - 0.05, b, 0.12, h), (a, b, 0.12, 0.2), (a, b, 1.4, 1.47), (a, b, h - 0.05, h)):
            sbox(s, e + 0.022, e - 0.03, c, d, zz0, zz1, mat, 0.005, "stile")
        n = int((b - a) / 0.075)
        for i in range(1, n):
            y = a + (b - a) * i / n
            sbox(s, e + 0.014, e, y - 0.014, y + 0.014, 0.2, 1.4, mat, 0.006, "rib")
            pipe([(px(s, e), y, 1.47), (px(s, e), y, h + 0.08)], 0.007, mat, "bar", res=3)
            lathe([(0.0, 0.07), (0.013, 0.02), (0.006, 0.0)], "brass", (px(s, e), y, h + 0.06), "spike", 10)
            if i % 2:
                K.sphere("rivet", px(s, e + 0.02), y, 1.32, 0.011, M["brass"], seg=12)
    pipe([(px(s, e + 0.02), mid + 0.09, 0.98), (px(s, e + 0.075), mid + 0.09, 1.0), (px(s, e + 0.075), mid + 0.09, 1.16), (px(s, e + 0.02), mid + 0.09, 1.18)], 0.009, "brass", "pull", True)
    sbox(s, e + 0.02, e + 0.03, mid + 0.05, mid + 0.13, 0.93, 1.23, "bars", 0.003, "pull plate")


def number(s, y, z, body, e=0.0, w=0.2):
    sbox(s, e, e + 0.008, y - w / 2, y + w / 2, z - 0.065, z + 0.065, "plate", 0.004, "plate")
    text(body, (px(s, e + 0.0095), y, z), 0.085, "ink_white", s, "font_dohyeon", 0.0005)


def coping(s, y0, y1, z, e0=0.06, e1=-0.34):
    """Tiles along the top of a garden wall."""
    sbox(s, e0, e1, y0, y1, z, z + 0.06, "plinth", 0.01, "coping")
    for i in range(int((y1 - y0) / 0.19)):
        y = y0 + 0.1 + i * 0.19
        pipe([(px(s, e0 + 0.03), y, z + 0.075), (px(s, (e0 + e1) / 2), y, z + 0.16)], 0.062, "tile", "cope tile", res=5)


def bicycle(at, yaw, lean):
    """An old roadster: 26-inch wheels, rod frame, chain case, mudguards, sprung saddle, basket and rack."""
    parts, r = [], 0.33
    made = len(K.PARTS)

    def ring(c, rad, thick, mat):
        pipe([(c[0] + rad * math.cos(a), 0, c[1] + rad * math.sin(a)) for a in [2 * math.pi * i / 48 for i in range(49)]], thick, mat, "ring", res=4)
    back, front, crank, seat, head = (-0.55, r), (0.57, r), (-0.1, 0.29), (-0.24, 0.80), (0.36, 0.80)
    for c in (back, front):
        ring(c, r - 0.018, 0.019, "rubber")
        ring(c, r - 0.042, 0.009, "chrome")
        for i in range(28):
            a = 2 * math.pi * i / 28
            pipe([(c[0] + 0.02 * math.cos(a + 1.3), 0.025 * (-1) ** i, c[1] + 0.02 * math.sin(a + 1.3)), (c[0] + (r - 0.045) * math.cos(a), 0, c[1] + (r - 0.045) * math.sin(a))], 0.0011, "chrome", "spoke", res=1)
        pipe([(c[0], -0.05, c[1]), (c[0], 0.05, c[1])], 0.018, "chrome", "hub")
        pipe([(c[0] + (r + 0.02) * math.cos(a), 0, c[1] + (r + 0.02) * math.sin(a)) for a in [math.radians(d) for d in range(-20 if c is front else 0, 190 if c is back else 160, 8)]], 0.016, "bars", "mudguard", res=3)
    for a, b, t in ((crank, seat, 0.015), (seat, head, 0.014), (crank, (0.385, 0.70), 0.015), (head, (0.40, 0.66), 0.018), ((0.41, 0.64), front, 0.011)):
        pipe([(a[0], 0, a[1]), (b[0], 0, b[1])], t, "bars", "frame tube")
    for side in (-0.05, 0.05):
        pipe([(crank[0], side * 0.6, crank[1]), (back[0], side, back[1])], 0.009, "bars", "stay")
        pipe([(seat[0], side * 0.5, seat[1] - 0.04), (back[0], side, back[1])], 0.008, "bars", "stay")
        pipe([(-0.28, side * 1.4, 0.72), (-0.86, side * 1.4, 0.72), (back[0], side, back[1])], 0.006, "bars", "rack")
    for k in range(5):
        pipe([(-0.34 - k * 0.12, -0.07, 0.72), (-0.34 - k * 0.12, 0.07, 0.72)], 0.005, "bars", "rack")
    pipe([(crank[0], 0.045, crank[1]), (back[0], 0.045, back[1])], 0.05, "bars", "chain case")
    for sy, sz in ((0.07, -0.16), (-0.07, 0.16)):
        pipe([(crank[0], sy, crank[1]), (crank[0] + 0.05, sy, crank[1] + sz)], 0.009, "chrome", "crank")
        K.obox("pedal", (crank[0] + 0.05, sy * 1.7, crank[1] + sz), (0.09, 0.08, 0.02), (0, 0, 0), M["rubber"])
    pipe([(seat[0], 0, seat[1]), (-0.27, 0, 0.93)], 0.012, "chrome", "seat post")
    sheet(lambda u, v: (-0.40 + 0.28 * u, (v - 0.5) * (0.21 - 0.15 * K.sstep(0.2, 0.9, u)), 0.975 - 0.05 * (2 * v - 1) ** 2 + 0.012 * math.cos(u * 6)), 16, 10, ["leather"], name="saddle", thick=0.012)
    pipe([(head[0], 0, head[1]), (0.335, 0, 0.98)], 0.012, "chrome", "stem")
    pipe([(0.10, -0.27, 0.99), (0.24, -0.26, 1.02), (0.34, -0.12, 0.99), (0.34, 0.12, 0.99), (0.24, 0.26, 1.02), (0.10, 0.27, 0.99)], 0.011, "chrome", "bar", True)
    for side in (-1, 1):
        pipe([(0.06, side * 0.272, 0.982), (0.17, side * 0.267, 1.005)], 0.016, "rubber", "grip")
    lathe([(0.0, 0.05), (0.03, 0.045), (0.05, 0.0), (0.052, -0.02), (0.0, -0.016)], "chrome", (0.47, 0, 0.83), "head lamp", 24, (0, math.pi / 2, 0))
    for i in range(6):  # the wire basket
        k = 0.80 + i * 0.036
        w = 0.13 + i * 0.006
        pipe([(0.44, -w, k), (0.72 + i * 0.006, -w, k), (0.72 + i * 0.006, w, k), (0.44, w, k), (0.44, -w, k)], 0.0022, "chrome", "basket", res=2)
    for i in range(9):
        y = -0.13 + i * 0.0325
        pipe([(0.72, y, 0.80), (0.75, y * 1.2, 0.98)], 0.0018, "chrome", "basket", res=1)
        pipe([(0.45 + i * 0.033, -0.13, 0.80), (0.45 + i * 0.033, -0.16, 0.98)], 0.0018, "chrome", "basket", res=1)
        pipe([(0.45 + i * 0.033, 0.13, 0.80), (0.45 + i * 0.033, 0.16, 0.98)], 0.0018, "chrome", "basket", res=1)
    sheet(lambda u, v: (0.46 + 0.24 * u, -0.17 - 0.012 * math.sin(u * 14) - 0.05 * max(0, 0.3 - v), 1.0 - 0.30 * v + 0.01 * math.sin(u * 9)), 24, 12, ["cloth_pale", "cloth"], lambda u, v: int(0.72 < v < 0.8 or 0.86 < v < 0.9), "towel", 0.004)
    pipe([(back[0], -0.04, back[1]), (back[0] - 0.1, -0.2, 0.01)], 0.008, "chrome", "stand")
    T = Matrix.Translation(at) @ Matrix.Rotation(math.radians(yaw), 4, "Z") @ Matrix.Rotation(math.radians(lean), 4, "X")
    for o, _ in K.PARTS[made:]:
        parts.append(o)
        o.matrix_world = T @ (Matrix.Translation(o.location) @ o.rotation_euler.to_matrix().to_4x4())
    return parts


def jar(x, y, h, z=0.0):
    """An onggi jar with its lid."""
    r = h * 0.40
    lathe([(0.0, 0.0), (r * 0.62, 0.0), (r * 0.8, h * 0.18), (r, h * 0.5), (r * 0.97, h * 0.68), (r * 0.76, h * 0.86), (r * 0.74, h * 0.9), (r * 0.82, h * 0.93)], "onggi", (x, y, z), "jar")
    lathe([(r * 0.88, h * 0.915), (r * 0.9, h * 0.94), (r * 0.5, h * 0.99), (r * 0.2, h * 1.0), (r * 0.16, h * 1.06), (0.0, h * 1.07)], "onggi", (x, y, z), "lid")


def pot(x, y, plant, h, pot_h=0.2, z=0.0, k=None):
    """A clay pot with soil and a scanned plant in it."""
    K.place("planter_pot_clay", x, y, z, R.uniform(0, 360), height=pot_h)
    _, mn, mx = K.model_src("planter_pot_clay")
    r = pot_h / (mx.z - mn.z) * (mx.x - mn.x) / 2
    lathe([(0.0, 0.0), (r * 0.8, 0.0)], "soil", (x, y, z + pot_h * 0.86), "soil")
    K.place_variant(plant, x, y, z + pot_h * 0.84, R.uniform(0, 360), height=h, k=k)


def wire(a, b, sag=0.25, r=0.006):
    a, b = Vector(a), Vector(b)
    pipe([a.lerp(b, i / 16) - Vector((0, 0, sag * 4 * (i / 16) * (1 - i / 16))) for i in range(17)], r, "rubber", "wire", res=2)


def pile(mid, x, y, z, r, n, d, hook=None):
    """Fruit heaped in a basket: rings that step in as they rise."""
    left, ring, zz = n, r, z
    while left > 0 and ring > 0:
        k = min(left, max(1, int(2 * math.pi * ring / (d * 1.02))) if ring > d * 0.4 else 1)
        for i in range(k):
            a = 2 * math.pi * (i + R.random() * 0.2) / k
            K.place(mid, x + ring * math.cos(a), y + ring * math.sin(a), zz + R.uniform(-0.004, 0.004), R.uniform(0, 360), height=d * R.uniform(0.92, 1.04), hook=hook)
        left -= k
        ring -= d * (0.95 if zz == z else 0.8)
        zz += d * 0.42


M["cloth_pale"] = K.fabric("cloth_pale", (0.55, 0.54, 0.5))
M["soil"] = K.principled("soil", (0.03, 0.02, 0.013), 0.95)

# ---------------------------------------------------------------- the ground
K.STAGE[0] = "ground"


gnd = box(-4, 5, -8, 22, -0.1, 0.0, ground_mat, 0, "ground")
for s, e, spans in ((-1, 0.42, ((-4, 2.9), (4.15, 6.1), (6.14, 9.1))), (1, 0.34, ((-4, 1.2), (3.4, 5.2), (5.24, 8.3), (8.34, 12.4)))):
    for a, b in spans:
        y = a
        while y < b - 0.05:
            n = min(b, y + R.uniform(1.0, 1.35))
            sbox(s, e + R.uniform(-0.012, 0.012), -0.1, y + 0.004, n - 0.004, -0.05, 0.10 + R.uniform(-0.008, 0.008), "curb", 0.014, "curb")
            y = n
sbox(-1, 0.55, -0.2, 2.92, 4.13, -0.05, 0.14, "curb", 0.016, "doorstep")
sbox(-1, 0.5, -0.1, 9.3, 10.7, -0.05, 0.12, "curb", 0.016, "doorstep")


def drain(x, y, w=0.42, d=0.3):
    box(x - w / 2, x + w / 2, y - d / 2, y + d / 2, -0.02, 0.002, "dark", 0, "drain")
    for a, b, c, e in ((-w / 2, w / 2, -d / 2, -d / 2 + 0.025), (-w / 2, w / 2, d / 2 - 0.025, d / 2), (-w / 2, -w / 2 + 0.025, -d / 2, d / 2), (w / 2 - 0.025, w / 2, -d / 2, d / 2)):
        box(x + a, x + b, y + c, y + e, -0.01, 0.009, "rust", 0.002, "drain frame")
    for i in range(1, 15):
        xx = x - w / 2 + w * i / 15
        box(xx - 0.005, xx + 0.005, y - d / 2, y + d / 2, -0.015, 0.007, "rust", 0, "drain bar")


drain(-0.82, 2.55)
drain(1.35, 9.3)
drain(0.85, 14.2)

# ---------------------------------------------------------------- left side
K.STAGE[0] = "left"
wall(-1, -8, 1.55, 0, 3.4, "ochre")
sbox(-1, 0.03, 0, -8, 1.55, 0, 0.5, "plinth", 0.01, "plinth")
downpipe(-1, 1.28, 3.4, 0.07, 0.24, 0.13)
eave(-1, -4, 1.7, 3.05)
for a, b in ((1.55, 2.9), (4.13, 4.55)):  # the brick gate wall
    sbox(-1, 0, -0.3, a, b, 0, 2.15, "brick", 0.004, "gate wall")
    sbox(-1, 0.04, -0.34, a, b, 2.15, 2.24, "plinth", 0.012, "cap")
    sbox(-1, 0.02, 0, a, b, 0, 0.36, "plinth", 0.01, "plinth")
for a, b in ((2.52, 2.9), (4.13, 4.5)):
    sbox(-1, 0.09, -0.3, a, b, 0, 2.28, "brick", 0.005, "pier")
    sbox(-1, 0.13, -0.34, a - 0.04, b + 0.04, 2.28, 2.38, "plinth", 0.015, "pier cap")
gate(-1, 2.92, 4.11, "green")
sbox(-1, 0.0, 0.16, 1.95, 2.22, 1.12, 1.56, "red", 0.02, "letter box")  # a letter box on the wall
sbox(-1, -0.01, 0.2, 1.92, 2.25, 1.55, 1.60, "red", 0.012, "letter box hood")
sbox(-1, 0.16, 0.168, 1.99, 2.18, 1.44, 1.475, "dark", 0.002, "slot")
K.obox("flap", (px(-1, 0.185), 2.085, 1.452), (0.06, 0.2, 0.006), (0, 0.6, 0), M["chrome"])
text("우편", (px(-1, 0.1625), 2.085, 1.27), 0.095, "ink_white", -1, "font_dohyeon", 0.001)
number(-1, 4.32, 1.75, "24-3", 0.09, 0.19)
wall(-1, 4.55, 6.1, 0, 1.75, "brick2")
coping(-1, 4.55, 6.1, 1.75)
sbox(-1, -1.4, -1.7, 4.5, 7, 0, 3.6, "plaster", 0.01, "house behind")
K.place("potted_plant_02", px(-1, 0.3), 4.85, 0.1, 40, height=0.5)
jar(px(-1, 0.24), 5.55, 0.52, 0.1)
jar(px(-1, 0.2), 5.98, 0.36, 0.1)
pot(px(-1, 0.55), 5.25, "calathea_orbifolia_01", 0.26, 0.17, k=1)
pot(px(-1, 0.2), 6.35, "nettle_plant", 0.75, 0.24, 0.1, k=0)
wall(-1, 6.1, 9.2, 0, 2.6, "plaster", [(7.25, 8.5, 1.05, 2.05)])
sbox(-1, 0.035, 0, 6.1, 9.2, 0, 0.62, "plinth", 0.012, "plinth")
window(-1, 7.25, 8.5, 1.05, 2.05, lit=60)
eave(-1, 6.0, 9.45, 2.42)
downpipe(-1, 8.95, 2.45, 0.05, 0.2, 0.1)
pipe([(px(-1, 0.16), 6.62, 0), (px(-1, 0.16), 6.62, 3.3)], 0.085, "pole", "post")
meter(-1, 6.95, 1.35)
for z in (0.7, 1.9):
    lathe([(0.087, -0.015), (0.092, 0), (0.087, 0.015)], "bars", (px(-1, 0.16), 6.62, z), "strap", 24)
sbox(-1, 0.245, 0.252, 6.55, 6.69, 1.52, 1.84, "plate", 0.003, "pole plate")
text("별길", (px(-1, 0.2535), 6.62, 1.75), 0.055, "ink_white", -1, "font_dohyeon", 0.0005)
text("118", (px(-1, 0.2535), 6.62, 1.62), 0.075, "ink_white", -1, "font_dohyeon", 0.0005)
wall(-1, 9.2, 9.5, 0, 2.5, "ochre")
wall(-1, 10.7, 13.4, 0, 3.0, "ochre")
sbox(-1, 0.02, 0, 10.7, 13.4, 0, 0.45, "plinth", 0.01, "plinth")
sbox(-1, 0.05, -0.3, 9.5, 10.7, 2.15, 2.5, "timber", 0.01, "lintel")
for i in range(6):  # a timber gate, one leaf folded back against the wall
    sbox(-1, 0.07, 0.11, 10.75 + i * 0.168, 10.75 + i * 0.168 + 0.163, 0.14, 2.05 + R.uniform(-0.01, 0.01), "timber", 0.006, "gate board")
    sbox(-1, -0.1, -0.14, 9.55 + i * 0.19, 9.55 + i * 0.19 + 0.185, 0.14, 2.12, "timber", 0.006, "gate board")
for z in (0.45, 1.1, 1.8):
    sbox(-1, 0.11, 0.15, 10.77, 11.74, z, z + 0.1, "timber", 0.006, "ledge")
lathe([(0.052, -0.008), (0.062, 0.0), (0.052, 0.008), (0.044, 0.0), (0.052, -0.008)], "brass", (px(-1, 0.17), 11.25, 0.98), "ring pull", 32, (0, math.pi / 2, 0))
number(-1, 12.35, 1.65, "31-7")
eave(-1, 9.42, 13.5, 2.72)
lamp((px(-1, 0.72), 11.9, 2.46), (px(-1, 0.02), 11.9, 2.66), 26)

# ---------------------------------------------------------------- right side
K.STAGE[0] = "right"
wall(1, -8, 3.05, 0, 3.3, "brick", [(0.55, 2.0, 1.12, 2.35)])
sbox(1, 0.03, 0, -8, 3.05, 0, 0.42, "plinth", 0.01, "plinth")
window(1, 0.55, 2.0, 1.12, 2.35, lit=40, cols=3)
meter(1, 2.5, 1.5)
pot(px(1, 0.32), 2.85, "anthurium_botany_01", 0.34, 0.25, k=0)
K.place("wooden_bucket_01", px(1, 0.34), 2.2, 0, 70, height=0.27)
K.place_variant("periwinkle_plant", px(1, 0.34), 2.2, 0.2, 20, height=0.46, k=5)
K.place_variant("periwinkle_plant", px(1, 0.30), 2.26, 0.2, 140, height=0.38, k=4)
pot(px(1, 0.62), 2.5, "calathea_orbifolia_01", 0.24, 0.16, k=0)
K.place("potted_plant_04", px(1, 0.28), 1.72, 0.1, 10, height=0.3)
wall(1, 3.05, 8.4, 0, 2.95, "ochre", [(4.35, 6.0, 1.15, 2.25)])
sbox(1, 0.035, 0, 3.05, 8.4, 0, 0.55, "plinth", 0.012, "plinth")
window(1, 4.35, 6.0, 1.15, 2.25, lit=75, cols=4)
downpipe(1, 3.35, 2.9, 0.06, 0.2, 0.12)
eave(1, 3.0, 8.5, 2.62)
meter(1, 6.65, 1.45)
bicycle((px(1, 0.27), 7.15, 0.1), 91, 7)
K.place("wooden_broom", px(1, 0.16), 8.05, 0.08, 100, height=1.25)
for a, b in ((8.4, 8.95), (10.2, 10.75)):
    sbox(1, 0.08, -0.32, a, b, 0, 2.25, "brick2", 0.005, "pier")
    sbox(1, 0.13, -0.36, a - 0.04, b + 0.04, 2.25, 2.36, "plinth", 0.015, "pier cap")
gate(1, 8.97, 10.18, "oxide", 2.1)
number(1, 8.68, 1.72, "42-6", 0.08, 0.19)
wall(1, 10.75, 15.0, 0, 2.2, "plaster")
sbox(1, 0.02, 0, 10.75, 15.0, 0, 0.42, "plinth", 0.01, "plinth")
coping(1, 10.75, 15.0, 2.2)
meter(1, 11.6, 1.4)
sbox(1, -1.5, -1.8, 8.4, 15, 0, 4.6, "plaster", 0.01, "house behind")
K.place("small_lpg_tank", px(1, 0.24), 11.15, 0.08, 200, height=0.55)
pole = (1.86, 12.75)
pipe([(*pole, 0), (*pole, 7.6)], 0.125, "pole", "utility pole", res=10)
for z in (0.9, 1.75, 3.0, 4.3):
    lathe([(0.126, -0.02), (0.133, -0.018), (0.133, 0.018), (0.126, 0.02)], "bars", (*pole, z), "strap", 32)
box(pole[0] - 0.75, pole[0] + 0.75, pole[1] - 0.16, pole[1] - 0.08, 6.9, 7.0, "pole", 0.01, "cross arm")
box(pole[0] - 0.14, pole[0] + 0.14, pole[1] - 0.34, pole[1] - 0.12, 3.35, 3.75, "meter", 0.015, "junction box")
for dx in (-0.65, -0.35, 0.35, 0.65):
    lathe([(0.0, 0.12), (0.03, 0.11), (0.035, 0.07), (0.02, 0.06), (0.036, 0.03), (0.02, 0.0)], "ink_white", (pole[0] + dx, pole[1] - 0.12, 7.0), "insulator", 20)
pipe([(pole[0] + 0.05, pole[1] - 0.13, 0.2), (pole[0] + 0.05, pole[1] - 0.13, 3.35)], 0.016, "rubber", "conduit")
box(pole[0] - 0.08, pole[0] + 0.08, pole[1] - 0.142, pole[1] - 0.134, 1.38, 1.76, "plate", 0.003, "pole plate")
text("별길", (pole[0], pole[1] - 0.1435, 1.66), 0.058, "ink_white", "shop", "font_dohyeon", 0.0005)
text("121", (pole[0], pole[1] - 0.1435, 1.5), 0.085, "ink_white", "shop", "font_dohyeon", 0.0005)
lamp((1.05, 12.7, 3.32), (pole[0], pole[1], 3.5), 34, 0.19)
for a, b, g in (((1.9, 12.7, 4.35), (-1.9, 9.0, 3.2), 0.3), ((1.8, 12.6, 4.25), (-1.4, 15.9, 3.95), 0.18), ((1.9, 12.6, 4.1), (3.4, 15.9, 4.2), 0.12), ((1.8, 12.6, 3.95), (2.4, 4.0, 3.15), 0.35),
                ((1.85, 12.6, 4.2), (-1.5, 15.9, 4.15), 0.28), ((1.2, 12.6, 7.1), (-2.2, -8, 6.6), 0.7), ((2.4, 12.6, 7.1), (1.0, -8, 6.4), 0.8), ((1.5, 12.6, 7.1), (-6, 22, 6.8), 0.4)):
    wire(a, b, g)

# ---------------------------------------------------------------- the shop across the end
K.STAGE[0] = "shop"
Y = SHOP_Y
x0, x1 = -1.35, 3.35
box(-4.2, x0, Y - 0.02, Y + 0.3, 0, 5.6, "plaster", 0.01, "shop wall")
box(x1, 5.5, Y - 0.02, Y + 0.3, 0, 5.6, "plaster", 0.01, "shop wall")
for a, b, c, d in ((x0, x1, 2.55, 4.0), (x0, x1, 5.15, 5.6), (x0, -0.85, 4.0, 5.15), (0.85, 1.65, 4.0, 5.15), (3.1, x1, 4.0, 5.15)):
    box(a, b, Y - 0.02, Y + 0.3, c, d, "ochre", 0.006, "upper wall")
for a, b, warm in ((-0.85, 0.85, 0), (1.65, 3.1, 1)):  # the rooms upstairs
    for c, d, e, f in ((a, b, 4.0, 4.06), (a, b, 5.09, 5.15), (a, a + 0.06, 4.0, 5.15), (b - 0.06, b, 4.0, 5.15), (a, b, 4.78, 4.82), ((a + b) / 2 - 0.03, (a + b) / 2 + 0.03, 4.0, 5.15)):
        box(c, d, Y + 0.04, Y + 0.1, e, f, "timber", 0.004, "upper frame")
    box(a, b, Y + 0.068, Y + 0.072, 4.0, 5.15, "glass", 0, "upper pane")
    sheet(lambda u, v: (a + (b - a) * u, Y + 0.2 + 0.03 * math.sin(u * 60 + math.sin(u * 13)), 4.0 + 1.15 * v), 120, 3, ["cloth_pale"], name="drape")
    box(a - 0.1, b + 0.1, Y - 0.14, Y + 0.02, 3.93, 4.0, "curb", 0.01, "upper sill")
    box(a, b, Y + 0.6, Y + 0.62, 3.9, 5.3, "room", 0, "upper room")
    if warm:
        K.light("upper lamp", "AREA", ((a + b) / 2, Y + 0.5, 4.6), 16 * float(OPTS.get("lamps", 1.0)), (1.0, 0.55, 0.3), 1.0, (math.pi / 2, 0, 0))


def roof_tiles(xa, xb, y, z):
    """The main roof's lip seen from below: a board, then the round tile ends in a row."""
    box(xa, xb, y - 0.5, y + 0.3, z, z + 0.05, "wood", 0.006, "shop soffit")
    box(xa, xb, y - 0.53, y - 0.49, z - 0.05, z + 0.09, "timber", 0.006, "shop fascia")
    for i in range(int((xb - xa) / 0.25)):
        x = xa + 0.12 + i * 0.25
        pipe([(x, y - 0.58, z + 0.13), (x, y + 1.6, z + 1.0)], 0.074, "tile", "shop tile", res=6)
        sheet(lambda u, v: (x + 0.125 + 0.07 * math.cos(math.pi * (1 + v)), y - 0.56 + 2.1 * u, z + 0.13 + 0.86 * u + 0.05 * math.sin(math.pi * (1 + v))), 1, 8, ["tile"], name="trough")


roof_tiles(-4.4, 5.4, Y, 5.55)
box(-4.2, 5.3, Y + 2.6, Y + 6, 0, 6.0, "plaster", 0, "shop mass")
pipe([(-1.62, Y - 0.1, 0.1), (-1.62, Y - 0.1, 5.5)], 0.055, "pipe", "shop pipe")

box(x0, x1, Y - 0.14, Y - 0.04, 2.92, 3.72, "white", 0.008, "sign board")
for a, b, c, d in ((x0, x1, 2.90, 2.94), (x0, x1, 3.70, 3.74), (x0, x0 + 0.04, 2.9, 3.74), (x1 - 0.04, x1, 2.9, 3.74)):
    box(a, b, Y - 0.16, Y - 0.03, c, d, "plate", 0.005, "sign frame")
for a, b, c, d in ((x0 + 0.1, x1 - 0.1, 3.0, 3.015), (x0 + 0.1, x1 - 0.1, 3.625, 3.64), (x0 + 0.1, x0 + 0.115, 3.0, 3.64), (x1 - 0.115, x1 - 0.1, 3.0, 3.64)):
    box(a, b, Y - 0.1425, Y - 0.14, c, d, "ink_red", 0, "sign line")
lathe([(0.0, 0.004), (0.225, 0.004), (0.228, 0.0)], "ink_red", (-0.83, Y - 0.141, 3.32), "sign disc", 64, (math.pi / 2, 0, 0))
text("쌀", (-0.83, Y - 0.146, 3.315), 0.27, "ink_white")
text("샛별", (0.12, Y - 0.1425, 3.315), 0.62, "ink_blue", space=1.08)
text("상회", (1.42, Y - 0.1425, 3.315), 0.62, "ink_red", space=1.08)
text("연탄  과자", (2.62, Y - 0.1425, 3.44), 0.17, "ink_blue", font="font_dohyeon")
text("채소  빙과", (2.62, Y - 0.1425, 3.2), 0.17, "ink_blue", font="font_dohyeon")


def awning_mat(name, rgb):
    """Canvas: light comes through it, and it has been out in the weather."""
    m = look.weather(K.fabric(name, rgb, 0.85, 0.5), ao=0.0, streak=0.8, damp=0.0, soak=0.3)
    N, L = m.node_tree.nodes, m.node_tree.links
    tr, mx, b = N.new("ShaderNodeBsdfTranslucent"), N.new("ShaderNodeMixShader"), N["Principled BSDF"]
    L.new(b.inputs["Base Color"].links[0].from_socket, tr.inputs[0])
    mx.inputs[0].default_value = 0.35
    L.new(b.outputs[0], mx.inputs[1])
    L.new(tr.outputs[0], mx.inputs[2])
    L.new(mx.outputs[0], N["Material Output"].inputs["Surface"])
    return m


M["teal"], M["canvas"] = awning_mat("teal", (0.02, 0.17, 0.19)), awning_mat("canvas", (0.55, 0.54, 0.5))


def awning(u, v):
    x = -1.5 + 5.0 * u
    sag = 0.03 * math.sin(u * 31) + 0.02 * K.fbm(x, v, 2.0, 3)
    if v < 0.8:
        k = v / 0.8
        return (x, Y - 0.1 - 0.85 * k, 2.88 - 0.30 * k + sag * k)
    k = (v - 0.8) / 0.2
    return (x, Y - 0.95 - 0.012 * k + 0.02 * k * math.sin(u * 47), 2.58 + sag - 0.16 * k - 0.018 * k * abs(math.sin(u * 5.0 / 0.25 * math.pi / 2)))


sheet(awning, 200, 20, ["teal", "canvas"], lambda u, v: int((u * 5.0) % 0.86 > 0.6), "awning", 0.003)
pipe([(-1.5, Y - 0.93, 2.56), (3.5, Y - 0.93, 2.56)], 0.011, "bars", "awning rail")
for x in (-1.0, 0.6, 1.9, 3.2):
    pipe([(x, Y - 0.02, 2.1), (x, Y - 0.92, 2.55)], 0.009, "bars", "awning stay")

# front: posts, sills, glazing bars, a door that stands open
door = (1.28, 2.18)
for x in (x0, -0.45, 0.42, door[0] - 0.06, door[1], x1 - 0.1):
    box(x, x + 0.1, Y - 0.06, Y + 0.06, 0, 2.55, "timber", 0.006, "shop post")
for a, b in ((x0, door[0]), (door[1], x1)):
    box(a, b, Y - 0.02, Y + 0.03, 0.06, 0.68, "green", 0.006, "shop panel")
    for c, d, t in ((0.0, 0.1, 0.07), (0.66, 0.74, 0.09), (1.98, 2.04, 0.045), (2.44, 2.55, 0.07)):
        box(a, b, Y - t, Y + 0.05, c, d, "timber", 0.005, "shop rail")
    n = max(2, round((b - a) / 0.42))
    for i in range(1, n):
        x = a + (b - a) * i / n
        box(x - 0.016, x + 0.016, Y - 0.03, Y + 0.02, 0.74, 2.44, "timber", 0.004, "shop mullion")
    box(a, b, Y - 0.002, Y + 0.002, 0.74, 2.44, "glass", 0, "shop pane")
box(door[0], door[1], Y - 0.07, Y + 0.05, 2.44, 2.55, "timber", 0.005, "door head")
box(door[0] - 0.1, door[1] + 0.1, Y - 0.42, Y + 0.1, 0, 0.13, "curb", 0.014, "shop step")
made = len(K.PARTS)  # the leaf, hinged on the right post
for a, b, c, d in ((0, 0.08, 0.14, 2.42), (0.78, 0.86, 0.14, 2.42), (0, 0.86, 0.14, 0.26), (0, 0.86, 0.92, 1.0), (0, 0.86, 2.34, 2.42), (0, 0.86, 1.64, 1.68)):
    K.box("door stile", a, b, -0.02, 0.02, c, d, M["timber"], 0.004)
K.box("door panel", 0.08, 0.78, -0.008, 0.008, 0.26, 0.92, M["green"], 0.004)
K.box("door pane", 0.08, 0.78, -0.002, 0.002, 1.0, 2.34, M["glass"], 0)
T = Matrix.Translation((door[1], Y - 0.04, 0)) @ Matrix.Rotation(math.radians(180 + 62), 4, "Z")
for o, _ in K.PARTS[made:]:
    o.matrix_world = T @ Matrix.Translation(o.location)

# inside: a lit room, shelves to the ceiling and what they hold
D = Y + 2.5
box(x0, x1, Y + 0.05, D, -0.02, 0.12, "wood", 0, "shop floor")
box(x0, x1, D, D + 0.04, 0, 2.7, "wood", 0, "shop back")
box(x0 - 0.04, x0, Y, D, 0, 2.7, "wood", 0, "shop side")
box(x1, x1 + 0.04, Y, D, 0, 2.7, "wood", 0, "shop side")
box(x0, x1, Y + 0.05, D, 2.62, 2.7, "room", 0, "shop ceiling")
for x, w in ((0.2, 20), (1.75, 26)):
    box(x - 0.55, x + 0.55, Y + 1.0, Y + 1.04, 2.53, 2.565, "tube", 0.012, "tube")
    K.light("shop tube", "AREA", (x, Y + 1.02, 2.5), w * 4.2 * float(OPTS.get("lamps", 1.0)), (1.0, 0.74, 0.44), 1.1, (0, 0, 0), size_y=0.12)
lamp((1.72, Y - 0.35, 2.3), (1.72, Y - 0.02, 2.5), 15, 0.13)

PACK = [K.principled(f"pack{i}", c, 0.32) for i, c in enumerate(((0.5, 0.03, 0.02), (0.6, 0.28, 0.03), (0.03, 0.22, 0.07), (0.62, 0.55, 0.38), (0.03, 0.10, 0.28), (0.55, 0.10, 0.16), (0.35, 0.2, 0.08)))]


def packet(x, y, z, w, h, mat):
    """A crisp packet: a pillow with crimped ends and a label."""
    made_ = sheet(lambda u, v: (x + w * (u - 0.5), y - 0.032 * (math.sin(math.pi * u) * math.sin(math.pi * v)) ** 0.5 - 0.003 * math.sin(v * 50) * (v < 0.08 or v > 0.92), z + h * v), 12, 16, [mat], name="packet", thick=0.004)
    lathe([(0.0, 0.0), (w * 0.26, 0.0)], PACK[3] if mat is not PACK[3] else PACK[0], (x, y - 0.034, z + h * 0.55), "label", 20, (math.pi / 2, 0, 0))
    return made_


GOODS = [(m, k) for m, n in (("russian_food_cans_01", 3), ("long_life_food", 4), ("wine_bottles_01", 4)) for k in range(n)]


def shelf(xa, xb, y, zs, depth=0.26, fill=0.93):
    for z in zs:
        box(xa, xb, y - depth, y, z - 0.025, z, "timber", 0.004, "shelf")
        x = xa + 0.06
        while x < xb - 0.08:
            if R.random() > fill:
                x += 0.1
                continue
            if R.random() < 0.38:
                w = R.uniform(0.11, 0.16)
                mat = R.choice(PACK)
                for k in range(R.randint(1, 3)):
                    if x + w < xb:
                        packet(x + w / 2, y - depth + 0.09, z, w, w * 1.4, mat)
                    x += w + 0.012
            else:
                mid, k = R.choice(GOODS)
                for _ in range(R.randint(2, 4)):
                    _, mn, mx = K.model_variants(mid)[k % len(K.model_variants(mid))]
                    w = max(mx.x - mn.x, mx.y - mn.y)
                    if x + w > xb:
                        break
                    K.place_variant(mid, x + w / 2, y - depth + 0.02 + w / 2, z, 180 + R.uniform(-15, 15), k=k)
                    x += w + 0.01
            x += R.uniform(0.01, 0.05)


shelf(x0 + 0.05, x1 - 0.05, D, (0.42, 0.80, 1.18, 1.56, 1.94))
shelf(x0 + 0.1, door[0] - 0.1, Y + 0.55, (0.95, 1.32))
shelf(door[1] + 0.15, x1 - 0.1, Y + 0.5, (0.95, 1.32, 1.7))
for a in (x0 + 0.05, 0.4, 1.9, x1 - 0.09):
    box(a, a + 0.04, D - 0.27, D, 0.12, 2.3, "timber", 0.004, "shelf post")
for i, z in enumerate((2.28, 2.02, 1.78)):  # packets on a string by the door
    packet(1.42 + 0.03 * (i % 2), Y - 0.0, z - 0.2, 0.15, 0.19, PACK[i % 3])

# signs in the window
for x, z, w, h, mat, ink, words, size in ((-0.72, 1.16, 0.46, 0.62, "paper", "ink_red", (("두부", 0.12, 0.2), ("매일 아침", -0.17, 0.085)), 0),
                                         (0.42, 1.72, 0.6, 0.27, "redcloth", "ink_white", (("라면", 0.0, 0.2),), 0), (2.75, 1.3, 0.62, 0.34, "paper", "ink_black", (("얼 음", 0.0, 0.2),), 0)):
    sheet(lambda u, v: (x + w * (u - 0.5), Y - 0.085 - 0.012 * math.sin(u * 5 + v * 3), z + h * v), 10, 10, [mat], name="notice", thick=0.002)
    for t, dz, sz in words:
        text(t, (x, Y - 0.101, z + h / 2 + dz), sz, ink, font="font_dohyeon" if sz < 0.1 else "font_blackhansans")
box(x0 - 0.36, x0 - 0.12, Y - 0.2, Y - 0.1, 1.72, 2.5, K.paper("lightbox", (0.8, 0.74, 0.6), (1.0, 0.82, 0.55), 1.3), 0.01, "light box")
for i, ch in enumerate("담배"):
    text(ch, (x0 - 0.24, Y - 0.2015, 2.3 - i * 0.36), 0.27, "ink_red")

# in front: a fruit stand, crates, rice sacks, a stool, pots
for i in range(4):
    box(x0 + 0.12, 0.95, Y - 0.98 + i * 0.19, Y - 0.98 + i * 0.19 + 0.183, 0.70, 0.735, "timber", 0.005, "stand top")
for x in (x0 + 0.16, -0.25, 0.86):
    for y in (Y - 0.95, Y - 0.3):
        box(x, x + 0.06, y, y + 0.06, 0, 0.70, "timber", 0.005, "stand leg")
box(x0 + 0.12, 0.95, Y - 0.97, Y - 0.93, 0.6, 0.70, "timber", 0.005, "stand apron")


def orange(objs):
    for o in objs:
        for sl in getattr(o, "material_slots", ()):
            N, L = sl.material.node_tree.nodes, sl.material.node_tree.links
            b = next(n for n in N if n.type == "BSDF_PRINCIPLED")
            h = N.new("ShaderNodeHueSaturation")
            h.inputs["Hue"].default_value, h.inputs["Saturation"].default_value = 0.455, 1.25
            L.new(b.inputs["Base Color"].links[0].from_socket, h.inputs["Color"])
            L.new(h.outputs[0], b.inputs["Base Color"])


for x, mid, d, hook in ((-0.62, "lemon", 0.07, orange), (0.02, "food_apple_01", 0.078, None)):
    lathe([(0.0, 0.0), (0.17, 0.0), (0.24, 0.10), (0.25, 0.10), (0.18, -0.006)], K.textured("basket" + mid, "hessian_230", 0.14, value=0.8, sat=1.5, tint=(1.0, 0.72, 0.42), normal=2.5), (x, Y - 0.72, 0.742), "basket")
    pile(mid, x, Y - 0.72, 0.775, 0.17, 34, d, hook)
box(0.42, 0.74, Y - 0.85, Y - 0.6, 0.74, 0.79, "plate", 0.01, "scale base")  # a dial scale
box(0.48, 0.68, Y - 0.78, Y - 0.66, 0.79, 0.98, K.principled("scale", (0.03, 0.17, 0.2), 0.4), 0.03, "scale")
lathe([(0.0, 0.008), (0.085, 0.006), (0.09, -0.01)], "ink_white", (0.58, Y - 0.785, 0.9), "scale dial", 40, (math.pi / 2, 0, 0))
box(0.577, 0.583, Y - 0.798, Y - 0.794, 0.9, 0.965, "ink_black", 0, "needle")
lathe([(0.0, 0.0), (0.13, 0.0), (0.16, 0.03)], "chrome", (0.58, Y - 0.72, 0.99), "scale pan", 40)
sheet(lambda u, v: (-0.36 + 0.26 * u, Y - 1.0 - 0.02 * math.sin(u * 12) * v, 0.742 - 0.34 * v + 0.0 * u), 24, 10, ["cloth_pale", "cloth"], lambda u, v: int((u * 7) % 1 > 0.6), "cloth", 0.004)


def slat_crate(x, y, w=0.5, d=0.34, h=0.3, yaw=0.0, bottles=True, z=0.0):
    made_ = len(K.PARTS)
    for i in range(4):
        zz = 0.01 + i * (h / 4)
        for yy in (-d / 2, d / 2 - 0.012):
            K.box("slat", -w / 2, w / 2, yy, yy + 0.012, zz, zz + h / 4 - 0.014, M["crate"], 0.002)
        for xx in (-w / 2, w / 2 - 0.012):
            K.box("slat", xx, xx + 0.012, -d / 2, d / 2, zz, zz + h / 4 - 0.014, M["crate"], 0.002)
    for xx in (-w / 2 + 0.014, w / 2 - 0.044):
        for yy in (-d / 2 + 0.013, d / 2 - 0.043):
            K.box("crate post", xx, xx + 0.03, yy, yy + 0.03, 0, h, M["crate"], 0.002)
    K.box("crate floor", -w / 2, w / 2, -d / 2, d / 2, 0.005, 0.02, M["crate"], 0)
    T_ = Matrix.Translation((x, y, z)) @ Matrix.Rotation(math.radians(yaw), 4, "Z")
    for o, _ in K.PARTS[made_:]:
        o.matrix_world = T_ @ Matrix.Translation(o.location)
        o["rest"] = (R.random() * 3, R.random() * 3, R.random() * 3)
    if bottles:
        for i in range(6):
            for j in range(4):
                q = T_ @ Vector((-w / 2 + 0.075 + i * (w - 0.15) / 5, -d / 2 + 0.07 + j * (d - 0.14) / 3, 0.03))
                K.place_variant("wine_bottles_01", q.x, q.y, q.z, R.uniform(0, 360), height=0.3, k=R.choice((1, 2)))


M["crate"] = scan("crate", "weathered_planks", 0.9, value=1.1, sat=0.8, damp=0.15, soak=0.25, ao=0.05)
slat_crate(-0.28, Y - 0.72, yaw=2)
slat_crate(2.86, Y - 0.55, 0.56, 0.36, 0.3, -3)
slat_crate(2.88, Y - 0.55, 0.56, 0.36, 0.3, 2, True, 0.305)
K.place("plastic_crate_03", 0.42, Y - 1.2, 0, 4, height=0.28)
for i in range(6):
    K.place("food_apple_01", 0.27 + 0.06 * i, Y - 1.2 + 0.05 * (-1) ** i, 0.2, 40 * i, height=0.075)


def sack(x, y, z, w, d, h, yaw):
    def f(u, v):
        a, b = 2 * math.pi * u, math.pi * (v - 0.5)
        c = math.copysign(abs(math.cos(a)) ** 0.55, math.cos(a)), math.copysign(abs(math.sin(a)) ** 0.55, math.sin(a))
        k = math.cos(b) ** 0.45
        p = Vector((w / 2 * c[0] * k, d / 2 * c[1] * k, h / 2 * math.copysign(abs(math.sin(b)) ** 0.8, b)))
        q = 1 - abs(2 * u - 1)  # the same at both ends of the seam
        p *= 1 + 0.07 * K.fbm(q * 3 + x, v * 3 + z, 1.6, 2, y) + 0.035 * K.fbm(q * 9 + x, v * 2.5 + z, 3.0, 3, y)
        p.z -= 0.02 * math.exp(-((c[0] * 0.5) ** 2) * 9)
        return Matrix.Translation((x, y, z + h / 2)) @ Matrix.Rotation(math.radians(yaw), 4, "Z") @ p
    sheet(f, 128, 48, ["sack"], name="sack")
    pipe([f(i / 40, 0.5) for i in range(41)], 0.0035, "sack", "seam", res=2)


for i, yaw in enumerate((3, -5, 6)):
    sack(-1.02, Y - 1.12 - 0.02 * i, 0.02 + i * 0.185, 0.66, 0.42, 0.21, yaw)
K.place("wooden_stool_01", 1.02, Y - 1.25, 0, 20, height=0.42)
lathe([(0.0, 0.0), (0.10, 0.0), (0.15, 0.085), (0.157, 0.088), (0.153, 0.094), (0.142, 0.084), (0.095, 0.008), (0.0, 0.008)], K.principled("basin", (0.03, 0.19, 0.30), 0.35), (1.02, Y - 1.25, 0.425), "basin")
pot(-1.2, Y - 1.65, "anthurium_botany_01", 0.32, 0.22, k=1)
K.place("potted_plant_02", -0.82, Y - 1.72, 0, 130, height=0.42)
K.place("metal_jug", 3.15, Y - 1.15, 0, 30, height=0.48)
K.place("cardboard_box_01", 1.5, D - 0.5, 0.12, 12, height=0.3)

# ---------------------------------------------------------------- what the ground collects
K.STAGE[0] = "litter"
for _ in range(34):  # weeds in the joint between curb and ground
    s = R.choice((-1, 1))
    y, e = R.uniform(0.8, 14.5), {-1: 0.45, 1: 0.37}[s]
    if not (s < 0 and (2.8 < y < 4.3 or 9.2 < y < 10.9)):
        k = R.randrange(3)
        _, mn, mx = K.model_variants("weed_plant_02")[k]
        K.place_variant("weed_plant_02", px(s, e + R.uniform(-0.01, 0.02)), y, -0.005, R.uniform(0, 360), k=k, scale=R.uniform(0.06, 0.15) / max(mx.x - mn.x, mx.y - mn.y))
leaf = K.principled("leaf", (0.36, 0.17, 0.02), 0.45)
leaf2 = K.principled("leaf2", (0.24, 0.22, 0.03), 0.45)
for _ in range(46):
    x, y, a, ln = R.uniform(-1.1, 1.8), R.uniform(0.7, 15), R.uniform(0, 6.3), R.uniform(0.03, 0.055)
    sheet(lambda u, v: (x + ln * ((u - 0.5) * math.cos(a) - (v - 0.5) * 0.5 * math.sin(math.pi * u) * math.sin(a)), y + ln * ((u - 0.5) * math.sin(a) + (v - 0.5) * 0.5 * math.sin(math.pi * u) * math.cos(a)),
                        0.003 + 0.006 * abs(v - 0.5) + 0.008 * (u - 0.5) ** 2), 8, 4, [R.choice((leaf, leaf, leaf2))], name="leaf")

# houses beyond, so the sky is a strip and the puddles have something to mirror
for a, b, c, d, h, m in ((-9, -3.0, -14, 6, 4.6, "plaster"), (3.6, 9, -14, 8.2, 4.4, "ochre"), (-9, -3.0, 7, 15, 4.0, "ochre"), (4.2, 9, 8, 15, 5.4, "plaster"), (-9, 9, -15, -12, 7.0, "brick2")):
    box(a, b, c, d, 0, h, m, 0, "mass")

# ---------------------------------------------------------------- light
w = bpy.data.worlds.new("overcast")
scene.world = w
w.use_nodes = True
WN, WL = w.node_tree.nodes, w.node_tree.links
env = WN.new("ShaderNodeTexEnvironment")
env.image = bpy.data.images.load(K.ASSETS["kloofendal_overcast_puresky"], check_existing=True)
hs = WN.new("ShaderNodeHueSaturation")
hs.inputs["Saturation"].default_value = 0.6
WL.new(env.outputs[0], hs.inputs["Color"])
WL.new(K.mix_rgb(WN, WL, 1.0, hs.outputs[0], (0.74, 0.88, 1.12), "MULTIPLY"), WN["Background"].inputs["Color"])
WN["Background"].inputs["Strength"].default_value = float(OPTS.get("sky", 1.35))
scene.cycles.sample_clamp_indirect = float(OPTS.get("clamp", 6))
if float(OPTS.get("rain", 1)):
    look.rain(scene, (-1.5, 2.0, 0), (2.1, SHOP_Y - 1.0, 4.2), SECONDS or 0.5, FPS, density=14 * float(OPTS.get("rain", 1)))
OPTS.setdefault("haze", 1400)
look.haze(scene, OPTS, lo=(-9, -14, -0.2), hi=(9, 23, 8))

# ---------------------------------------------------------------- shots
SHOT = {
    "start": ((0.05, -0.7, 0.78), (0.28, 16.0, 0.30), 26),  # low over the puddles, the shop small at the end
    "mid": ((0.72, 5.2, 1.32), (0.25, 16.0, 1.72), 26),
    "end": ((0.38, 9.3, 1.45), (0.66, 16.0, 1.40), 26),
    "bike": ((0.35, 4.9, 1.2), (1.9, 7.3, 0.7), 35),
    "pots": ((0.4, 2.9, 0.9), (-1.35, 5.4, 0.45), 35),
}
print(f"built in {time.time() - t0:.1f} s, {len(K.PARTS)} parts")
scene.render.use_motion_blur, scene.render.motion_blur_shutter = True, 0.5
scene.render.fps = int(FPS)
if OPTS.get("blend"):
    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(OUT, "alley.blend"))
for s in SHOTS:
    loc, at, lens = SHOT[s]
    scene.camera = K.camera(s, loc, at, lens)
    scene.frame_set(6)
    scene.render.filepath = os.path.join(OUT, f"render_{s}{OPTS.get('tag', '')}.png")
    t1 = time.time()
    bpy.ops.render.render(write_still=True)
    print(f"{s}: rendered in {time.time() - t1:.1f} s")
