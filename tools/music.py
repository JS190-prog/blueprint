"""Put the sound under a rendered film: a music track, the film's own action sounds and real ambience, mixed and muxed.

    python tools/music.py --film blueprint-out/courtyard/silent.mp4 --score houses/courtyard/score.py --out blueprint-out/courtyard/final.mp4
        [--ambience apron.wav --ambience jets.wav] [--music track.mp3] [--plan houses/courtyard/music_plan.json] [--style "..."] [--offset 0]

The music track and the temporary sound file go next to --out.

Where the music comes from, first match wins:
1. --music: a track you already have.
2. ELEVENLABS_API_KEY (environment, or a .env in the folder you run from): ElevenLabs Music writes one from a
   composition plan whose sections follow the film's script (intro up to the first click, the operation, the outro),
   every section told to keep playing with no silence or breaks. The track is checked with silencedetect.
3. Neither: the score renders its own bed in code (BED=1) and there is no separate track.

The action sounds come from --score (any cue sheet with score(mix, tl), rendered by run_sfx.py), brought to -23.4 LUFS
and lifted --fx-db over that. Ambience files (tools/sfx_fetch.py gets CC0 ones) loop under everything at --amb-lufs.
--narration lines.json adds a voice-over from a local Qwen3-TTS clone (tools/voice.py), each line on the film's
clock, with the music and action sounds ducked under it.
The video stream is copied as it is. The key is never printed.

A narrated film with no cue sheet (a presale or explainer cut: the voice is the film) gets a music bed instead:

    python tools/music.py bed track.mp3 [more.mp3 ...] --film cut_with_voice.mp4 --out beds/ [--under 18] [--preview 45]
    python -I tools/music.py bed --selftest

One steady, quiet level from start to end, so the pauses between lines are never silent: for each track beds/<name>.wav
is the track repeated for as long as the film, UNDER LU (18) below the voice's -14 LUFS, with one fixed gain (a ducker
would pump in the pauses). A commercial track fades out at its end and ends in silence, so the repeat does not start
from the end: `loop_point` finds where the track begins to die away and, in the stretch before that, the place whose
beats line up with the track's first four seconds, and each repeat is crossfaded XFADE (2.5) s into the start of the
track there. A track that rings on to its end has no such place and stops the tool with an error. The film's voice is
kept as it is: beds/<name>.mp4 is the first --preview seconds (default 45) of --film with that track under it (`MIX`),
every track at the same loudness, to choose from. Use `bed()` and `MIX` to put the chosen one under the whole film.
A track must be a licensed one; its credit goes in the description.
"""
import argparse
import json
import math
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from sfx.__main__ import load_cues  # noqa: E402
from tools import voice  # noqa: E402
from tools.voice import lufs  # noqa: E402

FF = os.environ.get("FFMPEG", "ffmpeg")
STYLE = "modern minimal electronic, clean plucks, warm sub bass, steady four-on-the-floor, glassy pads, confident product film, 110 bpm"
NO_GAPS = ["silence", "pauses", "breaks", "stops", "fade out", "slow", "vocals", "sparse"]


def plan_from_timeline(tl, style):
    """Intro up to the first scripted beat, the operation up to the outro, the outro 1.5 s past the end."""
    dur = tl["duration"]
    acts = sorted(tl.get("script", []), key=lambda e: e["t"])
    first = next((e["t"] for e in acts if e["t"] > 0), min(5.0, dur / 4))
    outro = next((e["t"] for e in acts if e.get("act") == "outro"), dur - min(8.0, dur / 6))
    cuts = [0.0, first, outro, dur + 1.5]
    names = [
        ("Intro", ["rising", "drums already playing", "building"]),
        ("Operation", ["full steady groove", "punchy clean drums", "pulsing bass", "light arpeggios", "steady momentum"]),
        ("Outro", ["wide full groove", "soaring lead", "full energy to the last beat"]),
    ]
    secs = [{"section_name": n, "positive_local_styles": pos, "negative_local_styles": ["pause", "silence", "drop out", "fade out"],
             "duration_ms": int(round((b - a) * 1000)), "lines": []} for (n, pos), a, b in zip(names, cuts[:-1], cuts[1:])]
    # ElevenLabs takes no section under 3 s: a short one borrows the time from its neighbour
    for i in range(len(secs)):
        short = 3000 - secs[i]["duration_ms"]
        j = i + 1 if i == 0 else i - 1
        if short > 0 and secs[j]["duration_ms"] - short >= 3000:
            secs[j]["duration_ms"] -= short
            secs[i]["duration_ms"] = 3000
    return {"positive_global_styles": [s.strip() for s in style.split(",") if s.strip()] + ["instrumental"],
            "negative_global_styles": NO_GAPS, "sections": secs}


