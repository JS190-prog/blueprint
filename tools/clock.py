"""One clock for a narrated film: the spoken sentence decides how long its scene is.

A film that is cut to its narration has to be built backwards: speak every sentence, tidy the takes, measure them, write
the length of every scene in frames into one file, render each scene to exactly that length, and let the assembler refuse
any clip whose frame count differs. A clip is never stretched or frozen to fit a sentence (a first cut that did so had
27.8% still frames; see tools/stillness.py). When a sentence changes the order is: narration, `frames` file, render only
the scenes whose length changed, assemble.

    python tools/clock.py frames script.json --voice voice/ --out frames.json [--reading reading.json] [--fps 24]
    python tools/clock.py check frames.json s01=scene_s01.mp4 s02=frames/%04d.png ...
    python tools/clock.py tidy take.wav tidy.wav --say "The sentence, as it is spoken."
    python tools/clock.py level tidy.wav                  # the ffmpeg filter that brings a mono voice to -14 LUFS in stereo
    python -I tools/clock.py --selftest

script.json: {"scenes": [{"id": "s01", "part": "intro", "say": "..."}, ...], "sets": {"short1": ["...", "..."]}}.
`part` is optional; where it changes (and after the last scene) the scene gets REST more silence. `sets` are lists of
lines that are not scenes (the lines of a vertical short): each gets only the GAP.
The takes (mono 16-bit wavs from the local voice, tools/voice.py) are in --voice, each named by what is spoken: the first
8 hex digits of the sha1 of the line as it is read, `<8 hex>.wav`. An edited sentence is spoken again, a moved one is not.
The tidied takes go to --tidy (default: `tidy/` next to --out) and are made again when the take or this tool is newer.

frames.json: {"fps": 24, "scenes": {id: frames}, "sets": {name: [frames, ...]}}; it is only rewritten when the numbers
change, so an untouched file tells the scenes that nothing changed.

Reading overrides (--reading): {"84T": "eighty-four tee"}: the text the voice is given, where the converter would read a word
wrongly. Captions keep the written form, and the take is named by the spoken form.

What tidy does to a take (the numbers are the finished project's and are the defaults, every one an option):
  * trims the silence round the words and keeps LEAD 0.04 s before and TAIL 0.09 s after;
  * cuts what follows the last clear sound of the voice once it has died away for 60 ms (a breath after the sentence);
  * shortens every pause inside to at most PAUSE 0.30 s at a comma and STOP 0.45 s between two sentences of one line
    (the longest pauses of the line, as many as it has sentence stops, get STOP);
  * fades the ends (5 ms in, 30 ms out, 60 ms when the take stopped before the voice had died away).
GAP 0.25 s of silence follows every line, REST 0.25 s more before a new part.
Voice levels use one fixed gain, never loudnorm, which would pump in the pauses.

Plain Python with numpy for tidy; ffprobe and ffmpeg (FFMPEG / FFPROBE override the names) for lengths and loudness.
"""
import argparse
import hashlib
import itertools
import json
import os
import re
import subprocess
import sys
import wave

FF = os.environ.get("FFMPEG", "ffmpeg")
FP = os.environ.get("FFPROBE", "ffprobe")
FPS = 24
GAP, REST = 0.25, 0.25  # seconds of silence after a line, and how much more before a new part
LEAD, TAIL = 0.04, 0.09  # kept of a voice file's own silence before and after the words
PAUSE, STOP = 0.30, 0.45  # the longest pause at a comma, and between two sentences of one line
VOICE_LUFS = -14.0


def run(argv, **kw):
    r = subprocess.run(argv, capture_output=True, text=True, encoding="utf-8", errors="replace", **kw)
    if r.returncode:
        raise RuntimeError(" ".join(map(str, argv[:4])) + "\n" + r.stderr[-1500:])
    return r.stdout


# ---------------------------------------------------------------- reading and takes
def read(say, reading=None):
    """The line as the voice is given it."""
    for a, b in (reading or {}).items():
        say = say.replace(a, b)
    return say


def take_of(say, voice, reading=None):
    """The take file of a line, named by what is spoken."""
    return os.path.join(voice, hashlib.sha1(read(say, reading).encode("utf-8")).hexdigest()[:8] + ".wav")


