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


# ---------------------------------------------------------------- claims: minutes and metres carry their basis
# A time or distance said in the film is a claim: {"text", "mode", "from", "to", "value", "source", "date",
# "planned": {"target_year", "by"}?, "note"?} (fields and footnote in tools/overlay.py). Claims live in script["claims"]
# by id; a line names its own with "claims": [id, ...] (or inline dicts). A line in `sets` or `shorts` whose text is a
# scene's line inherits that scene's claims.
_NUM_WORD = r"(?<![가-힣])(?:한|두|세|네|다섯|여섯|일곱|여덟|아홉|열|십|이십|삼십|사십|오십)"
CLAIM_PATTERNS = (
    re.compile(rf"(?:\d[\d,.]*|{_NUM_WORD})\s*(?:분(?![양기석류할배열쟁])|시간)"),       # minutes, hours (not 분양, 분기)
    re.compile(rf"(?:\d[\d,.]*|{_NUM_WORD})\s*(?:킬로미터|킬로|km|㎞|미터|m(?![²2a-zA-Z]))"),  # 제곱미터 never matches
    re.compile(rf"(?:\d+|{_NUM_WORD})\s*정거장"),
)
_LABEL_FIELDS = ("say", "top", "label", "caption")


def claim_phrases(text):
    """(start, end, phrase) of every minute, hour, kilometre, metre and stop count in a line."""
    out = []
    for pat in CLAIM_PATTERNS:
        out += [(m.start(), m.end(), m.group(0)) for m in pat.finditer(text)]
    return sorted(out)


def _overlay():
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import overlay
    return overlay


def _lines(script):
    """(where, line dict) for every scene, set line and Short line."""
    out = [(f"scene {s.get('id', i)}", s) for i, s in enumerate(script.get("scenes", []))]
    for name, lines in (script.get("sets") or {}).items():
        out += [(f"set {name}[{i}]", ln if isinstance(ln, dict) else {"say": ln}) for i, ln in enumerate(lines)]
    for k, short in enumerate(script.get("shorts") or []):
        out += [(f"short {k + 1}[{i}]", ln if isinstance(ln, dict) else {"say": ln}) for i, ln in enumerate(short.get("lines", []))]
    return out


def claim_issues(script):
    """Every minute, hour, km, metre or stop count without a claim that covers it, and every claim that lacks a field."""
    ov = _overlay()
    table = script.get("claims", {})
    issues = []
    for cid, c in table.items():
        issues += [f"claim {cid}: {b}" for b in ov.claim_problems(c)]
    by_text = {s.get("say"): s.get("claims", []) for s in script.get("scenes", []) if s.get("say")}
    for where, ln in _lines(script):
        refs = ln.get("claims") or by_text.get(ln.get("say"), [])
        claims = []
        for r in refs:
            if isinstance(r, dict):
                issues += [f"{where}: inline claim: {b}" for b in ov.claim_problems(r)]
                claims.append(r)
            elif r in table:
                claims.append(table[r])
            else:
                issues.append(f"{where}: claim {r!r} is not in script['claims']")
        for field in _LABEL_FIELDS:
            text = ln.get(field)
            if not isinstance(text, str):
                continue
            spans = [(i, i + len(c["text"])) for c in claims if c.get("text")
                     for i in [m.start() for m in re.finditer(re.escape(c["text"]), text)]]
            for a, b, phrase in claim_phrases(text):
                if not any(x <= a and b <= y for x, y in spans):
                    issues.append(f"{where} {field}: '{phrase}' has no claim (mode, from, to, source, date): {text}")
    return issues


