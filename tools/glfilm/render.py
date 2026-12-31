# /// script
# requires-python = ">=3.10"
# dependencies = ["moderngl>=5.10", "numpy"]
# ///
"""A landscape film from code alone: one GLSL fragment shader rendered by ModernGL, no Blender, no assets.

Raymarched terrain (eroded fbm with a peak, a basin and a river), SDF trees (conifer, broadleaf, palm), water with
reflection, refraction and surf, a cloud layer with its shadows, height fog and ACES, driven by a shot list (JSON):
camera keys on a Catmull-Rom path, cross-fades between shots, tiles per draw (Windows TDR), supersampling, ffmpeg.
Read references/glsl-landscape.md first.

  uv run tools/glfilm/render.py --selftest                            # no GPU: shot list, timeline, uniforms
  uv run tools/glfilm/render.py SHOTS.json --dry                      # compile, validate, time estimate
  uv run tools/glfilm/render.py SHOTS.json --probe SHOT@X,Z[,SPAN]    # ground heights, to place cameras
  uv run tools/glfilm/render.py SHOTS.json --stills DIR               # 3 stills per shot + contact sheet
  uv run tools/glfilm/render.py SHOTS.json --preview --out p.mp4      # 480x270, every 3rd frame, low quality
  uv run tools/glfilm/render.py SHOTS.json --out film.mp4             # final (res/fps/aa from the JSON)

Every scene parameter and its default is in DEFAULTS; the shader is landscape.frag beside this file and
landscapes.json is the five-shot example (snow forest, alpine peak, alpine lake, tropical beach, sunset river).
"""
from __future__ import annotations

import argparse
import json
import math
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import moderngl
import numpy as np

HERE = Path(__file__).resolve().parent
SHADER = HERE / "landscape.frag"
EXAMPLE = HERE / "landscapes.json"

DEFAULTS: dict[str, object] = {
    # terrain
    "seed": 0.0, "terrainScale": 2200.0, "terrainHeight": 700.0, "terrainOffset": 0.0,
    "tilt": [0.0, 0.0], "peak": [0.0, 0.0, 0.0, 1000.0], "basin": [0.0, 0.0, 0.0, 500.0],
    "river": [0.0, 800.0, 0.0, 3.0], "riverX": 0.0,
    # surface
    "snowLine": 1e5, "snow": 0.0, "grass": [0.12, 0.20, 0.05], "grass2": [0.20, 0.27, 0.07],
    "rock": [0.30, 0.28, 0.26], "sand": [0.80, 0.70, 0.52], "sandWidth": 2.0,
    # trees
    "treeDensity": 0.0, "treeSize": 7.0, "treeHeight": 14.0, "treeType": 0.0, "treeLine": 2000.0,
    "treeClump": 0.4, "treeColor": [0.04, 0.10, 0.05], "treeColor2": [0.08, 0.16, 0.06],
    # water
    "waterLevel": -1e4, "waterShallow": [0.55, 0.95, 0.90], "waterDeep": [0.02, 0.12, 0.16],
    "waterClarity": 6.0, "waterRough": 0.25, "surf": 0.0, "ice": 0.0,
    # light & atmosphere
    "sunDir": [0.5, 0.45, -0.4], "sunColor": [1.6, 1.45, 1.25], "skyZenith": [0.22, 0.42, 0.80],
    "skyHorizon": [0.62, 0.74, 0.88], "fogDensity": 0.00006, "fogFalloff": 0.0006,
    "fogColor": [0.55, 0.66, 0.80], "cloudCover": 0.4, "cloudHeight": 2600.0, "cloudScale": 2500.0,
    "cloudWind": [12.0, 4.0],
    # post
    "exposure": 0.7, "saturation": 1.08, "contrast": 0.15, "vignette": 0.25,
}

VERT = """#version 330
in vec2 in_pos;
void main() { gl_Position = vec4(in_pos, 0.0, 1.0); }
"""


def uname(key: str) -> str:
    return "u" + key[0].upper() + key[1:]


# ------------------------------------------------------------------ shot list
class ShotError(ValueError):
    pass


