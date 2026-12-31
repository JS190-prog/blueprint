# Checks before a long render and before delivery

- `frameqc.py` — check rendered frames for gaps, damaged frames, size errors, fireflies and flicker (`--issues <abs
  json>` also writes the findings).
- `finish.py` — compare finished sample frames with the raw frames before captions.
- `longrender.py --preflight` — dry-build stages that still need rendering.
- `CAMERA CHECK` — read the apartment walk's reported path and framing offences before rendering (`film.py
  --strict-camera` stops before the first frame when there is any, `--camera-json <abs json>` writes them).
- `CHECK staging` — check the room layout and staging report before rendering. `build.py --check` (outside,
  fixtures, hardware, photo) and `staging.py` exit 1 on a finding and take `--check-json <abs json>`; `--check` builds
  without rendering.
- `staging.json` spec — check fixed additions against the complex's official documents.
- `buildorder.py` — the build order. A film writes its landings (`houses/courtyard/film.py -- --buildorder <abs
  json>`, `tools/unit_assemble.py`, or `ifc_read.py export` for a model) and `python tools/buildorder.py check <json>`
  names a part that lands before what holds it up (only footings, piles, columns, posts, beams, joists, slabs and
  elements marked `"carries": true` hold things up; IFC load-bearing walls are marked), a higher storey before a lower
  one, a temporary part (crane, gang form, hoist) never taken away, a lift out of every crane's reach (`cranes` in the
  file), duplicates and unscheduled parts. In seconds a landing under 0.25 s early is a warning (not seen while both
  fly in); a real inversion is an error. An accepted one goes in the file's `accept` with its reason. A film can use the
  same rule while it schedules: `buildorder.supports()` and `world_boxes()` give what each part rests on, and the
  courtyard's `film.py` launches a part later (`LAND_AFTER`, 0.1 s) until it lands after what holds it up. It had four
  visible inversions and 33 small ones (2026-12-18: beams 0.25-0.47 s before their posts, a roof strip before its
  valley rafter, a tatami edging before its mat); 47 parts now launch up to 0.57 s later, every other time is unchanged,
  and the check passes with no warning.
- `caption_check.py` — the burned-in captions, from the film's `script.json` and `frames.json` (`--short N`, `--set
  NAME`) or its `.srt`: `python tools/caption_check.py script.json --frames frames.json [--short 1 --upright]`. Rows
  over 2 (warning; the film's own Shorts use 3), a line that does not fit (error), on screen under 0.8 s (error) or over
  7 s (warning), a one-frame gap or an overlap (error), an edge 1-3 frames from a cut (error), reading speed over 7.5
  spoken units a second (Hangul syllables plus Latin letters and digits; warning: the finished cuts measured median
  6.1, max 7.1 on 2026-12-18, not a published standard), and the safe zones. The zones are an estimate of YouTube's
  overlay (9:16: top 15%, bottom 25%, 5% each side, the button column from 85% across and 35% down; 16:9: a 5%
  margin), so a hit is a warning; `--strict-zones` makes a 9:16 hit an error. The Shorts already published end their
  captions at 76.5% of the height, inside the estimated bottom 25%. Rows and zones need the film's caption font
  (`--font`, `FILM_FONT_CAPTION`, or `assets/fonts/Pretendard-Bold.ttf` above the input); `--overlay-spec` also checks
  the overlay's tags, footnotes, counter and minimap. `overlay.py` takes `"upright": true` in its spec for a 9:16 film
  (the caption band then defaults to 25%).
- `joinframes.py` — joins numbered PNGs (and a lettering folder and a mix) into the mp4: `python tools/joinframes.py
  final/f --over final/o --audio mix.wav --out <abs>/film.mp4 [--step 3] [--res 1920x1080]`. It exits 1 on a gap. Do not write
  an ffconcat list by hand for pictures: ffmpeg rounds its times to 1/25 s and about one frame a second is dropped and
  another doubled, with the right count, length and sound (244 of 8,352 frames on 2026-12-26). `--selftest` (needs
  Pillow, 30 s) reads the number back from every frame.
- `deliver_check.py` — the finished MP4 against its platform: `python tools/deliver_check.py final.mp4 --preset web
  --frames frames.json` (`--preset shorts` for 1080x1920): H.264, yuv420p, size, constant frame rate, length against
  the narration clock, AAC 48 kHz, -14.5 ± 1 LUFS and a true peak at or under -1 dBTP. The default loudness is the
  presale cut's (voice at -14 LUFS under `clock.py`); a house film narrated by `voice.py` (-17 LUFS) passes its own
  `--lufs`. The Seocho film (2026-12-18) was yuvj420p, which players read as full-range colour: encode with
  `-pix_fmt yuv420p`. A transfer tag other than bt709 is a warning: PNG frames pass their sRGB tag on to the film.
  So is a missing bt709 matrix tag. ffmpeg turns RGB pictures into bt601 unless told otherwise, and an HD player reads bt709: a strong blue came back
  8 levels off (2026-12-31, nine of our encoders). In any new encoder: `scale=out_color_matrix=bt709:out_range=tv,format=yuv420p,setparams=color_primaries=bt709:color_trc=bt709:colorspace=bt709`.
  `out_color_matrix` is for pictures; for an untagged video also give `in_color_matrix`, or it is converted twice.

Every check here exits 0 when it passes, 1 when it found something and 2 on bad input, and the findings files
(`--issues`, `--check-json`, `--camera-json`, `--format json`) share one shape, `blueprint/issues@1`
(`{"schema", "source", "generated", "issues": [{"key", "check", "severity", "message", "data"}]}`), so a job in
`longrender.py` stops on them and two runs can be compared by `key`.
