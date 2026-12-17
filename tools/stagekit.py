"""What staging.py puts into a flat: the materials, and makers for every piece that is not in the plan's own builder.

`Kit(G)` takes a unit builder's globals (houses/apartment/build.py and the builders copied from it) and uses its helpers
(P, box, link, _obj, principled, textured, glass, place). Places are plan metres (x right, y down), heights are metres over
the floor. A piece that faces a way takes `at` (plan) and `d` (a plan direction, Vector((0, 1)) looks down the sheet): its own
+x points along d, its +y to the side. Our own work, code only; scans are Poly Haven's (CC0).
"""
import math
import random

import bmesh
import bpy
import numpy as np
from mathutils import Matrix, Vector

WARM = (1.0, 0.70, 0.42)


def _linear(a):
    return np.where(a < 0.04045, a / 12.92, ((a + 0.055) / 1.055) ** 2.4)


def scan_level(path):
    """Mean of the brightest channel of an image, scene-linear: what a tint over its greyscale has to be divided by."""
    im = bpy.data.images.load(path, check_existing=True)
    a = np.empty(len(im.pixels), np.float32)
    im.pixels.foreach_get(a)
    return float(_linear(a.reshape(-1, 4)[::97, :3]).max(1).mean())


def ring(hx, hy, n=4.0, count=64, cx=0.0, cy=0.0):
    """A superellipse: n = 2 is an ellipse, 4 a soft square, 10 nearly a rectangle."""
    out = []
    for k in range(count):
        c, s = math.cos(2 * math.pi * k / count), math.sin(2 * math.pi * k / count)
        out.append((cx + hx * math.copysign(abs(c) ** (2 / n), c), cy + hy * math.copysign(abs(s) ** (2 / n), s)))
    return out


def dee(x0, x1, hy, r=0.04, count=64):
    """Flat behind at x0, round in front at x1: the outline of a toilet and of its seat."""
    xm, pts, half = x0 + (x1 - x0) * 0.42, [], count // 2
    n_arc, n_side, n_cor = int(half * 0.55), int(half * 0.2), 0
    n_cor = int(half * 0.12)
    n_back = half - n_arc - n_side - n_cor
    for k in range(n_arc):
        t = math.pi / 2 * k / n_arc
        pts.append((xm + (x1 - xm) * math.cos(t) ** 0.9, hy * math.sin(t) ** 0.92))
    for k in range(n_side):
        pts.append((xm + (x0 + r - xm) * k / n_side, hy))
    for k in range(n_cor):
        t = math.pi / 2 * k / n_cor
        pts.append((x0 + r - r * math.sin(t), hy - r + r * math.cos(t)))
    for k in range(n_back):
        pts.append((x0, (hy - r) * (1 - k / n_back)))
    return pts + [(x0, 0.0)] + [(x, -y) for x, y in reversed(pts[1:])]