def load_shots(path: Path) -> dict:
    spec = json.loads(path.read_text(encoding="utf-8"))
    base = dict(DEFAULTS)
    base.update(check_scene(spec.get("defaults", {}), "defaults"))
    names = set()
    t0 = 0.0
    xf = float(spec.get("xfade", 1.0))
    shots = spec.get("shots", [])
    if not shots:
        raise ShotError("no shots")
    for i, s in enumerate(shots):
        name = s.get("name") or f"shot{i}"
        if name in names:
            raise ShotError(f"duplicate shot name {name!r}")
        names.add(name)
        s["name"] = name
        s["duration"] = float(s["duration"])
        if s["duration"] <= xf * 2 and len(shots) > 1:
            raise ShotError(f"{name}: duration must exceed 2 x xfade ({xf}s)")
        scene = dict(base)
        scene.update(check_scene(s.get("scene", {}), name))
        s["_scene"] = scene
        keys = s.get("camera", [])
        if len(keys) < 2:
            raise ShotError(f"{name}: camera needs at least 2 keys")
        for k in keys:
            for f in ("t", "pos", "look"):
                if f not in k:
                    raise ShotError(f"{name}: camera key missing {f!r}")
            if not 0 <= k["t"] <= s["duration"] + 1e-6:
                raise ShotError(f"{name}: camera key t={k['t']} outside 0..{s['duration']}")
        keys.sort(key=lambda k: k["t"])
        s["_start"] = t0
        t0 += s["duration"] - (xf if len(shots) > 1 else 0.0)
    total = shots[-1]["_start"] + shots[-1]["duration"]
    spec.update(_total=total, _xfade=xf if len(shots) > 1 else 0.0)
    return spec


def check_scene(d: dict, where: str) -> dict:
    out = {}
    for k, v in d.items():
        if k not in DEFAULTS:
            raise ShotError(f"{where}: unknown scene key {k!r} (see DEFAULTS in render.py)")
        want = DEFAULTS[k]
        if isinstance(want, list) != isinstance(v, list) or (isinstance(v, list) and len(v) != len(want)):
            raise ShotError(f"{where}: {k} should look like {want!r}")
        out[k] = v
    return out


def catmull(p0, p1, p2, p3, u):
    p0, p1, p2, p3 = map(np.asarray, (p0, p1, p2, p3))
    u2, u3 = u * u, u * u * u
    return 0.5 * ((2 * p1) + (-p0 + p2) * u + (2 * p0 - 5 * p1 + 4 * p2 - p3) * u2 + (-p0 + 3 * p1 - 3 * p2 + p3) * u3)


def camera_at(shot: dict, t: float) -> dict:
    keys = shot["camera"]
    t = min(max(t, keys[0]["t"]), keys[-1]["t"])
    i = 0
    while i < len(keys) - 2 and t > keys[i + 1]["t"]:
        i += 1
    a, b = keys[i], keys[i + 1]
    u = 0.0 if b["t"] == a["t"] else (t - a["t"]) / (b["t"] - a["t"])
    pa = keys[i - 1] if i > 0 else a
    pb = keys[i + 2] if i + 2 < len(keys) else b
    out = {}
    for f in ("pos", "look"):
        out[f] = catmull(pa[f], a[f], b[f], pb[f], u).tolist()
    for f, dflt in (("fov", shot.get("fov", 55.0)), ("roll", 0.0)):
        va, vb = a.get(f, dflt), b.get(f, dflt)
        out[f] = va + (vb - va) * u
    return out


def frame_plan(spec: dict, t: float):
    """List of (shot, local_time, weight) active at global time t."""
    xf = spec["_xfade"]
    act = []
    for s in spec["shots"]:
        lt = t - s["_start"]
        if 0 <= lt < s["duration"] or (s is spec["shots"][-1] and abs(lt - s["duration"]) < 1e-9):
            act.append([s, lt, 1.0])
    if len(act) == 2:
        w = min(max(act[1][1] / xf, 0.0), 1.0)
        w = w * w * (3 - 2 * w)
        act[0][2], act[1][2] = 1 - w, w
    return act