# ---------------------------------------------------------------- facts: what a buyer expects, each with its source
# facts.json: {"complex": str, "checked": "YYYY-MM-DD",
#              "items": {key: {"value": ..., "source": path|URL, "page"?: n, "find"?: [str, ...], "date"?: str}
#                             | {"skip": "why this film leaves it out"}},
#              "types": [{"type": "84A", "area_m2": 84.98, "units": 423, "price_max": 882000000 | null,
#                         "price_note"?: "미정", "contract_pct"?: 5, "source": ..., "find"?: [...]}, ...]}
# `find` strings are looked up in a local source file (relative to facts.json), as the presale films' card facts did.
ESSENTIAL = {
    "developer": "시행사", "builder": "시공사", "site_area_m2": "대지면적", "far_pct": "용적률",
    "households": "총 세대수", "buildings": "동수", "floors": "층수(지하·지상)",
    "contract": "계약금", "interim": "중도금 비율", "interim_loan": "중도금 대출 조건(무이자·이자후불·자납)",
    "balance": "잔금", "balcony_cost": "발코니 확장비", "paid_options": "유상 옵션(품목·금액)",
    "included_items": "기본 제공 품목", "parking": "주차 대수(세대당)", "school": "배정 예정 초등학교",
    "heating": "난방 방식", "structure": "구조", "schedule": "청약 일정(특별공급·1순위·발표·계약)",
    "eligibility": "신청 자격·거주 요건", "resale": "전매 제한", "rewin": "재당첨 제한", "residence": "실거주 의무",
    "move_in": "입주 예정", "community": "커뮤니티 시설", "transit": "가까운 역까지(경로 claim)",
}
TYPE_FIELDS = ("type", "area_m2", "units", "source")
_NUMBERS = re.compile(r"\d")


def _find_problems(entry, base, where):
    src = entry.get("source", "")
    path = src if os.path.isabs(src) else os.path.join(base, src)
    if not entry.get("find") or re.match(r"https?://", src) or not os.path.isfile(path):
        return []
    with open(path, encoding="utf-8", errors="replace") as fh:
        text = fh.read()
    return [f"{where}: {f!r} is not in {src}" for f in entry["find"] if f not in text]


def facts_issues(facts, base=".", script=None):
    """Buyer-essential items missing (neither a value with its source nor a skip with a reason), values without a
    source, `find` strings the source does not contain, unit types without their numbers, and (with the script) lines
    that say a number with no basis, facts or claim."""
    issues = []
    items = facts.get("items", {})
    for key, label in ESSENTIAL.items():
        e = items.get(key)
        if e is None:
            issues.append(f"missing: {key} ({label}): give value and source, or skip with a reason")
        elif "skip" in e:
            if not str(e["skip"]).strip():
                issues.append(f"{key} ({label}): skip needs a reason")
    for key, e in items.items():
        if "skip" in e:
            continue
        if e.get("value") in (None, "", []):
            issues.append(f"{key}: no value")
        if not str(e.get("source", "")).strip():
            issues.append(f"{key}: value {e.get('value')!r} has no source")
        issues += _find_problems(e, base, key)
    types = facts.get("types")
    if not types:
        issues.append("missing: types (타입별 전용면적·세대수·분양가)")
    for t in types or []:
        name = t.get("type", "?")
        issues += [f"type {name}: no {f}" for f in TYPE_FIELDS if t.get(f) in (None, "")]
        if t.get("price_max") in (None, "") and not t.get("price_note"):
            issues.append(f"type {name}: price_max, or price_note saying why there is none (미정)")
        issues += _find_problems(t, base, f"type {name}")
    if script is not None:
        for where, ln in _lines(script):
            say = ln.get("say", "")
            if _NUMBERS.search(say) and not (str(ln.get("basis", "")).strip() or ln.get("facts") or ln.get("claims")):
                issues.append(f"{where}: says a number with no basis, facts or claims: {say}")
            for k in ln.get("facts", []):
                if k not in items and not any(t.get("type") == k for t in types or []):
                    issues.append(f"{where}: facts {k!r} not in facts.json")
    return issues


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
    _selftest_claims_facts()
    print("clock selftest ok")


