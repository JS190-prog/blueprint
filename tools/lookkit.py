"""What a real camera and real air add to a Cycles frame: a ceiling on stray bright samples, a lens that focuses, and haze.

    blender -b --factory-startup -P tools/lookkit.py -- --selftest      # three tiny CPU renders, no GPU

From a scene script (put this folder on Blender's path, `import lookkit`); every call does nothing without its option:

    lookkit.clamp(scene, OPTS)                    # --clamp 4      indirect light per sample capped at 4 (Blender's default is 10)
    lookkit.focus(cam, target, OPTS)              # --fstop 2.8    a still: focus on the point the camera looks at
    lookkit.autofocus(scene, cam, OPTS)           # --fstop 2.8    a film: follow what is in the middle of the frame
    lookkit.haze(scene, OPTS, coll)               # --haze 8000    air you can see 8 km through, around everything built
    lookkit.bloom(scene, OPTS)                    # --bloom 0.3    the glow of a lens round a window or a lamp
    lookkit.wear(material, smudge=0.1)            # (no option)    roughness, surface and colour that wander like a used one
    lookkit.weather(material, soak=0.5)           # (no option)    outdoors for years: dirt in corners, rain streaks, rising damp, moss
    lookkit.wet(ground, water=0.35, ripple=0.5)   # (no option)    a rained-on floor: damp, soaked rims and puddles that mirror
    lookkit.rain(scene, lo, hi, seconds)          # (no option)    falling streaks in a box

- clamp: a few paths that find the sun through glass return thousands of times the light of their neighbours and the
  denoiser smears each into a blotch. A cap removes them and takes a little light out of rooms lit by bounced sun, so
  compare the two stills before keeping a low value (`frameqc.py` counts what is left).
- focus: at the wide lenses and the distances of a house, an honest f-stop blurs little: 19 mm at f/2 focused at 3.5 m
  is sharp from 2.2 m to 8 m. It shows on what is near the lens and on long lenses; f/1 on a wide exterior makes a toy.
- autofocus: the distance to the first thing that is not glass in the middle of the frame, sampled every few frames,
  then smoothed over a second like a focus puller, so a part flying through the middle does not pull focus.
- haze: one slab of air seen by camera rays only, through which things fade to the colour of the sky at the horizon
  (thing * exp(-k d) + horizon * (1 - exp(-k d)), Koschmieder's law). The horizon colour is read from the scene's own
  world; nothing is scattered or lit, so the lighting does not change and no noise is added. Air that scatters the
  scene's lamps instead goes murky grey wherever the sky is dim, since one bounce is all it gets. `--haze` is the
  visibility in metres, the distance at which a black object keeps 2 % of its contrast: 20000 a clear day, 8000 light
  haze, 3000 a hazy morning (`--haze_colour r,g,b` in scene-linear instead of the measured horizon). Over a house it does
  nothing visible; it is for a block of towers, a hillside, a sea horizon. Not for a transparent film
  (`film_transparent`), nor for a shot that starts kilometres up on a telephoto (the park film's plan frame): that
  looks down through the whole layer.
"""
import contextlib
import math
import os
import sys

import bpy
from mathutils import Vector

RAY_VISIBILITY = ("visible_diffuse", "visible_glossy", "visible_transmission", "visible_volume_scatter", "visible_shadow")


@contextlib.contextmanager
def no_render(say=False):
    """Run a builder script for its scene alone: what it renders of its own scene is skipped. A helper scene it measures
    with (`horizon`) still renders."""
    real = bpy.ops.render

    class NoRender:  # bpy.ops hands out a new submodule on each access: replace the attribute on bpy.ops itself
        def __getattr__(self, name):
            return getattr(real, name)

        def render(self, *args, **kw):
            if kw.get("scene", bpy.context.scene.name) != bpy.context.scene.name:
                return real.render(*args, **kw)
            if say:
                print("skipped a render the script started", flush=True)
            return {"FINISHED"}

    bpy.ops.render = NoRender()
    try:
        yield
    finally:
        bpy.ops.render = real


def clamp(scene, opts):
    if "clamp" in opts:
        scene.cycles.sample_clamp_indirect = float(opts["clamp"])
    return scene.cycles.sample_clamp_indirect


def focus(cam, target, opts):
    """Focus a still camera on `target` (a point, or a distance in metres) at --fstop."""
    if "fstop" not in opts:
        return None
    here = cam.location if cam.parent is None else cam.matrix_world.translation  # a camera just placed has no matrix yet
    d = float(target) if isinstance(target, (int, float)) else (Vector(target) - here).length
    cam.data.dof.use_dof = True
    cam.data.dof.focus_distance = max(0.1, float(opts.get("focus", d)))
    cam.data.dof.aperture_fstop = float(opts["fstop"])
    return cam.data.dof.focus_distance


def centre_distance(scene, cam, default=6.0, far=400.0):
    """Metres from the camera to the first surface in the middle of the frame that is not glass."""
    dg = bpy.context.evaluated_depsgraph_get()
    mw = cam.matrix_world
    org, d = mw.translation.copy(), (mw.to_3x3() @ Vector((0, 0, -1))).normalized()
    p = org.copy()
    for _ in range(8):
        hit, loc, _n, _i, ob, _m = scene.ray_cast(dg, p, d, distance=far)
        if not hit:
            return default
        if "glass" not in ob.name.lower():
            return max(0.3, (loc - org).length)
        p = loc + d * 0.002
    return default