def check_plan(spec: dict, fps: float):
    """Every frame is covered, cross-fades sum to 1, and the camera passes through every key."""
    for k in range(int(math.ceil(spec["_total"] * fps))):
        ws = sum(w for _, _, w in frame_plan(spec, k / fps))
        assert abs(ws - 1.0) < 1e-6, f"frame {k}: shot weights sum to {ws}"
    for s in spec["shots"]:
        for key in s["camera"]:
            c = camera_at(s, key["t"])
            assert np.allclose(c["pos"], key["pos"]) and np.allclose(c["look"], key["look"]), s["name"]


def selftest():
    """No GPU, no ffmpeg: the example shot list, the timeline, and the uniforms the shader must declare."""
    spec = load_shots(EXAMPLE)
    check_plan(spec, float(spec.get("fps", 30)))
    src = SHADER.read_text(encoding="utf-8")
    missing = [k for k in DEFAULTS if f" {uname(k)};" not in src]
    assert not missing, f"DEFAULTS without a uniform in landscape.frag: {missing}"
    try:
        check_scene({"snowline": 1.0}, "selftest")
    except ShotError:
        pass
    else:
        raise AssertionError("a misspelt scene key must be refused")
    xf = spec["_xfade"]
    a, b = spec["shots"][0], spec["shots"][1]
    mid = frame_plan(spec, b["_start"] + xf / 2)
    assert [s["name"] for s, _, _ in mid] == [a["name"], b["name"]] and abs(mid[0][2] - 0.5) < 1e-9
    print(f"selftest OK: {len(spec['shots'])} shots, {spec['_total']:.2f}s, {len(DEFAULTS)} uniforms")


# ------------------------------------------------------------------ GPU
def gpu_busy() -> str | None:
    if not shutil.which("nvidia-smi"):
        return None
    try:
        r = subprocess.run(["nvidia-smi", "--query-gpu=utilization.gpu,memory.used",
                            "--format=csv,noheader,nounits"], capture_output=True, text=True,
                           encoding="utf-8", timeout=15)
        util, mem = (float(x) for x in r.stdout.strip().splitlines()[0].split(","))
    except Exception:
        return None
    if util > 30 or mem > 2048:
        return f"NVIDIA GPU busy (util {util:.0f}%, mem {mem:.0f} MiB)"
    return None


def prefer_nvidia() -> bool:
    """Ask Windows to run this interpreter on the high-performance GPU (Settings > Display > Graphics).

    On hybrid laptops OpenGL otherwise lands on the integrated GPU. The preference is stored per
    executable in HKCU and is read when the GL driver loads. Returns True if the value changed.
    """
    if sys.platform != "win32" or not shutil.which("nvidia-smi"):
        return False
    import ctypes
    import winreg
    buf = ctypes.create_unicode_buffer(1024)
    ctypes.windll.kernel32.GetModuleFileNameW(None, buf, 1024)   # the process that creates the context
    exe = buf.value
    key = r"Software\Microsoft\DirectX\UserGpuPreferences"
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key) as k:
        try:
            old = winreg.QueryValueEx(k, exe)[0]
        except FileNotFoundError:
            old = ""
        parts = dict(x.split("=", 1) for x in old.split(";") if "=" in x)
        if parts.get("GpuPreference") == "2":
            return False
        parts["GpuPreference"] = "2"                       # keep other flags such as SwapEffectUpgradeEnable
        winreg.SetValueEx(k, exe, 0, winreg.REG_SZ, "".join(f"{n}={v};" for n, v in parts.items()))
    print(f"set Windows GPU preference 'high performance' for {exe}", flush=True)
    return True


