"""A Korean low-floor city bus (11 m class, two doors, full-length roof battery housing), built in code.

    "C:\\Program Files\\blender 5.3\\blender.exe" -b --factory-startup --python-exit-code 1 -P tools/korean_bus.py -- \
        --variant green|blue|all --out ~/.blueprint/kit/korean_city_bus.blend [--check] [--check-dir DIR]
        [--doors 0..1] [--door-type inward|plug] [--lights 0..1] [--drl 0..1] [--camera-mirrors]
        [--shots front,side,...] [--samples 32]
    The kit file holds one bus per variant: green at the origin, blue 5 m to its left (+y).

From a scene script (put this folder on Blender's path):
    import korean_bus as KB
    root = KB.build(variant="green", doors_open=0.0, lights=0.0, drl=1.0, door_type="inward")  # an empty at the origin
    KB.set_doors(root, t, door_type=None)  # 0 shut .. 1 open; "inward" folds the leaves in about their hinges, "plug"
                                           # pushes them out, slides the middle door's apart and swings the front's out
    KB.set_lights(root, lights=None, brake=None, indicators=None, drl=None)  # 0..1 each
    KB.steer(root, radians)   # front wheels about their kingpins, + left, Ackermann, inner wheel held to 40 degrees
    KB.roll(root, metres)     # turns the wheels for a distance driven forward (wheel empties turn about local +Y)

What to keyframe: the setters only write custom properties on the root, and simple-expression drivers (no Python
needed, so an appended copy with scripts disabled still works) carry them to the parts. Keyframe on the root:
    ["doors_open"] 0..1, ["door_plug"] 0 inward / 1 plug, ["steer"] radians (input; the inner wheel turns further),
    ["lights"] head/marker/tail lamps, side markers, cabin strips; ["drl"] running lights and LED signs;
    ["brake"]; ["indicator"]. The default is a daytime look: drl 1, everything else 0.
The wheels' spin is not driven: keyframe the wheel empties' rotation_euler.y (roll() sets it).

Axes: nose along +x, kerb (door) side -y, z up, tyres on z = 0, origin at the middle of the length on the centre line.
Root custom properties carry the sizes a film needs: length, width, height, wheel_radius, front_axle_x, rear_axle_x,
floor_front, floor_rear, front_door_x, middle_door_x (door centres).

What it is: the class of the Hyundai Elec City / New Super Aero City low-floor buses that run Gyeonggi and Seoul routes,
read from public specifications (Hyundai: length 10,995 mm, width 2,490, height 3,400, wheelbase 5,400, track
2,080 / 1,855, tyres 275/70R22.5) and from photographs for what no specification gives (overhangs, door and window
positions, sill and head heights, the livery split): those are estimates. No logo, number, plate text or lettering
anywhere: the LED signs show an even dot grid over a lit route-colour bar, the plates are blank. Every part is its own object (shell,
roof housing, bumpers, each lamp, each window glass and frame, each door leaf, each wheel's tyre and rim, every seat
part, pole and strap) parented to the root, so a film can assemble or animate it.

Variants: "green" (Gyeonggi teal-green over white, black window belt, blue accent) and "blue" (the Gyeonggi public
bus blue of 2024 on the same layout: blue roof, upper and rear, white lower front). Colours are sRGB hex in VARIANTS;
build(colors={...}) overrides any of them.

--check renders stills on the CPU (4 threads, 960x540, --samples) into --check-dir (default <out dir>/check): see
SHOTS (outside views, a straight front, a front close-up, doors open both ways, the wheels at lock, the cabin through
the windows and from inside down the aisle, the three signs close up); other variants get OTHER_VARIANT_SHOTS. The build asserts its
own sizes against the specification (lamp rings and plates may stand OVERHANG_FRONT ahead, wipers 35 mm, window
frames and side lamps OVERHANG_SIDE proud), sweeps both door kinds in 1 % steps for collisions and checks the steering
lock, every time (see check()).
"""
import hashlib
import json
import math
import os
import sys

import bmesh
import bpy
from mathutils import Matrix, Vector

if os.path.dirname(os.path.abspath(__file__)) not in sys.path:  # kitparts sits beside this file
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kitparts  # noqa: E402

# ------------------------------------------------------------------------------------------------ dimensions (metres)
L_OVER, W = 10.995, 2.49       # Hyundai Elec City (2021-) overall length (over the bumpers) and width
BUMPER = 0.012                 # how far the rear bumper stands proud of the shell (the nose has none: its chin is the shell)
L = L_OVER - BUMPER            # the shell
HW, HX = W / 2, L / 2          # half width, half length (front face at x = +HX)
Z_BOT, Z_TOP = 0.26, 3.00      # shell: skirt bottom (ground clearance) and roof skin
POD_TOP = 3.40                 # roof battery housing top = overall height (Hyundai catalogue: 3,400)
R_WHEEL, TYRE_W = 0.478, 0.275  # 275/70R22.5: 22.5" rim + 2 x 0.7 x 275 mm sidewall
AXLE_F, AXLE_R = 2.50, 7.90    # distance of the axles from the front face (wheelbase 5,400; front overhang: photos)
TRACK_F, TRACK_R, DUAL = 2.08, 1.855, 0.33   # track front / rear (centre of the dual pair), dual tyre spacing
ARCH_R = 0.55                  # wheel arch radius about the axle
SILL, HEAD = 1.28, 2.47        # side window sill and head (sill read from photos at 1.26-1.32)
WS_Z0, WS_Z1, WS_Y = 1.00, 2.68, 1.20         # windscreen bottom (at the centre), top, half width
WS_CURVE = 0.12                # the windscreen's lower edge rises this much from the centre to the corners
RAKE, BULGE, DEFORM = 0.06, 0.07, 0.9         # windscreen lean (m per m), plan bulge of the nose, depth of the blend
CHIN, Z_CHIN = 0.10, 0.80      # the lower nose rounds back this far at the skirt, starting at this height
STEER_MAX, KINGPIN = math.radians(40), 0.10   # steering lock of the inner wheel; kingpin inboard of the tyre centre
_wb, _h = AXLE_R - AXLE_F, TRACK_F / 2 - KINGPIN
STEER_IN = math.atan(_wb * math.tan(STEER_MAX) / (_wb + _h * math.tan(STEER_MAX)))  # steer input at full lock
PLUG_OUT = 0.12                # plug doors: how far the leaves first push out (clears the window frames)
OVERHANG_FRONT = 0.008         # lamp rings and the plate may stand this far ahead of the spec length (wipers: 0.035)
OVERHANG_SIDE = 0.013          # window frames and side lamps may stand this far proud of the spec width, a side
RX_F, RX_R, RY, RZ_T, RZ_B = 0.30, 0.20, 0.26, 0.34, 0.06   # shell corner radii: nose, tail, sides, roof, skirt
STEP, FLOOR_LOW, FLOOR_HIGH = 0.34, 0.37, 0.80  # door step, low floor (front to middle door), raised rear floor
RISE_U = 7.22                  # where the rear floor steps up (distance from the front)
FRONT_DOOR, MID_DOOR = (0.42, 1.47), (5.85, 7.10)  # door openings, distance from the front (kerb side)
WIN_KERB = [(1.60, 2.95), (3.05, 4.37), (4.47, 5.75), (7.22, 8.62), (8.72, 10.05), (10.15, 10.62)]
WIN_ROAD = [(0.42, 1.47), (1.57, 2.92), (3.02, 4.37), (4.47, 5.82), (5.92, 7.17), (7.27, 8.62), (8.72, 10.05),
            (10.15, 10.62)]
BELT_RISE = (10.4, 2.4)        # the black band's top rises between these distances from the front ...
BELT_TOP = (2.51, 2.96, 2.76)  # ... from this height at the tail to this one, and is this high on the nose
BAND_LOW = 0.80                # foot of the body-colour band under the windscreen (pin line just below it), ref 3
SPLIT_U = 5.30                 # where the lower livery changes from the front colour to the rear colour

VARIANTS = {
    "green": dict(upper="#21A89E", roof="#21A89E", lower_front="#F1F3F2", lower_rear="#21A89E", accent="#2152A8",
                  pin="#2152A8", belt="#0A0C0D", pole="#A9B76A", priority="#F2B705", fabric="#27407A",
                  pad="#B9D36A"),
    # Gyeonggi public-bus blue (2024-, buses that cross a city line): the green's layout in process blue (#0085CA on
    # paper, ~#00A4DB in daylight photos, refs 6-7)
    "blue": dict(upper="#0A93D6", roof="#0A93D6", lower_front="#F1F3F2", lower_rear="#0A93D6", accent="#0A93D6",
                 pin="#0A93D6", belt="#0A0C0D", pole="#A9B76A", priority="#E86A8E", fabric="#2E3440",
                 pad="#9FB8D8"),
}
ROUTE = {"green": "#2FBF5A", "blue": "#2F9BFF"}  # the lit bar along the foot of the LED signs
# poles: the Elec City cabin has green-coated poles and rails with grey ball joints and green triangular strap handles
# whatever the livery (refs.md, interior photos: shaded pixels read #8EA03C-#AEB855)


def X(u):
    """World x of a point `u` metres behind the front face."""
    return HX - u


def srgb(hexstr):
    h = hexstr.lstrip("#")
    c = [int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    return tuple(v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4 for v in c)


def smoothstep(t):
    t = min(max(t, 0.0), 1.0)
    return t * t * (3 - 2 * t)


def front_shift(u, y, z):
    """How far the nose is pushed back at (u, y, z): the plan bulge, the windscreen rake and the rounded chin, fading
    out by DEFORM."""
    w = smoothstep(1 - u / DEFORM)
    chin = CHIN * (max(0.0, Z_CHIN - z) / (Z_CHIN - Z_BOT)) ** 2
    return w * (BULGE * (min(abs(y), HW) / HW) ** 2 + RAKE * max(0.0, z - WS_Z0) + chin)


def ws_bot(y):
    """Height of the windscreen's lower edge at y (a smile: lowest in the middle)."""
    return WS_Z0 + WS_CURVE * (min(abs(y), WS_Y) / WS_Y) ** 2


def ws_warp(y, b):
    """Map a straight windscreen rectangle (b from WS_Z0 to WS_Z1) onto the curved one; the top edge stays put."""
    return b + max(0.0, min(1.25, (WS_Z1 - b) / (WS_Z1 - WS_Z0))) * (ws_bot(y) - WS_Z0)


def corner_u(y, hw, ry, rx):
    """Set-back of a rounded front corner (ellipse rx x ry) at lateral position y on a box of half width hw."""
    a = hw - ry
    if abs(y) <= a:
        return 0.0
    s = min(1.0, (abs(y) - a) / ry)
    return rx * (1 - math.sqrt(max(0.0, 1 - s * s)))


def nose_u(y, z, hw, ry, rx, ztop, rz):
    """Set-back of a box's rounded front (radius rx along u, ry at the sides, rz at the top edge) at (y, z)."""
    sy = max(0.0, (abs(y) - (hw - ry)) / ry)
    sz = max(0.0, (z - (ztop - rz)) / rz)
    return rx * (1 - math.sqrt(max(0.0, 1 - sy * sy - sz * sz)))


def front_u(y, z):
    """Distance behind the front face of the shell's outer skin at (y, z) (above the skirt's own rounding)."""
    u0 = nose_u(y, z, HW, RY, RX_F, Z_TOP, RZ_T)
    return u0 + front_shift(u0, y, z)


# ------------------------------------------------------------------------------------------------ mesh helpers
def axis(lo, hi, rlo, rhi, step, n, extra=()):
    a, b = lo + rlo, hi - rhi
    pts = [lo + rlo * i / n for i in range(n)] if rlo > 1e-6 else []
    m = int(math.ceil((b - a) / step - 1e-9)) if b - a > 1e-6 else 0
    pts += [a + (b - a) * i / m for i in range(m)]
    pts += [b + rhi * i / n for i in range(n + 1)] if rhi > 1e-6 else [b]
    pts += [e for e in extra if a < e < b]
    out = []
    for p in sorted(pts):
        if not out or p - out[-1] > 1e-5:
            out.append(p)
    return out


def lattice_box(lo, hi, rlo, rhi, steps, n=5, extra=((), (), ()), shift=False):
    """A closed box in (u, y, z) with rounded edges (per side radii, elliptic where two differ), as a bmesh in world
    coordinates. shift=True pushes the nose back like the shell (front_shift) so parts stay on it."""
    rlo = [min(rlo[k], (hi[k] - lo[k]) / 2) for k in range(3)]
    rhi = [min(rhi[k], (hi[k] - lo[k]) / 2) for k in range(3)]
    co = [axis(lo[k], hi[k], rlo[k], rhi[k], steps[k], n, extra[k]) for k in range(3)]
    nx, ny, nz = (len(c) - 1 for c in co)
    bm = bmesh.new()
    V = {}

    def place(p):
        c, d = [], []
        for k in range(3):
            ck = min(max(p[k], lo[k] + rlo[k]), hi[k] - rhi[k])
            c.append(ck)
            d.append(p[k] - ck)
        q2 = sum((d[k] / (rlo[k] if d[k] < 0 else rhi[k])) ** 2 for k in range(3) if abs(d[k]) > 1e-12)
        if q2 > 1e-12:
            s = 1 / math.sqrt(q2)
            p = [c[k] + d[k] * s for k in range(3)]
        u, y, z = p
        if shift:
            u += front_shift(u, y, z)
        return (X(u), y, z)

    def v(i, j, k):
        key = (i, j, k)
        if key not in V:
            V[key] = bm.verts.new(place((co[0][i], co[1][j], co[2][k])))
        return V[key]

    for i in (0, nx):
        for j in range(ny):
            for k in range(nz):
                bm.faces.new((v(i, j, k), v(i, j + 1, k), v(i, j + 1, k + 1), v(i, j, k + 1)))
    for j in (0, ny):
        for i in range(nx):
            for k in range(nz):
                bm.faces.new((v(i, j, k), v(i + 1, j, k), v(i + 1, j, k + 1), v(i, j, k + 1)))
    for k in (0, nz):
        for i in range(nx):
            for j in range(ny):
                bm.faces.new((v(i, j, k), v(i + 1, j, k), v(i + 1, j + 1, k), v(i, j + 1, k)))
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-6)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    return bm


