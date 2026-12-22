# Apartment complex tools

Tools for it, all in `tools/` (each file's docstring has the options; each has a `--selftest` that needs no GPU and no
asset, the Blender ones run with `blender -b --factory-startup --python-exit-code 1 -P tools/<name>.py -- --selftest`):

- `traffic.py`: site trucks along rounded paths, booked so no two bodies touch (pure Python, imported by the route planner
  and the scene builder alike).
- `staging.py`, `stagekit.py` (Blender): a flat's rooms read from its plan and staged for a photograph, with the list of what
  was added (see [A room, photographed](room-staging.md)).
- `softkit.py` (Blender): beds, sofa, armchair and the armless curved sofa (`curved_sofa`) as cloth simulations, one `.blend` of named parts per item, from an items
  JSON (a plan's own furniture rectangles work as they are).
- `carkit.py` (Blender): a licensed car pack retouched into `cars.blend` (body colour from the object's colour, blank plates,
  a lit car); it refuses to run without the pack's licence file and writes the changes the description's credit must name.
- `korean_bus.py`, `korean_emu.py`, `korean_street.py` (Blender): the Korean city bus (green/blue Gyeonggi liveries,
  doors, steering, lights), the stainless metro EMU (4-8 cars, pocket doors, pantograph) and the street kit (subway
  exit with stairs and a looping escalator, smart and ordinary bus shelters, tactile paving) into `~/.blueprint/kit`.
  They share `kitparts.py` and check themselves with `--check` instead of `--selftest`; the API is in each docstring.
- `overlay.py`: 2D place tags with leader lines on 3D points (a Blender-side `Recorder` writes screen positions and
  occlusion per frame), the walking counter, source footnotes for every time/distance claim, a floor-plan minimap with
  a pin and the room's name, and 기본/유상 item badges. Names never go into the 3D scene as text.
- `infocard.py`: type table, developer/builder line, section band and a closing recap, all read from `facts.json`;
  `check` rejects sales superlatives and numbers that differ from the facts.
- `locmap.py`: a 2D location map from OpenStreetMap (line colours, stations, schools, parks, the complex, a circular
  zoom inset, the route drawing itself; planned lines dashed with their source).
- `clock.py claims` / `clock.py facts`: every "N분 / N km / N정거장" in a script needs a basis (mode, from, to, value,
  source, date), and the buyer-essential facts list is complete or skipped with a reason; `frames` refuses unbased
  claims (`--no-claims-check` to override). How they are used in a presale film: `references/apartment-complex.md`.
- `clock.py`: the narration clock. Tidies the spoken takes, writes every scene's length in frames into one `frames.json`,
  and `check` refuses a clip whose frame count differs. Also reading overrides, caption wrapping and a fixed-gain voice level.
- `music.py bed`: a quiet music bed under the voice (18 LU below it, one fixed gain), repeated on the beat with crossfades,
  with 45 s previews of each candidate track. The cue-sheet mix of `music.py --film` is unchanged.
- `animatic.py`: the plan film before anything is built: one prompt per shot from the script's `shot` fields, the
  missing stills from an image wrapper (one job per account, accounts in parallel), and the stills with the voice on the
  clock and the captions as an mp4 plus a numbered sheet of shots (step 9).
- `stillness.py`: the share of still frame pairs in a caption-free band of a finished cut (under 0.12 mean luma difference).
- `longrender.py`: the long render as a resumable job from a JSON file of stages (status file with phase and ETA, stop file,
  reuse of valid frames and clips, SLOW line, idle-GPU wait, a crashed renderer started again on what is missing up to
  `retries` times, every stage still to do built once without rendering before the first frame, the final checked by
  `deliver_check.py` when `final` has `"deliver": [...]`); `--plan`, `--smoke`,
  `--preflight`, `--stop`, `--status`.
- `frameqc.py`: per-frame checks of a frames folder (gaps, damaged PNGs, sizes, fireflies; warnings for black frames,
  clipped white, flashes and jumps; `--flicker` measures boil). Since 2026-12-19 a hot pixel with something as bright
  within 30 px that is not itself hot is detail, not a firefly: sky through leaves failed 165 courtyard frames before
  and none after. The firefly counts in notes older than that used the old rule.
- `lookkit.py`: `clamp`, `focus`, `autofocus` and `haze` for a scene script (`--clamp`, `--fstop`, `--haze <visibility m>`):
  the haze is one camera-only slab of air that fades things to the horizon colour, so lighting and render noise stay as
  they were. `wear(material, ...)` takes the showroom finish off a Principled material; `weather`, `wet` and `rain` put it
  outdoors (see [Photoreal, like a reference film](photoreal-film.md)).
- `tonecmp.py`: a render's brightness, warmth and saturation against its reference frame, with what to change in words;
  `tonecmp.py ab` measures one change between two renders by region against the noise of a seed-only render
  ([When a frame still looks rendered](looks-rendered.md)).
- `refcam.py` (Blender): a camera move from `camera_solve.json` (or a hand-written one) in a house, with clearance checks.
- `plantgen.py`: a plant, rock or scenery piece the library lacks, from ProcThreeTree's presets (MIT) (as of 2026-12-15): `find` searches
  the catalog by name, botanical name, kind or region, `add` writes the `.blend` and the park library's manifest entry
  (`--profile game` for planting by the hundred, `closeup` beside the camera, `--leaf`/`--habit` for the season);
  `setup` fetches the generator once into `~/.blueprint/treegen`. Its limits (drawn-looking bark up close, flat-card
  presets, the browser preview) are in the docstring.
- `wind.py` (Blender): plants bend and flutter, curtains billow. `wind.sway(objects, mps, toward)` for planted meshes or
  collection instances (trees, shrubs, grass, flower clumps), `wind.cloth(sheets, mps, out)` for hung sheets. 3-4 m/s suits a
  presale garden; indoors 1.5-2 and only where a window can be open. Buildings, benches and clipped hedges are never passed
  to it. Off unless asked for; the park, the route guide (`route_scene.py`), the courtyard and the villa take `--wind`.
  Every moving vertex is computed again each frame, so leave heavy trees that stand far off still: the courtyard's full
  conifers (50 M points) made a frame's setup 8 s instead of 0.7. It follows the scene's frame, so a loop that only moves the camera must call
  `scene.frame_set()`, and it needs `scene.render.fps` set. On the Gwangju garden (262 plants, 33 bent models, 2026-12-22) a
  960x540 frame went from 1.9 to 2.7 s, and the towers' windows stayed within 0.1 px over five seconds. An image-to-video model (Wan
  2.2) on the same garden held the towers too, but only at 832x480, with the brightness drifting 11%; on a living room
  it moved the camera and invented furniture. So wind is made here, not by a video model.