class Renderer:
    def __init__(self, shader_path: Path):
        self.ctx = moderngl.create_standalone_context(require=330)
        src = shader_path.read_text(encoding="utf-8")
        self.prog = self.ctx.program(vertex_shader=VERT, fragment_shader=src)
        vbo = self.ctx.buffer(np.array([-1, -1, 3, -1, -1, 3], dtype="f4").tobytes())
        self.vao = self.ctx.vertex_array(self.prog, [(vbo, "2f", "in_pos")])
        self.size = None
        self.renderer = self.ctx.info.get("GL_RENDERER", "?")

    def _fbo(self, w, h):
        if self.size != (w, h):
            self.fbo = self.ctx.framebuffer(color_attachments=[self.ctx.texture((w, h), 4, dtype="f1")])
            self.size = (w, h)
        return self.fbo

    def set(self, name, value):
        if name in self.prog:
            self.prog[name].value = tuple(value) if isinstance(value, (list, tuple)) else float(value)

    def render(self, scene: dict, cam: dict, t: float, w: int, h: int, quality: float,
               aa: int = 1, tiles: int = 1) -> np.ndarray:
        fbo = self._fbo(w, h)
        fbo.use()
        for k, v in scene.items():
            self.set(uname(k), v)
        self.set("uRes", (w, h))
        self.set("uTime", t)
        self.set("uCamPos", cam["pos"])
        self.set("uCamTarget", cam["look"])
        self.set("uFov", cam["fov"])
        self.set("uRoll", cam["roll"])
        self.set("uQuality", quality)
        acc = np.zeros((h, w, 3), np.float32)
        offs = [((i + 0.5) / aa - 0.5, (j + 0.5) / aa - 0.5) for j in range(aa) for i in range(aa)]
        strip = math.ceil(h / tiles)
        for ox, oy in offs:
            self.set("uJitter", (ox, oy))
            for y0 in range(0, h, strip):       # separate draws keep each GPU job short (Windows TDR)
                self.ctx.scissor = (0, y0, w, min(strip, h - y0))
                self.vao.render(moderngl.TRIANGLES)
                self.ctx.finish()
            self.ctx.scissor = None
            img = np.frombuffer(fbo.read(components=3), np.uint8).reshape(h, w, 3)
            acc += img
        return (acc / len(offs)).round().astype(np.uint8)[::-1]

    def probe(self, scene: dict, x: float, z: float, span: float, n: int = 65) -> np.ndarray:
        """Ground height on an n x n grid centred at (x, z); row 0 = smallest z."""
        fbo = self.ctx.framebuffer(color_attachments=[self.ctx.texture((n, n), 4, dtype="f4")])
        fbo.use()
        for k, v in scene.items():
            self.set(uname(k), v)
        self.set("uRes", (n, n))
        self.set("uProbe", (x, z, span, 1.0))
        self.vao.render(moderngl.TRIANGLES)
        self.set("uProbe", (0, 0, 0, 0))
        self.size = None
        return np.frombuffer(fbo.read(components=4, dtype="f4"), np.float32).reshape(n, n, 4)[..., 0]


# ------------------------------------------------------------------ output
def ffmpeg_bin() -> str:
    f = shutil.which("ffmpeg")
    if not f:
        sys.exit("ffmpeg not found on PATH")
    return f


def write_png(img: np.ndarray, path: Path):
    h, w, _ = img.shape
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run([ffmpeg_bin(), "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{w}x{h}",
                    "-i", "-", "-frames:v", "1", str(path)], input=img.tobytes(), check=True)


def open_video(path: Path, w: int, h: int, fps: float):
    path.parent.mkdir(parents=True, exist_ok=True)
    return subprocess.Popen([ffmpeg_bin(), "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24",
                             "-s", f"{w}x{h}", "-r", f"{fps}", "-i", "-", "-c:v", "libx264", "-preset", "medium",
                             "-crf", "17", "-vf",  # the HD matrix, and say so: ffmpeg's default is bt601
                             "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p,setparams=color_primaries=bt709:color_trc=bt709:colorspace=bt709", "-movflags", "+faststart", str(path)],
                            stdin=subprocess.PIPE)


def frame_at(r: Renderer, spec: dict, t: float, w: int, h: int, q: float, aa: int, tiles: int) -> np.ndarray:
    out = None
    for shot, lt, wgt in frame_plan(spec, t):
        img = r.render(shot["_scene"], camera_at(shot, lt), lt, w, h, q, aa, tiles).astype(np.float32)
        out = img * wgt if out is None else out + img * wgt
    return out.round().clip(0, 255).astype(np.uint8)