def local_box(lo, hi, rlo, rhi, steps, n=3):
    """lattice_box in plain local x, y, z (no nose mapping): for parts built about their own origin."""
    return lattice_box((HX - hi[0], lo[1], lo[2]), (HX - lo[0], hi[1], hi[2]), (rhi[0], rlo[1], rlo[2]),
                       (rlo[0], rhi[1], rhi[2]), steps, n=n)


def lathe(prof, seg=48):
    """Revolve a closed profile [(r, w)] about the local Y axis (w along Y)."""
    bm = bmesh.new()
    rings = []
    for s in range(seg):
        a = 2 * math.pi * s / seg
        rings.append([bm.verts.new((r * math.cos(a), w, r * math.sin(a))) for r, w in prof])
    n = len(prof)
    for s in range(seg):
        A, B = rings[s], rings[(s + 1) % seg]
        for i in range(n):
            j = (i + 1) % n
            bm.faces.new((A[i], A[j], B[j], B[i]))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    return bm


def tube_bm(pts, r, seg=12, cap=True, bm=None):
    bm = bm or bmesh.new()
    first = lambda t: t.cross(Vector((0, 0, 1)) if abs(t.z) < 0.9 else Vector((1, 0, 0))).normalized()  # noqa: E731
    rings = [[bm.verts.new(p) for p in ring] for ring in kitparts.tube_rings(pts, r, seg, first)]
    for A, B in zip(rings, rings[1:]):
        for k in range(seg):
            bm.faces.new((A[k], A[(k + 1) % seg], B[(k + 1) % seg], B[k]))
    if cap:
        bm.faces.new(list(reversed(rings[0])))
        bm.faces.new(rings[-1])
    return bm


def strap_handle(w=0.11, h=0.13, rc=0.022, n=6):
    """The closed centre line (dx, dz) of a rounded-triangle strap handle hanging from (0, 0): apex up, a flat grip
    at the foot; the first point is repeated at the end."""
    corners = [(0.0, -0.005), (w / 2, -h), (-w / 2, -h)]
    pts = []
    for i, c in enumerate(corners):
        p, q = Vector(corners[i - 1]), Vector(corners[(i + 1) % 3])
        cv = Vector(c)
        a, b = cv + (p - cv).normalized() * rc, cv + (q - cv).normalized() * rc
        for k in range(n + 1):  # a quadratic corner from a to b about c
            t = k / n
            pts.append(tuple((1 - t) ** 2 * a + 2 * (1 - t) * t * cv + t * t * b))
    pts.append(pts[0])
    return pts


def prism_bm(prof_xz, y0, y1):
    """Extrude a closed polygon in the x-z plane between y0 and y1."""
    bm = bmesh.new()
    A = [bm.verts.new((x, y0, z)) for x, z in prof_xz]
    B = [bm.verts.new((x, y1, z)) for x, z in prof_xz]
    n = len(prof_xz)
    for i in range(n):
        j = (i + 1) % n
        bm.faces.new((A[i], A[j], B[j], B[i]))
    bm.faces.new(A)
    bm.faces.new(list(reversed(B)))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    return bm


def rrect(a0, a1, b0, b1, rc, k=4):
    """Points round a rounded rectangle, counter-clockwise from the lower right corner."""
    rc = min(rc, (a1 - a0) / 2, (b1 - b0) / 2)
    pts = []
    for (ca, cb, s) in ((a1 - rc, b0 + rc, -90), (a1 - rc, b1 - rc, 0), (a0 + rc, b1 - rc, 90), (a0 + rc, b0 + rc, 180)):
        for i in range(k + 1):
            t = math.radians(s + 90 * i / k)
            pts.append((ca + rc * math.cos(t), cb + rc * math.sin(t)))
    return pts


def ring_bm(fn, rect, din, dout, rc, depth):
    """A flat frame round an opening: inner edge `din` inside the rect, outer `dout` outside, rounded corners, made solid
    by `depth` along fn's normal offset (fn(a, b, off) -> point; off > 0 is outward)."""
    a0, a1, b0, b1 = rect
    inner = rrect(a0 + din, a1 - din, b0 + din, b1 - din, rc)
    outer = rrect(a0 - dout, a1 + dout, b0 - dout, b1 + dout, rc + din + dout)
    bm = bmesh.new()
    lay = []
    for off in (0.0, depth):
        lay.append(([bm.verts.new(fn(a, b, off)) for a, b in inner], [bm.verts.new(fn(a, b, off)) for a, b in outer]))
    n = len(inner)
    for i in range(n):
        j = (i + 1) % n
        (i0, o0), (i1, o1) = lay
        bm.faces.new((i1[i], i1[j], o1[j], o1[i]))   # front
        bm.faces.new((i0[j], i0[i], o0[i], o0[j]))   # back
        bm.faces.new((o0[i], o1[i], o1[j], o0[j]))   # outer rim
        bm.faces.new((i0[j], i1[j], i1[i], i0[i]))   # inner rim
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    return bm


def patch_bm(fn, a0, a1, b0, b1, na=8, nb=4, uv=True):
    """A single-sided grid on a surface fn(a, b) with a UV map in metres (a, b)."""
    bm = bmesh.new()
    G = [[bm.verts.new(fn(a0 + (a1 - a0) * i / na, b0 + (b1 - b0) * j / nb)) for j in range(nb + 1)] for i in range(na + 1)]
    lay = bm.loops.layers.uv.new("UVMap") if uv else None
    for i in range(na):
        for j in range(nb):
            f = bm.faces.new((G[i][j], G[i + 1][j], G[i + 1][j + 1], G[i][j + 1]))
            if lay:
                for loop, (ii, jj) in zip(f.loops, ((i, j), (i + 1, j), (i + 1, j + 1), (i, j + 1))):
                    loop[lay].uv = ((a1 - a0) * ii / na, (b1 - b0) * jj / nb)
    return bm


# ------------------------------------------------------------------------------------------------ materials
def new_mat(name):
    m = bpy.data.materials.get(name)
    if m:
        return m, None, None, None
    m, b = kitparts.material(name)
    return m, m.node_tree.nodes, m.node_tree.links, b


def plain(name, rgb, rough=0.5, metal=0.0, coat=0.0, noise=0.0):
    m, N, Lk, b = new_mat(name)
    if b is None:
        return m
    b.inputs["Base Color"].default_value = (*rgb, 1)
    b.inputs["Roughness"].default_value = rough
    b.inputs["Metallic"].default_value = metal
    b.inputs["Coat Weight"].default_value = coat
    b.inputs["Coat Roughness"].default_value = 0.04
    if noise:  # a little colour wander, in the object's own coordinates (moves with the bus)
        tc, nz, mr = N.new("ShaderNodeTexCoord"), N.new("ShaderNodeTexNoise"), N.new("ShaderNodeMix")
        nz.inputs["Scale"].default_value = 9.0
        nz.inputs["Detail"].default_value = 6.0
        Lk.new(tc.outputs["Object"], nz.inputs["Vector"])
        mr.data_type = "RGBA"
        mr.blend_type = "MULTIPLY"
        mr.inputs[0].default_value = noise
        mr.inputs[6].default_value = (*rgb, 1)
        Lk.new(nz.outputs["Color"], mr.inputs[7])
        bright = N.new("ShaderNodeHueSaturation")
        bright.inputs["Value"].default_value = 1.9
        Lk.new(mr.outputs[2], bright.inputs["Color"])
        Lk.new(bright.outputs["Color"], b.inputs["Base Color"])
    return m


def glass(name, tint):
    """Thin glass: Transparent mixed with Glossy by Fresnel, no refraction, no reflection off the inner face."""
    m = bpy.data.materials.get(name)
    if m:
        return m
    m, gl = kitparts.material(name, bsdf="ShaderNodeBsdfGlossy")
    gl.inputs["Roughness"].default_value = 0.02
    return kitparts.thin_glass(m, tint, gl.outputs[0], 1.52, front_only=True)


def lamp_mat(name, lens, emit, strength, attr="lights"):
    """A lamp lens: Emission Strength = strength x the object's `attr` property (0 = off, 1 = on); it glows from its
    front face only, so a lens seen from behind is dark."""
    m, N, Lk, b = new_mat(name)
    if b is None:
        return m
    b.inputs["Base Color"].default_value = (*lens, 1)
    b.inputs["Roughness"].default_value = 0.08
    b.inputs["Coat Weight"].default_value = 1.0
    b.inputs["Emission Color"].default_value = (*emit, 1)
    Lk.new(_emission_level(N, Lk, attr, strength), b.inputs["Emission Strength"])
    return m


def _emission_level(N, Lk, attr, strength, extra=None):
    """attr property x strength x (front face) [x extra]."""
    a = N.new("ShaderNodeAttribute")
    a.attribute_type, a.attribute_name = "OBJECT", attr
    geo = N.new("ShaderNodeNewGeometry")
    front = N.new("ShaderNodeMath")
    front.operation = "SUBTRACT"
    front.inputs[0].default_value = 1.0
    Lk.new(geo.outputs["Backfacing"], front.inputs[1])
    k = N.new("ShaderNodeMath")
    k.operation = "MULTIPLY"
    Lk.new(a.outputs["Fac"], k.inputs[0])
    Lk.new(front.outputs[0], k.inputs[1])
    level = k.outputs[0]
    for f in [strength] + ([extra] if extra is not None else []):
        n = N.new("ShaderNodeMath")
        n.operation = "MULTIPLY"
        Lk.new(level, n.inputs[0])
        if isinstance(f, (int, float)):
            n.inputs[1].default_value = f
        else:
            Lk.new(f, n.inputs[1])
        level = n.outputs[0]
    return level


def led_mat(name, route, strength=5.0, pitch=0.011, bar=0.028):
    """An LED destination sign that shows no message: a regular grid of dim amber dots (all alike, so nothing reads as
    a letter) over a thin lit bar in the route colour along its foot. UV map in metres, front face only."""
    m, N, Lk, b = new_mat(name)
    if b is None:
        return m
    b.inputs["Base Color"].default_value = (0.02, 0.02, 0.02, 1)
    b.inputs["Roughness"].default_value = 0.35
    uv = N.new("ShaderNodeUVMap")
    sep = N.new("ShaderNodeSeparateXYZ")
    Lk.new(uv.outputs["UV"], sep.inputs[0])
    sc = N.new("ShaderNodeVectorMath")
    sc.operation = "SCALE"
    sc.inputs["Scale"].default_value = 1.0 / pitch
    Lk.new(uv.outputs["UV"], sc.inputs[0])
    fr = N.new("ShaderNodeVectorMath")
    fr.operation = "FRACTION"
    Lk.new(sc.outputs["Vector"], fr.inputs[0])
    sub = N.new("ShaderNodeVectorMath")
    sub.operation = "SUBTRACT"
    sub.inputs[1].default_value = (0.5, 0.5, 0.0)
    Lk.new(fr.outputs["Vector"], sub.inputs[0])
    ln = N.new("ShaderNodeVectorMath")
    ln.operation = "LENGTH"
    Lk.new(sub.outputs["Vector"], ln.inputs[0])
    dot = N.new("ShaderNodeMath")
    dot.operation = "LESS_THAN"
    dot.inputs[1].default_value = 0.30
    Lk.new(ln.outputs["Value"], dot.inputs[0])
    isbar = N.new("ShaderNodeMath")
    isbar.operation = "LESS_THAN"
    isbar.inputs[1].default_value = bar
    Lk.new(sep.outputs["Y"], isbar.inputs[0])
    dim = N.new("ShaderNodeMath")  # dots at 0.3 above the bar, the bar solid at 1
    dim.operation = "MULTIPLY"
    dim.inputs[1].default_value = 0.3
    Lk.new(dot.outputs[0], dim.inputs[0])
    lvl = N.new("ShaderNodeMix")
    lvl.data_type = "FLOAT"
    Lk.new(isbar.outputs[0], lvl.inputs[0])
    Lk.new(dim.outputs[0], lvl.inputs[2])
    lvl.inputs[3].default_value = 1.0
    col = N.new("ShaderNodeMix")
    col.data_type = "RGBA"
    Lk.new(isbar.outputs[0], col.inputs[0])
    col.inputs[6].default_value = (1.0, 0.42, 0.04, 1)
    col.inputs[7].default_value = (*route, 1)
    Lk.new(col.outputs[2], b.inputs["Emission Color"])
    Lk.new(_emission_level(N, Lk, "drl", strength, lvl.outputs[0]), b.inputs["Emission Strength"])
    return m