def api_key():
    if os.environ.get("ELEVENLABS_API_KEY"):
        return os.environ["ELEVENLABS_API_KEY"]
    for env in (os.path.join(os.getcwd(), ".env"), os.path.join(ROOT, ".env")):
        if os.path.exists(env):
            for line in open(env, encoding="utf-8-sig"):
                if line.strip().startswith("ELEVENLABS_API_KEY"):
                    return line.split("=", 1)[1].strip().strip('"').strip("'")
    return None


def eleven(plan, out, key):
    import requests

    r = requests.post("https://api.elevenlabs.io/v1/music", headers={"xi-api-key": key, "Content-Type": "application/json"},
                      json={"composition_plan": plan}, timeout=600)
    if r.status_code != 200 or not r.headers.get("content-type", "").startswith("audio"):
        sys.exit(f"music: {r.status_code} {r.text[:400]}")
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    open(out, "wb").write(r.content)


def gaps(path, start, dur):
    err = subprocess.run([FF, "-hide_banner", "-ss", f"{start}", "-t", f"{dur}", "-i", path, "-af", "silencedetect=noise=-35dB:d=0.25",
                          "-f", "null", "-"], capture_output=True, text=True).stderr
    return re.findall(r"silence_start: ([\d.]+)", err)


UNDER = 18.0  # LU below the voice
VOICE_LUFS = -14.0  # the voice of a narrated cut (tools/clock.py `level`)
XFADE = 2.5  # seconds a repeat is crossfaded into the start of the track
MIX = "amix=inputs=2:normalize=0:duration=first,aresample=192000,alimiter=limit=0.72:attack=2:release=60:level=false,aresample=48000"


