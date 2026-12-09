---
name: blueprint
description: Turn a floor plan (an image or a DWG/DXF drawing), a pen sketch or a few reference images into a photoreal 3D house in Blender, then a film of it building itself. Every footing, post, board, tatami mat, shoji strip and roof panel is its own object, stills are matched against references, and the film opens on the input itself, assembles the house part by part on top of it, brings it to life and walks inside. Use when someone wants a plan, a sketch, a brochure page or a description of a house, an apartment, a villa or a room turned into 3D, renders, a walk-through, a "build" video or an architecture visualisation. 한국어 요청도 이 스킬이다 — "스케치로 3D 집 만들어줘", "분양 평면도(이미지)로 3D 아파트", "참고 사진처럼 집 지어줘", "집이 조립되는 영상", "도면 위에 집이 지어지는 영상", "건축 조립 애니메이션", "평면도로 집 안 걸어 들어가는 영상", "3D 집 렌더와 내레이션 영상", "DWG·DXF 도면으로 조립 영상", "CAD 평면도로 집이 지어지는 영상", "조경 도면으로 정원·공원 3D 영상", "분양·청약 단지 3D 영상(공사 과정부터 집 안까지)". DWG/DXF 도면으로 실내 렌더 한 장만 만드는 일은 cad-interior-render가 맡는다.
---

# Blueprint

One input, one Blender scene in code, a set of stills, one film. Nothing is modelled by hand and no 3D file of the
house exists: the scene is a Python script that Claude writes, renders, looks at and fixes.