def paint_mat(name, C):
    """Body paint with clear coat; the livery is painted by position in the object's own coordinates (all body panels
    keep their origin at the bus origin): roof, upper, black window belt, lower front / accent band / lower rear."""
    m, N, Lk, b = new_mat(name)
    if b is None:
        return m
    b.inputs["Roughness"].default_value = 0.33
    b.inputs["Coat Weight"].default_value = 1.0
    b.inputs["Coat Roughness"].default_value = 0.03
    tc, sep = N.new("ShaderNodeTexCoord"), N.new("ShaderNodeSeparateXYZ")
    Lk.new(tc.outputs["Object"], sep.inputs[0])
    x, y, z = sep.outputs[0], sep.outputs[1], sep.outputs[2]

    def op(a, kind, v=0.0):
        n = N.new("ShaderNodeMath")
        n.operation = kind
        for i, s in enumerate((a, v)):
            if isinstance(s, (int, float)):
                n.inputs[i].default_value = s
            else:
                Lk.new(s, n.inputs[i])
        return n.outputs[0]

    def lerp(a, c, f):  # a + f (c - a), a and c numbers or sockets
        return op(a, "ADD", op(f, "MULTIPLY", op(c, "SUBTRACT", a)))

    def mix(fac, a, c):
        n = N.new("ShaderNodeMix")
        n.data_type = "RGBA"
        Lk.new(fac, n.inputs[0])
        for idx, s in ((6, a), (7, c)):
            if isinstance(s, tuple):
                n.inputs[idx].default_value = (*s, 1)
            else:
                Lk.new(s, n.inputs[idx])
        return n.outputs[2]

    # the nose: 1 on the front face, fading to 0 from 0.25 m to 1.6 m back along the sides
    fr = N.new("ShaderNodeMapRange")
    fr.interpolation_type = "SMOOTHSTEP"
    fr.inputs[1].default_value, fr.inputs[2].default_value = X(1.6), X(0.25)
    Lk.new(x, fr.inputs[0])
    fw = fr.outputs[0]
    ay = op(y, "ABSOLUTE")
    ws = op(op(op(op(ay, "DIVIDE", WS_Y), "MINIMUM", 1.0), "POWER", 2.0), "MULTIPLY", WS_CURVE)
    belt_low = lerp(SILL - 0.03, op(ws, "ADD", WS_Z0 - 0.035), fw)     # black from the sill, or from the windscreen
    # the black band's top rises from the tail to just behind the front door (refs 3, 5, 7), then the roof colour
    # curves down over it to the windscreen's top at the corner
    sw = N.new("ShaderNodeMapRange")
    sw.inputs[1].default_value, sw.inputs[2].default_value = X(BELT_RISE[0]), X(BELT_RISE[1])
    Lk.new(x, sw.inputs[0])
    side_top = op(op(sw.outputs[0], "MULTIPLY", BELT_TOP[1] - BELT_TOP[0]), "ADD", BELT_TOP[0])
    belt_top = lerp(side_top, BELT_TOP[2], fw)
    band = op(op(op(ay, "MINIMUM", 1.12), "POWER", 2.0), "MULTIPLY", 0.06)
    band_low = lerp(SILL + 0.2, op(band, "ADD", BAND_LOW), fw)         # body-colour band under the windscreen
    # diagonal split: the front colour reaches further back near the sill
    s = op(op(op(z, "SUBTRACT", 0.3), "MULTIPLY", 0.45), "ADD", x)
    s = op(s, "SUBTRACT", X(SPLIT_U))
    col = mix(op(s, "GREATER_THAN", -0.20), srgb(C["lower_rear"]), srgb(C["accent"]))
    col = mix(op(s, "GREATER_THAN", 0.20), col, srgb(C["lower_front"]))
    zb = op(z, "SUBTRACT", band_low)
    pin = op(op(op(zb, "GREATER_THAN", -0.026), "MULTIPLY", op(zb, "LESS_THAN", -0.010)), "MULTIPLY", op(fw, "GREATER_THAN", 0.5))
    col = mix(pin, col, srgb(C["pin"]))
    col = mix(op(zb, "GREATER_THAN", 0.0), col, srgb(C["upper"]))
    col = mix(op(z, "GREATER_THAN", belt_low), col, srgb(C["belt"]))
    col = mix(op(z, "GREATER_THAN", belt_top), col, srgb(C["upper"]))
    col = mix(op(z, "GREATER_THAN", op(belt_top, "MAXIMUM", 2.89)), col, srgb(C["roof"]))
    Lk.new(col, b.inputs["Base Color"])
    return m


# ------------------------------------------------------------------------------------------------ builder
# which root property drives each lamp material (each lamp object carries a copy, driven from the root): "lights"
# (head and marker lamps, tail lamps, side markers, cabin strips), "drl" (daytime running lights and the LED signs),
# "brake", "indicator"
LAMP_ATTR = {"head": "lights", "marker": "lights", "marker_amber": "lights", "tail": "lights", "interior_light": "lights",
             "drl": "drl", "led": "drl", "brake": "brake", "amber": "indicator"}
# single-sided parts that must face out of the bus (lamp lenses, plates, glass): add() turns their faces outward
OUT_FACING = {"head", "drl", "marker", "marker_amber", "amber", "tail", "brake", "reverse", "plate", "glass_side",
              "glass_front", "glass_door"}


def orient_out(bm):
    """Turn every face of an open surface away from the bus's long axis (a segment along x at 1.5 m)."""
    bm.normal_update()
    for f in bm.faces:
        c = f.calc_center_median()
        ax = Vector((min(max(c.x, -HX + 1.3), HX - 1.3), 0.0, 1.5))
        if f.normal.dot(c - ax) < 0:
            f.normal_flip()