def loop_point(x, sr=8000, xfade=XFADE):
    """mono samples x (floats) -> (second the track begins to die away, second to cross over to its start) or None (it rings on to the end).

    A commercial track fades at the end and carries silence, so a plain repeat leaves a hole. The crossing point is
    searched in the stretch before the fade, where the onsets of the next 4 s correlate best with the first 4 s of the
    track (after 0.5 s), so the beats line up; on a tie the later one wins (more of the original is used)."""
    hop = sr // 100  # 10 ms
    env = [math.sqrt(sum(v * v for v in x[i:i + hop]) / hop) for i in range(0, len(x) - hop + 1, hop)]
    db = [20 * math.log10(e + 1e-6) for e in env]
    sm = [sum(db[max(0, i - 25):i + 25]) / len(db[max(0, i - 25):i + 25]) for i in range(len(db))]
    loud = sorted(d for d in sm if d > -60)
    if not loud:
        return None
    ref = loud[len(loud) // 2] - 4  # more than 4 dB under the track's median is dying away
    end = max(i for i, d in enumerate(sm) if d >= ref)
    if len(sm) - end < 60:  # loud to within 0.6 s of the end: leave it alone
        return None
    on = [0.0] + [max(0.0, math.log(env[i] + 1e-4) - math.log(env[i - 1] + 1e-4)) for i in range(1, len(env))]
    L, lead, span = 400, 50, int(xfade * 100)
    tmpl = on[lead:lead + L]
    tm = sum(tmpl) / L
    tmpl = [t - tm for t in tmpl]
    tn = math.sqrt(sum(t * t for t in tmpl)) or 1.0
    best = None
    for s in range(max(lead + L, end - span - 350), end - span + 1):
        seg = on[s + lead:s + lead + L]
        if len(seg) < L:
            break
        sm_ = sum(seg) / L
        seg = [v - sm_ for v in seg]
        c = sum(a * b for a, b in zip(seg, tmpl)) / ((math.sqrt(sum(v * v for v in seg)) or 1.0) * tn)
        if best is None or c >= best[0] - 1e-9:
            best = (c, s)
    return (end / 100, best[1] / 100) if best else None


def mono_samples(path, sr=8000):
    import array

    raw = subprocess.run([FF, "-v", "error", "-i", path, "-ac", "1", "-ar", str(sr), "-f", "f32le", "-"], capture_output=True, check=True).stdout
    return array.array("f", raw)


def bed(track, secs, dst, *, under=UNDER, voice_lufs=VOICE_LUFS, xfade=XFADE, keep_flat=False):
    """The track repeated for secs seconds at voice_lufs - under LUFS with one fixed gain, written to dst (24-bit wav)."""
    point = loop_point(mono_samples(track), xfade=xfade)
    assert point, f"{track}: it does not fade at the end, so there is no point to repeat it from"
    cut, over = point[1], xfade
    seams = [cut * k for k in range(1, int((secs - 1e-6) // cut) + 1)]
    inp, chain, last = ["-i", track], f"[0:a]atrim=0:{cut + over:.2f},asetpts=N/SR/TB[a0]", "a0"
    for k in range(1, len(seams) + 1):
        inp += ["-i", track]
        chain += f";[{k}:a]atrim=0:{cut + over:.2f},asetpts=N/SR/TB[b{k}];[{last}][b{k}]acrossfade=d={over}:c1=qsin:c2=qsin[a{k}]"
        last = f"a{k}"
    flat = dst + ".flat.wav"
    subprocess.run([FF, "-v", "error", "-y", *inp, "-filter_complex", f"{chain};[{last}]atrim=0:{secs:.6f},aresample=48000,aformat=channel_layouts=stereo[o]",
                    "-map", "[o]", "-c:a", "pcm_s16le", flat], check=True)
    have = voice.seconds(flat)
    assert abs(have - secs) < 0.01, (track, have, secs)
    gain = voice_lufs - under - voice.lufs(flat)
    subprocess.run([FF, "-v", "error", "-y", "-i", flat, "-af", f"volume={gain:.2f}dB,afade=t=in:d=0.4,afade=t=out:st={secs - 1.5:.3f}:d=1.5",
                    "-c:a", "pcm_s24le", dst], check=True)
    if not keep_flat:
        os.remove(flat)
    print(f"{os.path.basename(track)}: repeats at {', '.join(f'{x:.2f}' for x in seams)} s, {over} s crossfades, {voice_lufs - under:.0f} LUFS")
    return dst


def bed_selftest():
    import array
    import tempfile

    sr = 8000
    # 24 s of a 120 bpm kick (every 0.5 s) over a hum, dying away from 17 s, silent from 20 s
    x = array.array("f")
    for i in range(24 * sr):
        t = i / sr
        phase = t % 0.5
        v = 0.5 * math.sin(2 * math.pi * 60 * phase) * math.exp(-phase * 14) + 0.05 * math.sin(2 * math.pi * 220 * t)
        v *= 1.0 if t < 17 else max(0.0, 1 - (t - 17) / 3.0) ** 2
        x.append(v)
    point = loop_point(x)
    assert point and 16 < point[0] < 20, point
    assert abs(point[1] / 0.5 - round(point[1] / 0.5)) < 0.021, point  # the seam is on a beat
    loud = array.array("f", (0.3 * math.sin(2 * math.pi * 110 * i / sr) for i in range(12 * sr)))
    assert loop_point(loud) is None  # it rings to the end: no seam is looked for
    with tempfile.TemporaryDirectory() as tmp:
        track, out = os.path.join(tmp, "t.wav"), os.path.join(tmp, "bed.wav")
        subprocess.run([FF, "-v", "error", "-y", "-f", "f32le", "-ar", str(sr), "-ac", "1", "-i", "-", track], input=x.tobytes(), check=True)
        bed(track, 50.0, out)
        assert abs(voice.seconds(out) - 50.0) < 0.05 and abs(voice.lufs(out) - (VOICE_LUFS - UNDER)) < 1.0, (voice.seconds(out), voice.lufs(out))
        # the bed is never silent after its fade-in: the repeats do not carry the track's silent end
        err = subprocess.run([FF, "-hide_banner", "-i", out, "-af", "silencedetect=noise=-70dB:d=0.5", "-f", "null", "-"], capture_output=True, text=True).stderr
        assert "silence_start" not in err, err[-300:]
    print(f"music bed selftest ok: seam at {point[1]:.2f} s, fade from {point[0]:.2f} s")


def bed_main(argv):
    ap = argparse.ArgumentParser(prog="music.py bed", description="a quiet music bed under a narrated film, repeated on the beat")
    ap.add_argument("tracks", nargs="*")
    ap.add_argument("--film", help="the cut with its voice (its length sets the bed's; used for the previews)")
    ap.add_argument("--out", help="folder for beds/<name>.wav and <name>.mp4")
    ap.add_argument("--under", type=float, default=UNDER, help="LU below the voice (default 18)")
    ap.add_argument("--voice-lufs", type=float, default=VOICE_LUFS, help="the voice's level in the film (default -14)")
    ap.add_argument("--xfade", type=float, default=XFADE, help="seconds a repeat is crossfaded (default 2.5)")
    ap.add_argument("--preview", type=float, default=45.0, help="seconds of film in each preview (default 45)")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args(argv)
    if a.selftest:
        return bed_selftest()
    if not (a.tracks and a.film and a.out):
        ap.error("give at least one track, --film and --out")
    os.makedirs(a.out, exist_ok=True)
    total = voice.seconds(a.film)
    for track in a.tracks:
        name = os.path.basename(track).split(".")[0]
        wav = bed(track, total, os.path.join(a.out, name + ".wav"), under=a.under, voice_lufs=a.voice_lufs, xfade=a.xfade)
        n = min(a.preview, total)
        subprocess.run([FF, "-v", "error", "-y", "-i", a.film, "-i", wav, "-filter_complex", f"[0:a][1:a]{MIX},atrim=0:{n},afade=t=out:st={n - 1.5}:d=1.5[a]",
                        "-map", "0:v", "-map", "[a]", "-t", f"{n}", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart",
                        os.path.join(a.out, name + ".mp4")], check=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--film", required=True, help="the rendered video (no sound needed)")
    ap.add_argument("--score", required=True, help="the cue sheet with score(mix, tl)")
    ap.add_argument("--out", required=True)
    ap.add_argument("--timeline", help="default: the cue sheet's TIMELINE")
    ap.add_argument("--music", help="an existing track instead of a new one")
    ap.add_argument("--style", default=STYLE, help="comma-separated styles for ElevenLabs")
    ap.add_argument("--plan", help="a composition plan JSON instead of the one built from the timeline")
    ap.add_argument("--offset", type=float, default=0.0, help="start the track this many seconds in")
    ap.add_argument("--ambience", action="append", default=[], help="a recording looped under everything (repeat for more)")
    ap.add_argument("--amb-lufs", type=float, default=-30.0, help="each ambience file's level (default -30)")
    ap.add_argument("--music-lufs", type=float, default=-15.0, help="the music's level in the mix (default -15)")
    ap.add_argument("--fx-db", type=float, default=4.0, help="the action sounds over -23.4 LUFS (default +4 dB)")
    ap.add_argument("--fade", type=float, default=0.6, help="fade-out length in seconds")
    ap.add_argument("--narration", help="voice-over lines JSON, spoken by the local Qwen voice (see tools/voice.py)")
    a = ap.parse_args()

    cues = load_cues(a.score)
    timeline = a.timeline or os.path.join(os.path.dirname(os.path.abspath(a.score)), getattr(cues, "TIMELINE", "timeline.json"))
    tl = json.load(open(timeline, encoding="utf-8"))
    dur = tl["duration"]
    stem = os.path.splitext(os.path.basename(a.out))[0]
    out_dir = os.path.dirname(os.path.abspath(a.out))
    os.makedirs(out_dir, exist_ok=True)

    music = a.music
    if not music:
        key = api_key()
        if key:
            music = os.path.join(out_dir, f"{stem}_music.mp3")
            eleven(json.load(open(a.plan, encoding="utf-8")) if a.plan else plan_from_timeline(tl, a.style), music, key)
            print("music:", music)
        else:
            print("no --music and no ELEVENLABS_API_KEY: the score plays its own bed (BED=1)")
    if music:
        g = gaps(music, a.offset, dur)
        if g:
            print("WARNING: silence in the track at", ", ".join(g), "s from the offset; make a new one before posting")

    fx = os.path.join(out_dir, f"{stem}_fx.wav")
    env = dict(os.environ, BED="" if music else "1")
    subprocess.run([sys.executable, os.path.join(ROOT, "run_sfx.py"), a.score, "--timeline", timeline, "--out", fx], check=True, env=env)
    level = lufs(fx)
    fx_gain = (-23.4 - level + a.fx_db) if (music and level is not None) else 0.0

    args, chains, labels = [FF, "-y", "-hide_banner", "-loglevel", "error", "-i", a.film], [], []
    n = 1
    if music:
        args += ["-i", music]
        chains.append(f"[{n}:a]atrim={a.offset}:{a.offset + dur},asetpts=PTS-STARTPTS,aresample=48000,loudnorm=I={a.music_lufs}:TP=-2:LRA=11[m]")
        labels.append("[m]")
        n += 1
    args += ["-i", fx]
    chains.append(f"[{n}:a]aresample=48000,volume={fx_gain:.1f}dB[f]")
    labels.append("[f]")
    n += 1
    for k, amb in enumerate(a.ambience):
        args += ["-stream_loop", "-1", "-i", amb]
        chains.append(f"[{n}:a]atrim=0:{dur},asetpts=PTS-STARTPTS,aresample=48000,aformat=channel_layouts=stereo,loudnorm=I={a.amb_lufs}:TP=-6[a{k}]")
        labels.append(f"[a{k}]")
        n += 1
    bed = f"{''.join(labels)}amix=inputs={len(labels)}:normalize=0"
    if a.narration:
        placed = voice.place(json.load(open(a.narration, encoding="utf-8")), tl)
        vo = os.path.join(out_dir, f"{stem}_vo.wav")
        for w in voice.track(placed, voice.synth([s for _, s in placed], voice.config(), os.path.join(out_dir, "vo_cache")), dur, vo):
            print("WARNING: narration", w)
        args += ["-i", vo]
        chains += [f"{bed},aformat=channel_layouts=stereo[bed]", f"[{n}:a]asplit=2[vo][key]",
                   "[bed][key]sidechaincompress=threshold=0.02:ratio=4:attack=30:release=500[duck]"]
        bed = "[duck][vo]amix=inputs=2:normalize=0"
    fade = max(0.0, dur - a.fade)
    chains.append(f"{bed},alimiter=limit=0.9:level=false,afade=t=out:st={fade:.2f}:d={a.fade}[a]")
    args += ["-filter_complex", ";".join(chains), "-map", "0:v", "-map", "[a]", "-c:v", "copy", "-ar", "48000", "-ac", "2",
             "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", "-t", f"{dur}", a.out]
    subprocess.run(args, check=True)
    os.remove(fx)
    print("wrote", a.out)


if __name__ == "__main__":
    if sys.argv[1:2] == ["bed"]:
        bed_main(sys.argv[2:])
    else:
        main()