# ------------------------------------------------------------------ main
def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("shots", type=Path, nargs="?", default=EXAMPLE)
    ap.add_argument("--selftest", action="store_true", help="check the example plan and the shader's uniforms, no GPU")
    ap.add_argument("--out", type=Path, help="output .mp4 (film/preview) or .png (--still)")
    ap.add_argument("--dry", action="store_true", help="validate + compile + one 96x54 frame per shot")
    ap.add_argument("--stills", type=Path, metavar="DIR", help="3 stills per shot + contact_sheet.png")
    ap.add_argument("--still", metavar="SHOT@SEC", help="one still (needs --out x.png)")
    ap.add_argument("--preview", action="store_true", help="480x270, every 3rd frame, quality 0")
    ap.add_argument("--shot", help="render only this shot (no cross-fades)")
    ap.add_argument("--res", help="WxH override")
    ap.add_argument("--aa", type=int, help="supersampling per axis (final default from JSON, else 2)")
    ap.add_argument("--tiles", type=int, help="horizontal strips per draw (default 1 preview / 6 final)")
    ap.add_argument("--quality", type=float, help="0 preview .. 1 final")
    ap.add_argument("--probe", metavar="SHOT@X,Z[,SPAN]", help="print ground heights around a point")
    ap.add_argument("--gpu", choices=["nvidia", "any"], default="nvidia",
                    help="nvidia (default): set the Windows high-performance GPU preference; any: leave it as is")
    ap.add_argument("--force", action="store_true", help="ignore the busy-GPU check")
    a = ap.parse_args()
    if a.selftest:
        selftest()
        return

    spec = load_shots(a.shots)
    if a.shot:
        sel = [s for s in spec["shots"] if s["name"] == a.shot]
        if not sel:
            sys.exit(f"no shot named {a.shot!r}; have {[s['name'] for s in spec['shots']]}")
        sel[0]["_start"] = 0.0
        spec["shots"], spec["_xfade"], spec["_total"] = sel, 0.0, sel[0]["duration"]

    fps = float(spec.get("fps", 30))
    w, h = spec.get("res", [1920, 1080])
    aa = a.aa or int(spec.get("aa", 2))
    q, tiles, step = 1.0, a.tiles or 6, 1
    if a.preview or a.stills or a.dry:
        w, h, aa, q, tiles = 480, 270, 1, 0.0, a.tiles or 1
        step = 3 if a.preview else 1
    if a.res:
        w, h = (int(x) for x in a.res.lower().split("x"))
    if a.quality is not None:
        q = a.quality

    t0 = time.time()
    changed = prefer_nvidia() if a.gpu == "nvidia" else False
    busy = gpu_busy()                    # measured before our own context; one heavy GPU job at a time
    r = Renderer(SHADER)
    print(f"GL renderer: {r.renderer}", flush=True)
    on_nv = "NVIDIA" in r.renderer.upper()
    if on_nv and busy and not a.force and not (a.dry or a.probe):
        sys.exit(f"{busy}. Wait for it to finish, or pass --force to share the GPU.")
    if a.gpu == "nvidia" and not on_nv and shutil.which("nvidia-smi"):
        if changed and not os.environ.get("PGF_REEXEC"):  # preference is read at driver load: restart once
            print("restarting so the new GPU preference takes effect", flush=True)
            sys.exit(subprocess.call([sys.executable, *sys.argv], env={**os.environ, "PGF_REEXEC": "1"}))
        print("WARNING: NVIDIA GPU present but OpenGL runs on the integrated GPU; set python.exe to "
              "'High performance' in Settings > System > Display > Graphics", flush=True)
    nframes = int(math.ceil(spec["_total"] * fps))
    print(f"{len(spec['shots'])} shots, {spec['_total']:.2f}s, {nframes} frames @ {fps:g}fps, "
          f"xfade {spec['_xfade']}s", flush=True)

    if a.dry:
        check_plan(spec, fps)
        for s in spec["shots"]:
            for lt in (0.0, s["duration"] * 0.5, s["duration"]):
                img = r.render(s["_scene"], camera_at(s, lt), lt, 96, 54, 0.0)
                assert img.shape == (54, 96, 3)
            print(f"  ok  {s['name']:<16} {s['duration']:6.2f}s  starts {s['_start']:6.2f}s", flush=True)
        fw, fh = spec.get("res", [1920, 1080])
        times = []
        for s in spec["shots"]:                  # one final-quality frame per shot (aa 1) for the estimate
            tt = time.time()
            r.render(s["_scene"], camera_at(s, s["duration"] / 2), s["duration"] / 2, fw, fh, 1.0, 1, 6)
            times.append(time.time() - tt)
        one = sum(times) / len(times)
        fa = int(spec.get("aa", 2)) ** 2
        print(f"final frame estimate: {one:.2f}s x aa{fa} -> ~{one * fa * nframes / 60:.0f} min for the film "
              f"({r.renderer})", flush=True)
        print("dry run OK", flush=True)
        return

    if a.probe:
        name, rest = a.probe.rsplit("@", 1)
        s = next((s for s in spec["shots"] if s["name"] == name), None)
        if not s:
            sys.exit(f"no shot named {name!r}")
        x, z, *sp = (float(v) for v in rest.split(","))
        span = sp[0] if sp else 2000.0
        hm = r.probe(s["_scene"], x, z, span)
        sc = s["_scene"]
        wl = sc["waterLevel"]
        print(f"{name}: ground at ({x:g},{z:g}) = {hm[32, 32]:.1f} m; over {span:g} m square: "
              f"min {hm.min():.1f}, max {hm.max():.1f}, water level {wl:g} "
              f"({(hm < wl).mean() * 100:.0f}% under water)")
        print("5x5 grid (rows = z from -span/2 to +span/2, columns = x):")
        for j in range(0, 65, 16):
            print("  " + " ".join(f"{hm[j, i]:8.1f}" for i in range(0, 65, 16)))
        return

    if a.still:
        name, sec = a.still.rsplit("@", 1)
        s = next((s for s in spec["shots"] if s["name"] == name), None)
        if not s or not a.out:
            sys.exit("--still needs an existing SHOT name and --out file.png")
        img = r.render(s["_scene"], camera_at(s, float(sec)), float(sec), w, h, q, aa, tiles)
        write_png(img, a.out)
        print(f"wrote {a.out.resolve()} ({time.time() - t0:.1f}s)")
        return

    if a.stills:
        rows = []
        for s in spec["shots"]:
            row = []
            for frac in (0.1, 0.5, 0.9):
                lt = s["duration"] * frac
                img = r.render(s["_scene"], camera_at(s, lt), lt, w, h, q, aa, tiles)
                write_png(img, a.stills / f"{s['name']}_{int(frac * 100):02d}.png")
                row.append(img)
            rows.append(np.concatenate(row, axis=1))
            print(f"  {s['name']}", flush=True)
        write_png(np.concatenate(rows, axis=0), a.stills / "contact_sheet.png")
        print(f"wrote {(a.stills / 'contact_sheet.png').resolve()} ({time.time() - t0:.1f}s)")
        return

    if not a.out:
        sys.exit("--out file.mp4 is required")
    out_fps = fps / step
    vid = open_video(a.out, w, h, out_fps)
    frames = list(range(0, nframes, step))
    tstart = time.time()
    try:
        for n, k in enumerate(frames, 1):
            img = frame_at(r, spec, k / fps, w, h, q, aa, tiles)
            vid.stdin.write(img.tobytes())
            if n == 1 or n % 10 == 0 or n == len(frames):
                el = time.time() - tstart
                eta = el / n * (len(frames) - n)
                print(f"frame {n}/{len(frames)}  {el / n:.2f}s/frame  eta {eta / 60:.1f} min", flush=True)
    finally:
        vid.stdin.close()
        vid.wait()
    print(f"wrote {a.out.resolve()} ({(time.time() - t0) / 60:.1f} min, {w}x{h} aa{aa} q{q:g} {out_fps:g}fps)")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    try:
        main()
    except ShotError as e:
        sys.exit(f"shot list error: {e}")