class Bus:
    def __init__(self, variant, colors, coll, root):
        self.v, self.C, self.coll, self.root = variant, colors, coll, root
        p = f"bus_{variant}"
        self.p = p
        C = colors
        # materials are reused by name: a livery with its own colours gets its own (a hash of the colours in the name)
        if C != VARIANTS.get(variant):
            p = f"{p}.{hashlib.sha1(json.dumps(C, sort_keys=True).encode()).hexdigest()[:8]}"
        self.M = {
            "paint": paint_mat(f"{p}.paint", C),
            "interior": plain("bus.interior_wall", (0.62, 0.63, 0.62), 0.55),
            "ceiling": plain("bus.ceiling", (0.78, 0.79, 0.78), 0.6),
            "black": plain("bus.trim_black", (0.012, 0.013, 0.014), 0.55),
            "gloss": plain("bus.black_gloss", (0.01, 0.011, 0.012), 0.12, coat=1.0),
            "grey": plain("bus.trim_grey", (0.06, 0.065, 0.07), 0.45),
            "rubber": plain("bus.tyre_rubber", (0.018, 0.018, 0.019), 0.82),
            "rim": plain("bus.rim_alloy", (0.72, 0.73, 0.74), 0.28, metal=1.0),
            "hub": plain("bus.hub_dark", (0.20, 0.21, 0.22), 0.4, metal=1.0),
            "chrome": plain("bus.chrome", (0.9, 0.9, 0.9), 0.05, metal=1.0),
            "mirror": plain("bus.mirror_glass", (0.85, 0.87, 0.88), 0.01, metal=1.0),
            "alu": plain("bus.aluminium", (0.55, 0.56, 0.57), 0.35, metal=1.0),
            "glass_side": glass("bus.glass_side_tint", (0.40, 0.43, 0.43)),
            "glass_front": glass("bus.glass_windscreen", (0.86, 0.89, 0.88)),
            "glass_door": glass("bus.glass_door", (0.62, 0.65, 0.65)),
            "floor": plain("bus.floor_vinyl", (0.13, 0.135, 0.14), 0.6, noise=0.35),
            "nosing": plain("bus.step_nosing_yellow", (0.85, 0.62, 0.02), 0.5),
            "seat_shell": plain("bus.seat_shell", (0.30, 0.31, 0.32), 0.45),
            "fabric": plain(f"{p}.seat_fabric", srgb(C["fabric"]), 0.9, noise=0.5),
            "priority": plain(f"{p}.seat_priority", srgb(C["priority"]), 0.9, noise=0.4),
            "pole": plain(f"{p}.pole", srgb(C["pole"]), 0.3, coat=0.5),
            "pad": plain(f"{p}.wheelchair_pad", srgb(C["pad"]), 0.6),
            "strap": plain("bus.strap", (0.18, 0.19, 0.2), 0.7),
            "joint": plain("bus.pole_joint", (0.30, 0.31, 0.32), 0.35, metal=0.6),
            "plate": plain("bus.plate_blank", srgb("#F2C200"), 0.4),
            "dash": plain("bus.dashboard", (0.035, 0.037, 0.04), 0.6),
            "housing": plain("bus.sign_housing", (0.045, 0.047, 0.05), 0.6),
            "head": lamp_mat("bus.lamp_head", (0.9, 0.92, 0.95), (1.0, 0.97, 0.92), 8.0),
            "drl": lamp_mat("bus.lamp_drl", (0.9, 0.92, 0.95), (0.95, 0.97, 1.0), 40.0, attr="drl"),
            "amber": lamp_mat("bus.lamp_indicator", (0.50, 0.15, 0.0), (1.0, 0.30, 0.0), 4.0, attr="indicator"),
            "marker_amber": lamp_mat("bus.lamp_marker_amber", (0.50, 0.15, 0.0), (1.0, 0.30, 0.0), 0.6),
            "tail": lamp_mat("bus.lamp_tail", (0.20, 0.004, 0.004), (1.0, 0.004, 0.002), 0.5),
            "brake": lamp_mat("bus.lamp_brake", (0.20, 0.004, 0.004), (1.0, 0.004, 0.002), 1.2, attr="brake"),
            "marker": lamp_mat("bus.lamp_marker", (0.9, 0.9, 0.9), (1.0, 0.98, 0.95), 6.0),
            "reverse": plain("bus.lamp_reverse_off", (0.85, 0.86, 0.87), 0.05, coat=1.0),
            "led": led_mat(f"{p}.led_sign", srgb(ROUTE.get(variant, "#2FBF5A"))),
            "interior_light": lamp_mat("bus.interior_light", (0.9, 0.9, 0.9), (1.0, 0.96, 0.9), 8.0),
        }
        self.n = 0

    # -- objects
    def add(self, name, bm, mat, parent=None, smooth=None, props=None, loc=None):
        if parent is None and isinstance(mat, str) and mat in OUT_FACING and any(not e.is_manifold for e in bm.edges):
            orient_out(bm)
        me = bpy.data.meshes.new(f"{self.p}.{name}")
        bm.to_mesh(me)
        bm.free()
        if isinstance(mat, (list, tuple)):
            for m in mat:
                me.materials.append(self.M[m] if isinstance(m, str) else m)
        else:
            me.materials.append(self.M[mat] if isinstance(mat, str) else mat)
        if smooth is not None:
            me.shade_smooth()
            me.set_sharp_from_angle(angle=math.radians(smooth))
        o = bpy.data.objects.new(f"{self.p}.{name}", me)
        self.coll.objects.link(o)
        o.parent = parent or self.root
        if loc is not None:
            o.location = loc
        if isinstance(mat, str) and mat in LAMP_ATTR:
            attr = LAMP_ATTR[mat]
            o[attr] = float(self.root.get(attr, 0.0))
            kitparts.driver(o, f'["{attr}"]', self.root, [attr], attr)
        for k, v in (props or {}).items():
            o[k] = v
        self.n += 1
        return o

    def empty(self, name, loc, parent=None, rot=(0, 0, 0)):
        o = bpy.data.objects.new(f"{self.p}.{name}", None)
        o.empty_display_size = 0.3
        self.coll.objects.link(o)
        o.parent = parent or self.root
        o.location, o.rotation_euler = loc, rot
        return o

    def box(self, name, u0, u1, y0, y1, z0, z1, mat, r=0.0, n=3, shift=False, parent=None, step=None, props=None):
        r = r if isinstance(r, (list, tuple)) else (r,) * 5  # front, rear, side, bottom, top
        st = step or (0.2 if shift else 10.0)
        bm = lattice_box((min(u0, u1), min(y0, y1), min(z0, z1)), (max(u0, u1), max(y0, y1), max(z0, z1)),
                         (r[0], r[2], r[3]), (r[1], r[2], r[4]), (st, st, st), n=n, shift=shift)
        return self.add(name, bm, mat, parent=parent, smooth=40 if max(r) > 0 else None, props=props)

    def tube(self, name, pts, r, mat, seg=12, parent=None, props=None):
        return self.add(name, tube_bm(pts, r, seg), mat, parent=parent, smooth=50, props=props)

    def front_patch(self, name, y0, y1, z0, z1, off, mat, na=12, nb=3, surf=front_u):
        fn = lambda y, z: (X(surf(y, z) - off), y, z)  # noqa: E731
        return self.add(name, patch_bm(fn, y0, y1, z0, z1, na, nb), mat)

    # -- shell
    def shell(self):
        cut = bpy.data.collections.new(f"{self.p}.cutters")
        bpy.context.scene.collection.children.link(cut)
        bm = lattice_box((0.0, -HW, Z_BOT), (L, HW, Z_TOP), (RX_F, RY, RZ_B), (RX_R, RY, RZ_T), (0.25, 0.12, 0.12), n=6,
                         extra=((), (), (WS_Z0,)), shift=True)
        o = self.add("body_shell", bm, ["paint", "interior", "black"], props={"part": "body"})
        sol = o.modifiers.new("wall", "SOLIDIFY")
        sol.thickness, sol.offset, sol.use_even_offset = 0.035, -1.0, True
        sol.material_offset, sol.material_offset_rim = 1, 1
        apply_mods(o)

        def cutter(bm, name):
            me = bpy.data.meshes.new(f"{self.p}.cut_{name}")
            bm.to_mesh(me)
            bm.free()
            me.materials.append(self.M["black"])
            c = bpy.data.objects.new(f"{self.p}.cut_{name}", me)
            cut.objects.link(c)
            return c

        # windscreen: a box leaning with the nose (sheared by the same front_shift), cut through the front wall only
        bm = lattice_box((-0.4, -WS_Y, WS_Z0), (0.23, WS_Y, WS_Z1), (0, 0, 0), (0, 0, 0), (0.1, 0.1, 0.1), shift=True)
        for v in bm.verts:
            v.co.z = ws_warp(v.co.y, v.co.z)
        cutter(bm, "windscreen")
        for side, wins in ((1, WIN_ROAD), (-1, WIN_KERB)):
            for i, (a, b) in enumerate(wins):
                cutter(lattice_box((a, (HW - 0.15) if side > 0 else (-HW - 0.3), SILL),
                                   (b, (HW + 0.3) if side > 0 else (-HW + 0.15), HEAD), (0,) * 3, (0,) * 3, (10,) * 3),
                       f"win_{'road' if side > 0 else 'kerb'}_{i}")
        for name, (a, b) in (("door_front", FRONT_DOOR), ("door_middle", MID_DOOR)):
            cutter(lattice_box((a, -HW - 0.3, 0.0), (b, -HW + 0.15, HEAD), (0,) * 3, (0,) * 3, (10,) * 3), name)
        for name, ua in (("arch_front", AXLE_F), ("arch_rear", AXLE_R)):
            bm = lathe([(0.002, -HW - 0.3), (ARCH_R, -HW - 0.3), (ARCH_R, HW + 0.3), (0.002, HW + 0.3)], seg=48)
            bmesh.ops.translate(bm, verts=bm.verts, vec=(X(ua), 0, R_WHEEL))
            cutter(bm, name)
        mod = o.modifiers.new("openings", "BOOLEAN")
        mod.operation, mod.operand_type, mod.collection, mod.solver = "DIFFERENCE", "COLLECTION", cut, "EXACT"
        try:
            mod.material_mode = "TRANSFER"
        except (AttributeError, TypeError):
            pass
        apply_mods(o)
        for c in list(cut.objects):
            bpy.data.meshes.remove(c.data)
        bpy.data.collections.remove(cut)
        o.data.shade_smooth()
        o.data.set_sharp_from_angle(angle=math.radians(30))
        return o

    def roof_pod(self):
        # the nose comes forward to the windscreen's top and drops below the roof skin, rounded hard (refs 5, 7)
        u0, u1, hw, z0, rx, rz = 0.02, L - 0.22, 1.17, 2.78, 0.55, 0.30
        bm = lattice_box((u0, -hw, z0), (u1, hw, POD_TOP), (rx, 0.20, 0.0), (0.20, 0.20, rz), (0.3, 0.12, 0.06), n=8,
                         shift=True)
        self.add("roof_battery_housing", bm, "paint", smooth=35, props={"part": "body"})

        def pod_u(y, z):
            c = nose_u(y, z, hw, 0.20, rx, POD_TOP, rz)
            return u0 + c + front_shift(u0 + c, y, z)

        # the cap: a brim standing forward of the pod's face, so the vent under it reads as a recess (refs 3, 5, 7)
        bm = lattice_box((u0 - 0.07, -1.00, 3.20), (u0 + 0.80, 1.00, POD_TOP), (0.07, 0.24, 0.02), (0.0, 0.24, 0.10),
                         (0.2, 0.1, 0.05), n=6, shift=True)
        self.add("roof_cap_brim", bm, "paint", smooth=35, props={"part": "body"})
        self.front_patch("roof_vent", -0.76, 0.76, 3.05, 3.205, 0.002, "gloss", nb=4, surf=pod_u)
        for i in range(4):  # vent louvres
            z = 3.075 + 0.032 * i
            self.front_patch(f"roof_vent_louvre_{i}", -0.74, 0.74, z, z + 0.010, 0.008, "grey", nb=1, surf=pod_u)
        for s in (1, -1):
            self.front_patch(f"roof_marker_{'l' if s > 0 else 'r'}", min(s * 0.84, s * 0.98), max(s * 0.84, s * 0.98),
                             3.05, 3.09, 0.010, "marker", na=3, nb=1, surf=pod_u)

    # -- glazing
    def side_fn(self, side, off_y):
        return lambda a, b, off=0.0: (X(a), side * (HW + off_y + off), b)

    def windows(self):
        for side, wins in ((1, WIN_ROAD), (-1, WIN_KERB)):
            tag = "road" if side > 0 else "kerb"
            for i, (a, b) in enumerate(wins):
                g = patch_bm(lambda u, z: (X(u), side * (HW - 0.018), z), a - 0.03, b + 0.03, SILL - 0.03, HEAD + 0.03,
                             1, 1, uv=False)
                self.add(f"glass_{tag}_{i}", g, "glass_side")
                self.add(f"window_frame_{tag}_{i}", ring_bm(self.side_fn(side, 0.002), (a, b, SILL, HEAD), 0.022, 0.018,
                                                             0.06, 0.010), "gloss", smooth=40)
                if tag == "road" and i == 0:  # the driver's sliding pane
                    m = (a + b) / 2
                    self.box("driver_window_slide_bar", m - 0.018, m + 0.018, HW - 0.03, HW + 0.006, SILL, HEAD, "gloss")
            for name, (a, b) in (("front", FRONT_DOOR), ("middle", MID_DOOR)):
                if side < 0:
                    self.add(f"door_surround_{name}", ring_bm(self.side_fn(-1, 0.002), (a, b, 0.30, HEAD), 0.022, 0.0,
                                                              0.04, 0.004), "gloss", smooth=40)
        # windscreen glass follows the nose and the curved lower edge; its edges hide inside the wall
        fn = lambda y, b: (X(front_u(y, ws_warp(y, b)) + 0.018), y, ws_warp(y, b))  # noqa: E731
        self.add("windscreen", patch_bm(fn, -WS_Y - 0.04, WS_Y + 0.04, WS_Z0 - 0.03, WS_Z1 + 0.03, 24, 14, uv=False),
                 "glass_front", smooth=60)
        ring = lambda y, b, off=0.0: (X(front_u(y, ws_warp(y, b)) - 0.002 - off), y, ws_warp(y, b))  # noqa: E731
        self.add("windscreen_frame", ring_bm(ring, (-WS_Y, WS_Y, WS_Z0, WS_Z1), 0.03, 0.03, 0.10, 0.010), "gloss", smooth=40)
        # destination signs: boxes lit on the outer face only, their backs plain housing (what the cabin sees)
        self.sign_box("sign_front", lambda y, z: Vector((X(front_u(0.86, z) + 0.05), y, z)), (-0.82, 0.82, 2.36, 2.62),
                      Vector((-0.10, 0, 0)), rim=0.06)
        a, b = WIN_KERB[0]  # the window right behind the front door, at the head of the glass (ref 2)
        self.sign_box("sign_side", lambda u, z: Vector((X(u), -(HW - 0.045), z)), (a + 0.1, b - 0.1, 2.12, 2.40),
                      Vector((0, 0.08, 0)), rim=0.03)
        self.sign_box("sign_rear", lambda y, z: Vector((-HX - 0.006, -y, z)), (-0.56, 0.56, 2.40, 2.62),
                      Vector((0.06, 0, 0)), rim=0.06)

    def sign_box(self, name, face, rect, back, rim):
        """An LED sign as a real unit: a closed housing box (dark, opaque) with the LED panel on its outer face only.
        face(a, b) gives the panel's points, back the vector from the face to the housing's back plate."""
        a0, a1, b0, b1 = rect
        out_n = -back.normalized()
        bm = bmesh.new()
        corners = [(a0 - rim, b0 - rim), (a1 + rim, b0 - rim), (a1 + rim, b1 + rim), (a0 - rim, b1 + rim)]
        F = [bm.verts.new(face(a, b) - out_n * 0.003) for a, b in corners]
        B = [bm.verts.new(face(a, b) + back) for a, b in corners]
        for i in range(4):
            j = (i + 1) % 4
            bm.faces.new((F[i], F[j], B[j], B[i]))
        bm.faces.new(F)
        bm.faces.new(list(reversed(B)))
        bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
        self.add(f"{name}_housing", bm, "housing")
        led = patch_bm(lambda a, b: face(a, b), a0, a1, b0, b1, 4, 1)
        led.normal_update()
        led.faces.ensure_lookup_table()
        if led.faces[0].normal.dot(out_n) < 0:  # lit side must face out
            bmesh.ops.reverse_faces(led, faces=led.faces)
        self.add(f"{name}_led", led, "led")

    def wipers(self):
        ang = math.radians(62)
        d = (math.cos(ang), math.sin(ang))
        for i, y0 in enumerate((-0.55, 0.25)):
            z0 = ws_bot(y0) + 0.06

            def line(t0, t1, off, n=10):
                return [(X(front_u(y0 + d[0] * t, z0 + d[1] * t) - off), y0 + d[0] * t, z0 + d[1] * t)
                        for t in (t0 + (t1 - t0) * k / n for k in range(n + 1))]

            self.tube(f"wiper_arm_{i}", line(0.0, 0.80, 0.030), 0.008, "black", seg=6, props={"wiper": 1})
            self.tube(f"wiper_blade_{i}", line(0.10, 0.98, 0.018), 0.010, "black", seg=4, props={"wiper": 1})
            self.tube(f"wiper_pivot_{i}", [(X(front_u(y0, z0) - 0.005), y0, z0), (X(front_u(y0, z0) - 0.04), y0, z0)],
                      0.022, "gloss", seg=12, props={"wiper": 1})

    def mirrors(self, camera=False):
        for s in (1, -1):
            tag = "l" if s > 0 else "r"
            a = Vector((X(0.30), s * 1.08, 2.84))
            head_top = Vector((X(-0.30), s * (HW + 0.06), 2.22))
            p1, p2 = a + Vector((0.40, s * 0.12, 0.10)), head_top + Vector((0.06, 0, 0.30))
            pts = [(1 - t) ** 3 * a + 3 * (1 - t) ** 2 * t * p1 + 3 * (1 - t) * t * t * p2 + t ** 3 * head_top
                   for t in (i / 20 for i in range(21))]
            self.tube(f"mirror_arm_{tag}", pts, 0.034, "gloss", seg=12, props={"mirror": 1})
            self.box(f"mirror_mount_{tag}", 0.22, 0.40, s * 0.98, s * 1.16, 2.76, 2.92, "gloss", r=0.04,
                     props={"mirror": 1})
            hc = head_top - Vector((0, 0, 0.24))
            yaw = math.radians(-8 * s)
            bm = local_box((-0.05, -0.16, -0.24), (0.05, 0.16, 0.24), (0.04, 0.08, 0.08), (0.04, 0.08, 0.08), (1, 1, 1),
                           n=4)
            bmesh.ops.transform(bm, verts=bm.verts, matrix=Matrix.Translation(hc) @ Matrix.Rotation(yaw, 4, "Z"))
            self.add(f"mirror_head_{tag}", bm, "gloss", smooth=40, props={"mirror": 1})
            g = patch_bm(lambda yy, zz: (-0.053, yy, zz), -0.14, 0.14, -0.21, 0.21, 1, 1, uv=False)
            bmesh.ops.transform(g, verts=g.verts, matrix=Matrix.Translation(hc) @ Matrix.Rotation(yaw, 4, "Z"))
            self.add(f"mirror_glass_{tag}", g, "mirror", props={"mirror": 1})
            if camera:
                base = Vector((X(0.32), s * (HW + 0.005), 2.60))  # ahead of and above the front door's sweep
                tip = base + Vector((0.05, s * 0.32, 0.02))
                self.tube(f"camera_mirror_stalk_{tag}", [base, tip], 0.02, "gloss", props={"mirror": 1})
                self.box(f"camera_mirror_pod_{tag}", HX - tip.x - 0.06, HX - tip.x + 0.06, tip.y - 0.04, tip.y + 0.04,
                         tip.z - 0.05, tip.z + 0.05, "gloss", r=0.02, props={"mirror": 1})

    # -- front and rear details
    def front(self):
        # the lower nose is the shell's own rounded chin (no bumper box); a black lip under it
        self.box("chin_lip", 0.07, 0.30, -(HW - 0.06), HW - 0.06, 0.20, 0.25, "grey", r=(0.30, 0.0, 0.26, 0.01, 0.01),
                 n=5, shift=True, props={"part": "body"})
        self.front_patch("plate_front", -0.26, 0.26, 0.33, 0.44, 0.006, "plate", na=1, nb=4)
        self.front_patch("plate_front_rim", -0.275, 0.275, 0.32, 0.45, 0.003, "grey", na=1, nb=4)
        zc = lambda y: 0.68 + 0.06 * (min(abs(y), 1.12) / 1.0) ** 2  # noqa: E731  the running-light band rises outward
        band = lambda y, t: (X(front_u(y, zc(y) + t) - 0.004), y, zc(y) + t)  # noqa: E731
        self.add("drl_band", patch_bm(band, -1.0, 1.0, 0.0, 0.085, 28, 2), "gloss", smooth=60)
        for s in (1, -1):
            tag = "l" if s > 0 else "r"
            for i in range(11):  # dotted daytime running light along the band's outer thirds
                y = s * (0.42 + 0.052 * i)
                z = zc(y) + 0.035
                self.front_patch(f"drl_dot_{tag}_{i}", y - 0.011, y + 0.011, z, z + 0.018, 0.007, "drl", na=1, nb=1)
            y0, y1 = sorted((s * 1.00, s * 1.13))
            ind = lambda y, t: (X(front_u(y, zc(y) + t) - 0.006), y, zc(y) + t)  # noqa: E731
            self.add(f"indicator_front_{tag}", patch_bm(ind, y0, y1, 0.01, 0.075, 4, 1), "amber")
            # two round lamps one above the other in the white corner (refs 1, 3, 7), each in a dark ring
            for j, (zl, r, kind) in enumerate(((0.60, 0.050, "head"), (0.47, 0.040, "marker"))):
                yy = s * 0.90
                c = Vector((X(front_u(yy, zl)), yy, zl))
                self.tube(f"lamp_ring_{tag}_{j}", [c + Vector((-0.02, 0, 0)), c + Vector((0.006, 0, 0))], r + 0.016,
                          "gloss", seg=28)
                self.tube(f"lamp_reflector_{tag}_{j}", [c + Vector((-0.02, 0, 0)), c + Vector((0.008, 0, 0))], r + 0.006,
                          "chrome", seg=28)
                lens = bmesh.new()  # a disc on the front of the reflector: lit on its outer face only
                ring = [lens.verts.new(c + Vector((0.011, r * math.cos(2 * math.pi * i / 28), r * math.sin(2 * math.pi * i / 28))))
                        for i in range(28)]
                lens.faces.new(ring)
                self.add(f"lamp_lens_{tag}_{j}", lens, kind)

    def rear(self):
        self.box("bumper_rear", L - 0.30, L + 0.012, -(HW - 0.03), HW - 0.03, 0.23, 0.48, "grey", r=(0.0, 0.20, 0.26, 0.03, 0.03),
                 n=5, props={"part": "body"})
        rp = lambda a0, a1, b0, b1, off, mat, name, na=1, nb=1: self.add(  # noqa: E731
            name, patch_bm(lambda y, z: (-HX - off, -y, z), a0, a1, b0, b1, na, nb), mat)
        rp(-0.95, 0.95, 1.55, 2.30, 0.003, "gloss", "rear_glass_panel")
        for s in (1, -1):
            tag = "l" if s > 0 else "r"
            y0, y1 = sorted((s * 0.70, s * 0.95))
            rp(y0 - 0.01, y1 + 0.01, 0.55, 1.36, 0.003, "gloss", f"tail_cluster_{tag}")
            rp(y0, y1, 1.08, 1.33, 0.006, "tail", f"tail_lamp_{tag}")
            rp(y0, y1, 0.86, 1.05, 0.006, "brake", f"brake_lamp_{tag}")
            rp(y0, y1, 0.71, 0.83, 0.006, "amber", f"indicator_rear_{tag}")
            rp(y0, y1, 0.58, 0.68, 0.006, "reverse", f"reverse_lamp_{tag}")
        for k, (a0, a1, b0, b1) in enumerate(((-0.80, 0.80, 1.415, 1.425), (-0.80, 0.80, 0.495, 0.505),
                                              (-0.805, -0.795, 0.50, 1.42), (0.795, 0.805, 0.50, 1.42))):
            rp(a0, a1, b0, b1, 0.002, "black", f"hatch_seam_{k}")
        for k in range(7):
            z = 0.62 + 0.05 * k
            rp(-0.62, 0.62, z, z + 0.022, 0.003, "black", f"hatch_louvre_{k}")
        self.add("plate_rear", patch_bm(lambda y, z: (-HX - 0.012 - 0.006, -y, z), -0.26, 0.26, 0.31, 0.42, 1, 1), "plate")

    def sides(self):
        for s in (1, -1):
            tag = "l" if s > 0 else "r"
            yy = s * (HW + 0.003)
            sf = lambda u, z, off=0.0: (X(u), s * (HW + 0.003 + off), z)  # noqa: E731
            self.add(f"grille_rear_{tag}", patch_bm(lambda u, z: (X(u), yy, z), 9.35, 10.35, 0.45, 1.00, 1, 1), "gloss")
            for k in range(9):
                z = 0.48 + 0.058 * k
                self.add(f"grille_louvre_{tag}_{k}", patch_bm(lambda u, zz: (X(u), s * (HW + 0.008), zz), 9.40, 10.30, z,
                                                              z + 0.022, 1, 1), "grey")
            for k, u in enumerate((3.80, 4.95, 8.95, 10.45) if s < 0 else (3.80, 5.10, 8.95, 10.45)):
                self.add(f"panel_seam_{tag}_{k}", patch_bm(lambda uu, z: (X(uu), s * (HW + 0.002), z), u - 0.003, u + 0.003,
                                                           0.30, SILL - 0.06, 1, 1), "black")
            for k, u in enumerate((1.80, 5.20 if s > 0 else 4.90, 9.05)):
                self.add(f"side_marker_{tag}_{k}", patch_bm(lambda uu, z: (X(uu), s * (HW + 0.005), z), u - 0.04, u + 0.04,
                                                            0.40, 0.44, 1, 1), "marker_amber")
            self.add(f"side_indicator_{tag}", patch_bm(lambda uu, z: (X(uu), s * (HW + 0.005), z), 0.55 if s > 0 else 1.55,
                                                       0.65 if s > 0 else 1.65, 0.88, 0.95, 1, 1), "amber")
            del sf
        # wheel-house liners (seen through the arches) and mud flaps
        for name, ua, inner in (("front", AXLE_F, 0.55), ("rear", AXLE_R, 0.40)):
            for s in (1, -1):
                tag = "l" if s > 0 else "r"
                arc_o = [(X(ua) + (ARCH_R - 0.01) * math.cos(t), R_WHEEL + (ARCH_R - 0.01) * math.sin(t))
                         for t in (math.pi * i / 24 for i in range(25))]
                arc_i = [(X(ua) + (ARCH_R - 0.03) * math.cos(t), R_WHEEL + (ARCH_R - 0.03) * math.sin(t))
                         for t in (math.pi * i / 24 for i in reversed(range(25)))]
                y0, y1 = sorted((s * inner, s * (HW - 0.01)))
                self.add(f"wheelhouse_liner_{name}_{tag}", prism_bm(arc_o + arc_i, y0, y1), "black", smooth=40)
                yw = s * inner
                self.add(f"wheelhouse_end_{name}_{tag}", prism_bm(arc_o, min(yw, yw + s * 0.01), max(yw, yw + s * 0.01)),
                         "black")
                uf = ua + ARCH_R + 0.08
                self.box(f"mudflap_{name}_{tag}", uf, uf + 0.015, s * (inner + 0.25), s * (HW - 0.06), 0.14, 0.50,
                         "rubber", r=0.004)

    # -- wheels
    def wheels(self):
        tyre = [(0.286, 0.098), (0.300, 0.106), (0.330, 0.118), (0.370, 0.132), (0.405, 0.1375), (0.440, 0.134),
                (0.462, 0.124), (0.474, 0.110), (0.478, 0.095), (0.478, 0.082), (0.466, 0.080), (0.466, 0.070),
                (0.478, 0.068), (0.478, 0.031), (0.466, 0.029), (0.466, 0.019), (0.478, 0.017)]
        tyre_prof = [(r, -w) for r, w in tyre] + [(0.478, 0.0)] + list(reversed(tyre))

        def rim_prof(dw, cap):
            outer = [(0.002, dw + cap), (0.06, dw + cap), (0.085, dw + cap - 0.01), (0.09, dw + 0.016), (0.17, dw + 0.010),
                     (0.205, dw + 0.006), (0.245, dw + 0.025), (0.270, dw + 0.045)]
            if dw + 0.045 < 0.088:
                outer.append((0.270, 0.090))
            outer += [(0.292, 0.110), (0.302, 0.118), (0.300, 0.105), (0.283, 0.100), (0.283, -0.100), (0.300, -0.105),
                      (0.302, -0.118), (0.292, -0.110), (0.270, -0.100)]
            back = [(0.270, dw - 0.02), (0.230, dw - 0.01), (0.195, dw - 0.008), (0.090, dw - 0.004), (0.002, dw - 0.004)]
            return outer + back

        def flip(bm, side):
            if side < 0:  # outer face to -y; the wheel's own frame (spin about +Y) stays the same on both sides
                bmesh.ops.transform(bm, verts=bm.verts, matrix=Matrix.Rotation(math.pi, 4, "Z"))
            return bm

        def wheel(parent, tag, w0, side, dw, cap, nuts=True):
            t = lathe(tyre_prof, 64)
            bmesh.ops.translate(t, verts=t.verts, vec=(0, w0, 0))
            self.add(f"tyre_{tag}", flip(t, side), "rubber", parent=parent, smooth=35, props={"tyre": 1})
            r = lathe(rim_prof(dw, cap), 48)
            bmesh.ops.translate(r, verts=r.verts, vec=(0, w0, 0))
            self.add(f"rim_{tag}", flip(r, side), "rim", parent=parent, smooth=35)
            if nuts:
                bm = bmesh.new()
                for k in range(10):
                    a = 2 * math.pi * k / 10
                    c = Vector((0.1425 * math.cos(a), w0 + dw + 0.008, 0.1425 * math.sin(a)))
                    tube_bm([c, c + Vector((0, 0.034, 0))], 0.016, seg=6, bm=bm)
                self.add(f"wheel_nuts_{tag}", flip(bm, side), "chrome", parent=parent, smooth=20)
                bm = bmesh.new()
                for k in range(8):  # hand holes in the disc
                    a = 2 * math.pi * (k + 0.5) / 8
                    c = Vector((0.222 * math.cos(a), w0 + dw + 0.008, 0.222 * math.sin(a)))
                    tube_bm([c - Vector((0, 0.03, 0)), c + Vector((0, 0.02, 0))], 0.026, seg=12, bm=bm)
                self.add(f"rim_holes_{tag}", flip(bm, side), "black", parent=parent, smooth=30)

        for s in (1, -1):
            tag = "l" if s > 0 else "r"
            kp = self.empty(f"kingpin_front_{tag}", (X(AXLE_F), s * (TRACK_F / 2 - KINGPIN), R_WHEEL))
            kp["kingpin"], kp["side"] = 1, s
            kitparts.driver(kp, "rotation_euler", self.root, ["steer"], steer_expr(s), 2)
            e = self.empty(f"wheel_front_{tag}", (0.0, s * KINGPIN, 0.0), parent=kp)
            e["wheel"], e["radius"] = 1, R_WHEEL
            wheel(e, f"front_{tag}", 0.0, s, 0.0, 0.05)
            e = self.empty(f"wheel_rear_{tag}", (X(AXLE_R), s * TRACK_R / 2, R_WHEEL))
            e["wheel"], e["radius"] = 1, R_WHEEL
            wheel(e, f"rear_outer_{tag}", DUAL / 2, s, -0.07, 0.13)
            wheel(e, f"rear_inner_{tag}", -DUAL / 2, s, 0.05, 0.0, nuts=False)

    # -- doors
    def doors(self, t, door_type):
        for name, (a, b) in (("front", FRONT_DOOR), ("middle", MID_DOOR)):
            w = (b - a) / 2
            for k, (u, base) in enumerate(((a, math.pi), (b, 0.0))):  # leaf 0 hinges at the front edge, 1 at the rear
                closed, sign = base, (-1 if base else 1)
                loc = (X(u), -HW + 0.02, 0.0)
                e = self.empty(f"door_{name}_{k}", loc, rot=(0, 0, closed))
                e["door_leaf"], e["closed_z"], e["open_z"] = 1, closed, closed + sign * math.radians(85)
                e["closed_loc"], e["width"], e["slide_x"] = loc, w, 1.0 if k == 0 else -1.0
                e["plug"] = "slide" if name == "middle" else "swing"  # no room ahead of the front door to slide into
                self.door_drivers(e)
                h0, h1 = 0.39, HEAD - 0.02  # the leaf's foot clears the floor it folds over
                # the frame lies inside the leaf's own outline, so nothing swings outside the hinge line
                fr = ring_bm(lambda aa, bb, off=0.0: (aa, -0.012 + off, bb), (0.0, w - 0.004, h0, h1), 0.055, 0.0, 0.03,
                             0.024)
                self.add(f"door_{name}_{k}_frame", fr, "grey", parent=e, smooth=40)
                g = patch_bm(lambda aa, bb: (aa, 0.0, bb), 0.03, w - 0.03, h0 + 0.03, h1 - 0.03, 1, 1, uv=False)
                if sign < 0:  # the patch faces local -y; leaf 0 is turned half round, so its outside is local +y
                    bmesh.ops.reverse_faces(g, faces=g.faces)
                self.add(f"door_{name}_{k}_glass", g, "glass_door", parent=e)
                self.add(f"door_{name}_{k}_rail", local_box((0.0, -0.014, 1.02), (w - 0.004, 0.014, 1.07),
                                                              (0,) * 3, (0,) * 3, (10,) * 3), "grey", parent=e)
                hy = sign  # the inside of the leaf: leaf 0 is turned half round, so its inside is local -y
                self.tube(f"door_{name}_{k}_handle", [(w - 0.12, hy * 0.012, 0.85), (w - 0.12, hy * 0.055, 0.90),
                                                       (w - 0.12, hy * 0.055, 1.75), (w - 0.12, hy * 0.012, 1.80)],
                          0.014, "pole", parent=e)
                self.add(f"door_{name}_{k}_seal", local_box((w - 0.01, -0.016, h0), (w + 0.002, 0.016, h1),
                                                              (0,) * 3, (0,) * 3, (10,) * 3), "rubber", parent=e)
            # steps: the floor height at the door
            self.box(f"door_step_{name}", a, b, -HW + 0.005, -HW + 0.32, 0.20, STEP, "floor", props={"step": 1})
            self.box(f"door_step_nosing_{name}", a, b, -HW + 0.005, -HW + 0.05, STEP - 0.004, STEP + 0.001, "nosing")
        set_doors(self.root, t, door_type)

    def door_drivers(self, e):
        """Leaf pose from the root's doors_open (0..1) and door_plug (0 inward, 1 plug); see set_doors."""
        c, o = e["closed_z"], e["open_z"]
        x0, y0, _ = e["closed_loc"]
        slide = 1.0 if e["plug"] == "slide" else 0.0
        T = "min(max(doors_open,0),1)"
        R = f"max(0,({T}-0.3)/0.7)"
        names = ["doors_open", "door_plug"]
        kitparts.driver(e, "rotation_euler", self.root, names,
                        f"{c:.6f}+({o - c:.6f})*((1-door_plug)*{T}-door_plug*{1 - slide:g}*{R})", 2)
        kitparts.driver(e, "location", self.root, names, f"{y0:.6f}-door_plug*min(1,{T}/0.3)*{PLUG_OUT:g}", 1)
        kitparts.driver(e, "location", self.root, names,
                        f"{x0:.6f}+door_plug*{slide * e['slide_x'] * e['width'] * 0.97:.6f}*{R}", 0)

    # -- interior
    def seat(self, name, u, y, floor, colour, yaw=0.0, podium=False, grab=True):
        e = self.empty(f"seat_{name}", (X(u), y, floor), rot=(0, 0, yaw))
        h = 0.43 if not podium else 0.10
        mk = lambda nm, lo, hi, m, r=0.02: self.add(  # noqa: E731
            nm, local_box(lo, hi, (r,) * 3, (r,) * 3, (10,) * 3, n=3),
            m, parent=e, smooth=40)
        # local frame: +x is where the passenger faces (lattice_box maps u to x = HX - u, so pass -x as u)
        mk(f"seat_{name}_pan", (-0.20, -0.215, h - 0.07), (0.22, 0.215, h - 0.02), "seat_shell")
        mk(f"seat_{name}_cushion", (-0.19, -0.20, h - 0.03), (0.20, 0.20, h + 0.02), colour, 0.025)
        back = mk(f"seat_{name}_back", (-0.25, -0.215, h - 0.02), (-0.20, 0.215, h + 0.62), "seat_shell")
        bc = mk(f"seat_{name}_back_cushion", (-0.205, -0.20, h + 0.05), (-0.16, 0.20, h + 0.55), colour, 0.02)
        for o in (back, bc):  # backs lean 10 degrees back (their tops toward -x)
            o.data.transform(Matrix.Translation((-0.22, 0, h)) @ Matrix.Rotation(math.radians(-10), 4, "Y")
                             @ Matrix.Translation((0.22, 0, -h)))
        if grab:  # a grab handle on the back of the backrest, for the passenger behind
            self.tube(f"seat_{name}_grab", [(-0.345, 0.10, h + 0.52), (-0.40, 0.10, h + 0.62), (-0.40, -0.10, h + 0.62),
                                             (-0.345, -0.10, h + 0.52)], 0.013, "pole", parent=e)
        if not podium:
            mk(f"seat_{name}_leg", (-0.04, -0.04, 0.0), (0.04, 0.04, h - 0.07), "alu", 0.005)
        return e

    def interior(self):
        C = self.M
        y_in = HW - 0.04
        cu, cy = 0.40, 0.95  # nose corners: see the driver's area below
        # floors leave the wheel arches free: full width between them, a centre strip between the wheel houses
        yl, yr = 0.33, -0.55  # inner faces of the left and right front wheel houses
        fa, fb, ra = AXLE_F - 0.62, AXLE_F + 0.62, AXLE_R + 0.62
        for k, (u0, u1, y0, y1) in enumerate(((0.12, cu, -cy, cy), (cu, fa, -y_in, y_in), (fa, fb, yr, yl), (fb, RISE_U, -y_in, y_in))):
            self.box(f"floor_low_{k}", u0, u1, y0, y1, 0.25, FLOOR_LOW, "floor", props={"floor": 1})
        zr = (FLOOR_LOW + FLOOR_HIGH) / 2
        self.box("floor_rise_step", RISE_U, RISE_U + 0.28, -0.33, 0.33, 0.25, zr, "floor")
        self.box("floor_high_0", RISE_U + 0.28, ra, -0.33, 0.33, 0.25, FLOOR_HIGH, "floor", props={"floor": 1})
        self.box("floor_high_1", ra, L - 0.05, -y_in, y_in, 0.25, FLOOR_HIGH, "floor", props={"floor": 1})
        for k, (u, z) in enumerate(((RISE_U, zr), (RISE_U + 0.28, FLOOR_HIGH))):
            self.box(f"rise_nosing_{k}", u, u + 0.05, -0.33, 0.33, z - 0.004, z + 0.001, "nosing")
        self.box("ceiling", 0.55, L - 0.06, -(HW - 0.036), HW - 0.036, 2.555, 2.575, "ceiling")
        for s in (1, -1):
            self.box(f"light_strip_{'l' if s > 0 else 'r'}", 1.0, L - 0.4, s * 0.93, s * 1.01, 2.535, 2.555, "interior_light")
        # wheel houses: boxes with the arch cut out of them (front: seats on top; rear: under the raised rows)
        for s in (1, -1):
            tag = "l" if s > 0 else "r"
            for name, ua, u0, u1, y0, zt in (("front", AXLE_F, fa, fb, yl if s > 0 else -yr, 1.05),
                                             ("rear", AXLE_R, RISE_U, ra, 0.33, 1.10)):
                cx, rr = X(ua), ARCH_R + 0.01
                t0 = math.asin((FLOOR_LOW - R_WHEEL) / rr)
                arc = [(cx + rr * math.cos(t), R_WHEEL + rr * math.sin(t))
                       for t in (t0 + (math.pi - 2 * t0) * i / 24 for i in range(25))]
                prof = [(X(u1), FLOOR_LOW), (X(u1), zt), (X(u0), zt), (X(u0), FLOOR_LOW)] + arc
                ya, yb = sorted((s * y0, s * y_in))
                self.add(f"wheelhouse_{name}_cover_{tag}", prism_bm(prof, ya, yb), "interior", smooth=30)
        # driver
        # the nose's corners curve in until about 0.40 m behind the front face: nothing ahead of that reaches past 0.95
        self.box("driver_platform", cu, 1.52, 0.22, y_in, FLOOR_LOW, 0.62, "interior", r=0.02)
        self.box("driver_platform_nose", 0.15, cu, 0.22, cy, FLOOR_LOW, 0.62, "interior", r=0.02)
        self.box("dashboard", cu, 0.60, 0.10, y_in, 0.62, 1.10, "dash", r=0.04)
        self.box("dashboard_nose", 0.14, cu, 0.10, cy, 0.62, 1.10, "dash", r=0.04)
        self.box("dashboard_left_kerb", 0.14, 0.33, -cy, -0.62, FLOOR_LOW, 1.02, "dash", r=0.04)  # clear of the open door
        col = [(X(0.42), 0.62, 0.95), (X(0.62), 0.62, 1.20)]
        self.tube("steering_column", col, 0.035, "dash")
        rim = lathe([(0.23 + 0.02 * math.cos(t), 0.02 * math.sin(t)) for t in (2 * math.pi * i / 10 for i in range(10))], 40)
        bmesh.ops.transform(rim, verts=rim.verts, matrix=Matrix.Translation((X(0.64), 0.62, 1.22))
                            @ Matrix.Rotation(math.radians(-55), 4, "Y") @ Matrix.Rotation(math.pi / 2, 4, "X"))
        self.add("steering_wheel", rim, "dash", smooth=60)
        self.seat("driver", 1.02, 0.66, 0.62, "fabric", grab=False)
        self.box("driver_partition", 1.50, 1.54, 0.22, y_in, 0.62, 1.70, "interior", r=0.01)
        self.box("driver_side_screen", 0.60, 1.52, 0.20, 0.23, 0.62, 1.55, "glass_door")
        self.box("card_reader_post", 1.20, 1.26, 0.02, 0.08, FLOOR_LOW, 1.05, "alu", r=0.01)
        self.box("card_reader", 1.16, 1.30, -0.04, 0.14, 1.05, 1.28, "dash", r=0.02)
        # seats: forward facing; podium seats sit on the wheel houses
        P, F = "priority", "fabric"
        for i, (u, y, fl, c, pod) in enumerate([
                (2.30, 0.98, 1.05, P, True), (2.30, 0.55, 1.05, P, True), (2.30, -0.95, 1.05, P, True),
                (3.40, 0.98, FLOOR_LOW, P, False), (3.40, 0.55, FLOOR_LOW, P, False), (3.40, -0.95, FLOOR_LOW, P, False),
                (4.20, 0.98, FLOOR_LOW, F, False), (4.20, 0.55, FLOOR_LOW, F, False), (4.20, -0.95, FLOOR_LOW, F, False),
                (5.00, 0.98, FLOOR_LOW, F, False), (5.00, 0.55, FLOOR_LOW, F, False)]
                + [(u, y, 1.10, F, True) for u in (AXLE_R,) for y in (0.98, 0.55, -0.55, -0.98)]
                + [(u, y, FLOOR_HIGH, F, False) for u in (8.80, 9.60) for y in (0.98, 0.55, -0.55, -0.98)]
                + [(10.42, y, FLOOR_HIGH, F, False) for y in (-0.92, -0.46, 0.0, 0.46, 0.92)]):
            self.seat(f"{i:02d}", u, y, fl, c, podium=pod)
        # wheelchair bay opposite the middle door (left wall): padded back, side partition, folded seats, a rail
        self.box("wheelchair_back_pad", 5.55, 6.95, HW - 0.13, y_in, 0.75, 1.20, "pad", r=0.04)
        self.box("wheelchair_partition", 5.40, 5.47, 0.52, y_in, FLOOR_LOW, 1.10, "interior", r=0.01)
        self.box("wheelchair_partition_pad", 5.38, 5.49, 0.50, y_in, 1.10, 1.28, "pad", r=0.04)
        for k, (a, b) in enumerate(((5.95, 6.40), (6.47, 6.92))):
            self.box(f"wheelchair_folded_seat_{k}", a, b, HW - 0.20, HW - 0.15, 0.62, 1.05, "seat_shell", r=0.02)
        self.tube("wheelchair_rail", [(X(5.55), HW - 0.16, 0.70), (X(6.95), HW - 0.16, 0.70)], 0.016, "pole")
        # poles, rails and straps
        top = 2.555
        for k, (u, y, z0) in enumerate([(0.62, -0.60, FLOOR_LOW), (1.35, -0.60, FLOOR_LOW), (2.80, 0.33, 1.05),
                                        (3.80, 0.33, FLOOR_LOW), (3.80, -0.72, FLOOR_LOW), (4.60, -0.72, FLOOR_LOW),
                                        (5.70, -0.50, FLOOR_LOW), (7.25, -0.50, FLOOR_LOW), (5.40, 0.48, FLOOR_LOW),
                                        (RISE_U + 0.05, 0.40, FLOOR_LOW), (8.40, 0.33, FLOOR_HIGH),
                                        (8.40, -0.33, FLOOR_HIGH), (9.20, 0.33, FLOOR_HIGH)]):
            self.tube(f"pole_{k:02d}", [(X(u), y, z0), (X(u), y, top)], 0.019, "pole", seg=14)
            self.box(f"pole_joint_{k:02d}", u - 0.032, u + 0.032, y - 0.032, y + 0.032, top - 0.092, top - 0.028,
                     "joint", r=0.032, n=4)
        handle = strap_handle()
        for s in (1, -1):
            tag = "l" if s > 0 else "r"
            self.tube(f"rail_low_{tag}", [(X(1.6), s * 0.42, 1.86), (X(RISE_U + 0.1), s * 0.42, 1.86)], 0.017, "pole", seg=14)
            self.tube(f"rail_high_{tag}", [(X(RISE_U + 0.3), s * 0.42, 2.28), (X(10.1), s * 0.42, 2.28)], 0.017, "pole", seg=14)
            for k in range(1, 12):
                u = 1.6 + 0.48 * k
                if u > RISE_U - 0.1:
                    break
                for rail_y in (s * 0.42,):
                    self.box(f"strap_{tag}_{k:02d}", u - 0.012, u + 0.012, rail_y - 0.018, rail_y + 0.018, 1.62, 1.86, "strap")
                    self.tube(f"strap_handle_{tag}_{k:02d}", [(X(u) + a, rail_y, 1.62 + b) for a, b in handle],
                              0.011, "pole", seg=8)
        del C