class Kit:
    def __init__(self, G):
        self.G, self.M, self.P, self.box, self.lk = G, G["M"], G["P"], G["box"], G["lookkit"]
        self.lamps = float(G["OPTS"].get("lamps", 0.7))
        self.mats = {}

    # ------------------------------------------------------------ materials
    def mat(self, key, make):
        if key not in self.mats:
            self.mats[key] = make()
        return self.mats[key]

    def plain(self, name, rgb, rough=0.5, metal=0.0, **kw):
        return self.mat(name, lambda: self.lk.wear(self.G["principled"]("stage_" + name, rgb, rough, metal), **(kw or dict(smudge=0.06))))

    def cloth(self, name, tex, rgb, size=0.27, normal=1.0, sheen=0.35, rough=0.9):
        """A woven cloth of any colour: the scan gives threads and relief, `rgb` the colour."""
        def make():
            m = self.G["textured"]("stage_" + name, tex, size, sat=0.0, value=1.0 / scan_level(self.G["ASSETS"][tex]["diff"]), tint=rgb,
                                   rough=(0.0, rough), normal=normal)
            b = m.node_tree.nodes["Principled BSDF"]
            self.G["inp"](b, "Sheen Weight", sheen)
            self.G["inp"](b, "Sheen Roughness", 0.45)
            return m
        return self.mat(name, make)

    def paper_wall(self, name, rgb):
        """Vinyl silk wall paper: a fine vertical relief and the faint unevenness of the wall under it."""
        m = self.G["principled"]("stage_" + name, rgb, 0.62)
        N, L = m.node_tree.nodes, m.node_tree.links
        mp, pos, n, bump = N.new("ShaderNodeVectorMath"), N.new("ShaderNodeNewGeometry"), N.new("ShaderNodeTexNoise"), N.new("ShaderNodeBump")
        mp.operation = "MULTIPLY"
        mp.inputs[1].default_value = (520, 520, 60)
        L.new(pos.outputs["Position"], mp.inputs[0])
        n.inputs["Scale"].default_value, n.inputs["Detail"].default_value = 1.0, 2.0
        L.new(mp.outputs[0], n.inputs["Vector"])
        bump.inputs["Strength"].default_value, bump.inputs["Distance"].default_value = 0.35, 0.0004
        L.new(n.outputs[0], bump.inputs["Height"])
        L.new(bump.outputs[0], N["Principled BSDF"].inputs["Normal"])
        return self.lk.wear(m, smudge=0.07, wave=0.0007, wave_size=0.55, mottle=0.03, mottle_size=0.9)

    def marble(self, name, base=(0.74, 0.725, 0.69), vein=(0.40, 0.375, 0.34), lean=(0.55, 0.9, 1.0), size=1.0, rough=0.14):
        """Polished stone in large slabs: veins that run one way and wander, strong in places and gone in others, on a cloudy ground."""
        m = self.G["principled"]("stage_" + name, base, rough)
        g = self.lk._Graph(m)
        x, y, z = g.xyz(g.pos)
        along = g.math("ADD", g.math("ADD", g.math("MULTIPLY", x, lean[0]), g.math("MULTIPLY", y, lean[1])), g.math("MULTIPLY", z, lean[2]))

        def veins(freq, warp, scale, width, seed):
            w = g.math("MULTIPLY", g.math("SUBTRACT", g.noise((scale, scale, scale), 7, seed), 0.5), warp)
            line = g.math("ABSOLUTE", g.math("SINE", g.math("MULTIPLY", g.math("ADD", along, w), freq / size)))
            return g.range(line, width, 0.0)

        col = g.mix("RGBA", g.range(g.noise((1.6, 1.6, 1.6), 7), 0.35, 0.70, 0.0, 0.5), (*base, 1), (base[0] * 0.80, base[1] * 0.80, base[2] * 0.81, 1))
        here = g.range(g.noise((1.0, 1.0, 1.0), 3, 7.0), 0.42, 0.66)
        col = g.mix("RGBA", g.math("MULTIPLY", g.math("MULTIPLY", veins(2.6, 1.5, 0.9, 0.16, 3.0), here), 0.40), col, (*vein, 1))  # the smoke round a vein
        col = g.mix("RGBA", g.math("MULTIPLY", g.math("MULTIPLY", veins(2.6, 1.5, 0.9, 0.022, 3.0), here), 0.65), col, (*(v * 0.7 for v in vein), 1))
        col = g.mix("RGBA", g.math("MULTIPLY", veins(5.3, 1.1, 1.7, 0.018, 9.0), 0.22), col, (*vein, 1))
        g.set(Base_Color=col)
        return self.lk.wear(m, smudge=0.04, smudge_size=0.4)

    def tile(self, name, plane, size, rgb, grout, rough=0.3, cloud=0.10):
        """Porcelain in `size` (width, height) laid in the world: plane "XZ", "YZ" or "XY". Each tile a little off the next, joints sunk."""
        m = self.G["principled"]("stage_" + name, rgb, rough)
        g = self.lk._Graph(m)
        s = dict(zip("XYZ", g.xyz(g.pos)))
        uv = g.N.new("ShaderNodeCombineXYZ")
        for k, a in enumerate(plane):
            g.L.new(s[a], uv.inputs[k])
        t = g.N.new("ShaderNodeTexBrick")
        t.offset = 0
        for key, v in (("Scale", 1), ("Brick Width", size[0]), ("Row Height", size[1]), ("Mortar Size", 0.0011), ("Mortar Smooth", 0.2),
                       ("Color1", (*rgb, 1)), ("Color2", (*(c * 0.95 for c in rgb), 1)), ("Mortar", (*grout, 1))):
            t.inputs[key].default_value = v
        g.L.new(uv.outputs[0], t.inputs["Vector"])
        soft = g.range(g.noise((2.3, 2.3, 2.3), 6, 4.0), 0.3, 0.7, 1.0 - cloud, 1.0 + cloud * 0.4)
        n = g.N.new("ShaderNodeVectorMath")
        n.operation = "SCALE"
        g.L.new(t.outputs["Color"], n.inputs[0])
        g.L.new(soft, n.inputs["Scale"])
        g.set(Base_Color=n.outputs[0])
        b = g.N.new("ShaderNodeBump")
        b.inputs["Strength"].default_value, b.inputs["Distance"].default_value, b.invert = 0.6, 0.0012, True
        g.L.new(t.outputs["Fac"], b.inputs["Height"])
        g.L.new(b.outputs[0], g.b.inputs["Normal"])
        return self.lk.wear(m, smudge=0.06, smudge_size=0.3, wave=0.0003, wave_size=0.5)

    def sheer(self, name, open_=0.42, rgb=(0.93, 0.93, 0.91)):
        """Voile: part of the light passes straight through the weave, the rest glows in the cloth."""
        m = bpy.data.materials.new("stage_" + name)
        m.use_nodes = True
        N, L = m.node_tree.nodes, m.node_tree.links
        N.remove(next(n for n in N if n.type == "BSDF_PRINCIPLED"))
        d, t, p = N.new("ShaderNodeBsdfDiffuse"), N.new("ShaderNodeBsdfTranslucent"), N.new("ShaderNodeBsdfTransparent")
        a, b = N.new("ShaderNodeMixShader"), N.new("ShaderNodeMixShader")
        d.inputs[0].default_value = t.inputs[0].default_value = (*rgb, 1)
        a.inputs[0].default_value = 0.62
        L.new(d.outputs[0], a.inputs[1])
        L.new(t.outputs[0], a.inputs[2])
        # seen edge-on a fold hides what is behind it, seen square it lets half through
        face, k = N.new("ShaderNodeLayerWeight"), N.new("ShaderNodeMapRange")
        face.inputs["Blend"].default_value = 0.35
        for i, v in ((1, 0.0), (2, 0.8), (3, 1.0 - open_), (4, 0.97)):
            k.inputs[i].default_value = v
        L.new(face.outputs["Facing"], k.inputs[0])
        L.new(k.outputs[0], b.inputs[0])
        L.new(p.outputs[0], b.inputs[1])
        L.new(a.outputs[0], b.inputs[2])
        L.new(b.outputs[0], next(n for n in N if n.type == "OUTPUT_MATERIAL").inputs["Surface"])
        return m

    def shade(self):
        def make():
            m = self.cloth("shade", "hessian_380", (0.70, 0.62, 0.50), normal=0.6, sheen=0.0)
            N, L = m.node_tree.nodes, m.node_tree.links  # lit from inside, the weave glows
            tr, mx, b = N.new("ShaderNodeBsdfTranslucent"), N.new("ShaderNodeMixShader"), next(n for n in N if n.type == "BSDF_PRINCIPLED")
            L.new(b.inputs["Base Color"].links[0].from_socket, tr.inputs[0])
            mx.inputs[0].default_value = 0.55
            L.new(b.outputs[0], mx.inputs[1])
            L.new(tr.outputs[0], mx.inputs[2])
            L.new(mx.outputs[0], next(n for n in N if n.type == "OUTPUT_MATERIAL").inputs["Surface"])
            return m
        return self.mat("shade_lit", make)

    def led(self):
        return self.mat("led", lambda: self.G["principled"]("stage_led", (1.0, 0.8, 0.6), 0.5, emission=(1.0, 0.72, 0.44), estr=9.0 * self.lamps))

    def ceramic(self):
        return self.plain("ceramic", (0.80, 0.795, 0.775), 0.07, smudge=0.03, smudge_size=0.2)

    def chrome(self):
        return self.plain("chrome", (0.72, 0.72, 0.73), 0.12, 1.0, smudge=0.05, smudge_size=0.08)

    def black(self):
        return self.plain("black", (0.02, 0.02, 0.021), 0.38, 0.6, smudge=0.08, smudge_size=0.1)

    def bronze(self):
        return self.plain("bronze", (0.10, 0.075, 0.05), 0.32, 1.0, smudge=0.08, smudge_size=0.15)

    def towel(self, rgb=(0.74, 0.715, 0.67), name="towel"):
        return self.cloth(name, "waffle_pique_cotton", rgb, size=0.2, normal=1.6, sheen=0.5)

    # ------------------------------------------------------------ shapes
    def world(self, at, d, lx, ly):
        """A point of a piece in its own frame -> plan x, y."""
        return at[0] + d[0] * lx - d[1] * ly, at[1] + d[1] * lx + d[0] * ly

    def pipe(self, pts, r, mat, name="pipe", smooth=False, res=6, coll=None):
        cu = bpy.data.curves.new("stage_" + name, "CURVE")
        cu.dimensions, cu.bevel_depth, cu.bevel_resolution, cu.use_fill_caps = "3D", r, res, True
        sp = cu.splines.new("NURBS" if smooth else "POLY")
        sp.points.add(len(pts) - 1)
        mid = sum((Vector((*self.P(x, y), z)) for x, y, z in pts), Vector()) / len(pts)
        for s, (x, y, z) in zip(sp.points, pts):
            s.co = (*(Vector((*self.P(x, y), z)) - mid), 1)
        if smooth:
            sp.use_endpoint_u, sp.order_u, sp.resolution_u = True, 3, 10
        cu.materials.append(mat)
        o = self.G["link"](bpy.data.objects.new("stage_" + name, cu), coll)
        o.location = mid
        return o

    def lathe(self, prof, mat, at, name="lathe", seg=64, coll=None, curve=0, d=None):
        """Turn a profile of (radius, height). `curve` steps between points make it a thrown pot instead of a stack of cones;
        `d` lays its axis along a plan direction (a washer's door)."""
        if curve:
            p = [prof[0], *prof, prof[-1]]
            prof = [tuple(0.5 * (2 * b[k] + (c[k] - a[k]) * t + (2 * a[k] - 5 * b[k] + 4 * c[k] - e[k]) * t * t + (3 * b[k] - a[k] - 3 * c[k] + e[k]) * t ** 3) for k in (0, 1))
                    for a, b, c, e in zip(p, p[1:], p[2:], p[3:]) for t in (i / curve for i in range(curve))] + [prof[-1]]
            prof = [(max(0.0, r), z) for r, z in prof]
        bm = bmesh.new()
        rings = [[bm.verts.new((r * math.cos(2 * math.pi * i / seg), r * math.sin(2 * math.pi * i / seg), z)) for i in range(seg)] for r, z in prof]
        for a, b in zip(rings, rings[1:]):
            for i in range(seg):
                bm.faces.new((a[i], a[(i + 1) % seg], b[(i + 1) % seg], b[i])).smooth = True
        o = self.G["_obj"]("stage_" + name, bm, [mat], coll)
        q = self.P(at[0], at[1])
        o.location = (q.x, q.y, at[2])
        if d is not None:
            o.rotation_euler = Vector((d[0], -d[1], 0)).to_track_quat("Z", "Y").to_euler()
        return o

    def loft(self, rings, mat, at, d=(1, 0), name="loft", caps=(True, True)):
        """Skin closed outlines [(lx, ly), ...] given with a height each: [(outline, z), ...], all of one count."""
        bm = bmesh.new()
        q = self.P(*at)
        R = []
        for pts, z in rings:
            row = []
            for lx, ly in pts:
                p = self.P(*self.world(at, d, lx, ly))
                row.append(bm.verts.new((p.x - q.x, p.y - q.y, z)))
            R.append(row)
        n = len(R[0])
        for a, b in zip(R, R[1:]):
            for i in range(n):
                bm.faces.new((a[i], a[(i + 1) % n], b[(i + 1) % n], b[i])).smooth = True
        for use, row, flip in ((caps[0], R[0], True), (caps[1], R[-1], False)):
            if use:
                bm.faces.new(row[::-1] if flip else row).smooth = True
        bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
        o = self.G["_obj"]("stage_" + name, bm, [mat])
        o.location = (q.x, q.y, 0.0)
        return o

    def sheet(self, f, nu, nv, mat, name="sheet", thick=0.0, coll=None):
        """f(u, v) -> plan x, plan y, z."""
        bm = bmesh.new()
        V = [[Vector((*self.P(*(f(i / nu, j / nv)[:2])), f(i / nu, j / nv)[2])) for j in range(nv + 1)] for i in range(nu + 1)]
        mid = (V[0][0] + V[-1][-1]) / 2
        V = [[bm.verts.new(p - mid) for p in row] for row in V]
        for i in range(nu):
            for j in range(nv):
                bm.faces.new((V[i][j], V[i + 1][j], V[i + 1][j + 1], V[i][j + 1])).smooth = True
        o = self.G["_obj"]("stage_" + name, bm, [mat], coll)
        o.location = mid
        if thick:
            o.modifiers.new("thick", "SOLIDIFY").thickness = thick
        return o

    def block(self, name, at, d, lx0, lx1, ly0, ly1, z0, z1, mat, bevel=0.003, seg=2, coll=None):
        """A box in a piece's own frame (d along an axis of the plan)."""
        (ax, ay), (bx, by) = self.world(at, d, lx0, ly0), self.world(at, d, lx1, ly1)
        return self.box("stage_" + name, min(ax, bx), max(ax, bx), min(ay, by), max(ay, by), z0, z1, mat, bevel=bevel, seg=seg, coll=coll)

    def lamp(self, kind, x, y, z, watts, size=0.05, rgb=WARM, size_y=None, rot=(0, 0, 0)):
        ld = bpy.data.lights.new("stage_lamp", kind)
        ld.energy, ld.color = watts * self.lamps, rgb
        if kind == "AREA":
            ld.shape, ld.size, ld.size_y = "RECTANGLE", size, size_y or size
        else:
            ld.shadow_soft_size = size
            if kind == "SPOT":
                ld.spot_size, ld.spot_blend = math.radians(105), 0.8
        o = self.G["link"](bpy.data.objects.new("stage_lamp", ld), self.G["INTERIOR"])
        q = self.P(x, y)
        o.location, o.rotation_euler = (q.x, q.y, z), rot
        return o

    # ------------------------------------------------------------ cloth that hangs and lies
    def curtain(self, ax, a0, a1, c, mat, z1, fold, amp, name, seed, z0=0.012):
        rnd = random.Random(seed)
        w = abs(a1 - a0)
        ph = [rnd.uniform(0, 6.28) for _ in range(5)]

        def f(u, v):
            s = u * w
            q = 2 * math.pi * s / fold + 0.9 * math.sin(s * 2.1 + ph[0]) + 0.5 * math.sin(s * 5.3 + ph[1])
            k = 0.75 + 0.25 * math.sin(s * 3.1 + ph[2])
            loose = 1.0 + 0.35 * (1 - v)  # pinched at the tape, wider at the hem
            e = amp * k * loose * (math.sin(q) + 0.28 * math.sin(2 * q + ph[3] + 0.8 * v))
            along = a0 + (a1 - a0) * u + 0.35 * amp * math.cos(q) * loose
            z = z0 + (z1 - z0) * v
            return (along, c + e, z) if ax == "x" else (c + e, along, z)
        return self.sheet(f, max(6, int(w / fold * 22)), 20, mat, name)

    def rug(self, x0, x1, y0, y1, rgb, pile=0.017, per_m2=52000, round_=False, name="rug"):
        """A woven ground and a pile of real hairs, turned in patches where feet have gone."""
        cx, cy, r = (x0 + x1) / 2, (y0 + y1) / 2, (x1 - x0) / 2
        ground = self.cloth("rug_ground", "waffle_pique_cotton", (0.47, 0.43, 0.37))
        if round_:
            self.lathe([(0.0, 0.0), (r, 0.0), (r, 0.010), (0.0, 0.010)], ground, (cx, cy, 0.007), name, 96)
        else:
            self.box("stage_" + name, x0, x1, y0, y1, 0.007, 0.017, ground, bevel=0.003)
        n = int((x1 - x0) * (y1 - y0) * per_m2)
        rng = np.random.default_rng(3)
        x, y = rng.uniform(x0 + 0.004, x1 - 0.004, n), rng.uniform(y0 + 0.004, y1 - 0.004, n)
        if round_:
            keep = (x - cx) ** 2 + (y - cy) ** 2 < (r - 0.004) ** 2
            x, y = x[keep], y[keep]
            n = len(x)
        o0 = self.P(cx, cy)
        root = np.stack([x - cx, cy - y, np.full(n, 0.017)], 1)
        swirl = np.sin(x * 4.1 + 2 * np.sin(y * 2.7)) * 2.2 + rng.normal(0, 0.7, n)
        ln = pile * rng.uniform(0.75, 1.1, n) * (1 - 0.10 * (np.sin(x * 6 + y * 3) > 0.6))
        bend = ln * rng.uniform(0.25, 0.7, n)
        d = np.stack([np.cos(swirl) * bend, np.sin(swirl) * bend, ln], 1)
        pts = np.stack([root, root + d * (0.2, 0.2, 0.6), root + d], 1).reshape(-1, 3)
        hc = bpy.data.hair_curves.new("stage_rug_pile")
        hc.add_curves([3] * n)
        hc.points.foreach_set("position", pts.astype(np.float32).ravel())
        rad = hc.attributes.get("radius") or hc.attributes.new("radius", "FLOAT", "POINT")
        rad.data.foreach_set("value", np.tile(np.array([0.0013, 0.0013, 0.0008], np.float32), n))

        def make():
            m = self.G["principled"]("stage_pile", rgb, 0.85)
            self.G["inp"](m.node_tree.nodes["Principled BSDF"], "Sheen Weight", 0.3)
            return self.lk.wear(m, mottle=0.12, mottle_size=0.25)
        hc.materials.append(self.mat("pile%.2f%.2f%.2f" % rgb, make))
        o = self.G["link"](bpy.data.objects.new("stage_rug_pile", hc))
        o.location = (o0.x, o0.y, 0.0)
        return o

    def hung_towel(self, at, n, w, z, drop, mat, rod=0.011, back=0.8):
        """A towel over a bar that stands off the wall along n: falls in front and (`back` as far) behind, with soft folds."""
        t = (-n[1], n[0])
        L, half = drop * (1 + back), math.pi * rod

        def f(u, v):
            s, a = v * (L + half), (u - 0.5) * w
            wob = 0.004 * math.sin(u * 13 + 1.0) + 0.003 * math.sin(u * 29)
            if s < drop:
                off, zz = rod + wob * (1 - s / drop), z - drop + s
            elif s < drop + half:
                q = (s - drop) / rod
                off, zz = rod * math.cos(q), z + rod * math.sin(q)
            else:
                off, zz = -rod - wob * 0.5 * (s - drop - half) / drop, z - (s - drop - half)
            return at[0] + t[0] * a + n[0] * off, at[1] + t[1] * a + n[1] * off, zz + 0.002 * math.sin(u * 9)
        return self.sheet(f, 40, 60, mat, "towel", thick=0.007)

    def folded(self, at, d, z, w, l, n, mats, h=0.032):
        """A stack of folded towels or knits: each a soft slab with its fold to the front."""
        for k in range(n):
            s = 1 - 0.012 * ((k * 7) % 4)
            m = mats[k % len(mats)]
            dx = 0.004 * ((k * 5) % 3 - 1)
            self.loft([(ring(l / 2 * s * q, w / 2 * s * q2, 9, 48, cx=dx), z + k * h + zz) for q, q2, zz in
                       ((0.95, 0.96, 0.001), (1.0, 0.99, 0.008), (1.0, 1.0, h * 0.45), (0.985, 0.985, h * 0.5), (1.0, 1.0, h * 0.56), (1.0, 0.99, h - 0.007), (0.95, 0.96, h - 0.001))],
                      m, at, d, "folded")
        return z + n * h

    # ------------------------------------------------------------ small things
    def shaded(self, x, y, z, r0, r1, h, watts):
        """A drum shade open top and bottom with a bulb in it."""
        sh, hem = self.shade(), self.cloth("hem", "hessian_380", (0.60, 0.565, 0.51), normal=0.8)
        self.lathe([(r0, 0.0), (r1, h), (r1 - 0.002, h), (r0 - 0.002, 0.0)], sh, (x, y, z), "shade")
        for r, zz in ((r0, 0.003), (r1, h - 0.003)):
            self.lathe([(r - 0.003, zz - 0.004), (r + 0.0015, zz - 0.004), (r + 0.0015, zz + 0.004), (r - 0.003, zz + 0.004)], hem, (x, y, z), "shade_hem")
        bulb = self.mat("bulb", lambda: self.G["principled"]("stage_bulb", (1, 0.8, 0.6), 0.4, emission=(1.0, 0.66, 0.36), estr=30.0))
        self.lathe([(0.0, -0.035), (0.022, -0.028), (0.03, 0.0), (0.022, 0.03), (0.012, 0.05)], bulb, (x, y, z + h * 0.5), "bulb", 24, curve=4)
        self.lamp("POINT", x, y, z + h * 0.5, watts, 0.03)

    def floor_lamp(self, x, y):
        m = self.bronze()
        self.lathe([(0.0, 0.0), (0.14, 0.0), (0.142, 0.004), (0.14, 0.016), (0.02, 0.02), (0.0, 0.02)], m, (x, y, 0.0), "lamp_foot")
        self.pipe([(x, y, 0.015), (x, y, 1.50)], 0.009, m, "lamp_stem")
        self.shaded(x, y, 1.30, 0.19, 0.15, 0.25, 26)

    def table_lamp(self, x, y, z):
        self.lathe([(0.0, 0.0), (0.06, 0.0), (0.085, 0.03), (0.095, 0.09), (0.07, 0.16), (0.02, 0.19), (0.012, 0.23), (0.0, 0.23)], self.ceramic(), (x, y, z), "lamp_body", curve=8)
        self.shaded(x, y, z + 0.21, 0.135, 0.105, 0.18, 13)

    def book(self, x, y, z, w, d, h, turn, rgb):
        box, paper = self.box, self.plain("paper", (0.80, 0.76, 0.67), 0.85)
        cov = self.cloth("book%.2f%.2f" % rgb[:2], "cotton_jersey", rgb, normal=0.5, sheen=0.0, rough=0.7)
        for nm, g, gz0, gz1, mat in (("book_pages", 0.004, 0.003, h - 0.003, paper), ("book_cover", 0.0, 0.0, 0.003, cov), ("book_cover", 0.0, h - 0.003, h, cov)):
            o = box("stage_" + nm, x - w / 2 + g, x + w / 2 - g, y - d / 2 + g, y + d / 2 - g, z + gz0, z + gz1, mat, bevel=0.0012)
            o.rotation_euler.z = math.radians(turn)
        s = box("stage_book_cover", x - w / 2 - 0.001, x - w / 2 + 0.003, y - d / 2, y + d / 2, z, z + h, cov, bevel=0.0015)
        q, a = self.P(x, y), math.radians(turn)
        s.rotation_euler.z = a
        s.location = Vector((q.x, q.y, s.location.z)) + Matrix.Rotation(a, 3, "Z") @ Vector((-w / 2, 0, 0))

    def cup(self, x, y, z):
        c = self.ceramic()
        self.lathe([(0.0, 0.004), (0.045, 0.004), (0.072, 0.012), (0.074, 0.011), (0.048, 0.0), (0.0, 0.0)], c, (x, y, z), "saucer")
        self.lathe([(0.0, 0.006), (0.022, 0.006), (0.036, 0.03), (0.040, 0.058), (0.0425, 0.058), (0.0385, 0.028), (0.025, 0.0), (0.0, 0.0)], c, (x, y, z + 0.004), "cup")
        self.lathe([(0.0, 0.046), (0.0375, 0.046)], self.plain("coffee", (0.035, 0.015, 0.006), 0.08), (x, y, z + 0.004), "coffee")
        self.pipe([(x + (0.0385 + 0.017 * math.sin(t)) * 0.8, y + (0.0385 + 0.017 * math.sin(t)) * 0.6, z + 0.035 + 0.015 * math.cos(t)) for t in (k * math.pi / 10 for k in range(11))],
                  0.0032, c, "cup_handle", smooth=True)

    def tumbler(self, x, y, z):
        g = self.mat("tumbler", lambda: self.G["glass"]("stage_tumbler", (0.96, 0.98, 0.97)))
        self.lathe([(0.0, 0.004), (0.030, 0.004), (0.036, 0.09), (0.0335, 0.09), (0.028, 0.009), (0.0, 0.009)], g, (x, y, z), "tumbler")

    def setting(self, x, y, z):
        c = self.ceramic()
        self.lathe([(0.0, 0.004), (0.085, 0.004), (0.13, 0.017), (0.134, 0.016), (0.09, 0.0), (0.0, 0.0)], c, (x, y, z + 0.0005), "plate")
        self.lathe([(0.0, 0.004), (0.05, 0.004), (0.074, 0.045), (0.077, 0.045), (0.054, 0.0), (0.0, 0.0)], c, (x, y, z + 0.0055), "bowl")

    def candles(self, x, y, z, along=(0, 1)):
        self.lathe([(0.0, 0.0), (0.145, 0.0), (0.15, 0.014), (0.146, 0.014), (0.142, 0.004), (0.0, 0.004)], self.bronze(), (x, y, z), "tray")

        def make():
            w = self.G["principled"]("stage_wax", (0.80, 0.74, 0.62), 0.5)
            self.G["inp"](w.node_tree.nodes["Principled BSDF"], "Subsurface Weight", 0.4)
            return w
        for s, h, r in ((-0.04, 0.11, 0.028), (0.05, 0.075, 0.028)):
            self.lathe([(0.0, 0.0), (r, 0.0), (r, h - 0.003), (r - 0.004, h), (0.0, h - 0.006)], self.mat("wax", make), (x + along[0] * s, y + along[1] * s, z + 0.004), "candle", 40)

    def twigs(self, x, y, z, height, seed=0):
        """Three cut twigs standing in a vase: thin, forked, a few dry buds. (The scanned branches on Poly Haven are tree limbs.)"""
        rnd = random.Random(seed)
        bark = self.plain("bark", (0.085, 0.055, 0.035), 0.8)
        cu = bpy.data.curves.new("stage_twig", "CURVE")
        cu.dimensions, cu.bevel_depth, cu.bevel_resolution, cu.use_fill_caps = "3D", 1.0, 2, True
        buds = bmesh.new()

        def grow(p, d, length, r, depth):
            n = max(5, int(length / 0.03))
            sp = cu.splines.new("POLY")
            sp.points.add(n)
            for i in range(n + 1):
                k = i / n
                sp.points[i].co, sp.points[i].radius = (*p, 1), r * (1 - 0.65 * k)
                if depth < 3 and 0.25 < k < 0.95 and rnd.random() < (0.22 if depth else 0.30):
                    side = Vector((rnd.uniform(-1, 1), rnd.uniform(-1, 1), rnd.uniform(0.2, 0.9))).normalized()
                    grow(p.copy(), (d + side * 0.75).normalized(), length * rnd.uniform(0.25, 0.5) * (1.1 - 0.5 * k), r * (1 - 0.6 * k) * 0.65, depth + 1)
                if depth and rnd.random() < 0.2:
                    bmesh.ops.create_uvsphere(buds, u_segments=8, v_segments=6, radius=rnd.uniform(0.0022, 0.004),
                                              matrix=Matrix.Translation(p + d.cross(Vector((rnd.random(), 1, 0))).normalized() * 0.003) @ Matrix.Diagonal((1, 1, 1.5, 1)))
                d = (d + Vector((rnd.gauss(0, 0.07), rnd.gauss(0, 0.07), 0.015))).normalized()
                p = p + d * (length / n)

        for i in range(3):
            a = 2.1 * i + rnd.uniform(-0.4, 0.4)
            grow(Vector(), Vector((0.26 * math.cos(a), 0.26 * math.sin(a), 1)).normalized(), height * rnd.uniform(0.8, 1.0), 0.0032, 0)
        cu.materials.append(bark)
        q = self.P(x, y)
        o = self.G["link"](bpy.data.objects.new("stage_twig", cu))
        for f in buds.faces:
            f.smooth = True
        for e in (o, self.G["_obj"]("stage_bud", buds, [bark])):
            e.location = (q.x, q.y, z)

    def plant(self, mid, k, x, y, z, height, yaw):
        """One plant out of a Poly Haven set file, as an instance."""
        src, _, _ = self.G["model_src"](mid)

        def span(o):
            zs = [(o.matrix_world @ Vector(c)).z for c in o.bound_box]
            return max(zs) - min(zs)
        o = sorted((o for o in src.objects if o.type == "MESH"), key=span)[k]
        cs = [o.matrix_world @ Vector(c) for c in o.bound_box]
        lo = min(c.z for c in cs)
        mid_ = Vector(((min(c.x for c in cs) + max(c.x for c in cs)) / 2, (min(c.y for c in cs) + max(c.y for c in cs)) / 2, lo))
        e = self.G["link"](bpy.data.objects.new("stage_plant", o.data))
        q = self.P(x, y)
        e.matrix_world = (Matrix.Translation((q.x, q.y, z)) @ Matrix.Rotation(math.radians(yaw), 4, "Z") @ Matrix.Scale(height / span(o), 4)
                          @ Matrix.Translation(-mid_) @ o.matrix_world)
        return e

    def potted(self, x, y):
        pot = self.cloth("basket", "hessian_380", (0.36, 0.25, 0.14), size=0.12, normal=2.5, sheen=0.0)
        self.lathe([(0.0, 0.0), (0.15, 0.0), (0.185, 0.10), (0.19, 0.22), (0.17, 0.33), (0.163, 0.33), (0.18, 0.22), (0.16, 0.28), (0.0, 0.28)], pot, (x, y, 0.0), "pot", curve=6)
        self.plant("pachira_aquatica_01", -1, x, y, 0.27, 1.45, 35)

    def picture(self, at, n, w, h, z, seed=0, mount=0.08):
        """A framed abstract print on a wall whose face is at `at`, looking along n: two soft fields and a horizon in the room's colours."""
        def paint():
            m = self.G["principled"]("stage_print", (0.5, 0.45, 0.38), 0.7)
            g = self.lk._Graph(m)
            tc = g.N.new("ShaderNodeTexCoord")
            gz = g.xyz(tc.outputs["Generated"])[2]
            z_ = g.math("ADD", gz, g.math("MULTIPLY", g.math("SUBTRACT", g.noise((2.2, 2.2, 5.0), 5, seed), 0.5), 0.35))
            pal = (((0.20, 0.10, 0.055), (0.58, 0.50, 0.40), (0.30, 0.32, 0.29)), ((0.30, 0.32, 0.29), (0.60, 0.55, 0.46), (0.62, 0.45, 0.30)),
                   ((0.13, 0.14, 0.15), (0.45, 0.42, 0.37), (0.63, 0.59, 0.52)))[seed % 3]
            col = g.mix("RGBA", g.range(z_, 0.36, 0.42), (*pal[0], 1), (*pal[1], 1))
            col = g.mix("RGBA", g.range(z_, 0.66, 0.71), col, (*pal[2], 1))
            k = g.N.new("ShaderNodeVectorMath")
            k.operation = "SCALE"
            g.L.new(col, k.inputs[0])
            g.L.new(g.range(g.noise((420, 420, 420), 2, 3.0), 0.3, 0.7, 0.90, 1.05), k.inputs["Scale"])
            g.set(Base_Color=k.outputs[0])
            return m
        for nm, g, dx, mat in (("frame", 0.0, 0.024, self.M["oak"]), ("mount", 0.017, 0.026, self.plain("mount", (0.80, 0.78, 0.73), 0.9)),
                               ("print", mount, 0.0265, self.mat(f"print{seed % 3}", paint))):
            self.block(nm, at, n, 0.0, dx, -w / 2 + g, w / 2 - g, z - h / 2 + g, z + h / 2 - g, mat, bevel=0.002 if g == 0 else 0.0)

    # ------------------------------------------------------------ bathroom
    def toilet(self, wall, d, low=0.0):
        """One piece with a washlet, as Korean flats are fitted. `wall`: the plan point on the wall behind it, d: away from that wall."""
        c, cr = self.ceramic(), self.chrome()
        self.loft([(dee(0.02, b, hy, 0.03), z) for b, hy, z in ((0.50, 0.112, 0.0), (0.505, 0.115, 0.012), (0.52, 0.118, 0.14), (0.57, 0.138, 0.25), (0.655, 0.172, 0.335), (0.675, 0.182, 0.372), (0.672, 0.180, 0.385))],
                  c, wall, d, "toilet")
        self.loft([(ring(0.094 * q, 0.185 * q2, 7, cx=0.104), z) for q, q2, z in ((0.96, 0.94, 0.34), (1.0, 0.98, 0.42), (1.0, 1.0, 0.70), (0.98, 0.99, 0.708))], c, wall, d, "toilet_tank")
        self.loft([(ring(0.099 * q, 0.190 * q, 7, cx=0.104), z) for q, z in ((0.97, 0.710), (1.0, 0.714), (1.0, 0.735), (0.97, 0.742))], c, wall, d, "toilet_tank_lid")
        self.lathe([(0.0, 0.0), (0.024, 0.0), (0.024, 0.005), (0.022, 0.0065), (0.0, 0.0065)], cr, (*self.world(wall, d, 0.104, 0.0), 0.742), "toilet_flush", 40)
        seat = self.plain("seat", (0.78, 0.775, 0.755), 0.2, smudge=0.05, smudge_size=0.15)
        for x0, b, hy, z0, z1 in ((0.205, 0.680, 0.186, 0.389, 0.418), (0.225, 0.676, 0.183, 0.421, 0.440)):
            self.loft([(dee(x0 + g, b - g, hy - g, 0.03), z) for g, z in ((0.006, z0), (0.0, z0 + 0.005), (0.0, z1 - 0.006), (0.008, z1))], seat, wall, d, "toilet_seat")
        self.loft([(ring(0.06 * q, 0.034 * q, 5, cx=0.40, cy=0.212), z) for q, z in ((0.96, 0.395), (1.0, 0.399), (1.0, 0.424), (0.95, 0.430))], seat, wall, d, "washlet_panel")
        for k in range(3):
            self.block("washlet_key", wall, d, 0.365 + 0.028 * k, 0.384 + 0.028 * k, 0.202, 0.222, 0.430, 0.4315, cr, bevel=0.0004)
        # paper beside it, on the wall
        return [(self.world(wall, d, 0.35, s * 0.30), s) for s in (1, -1)]

    def tap(self, at, d, z, reach=0.14, high=0.20, mat=None):
        m = mat or self.chrome()
        self.lathe([(0.0, 0.0), (0.026, 0.0), (0.026, 0.005), (0.017, 0.008), (0.016, high), (0.0, high)], m, (*at, z), "tap", 40)
        self.pipe([(*self.world(at, d, 0.0, 0.0), z + high - 0.018), (*self.world(at, d, reach * 0.75, 0.0), z + high - 0.018), (*self.world(at, d, reach, 0.0), z + high - 0.02),
                   (*self.world(at, d, reach + 0.004, 0.0), z + high - 0.045)], 0.0095, m, "tap_spout", smooth=True)
        self.pipe([(*self.world(at, d, 0.0, 0.0), z + high + 0.002), (*self.world(at, d, 0.005, 0.075), z + high + 0.016)], 0.0045, m, "tap_lever")

    def vanity(self, f, d, low):
        """The plan's basin cabinet: floating drawers, a stone top, a bowl you can look into, a mirror cabinet that lights the wall."""
        horizontal = abs(d[0]) > 0.5
        D, Lg = (f["x1"] - f["x0"], f["y1"] - f["y0"]) if horizontal else (f["y1"] - f["y0"], f["x1"] - f["x0"])
        c = ((f["x0"] + f["x1"]) / 2, (f["y0"] + f["y1"]) / 2)
        oak, stone, cer = self.M["oak"], self.M.get("marble") or self.M["worktop"], self.ceramic()
        b = -D / 2
        self.block("vanity", c, d, b, D / 2 - 0.02, -Lg / 2, Lg / 2, 0.40, 0.83, oak, bevel=0.002)
        for z0, z1 in ((0.403, 0.606), (0.612, 0.818)):
            self.block("vanity_drawer", c, d, D / 2 - 0.02, D / 2, -Lg / 2 + 0.001, Lg / 2 - 0.001, z0, z1, oak, bevel=0.0015)
        self.block("vanity_top", c, d, b, D / 2 + 0.008, -Lg / 2 - 0.002, Lg / 2 + 0.002, 0.832, 0.852, stone, bevel=0.002)
        hx, hy = min(D / 2 - 0.055, 0.19), min(Lg / 2 - 0.12, 0.25)
        cx = D / 2 - hx - 0.03
        o = lambda q, n=4.5: ring(hx * q, hy * (1 - (1 - q) * hx / hy), n, 72, cx=cx)
        self.loft([(o(0.82), 0.852), (o(0.87), 0.858), (o(0.97), 0.91), (o(1.0), 0.955), (o(0.995), 0.962), (o(0.97), 0.964), (o(0.945), 0.960), (o(0.92), 0.93), (o(0.84), 0.885), (o(0.62), 0.868), (o(0.12, 2.5), 0.865)],
                  cer, c, d, "basin")
        self.lathe([(0.0, 0.0), (0.022, 0.0), (0.021, 0.003), (0.0, 0.004)], self.chrome(), (*self.world(c, d, cx, 0.0), 0.865), "basin_waste", 32)
        self.tap(self.world(c, d, b + max(0.045, (D - 2 * hx - 0.03) / 2), 0.0), d, 0.852, reach=max(0.10, cx - b - 0.05), high=0.255)
        # the mirror cabinet, its light behind it above and below
        z0, z1, w = 1.10, min(1.92, low - 0.28), min(Lg + 0.02, 1.4)
        self.block("mirror_cabinet", c, d, b, b + 0.115, -w / 2, w / 2, z0, z1, oak, bevel=0.001)
        n = 2 if w > 0.62 else 1
        for k in range(n):
            self.block("mirror_door", c, d, b + 0.116, b + 0.121, -w / 2 + w * k / n + 0.0012, -w / 2 + w * (k + 1) / n - 0.0012, z0 - 0.004, z1 + 0.004, self.M["mirror"], bevel=0.0012)
        for z, way in ((z0 - 0.002, 0.0), (z1 + 0.002, math.pi)):
            self.block("mirror_led", c, d, b + 0.03, b + 0.05, -w / 2 + 0.03, w / 2 - 0.03, z - 0.002, z + 0.002, self.led(), bevel=0.0)
            x, y = self.world(c, d, b + 0.06, 0.0)
            self.lamp("AREA", x, y, z + (0.012 if way else -0.012), 4, 0.05 if horizontal else w * 0.9, (1.0, 0.82, 0.62), w * 0.9 if horizontal else 0.05, rot=(way, 0, 0))

    def bathtub(self, f, d, taps):
        """d: the open side; taps: -1 or 1, the end (along the tub) the filler stands at."""
        horizontal = abs(d[0]) > 0.5
        D, Lg = (f["x1"] - f["x0"], f["y1"] - f["y0"]) if horizontal else (f["y1"] - f["y0"], f["x1"] - f["x0"])
        c, cer, cr = ((f["x0"] + f["x1"]) / 2, (f["y0"] + f["y1"]) / 2), self.ceramic(), self.chrome()
        hx, hy = D / 2, Lg / 2
        o = lambda gx, gy, n: ring(hx - gx, hy - gy, n, 96)
        self.loft([(o(0.012, 0.012, 60), 0.0), (o(0.004, 0.004, 60), 0.03), (o(0.0, 0.0, 60), 0.53), (o(0.002, 0.002, 60), 0.548), (o(0.008, 0.008, 50), 0.555), (o(0.052, 0.055, 12), 0.556), (o(0.062, 0.066, 9), 0.550),
                   (o(0.070, 0.080, 8), 0.50), (o(0.085, 0.13, 6), 0.25), (o(0.12, 0.20, 5), 0.16), (o(0.20, 0.32, 4), 0.135), (o(hx - 0.03, hy - 0.05, 2.5), 0.13)], cer, c, d, "tub")
        e = taps * (Lg / 2 - 0.20)
        self.lathe([(0.0, 0.0), (0.026, 0.0), (0.025, 0.004), (0.0, 0.005)], cr, (*self.world(c, d, 0.0, taps * (Lg / 2 - 0.40)), 0.134), "tub_waste", 32)
        # the filler on the rim at the wall side
        self.tap(self.world(c, d, -D / 2 + 0.05, e), d, 0.556, reach=0.15, high=0.16)
        # a board across it with a cloth, a candle and a cup; a towel over the front rim
        k = -taps * Lg * 0.10
        self.block("tub_board", c, d, -D / 2 + 0.01, D / 2 - 0.01, k - 0.09, k + 0.09, 0.557, 0.573, self.M["oak"], bevel=0.003)
        self.folded(self.world(c, d, -0.10, k), d, 0.573, 0.13, 0.19, 2, [self.towel()], 0.022)
        self.lathe([(0.0, 0.0), (0.03, 0.0), (0.032, 0.065), (0.029, 0.065), (0.028, 0.05), (0.0, 0.048)], self.plain("amber", (0.23, 0.10, 0.03), 0.15), (*self.world(c, d, 0.10, k), 0.573), "jar", 40)
        t = (-d[1], d[0])
        self.hung_towel(self.world(c, d, D / 2 - 0.012, -taps * (Lg / 2 - 0.34)), d, 0.34, 0.565, 0.36, self.towel((0.56, 0.50, 0.43), "towel2"), rod=0.018, back=0.35)

    def bottle(self, x, y, z, h, r, mat, pump=True):
        self.lathe([(0.0, 0.0), (r, 0.0), (r, h * 0.72), (r * 0.9, h * 0.78), (r * 0.36, h * 0.84), (r * 0.36, h), (0.0, h)], mat, (x, y, z), "bottle", 40)
        if pump:
            b = self.black()
            self.lathe([(0.0, 0.0), (r * 0.42, 0.0), (r * 0.42, 0.014), (0.004, 0.016), (0.004, 0.036), (0.0, 0.036)], b, (x, y, z + h), "bottle_pump", 24)
            self.pipe([(x, y, z + h + 0.036), (x + 0.022, y + 0.018, z + h + 0.033)], 0.0045, b, "bottle_spout")

    def toiletries(self, at, along, z):
        for k, (h, r, rgb) in enumerate(((0.17, 0.030, (0.23, 0.10, 0.03)), (0.17, 0.030, (0.62, 0.58, 0.50)), (0.12, 0.026, (0.09, 0.10, 0.09)))):
            self.bottle(at[0] + along[0] * (k - 1) * 0.085, at[1] + along[1] * (k - 1) * 0.085, z, h, r, self.plain(f"bottle{k}", rgb, 0.22, smudge=0.08, smudge_size=0.06))

    def shower_shelf(self, at, n):
        """A glass-thin metal shelf on the wall with three bottles."""
        t = (-n[1], n[0])
        self.block("shower_shelf", at, n, 0.0, 0.11, -0.17, 0.17, 1.06, 1.066, self.chrome(), bevel=0.001)
        self.toiletries((at[0] + n[0] * 0.055, at[1] + n[1] * 0.055), t, 1.066)

    def shower_column(self, at, n, top):
        cr = self.chrome()
        self.block("shower_mixer", at, n, 0.02, 0.065, -0.14, 0.14, 0.99, 1.035, cr, bevel=0.012, seg=4)
        p = lambda lx, z: (*self.world(at, n, lx, 0.0), z)
        self.pipe([p(0.045, 1.03), p(0.045, top - 0.10), p(0.055, top - 0.02), p(0.09, top), p(0.36, top)], 0.0105, cr, "shower_pipe")
        self.lathe([(0.0, 0.012), (0.03, 0.012), (0.125, 0.006), (0.127, 0.0), (0.0, 0.0)], cr, p(0.36, top - 0.03), "shower_rose", 72)
        self.lathe([(0.0, 0.0), (0.013, 0.0), (0.013, 0.17), (0.0, 0.17)], cr, (*self.world(at, n, 0.085, 0.05), 1.38), "hand_shower", 24)
        self.lathe([(0.0, 0.0), (0.048, 0.0), (0.05, 0.012), (0.02, 0.026), (0.0, 0.027)], cr, (*self.world(at, n, 0.085, 0.05), 1.56), "hand_rose", 40, d=n)
        self.pipe([(*self.world(at, n, 0.045, 0.02), 0.99), (*self.world(at, n, 0.09, 0.10), 0.72), (*self.world(at, n, 0.10, 0.12), 0.80), (*self.world(at, n, 0.085, 0.05), 1.38)], 0.0062, cr, "shower_hose", smooth=True)

    def towel_rail(self, at, n, w=0.55, z=1.25, two=True):
        cr, t = self.chrome(), (-n[1], n[0])
        p = lambda s, o: (at[0] + t[0] * s + n[0] * o, at[1] + t[1] * s + n[1] * o)
        self.pipe([(*p(-w / 2, 0.065), z), (*p(w / 2, 0.065), z)], 0.0085, cr, "towel_bar")
        for s in (-1, 1):
            self.pipe([(*p(s * (w / 2 - 0.02), 0.0), z), (*p(s * (w / 2 - 0.02), 0.065), z)], 0.0085, cr, "towel_post")
        self.hung_towel(p(-w * 0.20 if two else 0.0, 0.065), n, w * 0.42, z + 0.002, 0.48, self.towel())
        if two:
            self.hung_towel(p(w * 0.24, 0.065), n, w * 0.34, z + 0.002, 0.34, self.towel((0.56, 0.50, 0.43), "towel2"))

    # ------------------------------------------------------------ kitchen
    def fridge(self, at, d, wide, z=0.0, rgb=(0.63, 0.615, 0.575), upper=None):
        """A kitchen-fit refrigerator: 1853 mm tall, the case 610 mm deep, doors 63 mm in front of it (Samsung's and LG's sheets
        agree to a few millimetres), 912 mm wide with four doors or 595 mm with two. at = the middle of its back, d = the way it looks.
        Each door is a glass panel in a thin metal edge; they are opened by the dark grip between the upper and the lower doors."""
        case, dark = self.plain("fridge_case", (0.16, 0.16, 0.165), 0.42, 0.7, smudge=0.06, smudge_size=0.2), self.plain("fridge_dark", (0.018, 0.018, 0.02), 0.5, smudge=0.06)
        edge = self.plain("fridge_edge", (0.50, 0.49, 0.47), 0.30, 0.9, smudge=0.05, smudge_size=0.15)

        def panel(name, c):
            def make():
                m = self.G["principled"]("stage_" + name, c, 0.22)
                b = m.node_tree.nodes["Principled BSDF"]
                self.G["inp"](b, "Coat Weight", 0.6)
                self.G["inp"](b, "Coat Roughness", 0.05)
                return self.lk.wear(m, smudge=0.04, smudge_size=0.35, wave=0.0002, wave_size=0.5)
            return self.mat(name, make)
        low_m, up_m = panel("fridge_glass", rgb), panel("fridge_glass_up", upper or rgb)
        B = lambda name, lx0, lx1, ly0, ly1, z0, z1, m, **kw: self.block(name, at, d, lx0, lx1, ly0, ly1, z + z0, z + z1, m, **kw)
        w, D0, D1 = wide / 2, 0.612, 0.675
        B("fridge_case", 0.03, 0.604, -w + 0.002, w - 0.002, 0.045, 1.835, case, bevel=0.004)
        B("fridge_gasket", 0.604, D0, -w + 0.016, w - 0.016, 0.075, 1.825, dark, bevel=0.0)
        B("fridge_foot", 0.06, 0.585, -w + 0.02, w - 0.02, 0.0, 0.045, dark, bevel=0.0)
        for k in range(9):  # the grille the air is drawn in by
            B("fridge_grille", 0.585, 0.592, -w + 0.03, w - 0.03, 0.006 + 0.0042 * k, 0.008 + 0.0042 * k, case, bevel=0.0)
        n = 2 if wide > 0.75 else 1
        split, grip = 0.735, 0.030
        for i in range(n):
            y0, y1 = -w + wide * i / n + (0.0 if i == 0 else 0.002), -w + wide * (i + 1) / n - (0.0 if i == n - 1 else 0.002)
            for z0, z1, m in ((0.052, split, low_m), (split + grip, 1.846, up_m)):
                B("fridge_door", D0, D1 - 0.004, y0, y1, z0, z1, edge, bevel=0.0025, seg=3)
                B("fridge_panel", D1 - 0.0042, D1, y0 + 0.0022, y1 - 0.0022, z0 + 0.0022, z1 - 0.0022, m, bevel=0.0012, seg=3)
        B("fridge_grip", D0 - 0.004, D0 + 0.014, -w + 0.004, w - 0.004, split - 0.004, split + grip + 0.004, dark, bevel=0.0)
        for z0 in (split - 0.001, split + grip - 0.003):  # the lips fingers go behind
            B("fridge_lip", D1 - 0.020, D1 - 0.004, -w + 0.004, w - 0.004, z0, z0 + 0.004, dark, bevel=0.001)
        for s in (-1, 1) if n == 2 else (-1,):
            B("fridge_hinge", 0.54, 0.655, s * (w - 0.045) - 0.028, s * (w - 0.045) + 0.028, 1.836, 1.853, dark, bevel=0.005, seg=3)

    def fridge_unit(self, q, d, low, mat, wide=None, first=1, doors_mat=None):
        """The joinery a kitchen-fit fridge stands in: cheeks, a cupboard over it, full-height doors beside it where the plan's
        rectangle q is longer than the fridge. `first`: which end of the rectangle (along the side axis) the fridge is nearest to."""
        c = ((q[0] + q[1]) / 2, (q[2] + q[3]) / 2)
        D, Lg = (q[1] - q[0], q[3] - q[2]) if d[0] else (q[3] - q[2], q[1] - q[0])
        wide = wide or (0.912 if Lg > 0.95 else 0.595)
        t, gap = 0.018, 0.012 if Lg > wide + 0.06 else max(0.003, (Lg - wide) / 2 - 0.018)
        slot = wide + 2 * gap + 2 * t
        B = lambda name, lx0, lx1, ly0, ly1, z0, z1, m, **kw: self.block(name, c, d, lx0, lx1, ly0, ly1, z0, z1, m, **kw)
        rest = Lg - slot
        a = Lg / 2 - slot if first > 0 else -Lg / 2
        if 0.55 > rest > 0.0:
            a = -Lg / 2 + rest / 2
        top, dark = low - 0.004, self.plain("fridge_dark", (0.018, 0.018, 0.02), 0.5, smudge=0.06)
        for y in (a, a + slot - t):
            B("fridge_cheek", -D / 2, D / 2, y, y + t, 0.0, top, mat, bevel=0.001)
        B("fridge_back", -D / 2, -D / 2 + 0.006, a + t, a + slot - t, 0.0, 1.9, dark, bevel=0.0)
        B("fridge_bridge", -D / 2 + 0.006, D / 2 - 0.021, a + t, a + slot - t, 1.90, top, mat, bevel=0.0)
        n = 2 if wide > 0.75 else 1
        for i in range(n):
            y0, y1 = a + t + (slot - 2 * t) * i / n, a + t + (slot - 2 * t) * (i + 1) / n
            B("fridge_over", D / 2 - 0.0205, D / 2 - 0.001, y0 + 0.0015, y1 - 0.0015, 1.8965, top - 0.002, mat, bevel=0.0015)
        self.fridge(self.world(c, d, -D / 2 + 0.006, a + slot / 2), d, wide)
        for y0, y1 in ((-Lg / 2, a), (a + slot, Lg / 2)):
            if y1 - y0 > 0.25:
                self.doors(c, d, D, y0, y1, 0.0, top, mat)
            elif y1 - y0 > 0.004:
                B("fridge_filler", -D / 2, D / 2 - 0.02, y0, y1, 0.0, top, mat, bevel=0.001)

    def doors(self, c, d, D, y0, y1, z0, top, mat, each=0.46):
        """A run of full-height doors on a recessed plinth, with the shadow of their gaps and a slim grip cut into every other edge."""
        dark, metal = self.plain("gap", (0.02, 0.02, 0.02), 0.8), self.bronze()
        B = lambda name, lx0, lx1, ly0, ly1, za, zb, m, **kw: self.block(name, c, d, lx0, lx1, ly0, ly1, za, zb, m, **kw)
        B("unit_plinth", -D / 2, D / 2 - 0.055, y0 + 0.001, y1 - 0.001, z0, z0 + 0.07, mat, bevel=0.0)
        B("unit_case", -D / 2, D / 2 - 0.024, y0, y1, z0 + 0.07, top, mat, bevel=0.0)
        B("unit_gap", D / 2 - 0.024, D / 2 - 0.0225, y0 + 0.002, y1 - 0.002, z0 + 0.075, top - 0.004, dark, bevel=0.0)
        n = max(1, round((y1 - y0) / each))
        for i in range(n):
            a, b = y0 + (y1 - y0) * i / n + 0.0015, y0 + (y1 - y0) * (i + 1) / n - 0.0015
            B("unit_door", D / 2 - 0.0215, D / 2, a, b, z0 + 0.072, top - 0.003, mat, bevel=0.0015, seg=3)
            y = b - 0.011 if i % 2 == 0 else a + 0.011  # a slim edge pull, in pairs
            B("unit_pull", D / 2 - 0.002, D / 2 + 0.016, y - 0.0075, y + 0.0075, 0.92, 1.20, metal, bevel=0.003, seg=3)

    def sink(self, cx, cy, hx, hy, top, cut):
        """An undermounted steel bowl with round corners, its waste and the cold drops of a tap used a while ago. `cut`: what it is let into."""
        steel = self.plain("steel_brushed", (0.60, 0.60, 0.60), 0.28, 1.0, smudge=0.10, smudge_size=0.12)
        out = lambda q, n=12: ring(hx * q, hy * q, n, 72)
        cutter = self.loft([(out(1.0), top - 0.30), (out(1.0), top + 0.05)], steel, (cx, cy), (1, 0), "sink_cutter")
        self.G["PARTS"][:] = [p for p in self.G["PARTS"] if p[0] is not cutter]
        cutter.hide_render = cutter.hide_viewport = True
        for o in cut:
            m = o.modifiers.new("sink", "BOOLEAN")
            m.object, m.operation, m.solver = cutter, "DIFFERENCE", "EXACT"
        g = 1.018
        self.loft([(out(g), top - 0.042), (out(g), top - 0.044), (out(0.995), top - 0.05), (out(0.985, 10), top - 0.19), (out(0.955, 9), top - 0.212), (out(0.80, 7), top - 0.221), (out(0.18, 3), top - 0.226)],
                  steel, (cx, cy), (1, 0), "sink_bowl", caps=(False, True))
        self.lathe([(0.0, 0.0), (0.042, 0.0), (0.045, 0.002), (0.055, 0.003), (0.056, 0.0)], self.chrome(), (cx, cy, top - 0.2255), "sink_waste", 48)
        self.lathe([(0.0, 0.003), (0.030, 0.003), (0.031, 0.0)], self.black(), (cx, cy, top - 0.2245), "sink_basket", 32)

    # ------------------------------------------------------------ laundry, closet, entrance
    def washer(self, at, d, z=0.0, dryer=False, rgb=(0.72, 0.715, 0.70)):
        """A drum machine 0.60 x 0.60 x 0.85: at = its middle, d = the way its door looks."""
        w, g, b, cr = self.plain("appliance", rgb, 0.28, smudge=0.05, smudge_size=0.2), self.plain("gloss", (0.012, 0.012, 0.014), 0.09), self.black(), self.chrome()
        self.block("washer", at, d, -0.29, 0.285, -0.2985, 0.2985, z + 0.012, z + 0.848, w, bevel=0.012, seg=4)
        self.block("washer_panel", at, d, 0.284, 0.289, -0.290, 0.290, z + 0.735, z + 0.838, g, bevel=0.0015)
        f = lambda ly, zz, lx=0.289: (*self.world(at, d, lx, ly), z + zz)
        self.lathe([(0.0, 0.026), (0.026, 0.026), (0.031, 0.020), (0.032, 0.0)], cr, f(0.0, 0.787), "washer_dial", 48, d=d)
        lit = self.mat("display", lambda: self.G["principled"]("stage_display", (0.1, 0.1, 0.1), 0.4, emission=(0.75, 0.88, 1.0), estr=1.5))
        for ly, wd in ((-0.17, 0.05), (-0.11, 0.02), (0.11, 0.02), (0.16, 0.02)):
            self.block("washer_display", at, d, 0.2885, 0.2896, ly - wd / 2, ly + wd / 2, z + 0.785, z + 0.791, lit, bevel=0.0)
        if not dryer:
            self.block("washer_drawer", at, d, 0.2845, 0.2862, -0.285, -0.10, z + 0.63, z + 0.728, w, bevel=0.001)
        cz = 0.40
        self.lathe([(0.150, 0.006), (0.158, 0.026), (0.185, 0.034), (0.212, 0.026), (0.218, 0.0)], b if dryer else cr, f(0.0, cz, 0.285), "washer_ring", 96, d=d, curve=5)
        self.lathe([(0.0, 0.045), (0.08, 0.040), (0.13, 0.026), (0.155, 0.008)], g, f(0.0, cz, 0.285), "washer_glass", 96, d=d, curve=6)
        self.block("washer_grip", at, d, 0.31, 0.325, 0.172, 0.192, z + cz - 0.05, z + cz + 0.05, b, bevel=0.006, seg=3)

    def basket(self, at, z, r=0.17, h=0.24, linen=True):
        m = self.cloth("basket", "hessian_380", (0.36, 0.25, 0.14), size=0.12, normal=2.5, sheen=0.0)
        self.lathe([(0.0, 0.0), (r * 0.86, 0.0), (r * 0.95, h * 0.3), (r, h), (r - 0.008, h), (r * 0.88, h * 0.3), (0.0, 0.02)], m, (*at, z), "basket", 72)
        if linen:
            self.loft([(ring(r * 0.9 * q, r * 0.9 * q, 2.4 + 0.5 * math.sin(k * 3), 48, cx=0.01 * math.sin(k), cy=0.008 * math.cos(2 * k)), z + zz) for k, (q, zz) in
                       enumerate(((0.95, h * 0.6), (1.0, h * 0.9), (0.93, h * 1.08), (0.7, h * 1.2), (0.3, h * 1.24)))], self.towel(), at, (1, 0), "basket_linen")

    def garment(self, at, d, z, kind, mat):
        """Something on a hanger, seen from its side: at = on the rail, d = the way the closet opens (the shoulders lie along it)."""
        wide, drop, thick = {"shirt": (0.44, 0.74, 0.030), "knit": (0.46, 0.66, 0.042), "coat": (0.48, 1.08, 0.055), "trousers": (0.30, 0.66, 0.026)}[kind]
        s0 = (at[0] * 31 + at[1] * 17) % 6.28
        t = (-d[1], d[0])

        def f(side):
            def g(u, v):
                a = 2 * u - 1
                top = z - 0.055 - (0.075 * abs(a) ** 1.4 if kind != "trousers" else 0.01)
                zz = top - (drop - 0.055) * v - 0.012 * math.sin(a * 5 + s0) * v
                full = (1 - abs(a) ** 4) ** 0.5 * thick / 2 * (0.75 + 0.5 * v)
                fold = 0.006 * v * math.sin(a * 11 + s0 + side) + 0.004 * v * math.sin(a * 23 + 2 * s0)
                o = side * full + fold
                lx = a * wide / 2 * (0.97 + 0.05 * v)
                return at[0] + d[0] * lx + t[0] * o, at[1] + d[1] * lx + t[1] * o, zz
            return g
        for s in (-1, 1):
            self.sheet(f(s), 28, 16, mat, "garment")
        wood, hook = self.M["oak"], self.chrome()
        arc = [(at[0] + d[0] * x, at[1] + d[1] * x, z - 0.045 - 0.35 * abs(x) ** 1.35 * 0.8) for x in (-0.19, -0.12, -0.05, 0.0, 0.05, 0.12, 0.19)]
        self.pipe(arc, 0.0065, wood, "hanger", smooth=True)
        self.pipe([(at[0], at[1], z - 0.045), (at[0], at[1], z - 0.005), (at[0] + d[0] * 0.016, at[1] + d[1] * 0.016, z + 0.012), (at[0] - d[0] * 0.002, at[1] - d[1] * 0.002, z + 0.02)], 0.0016, hook, "hanger_hook", smooth=True)

    WARDROBE = (("shirt", (0.74, 0.73, 0.70)), ("shirt", (0.52, 0.57, 0.63)), ("knit", (0.56, 0.48, 0.38)), ("coat", (0.36, 0.27, 0.18)), ("shirt", (0.70, 0.68, 0.62)), ("knit", (0.12, 0.13, 0.15)),
                ("trousers", (0.10, 0.11, 0.13)), ("coat", (0.055, 0.058, 0.065)), ("shirt", (0.75, 0.74, 0.72)), ("knit", (0.40, 0.40, 0.38)), ("trousers", (0.44, 0.38, 0.30)), ("shirt", (0.28, 0.33, 0.30)))

    def closet(self, f, d, low, seed=0):
        """An open wardrobe in the plan's rectangle: side panels, rails with clothes, shelves with knits and boxes, drawers, lit from its edge."""
        horizontal = abs(d[0]) > 0.5
        D, Lg = (f["x1"] - f["x0"], f["y1"] - f["y0"]) if horizontal else (f["y1"] - f["y0"], f["x1"] - f["x0"])
        c, wood, led = ((f["x0"] + f["x1"]) / 2, (f["y0"] + f["y1"]) / 2), self.M["oak"], self.led()
        top, rnd = min(2.28, low - 0.06), random.Random(seed)
        n = max(1, round(Lg / 0.85))
        fabrics = [self.cloth(f"wear{k}", "cotton_jersey" if a != "knit" else "poly_wool_herringbone", rgb, normal=0.9, sheen=0.4) for k, (a, rgb) in enumerate(self.WARDROBE)]
        case = self.cloth("case", "hessian_380", (0.55, 0.51, 0.44), normal=0.8, sheen=0.0)
        self.block("closet_back", c, d, -D / 2, -D / 2 + 0.01, -Lg / 2, Lg / 2, 0.0, top, wood, bevel=0.0)
        for k in range(n + 1):
            y = min(max(-Lg / 2 + Lg * k / n, -Lg / 2 + 0.009), Lg / 2 - 0.009)
            self.block("closet_side", c, d, -D / 2 + 0.01, D / 2, y - 0.009, y + 0.009, 0.0, top, wood, bevel=0.0008)
        board = lambda a, b, z, dp=D / 2 - 0.004: self.block("closet_shelf", c, d, -D / 2 + 0.01, dp, a, b, z, z + 0.018, wood, bevel=0.0008)
        for k in range(n):
            a, b = -Lg / 2 + Lg * k / n + 0.009, -Lg / 2 + Lg * (k + 1) / n - 0.009
            m = (a + b) / 2
            board(a, b, 0.06), board(a, b, top - 0.018), board(a, b, top - 0.33)
            self.block("closet_kick", c, d, -D / 2 + 0.01, D / 2 - 0.04, a, b, 0.0, 0.06, wood, bevel=0.0)
            for z in (top - 0.334,):
                self.block("closet_led", c, d, D / 2 - 0.03, D / 2 - 0.02, a + 0.01, b - 0.01, z - 0.003, z, led, bevel=0.0)
                x, y = self.world(c, d, D / 2 - 0.05, m)
                self.lamp("AREA", x, y, z - 0.01, 4, 0.03 if horizontal else (b - a) * 0.9, WARM, (b - a) * 0.9 if horizontal else 0.03)
            ld = self.lamp("AREA", *self.world(c, d, D / 2 - 0.02, a + 0.02), top * 0.45, 5, 0.02, WARM, top * 0.8)  # a strip up the cheek, shining in
            into = self.world((0, 0), d, -0.75, 0.66)
            ld.rotation_euler = Vector((into[0], -into[1], 0)).to_track_quat("-Z", "Y").to_euler()
            self.block("closet_led", c, d, D / 2 - 0.016, D / 2 - 0.008, a, a + 0.003, 0.08, top - 0.34, led, bevel=0.0)
            w = (b - a) * 0.40
            for s in (-1, 1):
                self.block("closet_case", c, d, -D / 2 + 0.05, D / 2 - 0.06, m + s * (b - a) * 0.235 - w / 2, m + s * (b - a) * 0.235 + w / 2, top - 0.312, top - 0.312 + 0.20, case, bevel=0.012, seg=4)
            rail = top - 0.40
            if (k + seed) % 3 == 1:  # shelves with folded knits
                zs = [0.078 + 0.36 * q for q in range(1, 1 + int((rail - 0.2) / 0.36))]
                for q, z in enumerate(zs):
                    board(a, b, z)
                    for s in (-1, 1):
                        if rnd.random() < 0.9:
                            pick = rnd.sample(range(len(fabrics)), 4)
                            self.folded(self.world(c, d, 0.02, m + s * (b - a) * 0.24), d, z + 0.018, min(0.30, (b - a) * 0.40), D * 0.62, rnd.randint(3, 5), [fabrics[i] for i in pick], 0.042)
                self.block("closet_case", c, d, -D / 2 + 0.05, D / 2 - 0.05, a + 0.03, b - 0.03, 0.08, 0.30, case, bevel=0.012, seg=4)
            else:
                self.pipe([(*self.world(c, d, 0.0, a), rail), (*self.world(c, d, 0.0, b), rail)], 0.011, self.bronze(), "closet_rail")
                q = a + 0.07
                while q < b - 0.06:
                    i = rnd.randrange(len(self.WARDROBE))
                    self.garment(self.world(c, d, 0.0, q), d, rail, self.WARDROBE[i][0], fabrics[i])
                    q += rnd.uniform(0.055, 0.085)
                for z0, z1 in ((0.08, 0.27), (0.275, 0.465)):
                    self.block("closet_drawer", c, d, D / 2 - 0.03, D / 2 - 0.012, a + 0.002, b - 0.002, z0, z1, wood, bevel=0.0015)
                board(a, b, 0.47)

    def door_lock(self, at, d, w, top):
        """What the inside of a Korean entrance door has: a steel frame, a digital lock with its lever, a chain guard, a closer, a viewer."""
        b, cr, frame = self.black(), self.chrome(), self.plain("door_frame", (0.12, 0.118, 0.115), 0.4, 0.5)
        B = lambda name, lx0, lx1, ly0, ly1, z0, z1, m, **kw: self.block(name, at, d, lx0, lx1, ly0, ly1, z0, z1, m, **kw)
        for y0, y1, z0, z1 in ((-w / 2 - 0.005, -w / 2 + 0.045, 0.0, top + 0.01), (w / 2 - 0.045, w / 2 + 0.005, 0.0, top + 0.01), (-w / 2 + 0.045, w / 2 - 0.045, top - 0.035, top + 0.01)):
            B("door_frame", -0.01, 0.022, y0, y1, z0, z1, frame, bevel=0.002)
        y = w / 2 - 0.12
        B("lock", 0.0, 0.032, y - 0.036, y + 0.036, 0.96, 1.24, b, bevel=0.008, seg=4)
        B("lock_rim", 0.032, 0.0325, y - 0.030, y + 0.030, 1.10, 1.23, cr, bevel=0.0)
        B("lock_face", 0.0325, 0.033, y - 0.029, y + 0.029, 1.101, 1.229, b, bevel=0.0)
        self.pipe([(*self.world(at, d, 0.03, y), 1.02), (*self.world(at, d, 0.062, y), 1.02), (*self.world(at, d, 0.064, y - 0.125), 1.02)], 0.0085, cr, "lock_lever")
        B("door_closer", 0.0, 0.05, -w / 2 + 0.10, -w / 2 + 0.33, top - 0.13, top - 0.07, cr, bevel=0.006, seg=3)
        self.pipe([(*self.world(at, d, 0.055, -w / 2 + 0.22), top - 0.075), (*self.world(at, d, 0.20, -w / 2 + 0.36), top - 0.07), (*self.world(at, d, 0.03, -w / 2 + 0.52), top - 0.045)], 0.007, cr, "door_closer_arm")
        self.lathe([(0.0, 0.006), (0.006, 0.006), (0.013, 0.004), (0.014, 0.0)], cr, (*self.world(at, d, 0.0, 0.0), 1.52), "door_viewer", 32, d=d)

    def slippers(self, at, d, mat=None):
        m, sole = mat or self.cloth("slipper", "poly_wool_herringbone", (0.40, 0.375, 0.34), sheen=0.6), self.plain("sole", (0.10, 0.08, 0.06), 0.8)
        for s in (-1, 1):
            c = self.world(at, d, 0.015 * s, 0.065 * s)
            out = [(x, y + 0.006 * s * math.sin(x * 14)) for x, y in ring(0.133, 0.047, 2.6, 56)]
            self.loft([([(x * q, y * q) for x, y in out], z) for q, z in ((0.96, 0.0), (1.0, 0.004), (1.0, 0.012))], sole, c, d, "slipper_sole")
            self.loft([([(x * q, y * q) for x, y in out], z) for q, z in ((1.0, 0.012), (1.01, 0.018), (0.97, 0.024), (0.6, 0.021))], m, c, d, "slipper_bed")

            def upper(u, v):  # from the toe back over the instep, open behind it
                a = math.pi * u
                x = 0.125 - 0.125 * v
                w, h = 0.049 * (1 - (max(0.0, x - 0.03) / 0.105) ** 2.6) ** 0.5 if x < 0.135 else 0.0, 0.026 + 0.040 * v ** 0.8
                return (*self.world(c, d, x, math.cos(a) * w), 0.014 + math.sin(a) ** 0.8 * h)
            self.sheet(upper, 24, 14, m, "slipper_upper", thick=0.004)

    def umbrella_stand(self, at):
        b = self.black()
        self.lathe([(0.0, 0.0), (0.095, 0.0), (0.095, 0.48), (0.091, 0.48), (0.091, 0.01), (0.0, 0.01)], b, (*at, 0.0), "umbrella_stand", 64)
        for k, (dx, dy, rgb) in enumerate(((0.03, 0.02, (0.03, 0.035, 0.05)), (-0.035, -0.015, (0.30, 0.27, 0.22)))):
            x, y = at[0] + dx, at[1] + dy
            self.lathe([(0.004, 0.02), (0.016, 0.10), (0.030, 0.45), (0.026, 0.62), (0.008, 0.66), (0.008, 0.70)], self.cloth(f"umbrella{k}", "cotton_jersey", rgb, sheen=0.1, rough=0.6), (x, y, 0.0), "umbrella", 20)
            self.pipe([(x, y, 0.68), (x, y, 0.82), (x + 0.012, y, 0.855), (x + 0.04, y, 0.86), (x + 0.052, y, 0.83), (x + 0.052, y, 0.81)], 0.0085, self.M["oak"], "umbrella_handle", smooth=True)