def smooth(values, radius):
    """Median, then mean, over `radius` neighbours each side: a jump shorter than the window never shows."""
    n = len(values)
    med = [sorted(values[max(0, i - radius):i + radius + 1])[len(values[max(0, i - radius):i + radius + 1]) // 2] for i in range(n)]
    return [sum(med[max(0, i - radius):i + radius + 1]) / len(med[max(0, i - radius):i + radius + 1]) for i in range(n)]


def autofocus(scene, cam, opts, every=6, seconds=1.0):
    """Keyframe the focus distance over the scene's frame range at --fstop. Call after everything is animated."""
    if "fstop" not in opts:
        return None
    frames = list(range(scene.frame_start, scene.frame_end + 1, every))
    if frames[-1] != scene.frame_end:
        frames.append(scene.frame_end)
    raw = []
    for f in frames:
        scene.frame_set(f)
        raw.append(centre_distance(scene, cam))
    fps = scene.render.fps / scene.render.fps_base
    dist = smooth(raw, max(1, round(seconds * fps / every / 2)))
    cd = cam.data
    cd.dof.use_dof = True
    cd.dof.aperture_fstop = float(opts["fstop"])
    for f, d in zip(frames, dist):
        cd.dof.focus_distance = d
        cd.keyframe_insert("dof.focus_distance", frame=f)
    scene.frame_set(scene.frame_start)
    print(f"autofocus: f/{float(opts['fstop']):g}, {len(frames)} samples, focus {min(dist):.1f}-{max(dist):.1f} m", flush=True)
    return dict(zip(frames, dist))


def horizon(scene):
    """Scene-linear colour of the world just above the horizon, all the way round (the median, so not the sun): what
    distance fades to. Read from a 72x36 panorama of the world alone, rendered on the CPU in a scene of its own."""
    import tempfile

    s = bpy.data.scenes.new("lookkit_horizon")
    cd = bpy.data.cameras.new("lookkit_horizon")
    cam = bpy.data.objects.new("lookkit_horizon", cd)
    path = os.path.join(tempfile.mkdtemp(prefix="lookkit-horizon-"), "sky.exr")
    try:
        s.collection.objects.link(cam)
        s.camera, s.world = cam, scene.world
        cam.rotation_euler = (math.radians(90), 0, 0)  # level: the middle row of the panorama is the horizon
        cd.type = "PANO"
        (cd if hasattr(cd, "panorama_type") else cd.cycles).panorama_type = "EQUIRECTANGULAR"
        s.render.engine = "CYCLES"
        s.cycles.device, s.cycles.samples, s.cycles.use_denoising = "CPU", 16, False
        s.render.resolution_x, s.render.resolution_y, s.render.resolution_percentage = 72, 36, 100
        s.render.image_settings.file_format = "OPEN_EXR"
        s.render.use_stamp = False
        s.render.filepath = path
        s.frame_set(scene.frame_current)
        bpy.ops.render.render(write_still=True, scene=s.name)
        img = bpy.data.images.load(path)
        px = list(img.pixels)
        bpy.data.images.remove(img)
        band = [4 * (y * 72 + x) for y in (18, 19) for x in range(72)]  # 0 to 10 degrees above the horizon
        return tuple(sorted(px[i + c] for i in band)[len(band) // 2] for c in range(3))
    finally:
        bpy.data.scenes.remove(s)
        bpy.data.objects.remove(cam)
        bpy.data.cameras.remove(cd)
        if os.path.exists(path):
            os.remove(path)
        os.rmdir(os.path.dirname(path))


def haze(scene, opts, coll=None, lo=None, hi=None):
    """A camera-only slab of air: from the lowest mesh (or `lo`) up --haze_top metres (1500, a haze layer) and two
    visibilities beyond everything built, so the horizon stays as it is and the sky overhead barely changes.
    Call it once the world is final; a world that changes during the film needs --haze_colour."""
    if "haze" not in opts:
        return None
    assert not scene.render.film_transparent, "haze fills the frame: it cannot be used with a transparent film"
    visibility = float(opts["haze"])
    assert visibility > 0, "--haze is the visibility in metres"
    air = tuple(map(float, str(opts["haze_colour"]).split(","))) if "haze_colour" in opts else horizon(scene)
    if lo is None or hi is None:
        pts = [o.matrix_world @ Vector(c) for o in scene.objects if o.type == "MESH" for c in o.bound_box]
        lo = Vector((min(p[i] for p in pts) for i in range(3)))
        hi = Vector((max(p[i] for p in pts) for i in range(3)))
    lo, hi = Vector(lo), Vector(hi)
    mid, half = (lo + hi) / 2, (hi - lo) / 2 + Vector((2 * visibility, 2 * visibility, 0))
    half.z = float(opts.get("haze_top", 1500.0)) / 2
    bpy.ops.mesh.primitive_cube_add(size=2.0, location=(mid.x, mid.y, lo.z + half.z))
    box = bpy.context.active_object
    box.name = "haze"
    box.scale = half
    if coll is not None:
        for c in list(box.users_collection):
            c.objects.unlink(box)
        coll.objects.link(box)
    for a in RAY_VISIBILITY:
        setattr(box, a, False)
    box.display_type = "WIRE"
    m = bpy.data.materials.new("haze")
    m.use_nodes = True
    nt = m.node_tree
    for n in list(nt.nodes):
        if n.type != "OUTPUT_MATERIAL":
            nt.nodes.remove(n)
    out = next(n for n in nt.nodes if n.type == "OUTPUT_MATERIAL")
    k = 3.912 / visibility  # Koschmieder: contrast falls to 2 % at the visibility
    ab = nt.nodes.new("ShaderNodeVolumeAbsorption")
    ab.inputs["Color"].default_value = (0, 0, 0, 1)
    ab.inputs["Density"].default_value = k
    em = nt.nodes.new("ShaderNodeEmission")
    em.inputs["Color"].default_value = tuple(air) + (1.0,)
    em.inputs["Strength"].default_value = k  # seen through d metres: thing * exp(-k d) + air * (1 - exp(-k d))
    add = nt.nodes.new("ShaderNodeAddShader")
    nt.links.new(ab.outputs[0], add.inputs[0])
    nt.links.new(em.outputs[0], add.inputs[1])
    nt.links.new(add.outputs[0], out.inputs["Volume"])
    box.data.materials.append(m)
    box["air"] = air
    return box


def bloom(scene, opts):
    """--bloom 0.3: the soft glow a lens puts round what is far brighter than the rest of the frame (a window from
    inside, a lamp, the sun on a white wall). It is added by the compositor in scene-linear light, before the view
    transform, to whatever is brighter than --bloom_over (4.0: a sunlit wall is about 1). Blender 4.5 or newer."""
    if "bloom" not in opts:
        return None
    t = bpy.data.node_groups.new("lookkit_bloom", "CompositorNodeTree")
    t.interface.new_socket("Image", in_out="OUTPUT", socket_type="NodeSocketColor")
    rl = t.nodes.new("CompositorNodeRLayers")
    rl.scene = scene
    g = t.nodes.new("CompositorNodeGlare")
    g.inputs["Type"].default_value = "Bloom"
    g.inputs["Threshold"].default_value = float(opts.get("bloom_over", 4.0))
    g.inputs["Strength"].default_value = float(opts["bloom"])
    g.inputs["Size"].default_value = 0.6
    out = t.nodes.new("NodeGroupOutput")
    t.links.new(rl.outputs["Image"], g.inputs["Image"])
    t.links.new(g.outputs["Image"], out.inputs[0])
    scene.compositing_node_group = t
    scene.render.use_compositing = True
    return g


BEIGE = (0.56, 0.475, 0.38)  # linear; the default finish of furniture, built-in units and inner doors (2026-12-23)


def beige_default(opts, plan=None):
    """Furniture is beige unless the plan brings its own finishes (`theme`) or the command says `--furniture wood`."""
    return opts.get("furniture", "beige") != "wood" and not (plan or {}).get("theme")


def beige(principled, name):
    return wear(principled(name, BEIGE, 0.42), smudge=0.1, wave=0.00015, wave_size=0.15)


def wear(m, smudge=0.0, wave=0.0, mottle=0.0, smudge_size=0.5, wave_size=0.3, mottle_size=1.6):
    """Take the showroom finish off a Principled material. All three follow the surface in world space, so a wall
    built of blocks or a floor of tiles reads as one surface, and none changes the mean colour or roughness.
    smudge: roughness wanders +-smudge in patches `smudge_size` metres across (handled doors, a walked floor, glass).
    wave:   the surface rises and falls `wave` metres over `wave_size` (plaster under paint, a sprayed panel).
    mottle: the colour goes +-mottle lighter and darker over `mottle_size` (paint rolled in passes, sun-faded cloth)."""
    if not (smudge or wave or mottle):
        return m
    N, L = m.node_tree.nodes, m.node_tree.links
    b = next(n for n in N if n.type == "BSDF_PRINCIPLED")
    pos = N.new("ShaderNodeNewGeometry").outputs["Position"]

    def noise(size, lo, hi, detail):
        n = N.new("ShaderNodeTexNoise")
        n.inputs["Scale"].default_value = 1.0 / size
        n.inputs["Detail"].default_value = detail
        L.new(pos, n.inputs["Vector"])
        r = N.new("ShaderNodeMapRange")  # fractal noise lives in about 0.25..0.75
        for i, v in ((1, 0.25), (2, 0.75), (3, lo), (4, hi)):
            r.inputs[i].default_value = v
        L.new(n.outputs[0], r.inputs[0])
        return r.outputs[0]

    def source(name):
        s = b.inputs[name]
        return s, (s.links[0].from_socket if s.links else None)

    if smudge:
        s, src = source("Roughness")
        add = N.new("ShaderNodeMath")
        add.operation, add.use_clamp = "ADD", True
        if src:
            L.new(src, add.inputs[0])
        else:
            add.inputs[0].default_value = s.default_value
        L.new(noise(smudge_size, -smudge, smudge, 5.0), add.inputs[1])
        L.new(add.outputs[0], s)
    if mottle:
        s, src = source("Base Color")
        k = N.new("ShaderNodeVectorMath")
        k.operation = "SCALE"
        if src:
            L.new(src, k.inputs[0])
        else:
            k.inputs[0].default_value = tuple(s.default_value)[:3]
        L.new(noise(mottle_size, 1.0 - mottle, 1.0 + mottle, 3.0), k.inputs["Scale"])
        L.new(k.outputs["Vector"], s)
    if wave:
        s, src = source("Normal")
        bump = N.new("ShaderNodeBump")
        bump.inputs["Distance"].default_value = 1.0
        if src:
            L.new(src, bump.inputs["Normal"])
        L.new(noise(wave_size, -wave, wave, 2.0), bump.inputs["Height"])
        L.new(bump.outputs["Normal"], s)
    return m


class _Graph:
    """Short hands for the node graphs below: every value is a number or a socket."""

    def __init__(self, m):
        self.N, self.L = m.node_tree.nodes, m.node_tree.links
        self.b = next(n for n in self.N if n.type == "BSDF_PRINCIPLED")
        self.geo = self.N.new("ShaderNodeNewGeometry")
        self.pos = self.geo.outputs["Position"]

    def put(self, v, s):
        if isinstance(v, bpy.types.NodeSocket):
            self.L.new(v, s)
        else:
            s.default_value = v

    def math(self, op, *v, clamp=False):
        n = self.N.new("ShaderNodeMath")
        n.operation, n.use_clamp = op, clamp
        for i, x in enumerate(v):
            self.put(x, n.inputs[i])
        return n.outputs[0]

    def range(self, v, a, b, lo=0.0, hi=1.0):
        n = self.N.new("ShaderNodeMapRange")
        n.interpolation_type = "SMOOTHSTEP"
        for i, x in enumerate((v, a, b, lo, hi)):
            self.put(x, n.inputs[i])
        return n.outputs[0]

    def noise(self, stretch, detail=5.0, shift=0.0):
        """World-space fractal noise, about 0.25..0.75; `stretch` is cycles a metre along x, y, z."""
        v = self.N.new("ShaderNodeVectorMath")
        v.operation = "MULTIPLY_ADD"
        self.L.new(self.pos, v.inputs[0])
        v.inputs[1].default_value, v.inputs[2].default_value = stretch, (shift, shift * 1.7, shift * 0.6)
        n = self.N.new("ShaderNodeTexNoise")
        n.inputs["Scale"].default_value, n.inputs["Detail"].default_value = 1.0, detail
        self.L.new(v.outputs[0], n.inputs["Vector"])
        return n.outputs[0]

    def mix(self, kind, k, a, b, blend="MIX"):
        n = self.N.new("ShaderNodeMix")
        n.data_type = kind
        if kind == "RGBA":
            n.blend_type = blend
        i, o = {"RGBA": ((6, 7), 2), "VECTOR": ((4, 5), 1), "FLOAT": ((2, 3), 0)}[kind]
        self.put(k, n.inputs[0])
        self.put(a, n.inputs[i[0]])
        self.put(b, n.inputs[i[1]])
        return n.outputs[o]

    def xyz(self, v):
        n = self.N.new("ShaderNodeSeparateXYZ")
        self.L.new(v, n.inputs[0])
        return n.outputs

    def source(self, name):
        s = self.b.inputs[name]
        return s.links[0].from_socket if s.links else (tuple(s.default_value) if hasattr(s.default_value, "__len__") else s.default_value)

    def normal(self):
        s = self.b.inputs["Normal"]
        return s.links[0].from_socket if s.links else self.geo.outputs["Normal"]

    def set(self, **kw):
        for k, v in kw.items():
            self.put(v, self.b.inputs[k.replace("_", " ")])


def weather(m, ao=0.12, streak=0.5, damp=0.45, base=0.0, soak=0.0, moss=0.35):
    """Years outdoors on a Principled material, in world space: what separates a street from a showroom.
    ao:     dirt in the corners, within `ao` metres of another surface (0 = off; it costs a few rays a hit).
    streak: dark runs of rain water down the vertical faces, 0..1.
    damp:   ground water drawn up the wall to about `damp` metres above `base` (0 = off), a ragged edge, darker and
            smoother, with `moss` 0..1 of green in patches of it.
    soak:   0..1, how wet the whole thing is from the rain now falling: darker, and shinier."""
    g = _Graph(m)
    col, rough = g.source("Base Color"), g.source("Roughness")
    nz = g.math("ABSOLUTE", g.xyz(g.geo.outputs["Normal"])[2])
    dirt = 0.0
    if streak:
        runs = g.range(g.noise((11, 11, 0.45), 6), 0.47, 0.72)
        where = g.range(g.noise((0.9, 0.9, 0.5), 3, 4.0), 0.38, 0.62)
        dirt = g.math("MULTIPLY", g.math("MULTIPLY", runs, where), g.math("MULTIPLY", g.math("SUBTRACT", 1.0, nz, clamp=True), 1.1 * streak))
    if ao:
        n = g.N.new("ShaderNodeAmbientOcclusion")
        n.samples, n.inputs["Distance"].default_value = 4, ao
        near = g.math("SUBTRACT", 1.0, n.outputs["AO"], clamp=True)
        rag = g.range(g.noise((7, 7, 7), 5, 9.0), 0.3, 0.6, 0.35, 1.0)
        dirt = g.math("ADD", dirt, g.math("MULTIPLY", g.math("MULTIPLY", near, rag), 1.5), clamp=True)
    low = 0.0
    if damp:
        z = g.math("SUBTRACT", g.xyz(g.pos)[2], base)
        edge = g.math("ADD", g.math("DIVIDE", z, damp), g.math("MULTIPLY", g.math("SUBTRACT", g.noise((3.5, 3.5, 1.2), 6, 2.0), 0.5), 2.6))
        low = g.range(edge, 1.15, 0.55)
        dirt = g.math("ADD", dirt, g.math("MULTIPLY", low, 0.55), clamp=True)
    col = g.mix("RGBA", dirt, col, g.mix("RGBA", 1.0, col, (0.30, 0.27, 0.22, 1), "MULTIPLY"))
    if damp and moss:
        patch = g.math("MULTIPLY", g.math("MULTIPLY", low, g.range(g.noise((5, 5, 3), 6, 13.0), 0.48, 0.66)), moss)
        col = g.mix("RGBA", patch, col, (0.045, 0.06, 0.018, 1))
    if soak:
        col = g.mix("RGBA", soak, col, g.mix("RGBA", 1.0, col, (0.52, 0.52, 0.54, 1), "MULTIPLY"))
        rough = g.mix("FLOAT", g.math("MULTIPLY", g.range(g.noise((1.6, 1.6, 0.7), 5, 21.0), 0.3, 0.62, 0.45, 1.0), soak), rough, 0.24)
    if damp:
        rough = g.mix("FLOAT", g.math("MULTIPLY", low, 0.6), rough, 0.38)
    g.set(Base_Color=col, Roughness=rough)
    return m


def wet(m, water=0.35, size=1.3, ripple=0.0, seconds=0.0, fps=30, shift=0.0, pools=()):
    """Rain on a level floor: the material keeps its own texture and gets damp ground, a darker soaked rim and standing
    water, all from one mask, so the three never part company. Puddles are black until something bright stands behind
    them: they are only as good as the lamps, windows and sky they mirror.
    water:  0..1, about the share of the floor under water.  size: metres across a puddle.  shift: another pattern.
    pools:  (x, y, radius, amount) where the picture needs water (amount 0.1..0.3) or a dry patch (negative).
    ripple: 0..1, rings of drops landing; over `seconds` of film at `fps` they spread, with 0 seconds they hold still."""
    g = _Graph(m)
    col, rough, nrm = g.source("Base Color"), g.source("Roughness"), g.normal()
    f = 1.0 / size
    level = g.math("ADD", g.noise((f, f, 0), 7, 3.0 + shift), g.math("MULTIPLY", g.math("SUBTRACT", g.noise((f * 9, f * 9, 0), 4, 8.0 + shift), 0.5), 0.07))
    for x, y, radius, amount in pools:
        at = g.xyz(g.pos)
        d2 = g.math("ADD", g.math("POWER", g.math("DIVIDE", g.math("SUBTRACT", at[0], x), radius), 2.0), g.math("POWER", g.math("DIVIDE", g.math("SUBTRACT", at[1], y), radius), 2.0))
        level = g.math("ADD", level, g.math("MULTIPLY", g.math("EXPONENT", g.math("MULTIPLY", d2, -1.0)), amount))
    edge = 0.5 + (0.5 - water) * 0.42
    pool, rim = g.range(level, edge, edge + 0.014), g.range(level, edge - 0.085, edge + 0.004)
    flat = g.geo.outputs["Normal"]
    if ripple:
        t = g.N.new("ShaderNodeValue").outputs[0]
        t.default_value = 0.37
        if seconds:
            for fr, v in ((1, 0.37), (1 + round(seconds * fps), 0.37 + seconds * 1.9)):
                t.default_value = v
                t.keyframe_insert("default_value", frame=fr)
            act = m.node_tree.animation_data.action
            for fc in (act.fcurves if hasattr(act, "fcurves") else [c for st in act.layers[0].strips for bag in st.channelbags for c in bag.fcurves]):
                for k in fc.keyframe_points:
                    k.interpolation = "LINEAR"
        h = None
        for scale, off in ((3.1, 0.0), (4.7, 5.3)):  # two lattices of drops, out of step
            v = g.N.new("ShaderNodeTexVoronoi")
            v.voronoi_dimensions, v.inputs["Scale"].default_value = "2D", scale
            at = g.N.new("ShaderNodeVectorMath")
            g.L.new(g.pos, at.inputs[0])
            at.inputs[1].default_value = (off, off * 0.7, 0)
            g.L.new(at.outputs[0], v.inputs["Vector"])
            d = g.math("DIVIDE", v.outputs["Distance"], scale)
            age = g.math("FRACT", g.math("ADD", t, g.xyz(v.outputs["Color"])[0]))
            off_ring = g.math("SUBTRACT", d, g.math("MULTIPLY", age, 0.11))
            bell = g.math("EXPONENT", g.math("MULTIPLY", g.math("MULTIPLY", off_ring, off_ring), -7000.0))
            ring = g.math("MULTIPLY", g.math("MULTIPLY", g.math("COSINE", g.math("MULTIPLY", off_ring, 420.0)), bell), g.math("SUBTRACT", 1.0, age))
            h = ring if h is None else g.math("ADD", h, ring)
        bump = g.N.new("ShaderNodeBump")
        bump.inputs["Strength"].default_value, bump.inputs["Distance"].default_value = ripple, 0.0016
        g.L.new(h, bump.inputs["Height"])
        flat = bump.outputs["Normal"]
    c = g.mix("RGBA", 1.0, col, (0.62, 0.64, 0.67, 1), "MULTIPLY")
    c = g.mix("RGBA", rim, c, g.mix("RGBA", 1.0, col, (0.26, 0.26, 0.27, 1), "MULTIPLY"))
    c = g.mix("RGBA", pool, c, g.mix("RGBA", 1.0, col, (0.085, 0.085, 0.08, 1), "MULTIPLY"))
    damp = g.math("MULTIPLY", rough, g.range(g.noise((2.2, 2.2, 0), 5, 17.0), 0.3, 0.7, 0.55, 0.95))
    g.set(Base_Color=c, Roughness=g.mix("FLOAT", pool, g.mix("FLOAT", rim, damp, 0.2), 0.012), Normal=g.mix("VECTOR", pool, nrm, flat))
    return m


def rain(scene, lo, hi, seconds, fps=30, density=9.0, speed=7.5, seed=1):
    """Falling streaks in the box lo..hi ((x, y, z) corners): `density` drops a cubic metre, none within 1.2 m of the lens,
    where one drop would draw a line across the whole frame.
    One mesh that falls once through the whole shot, so no loop seam smears under motion blur. It shows against dark
    things only, as rain does: judge it on a still with motion blur."""
    import random

    rnd, V, F = random.Random(seed), [], []
    tall = hi[2] - lo[2] + speed * seconds
    n = int(density * (hi[0] - lo[0]) * (hi[1] - lo[1]) * tall)
    if n > 400_000:
        raise ValueError(f"lookkit.rain: {n} drops; make the box, the density or the shot smaller")
    for _ in range(n):
        x, y, z, r, k = rnd.uniform(lo[0], hi[0]), rnd.uniform(lo[1], hi[1]), lo[2] + rnd.uniform(0, tall), 0.00045, len(V)
        V += [(x - r, y, z), (x + r, y, z), (x, y + r, z), (x, y, z + 0.016)]
        F += [(k, k + 1, k + 3), (k + 1, k + 2, k + 3), (k + 2, k, k + 3)]
    me = bpy.data.meshes.new("rain")
    me.from_pydata(V, [], F)
    m = bpy.data.materials.new("rain")
    m.use_nodes = True
    b = m.node_tree.nodes["Principled BSDF"]
    b.inputs["Base Color"].default_value, b.inputs["Roughness"].default_value, b.inputs["Alpha"].default_value = (0.8, 0.86, 0.95, 1), 0.15, 0.75
    nt = m.node_tree
    near = nt.nodes.new("ShaderNodeMapRange")
    for i, v in ((1, 1.2), (2, 2.2), (3, 0.0), (4, 0.75)):
        near.inputs[i].default_value = v
    nt.links.new(nt.nodes.new("ShaderNodeLightPath").outputs["Ray Length"], near.inputs[0])
    nt.links.new(near.outputs[0], b.inputs["Alpha"])
    me.materials.append(m)
    o = bpy.data.objects.new("rain", me)
    scene.collection.objects.link(o)
    o.visible_shadow = o.visible_diffuse = o.visible_glossy = False
    for fr, z in ((1, 0.0), (1 + round(seconds * fps), -speed * seconds)):
        o.location.z = z
        o.keyframe_insert("location", index=2, frame=fr)
    act = o.animation_data.action
    for fc in (act.fcurves if hasattr(act, "fcurves") else [c for st in act.layers[0].strips for bag in st.channelbags for c in bag.fcurves]):
        fc.extrapolation = "LINEAR"
        for k in fc.keyframe_points:
            k.interpolation = "LINEAR"
    return o


# ---------------------------------------------------------------- selftest
def _lum(path, boxes):
    img = bpy.data.images.load(path)
    w, h = img.size
    px = list(img.pixels)
    bpy.data.images.remove(img)
    out = []
    for x0, y0, x1, y1 in boxes:
        s = n = 0
        for y in range(int(y0 * h), int(y1 * h)):
            for x in range(int(x0 * w), int(x1 * w)):
                i = 4 * (y * w + x)
                s += 0.2126 * px[i] + 0.7152 * px[i + 1] + 0.0722 * px[i + 2]
                n += 1
        out.append(s / n)
    return out, (w, h, px)


def selftest():
    import tempfile

    tmp = tempfile.mkdtemp(prefix="lookkit-selftest-")
    for o in list(bpy.data.objects):
        bpy.data.objects.remove(o, do_unlink=True)
    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = 24
    scene.cycles.use_denoising = False
    scene.render.resolution_x, scene.render.resolution_y, scene.render.resolution_percentage = 160, 90, 100
    scene.view_settings.view_transform = "Standard"
    world = bpy.data.worlds.new("w")
    world.use_nodes = True
    world.node_tree.nodes["Background"].inputs["Color"].default_value = (0.6, 0.75, 1.0, 1)
    scene.world = world
    sun = bpy.data.objects.new("sun", bpy.data.lights.new("sun", "SUN"))
    sun.data.energy = 3.0
    sun.rotation_euler = (math.radians(50), 0, math.radians(30))
    scene.collection.objects.link(sun)
    black = bpy.data.materials.new("black")
    black.use_nodes = True
    black.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (0.01, 0.01, 0.01, 1)

    def cube(name, loc, size):
        bpy.ops.mesh.primitive_cube_add(size=size, location=loc)
        o = bpy.context.active_object
        o.name = name
        o.data.materials.append(black)
        return o

    # the camera looks down +y: a near tower left of centre (30 m), a far one right of centre (3 km), both the same size on screen
    cube("near", (-6, 30, 0), 8)
    cube("far", (600, 3000, 0), 800)
    cd = bpy.data.cameras.new("cam")
    cd.lens, cd.clip_end = 35, 20000
    cam = bpy.data.objects.new("cam", cd)
    cam.location = (0, 0, 0)
    cam.rotation_euler = (math.radians(90), 0, 0)
    scene.collection.objects.link(cam)
    scene.camera = cam
    bpy.context.view_layer.update()
    near_box, far_box = (0.33, 0.42, 0.40, 0.58), (0.60, 0.42, 0.67, 0.58)

    def render(name):
        scene.render.filepath = os.path.join(tmp, name)
        bpy.ops.render.render(write_still=True)
        return scene.render.filepath

    # wear: each kind goes in front of what already fed the socket, and none without its amount
    for linked in (False, True):
        wm = bpy.data.materials.new("worn")
        wm.use_nodes = True
        wn, wl = wm.node_tree.nodes, wm.node_tree.links
        wb = wn["Principled BSDF"]
        feeds = {}
        if linked:
            for name, kind in (("Roughness", "ShaderNodeValue"), ("Base Color", "ShaderNodeRGB"), ("Normal", "ShaderNodeNormalMap")):
                feeds[name] = wn.new(kind)
                wl.new(feeds[name].outputs[0], wb.inputs[name])
        count = len(wn)
        assert wear(wm) is wm and len(wn) == count, "no amounts: nothing added"
        wear(wm, smudge=0.1, wave=0.0005, mottle=0.03)
        for name, kind, slot in (("Roughness", "MATH", 0), ("Base Color", "VECT_MATH", 0), ("Normal", "BUMP", "Normal")):
            node = wb.inputs[name].links[0].from_node
            assert node.type == kind, (name, node.type)
            assert bool(node.inputs[slot].links) == linked, (name, linked)
            assert not linked or node.inputs[slot].links[0].from_node == feeds[name], name
        bpy.data.materials.remove(wm)

    # bloom: nothing without the option; with it light spreads from a lamp 50 times brighter than white
    assert bloom(scene, {}) is None and scene.compositing_node_group is None
    lamp_m = bpy.data.materials.new("lamp")
    lamp_m.use_nodes = True
    lamp_m.node_tree.nodes["Principled BSDF"].inputs["Emission Color"].default_value = (1, 1, 1, 1)
    lamp_m.node_tree.nodes["Principled BSDF"].inputs["Emission Strength"].default_value = 50.0
    bpy.ops.mesh.primitive_cube_add(size=3, location=(6, 30, 4))
    lamp = bpy.context.active_object
    lamp.data.materials.append(lamp_m)
    _, (_w, _h, px0) = _lum(render("nobloom.png"), ())
    assert bloom(scene, {"bloom": "0.5"}).inputs["Strength"].default_value == 0.5
    _, (_w, _h, px1) = _lum(render("bloom.png"), ())
    spread = sum(1 for a_, b_ in zip(px0[::4], px1[::4]) if b_ - a_ > 0.02) / (_w * _h)
    assert spread > 0.01, ("bloom brightens the pixels round the lamp", spread)
    scene.compositing_node_group = None
    bpy.data.objects.remove(lamp, do_unlink=True)

    # clamp: only with the option
    assert clamp(scene, {}) == 10.0 and clamp(scene, {"clamp": "4"}) == 4.0
    # haze: nothing without the option; with it the far tower pales towards the air and the near one does not
    assert haze(scene, {}) is None
    (n0, f0), _ = _lum(render("plain.png"), (near_box, far_box))
    sky = horizon(scene)
    assert all(abs(a - b) < 0.01 for a, b in zip(sky, (0.6, 0.75, 1.0))), sky
    assert "lookkit_horizon" not in bpy.data.scenes and "lookkit_horizon" not in bpy.data.cameras
    box = haze(scene, {"haze": "3000"}, lo=(-700, -10, -400), hi=(1100, 3500, 400))
    assert all(abs(a - b) < 0.01 for a, b in zip(box["air"], sky)), tuple(box["air"])
    assert abs(box.scale.x - 6900) < 1 and abs(box.scale.z - 750) < 1 and abs(box.location.z - 350) < 1, (box.scale, box.location)
    assert not any(getattr(box, a) for a in RAY_VISIBILITY) and box.visible_camera
    (n1, f1), _ = _lum(render("haze.png"), (near_box, far_box))
    assert f0 < 0.35 and abs(n0 - f0) < 0.05, ("the two towers are as dark as each other without haze", n0, f0)
    assert f1 - f0 > 0.25 and n1 - n0 < 0.08, ("haze pales the far tower only", n0, n1, f0, f1)
    (sk,), _ = _lum(scene.render.filepath, ((0.45, 0.85, 0.55, 0.95),))  # 3.03 km of air leaves 2 % of the tower's contrast
    assert abs(f1 - sk) < 0.04 * sk, ("at the visibility the tower is the sky within 4 %", f1, sk)
    bpy.data.objects.remove(box, do_unlink=True)

    # focus: nothing without the option; focused at 3 km at f/1.4 the edge of a post 2.75 m away goes soft (a blur 7 px
    # wide here), focused on the post it stays sharp
    def edge(path):  # steepest step along the row across the post's edge against the sky
        _, (w, h, px) = _lum(path, ())
        row = [px[4 * (h // 2 * w + x)] for x in range(int(0.34 * w), int(0.50 * w))]
        return max(abs(a - b) for a, b in zip(row, row[1:]))

    assert focus(cam, (0, 30, 0), {}) is None and not cd.dof.use_dof
    cd.lens = 85
    post = cube("post", (-0.3, 3, 0), 0.5)
    sharp0 = edge(render("nodof.png"))
    assert abs(focus(cam, (600, 3000, 0), {"fstop": "1.4"}) - math.hypot(600, 3000)) < 1
    soft = edge(render("dof_far.png"))
    assert focus(cam, 2.75, {"fstop": "1.4"}) == 2.75
    sharp1 = edge(render("dof_near.png"))
    assert soft < 0.5 * sharp0 and sharp1 > 0.8 * sharp0, ("focus", sharp0, soft, sharp1)
    bpy.data.objects.remove(post, do_unlink=True)
    cd.dof.use_dof = False

    # autofocus: follows the middle of the frame, looks through glass, and a one-sample visitor does not pull focus
    cd.lens = 35
    cube("wall", (0, 12, 0), 6)  # its near face is 9 m away
    pane = cube("glass_pane", (0, 4, 0), 2)  # 3 m away, and looked through
    visitor = cube("visitor", (0, 2.5, 50), 1)  # in the middle of the frame, 2 m away, on frame 13 only
    for f, z in ((12, 50), (13, 0), (14, 50)):
        visitor.location.z = z
        visitor.keyframe_insert("location", frame=f)
    for fc in visitor.animation_data.action.fcurves if hasattr(visitor.animation_data.action, "fcurves") else ():
        for k in fc.keyframe_points:
            k.interpolation = "CONSTANT"
    scene.frame_start, scene.frame_end = 1, 31
    scene.frame_set(13)
    assert abs(centre_distance(scene, cam) - 2.0) < 0.01, centre_distance(scene, cam)
    scene.frame_set(1)
    assert abs(centre_distance(scene, cam) - 9.0) < 0.01, centre_distance(scene, cam)
    assert autofocus(scene, cam, {}) is None
    got = autofocus(scene, cam, {"fstop": "2.8"}, every=6, seconds=1.0)
    assert 13 in got and all(abs(d - 9.0) < 0.01 for d in got.values()), got
    scene.frame_set(20)
    assert cd.dof.use_dof and abs(cd.dof.focus_distance - 9.0) < 0.01 and abs(cd.dof.aperture_fstop - 2.8) < 1e-4
    assert smooth([9, 9, 2, 9, 9, 9, 30, 30, 30, 30], 1)[2] == 9 and pane is not None

    # weather, wet, rain: a wall in front of a bright strip of sky, on a floor
    for o in list(scene.objects):
        if o is not cam:
            bpy.data.objects.remove(o, do_unlink=True)

    def grey(name, size, loc, rot=(0, 0, 0)):
        mt = bpy.data.materials.new(name)
        mt.use_nodes = True
        mt.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (0.5, 0.5, 0.5, 1)
        mt.node_tree.nodes["Principled BSDF"].inputs["Roughness"].default_value = 0.9
        bpy.ops.mesh.primitive_plane_add(size=size, location=loc, rotation=rot)
        bpy.context.active_object.data.materials.append(mt)
        return mt

    floor, side = grey("floor", 40, (0, 0, 0)), grey("side", 8, (0, 12, 4), (math.radians(90), 0, 0))
    cam.location, cam.rotation_euler, cd.lens = (0, 0, 1.6), (math.radians(90), 0, 0), 35
    strip = bpy.data.materials.new("strip")
    strip.use_nodes = True
    strip.node_tree.nodes["Principled BSDF"].inputs["Emission Strength"].default_value = 1.0
    strip.node_tree.nodes["Principled BSDF"].inputs["Emission Color"].default_value = (1, 1, 1, 1)
    bpy.ops.mesh.primitive_cube_add(size=1, location=(0, 11, 0.5))
    bpy.context.active_object.data.materials.append(strip)
    under, foot, head = (0.47, 0.10, 0.53, 0.20), (0.22, 0.29, 0.38, 0.34), (0.22, 0.80, 0.38, 0.95)
    (dry_u, foot0, head0), _ = _lum(render("dry.png"), (under, foot, head))
    weather(side, streak=0.0, ao=0.0, damp=1.0, moss=0.0)
    (foot1, head1), _ = _lum(render("weather.png"), (foot, head))
    wet(floor, water=1.0, ripple=0.3, seconds=1.0)
    (wet_u, beside), _ = _lum(render("wet.png"), (under, (0.64, 0.10, 0.70, 0.20)))
    assert abs(head1 - head0) < 0.05, ("damp stays low on the wall", head0, head1)
    assert floor.node_tree.animation_data and wet(grey("still", 1, (0, -9, 0)), ripple=0.3).node_tree.animation_data is None
    drops = rain(scene, (-2, 3, 0), (2, 9, 3), 1.0, density=5, speed=7.5)
    ends = [(scene.frame_set(f), drops.location.z)[1] for f in (1, 31)]
    assert abs(ends[0]) < 1e-4 and abs(ends[1] + 7.5) < 1e-3 and not drops.visible_shadow, ends
    print(f"weather {foot0:.3f}->{foot1:.3f} foot, {head0:.3f}->{head1:.3f} top; wet mirror {wet_u:.3f} beside {beside:.3f} (dry {dry_u:.3f})")
    assert foot1 < 0.85 * foot0 and wet_u > 1.15 * beside, "damp darkens the foot of a wall; a puddle mirrors a lamp"
    print(f"lookkit selftest ok: far tower {f0:.3f} -> {f1:.3f} in haze (near {n0:.3f} -> {n1:.3f}); edge {sharp0:.2f} sharp, {soft:.2f} out of focus")


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        selftest()
    else:
        sys.exit("lookkit is imported by a scene script; run it with -- --selftest to check it")