`SKILL_DIR` is the folder this file lives in. Renders go to `$BLUEPRINT_OUT` (default `SKILL_DIR/blueprint-out`). Run the commands below from `SKILL_DIR`.
Blender on Windows saves a relative output path (one not starting with `//`) under `C:\`, not the current folder: `--out tex`
or `image.save()` to `tex/a.png` writes `C:\tex\a.png`. The scripts here turn `$BLUEPRINT_OUT` and `--out` into absolute paths;
any path you hand Blender yourself (`--blend`, `render.filepath`, `filepath_raw`, a scratch script) goes through `os.path.abspath` first.

## What you need

- **Blender 4.2 or newer** on PATH as `blender` (tested on 5.2 and 5.3 with Cycles on an NVIDIA GPU; any OptiX or CUDA card
  works, 8 GB is enough with the steps in "Fit the card").
- **Python 3** with `pillow` (the counter overlay) and, for reading a plan image, `opencv-python` and `numpy`; for a
  DWG/DXF drawing also `ezdxf` (a DWG goes through ODA File Converter to DXF first).
- **ffmpeg** on PATH (or `FFMPEG=/path/to/ffmpeg`).
- **Optional:** `ELEVENLABS_API_KEY` for the music. Without it `tools/music.py` mixes the action sounds alone.
- **Optional, for furniture that fits the drawing:** the MCPWorld Blender connector's asset tools
  (`blender_search_assets`, `blender_get_asset`, `blender_acquire_asset`); without them the furniture is modelled.
- **Optional, for a voice-over:** a local Qwen3-TTS voice clone, set up in `~/.blueprint/tts.json` (`python`, `runner`,
  `ref_wav`, `ref_text`, `takes`) or the `QWEN_TTS_*` variables; see `tools/voice.py`. No TTS service is called.
- **Optional, on a laptop:** `~/.blueprint/render.json` `{"before": [...], "after": [...]}`, two commands (argument
  lists) that switch the maker's cooling profile to performance and back; see "Fit the card".

## First run

The materials and plants are CC0 from Poly Haven. Each house fetches its own into `$BLUEPRINT_ASSETS`
(default `~/.blueprint/polyhaven`) and skips what is already there:

```
python "$SKILL_DIR/houses/courtyard/fetch_assets.py"
```

The apartment's script also fetches four scanned trees and Kenney's Car Kit (CC0) for the town outside its windows.
Assets a person supplied for an earlier film are kept beside them and are looked for first: a retouched car pack at
`~/.blueprint/cars/cars.blend` (`BLUEPRINT_CARS`; made by `tools/carkit.py`, with its licence file next to it), sewn
furniture in `~/.blueprint/soft`, park trees in `~/.blueprint/park-library`. **Before modelling or downloading a
thing, look there and in `references/` for one already made**: the town's cars were coded twice and then fetched as a
toy-like kit while a licensed pack retouched for an earlier film sat on disk, and the person had to point it out.
Free licence-checked models downloaded for the community films sit in `~/.blueprint/blendkit`, `fab`, `sketchfab`,
`cgtrader` and motion clips in `~/.blueprint/mixamo`; each folder's `LICENCE.md` lists every asset with its licence,
credit line, imported size and caveats (which have readable text and use the `_notext.blend` beside them, which are
low-poly dioramas, which need a background behind their glass). Korean transit is code-built in `~/.blueprint/kit`
(city bus, metro EMU, subway exit/escalator/bus shelters with tactile paving) by `tools/korean_*.py`, each checked
against real photos and the legal dimensions listed in `kit/check/refs*.md`.

## The three houses inside

| House | Input | Folder | What it shows |
|---|---|---|---|
| **Courtyard house** | a pen sketch on paper (`sketch.png`) | `houses/courtyard/` | 14 x 14 m, a 7 x 7 m court with a red maple, tatami room, engawa, standing-seam ring roof. The film opens on the sketch, builds 2,444 parts on the paper in white clay with each system flashing its colour and a counter, then a wave from the maple turns paper into hillside and clay into cedar, washi and stone. |
| **Cliff villa** | 4 reference images | `houses/villa/` | A travertine pavilion on a headland at sunset, an infinity pool cantilevered over the cliff. The film runs in over the sea, builds the villa from tiles and blocks, fills the pool, lights it up and dives in through the open glass. |
| **Apartment** | a floor plan from a sales brochure | `houses/apartment/` | A 3-bedroom flat, walls traced from the plan's fill at its scale bar, doors and furniture read on a metre grid. A dollhouse view, then a walk through. |

Each house has `build.py` (the scene, stills), `film.py` (the film), `score.py` (the action sounds on the film's
timeline) and `music_plan.json` (an ElevenLabs composition plan). Copy the closest one for a new house.

A fourth template, **`houses/park/`**, builds a neighbourhood park from its landscape sheets (planting, facilities,
paving), see "A park from landscape drawings" below.

```
blender -b --factory-startup -P houses/courtyard/build.py -- tatami engawa corner --samples 192 --res 1920x1080
blender -b --factory-startup -P houses/courtyard/film.py -- --res 1920x1080 --samples 64
python tools/frameqc.py blueprint-out/courtyard/film --text
python tools/finish.py blueprint-out/courtyard/film blueprint-out/courtyard/finished
python houses/courtyard/hud.py --frames blueprint-out/courtyard/finished --out blueprint-out/courtyard/silent.mp4
python tools/music.py --film blueprint-out/courtyard/silent.mp4 --score houses/courtyard/score.py --plan houses/courtyard/music_plan.json --out blueprint-out/courtyard/final.mp4
```

`film.py` resumes (`longrender.resume_frames`): frames already on disk at the render's size are skipped and a frame a
crash cut short is deleted and rendered again, so running the same line again picks up where it stopped; `--overwrite`
renders everything again. A folder holding frames of another size is refused, so give a preview its own folder:
`--stills 0,6,13` renders single moments for checks, and `--step 3 --res 480x270 --samples 6 --out
blueprint-out/<house>/preview` is the preview of the whole film that the person reviews before 1080p (step 9).

After the render, before captions: `frameqc.py` fails on missing or damaged frames and on fireflies and names black
frames, blown-out white and frames that flash or jump (pass `--cuts` with the first frame of each new shot); `finish.py`
takes out the denoiser's boil with a motion-compensated temporal filter and adds a fine grain fixed by the frame number
(it dithers sky banding away before the encoder; `--vignette 0.15` for a soft corner, `--no-stabilise` for grain only).
Look at a few finished frames next to the raw ones before using them.

Four options every `build.py` and `film.py` takes, all off unless given (`tools/lookkit.py`): `--clamp 4` lowers the
ceiling on bounced light per sample from Blender's 10 (fewer fireflies, a little less light in a room lit by bounced
sun: compare the two stills); `--fstop 2.8` gives the camera a focus, on its target in a still and on the middle of the
frame in a film (`--focus <m>` fixes a still's distance); the villa takes `--haze 8000`, air you can see 8 km through.
At a house's lenses and distances an honest f-stop blurs only what is near the lens, and haze shows only over hundreds
of metres: they are for close shots and for big sites, not a reason to open the lens to f/1. `--bloom 0.3` adds a lens's
glow round what is brighter than `--bloom_over` (4.0 in scene-linear light; lower it until the windows glow), in the
compositor before the view transform.

What makes an interior read as a render is seldom the sampling. Check these on the first still (the apartment does
all four): a room lit evenly is a showroom, so expose for the sunlit patches and let the rest fall off (the apartment's
`--exposure 0.6 --sun 12 --sky 0.6`, its defaults); a sky HDRI with no ground leaves a high window looking down into
blue, so give the world land below the horizon; walls meet floors at a skirting board and cabinet runs are split into
doors; and no surface is one flat value: `lookkit.wear(material, smudge=, wave=, mottle=)` adds wandering roughness,
a slow rise and fall, and patchy colour in world space. Wear is the smallest of the four: at 960 px it is barely seen.
Then the furniture: a sofa or a bed made of rounded boxes is the first thing that says render. Sew them once with
`tools/softkit.py --items houses/<house>/plan.json --key furniture --out ~/.blueprint/soft` (cloth on the CPU, a few
minutes); the apartment's `build.py` uses what it finds there (`BLUEPRINT_SOFT`) and falls back to boxes. And leave
things out: a board and fruit on the worktop, a basket. Pictures hang on
walls: a frame stood on a low cabinet reads as left on the floor from across the room.

Three more things a real flat has, each in its own module beside the apartment's `build.py` with `add(G)` and a
`check(G)` that measures what it placed (`build.py --check` prints `CHECK outside`, `CHECK fixtures` and
`CHECK hardware`, an empty list is a pass, and `CHECK walls`, the tracing noise cleaned out of the wall strips):
`outside.py` puts a town below the windows (towers, low blocks, streets, trees and parked cars out to 1.5 km in the
collection `OUTSIDE`, hidden in the dollhouse and until the film's camera is inside, casting no shadow on the flat);
`fixtures.py` adds door casings and lever handles, switches, sockets, an intercom, ceiling cassettes, detectors and
diffusers on the wall face actually behind them, and the entrance door's frame, lock, closer and threshold;
`hardware.py` adds the oven, the extractor, the fridge's door split, wardrobe handles, a kettle, lit bathroom
mirrors, shower fittings, drains and a tiled splashback. Each registers close, face-on shots of its own work
(`outside_straight`, `outside_trees`, `fixture_*`, `rooms_*`): render those, not only the room shots. A new kind of
detail goes in a new module of the same shape, so several can be written at once without touching `build.py`.
Things learnt on them:
- The room's exposure burns outdoor colours to white, so the town's paint is darker than a paint chart and has no
  gloss (with a low sun in front of the camera a grazing highlight turned the whole ground white). A white car is
  0.24, not 0.8.
- Keying objects while iterating `collection.all_objects` crashes Blender: take `list(...)` first. Copies placed by
  `location` have a stale `matrix_world` until `view_layer.update()`, so a check that measures them calls it first.
- **Trees and cars come from assets, not from code.** Trees built from leaf clusters went through two rounds and
  still looked like a game from the balcony; coded cars read as boxes after two rounds as well. Within 350 m the
  trees are Poly Haven scans (one mesh per species, every tree an object sharing it, leaf alpha kept in front of the
  haze); the cars are the person's retouched pack when it is on disk, else the kit (a real silhouette but toy
  proportions: stretched to a car's length with the wheels kept round, repainted white, silver, grey and black).
  A vehicle there is no asset for is left out: the coded buses and vans were removed, not improved. The exception is
  a vehicle built against photos until it passes up close: the Korean city bus and metro EMU in `~/.blueprint/kit`
  took four review rounds each (photo comparison sheets side by side, a cross-review by the other model, a 1% sweep
  of every moving part for collisions) and are fine to use; a quick coded box still is not.
- Shared meshes are counted once in the face budget; what costs memory is the number of different meshes.
- A room without a window is black until it gets its own downlights (bathrooms, dressing room, laundry, hall).
- A door leaf that stops at the opening's edge leaks a line of light at each jamb: run it 4 cm into the walls.
- The film's opening sheet is drawn from `plan.json` when `plan.png` is not there (the brochure image stays with the
  person who brought it): without either the dollhouse stood on a black floor.

The walk through a room (`film.py`; `check_camera()` prints `CAMERA CHECK: N offences` with each one's time, and it
does not stop the render, so read the line before a long one): the camera stays at eye height and near level. On
every inside frame it measures the clearance to walls and furniture (0.45 m) and to the pendant (0.9 m); on every
sixth it casts a 16 x 9 grid of rays and names a frame where things nearer than 0.8 m fill over 35% of it, where the
pendant fills over 10%, or where the television is cut by the frame's edge or seen from beyond 45 degrees.
When something hangs in the camera's way, move the thing or the path, never the pitch: a
worker dodged the dining pendant by looking 27 degrees down, which tilted every wall, and the cause was a pendant
whose underside hung at eye height (1.62 m; it now hangs at 1.82 m).

Look at everything you add from every camera, not only the one you placed it for: each still shot and the first and
last frame of the film (`film.py --stills 8.6,23.5`). A prop that sits well in one view shows its back, hides behind
another or hangs in a corner of the frame in the next. Things learnt on the apartment:
- The glass of a Poly Haven glTF model imports as a dark opaque slab. A photo behind it renders black, and a glass lamp
  shade renders as a solid one (the apartment's pendant still does, and is kept that way as a look). Give such a pane
  the scene's own glass (`model_src` does it for picture frames) and look at the model close up once.
- `marble_01` is marble tiles with joints: fine for a worktop seen from across the room, wrong for a table top.
- Poly Haven has no modern fabric sofa and no modern dining chair (its sofas and chairs are antique leather). Sew the
  sofa with softkit and model the chair (the apartment's `chair`: round legs, a seat frame, a spindle back that leans).
- A preview is cheap, so make one before judging motion: the 8 s interior walk at `--res 480x270 --samples 6 --step 3`
  took 2 min 22 s on the RTX 5050 (78 frames, 1.7 s each, scene build included), the whole 24.6 s film about 8 min.

Things learnt building the transit kit (bus, EMU, street; 2026-12-06):
- Check a built thing against real photos, not memory, side by side on one sheet. The person caught yellow grab poles
  in a metro car (they are stainless), straps on one side only and pink/blue alternating seats (a bench is all
  teal-blue, pink is one pregnant-woman seat at its end); a city bus's poles are green-coated, not stainless.
- A sign or lamp is a box lit on its outer face only, with an opaque housing behind it: a single emissive plane also
  glows into the cabin. Wind every outward part (lamps, glass, plates) so its normal points out of the vehicle; the
  kerb side is where mirrored code gets this wrong.
- A red lamp brighter than about 1.2 emission turns pink under Khronos Neutral; separate tail, brake and indicators
  and leave brake and indicators off by default, so a daytime still does not look like a braking bus.
- Moving parts are driven from root custom properties with simple-expression drivers, so an appended kit still opens
  its doors and switches its lights with Python auto-exec off; keyframe the root property, not the part.
- Textures on moving parts read baked rest-position coordinates, never world or root object space (`lookkit.wear`
  is world space: not on a vehicle); otherwise the grime swims when a door slides.
- Find nodes by type, never by name: a Korean-locale Blender names a new World node "배경", and a script looking for
  "Background" rendered every check still with a black sky behind the windows.
- OCR (`kordoc --ocr`) a crop of the sign or panel, not the whole still: on a whole still window-frame corners read
  as digits.
- Self-checks run in the root's own space and restore the pose they found; a check that only passes at the origin,
  or only at a door's end positions, missed a door that hit the mirror from 3.75% open.
- Street furniture follows the 교통약자 이동편의시설 설치·관리 매뉴얼 and 교통약자법 시행규칙 별표1 (sources and
  pages in `kit/check/tactile_refs/`): handrails 0.85/0.65 m over every nosing, 32-38 mm, 0.3 m level ends; KS F
  4561 tactile blocks (36 dots, 6±1 mm) laid by `korean_street.tactile_field` 0.3 m before stairs and escalators.
  Lay only what the guideline requires (warning rows at stairs, escalators, crossings and the guiding line between
  them): a first pass that paved 20.2 m² looked wrong to the person and was cut to 9.0 m², and the yellow is a
  muted safety yellow, not saturated and not brownish. An escalator appended into a scene of another fps needs `retime(root, scene_fps)`.

## Building a new house

1. **Read the input into numbers, never into a mood.** A sketch: trust its dimension labels over its pixels (an image
   model draws a 14 m square 745 px wide and 670 px tall). A plan: find the scale bar, trace the wall fill, and read
   doors and windows by hand on a metre grid (`grid_view.py`); automatic opening detection puts doors across rooms.
   Write the rooms, walls, openings and furniture down as numbers before any geometry.
   A **DWG/DXF drawing** is read, not traced, with `tools/dxf_read.py` (metres, the drawing's own axes and origin):
   `layers` names the wall, door, window, furniture, planting and paving layers; `walls --walls <layers> --seal
   <window and door layers>` writes the walls as non-overlapping rectangles and the enclosed floor in the shape of
   `houses/apartment/walls.json` (look at its `--debug` picture); `dump --layers ...` lists every block insert
   (furniture, trees), outline, hatch (paving, beds), arc, text and dimension in metres, and `plan.json` is written
   from that list. What the drawing does not say (ceiling height, sill and head heights, furniture heights, the sun,
   the cameras) goes into `plan.json` with one line of reason each, and anything that is the person's call (storey
   height, a named finish) is asked before building. Read the notes against use: a wide opening onto a balcony is a
   door down to the floor even when the sheet says "window height 1,200" for every opening.
   When two sheets (or a label and the geometry) give different values for the same dimension, write down both with
   where each one is and what it affects, and ask which one holds: never take the newer file name, the average or a
   rescale of the whole drawing. Keep building whatever does not depend on it.
2. **Pin the look with 3-4 references.** Write image-model prompts for the views you will render (one high view, one
   room, one detail) and let the person generate them. They decide the materials, the light and the furniture.
3. **Build it the way a carpenter would.** Footings, sills, joists, posts, plates, tie beams, rafters, roof panels,
   cladding boards, floor boards, every tatami mat with its edging, every shoji with every kumiko strip, the glass,
   the furniture, the garden. Each one a separate object, tagged with its stage (`K.STAGE[0] = "frame"`): the film
   flies them in by stage and the counter counts them. Address repeated wings by a side and (u, v) coordinates so one
   function builds all four and the hips and valleys land on the diagonals.
   Loose furniture whose shape makes it real (sofa, bed, dining set, lamps, plants) can come from the MCPWorld asset
   tools instead: search in English with the size range, read a candidate before taking it (a buttoned leather
   Chesterfield does not belong in a new flat), acquire at 2k for what is near the camera and 1k for the rest, and
   place it with `K.fitted(path, x, y, (w, d, h), yaw)`. It keeps the model's proportions, matches the long side and
   warns when any axis misses by more than 5 cm: then take another asset, never squeeze this one. Built-ins sized by
   the drawing (wardrobes, kitchen runs and tops) stay in code. Record each asset's id, file, error, licence and
   source in `plan.json`, and copy the files next to the renders, not into this folder.
4. **Render stills next to the references and fix what differs.** Low resolution first (960x540, 32 samples), the
   reference beside the render, one list of differences, then fix and render again. Look for things that poke
   through: a beam end through a roof reads as a dot from above, a rock through a pool floor as a stain.
   When the stills are for someone else, have them judged by an agent that did not build them: it gets only the
   renders, the references and the plan picture, lists for each view what falls short with a number and a severity
   (high: a viewer sees at once it is not a photo; low: only on close inspection) and scores each view 0-100, and it
   never says how to fix. Fix the high ones that are a value (light, camera, colour) or a small change of form, leave
   cloth folds and extra props for later, ask the person where a finding argues with the drawing, and stop after two
   rounds or when only low findings are left. After every camera change look at the frame's outer 15% again.
   When the same finding ("looks CG", "flat") is still there after a fix, stop turning the same value. Decide first
   whether it is light and material, form and asset, or post: hold the camera and the geometry, change one thing
   (one tree or one sofa swapped for a real asset, one material), and say beforehand what the render should show if
   that guess is right. A simple form or a poor asset is not cured by light. Passing resolution and geometry checks
   is a different fact from passing as a photo; report them separately.
5. **Pick the light last, and show both.** Blue hour reads moody and can read gloomy; a bright day after rain (a low
   sun, wet boards, a pale sky) reads open. `build.py --look day|dusk` switches the whole scene.
6. **Film it building itself.** Open on the input: the sketch as a textured plane mapped so its plan is the real
   size, a top-down camera with a long lens that spirals down while the lens shortens (the plan keeps its size while
   the perspective opens). Fly the parts in by stage in white clay with a colour flash per system. Then one event
   that makes it real (a wave of materials from the focal point, the lights coming on), a slow hold, and a move
   inside. End on the reference room's own framing.
7. **Fit the card.** Motion blur on thousands of animated parts runs an 8 GB card out of memory. Bake bevel modifiers
   into the meshes before keying (Cycles treats a modified mesh as deforming), and use decimated copies of heavy
   scanned plants (`make_tree_lod.py`: Poly Haven conifers are 2-7 million polygons each).
   On a laptop, a balanced cooling profile can cut the GPU's power limit and keep it cut once the card reaches its
   target temperature (an RTX 5050 laptop went from 40 W to 21 W for the rest of the render, frames took three times
   as long, and a performance profile never cut it). If `~/.blueprint/render.json` exists, run its `before` command
   ahead of any render longer than a few minutes and its `after` command when the render ends, also when it fails or
   is stopped. Watch the first minutes with `nvidia-smi --query-gpu=power.draw,enforced.power.limit,temperature.gpu
   --format=csv -l 10`.
   Run `after` only when nothing else is waiting for the card: a runner that rendered one clip switched the profile
   back while the next clip's render was running (2026-12-08). In a batch, `before` once at the start and `after` once
   after the last stage and the assembly. If the machine switches the profile by itself (a scheduled task), read its
   log before a long render: the switcher on this laptop had failed every minute for six days on a state file two of
   its runs wrote at once, so a render sat at 21 W, 35 s a frame against 14 s, before anyone looked.
   One render at a time. Start a long render only when `nvidia-smi --query-gpu=utilization.gpu,memory.used
   --format=csv` shows an idle card, and start nothing else on the GPU (a preview of the same film, a second
   Blender, a TTS model) until it ends. A render another session started beside a 40 s film took its frames from
   7 s to 35 s and then blue-screened the laptop. Renders resume, so waiting costs less than sharing.
   While the card is busy, a comparison still does not have to wait: the apartment's `build.py --cpu` renders on half
   the cores (960x540 at 128 samples in about 2 minutes). Stills for comparing two versions only; films and final
   stills stay on the GPU.
8. **Score it on the film's clock.** `film.py` writes `timeline.json` with every landing, the wave, the lights and the
   dive; `score.py` puts a sound on each in its own material (stone, hollow wood, paper, metal). Find the music
   track's swell and pass `--offset` so it lands on the reveal.
   For a voice-over, write one sentence per line pinned to the film's moments
   (`houses/apartment/narration.json`: `{"at": "dive", "dt": 0.6, "say": "..."}` or `{"t": 0.3, ...}`) and pass
   `--narration`: each line is spoken by the local Qwen voice, cached, brought to -17 LUFS, and the music and action
   sounds duck under it. A warning names any line that runs into the next one; shorten it or move it.
   With the news-explainer-video runner (`tts_local.py`), digits, units and Latin words in a line are turned into
   spoken Hangul before synthesis (`12개` → 열두 개, `Have a daily AI` → 해브 어 데일리 에이아이); preview with
   `python -I <that skill>/scripts/pron.py check narration.json` and respell any word it marks as a guess.
9. **Check frames, not code.** Contact sheets every second of the film at low resolution before the long render.
   **A narrated film is approved three times, cheapest first: a plan film before anything is built, one 270p preview
   of the built scenes, then 1080p.** The plan film (`tools/animatic.py`) is the script spoken by the film's own voice
   over one generated still per shot (a `shot` field on the line that starts it, the lines after it keep it) with the
   film's captions, and a numbered sheet of the shots. Generate the stills with the machine's image model (Codex:
   `animatic.py images plan/shots.json --imagegen <codex_imagegen.py> --homes main,alt`, one job per account at a time;
   check the accounts' credit first); the plan is shown only when every shot has its image, a grey card with words is not a plan (the person, 2026-12-04). The
   person settles on it what the film says and shows: the opening hook, which rooms and places appear, what a route or
   a label should look like, every sentence and how it is read (the takes are named by their text, so the film reuses
   them). On the third presale film (2026-12-04) all ten points of the first preview review and the stray commas after
   it were of this kind, and each round of them cost a rebuild and an hour of 270p render; the plan film takes the
   voice time plus a few minutes. The stills are a brief, not the look: they are never cut into the film, and their
   text is drawn by the tool, never by the image model.
   After the 270p preview, a fix is checked the cheapest way that shows it, never with a whole new preview:
   a sentence, a reading or a comma: speak the line again, `clock.py frames`, and cut the approved 270p frames of the
   scenes whose length changed to the new length (trim the end, or drop frames evenly) under the new voice, minutes;
   a look (a colour, a sign, a piece of furniture): two to four stills of that scene; a camera move or an order:
   render only that scene at 270p, every other clip reused. The 1080p render then makes everything at its true length.
   The resumable job builds only the stages it still has to render for its preflight (`tools/longrender.py`); a
   pipeline that preflights every stage, reused or not, spent 38 of its 60 minutes of a one-line fix doing so.
   **Check first, then make the final: the first whole film the person sees is a 270p preview of every third frame,
   then 1080p. Nothing in between.** Render every clip at 480x270 (upright 270x480) with 6 samples and `--step 3`, cut
   it with the narration at a third of the frame rate and show that: the apartment's 24.6 s film takes about 8 minutes
   this way, against about 43 for every frame at 854x480. It settles what a preview is for, the path, the timing and
   the framing. What it cannot show is settled on stills, before it: materials, small fittings and the view outside on
   960x540 or 1080p stills (step 4), a caption's size on one 1080p frame. Compared side by side on the apartment
   (2026-12-03), 270p, 360p and 480p read the same for path and framing; 270p loses thin lines (chair spindles, a
   picture frame's edge) and its 6 samples leave blotches that may shimmer in motion, which is noise, not a fault of
   the scene. Go up to every frame at 640x360 and 12 samples only for a question the first preview raised and could
   not answer (a flicker, a fast move). Once the preview is approved, the 1080p render (a resumable job,
   `references/apartment-complex.md` section 5) is the only other full render. A presale film showed a 720p rough cut
   first, and its two hours of renders were then done again at 1080p (the person, 2026-12-03).
   **People are checked before a preview is approved, by number and on stills, not by watching the 270p film
   (the person, 2026-12-08).** On the Seocho film the 1080p render finished before the person saw a woman's head swing
   to the other chair in 0.7 s, a man perched on the edge of an armchair, a wrist bent back at 1.5 s of a meal and an
   empty fist in the air. Resolution was not the cause (360p would not have shown the speed or the posture; only the
   wrist is small enough to depend on it): nobody checked these. For every shot with a person, before the preview goes
   to the person:
   - head turn: yaw of the head per frame from the rig (no render needed); a look target that changes between two
     frames is the usual cause. A turn to another person takes 1.2-1.6 s, eased; flag any frame step above about 4 deg;
   - seat: hips on the cushion, back on the chair back, thighs supported, feet on the floor; a sitter whose pelvis
     hangs over the seat edge reads as a half squat;
   - hands: wrist flexion/extension per frame from the rig (flag a wrist bent back, or beyond about 45 deg in either
     way), a fist or pinch with nothing in it, a forearm that rotates the wrong way between two poses, a hand speed that
     jumps between frames;
   - then 960x540 stills (CPU is enough) of every frame range the numbers flag and of the hands at the moments they
     hold a cup, chopsticks or a spoon; look at them before the 270p film is cut.
   Fix by the cheapest check above (a pose or a timing: stills of that range, never a new whole preview).
   Before that long render, render about one second at 1080p from the busiest stretch (`film.py --from 21.5 --to 22`):
   it measures the frame time and shows what only full size and motion blur show. On the apartment (RTX 5050, 64
   samples, 2026-12-03) a frame took 35 s in the kitchen and 52 s facing the windows, so the whole 738-frame film is
   about 8-9 hours: run it overnight as a resumable job and tell the person that range. Its 1080p frames passed
   `frameqc.py --flicker` (boil median 0.5-0.6 levels), and the white dashes it counted as fireflies by the balcony
   plant were sun glints on its leaves smeared by the camera's turn: they sit in the same place in neighbouring
   frames and `--clamp 4` did not change them. Noise moves between frames; a glint stays.

## A park from landscape drawings

A landscape set comes as several sheets (planting, facilities, paving) over a shared base drawing (an xref). They are
read together into one scene, not one stage per sheet.

1. **DWG to DXF** with ODA File Converter (`ODAFileConverter.exe <in> <out> ACAD2018 DXF 0 1 "*.dwg"`), xrefs too.
2. **Clean the drawing into `site.json`** with `tools/site_prep.py site.config.json --out site.json --svg plan.svg
   --png preview.png`. The config, with a reason on every value, says:
   - the sheets and the xref;
   - the unit, when the xref has no `$INSUNITS`;
   - the window: the park only. A second copy of a plan (an answer sheet, a revision) is cut out here;
   - the layers that are notes;
   - which layers, blocks and sheets are curb, paving, hedge, shrub, groundcover, tree, facility;
   - the quantity table's layer, and overrides for rows whose symbol is not drawn, matched by count.

   It merges the sheets and drops every text, so no place name survives. It places inserts by their bbox centre (a
   play structure's insert point can lie outside the window). It reads species and heights from the quantity table.
   It writes `zones`: the regions the curbs close off, each `planted`, `hatched` or `open`. Its `selftest` (`site_prep.py selftest`) checks
   the xref, the excluded copy, the legend and that no text leaks. Check that the tree count per species matches the
   table, and grep the outputs for place names before showing anyone.
3. **Say what each zone is in `look.json`**:
   - `kinds` sets the default per kind;
   - `zones` overrides by id (a hatched play area is rubber, not pavers), each with its centre and a reason, because
     the ids change when `site.json` is rebuilt.

   A hatch on a paving sheet is paving. It is never a bed.
4. **Assets.** A manifest gives each species a model (a decimated `.blend` LOD, scaled to the table's H), the
   texture maps and an HDRI. Choosing, decimating and measuring the models is the slow part (about 20 minutes for
   12 species), so it is done once: `build.py` reads `--assets <manifest.json>`, else
   `~/.blueprint/park-library/manifest.json` when that exists, and every park reuses it. Keep the library out of
   temp folders, which get cleaned; a manifest that is named but missing stops the build. The build prints
   `N trees (M from models)`: when M is short, add only the missing species to the library (`make/` beside the
   manifest holds the scripts and notes of how its models were made). `--no-assets` gives stand-in trees for a first
   layout check. Facilities come from `facilities.py` and `facility_types.json`: one type per block,
   built to the block's own outline (rounded outlines round play equipment are safety zones, not pads).
   **Stakes.** Every tree the standards say to stake gets one, at the model's trunk foot, chosen by the quantity
   table's height and by where the tree stands (KDS 34 40 10:2024 4.3.1, LHCS 34 40 10:2020 3.1.9 and table
   3.1-3, KCS 34 40 10:2024 3.1.5): under 2 m none; 2.0-2.5 m two posts and a crosspiece (2각지주); above that a
   leaning tripod (삼발이, poles at 70 degrees, small / medium / large to 4 m / 5 m / over) for a tree in a bed,
   and a triangle stake (삼각지주) for a tree standing in paving up to 4.5 m; the tie at half the tree's height
   with a 15 cm buffer band bound above and below. The build prints the count per type. When the set has a
   staking detail or the project's own specification says otherwise, that wins: put `"stakes": {"<species>":
   "two" | "triangle" | "tripod" | "none"}` (or `"stakes": false`) in `look.json` with the sheet as the reason;
   `--no-stakes` leaves them all out. The standards leave pole thickness and depth to the design documents, so
   those are set in `build.py` with a reason each. Guy wires, linked stakes for groves and buried anchors are not
   built: say so when the drawing calls for them.
5. **Stills.** `blender -b --factory-startup -P houses/park/build.py -- --site site.json --look look.json --assets
   manifest.json --shots top,hero,play --res 960x540 --samples 32`. `top` is an ortho camera at 18 px/m that matches
   a 1920x1080 plan drawing of the same window; change `film_pose`'s `FILM_A` and `top()` together if your drawing
   frame differs. The ground beyond the park sinks to near-black, so no horizon or slab edge shows.
6. **Film.** Add `--film --fps 60 --samples 64 --res 1920x1080`:
   - **The shot:** the camera starts as a 3 km telephoto, equal to the top camera to within 3 px. It holds until
     `MOVE[0]`, then comes down and round to the oblique view while the field of view widens.
   - **Output:** `film/f####.png` (frame 0 and `MOVE[0]..MOVE[1]`), plus `film/film.json` for the compositor.
   - **Speed:** only the camera moves (persistent data), so a 1080p frame takes about 5 s on an 8 GB laptop card,
     and a 10 s film at 60 fps about 40 minutes.
   - **Compositing:** the line drawing turning into the 3D is done in compositing, over the static first frame. For
     example, a wipe with the plan's lines lingering behind its edge, ending in an alpha fade to whatever comes next.