- `finish.py`: temporal stabilise, optional vignette and frame-seeded grain into a new folder, resumable. Add it to a
  long render job as a `finish` step ahead of the assembly.
- `thumbnail.py <spec.json>`: the upload thumbnail from two frames (the pulled-out home in a red ring, the room it leads
  to), a 2-6 letter reaction and a small estimate tag, 1280x720 under 2 MB. The rule is in the reference's "Title and
  thumbnail".
- `buildorder.py`: the build order checked from a film's landings or an IFC schedule (`blueprint/buildorder@1`): a part
  before what holds it up, storey order, temporary works never removed, crane reach; `export(...)` writes the file from
  Blender objects. Rules and thresholds in SKILL.md "Checks before a long render".
- `caption_check.py`: burned-in captions against rows, time on screen, reading speed, gaps, cuts and the safe zones.
- `deliver_check.py`: the finished MP4 against `web`, `shorts` or `preview` (codec, pixel format, size, constant rate,
  length from `frames.json`, AAC, loudness, true peak, faststart).
- `sun.py`: the sun's azimuth and elevation for a site, a date and a time, turned into the builders' `--sun_az --sun_el`,
  with a `--basis` record for the facts.
- `ifc_read.py` (uv, IfcOpenShell 0.8) and `ifc_scene.py` (Blender): an IFC model read into metres, storeys, meshes and a
  build order, and built in Blender one object per element.
- `skillcheck.py`: this skill's own files: the description's length, every reference linked from SKILL.md, every
  `tools/` and `houses/` path named in the docs present, the evals' shape.