def length(path):
    """Seconds of a file; a wav is read from its header, anything else by ffprobe."""
    if path.lower().endswith(".wav"):
        try:
            with wave.open(path) as f:
                return f.getnframes() / f.getframerate()
        except wave.Error:
            pass
    return float(run([FP, "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path]))


# ---------------------------------------------------------------- tidy
def glue(a, b, join):
    import numpy as np

    if not len(a):
        return b.copy()
    u = np.linspace(0, 1, join)
    return np.concatenate((a[:-join], a[-join:] * (1 - u) + b[:join] * u, b[join:]))


def tidy(src, dst, say, *, lead=LEAD, tail=TAIL, pause=PAUSE, stop=STOP):
    """Trim the silence round the words, shorten the long pauses inside and fade the ends: some takes stop before the voice has died away."""
    import numpy as np

    with wave.open(src) as f:
        sr, x = f.getframerate(), np.frombuffer(f.readframes(f.getnframes()), np.int16).astype(np.float64)
        assert f.getnchannels() == 1 and f.getsampwidth() == 2, src
    n = sr // 100
    level = 20 * np.log10(np.sqrt((x[:len(x) // n * n].reshape(-1, n) ** 2).mean(1)) + 1e-3)
    loud = level > np.percentile(level, 95) - 35
    last = quiet = np.where(level > np.percentile(level, 95) - 20)[0][-1]  # the last clear sound of the voice
    while last < len(loud) and last - quiet < 6:  # it dies away until 60 ms are quiet; what comes after that is a breath
        quiet = last if loud[last] else quiet
        last += 1
    loud[quiet + 1:] = False
    on = np.where(loud)[0]
    holes, k = [], on[0]
    while k <= on[-1]:
        q = k
        while not loud[q]:
            q += 1
        if q > k:
            holes.append((k * n, q * n))
        k = max(q, k) + 1
    stops = len(re.findall(r"[.?!] ", say))
    longest = sorted(holes, key=lambda h: h[0] - h[1])[:stops]
    pos, out, join = max(0, int(on[0] * n - lead * sr)), np.zeros(0), int(0.006 * sr)
    for p, q in holes:
        keep = int((stop if (p, q) in longest else pause) * sr)
        if q - p > keep + 2 * join:
            out = glue(out, x[pos:p + keep // 2 + join], join)
            pos = q - (keep - keep // 2)
    end = int((on[-1] + 1) * n + tail * sr)
    out = glue(out, x[pos:min(end, len(x))], join)
    for size, side in ((int(0.005 * sr), slice(None, None)), (int((0.06 if end > len(x) else 0.03) * sr), slice(None, None, -1))):
        out[side][:size] *= 0.5 - 0.5 * np.cos(np.pi * np.arange(size) / size)
    out = np.concatenate((out, np.zeros(max(0, end - len(x)))))
    os.makedirs(os.path.dirname(os.path.abspath(dst)), exist_ok=True)
    with wave.open(dst + ".tmp", "wb") as f:
        f.setparams((1, 2, sr, 0, "NONE", ""))
        f.writeframes(np.clip(np.round(out), -32768, 32767).astype(np.int16).tobytes())
    os.replace(dst + ".tmp", dst)


# ---------------------------------------------------------------- the frames file
class Clock:
    def __init__(self, script, voice, tidy_dir, reading=None, fps=FPS, gap=GAP, rest=REST, **tidy_options):
        self.script, self.voice, self.tidy_dir, self.reading = script, voice, tidy_dir, reading or {}
        self.fps, self.gap, self.rest, self.options = fps, gap, rest, tidy_options

    def wav_of(self, say):
        """The line with its pauses made even."""
        take = take_of(say, self.voice, self.reading)
        if not os.path.exists(take):
            raise FileNotFoundError(f"not spoken yet: {say!r} (expected {take})")
        out = os.path.join(self.tidy_dir, os.path.basename(take))
        if not os.path.exists(out) or os.path.getmtime(out) < max(os.path.getmtime(take), os.path.getmtime(__file__)):
            tidy(take, out, say, **self.options)
        return out

    def frames(self):
        """{"fps", "scenes": {id: frames}, "sets": {name: [frames]}}: how long every line is. The scenes are rendered to these lengths."""
        scenes = self.script["scenes"]
        out = {"fps": self.fps, "scenes": {}, "sets": {}}
        for s, then in zip(scenes, scenes[1:] + [None]):
            assert s["id"] not in out["scenes"], f"two scenes are called {s['id']}"
            rest = self.rest if then is None or then.get("part") != s.get("part") else 0.0
            out["scenes"][s["id"]] = round((length(self.wav_of(s["say"])) + self.gap + rest) * self.fps)
        for name, lines in self.script.get("sets", {}).items():
            out["sets"][name] = [round((length(self.wav_of(x)) + self.gap) * self.fps) for x in lines]
        return out


def write_if_changed(path, data):
    """True when the file was written; an untouched file tells the scenes that nothing changed."""
    old = None
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            old = json.load(f)
    if data == old:
        return False
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1, ensure_ascii=False)
    return True


# ---------------------------------------------------------------- the assembler's refusal
def frame_count(path):
    """Frames of a clip (ffprobe) or of a numbered still sequence (a path with %04d: the files of its folder with that extension)."""
    if "%" in path:
        folder, ext = os.path.dirname(path) or ".", os.path.splitext(path)[1]
        return len([x for x in os.listdir(folder) if x.endswith(ext)])
    out = run([FP, "-v", "error", "-select_streams", "v:0", "-count_packets", "-show_entries", "stream=nb_read_packets", "-of", "csv=p=0", path])
    return int(out.strip().strip(","))


def refuse_unless_equal(frames, clips):
    """frames: the frames.json data; clips: {scene id: path}. Raises with every difference when a clip's frame count is not the scene's."""
    bad = []
    for sid, path in clips.items():
        want = frames["scenes"].get(sid)
        if want is None:
            bad.append(f"{sid}: not in the frames file")
            continue
        have = frame_count(path)
        if have != want:
            bad.append(f"{sid}: {path} has {have} frames, the line needs {want}: render it again, never stretch it")
    if bad:
        raise AssertionError("\n".join(bad))


# ---------------------------------------------------------------- levels
def loudness(path):
    """Integrated loudness in LUFS (ebur128)."""
    esc = path.replace(os.sep, "/").replace(":", chr(92) + ":")
    text = run([FP, "-v", "error", "-f", "lavfi", "-i", f"amovie='{esc}',ebur128=metadata=1", "-show_entries", "frame_tags=lavfi.r128.I", "-of", "csv=p=0"])
    return float(re.findall(r"-?\d+\.\d+", text)[-1])


def level(path, target=VOICE_LUFS):
    """Filters that bring a mono voice to `target` LUFS in stereo with one steady gain (a moving one would pump in the pauses)."""
    gain = target - loudness(path) - 3.0  # the same sound in both channels counts 3 dB more
    return f"volume={gain:.2f}dB,aresample=192000,alimiter=limit=0.72:attack=2:release=60:level=false,aresample=48000,pan=stereo|c0=c0|c1=c0"


# ---------------------------------------------------------------- captions
def wrap(text, measure, width, keep=(), amounts=True):
    """Caption rows: as few as fit `width`, broken where the voice rests (after a sentence, then after a comma), the rows alike in length.

    measure(row) -> its width (with PIL: draw.textlength(row, font=font)). keep: phrases that are never broken over two rows.
    amounts: an amount stays whole, the Korean way ('약 5,700만 원': never after 약, never before 원 or a number after 억/만)."""
    words = text.split()

    def cost(cuts):
        rows = [" ".join(words[a:b]) for a, b in zip((0, *cuts), (*cuts, len(words)))]
        wide = [measure(r) for r in rows]
        total = 0.0 if max(wide) <= width else 1000.0
        total += 1.5 * (max(wide) - min(wide)) / max(wide)
        for k in cuts:
            a, b = words[k - 1], words[k]
            total += 0 if a[-1] in ".?!" else 0.5 if a[-1] == "," else 1.5
            held = f"{a} {b}" in keep
            if amounts:
                held = held or a == "약" or b.startswith("원") and a[-1] in "만억0123456789" or a[-1] in "억만" and b[0].isdigit()
            total += 10 if held else 0
        return total, rows

    for n in range(len(words)):
        total, rows = min((cost(c) for c in itertools.combinations(range(1, len(words)), n)), key=lambda x: x[0])
        if total < 1000:
            return rows
    raise AssertionError(f"too wide: {text}")


# ---------------------------------------------------------------- selftest
def _voice_like(sr, parts, seed=0):
    """Mono int16 bytes: (seconds, kind) parts, kind 'v' a voiced burst, 's' silence, 'b' a breath 30 dB under the voice."""
    import numpy as np

    rng = np.random.default_rng(seed)
    out = []
    for secs, kind in parts:
        t = np.arange(int(secs * sr)) / sr
        if kind == "v":
            env = np.minimum(1, np.minimum(t, secs - t) / 0.02)
            out.append(9000 * env * np.sin(2 * np.pi * 180 * t) * (1 + 0.3 * np.sin(2 * np.pi * 4 * t)))
        elif kind == "b":
            out.append(rng.normal(0, 280, len(t)))
        else:
            out.append(rng.normal(0, 1.0, len(t)))
    return np.concatenate(out).astype(np.int16)


def selftest():
    import tempfile

    import numpy as np

    sr = 24000
    with tempfile.TemporaryDirectory() as tmp:
        voice = os.path.join(tmp, "voice")
        os.makedirs(voice)
        reading = {"84T": "eighty-four tee"}
        say = "One, two. Three 84T."
        assert read(say, reading) == "One, two. Three eighty-four tee."
        assert take_of(say, voice, reading) != take_of(say, voice) and take_of("x", voice) == take_of("x", voice)
        # a take: word, 0.80 s pause at a comma, word, 1.0 s pause at a stop, word, silence, then a breath
        parts = [(0.30, "s"), (0.50, "v"), (0.80, "s"), (0.50, "v"), (1.00, "s"), (0.50, "v"), (0.25, "s"), (0.40, "b"), (0.30, "s")]

        def put(path, parts):
            with wave.open(path, "wb") as f:
                f.setparams((1, 2, sr, 0, "NONE", ""))
                f.writeframes(_voice_like(sr, parts).tobytes())

        put(take_of(say, voice, reading), parts)
        src = take_of(say, voice, reading)
        dst = os.path.join(tmp, "tidy", "a.wav")
        tidy(src, dst, say)
        with wave.open(dst) as f:
            y = np.frombuffer(f.readframes(f.getnframes()), np.int16).astype(float)
        n = sr // 100
        db = 20 * np.log10(np.sqrt((y[:len(y) // n * n].reshape(-1, n) ** 2).mean(1)) + 1e-3)
        quiet = db < 20 * np.log10(9000 / 1.414) - 40
        runs, k = [], 0
        while k < len(quiet):
            if quiet[k]:
                q = k
                while q < len(quiet) and quiet[q]:
                    q += 1
                runs.append((k, q))
                k = q
            else:
                k += 1
        inner = [(b - a) / 100 for a, b in runs if a > 5 and b < len(quiet) - 1]
        assert sorted(inner) == [0.30, 0.45] or all(abs(x - y_) < 0.03 for x, y_ in zip(sorted(inner), [0.30, 0.45])) and len(inner) == 2, inner
        assert abs(len(y) / sr - (0.04 + 0.5 + 0.30 + 0.5 + 0.45 + 0.5 + 0.09)) < 0.05, len(y) / sr  # no breath, only the tail
        assert np.abs(y[:int(0.004 * sr)]).max() < 1500 and np.abs(y[-int(0.003 * sr):]).max() < 1500  # faded ends
        # frames: two scenes of one part, a third in a new part, and a set
        lines = {"a": "First, we start.", "b": "Second one. Then more.", "c": "Third.", "d": "Short line."}
        for s_ in lines.values():
            put(take_of(s_, voice), parts[:5])
        script = {"scenes": [{"id": "s1", "part": "p", "say": lines["a"]}, {"id": "s2", "part": "p", "say": lines["b"]},
                             {"id": "s3", "part": "q", "say": lines["c"]}], "sets": {"v1": [lines["d"]]}}
        clock = Clock(script, voice, os.path.join(tmp, "tidy"))
        data = clock.frames()
        base = 0.04 + 0.5 + 0.30 + 0.5 + 0.09  # a line of the take's first five parts: two words and one comma pause
        assert data["scenes"]["s1"] == round((base + GAP) * 24), data  # same part follows: no rest
        stopped = base + (STOP - PAUSE)  # "Second one. Then more." has a sentence stop: its longest pause gets STOP
        assert data["scenes"]["s2"] == round((stopped + GAP + REST) * 24), data  # and the part ends after it: rest
        assert data["scenes"]["s3"] == round((base + GAP + REST) * 24), data  # the part changes, and the last scene gets the rest
        assert data["sets"]["v1"] == [data["scenes"]["s1"]], data  # a set line gets only the gap
        out = os.path.join(tmp, "frames.json")
        assert write_if_changed(out, data) and not write_if_changed(out, data)
        # the assembler's refusal
        clip = os.path.join(tmp, "c.mp4")
        for secs in (data["scenes"]["s1"] / 24, data["scenes"]["s1"] / 24 + 1 / 24):
            subprocess.run([FF, "-v", "error", "-y", "-f", "lavfi", "-i", f"color=c=gray:s=64x36:r=24:d={secs}", "-pix_fmt", "yuv420p", clip], check=True)
            try:
                refuse_unless_equal(data, {"s1": clip})
                assert abs(secs * 24 - data["scenes"]["s1"]) < 0.01, "a clip of the wrong length passed"
            except AssertionError as e:
                assert abs(secs * 24 - data["scenes"]["s1"]) > 0.5 and "never stretch" in str(e), e
        # the level filter measures the wav
        assert "pan=stereo" in level(src) and -90 < loudness(src) < 0
        # a take that is not there is named, not guessed
        try:
            Clock({"scenes": [{"id": "x", "say": "never spoken"}]}, voice, os.path.join(tmp, "tidy")).frames()
            raise SystemExit("a missing take passed")
        except FileNotFoundError:
            pass
    row = lambda t: 10 * len(t)
    assert wrap("one two three four.", row, 400) == ["one two three four."]
    r = wrap("alpha beta gamma, delta epsilon zeta. eta theta iota kappa", row, 400)
    assert all(row(x) <= 400 for x in r) and r[0].endswith("zeta."), r  # a sentence end is the best place to break
    r = wrap("it costs about 5,700만 원 in total", row, 190, amounts=True)
    assert all(not (x.endswith("5,700만") and y.startswith("원")) for x, y in zip(r, r[1:])), r
    r = wrap("aaa bbb ccc ddd eee fff ggg", row, 140, keep=("ccc ddd",))
    assert all("ccc" not in x or "ddd" in x for x in r), r
    print("clock selftest ok")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd")
    f = sub.add_parser("frames", help="tidy every take and write the length of every scene in frames")
    f.add_argument("script")
    f.add_argument("--voice", required=True, help="folder of the takes, named by sha1 of the spoken line")
    f.add_argument("--out", required=True, help="frames.json")
    f.add_argument("--tidy", help="folder of the tidied takes (default: tidy/ next to --out)")
    f.add_argument("--reading", help="JSON {written: spoken} overrides")
    f.add_argument("--fps", type=int, default=FPS)
    for name, default in (("gap", GAP), ("rest", REST), ("lead", LEAD), ("tail", TAIL), ("pause", PAUSE), ("stop", STOP)):
        f.add_argument(f"--{name}", type=float, default=default, help=f"seconds, default {default}")
    c = sub.add_parser("check", help="stop unless every clip has exactly its scene's frame count")
    c.add_argument("frames")
    c.add_argument("clips", nargs="+", help="id=path (a numbered still sequence: dir/%%04d.png)")
    t = sub.add_parser("tidy", help="tidy one take")
    t.add_argument("src")
    t.add_argument("dst")
    t.add_argument("--say", required=True)
    lv = sub.add_parser("level", help="print the ffmpeg filter for a fixed-gain voice level")
    lv.add_argument("wav")
    lv.add_argument("--target", type=float, default=VOICE_LUFS)
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest or a.cmd is None and sys.argv[1:] == ["selftest"]:
        return selftest()
    if a.cmd == "frames":
        script = json.load(open(a.script, encoding="utf-8"))
        reading = json.load(open(a.reading, encoding="utf-8")) if a.reading else {}
        clock = Clock(script, a.voice, a.tidy or os.path.join(os.path.dirname(os.path.abspath(a.out)), "tidy"), reading, a.fps, a.gap, a.rest,
                      lead=a.lead, tail=a.tail, pause=a.pause, stop=a.stop)
        data = clock.frames()
        print("written" if write_if_changed(a.out, data) else "unchanged", a.out, sum(data["scenes"].values()), "frames in the scenes")
    elif a.cmd == "check":
        clips = dict(x.split("=", 1) for x in a.clips)
        refuse_unless_equal(json.load(open(a.frames, encoding="utf-8")), clips)
        print("every clip has the length of its line")
    elif a.cmd == "tidy":
        tidy(a.src, a.dst, a.say)
    elif a.cmd == "level":
        print(level(a.wav, a.target))
    else:
        ap.error("give a command or --selftest")


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    main()
