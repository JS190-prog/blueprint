# A landscape film from code alone (GLSL, no Blender)

An aerial film of nature with no Blender scene and no asset: a snowy conifer forest over a frozen stream, a rocky
peak with cloud at its waist, an alpine lake, a tropical beach with surf, a river at sunset. Every pixel is computed
by one fragment shader (`tools/glfilm/landscape.frag`) that ModernGL renders off screen and pipes to ffmpeg. Use it
for an opening flight over a site's country before the house appears, a mood film, or when the drawing is a place
rather than a building. The general method (stills first, the cheapest preview, then 1080p) stays in `SKILL.md`.

| File | Role |
|---|---|
| `tools/glfilm/render.py` | the shot list, camera keys on a Catmull-Rom path, cross-fades, tiles per draw, supersampling, ffmpeg, the height probe |
| `tools/glfilm/landscape.frag` | eroded fbm terrain with a peak, a basin and a river; SDF conifer, broadleaf and palm trees; water; clouds; height fog; ACES |
| `tools/glfilm/landscapes.json` | the five-shot example above (38.2 s), the starting point for a new film |

`uv run tools/glfilm/render.py ...` installs `moderngl` and `numpy` from the script's PEP 723 block. ffmpeg must be on PATH.

## Steps

1. **A reference film becomes a list of shots.** `ffmpeg -i ref.mp4 -vf "fps=1/2,scale=480:-1,tile=4x3" sheet_%02d.jpg`,
   then for each shot: the biome, camera height, direction of travel, sun height and length.
2. **Write the shot list.** Copy `landscapes.json` into the job's folder. Each shot has `scene` (overrides on top of
   `DEFAULTS` in `render.py`) and `camera` keys (`t`, `pos`, `look`, optional `fov`, `roll`). A key that is not in
   `DEFAULTS` is refused, so a misspelt value never renders silently.
3. **Measure the ground before placing a camera.** `--probe shot@x,z,span` prints the height at the point, the lowest
   and highest over the square, the share under water and a 5x5 table. Keep the camera at least 50 m above the ground
   it passes; when the water share is wrong, change `terrainOffset` or `waterLevel` first.
4. **`--dry` must pass** before anything else: it compiles the shader, checks the shots, checks every frame's
   cross-fade weights sum to 1 and the camera passes every key, renders a small frame of each shot and estimates the
   final render time. Run it again after every change to the shot list.
5. **Stills.** `--stills <dir>` writes stills at 10, 50 and 90% of each shot and `contact_sheet.png` (480x270). What
   that size cannot show (tree shapes, water colour) gets `--still shot@sec --res 960x540 --quality 1 --aa 2 --out x.png`.
   Open them before changing anything.
6. **The whole film as the cheapest preview, approved before the final.** `--preview --out preview.mp4` is 480x270,
   every third frame, low quality: path, timing and cross-fades (38 s of film in about 15 s). No full render at an
   in-between size.
7. **Final.** `--out film.mp4` renders at the JSON's `res`, `fps` and `aa`; tell the person the `--dry` estimate first.
8. Sound: `real-sound` for music and effects, checked with `earshot`.

Write every output path as an absolute path (under `$BLUEPRINT_OUT/<job>/`).

## GPU

- On a hybrid laptop OpenGL lands on the integrated GPU unless told otherwise. `--gpu nvidia` (the default) sets the
  Windows graphics preference "high performance" (`HKCU\Software\Microsoft\DirectX\UserGpuPreferences`,
  `GpuPreference=2`, other flags kept) for the interpreter that creates the context, uv's base `python.exe`. The first
  run prints `set Windows GPU preference`; the first line of every run, `GL renderer:`, must name NVIDIA, and a
  warning says when it does not. The preference applies to every program run by that `python.exe`; delete the value
  to undo it. `--gpu any` leaves the preference as it is, so after it has been set the render stays on NVIDIA.
- One render at a time, as for Blender: when the renderer is NVIDIA the script stops if `nvidia-smi` shows over 30%
  use or over 2 GB in use. Wait; `--force` only when the person asks to share the card.
- A draw over 2 s makes Windows reset the driver (TDR). The final is drawn in 6 horizontal strips with a `finish()`
  after each; if frames come out black or the driver resets, `--tiles 12`.
- Measured on the RTX 5050 laptop (2026-12-15): a 1080p frame at aa 2 takes 0.28-0.84 s by shot (the lake the
  longest), the 38.2 s example about 11 minutes.

## Shot list

```json
{
  "fps": 30, "res": [1920, 1080], "aa": 2, "xfade": 1.2,
  "defaults": { "sunDir": [0.5, 0.45, -0.4] },
  "shots": [
    { "name": "lake", "duration": 8, "fov": 55, "scene": { "...": "..." },
      "camera": [ {"t": 0, "pos": [700, 650, 700], "look": [0, 0, 0]},
                  {"t": 8, "pos": [200, 500, 800], "look": [-200, 0, -100], "fov": 50, "roll": 3} ] }
  ]
}
```

- A shot is longer than twice `xfade`; neighbours overlap by `xfade` seconds and dissolve.
- Two keys or more; with three or more the camera follows a Catmull-Rom curve through them. Looking straight down is fine.
- `uTime` is the shot's own time, so ripples and clouds start from 0 in each shot.

## Scene parameters

Metres, y up. `DEFAULTS` in `render.py` is the source; the JSON's `defaults` go on top, then each shot's `scene`.

