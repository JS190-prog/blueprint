"""A long render as a resumable job: stages from a JSON file, a status file with phase and ETA, a stop request, reuse of
every valid frame and clip already on disk, a SLOW warning, and a wait for an idle GPU.

    python tools/longrender.py job.json --plan          # the stages and their frames, nothing rendered
    python tools/longrender.py job.json --smoke         # the first stage's first 2 frames into a scratch folder, no finish steps
    python tools/longrender.py job.json --preflight     # every stage still to render built once without rendering, then stop
    python tools/longrender.py job.json                 # the whole job; after a crash, a reboot or a stop, run the same line again
    python tools/longrender.py job.json --stop          # ask a running job to stop after the current frame (or the running tool)
    python tools/longrender.py job.json --status        # the status file, tidied
    python -I tools/longrender.py --selftest

A 5,000-frame 1080p film is hours of Cycles on a laptop card. This is what made one finish: every stage renders only the
frames that are missing or not a valid PNG of the right size, a stage with a `clip` is skipped altogether when the clip
decodes with the right frame count, nothing is half-written (a frame is rendered into .partial/ and moved when done), the
job writes `status.json` after every frame, and one stop file ends it cleanly. It needs no scheduler: on Windows a
`schtasks /create /tn render /sc onstart /ru <you> /tr "python tools/longrender.py job.json"` (or one run by hand) is enough,
and starting the same task again after a reboot picks up where it stopped.

job.json (paths are relative to the job file; {out}, {work} and {tools} are replaced in paths, commands and env):

    {"work": "work", "out": "out", "size": [1920, 1080], "fps": 24,
     "gpu": {"wait": true, "max_util": 25, "max_mem_mb": 2048},     # start a stage only when every GPU is under both (default)
     "eta_reserve_seconds": 600,                                     # added to the ETA for preparation and encoding
     "cooling_status": ["pwsh", "-NoProfile", "-File", "cooling.ps1"],   # its output goes into the SLOW line (optional)
     "expected_total": 5218,                                         # the stages' frames must add up to this (optional)
     "retries": 2,                                                   # renderer crashes a stage survives (default 2; a stage may say its own)
     "inputs": ["script.json", "frames.json"],                       # hashed into work/inputs.json: a changed input stops the job
     "stages": [
       {"name": "tower", "count": 1234, "seconds": 7.4,              # seconds: a guess of a frame, until real ones are known
        "frames": "{out}/tower/frames", "pattern": "f_%04d.png",
        "clip": "{out}/tower/tower.mp4",                              # optional: the frames are encoded to this (crf 18)
        "command": ["blender", "-b", "--factory-startup", "--python-exit-code", "1",
                    "--python-expr", "import sys; sys.path.insert(0, r'{tools}')", "-P", "scene.py", "--", "--final"],
        "dry": ["blender", "-b", "--factory-startup", "--python-exit-code", "1", "-P", "scene.py", "--", "--dry"],
        "env": {}}],
     "finish": [{"name": "assemble", "command": ["python", "assemble.py"],
                 "skip_if_exists": "{out}/final.mp4"}],                  # skipped while newer than every stage's clip (or frames)
     "final": {"path": "{out}/final.mp4", "frames": 4749}}          # must decode with this many frames at the job's size and fps

The optional final `deliver` list gives arguments to `deliver_check.py`, for example
`"deliver": ["--preset", "web", "--seconds", "24"]`. It checks the final path after the decode check.
A failed delivery check stops the job, with details in render.log.

The scene script renders through `render_frames` of this module, from inside Blender (put the folder of this file on
Blender's path as above, `import longrender`):

    longrender.render_frames(scene, total, folder, pattern, set_frame)
        # total: the frames the scene has (stops with an error when the job says otherwise); folder and pattern: where the
        # frames go, as the stage says; set_frame(n): poses frame n (1-based). It renders only the frames the job asks for,
        # prints one `FINAL_FRAME [n, seconds]` line per frame and stops between frames when the stop file exists.

Preflight: before the first frame, every stage that is not already complete runs its `dry` command, which builds the scene
against the current inputs and exits without rendering (a few seconds each). Any failure stops the job there, before the
GPU is touched, naming every stage that failed. A scene whose own logic cannot take the lengths it is given (a card ported
from another film that expects three narration lines where this script has two) otherwise fails only when its turn comes,
hours into the night: that is what cost a presale film three and a half hours. A stage without `dry` is logged as not
checked. `--preflight` runs this check alone.

A renderer that exits with an error after saving at least one new frame is started again on the frames still missing,
after waiting for an idle GPU, up to `retries` times (a GPU driver reset or an out-of-memory crash halfway through a
night's render); one that fails before saving any frame stops the job at once, since running it again would fail the
same way.

The scene's own command line decides the rest (resolution, samples, `--final`): the job does not look inside it. Each stage
runs with BLUEPRINT_OUT={out}, PYTHONUTF8=1 and BLUEPRINT_RENDER_WORK={"total", "missing", "stop"} in its environment.

Status (work/status.json): state running | done | failed, stage, phase (checking_cache, waiting_for_gpu, rendering,
encoding, complete, assembly, stopped, error), per stage frames_done / frames_total / seconds_per_frame (the last 20) /
first_20_average, eta_seconds and eta_local, last_error, the stop request's path. The ETA counts each stage's remaining frames
at its measured seconds a frame, or at `seconds` before it has one.
SLOW: when the average of the last 20 frames of a stage passes twice the average of its first 20 (kept across restarts), the
log gets one `SLOW <stage>: <avg> vs <first> s/frame; cooling=<status>` line. On a laptop that is the cooling mode cutting
the GPU's power limit: see "Fit the card" in SKILL.md. The job does not change the cooling mode itself. With cooling already
on high, the scene itself got heavier: a glow keyed into many materials puts every face in the light tree (render-rules.md).
Only one run at a time (work/run.lock). Needs ffmpeg and ffprobe on PATH; Python 3.8+; nothing else.
"""
import argparse
import csv
import hashlib
import json
import os
import shutil
import statistics
import subprocess
import sys
import time
import traceback
from datetime import datetime, timedelta
from uuid import uuid4