## An apartment complex that is not built yet

A presale film (the blocks built in construction order, the finished complex, one unit, a furnished home) has its own
rules in [references/apartment-complex.md](references/apartment-complex.md): windows and kitchens follow the
complex's official documents (no glass curtain walls), site trucks are booked so they never touch, parked cars only
in a finished interior, licensed cars and furniture with credits, every scene's length from one narration clock
(never stretch or freeze a clip), and the long 1080p render as a resumable scheduled job. Read it before the first render.

Tools for it, all in `tools/` (each file's docstring has the options; each has a `--selftest` that needs no GPU and no
asset, the Blender ones run with `blender -b --factory-startup --python-exit-code 1 -P tools/<name>.py -- --selftest`):

- `traffic.py`: site trucks along rounded paths, booked so no two bodies touch (pure Python, imported by the route planner
  and the scene builder alike).
- `softkit.py` (Blender): beds, sofa and armchair as cloth simulations, one `.blend` of named parts per item, from an items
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
  `retries` times, every stage still to do built once without rendering before the first frame); `--plan`, `--smoke`,
  `--preflight`, `--stop`, `--status`.
- `frameqc.py`: per-frame checks of a frames folder (gaps, damaged PNGs, sizes, fireflies; warnings for black frames,
  clipped white, flashes and jumps; `--flicker` measures boil).