def apply_mods(o):
    dg = bpy.context.evaluated_depsgraph_get()
    me = bpy.data.meshes.new_from_object(o.evaluated_get(dg))
    old = o.data
    o.modifiers.clear()
    o.data = me
    me.name = old.name
    bpy.data.meshes.remove(old)


# ------------------------------------------------------------------------------------------------ public API
def set_doors(root, t, door_type=None):
    """0 shut .. 1 open: sets the root's doors_open (and door_plug from door_type); drivers pose the leaves.
    door_type (default: the root's): "inward" folds each leaf 85 degrees into the bus about its hinge; "plug" pushes
    the leaves PLUG_OUT out, then slides the middle door's leaves apart along the side and swings the front door's
    leaves out (there is no wall ahead of it to slide along). Keyframe root["doors_open"] to animate."""
    kind = door_type or root.get("door_type", "inward")
    assert kind in ("inward", "plug"), kind
    root["door_type"] = kind
    root["door_plug"] = 1.0 if kind == "plug" else 0.0
    root["doors_open"] = max(0.0, min(1.0, float(t)))
    root.update_tag()


def set_lights(root, lights=None, brake=None, indicators=None, drl=None):
    """Lamp groups, 0 = off .. 1 = on, as root properties (keyable; drivers carry them to every lamp): `lights` runs
    the head and marker lamps, tail lamps, side markers and cabin strips; `drl` the daytime running lights and the
    LED signs; `brake` and `indicators` the brake lamps and the indicators."""
    for attr, v in (("lights", lights), ("drl", drl), ("brake", brake), ("indicator", indicators)):
        if v is not None:
            root[attr] = float(v)
    root.update_tag()