HERE = os.path.dirname(os.path.abspath(__file__))
FRAME_EVENT = "FINAL_FRAME "
# RGB pictures go into the clip with the HD matrix and say so; ffmpeg's default is bt601, which shifts blues and reds (2026-12-31)
BT709 = "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p,setparams=color_primaries=bt709:color_trc=bt709:colorspace=bt709"
SLOW_FACTOR, WINDOW = 2.0, 20


class StopRequested(Exception):
    pass


# ---------------------------------------------------------------- inside Blender
def render_frames(scene, total, folder, pattern, set_frame):
    """Called in Blender by the scene script: render the frames the job asks for, each into .partial/ and then into place."""
    import bpy

    work = json.loads(os.environ["BLUEPRINT_RENDER_WORK"])
    if total != work["total"]:
        raise RuntimeError(f"{folder}: the scene has {total} frames, the job has {work['total']}")
    folder = os.path.abspath(folder)
    partial = os.path.join(folder, ".partial")
    os.makedirs(partial, exist_ok=True)
    for frame in work["missing"]:
        if os.path.exists(work["stop"]):
            break
        start = time.monotonic()
        set_frame(frame)
        name = pattern % frame
        scene.render.filepath = os.path.join(partial, name)
        bpy.ops.render.render(write_still=True)
        os.replace(os.path.join(partial, name), os.path.join(folder, name))
        print(FRAME_EVENT + json.dumps([frame, time.monotonic() - start]), flush=True)


def resume_frames(scene, folder, overwrite=False, prefix="f_"):
    """For a scene script that renders with bpy.ops.render.render(animation=True) (the houses' film.py): pick up where
    an earlier render stopped. Frames already in `folder` at this render's size are kept and skipped; a frame a crash cut
    short (or an empty placeholder of an older run) is deleted first; a folder holding frames of another size is refused,
    since a preview's frames would otherwise be kept as if they were final. overwrite=True renders every frame again."""
    os.makedirs(folder, exist_ok=True)
    pct = scene.render.resolution_percentage / 100
    size = (int(scene.render.resolution_x * pct), int(scene.render.resolution_y * pct))
    scene.render.use_overwrite = bool(overwrite)
    scene.render.use_placeholder = False
    if overwrite:
        return 0
    broken, other, kept = [], [], 0
    for name in sorted(os.listdir(folder)):
        if name.startswith(prefix) and name.endswith(".png"):
            got = png_size(os.path.join(folder, name))
            if got is None:
                broken.append(name)
            elif got != size:
                other.append(name)
            else:
                kept += 1
    if other:
        raise RuntimeError(f"{folder} holds {len(other)} frames that are not {size[0]}x{size[1]} (first {other[0]}): "
                           "render into another --out or pass --overwrite")
    for name in broken:
        os.remove(os.path.join(folder, name))
    print(f"resume: {kept} frames kept, {len(broken)} damaged removed in {folder}", flush=True)
    return len(broken)