- `lookkit.py`: `clamp`, `focus`, `autofocus` and `haze` for a scene script (`--clamp`, `--fstop`, `--haze <visibility m>`):
  the haze is one camera-only slab of air that fades things to the horizon colour, so lighting and render noise stay as
  they were. `wear(material, ...)` takes the showroom finish off a Principled material.
- `finish.py`: temporal stabilise, optional vignette and frame-seeded grain into a new folder, resumable. Add it to a
  long render job as a `finish` step ahead of the assembly.
- `thumbnail.py <spec.json>`: the upload thumbnail from two frames (the pulled-out home in a red ring, the room it leads
  to), a 2-6 letter reaction and a small estimate tag, 1280x720 under 2 MB. The rule is in the reference's "Title and
  thumbnail".

## A walking route guide

A film of the walk from a subway exit to a complex's gate is a 3D re-creation of the street; street view (Kakao,
Naver) is only looked at, to learn what stands at each checkpoint, and none of it goes into the film. Read
[references/route-guide.md](references/route-guide.md) before starting. `tools/route.py` (plain Python) turns
coordinates from the kakaomap MCP into `route.json`: the path from one cached OSRM foot request (or manual waypoints),
the street from one cached Overpass request, building footprints with floor counts from VWorld's GIS건물통합정보 when
a key file is given (`--vworld-env`; the key is never printed or cached), turns, crossings (underpasses marked), and
checkpoints with street-view links and fields the agent fills after looking. `tools/route_scene.py` (Blender) builds
the corridor with the street kit at the checkpoints and Korean street fronts on the walls facing the walk
(`tools/facade.py`), walks a camera at eye height along it (whole, or round the checkpoints with cuts), writes the
2D caption data, and `--check` measures that the walk clears everything and that no text is in the scene except shop
signs: real sign lettering re-created by hand from the latest (2025) road view in an open-licence font, from the job's
`signs.json`, tagged `shop_sign` (never road-view pixels; logos as plain shapes; the rule and its legal basis are in the
route guide). Both have a `--selftest`.