**Terrain**: `seed` (another land, same values); `terrainScale` (900 hills to 2600 ranges); `terrainHeight` (50 flat
to 700 mountains); `terrainOffset` (raises or sinks it all: the first handle on how much is water); `tilt`
`[dh/dx, dh/dz]` (a coast: `[0, 0.06]` puts the sea at low z); `peak` `[x, z, height, radius]` (a gaussian peak with
ridged noise, height 0 = off); `basin` `[x, z, depth, radius]` (dig below the water level for a lake); `river`
`[amplitude, wavelength, width, depth below water]` along z, with boulders in its bed (width 0 = off); `riverX`.

**Surface**: `snowLine` (snow above, on steeper faces the higher it goes); `snow` (0-1 everywhere, trees too);
`grass`, `grass2`; `rock`; `sand`; `sandWidth` (the sand band above the water; trees grow only above it).

**Trees**: `treeDensity` (0 skips trees); `treeSize` (the cell one tree takes: shrubs 5, conifers 7-9, palms 9);
`treeHeight`; `treeType` (0 conifer, a ragged cone with whorls; 1 broadleaf, a lumpy ellipsoid on a trunk; 2 palm, a
leaning trunk under a star of drooping fronds); `treeLine`; `treeClump` (0 even to 1 groves and clearings);
`treeColor`, `treeColor2`. Trees are drawn to about 1.2 km at quality 0 and 3.5 km at quality 1; past that the ground
takes the canopy colour.

**Water**: `waterLevel` (default -10000, none); `waterShallow` (multiplies the bed seen through shallow water);
`waterDeep`; `waterClarity` (metres: tropical sea 9, lake 5, sunset river 2, winter stream 1.2); `waterRough`
(calm lake 0.05-0.12, sea 0.3); `surf` (0-1 swell and white foam toward the shore); `ice` (0-1 frozen).

**Light and air**: `sunDir` (y is height: sunset 0.06-0.12, noon 0.7); `sunColor` (colour times strength: day
`[1.6,1.45,1.25]`, sunset `[2.4,1.35,0.65]`); `skyZenith`, `skyHorizon`; `fogDensity` (0.00004 clear to 0.0001
hazy mountains), `fogFalloff`, `fogColor`; `cloudCover` (0 removes clouds and their shadows); `cloudHeight` (below the
peak, cloud wraps its waist); `cloudScale`, `cloudWind` (m/s).

**Post**: `exposure` (default 0.7), `saturation`, `contrast`, `vignette`; ACES, gamma 2.2, a 1/255 grain.

## The five example shots

| Shot | The values that make it |
|---|---|
| Snow forest and stream, looking down | `snow 1`, `snowLine -1000`, `river [40,400,14,2]`, `terrainHeight 50`, conifers `treeSize 9, treeHeight 14, treeClump 0.85`, low sun `y 0.38`, camera 160 m above the ground |
| Rocky peak | `peak [0,0,1900,1100]`, `snowLine 1350`, `treeLine 1150`, `cloudHeight 1500` (at the peak's waist), camera circling 2-3 km out |
| Alpine lake | `basin [0,0,260,520]`, `waterLevel 0`, `sandWidth 0.4`, conifers, `waterRough 0.12` |
| Tropical beach | `tilt [0,0.06]`, `surf 1`, `waterClarity 9`, palms `treeType 2`, camera over the sea looking along the coast |
| Sunset river | `river [140,700,55,6]`, broadleaf trees, `sunDir [0,0.12,1]`, camera following the river into the sun |

## What went wrong, and the fix

| Symptom | Fix |
|---|---|
| Everything milky | halve `fogDensity`; at sunset warm `fogColor` |
| Sand, snow or grass burnt white | albedo 0.6 or less; `exposure` 0.6-0.7 for the shot (the sun term is large, ACES saturates near 0.8) |
| Shadows too blue | less saturated `skyZenith` |
| River banks are cliffs and one side is all shadow | the land stands too far above the water: lower `terrainOffset`, `terrainHeight`, check the bank with `--probe` |
| Spires on the peak | the peak's ridged octaves are too strong (`bb *= 0.38` in the shader): lower them, or widen `peak` |
| Distant trees shimmer | final at `aa 2` or more; then shorten the tree distance in `treeFade` |
| Black frames, driver reset | `--tiles 12` |
| Camera inside a hill | `--probe` the path, raise the keys or add one between |

## Extending the shader

- A new value is a `uniform` named `u` + capital in the shader and the same name without `u` in `DEFAULTS` with its
  default; `--selftest` fails when one is missing from the shader. No default in the shader (a uniform starts at 0
  and the scene breaks quietly).
- **Anything that stands up from the ground is a distance function, never a height added to the ground.** The trees
  were heights first: seen at an angle every tree became a mound down to the ground, a palm a tent of fins. As SDFs
  (cone, ellipsoid, trunk, frond sheet), `min`-ed with the terrain's distance in `sceneDist`, they have trunks,
  overhangs and real shadows.
- Look at a contact sheet before and after every change.
- Ideas, only when needed: volumetric cloud (march 12-24 steps through the layer); boulders as half-buried
  ellipsoids in the same cells as the trees; a moving sun (a `sun` field on the camera keys, interpolated like `fov`).

## In the browser

The same shader runs as WebGL2 in two MCPWorld theme items: the video technique `alpine-glide` (one 6.9 s flight
over a lake toward a snowy massif) and the webslide deck `glsl-terrain-flight` (seven slides, a flight between
landscapes on each slide change). Fetch them with `mcpworld_theme_catalog` (`id`, `file`) when a web deliverable
needs this look. Capturing them in a browser without a GPU (SwiftShader) needed a smaller internal buffer and fewer
steps: a 1080p frame there took over a second.