def roll(root, metres):
    """Turn the wheels for a distance driven forward (wheel empties turn about local +Y; keyframe them)."""
    for o in root.children_recursive:
        if o.get("wheel"):
            o.rotation_euler.y = metres / o["radius"]


def ackermann(angle):
    """(inner, outer) wheel angles for a steer input: true Ackermann for a wheelbase and kingpin track, the input
    held to the angle that puts the inner wheel at STEER_MAX."""
    wb, h = AXLE_R - AXLE_F, TRACK_F / 2 - KINGPIN
    tn = math.tan(min(abs(angle), STEER_IN))
    return math.atan(wb * tn / (wb - h * tn)), math.atan(wb * tn / (wb + h * tn))


def steer_expr(side):
    """ackermann() as a driver's simple expression of the root's `steer`, for the kingpin on `side` (+1 left).
    (Driver expressions hold 256 characters.)"""
    wb, h = AXLE_R - AXLE_F, TRACK_F / 2 - KINGPIN
    tn = f"tan(min(abs(steer),{STEER_IN:.6f}))"
    e = f"(1 if steer>0 else -1)*atan({wb:g}*{tn}/({wb:g}-{h:g}*{tn}*(1 if {side:g}*steer>0 else -1)))"
    assert len(e) < 256, e
    return e