## Rules that cost a day each to learn

- **`scene.render.use_persistent_data = True`** on a film render: over twice as fast with the same frames (compared on
  three stretches of a construction film with animated parts: no pixel differed by more than 40 of 255).
- **A sky HDRI has its own sun.** Cap it (Vector Math MINIMUM with 2.0) and let the Sun lamp cast the only shadows, or
  shadows double and bright dots appear.
- **Overlapping faces on one plane give black dots.** Offset them.
- **Specular keeps far ground grey.** A dark ground still reads grey at a grazing angle because it reflects the sky.
  Fade the specular out with the colour.

- **Tone mapping:** Khronos PBR Neutral. AgX turns a sunset orange into beige.
- **Glass:** thin, Transparent mixed with Glossy by Fresnel, no refraction. Smooth shading on an unbevelled box
  turns glazing into lenses; smooth only with a bevel and harden normals.
- **Poly Haven "set" files** (a row of shrubs, a heap of rocks) are split into single plants (`model_variants`).
- **A Mix node clamps its factor** by default: turn `clamp_factor` off for a sun disc or a halo added over a sky.
- **Painted tile joints double up** once a slab is cut into real tiles for the film: drop the painted joints there.
- **The camera never faces a blank wall at close range.** Coming in through an opening it turns round to the view
  in the opening, then pulls back into the room.