# ---------------------------------------------------------------- files
def read_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def write_json(path, data):
    temp = path + ".tmp"
    with open(temp, "w", encoding="utf-8") as f:
        f.write(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    for attempt in range(100):
        try:
            return os.replace(temp, path)
        except PermissionError:  # Windows: someone is reading the status file this very moment
            if attempt == 99:
                raise
            time.sleep(0.02)


def capture(args, cwd=None):
    return subprocess.run([str(a) for a in args], cwd=cwd, check=True, capture_output=True, text=True, encoding="utf-8", errors="replace").stdout.strip()


def png_size(path):
    """(width, height) of a PNG whose chunks all pass their CRC and which ends with IEND; None when it is cut short or damaged."""
    import struct
    import zlib

    try:
        with open(path, "rb") as f:
            data = f.read()
    except OSError:
        return None
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        return None
    pos, size, idat = 8, None, False
    while pos + 12 <= len(data):
        n, kind = struct.unpack(">I4s", data[pos:pos + 8])
        body, crc = data[pos + 8:pos + 8 + n], data[pos + 8 + n:pos + 12 + n]
        if len(body) < n or len(crc) < 4 or zlib.crc32(kind + body) != struct.unpack(">I", crc)[0]:
            return None
        if kind == b"IHDR":
            size = struct.unpack(">II", body[:8])
        idat = idat or kind == b"IDAT"
        if kind == b"IEND":
            return size if size and idat else None
        pos += 12 + n
    return None


def valid_png(path, size):
    return png_size(path) == tuple(size)


def video_info(path):
    streams = json.loads(capture(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", path]))["streams"]
    return next(s for s in streams if s["codec_type"] == "video")


def valid_video(path, count, size, fps, *, decode=False):
    if not os.path.isfile(path):
        return False
    try:
        v = video_info(path)
        good = (v["width"], v["height"], int(v["nb_frames"]), v["r_frame_rate"]) == (size[0], size[1], count, f"{fps}/1")
        if good and decode:
            capture(["ffmpeg", "-v", "error", "-xerror", "-i", path, "-map", "0:v:0", "-f", "null", "-"])
        return good
    except (KeyError, ValueError, StopIteration, OSError, subprocess.CalledProcessError):
        return False


def now():
    return datetime.now().astimezone()


# ---------------------------------------------------------------- measuring
def gpu_stats(text):
    """The csv of `nvidia-smi --query-gpu=utilization.gpu,memory.used --format=csv` -> [(percent, MiB)] per GPU."""
    return [(int(use.strip().split()[0]), int(mem.strip().split()[0])) for use, mem in list(csv.reader(text.splitlines()))[1:]]


def gpu_idle(stats, max_util=25, max_mem=2048):
    return bool(stats) and all(use < max_util and mem <= max_mem for use, mem in stats)


class Pace:
    """The seconds a frame takes: the last 20, the first 20 (kept across restarts) and whether the run has become SLOW."""

    def __init__(self, first_samples):
        self.recent, self.first, self.slow = [], first_samples, False
        self.baseline = round(statistics.mean(first_samples), 3) if len(first_samples) >= WINDOW else None

    def add(self, elapsed):
        """-> (average of the last 20, baseline, True exactly when the run has just become slow)"""
        self.recent.append(elapsed)
        average = statistics.mean(self.recent[-WINDOW:])
        if len(self.first) < WINDOW:
            self.first.append(elapsed)
            if len(self.first) == WINDOW:
                self.baseline = round(statistics.mean(self.first), 3)
        started = False
        if self.baseline and len(self.recent) >= WINDOW and average > SLOW_FACTOR * self.baseline:
            started, self.slow = not self.slow, True
        else:
            self.slow = False
        return average, self.baseline, started


# ---------------------------------------------------------------- the job
class Job:
    def __init__(self, path, *, smoke=False):
        self.path = os.path.abspath(path)
        self.dir = os.path.dirname(self.path)
        spec = read_json(self.path)
        self.spec, self.smoke = spec, smoke
        self.size, self.fps = tuple(spec.get("size", (1920, 1080))), int(spec.get("fps", 24))
        self.work = self.resolve(spec.get("work", "work"), out="", work="")
        self.out = self.resolve(spec.get("out", "out"), out="", work=self.work)
        if smoke:
            self.work = os.path.join(self.work, f"smoke-{uuid4().hex[:8]}")
            self.out = os.path.join(self.work, "out")
        gpu = spec.get("gpu", True)
        self.gpu = {"wait": False} if gpu is False else {"wait": True, "max_util": 25, "max_mem_mb": 2048, **(gpu if isinstance(gpu, dict) else {})}
        self.stages = [self.stage(s) for s in spec["stages"]]
        names = [s["name"] for s in self.stages]
        assert len(set(names)) == len(names) and all(names), f"stage names must be unique: {names}"
        total = sum(s["count"] for s in self.stages)
        if spec.get("expected_total") is not None and total != spec["expected_total"]:
            raise RuntimeError(f"The stages have {total} frames; the job expects {spec['expected_total']}")

    def token(self, text, **extra):
        values = {"out": getattr(self, "out", ""), "work": getattr(self, "work", ""), "tools": HERE, **extra}
        for key, value in values.items():
            text = text.replace("{" + key + "}", value)
        return text

    def resolve(self, text, **extra):
        text = self.token(text, **extra)
        return os.path.normpath(text if os.path.isabs(text) else os.path.join(self.dir, text))

    def stage(self, s):
        name = s["name"]
        out = {"name": name, "count": int(s["count"]), "seconds": float(s.get("seconds", 10.0)),
               "frames": self.resolve(s["frames"]), "pattern": s.get("pattern", "f_%04d.png"),
               "clip": self.resolve(s["clip"]) if s.get("clip") else None, "crf": int(s.get("crf", 18)),
               "retries": int(s.get("retries", self.spec.get("retries", 2))),
               "env": {k: self.token(str(v)) for k, v in (s.get("env") or {}).items()}}
        fill = {"frames": out["frames"], "pattern": out["pattern"], "count": str(out["count"]), "name": name}
        out["command"] = [self.token(str(a), **fill) for a in s["command"]] if s.get("command") else None
        out["dry"] = [self.token(str(a), **fill) for a in s["dry"]] if s.get("dry") else None
        assert out["count"] > 0 and "%" in out["pattern"], s
        return out

    @property
    def status_path(self):
        return os.path.join(self.work, "status.json")


class Render:
    def __init__(self, job):
        self.job, self.stages = job, job.stages
        os.makedirs(job.work, exist_ok=True)
        self.status, self.logfile = job.status_path, os.path.join(job.work, "render.log")
        self.stop = os.path.join(job.work, f"stop-{uuid4().hex}")
        previous = read_json(self.status).get("stages", {}) if os.path.exists(self.status) else {}
        self.reserve = 0 if job.smoke else job.spec.get("eta_reserve_seconds", 600)
        self.data = {"state": "running", "stage": "starting", "phase": "starting", "pid": os.getpid(), "started_at": now().isoformat(),
                     "stop_request": self.stop, "last_error": None, "stages": {}}
        for stage in self.stages:
            samples = previous.get(stage["name"], {}).get("first_samples", [])
            self.data["stages"][stage["name"]] = {
                "frames_done": 0, "frames_total": min(stage["count"], 2) if job.smoke else stage["count"],
                "seconds_per_frame": None, "first_samples": samples,
                "first_20_average": round(statistics.mean(samples), 3) if len(samples) >= WINDOW else None}

    def log(self, message):
        with open(self.logfile, "a", encoding="utf-8") as log:
            for line in str(message).splitlines():
                log.write(f"{now().isoformat(timespec='seconds')} {line}\n")
        if self.job.smoke:
            print(message, flush=True)

    def update(self, **values):
        self.data.update(values)
        remaining = sum((item["frames_total"] - item["frames_done"]) * (item["seconds_per_frame"] or stage["seconds"])
                        for stage in self.stages for item in [self.data["stages"][stage["name"]]])
        if self.data["state"] in ("done", "failed"):
            self.data.update(eta_seconds=None, eta_local=None)
        else:
            remaining += self.reserve
            self.data.update(eta_seconds=round(remaining), eta_local=(now() + timedelta(seconds=remaining)).isoformat(timespec="seconds"))
        write_json(self.status, self.data)

    def check_stop(self):
        if os.path.exists(self.stop):
            raise StopRequested("Stop requested; validated outputs are retained")

    def gpu_wait(self):
        g = self.job.gpu
        if not g["wait"]:
            return
        while True:
            self.check_stop()
            try:
                stats = gpu_stats(capture(["nvidia-smi", "--query-gpu=utilization.gpu,memory.used", "--format=csv"]))
            except FileNotFoundError:
                self.log("nvidia-smi not found: not waiting for an idle GPU")
                return
            if not stats:
                raise RuntimeError("nvidia-smi reported no GPU")
            if gpu_idle(stats, g["max_util"], g["max_mem_mb"]):
                self.log(f"GPU available {stats}")
                return
            self.log(f"GPU busy {stats}; retry in 10 s")
            time.sleep(10)

    def run(self, args, *, cwd=None, env=None, frame_done=None):
        self.check_stop()
        self.log(subprocess.list2cmdline([str(a) for a in args]))
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        with subprocess.Popen([str(a) for a in args], cwd=cwd or self.job.dir, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              text=True, encoding="utf-8", errors="replace", creationflags=flags) as proc:
            for line in proc.stdout:
                if frame_done and line.startswith(FRAME_EVENT):
                    frame_done(*json.loads(line[len(FRAME_EVENT):]))
                else:
                    self.log(line.rstrip())
            code = proc.wait()
        self.check_stop()
        return code

    def checked(self, args, **kwargs):
        code = self.run(args, **kwargs)
        if code:
            raise RuntimeError(f"{args[0]} exited {code}; see {self.logfile}")

    def cooling(self):
        cmd = self.job.spec.get("cooling_status")
        if not cmd:
            script = os.path.join(os.path.expanduser("~"), ".blueprint", "cooling_mode.ps1")
            cmd = ["pwsh", "-NoProfile", "-File", script] if os.path.exists(script) else None
        if not cmd:
            return "not configured"
        try:
            return capture([self.job.token(str(a)) for a in cmd], cwd=self.job.dir)
        except (OSError, subprocess.CalledProcessError) as exc:
            return f"status unavailable ({exc})"

    def preflight(self):
        """Run the `dry` command of every stage not yet complete, all of them, and fail naming those that exited non-zero."""
        job, bad = self.job, []
        self.update(stage="preflight", phase="preflight")
        for stage in job.stages:
            name, count = stage["name"], self.data["stages"][stage["name"]]["frames_total"]
            if stage["clip"] and valid_video(stage["clip"], count, job.size, job.fps) or \
                    all(valid_png(os.path.join(stage["frames"], stage["pattern"] % i), job.size) for i in range(1, count + 1)):
                continue
            if not stage["dry"]:
                self.log(f"preflight {name}: no dry command, not checked")
                continue
            code = self.run(stage["dry"], env=dict(os.environ, BLUEPRINT_OUT=job.out, PYTHONUTF8="1", **stage["env"]))
            self.log(f"preflight {name}: {'ok' if not code else f'exited {code}'}")
            if code:
                bad.append(name)
        if bad:
            raise RuntimeError(f"preflight failed: {', '.join(bad)}; see {self.logfile}")

    def render(self, stage):
        job, name = self.job, stage["name"]
        self.check_stop()
        item = self.data["stages"][name]
        count = item["frames_total"]
        self.update(stage=name, phase="checking_cache")
        if stage["clip"] and valid_video(stage["clip"], count, job.size, job.fps, decode=True):
            item["frames_done"] = count
            self.log(f"{name}: reused valid clip ({count} frames)")
            self.update()
            return
        missing = [i for i in range(1, count + 1) if not valid_png(os.path.join(stage["frames"], stage["pattern"] % i), job.size)]
        item["frames_done"] = count - len(missing)
        self.log(f"{name}: {count - len(missing)} valid frames reused, {len(missing)} to render")
        self.update(phase="waiting_for_gpu" if missing else "frames_ready")
        pace = Pace(item["first_samples"])

        def saved(frame, elapsed):
            item["frames_done"] += 1
            average, baseline, slow = pace.add(elapsed)
            item["seconds_per_frame"] = round(average, 3)
            if baseline and item["first_20_average"] != baseline:
                item["first_20_average"] = baseline
                self.log(f"{name}: first 20 averaged {baseline:.3f} s/frame")
            if slow:
                self.log(f"SLOW {name}: {average:.3f} vs {baseline:.3f} s/frame; cooling={self.cooling()}"
                         "; if cooling is high, count emitters (references/render-rules.md)")
            self.log(f"{name}: frame {frame} saved in {elapsed:.3f} s; {item['frames_done']}/{count}")
            self.update()

        if missing:
            if not stage["command"]:
                raise RuntimeError(f"{name}: {len(missing)} frames are missing and the stage has no command")
            for attempt in range(stage["retries"] + 1):
                self.gpu_wait()
                self.update(phase="rendering")
                env = dict(os.environ, BLUEPRINT_OUT=job.out, PYTHONUTF8="1", **stage["env"],
                           BLUEPRINT_RENDER_WORK=json.dumps({"total": stage["count"], "missing": missing, "stop": self.stop}))
                before = item["frames_done"]
                code = self.run(stage["command"], env=env, frame_done=saved)
                if not code:
                    break
                new = item["frames_done"] - before
                if not new or attempt == stage["retries"]:
                    why = "before saving a frame" if not new else f"after {attempt} retries"
                    raise RuntimeError(f"{name}: {stage['command'][0]} exited {code} {why}; see {self.logfile}")
                missing = [i for i in missing if not valid_png(os.path.join(stage["frames"], stage["pattern"] % i), job.size)]
                item["frames_done"] = count - len(missing)
                self.log(f"{name}: renderer exited {code} after {new} new frames; retry {attempt + 1}/{stage['retries']} on {len(missing)}")
                self.update()
            for index in missing:
                if not valid_png(os.path.join(stage["frames"], stage["pattern"] % index), job.size):
                    raise RuntimeError(f"{name}: missing or invalid PNG {index}")
            if item["frames_done"] != count:
                raise RuntimeError(f"{name}: the renderer did not report all saved frames")
        if stage["clip"]:
            self.update(phase="encoding")
            partial = os.path.splitext(stage["clip"])[0] + ".partial.mp4"
            os.makedirs(os.path.dirname(stage["clip"]), exist_ok=True)
            self.checked(["ffmpeg", "-y", "-v", "error", "-framerate", str(job.fps), "-i", os.path.join(stage["frames"], stage["pattern"]),
                          "-frames:v", str(count), "-vf", BT709, "-c:v", "libx264", "-crf", str(stage["crf"]), partial])
            if not valid_video(partial, count, job.size, job.fps):
                raise RuntimeError(f"Invalid encoded clip: {partial}")
            os.replace(partial, stage["clip"])
        self.update(phase="complete")

    def finish(self):
        job = self.job
        # a stage's clip, or its frames when it has none: a finish output older than any of them is made again
        newest = max(os.path.getmtime(p) for s in job.stages
                     for p in ([s["clip"]] if s["clip"] else [os.path.join(s["frames"], s["pattern"] % i) for i in range(1, s["count"] + 1)]))
        for step in job.spec.get("finish", []):
            self.check_stop()
            skip = step.get("skip_if_exists")
            if skip and os.path.exists(job.resolve(skip)) and os.path.getmtime(job.resolve(skip)) >= newest:
                self.log(f"{step['name']}: skipped, {skip} is newer than every stage")
                continue
            self.update(stage=step["name"], phase="running")
            self.checked([job.token(str(a)) for a in step["command"]])
        final = job.spec.get("final")
        if final:
            self.update(stage="verification", phase="checking")
            path = job.resolve(final["path"])
            size = tuple(final.get("size", job.size))
            if not valid_video(path, final["frames"], size, final.get("fps", job.fps), decode=True):
                raise RuntimeError(f"{path} is not a valid {final['frames']}-frame {size[0]}x{size[1]} video")
            checks = {"final": path, "frames": final["frames"]}
            if "deliver" in final:
                args = final["deliver"]
                if not isinstance(args, list) or not all(isinstance(arg, str) for arg in args):
                    raise RuntimeError(f"deliver_check.py expects final.deliver to be a list of argument strings; see {self.logfile}")
                code = self.run([sys.executable, os.path.join(HERE, "deliver_check.py"),
                                 *[job.token(arg) for arg in args], "--", path])
                checks["deliver"] = f"failed (exit {code})" if code else "pass"
                if code:
                    self.update(checks=checks)
                    raise RuntimeError(f"deliver_check.py exited {code}; see {self.logfile}")
            self.update(checks=checks)


def bind_inputs(job):
    """Hash the inputs into work/inputs.json: a job whose script or frame file changed since this folder began is refused."""
    names = job.spec.get("inputs")
    if not names:
        return
    receipt, inputs = os.path.join(job.work, "inputs.json"), {}
    for name in names:
        with open(job.resolve(name), "rb") as stream:
            inputs[name] = hashlib.sha256(stream.read()).hexdigest()
    if os.path.exists(receipt):
        if read_json(receipt) != inputs:
            raise RuntimeError("The inputs changed since this work folder was created; use a new work folder or delete inputs.json")
    else:
        write_json(receipt, inputs)


def lock(path):
    """An exclusive lock on a file for as long as the process runs; None when another run holds it."""
    stream = open(path, "a+b")
    try:
        if os.name == "nt":
            import msvcrt

            stream.seek(0)
            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        stream.close()
        return None
    return stream


def keep_awake(render):
    """Keep automatic idle sleep from suspending an unattended job (Windows; dropped when the process exits)."""
    if os.name == "nt":
        import ctypes

        if not ctypes.windll.kernel32.SetThreadExecutionState(0x80000001):
            render.log("WARNING: could not request system wakefulness")


def run_job(job, preflight_only=False):
    os.makedirs(job.work, exist_ok=True)
    held = lock(os.path.join(job.work, "run.lock"))
    if held is None:
        print("another run holds work/run.lock", file=sys.stderr)
        return 2
    with held:
        render = Render(job)
        for old in os.listdir(job.work):
            if old.startswith("stop-"):
                os.remove(os.path.join(job.work, old))  # a stop request of an earlier run must not stop this one
        try:
            render.update()
            render.log(f"RUN pid={os.getpid()} output={job.out}")
            if not job.smoke:
                keep_awake(render)
            bind_inputs(job)
            if not job.smoke:
                render.preflight()
            if preflight_only:
                if "deliver" in (job.spec.get("final") or {}):
                    render.log("deliver_check.py is scheduled after final video verification")
                render.update(state="done", stage="preflight", phase="complete")
                render.log("PREFLIGHT OK")
                return 0
            for stage in job.stages:
                render.render(stage)
            if not job.smoke:
                render.finish()
            render.update(state="done", stage="done", phase="complete")
            render.log("DONE")
        except Exception as exc:
            render.log(traceback.format_exc())
            render.update(state="failed", phase="stopped" if isinstance(exc, StopRequested) else "error", last_error=str(exc))
            return 1
    return 0


def request_stop(job):
    state = read_json(job.status_path)
    if state["state"] != "running":
        sys.exit(f"render state is {state['state']}")
    request = state["stop_request"]
    if os.path.dirname(os.path.abspath(request)) != job.work or not os.path.basename(request).startswith("stop-"):
        sys.exit("unexpected stop request path")
    open(request, "a").close()
    print(request)


# ---------------------------------------------------------------- selftest
def _png_bytes(width, height, grey=90):
    import struct
    import zlib

    def chunk(kind, body):
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))

    raw = b"".join(b"\x00" + bytes([grey]) * width for _ in range(height))
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")


FAKE_RENDERER = '''
import os, sys, time, types
sys.path.insert(0, {tools!r})
import longrender
folder, count, delay, size = sys.argv[1], int(sys.argv[2]), float(sys.argv[3]), [int(v) for v in sys.argv[4].split("x")]
crash_after, marker = (int(sys.argv[5]), sys.argv[6]) if len(sys.argv) > 6 else (None, None)
calls = [0]
def set_frame(n):
    calls[0] += 1
    if crash_after is not None and calls[0] > crash_after and (marker == "always" or not os.path.exists(marker)):
        if marker != "always":
            open(marker, "w").close()
        os._exit(3)  # a crash: no clean exit, the frame being rendered is lost
    time.sleep(delay)
scene = types.SimpleNamespace(render=types.SimpleNamespace(filepath=""))
def render(write_still=True):
    open(scene.render.filepath, "wb").write(longrender._png_bytes(*size))
sys.modules["bpy"] = types.SimpleNamespace(ops=types.SimpleNamespace(render=types.SimpleNamespace(render=render)))
longrender.render_frames(scene, count, folder, "f_%04d.png", set_frame)
'''


def selftest():
    import tempfile

    # the PNG check refuses a cut-short file and a wrong size
    good = _png_bytes(64, 36)
    with tempfile.TemporaryDirectory() as tmp:
        p = os.path.join(tmp, "a.png")
        open(p, "wb").write(good)
        assert valid_png(p, (64, 36)) and not valid_png(p, (64, 35))
        open(p, "wb").write(good[:-20])
        assert not valid_png(p, (64, 36))
        open(p, "wb").write(good[:30] + b"\x00" + good[31:])
        assert not valid_png(p, (64, 36)) and not valid_png(os.path.join(tmp, "none.png"), (64, 36))
    # resume_frames: a cut-short frame and an empty placeholder go, whole frames stay, a preview's frames are refused
    import types

    with tempfile.TemporaryDirectory() as tmp:
        scene = types.SimpleNamespace(render=types.SimpleNamespace(resolution_x=128, resolution_y=72, resolution_percentage=50,
                                                                   use_overwrite=True, use_placeholder=True))
        for name, data in (("f_0001.png", good), ("f_0002.png", good[:-20]), ("f_0003.png", b""), ("still_1.png", b"")):
            open(os.path.join(tmp, name), "wb").write(data)
        assert resume_frames(scene, tmp) == 2 and sorted(os.listdir(tmp)) == ["f_0001.png", "still_1.png"]
        assert scene.render.use_overwrite is False and scene.render.use_placeholder is False
        scene.render.resolution_percentage = 100
        try:
            resume_frames(scene, tmp)
            raise AssertionError("a folder of other-size frames must be refused")
        except RuntimeError as exc:
            assert "not 128x72" in str(exc)
        assert resume_frames(scene, tmp, overwrite=True) == 0 and scene.render.use_overwrite is True and os.path.exists(os.path.join(tmp, "f_0001.png"))
    # nvidia-smi's csv, and what counts as idle
    text = "utilization.gpu [%], memory.used [MiB]\n3 %, 700 MiB\n"
    assert gpu_stats(text) == [(3, 700)] and gpu_idle(gpu_stats(text)) and not gpu_idle([(30, 100)]) and not gpu_idle([(0, 4000)]) and not gpu_idle([])
    # SLOW: the last 20 averaging over twice the first 20 says so once, and again after it recovers
    pace, events = Pace([]), []
    for k in range(80):
        elapsed = 1.0 if k < 20 else 2.6 if k < 50 else 1.0
        events.append(pace.add(elapsed)[2])
    assert pace.baseline == 1.0 and events.count(True) == 1 and events.index(True) >= 20, events
    assert sum(events[50:]) == 0
    saved_first = Pace([1.0] * 20)  # a restart keeps the baseline
    assert saved_first.baseline == 1.0 and saved_first.add(1.0)[2] is False

    with tempfile.TemporaryDirectory() as tmp:
        fake = os.path.join(tmp, "fake.py")
        open(fake, "w").write(FAKE_RENDERER.format(tools=HERE))
        py = sys.executable

        def spec(delay, a_count=6, b_count=5, b_dry=0):
            return {"work": "work", "out": "out", "size": [64, 36], "fps": 24, "gpu": False, "eta_reserve_seconds": 5, "expected_total": a_count + b_count,
                    "inputs": ["input.txt"],
                    "stages": [{"name": "a", "count": a_count, "seconds": 1.0, "frames": "{out}/a/frames", "clip": "{out}/a/a.mp4",
                                "command": [py, "-I", fake, "{frames}", "{count}", str(delay), "64x36"]},
                               {"name": "b", "count": b_count, "seconds": 1.0, "frames": "{out}/b/frames",
                                "command": [py, "-I", fake, "{frames}", "{count}", str(delay), "64x36"],
                                "dry": [py, "-c", f"import sys; sys.exit({b_dry})"]}],
                    "finish": [{"name": "copy", "command": [py, "-c", "import shutil; shutil.copy(r'{out}/a/a.mp4', r'{out}/final.mp4')"], "skip_if_exists": "{out}/final.mp4"}],
                    "final": {"path": "{out}/final.mp4", "frames": a_count}}

        def write(delay, **kw):
            open(os.path.join(tmp, "input.txt"), "a").close()
            json.dump(spec(delay, **kw), open(os.path.join(tmp, "job.json"), "w"))
            return os.path.join(tmp, "job.json")

        job_path = write(0.0)
        tool = os.path.abspath(__file__)

        def cli(*args):
            return subprocess.run([py, "-I", tool, job_path, *args], capture_output=True, text=True, encoding="utf-8", errors="replace")

        plan = cli("--plan")
        assert plan.returncode == 0 and "a" in plan.stdout and "Render frames 11;" in plan.stdout, plan
        # preflight: a stage whose dry build fails stops the job before any frame of any stage; --preflight alone renders nothing
        job_path = write(0.0, b_dry=3)
        r = cli()
        st = read_json(os.path.join(tmp, "work", "status.json"))
        assert r.returncode == 1 and "preflight failed: b" in st["last_error"] and not os.path.exists(os.path.join(tmp, "out", "a", "frames")), (st, r.stdout)
        log0 = open(os.path.join(tmp, "work", "render.log"), encoding="utf-8").read()
        assert "preflight a: no dry command, not checked" in log0 and "preflight b: exited 3" in log0, log0[-800:]
        job_path = write(0.0)
        r = cli("--preflight")
        log0 = open(os.path.join(tmp, "work", "render.log"), encoding="utf-8").read()
        assert r.returncode == 0 and "preflight b: ok" in log0 and "PREFLIGHT OK" in log0 and not os.path.exists(os.path.join(tmp, "out", "a", "frames")), log0[-800:]
        shutil.rmtree(os.path.join(tmp, "work"))
        r = cli()
        assert r.returncode == 0, (r.stdout, r.stderr, open(os.path.join(tmp, "work", "render.log")).read()[-1500:])
        st = read_json(os.path.join(tmp, "work", "status.json"))
        assert st["state"] == "done" and st["phase"] == "complete" and st["eta_seconds"] is None and st["stages"]["a"]["frames_done"] == 6 \
            and st["stages"]["b"]["frames_done"] == 5 and st["checks"]["frames"] == 6 and "deliver" not in st["checks"], st
        tags = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v", "-show_entries", "stream=color_space,color_transfer", "-of", "csv=p=0",
                               os.path.join(tmp, "out", "a", "a.mp4")], capture_output=True, text=True).stdout.strip()
        assert tags == "bt709,bt709", tags
        log = open(os.path.join(tmp, "work", "render.log"), encoding="utf-8").read()
        assert "a: frame 6 saved" in log and "reused" not in log.replace("valid frames reused", "")
        # a second run renders nothing; a lost and a damaged frame are the only ones rendered again, and the final made
        # before them is made again
        os.remove(os.path.join(tmp, "out", "b", "frames", "f_0003.png"))
        damaged = os.path.join(tmp, "out", "b", "frames", "f_0004.png")
        open(damaged, "wb").write(good[:40])
        assert cli().returncode == 0
        log2 = open(os.path.join(tmp, "work", "render.log"), encoding="utf-8").read()[len(log):]
        assert "a: reused valid clip (6 frames)" in log2 and "b: 3 valid frames reused, 2 to render" in log2, log2
        assert "b: frame 3 saved" in log2 and "b: frame 4 saved" in log2 and "b: frame 1 saved" not in log2 and "a: frame" not in log2, log2
        assert "copy: skipped" not in log2, log2
        # The same video passes with silent delivery allowed and fails when audio is required.
        data = read_json(job_path)
        args = ["--preset", "preview", "--seconds", "0.25"]
        data["final"]["deliver"] = args + ["--silent-ok"]
        write_json(job_path, data)
        assert "deliver_check.py" in cli("--plan").stdout
        r = cli()
        st = read_json(os.path.join(tmp, "work", "status.json"))
        assert r.returncode == 0 and st["state"] == "done" and st["last_error"] is None and st["checks"]["deliver"] == "pass", st
        log3 = open(os.path.join(tmp, "work", "render.log"), encoding="utf-8").read()[len(log) + len(log2):]
        assert "copy: skipped, {out}/final.mp4 is newer than every stage" in log3, log3  # nothing rendered again since
        data["final"]["deliver"] = args
        write_json(job_path, data)
        r = cli()
        st = read_json(os.path.join(tmp, "work", "status.json"))
        logfile = os.path.join(tmp, "work", "render.log")
        assert r.returncode == 1 and st["state"] == "failed" and st["checks"]["deliver"] == "failed (exit 1)", st
        assert st["last_error"] == f"deliver_check.py exited 1; see {logfile}", st
        with open(logfile, encoding="utf-8") as output:
            assert "No audio stream" in output.read()
        data["final"]["deliver"] = ["--preset", "invalid"]
        write_json(job_path, data)
        r = cli()
        st = read_json(os.path.join(tmp, "work", "status.json"))
        assert r.returncode == 1 and st["state"] == "failed" and st["checks"]["deliver"] == "failed (exit 2)", st
        assert st["last_error"] == f"deliver_check.py exited 2; see {logfile}", st
        # a changed input is refused
        open(os.path.join(tmp, "input.txt"), "w").write("changed")
        bad = cli()
        assert bad.returncode == 1 and "inputs changed" in read_json(os.path.join(tmp, "work", "status.json"))["last_error"]
        os.remove(os.path.join(tmp, "work", "inputs.json"))
        # a smoke run renders two frames somewhere else
        smoke = cli("--smoke")
        assert smoke.returncode == 0 and "frame 2 saved" in smoke.stdout and not os.path.exists(os.path.join(tmp, "out", "a", "frames", "f_0007.png")), smoke
        # a job that is stopped keeps its frames, says so, and the same line again finishes it
        shutil.rmtree(os.path.join(tmp, "out"))
        shutil.rmtree(os.path.join(tmp, "work"))
        job_path = write(0.15, a_count=40, b_count=3)
        proc = subprocess.Popen([py, "-I", tool, job_path], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        status = os.path.join(tmp, "work", "status.json")
        for _ in range(100):
            time.sleep(0.1)
            try:
                if read_json(status)["stages"]["a"]["frames_done"] >= 3:
                    break
            except (OSError, ValueError, KeyError):
                pass
        assert cli("--stop").returncode == 0
        proc.wait(timeout=60)
        st = read_json(status)
        done = st["stages"]["a"]["frames_done"]
        assert st["state"] == "failed" and st["phase"] == "stopped" and 3 <= done < 40, (st, proc.stdout.read(), proc.returncode)
        have = sum(valid_png(os.path.join(tmp, "out", "a", "frames", f"f_{i:04d}.png"), (64, 36)) for i in range(1, 41))
        assert have == done, (have, done)
        assert cli("--stop").returncode != 0  # nothing running
        json.dump(spec(0.0, 40, 3), open(job_path, "w"))
        assert cli().returncode == 0 and read_json(status)["state"] == "done"
        assert len(read_json(status)["stages"]["a"]["first_samples"]) >= 3  # the pace of the first run was kept
        # a renderer that crashes halfway is started again on what is missing; one that crashes at once is not retried
        def crash_job(after, marker, retries=2):
            shutil.rmtree(os.path.join(tmp, "out"), ignore_errors=True)
            shutil.rmtree(os.path.join(tmp, "work"), ignore_errors=True)
            data = spec(0.0, 6, 3)
            data.pop("finish"), data.pop("final")
            data["retries"] = retries
            data["stages"][0]["command"] += [str(after), marker]
            json.dump(data, open(job_path, "w"))
            return cli(), open(os.path.join(tmp, "work", "render.log"), encoding="utf-8").read()
        r, log3 = crash_job(2, os.path.join(tmp, "crashed-once"))
        assert r.returncode == 0 and "a: renderer exited 3 after 2 new frames; retry 1/2 on 4" in log3, log3[-1500:]
        assert read_json(status)["stages"]["a"]["frames_done"] == 6 and read_json(status)["state"] == "done"
        r, log4 = crash_job(0, "always")
        assert r.returncode == 1 and "retry" not in log4 and "before saving a frame" in read_json(status)["last_error"], log4[-800:]
        r, log5 = crash_job(1, "always", retries=1)  # one frame each time: two attempts, then it gives up
        assert r.returncode == 1 and log5.count("retry 1/1") == 1 and "after 1 retries" in read_json(status)["last_error"], log5[-800:]
    print("longrender selftest ok")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("job", nargs="?", help="the job JSON file")
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--plan", action="store_true", help="print the stages and what is already valid, render nothing")
    mode.add_argument("--smoke", action="store_true", help="the first stage's first 2 frames into a scratch folder")
    mode.add_argument("--preflight", action="store_true", help="build every stage still to render without rendering, then stop")
    mode.add_argument("--stop", action="store_true", help="ask the running job to stop")
    mode.add_argument("--status", action="store_true", help="print the status file")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest or a.job == "selftest":
        return selftest()
    if not a.job:
        ap.error("give the job file or --selftest")
    job = Job(a.job, smoke=a.smoke)
    if a.stop:
        return request_stop(job)
    if a.status:
        st = read_json(job.status_path)
        print(json.dumps({k: st.get(k) for k in ("state", "stage", "phase", "eta_local", "eta_seconds", "last_error")}, indent=1))
        for name, item in st["stages"].items():
            print(f"{name:14} {item['frames_done']:5}/{item['frames_total']:<5} {item['seconds_per_frame']} s/frame")
        return 0
    if a.plan:
        for s in job.stages:
            valid = sum(valid_png(os.path.join(s["frames"], s["pattern"] % i), job.size) for i in range(1, s["count"] + 1))
            print(f"{s['name']:14} {s['count']:5}  {valid:5} valid  {os.path.relpath(s['frames'], job.dir)}")
        print(f"Render frames {sum(s['count'] for s in job.stages):,}; {len(job.stages)} stages; {job.size[0]}x{job.size[1]} at {job.fps} fps")
        if "deliver" in (job.spec.get("final") or {}):
            print("deliver_check.py runs after final video verification")
        return 0
    if a.smoke:
        job.stages = [dict(job.stages[0], clip=None)]  # a smoke run never writes a clip, wherever the job says it goes
    sys.exit(run_job(job, preflight_only=a.preflight))


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    main()