def steer(root, angle):
    """Turn the front wheels about their kingpins: `angle` in radians, + turns left (sets root["steer"], keyable; a
    driver on each kingpin applies Ackermann, the inner wheel held to STEER_MAX = 40 degrees). Returns (inner, outer)."""
    root["steer"] = max(-STEER_IN, min(STEER_IN, float(angle)))
    root.update_tag()
    return ackermann(root["steer"])


def local_bbox(objs, inv):
    """Bounding box of objs in the frame `inv` maps world into (the root's own frame)."""
    pts = [inv @ o.matrix_world @ Vector(c) for o in objs for c in o.bound_box]
    return Vector([min(p[k] for p in pts) for k in range(3)]), Vector([max(p[k] for p in pts) for k in range(3)])


def local_bvh(o, inv):
    from mathutils.bvhtree import BVHTree
    m = inv @ o.matrix_world
    return BVHTree.FromPolygons([m @ v.co for v in o.data.vertices], [tuple(p.vertices) for p in o.data.polygons])


def check(root, sweep_steps=100):
    """The build's own assertions, in the root's frame (so a moved or turned bus checks the same); returns the
    measured sizes. Sizes are taken with the doors shut and the wheels straight; the doors are then swept in
    1/sweep_steps steps both ways and no leaf part may cross another part of the bus (the shell and the door
    surrounds the leaves sit in are left out, apart from the plug doors once they have pushed out). The root's own
    door, steering and lamp settings are restored afterwards."""
    keep = {k: root.get(k) for k in ("doors_open", "door_plug", "door_type", "steer")}
    vl = bpy.context.view_layer
    try:
        set_doors(root, 0.0, keep["door_type"] or "inward")
        steer(root, 0.0)
        vl.update()
        inv = root.matrix_world.inverted()
        objs = root.children_recursive
        meshes = [o for o in objs if o.type == "MESH"]
        body = [o for o in meshes if o.get("part") == "body"]  # shell, roof housing and cap, rear bumper
        lo, hi = local_bbox(body, inv)
        size = hi - lo
        size.z = hi.z  # height above the ground the tyres stand on
        fixed = [o for o in meshes if not o.get("mirror") and not o.get("wiper")]  # + plates, lamps, frames
        olo, ohi = local_bbox(fixed, inv)
        wlo, whi = local_bbox([o for o in meshes if not o.get("mirror")], inv)  # + wipers
        assert abs(size.x - L_OVER) <= 0.005, f"length {size.x:.3f} (spec {L_OVER})"
        assert abs(size.y - W) <= 0.005, f"width {size.y:.3f} (spec {W})"
        assert abs(size.z - POD_TOP) <= 0.005, f"height {size.z:.3f} (spec {POD_TOP})"
        assert ohi.x <= hi.x + OVERHANG_FRONT and olo.x >= lo.x - OVERHANG_FRONT, f"parts past the length {olo.x:.3f} {ohi.x:.3f}"
        assert -olo.y <= W / 2 + OVERHANG_SIDE and ohi.y <= W / 2 + OVERHANG_SIDE, f"parts past the width {olo.y:.3f} {ohi.y:.3f}"
        assert whi.x <= hi.x + 0.035, f"wipers stand {whi.x - hi.x:.3f} proud"
        steps = [o for o in meshes if o.get("step")]
        assert len(steps) == 2, len(steps)
        front_step = max(local_bbox([o], inv)[1].z for o in steps)
        floor_front = min(local_bbox([o], inv)[1].z for o in meshes if o.get("floor"))
        assert front_step <= 0.40 and floor_front <= 0.40, (front_step, floor_front)
        tyres = [o for o in meshes if o.get("tyre")]
        assert len(tyres) == 6, len(tyres)
        for t in tyres:
            z = local_bbox([t], inv)[0].z
            assert abs(z) < 0.004, f"{t.name} bottom at {z:.4f}"
        # doors: a sweep in small steps, both kinds
        leaves = [o for o in objs if o.get("door_leaf")]
        assert len(leaves) == 4, len(leaves)
        leaf_parts = [o for o in meshes if o.parent in leaves]
        others = [o for o in meshes if o.parent not in leaves and len(o.data.polygons)]
        seat = lambda o: "body_shell" in o.name or "door_surround" in o.name  # noqa: E731  what the leaves sit in
        obst = {o: (local_bbox([o], inv), local_bvh(o, inv)) for o in others}
        reach = {}
        for kind in ("inward", "plug"):
            for i in range(1, sweep_steps + 1):
                t = i / sweep_steps
                set_doors(root, t, kind)
                vl.update()
                llo, lhi = local_bbox(leaf_parts, inv)
                if kind == "inward":
                    assert llo.y >= -HW - 0.004, f"inward door at {t:.2f} pokes out {(-HW - llo.y) * 1000:.1f} mm"
                assert lhi.x <= hi.x + 0.02, f"{kind} door at {t:.2f} reaches past the nose"
                reach[kind] = max(reach.get(kind, 0.0), -llo.y - HW)
                for p in leaf_parts:
                    plo, phi = local_bbox([p], inv)
                    pt = None
                    for o, ((olo2, ohi2), tree) in obst.items():
                        if seat(o) and not (kind == "plug" and t >= 0.3):
                            continue
                        if any(phi[k] < olo2[k] or plo[k] > ohi2[k] for k in range(3)):
                            continue
                        pt = pt or local_bvh(p, inv)
                        assert not pt.overlap(tree), f"{kind} door at {t:.2f}: {p.name} crosses {o.name}"
        tyres_f = [o for o in meshes if o.get("tyre") and o.parent and o.parent.parent and o.parent.parent.get("kingpin")]
        assert len(tyres_f) == 2, len(tyres_f)
        set_doors(root, 0.0, keep["door_type"] or "inward")
        lock = {}
        for a in (STEER_IN, -STEER_IN):  # at full lock the front tyres stay inside the arch and clear the liner's end
            steer(root, a)
            vl.update()
            for tyre in tyres_f:
                tlo, thi = local_bbox([tyre], inv)
                assert thi.x - X(AXLE_F) <= ARCH_R + 0.03 and X(AXLE_F) - tlo.x <= ARCH_R + 0.03, (tyre.name, a)
                assert min(abs(tlo.y), abs(thi.y)) >= 0.55 - 0.005, (tyre.name, a, tlo.y, thi.y)
                lock[tyre.name] = round(max(thi.x - X(AXLE_F), X(AXLE_F) - tlo.x), 3)
            k = [o for o in objs if o.get("kingpin") and (o["side"] > 0) == (a > 0)][0]
            assert abs(abs(k.rotation_euler.z) - ackermann(a)[0]) < 1e-4, "steering driver"
        for o in objs:
            p = o
            while p.parent is not None:
                p = p.parent
            assert p == root, f"{o.name} is not under the root"
            assert o.type != "FONT", f"text object {o.name}"
        for o in meshes:
            for m in o.data.materials:
                if m and m.node_tree:
                    assert not any(n.type == "TEX_IMAGE" for n in m.node_tree.nodes), f"image texture in {m.name}"
        alo, ahi = local_bbox(meshes, inv)
        return dict(length=size.x, width=size.y, width_mirrors=(ahi - alo).y, height=size.z, front_step=front_step,
                    floor_front=floor_front, floor_rear=FLOOR_HIGH, wheelbase=AXLE_R - AXLE_F, objects=len(objs),
                    overall_length=(ohi - olo).x, overall_width=(ohi - olo).y, length_with_wipers=(whi - wlo).x,
                    plug_reach=reach["plug"], lock_reach=max(lock.values()))
    finally:
        for k, v in keep.items():
            if v is not None:
                root[k] = v
        root.update_tag()
        vl.update()