- **Films run a length that is not round** (18-25 s), and each house gets its own.
- **Images in the repo:** only what the person owns or CC0. A brochure plan stays with the person who brought it.
- **Each film picks its fonts, and only from open-licence fonts the project carries.** Choose them for the film the
  way the news-explainer-video skill picks a theme (`references/theme.md`: a pair from the Google Fonts with a Korean
  subset, all OFL, different from the last films), one pair for the 3D letters (station names, card titles) and the
  burned-in captions alike, and copy the files with their licence into the project's `assets/fonts`. Never a system
  font: the third presale film used Malgun Gothic everywhere, which is licensed to one Windows machine, so its 3D
  letters could not move to a cloud GPU unchanged (2026-12-04). Builders read the font relative to themselves, with an
  environment override; variable fonts open at their thinnest weight in Blender, so use one file per weight.
- **A cloud GPU (Modal) renders the same stages, the laptop assembles.** What it took on the third presale film:
  Blender of the same version for Linux in the image; the inputs on a volume with every Windows path in a JSON turned
  into the container's; the project copied into the container (builders resolve their own path and refuse output
  outside ROOT/out, so a symlink farm fails); OpenImageDenoise on the GPU, because the containers lack OptiX's
  denoiser weights (`nvoptix.bin`) and every render failed at the denoise step; frames downloaded to where the local
  pipeline looks for them, so it skips Blender and only publishes and assembles. Modal runs GPU functions only with a
  payment method on file, and raises the usage limit when one is added: set the usage limit to the free credit and
  the spend limit to 0 so nothing is charged. In Git Bash, `modal volume` remote paths need `MSYS_NO_PATHCONV=1`.
  The fourth film's Shorts (2026-12-09) found a shorter way, with builders that hold Windows paths: mirror the laptop's
  paths in the container instead of rewriting them (inputs at `/D:/tmp/...`, HOME at `/C:/Users/<name>`, `C:` and `D:`
  links in the builder's working folder so its own `"D:/tmp/..."` strings land on the same files, `/c` and `/d` links
  for the paths Blender turns them into). Take each stage's command, frames, size and samples from the local render
  script's own functions, so the two paths cannot differ. Add a startup script that prints every image, library, font
  or sound file the scene points at and the container lacks (Blender only warns), and expect none before `--final`. A
  builder that picks the OptiX denoiser while it builds fails a dry run in a container without a GPU: dry-run that one
  on the smallest GPU. A builder whose output path is a literal relative to the current folder fails there: derive it
  from the file (`HERE.parents[1] / "out/..."`). Measured: 1,340 upright 1080x1920 frames at 2.0-4.7 s a frame on L40S
  (4 cores, 16 GiB), 21 minutes wall clock, about $4.32 with the dry run and a four-frame measure per stage, against
  6.6 hours estimated on the laptop. Offer it for any final render longer than an hour.
- **Build every stage before a long render renders any.** Each scene script takes `--dry` (build the scene against the
  current inputs, then exit before the first frame) and the long render runs all of them first (`longrender.py` stage
  `dry`). A scene copied from another film with that film's narration lines built in failed in 5 seconds, three and a
  half hours into a night render, and sat failed for an hour after the wait for the job had timed out.