def _selftest_claims_facts():
    import tempfile

    found = lambda t: [p for _, _, p in claim_phrases(t)]
    assert found("역까지 도보 9분, 약 1.5킬로미터이고 판교역까지 네 정거장입니다.") == ["9분", "1.5킬로미터", "네 정거장"]
    assert found("30분 걸리는 549m 길과 한 시간") == ["30분", "549m", "한 시간"]
    assert found("분양가는 84제곱미터 기준, 1분기 분양, 84m² 세대, 구분, 충분한") == []   # none of these is a claim
    walk = {"text": "9분", "mode": "도보", "from": "2번 출구", "to": "정문", "value": "9분",
            "source": "카카오맵 도보 경로", "date": "2026-12-06"}
    script = {"claims": {"walk": walk},
              "scenes": [{"id": "s1", "say": "2번 출구에서 정문까지 걸어서 9분입니다.", "claims": ["walk"]},
                         {"id": "s2", "say": "셔틀로는 10분 정도 걸립니다.", "top": "역까지 1.5km"}],
              "sets": {"v": ["2번 출구에서 정문까지 걸어서 9분입니다."]}}
    issues = claim_issues(script)
    assert len(issues) == 2 and all("scene s2" in i for i in issues), issues         # the set line inherits s1's claim
    script["claims"]["walk"] = {**walk, "source": ""}
    assert any("claim walk: source" in i for i in claim_issues(script))
    script["scenes"][0]["claims"] = ["nope"]
    assert any("'nope' is not in" in i for i in claim_issues(script))
    with tempfile.TemporaryDirectory() as tmp:
        with open(os.path.join(tmp, "notice.txt"), "w", encoding="utf-8") as fh:
            fh.write("84A 423세대 공급금액 882,000,000 시공 ○○건설")
        facts = {"items": {k: {"skip": "공고 전"} for k in ESSENTIAL}, "types": [
            {"type": "84A", "area_m2": 84.98, "units": 423, "price_max": 882000000, "source": "notice.txt",
             "find": ["84A", "882,000,000"]}]}
        assert facts_issues(facts, tmp) == []
        facts["items"]["builder"] = {"value": "○○건설", "source": "notice.txt", "find": ["시공 ○○건설"]}
        facts["items"]["parking"] = {"value": 924}
        facts["items"]["heating"] = {"skip": " "}
        del facts["items"]["school"]
        facts["types"].append({"type": "59A", "area_m2": 59.9, "units": 100, "source": "notice.txt", "find": ["59A"]})
        got = facts_issues(facts, tmp, {"scenes": [{"id": "s1", "say": "주차는 924대입니다."},
                                                   {"id": "s2", "say": "84A는 423세대입니다.", "facts": ["84A"]}]})
        want = ["missing: school", "heating (난방 방식): skip needs a reason", "parking: value 924 has no source",
                "type 59A: price_max", "type 59A: '59A' is not in notice.txt", "scene s1: says a number"]
        assert all(any(i.startswith(w) for i in got) for w in want) and len(got) == len(want), got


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
    f.add_argument("--no-claims-check", action="store_true",
                   help="write the clock even when minutes or metres lack a claim (an old film; never a new one)")
    lv = sub.add_parser("level", help="print the ffmpeg filter for a fixed-gain voice level")
    lv.add_argument("wav")
    lv.add_argument("--target", type=float, default=VOICE_LUFS)
    cl = sub.add_parser("claims", help="refuse minutes, hours, km, metres and stop counts that carry no claim")
    cl.add_argument("script")
    fa = sub.add_parser("facts", help="buyer-essential items missing, values without a source, numbers said without basis")
    fa.add_argument("facts")
    fa.add_argument("--script", help="also check the script's lines against the facts and claims")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest or a.cmd is None and sys.argv[1:] == ["selftest"]:
        return selftest()
    if a.cmd in ("claims", "facts"):
        script = json.load(open(a.script, encoding="utf-8")) if getattr(a, "script", None) else None
        if a.cmd == "claims":
            issues = claim_issues(script)
        else:
            issues = facts_issues(json.load(open(a.facts, encoding="utf-8")), os.path.dirname(os.path.abspath(a.facts)), script)
            if script is not None:
                issues += claim_issues(script)
        for i in issues:
            print(" -", i)
        print(f"{a.cmd}: {len(issues)} to fix" if issues else f"{a.cmd}: ok")
        sys.exit(1 if issues else 0)
    if a.cmd == "frames":
        script = json.load(open(a.script, encoding="utf-8"))
        issues = [] if a.no_claims_check else claim_issues(script)
        if issues:
            raise SystemExit("minutes and metres without a claim (clock.py claims lists them; --no-claims-check for an "
                             "old film):\n - " + "\n - ".join(issues))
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