def build(variant="green", doors_open=0.0, lights=0.0, colors=None, camera_mirrors=False, collection=None,
          door_type="inward", drl=1.0):
    """Build one bus at the origin. Returns the root empty (all parts under it, in their own collection). The root's
    custom properties doors_open, door_plug, steer, lights, drl, brake and indicator drive the doors, wheels and lamps
    through simple-expression drivers (they work in an appended copy with Python scripts disabled); the default is a
    daytime look: running lights and signs on, head lamps and cabin lights off."""
    assert door_type in ("inward", "plug"), door_type
    C = dict(VARIANTS[variant])
    C.update(colors or {})
    sc = bpy.context.scene
    coll = collection or bpy.data.collections.new(f"bus_{variant}")
    if coll != sc.collection and coll not in sc.collection.children_recursive:  # a nested collection stays where it is
        sc.collection.children.link(coll)
    root = bpy.data.objects.new(f"bus_{variant}", None)
    root.empty_display_type, root.empty_display_size = "ARROWS", 1.5
    coll.objects.link(root)
    for k, v, lo, hi in (("doors_open", float(doors_open), 0.0, 1.0), ("door_plug", 1.0 if door_type == "plug" else 0.0, 0.0, 1.0),
                         ("steer", 0.0, -STEER_IN, STEER_IN), ("lights", float(lights), 0.0, 1.0),
                         ("drl", float(drl), 0.0, 1.0), ("brake", 0.0, 0.0, 1.0), ("indicator", 0.0, 0.0, 1.0)):
        root[k] = v
        root.id_properties_ui(k).update(min=lo, max=hi, soft_min=lo, soft_max=hi)
    root["door_type"] = door_type
    B = Bus(variant, C, coll, root)
    B.shell()
    B.roof_pod()
    B.windows()
    B.wipers()
    B.mirrors(camera_mirrors)
    B.front()
    B.rear()
    B.sides()
    B.wheels()
    B.doors(doors_open, door_type)
    B.interior()
    for k, v in {"length": L_OVER, "width": W, "height": POD_TOP, "wheel_radius": R_WHEEL, "front_axle_x": X(AXLE_F),
                 "rear_axle_x": X(AXLE_R), "floor_front": FLOOR_LOW, "floor_rear": FLOOR_HIGH,
                 "front_door_x": X(sum(FRONT_DOOR) / 2), "middle_door_x": X(sum(MID_DOOR) / 2), "variant": variant}.items():
        root[k] = v
    root["measured"] = check(root)
    return root


# ------------------------------------------------------------------------------------------------ check stills
def stage(samples):
    sc = bpy.context.scene
    kitparts.cpu_stills(sc, samples)
    try:
        sc.cycles.denoiser = "OPENIMAGEDENOISE"
    except TypeError:
        pass
    sc.cycles.transparent_max_bounces = 32
    sc.cycles.max_bounces = 10
    sc.cycles.glossy_bounces = 4
    sc.cycles.caustics_reflective = sc.cycles.caustics_refractive = False
    sc.view_settings.view_transform = "Khronos PBR Neutral"
    sc.world, N, Lk = kitparts.world("check_world")
    out, bg = N.new("ShaderNodeOutputWorld"), N.new("ShaderNodeBackground")
    hdr = os.path.join(os.path.expanduser("~"), ".blueprint", "polyhaven", "kloofendal_48d_partly_cloudy_puresky",
                       "kloofendal_48d_partly_cloudy_puresky_2k.hdr")
    if os.path.exists(hdr):
        env, cap = N.new("ShaderNodeTexEnvironment"), N.new("ShaderNodeVectorMath")
        env.image = bpy.data.images.load(hdr)
        cap.operation = "MINIMUM"  # the HDRI's own sun is capped; the sun lamp casts the only shadows
        cap.inputs[1].default_value = (2.0, 2.0, 2.0)
        Lk.new(env.outputs["Color"], cap.inputs[0])
        Lk.new(cap.outputs["Vector"], bg.inputs["Color"])
    else:
        bg.inputs["Color"].default_value = (0.55, 0.65, 0.8, 1)
    Lk.new(bg.outputs["Background"], out.inputs["Surface"])
    sun = bpy.data.objects.new("check_sun", bpy.data.lights.new("check_sun", "SUN"))
    sun.data.energy, sun.data.angle = 3.5, math.radians(0.6)
    sun.rotation_euler = (math.radians(48), 0, math.radians(-35))
    sc.collection.objects.link(sun)
    me = bpy.data.meshes.new("check_ground")
    bm = bmesh.new()
    bmesh.ops.create_grid(bm, x_segments=1, y_segments=1, size=150)
    bm.to_mesh(me)
    bm.free()
    me.materials.append(plain("check_asphalt", (0.075, 0.075, 0.078), 0.85, noise=0.6))
    sc.collection.objects.link(bpy.data.objects.new("check_ground", me))
    cam = bpy.data.objects.new("check_cam", bpy.data.cameras.new("check_cam"))
    sc.collection.objects.link(cam)
    sc.camera = cam
    return sc, cam


def shoot(sc, cam, path, eye, target, lens):
    cam.location = eye
    cam.rotation_euler = kitparts.look_along(Vector(target) - Vector(eye))
    cam.data.lens = lens
    cam.data.clip_start = 0.05
    sc.render.filepath = path
    bpy.ops.render.render(write_still=True)
    print("still", path)


SHOTS = {  # name: (eye, target, lens, setup); bus coordinates (nose +x, kerb side -y)
    "front_right": ((HX + 9.0, -11.0, 1.55), (0.6, 0.0, 1.45), 50, {}),
    "front_left": ((HX + 7.5, 11.5, 1.55), (0.3, 0.0, 1.45), 50, {}),
    "front": ((HX + 16.0, 0.0, 1.6), (HX, 0.0, 1.62), 85, {}),
    "front_close": ((HX + 3.3, -3.5, 1.35), (HX - 0.5, -0.2, 1.45), 28, {}),
    "side": ((0.0, -19.0, 1.6), (0.0, 0.0, 1.55), 42, {}),
    "rear": ((-HX - 8.5, 9.5, 1.6), (-0.8, 0.0, 1.4), 50, {"brake": 1.0}),
    "door_open": ((X(0.0) + 1.2, -4.2, 1.45), (X(0.95), -HW + 0.4, 1.05), 26, {"doors": 1.0}),
    "door_plug": ((X(3.8), -7.5, 1.7), (X(3.8), -HW, 1.25), 20, {"doors": 1.0, "door_type": "plug"}),
    "steer": ((HX + 4.5, 5.5, 2.4), (X(2.5), 0.9, 0.55), 32, {"steer": math.radians(30)}),
    "interior": ((X(4.2), 3.3, 1.75), (X(4.6), -0.6, 1.05), 24, {}),
    "wheelchair_bay": ((X(7.55), -0.15, 1.45), (X(6.2), 1.1, 0.75), 18, {}),
    "aisle": ((X(6.9), 0.12, 1.60), (X(1.2), -0.15, 1.40), 20, {}),
    "cabin_sign": ((X(3.9), 0.55, 1.55), (X(2.3), -1.2, 2.25), 22, {}),
    "sign_side": ((X(2.3), -3.2, 2.0), (X(2.3), -HW, 2.26), 45, {}),
    "roof_cap": ((HX + 2.6, -2.4, 3.15), (HX - 0.4, 0.0, 3.0), 35, {}),
    "sign_front": ((HX + 3.2, 0.0, 2.2), (HX, 0.0, 2.49), 50, {}),
    "sign_rear": ((-HX - 3.2, 0.0, 2.2), (-HX, 0.0, 2.51), 55, {}),
}
OTHER_VARIANT_SHOTS = ("front_right", "front", "front_close", "side")


def stills(roots, out_dir, samples, shots):
    os.makedirs(out_dir, exist_ok=True)
    sc, cam = stage(samples)

    def show(root, on):
        for o in [root, *root.children_recursive]:
            o.hide_render = not on

    for r in roots:
        show(r, False)
    for i, r in enumerate(roots):
        show(r, True)
        for name in (shots if i == 0 else [n for n in OTHER_VARIANT_SHOTS if n in shots]):
            eye, target, lens, setup = SHOTS[name]
            keep = {k: r[k] for k in ("doors_open", "door_plug", "door_type", "steer", "brake")}
            set_doors(r, setup.get("doors", 0.0), setup.get("door_type", "inward"))
            steer(r, setup.get("steer", 0.0))
            set_lights(r, brake=setup.get("brake", 0.0))
            m = r.matrix_world  # shots are in the bus's own frame
            shoot(sc, cam, os.path.join(out_dir, f"{r['variant']}_{name}.png"), m @ Vector(eye), m @ Vector(target), lens)
            for k, v in keep.items():
                r[k] = v
            r.update_tag()
        show(r, False)
    for r in roots:
        show(r, True)


def main():
    argv = kitparts.script_args()
    opts, i = {}, 0
    while i < len(argv):
        k = argv[i].lstrip("-")
        if i + 1 < len(argv) and not argv[i + 1].startswith("--"):
            opts[k], i = argv[i + 1], i + 2
        else:
            opts[k], i = True, i + 1
    variants = list(VARIANTS) if opts.get("variant", "all") == "all" else [opts["variant"]]
    out = os.path.abspath(os.path.expanduser(opts.get("out", os.path.join("~", ".blueprint", "kit", "korean_city_bus.blend"))))
    for o in list(bpy.data.objects):
        bpy.data.objects.remove(o, do_unlink=True)
    for c in list(bpy.data.collections):
        bpy.data.collections.remove(c)
    roots = []
    for v in variants:
        r = build(v, doors_open=float(opts.get("doors", 0.0)), lights=float(opts.get("lights", 0.0)),
                  drl=float(opts.get("drl", 1.0)), camera_mirrors=bool(opts.get("camera-mirrors")),
                  door_type=str(opts.get("door-type", "inward")))
        r.location.y = 5.0 * len(roots)  # the kit file: green at the origin, blue 5 m to its left (+y)
        roots.append(r)
        m = r["measured"]
        print(f"bus {v}: " + ", ".join(f"{k} {m[k]:.3f}" if isinstance(m[k], float) else f"{k} {m[k]}" for k in m.keys()))
    print("saved", kitparts.save(out, compress=True))
    if opts.get("check"):
        shots = str(opts.get("shots", ",".join(SHOTS))).split(",")
        stills(roots, os.path.abspath(os.path.expanduser(opts.get("check-dir", os.path.join(os.path.dirname(out), "check")))),
               int(opts.get("samples", 32)), shots)


if __name__ == "__main__":
    main()
