# Apartment interiors

## Render options

Four options every `build.py` and `film.py` takes, all off unless given (`tools/lookkit.py`): `--clamp 4` lowers the
ceiling on bounced light per sample from Blender's 10 (fewer fireflies, a little less light in a room lit by bounced
sun: compare the two stills); `--fstop 2.8` gives the camera a focus, on its target in a still and on the middle of the
frame in a film (`--focus <m>` fixes a still's distance); the villa takes `--haze 8000`, air you can see 8 km through.
At a house's lenses and distances an honest f-stop blurs only what is near the lens, and haze shows only over hundreds
of metres: they are for close shots and for big sites, not a reason to open the lens to f/1. `--bloom 0.3` adds a lens's
glow round what is brighter than `--bloom_over` (4.0 in scene-linear light; lower it until the windows glow), in the
compositor before the view transform.

## Interior lessons and walk-through camera checks

What makes an interior read as a render is seldom the sampling. Check these on the first still (the apartment does
all four): a room lit evenly is a showroom, so expose for the sunlit patches and let the rest fall off (the apartment's
`--exposure 0.6 --sun 12 --sky 0.6`, its defaults with `--plain`); a sky HDRI with no ground leaves a high window looking down into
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
- Poly Haven has no modern fabric sofa and no modern dining chair (its sofas and chairs are antique leather) (as of 2026-12-03). Sew the
  sofa with softkit and model the chair (the apartment's `chair`: round legs, a seat frame, a spindle back that leans).
- A preview is cheap, so make one before judging motion: the 8 s interior walk at `--res 480x270 --samples 6 --step 3`
  took 2 min 22 s on the RTX 5050 (78 frames, 1.7 s each, scene build included), the whole 24.6 s film about 8 min.
