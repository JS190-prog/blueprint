# A walking route guide film

"From subway exit 2 to the complex's gate": a film that walks the way at eye height through a 3D re-creation of the
street, with the route drawn on the pavement and an arrow at each turn. Street view is where the agent looks to learn
what the street is like; nothing of it goes into the film. The general method (stills first, a 270p preview, then
1080p, one narration clock) stays in `SKILL.md`.

## Why street view is a reference only

- The panoramas are Kakao's and Naver's imagery. Their terms decide what may be done with them; this workflow does
  not rely on any use beyond looking at them in a browser, so it does not need an answer to that question. Read the
  current terms before doing anything more with a capture.
- Faces, number plates and shop signs are in them. A re-creation has none of these.
- Panoramas along one walk come from different dates and cars (on the test route: 2023-07 at the station, 2025-11
  at the underpass and the gate), so cut-together captures jump in light, season and position.

Screenshots are working references in the job folder (`job/refs/`), next to the comparison sheets. They are never cut
into a film, never committed and never uploaded, which is also why they need no blurring.

## The steps

1. **Coordinates with kakaomap.** `search_places` for the exit (`경기광주역 2번출구` gives the exit itself, category
   지하철출구) and for the destination (`... GATE1`, category 입출구, when the complex's gates are listed; else the
   complex and then the gate read off the street view). `get_route(mode="walk")` between them returns the distance,
   time and step guidance (exit number, "횡단보도 이용", road names) but **no coordinates** (checked 2026-12-06), so
   paste it into the spec's `kakao` field as a cross-check and let the router give the line.
2. **`route.py plan`.** Writes the spec (example below) and runs
   `python -I tools/route.py plan spec.json --job <job>`: one OSRM foot request (FOSSGIS
   `routing.openstreetmap.de/routed-foot`) and one Overpass request for buildings, roads, footways, crossings,
   subway entrances, gates and trees along the route plus `corridor_m`, each cached in `job/cache/` and never sent
   again for the same request. When overpass-api.de answers "at capacity" (it did, twice, on 2026-12-06) the run
   stops; there is no retry loop: run again later or name another public instance with `--overpass-url`
   (`https://overpass.kumi.systems/api/interpreter` worked). Without a usable OSRM answer the spec's manual
   `waypoints` are the line. `--offline` refuses the network altogether. The kakao length is compared (warning over
   20%), and `python tools/route.py plot job/route.json --out plan.png` draws carriageways, footways (tunnels purple),
   the router's line, the walk line, crossings and checkpoints.
   With a VWorld key (`--vworld-env <dotenv>`, see "VWorld buildings" below) the same run also fetches building
   footprints with floor counts over the same box; the buildings the scene builds are `route.json` `buildings`.
3. **Look at every checkpoint.** Open each checkpoint's `links.kakao_roadview` in the T3 browser. It opens the
   nearest panorama and redirects to `https://map.kakao.com/?panoid=<id>&pan=<deg>&...&map_attribute=ROADVIEW...`;
   set `pan` to the checkpoint's `heading_deg` (compass degrees, the same convention) to look along the walk, and
   turn round for what is behind (the exit the walker comes out of). For Naver, `links.naver_map` opens the map at the
   point; a panorama opens by its id as
   `https://map.naver.com/p?c=<lon>,<lat>,19,0,0,0,dh&p=<pano id>,<pan>,<tilt>,<fov>,Float`. The id of the nearest
   one came from the open Naver map page itself (`fetch('/p/api/panorama/nearby/<lon>/<lat>/3')` in the page gave
   `{"id": ..., "photodate": ...}`), an internal endpoint seen on 2026-12-06 and used by hand from the map page; no
   tool here calls it. A first visit shows a 거리뷰 설정 dialog over the panorama: close it. Save a screenshot of each
   view to `job/refs/<cp>_<service>_pan<deg>.png` and close the tabs when done.
4. **Fill `observed`** in `job/route.json` for each checkpoint, from what was seen (never from the OSM hints alone):
   `what` (a sentence), `kit` (one or a list of `subway_exit_stairs`, `subway_exit_escalator`, `bus_shelter`,
   `smart_shelter`, `bus_pole`, `crosswalk`, `crosswalk_signals`, `gate`, `bollards`, or `"none"`), `side`
   (`left`/`right` of the walking direction when the sidewalk side matters), `sidewalk_width_m`, `kerb`, `trees`,
   `building_edge`, `subway_exit` (number, stairs/escalator), `crossing` (signals, markings, length), `bus_shelter`,
   `gate`, `facing_deg` (the compass direction an exit's street side faces), `screenshot` (paths, `;`-separated),
   `looked: true`, and `confidence` 0-1. `osm_hint` is what OSM says nearby (subway entrance refs, bus stops with
   `shelter=yes`, gates, crossing tags) and is only a pointer to look. Then `python -I tools/route.py walk
   job/route.json` moves the walk line to the observed sides and widths, and `python -I tools/route.py check
   job/route.json` lists what is unfilled (exit 1 until every checkpoint is looked at, has a kit or `"none"` and a
   confidence).
5. **Build and check the scene** (`tools/route_scene.py`, docstring for every option):
   `blender -b --factory-startup --python-exit-code 1 -P tools/route_scene.py -- --route job/route.json --out <out>
   --spans checkpoints --check`. Walls facing the walk within 30 m get a Korean street front (`tools/facade.py`,
   below); `--massing-only` keeps plain blocks. Then the street (`tools/streetscape.py`, below): markings, lamps,
   poles, signal masts, cars and site hoarding; `--no-street` leaves them out, `--placeholder-gate` keeps the old
   two pillars instead of the 문주. `--check` fails on the camera inside a building or a kit/gate/tree box, anything
   standing 0.15-2.0 m nearer than 0.5 m, the walk line on a carriageway outside a crossing, a checkpoint without a
   kit (or whose kit placed nothing) and any text object. Before measuring, the walk line steps round kit footprints
   (0.6 m, at most 2.5 m sideways; a bus shelter is passed behind, away from the road).
6. **Stills beside the street view.** `--stills cp00,cp07 --cpu --threads 4 --res 960x540` renders each checkpoint
   from 9 m before it looking at it (the start from 9 m after it, looking back at the exit), and
   `python tools/route.py compare job/route.json --stills <out>/stills --out job/compare` puts each still beside the
   first screenshot named in its `observed.screenshot`. A still named `s<metres>` (`--stills s215`) is taken at that
   distance along the walk, looking ahead, for street fronts between checkpoints. `--stills ... --dry` prints the share of each checkpoint's kit
   inside the frame without rendering. Fix what differs (sides, widths, missing buildings, kit choice) in
   `route.json`, not in the builder.
   **Stills from the road view's own spot** (`--views views.json`, a list of `{id, x, y, z, heading_deg, lens_mm,
   pitch_deg}` in scene metres and compass degrees, rendered to `<out>/stills/<id>.png`) make a fair side-by-side:
   the same place, heading and a similar lens. Kakao's road-view link
   (`https://map.kakao.com/link/roadview/<lat>,<lon>`) redirects to `?panoid=..&pan=..&urlX=..&urlY=..`; `pan` is the
   compass heading and `urlX/urlY` are WCONGNAMUL, which divided by 2.5 is Kakao's TM (GRS80, lat0 38, lon0 127,
   scale 1, false easting 200000, false northing 500000). Invert that to lat/lon numerically and put it through the
   route's projection. Use z 2.5 m (the road-view car's camera), lens 16 mm, pitch about 4 degrees. The pano can be
   tens of metres from the walk (the nearest car road) and years old: write its date beside it.
7. **The plan film and the clock** as in `SKILL.md` step 9: lines, voice, `clock.py frames`. The walk's length in
   frames comes from the clock (`--frames-json frames.json --scene <id>`); the walker's speed is what fits and must
   stay within 0.9-1.7 m/s, else the scene refuses (change the lines, or walk fewer metres). `--spans checkpoints`
   walks from 10 m before each checkpoint to 15 m after it and cuts between those stretches: the 549 m test route is
   129 m of walking (100 s at 1.3 m/s) instead of 7 minutes. An underpass or footbridge is always a cut, walked up to
   and away from (`route.walk_spans`). Every minute and metre a line says needs a claim (`clock.py claims`; `frames`
   refuses without): copy `route.json` `claims` into the script. `walk_kakao` is kakaomap get_route's time ("9분",
   source and date from `spec.kakao`); `walk_counter` is the counter's basis (the measured walk at kakao's pace).
8. **The 2D layer.** In the render and in `--dry` the scene writes, one row per output frame, `<out>/overlay_<shot>.json`
   (`left_m`, `left_min`, `next_turn` {`direction` 왼쪽/오른쪽, `in_m`} or null, the claims) and
   `<out>/anchors_<shot>.json` (where every checkpoint, the exit, the station, the gate and a school land on screen and
   whether something hides them: `overlay.Recorder`, ray-cast past the red ribbon and arrows). `tools/overlay.py compose
   spec.json` draws the place tags with leader lines, the counter ("남은 거리 / 도보 약 N분 / N m 앞 왼쪽") and the
   claims' footnotes into another folder; the rendered frames are never overwritten. Give the spec
   `"max_depth_m": 60` (corners 100 m away cluttered the first frame) and the film's own OFL font; tags step aside
   from the counter panel and footnotes wrap at their " · " joints. The exit and the gate carry their names; their
   checkpoints say 출발 and 도착, crossings 횡단보도, turns 왼쪽으로/오른쪽으로. The counter's minutes use
   kakao's pace (567 m in 541 s), not the film's walking speed, so the first frame says kakao's 9분. Checkpoint tags
   sit on the walk line 1 m up: at 2.4 m the street trees' crowns hid them. `--pick 55,2026` renders just those film
   frames (numbered 1, 2, ...) with their rows, to check the layer on a few stills.
9. **270p preview, then 1080p**, each a `tools/longrender.py` job with stages `opener` (the top-down map in which the
   red route draws itself, `--shot opener`) and `walk`; every stage has a `dry` command with `--expect-frames {count}`
   so the preflight refuses a scene whose frame count differs from the job's. Run `--preflight` first.

## The route as one 3D map shot

When the film only needs "this is the way, N minutes on foot" (an arrival guide where the host wants one map and no
street scenes, 더파인하우스 2026-12-11), `tools/route_map.py` renders the same `route.json` as a single shot: a dark
massing model, the red route drawing itself, a pin landing on the destination, one camera move from map-like to
leaning toward the house. It is made for an upright frame: the route is fitted into the window the player leaves
clear, and the run fails when the route leaves it by more than 3 % of the frame or buildings hide more than 12 % of the line.

- No text is rendered. `track.json` gives the two pins' places in every frame, and the film (Remotion, HTML) lays the
  name labels there. A second language then swaps labels without a new render.
- The frame count and the seconds at which the line draws come from a timing file the film writes from its
  narration. A narration in another language is a different length (Korean 122 frames, English 149 for the same
  sentence), so each language renders its own frames: about 2.5 minutes at 1080x1920, 48 samples.
- Preview at 270x480, `--step 3`, 8 samples first; `--check` alone prints the fit and writes `track.json` in seconds.
- Name the destination building (`--dest`) when the door is on a side a neighbour is nearer to: the default is the
  footprint nearest the path's end.
- Attribution is the route's own (OpenStreetMap ODbL; VWorld buildings CC BY).

## The upright short

- `--res 1080x1920` (preview 480x854, or 270x480 for stills) makes the walk a short: the lens is 24 mm x 0.72
  (references/apartment-complex.md, "Upright framing"), the camera looks 9 m ahead instead of 5 and 9 degrees down
  instead of 4, so it turns toward a corner earlier and keeps the red path in the narrow frame. The `2D` line of a
  `--dry` reports the share of frames with the path 6 m ahead in frame and with the next turn in frame while it is
  5-30 m ahead (test route: 97% and 90% upright, 94% and 100% landscape).
- **Opener** `--shot metro` (`--opener-frames`, default 2.5 s): 40% stepping out of a subway car (Sketchfab "Subway"
  by Monokuma_, CC BY 4.0, retouched, `~/.blueprint/sketchfab/korean_subway_interior`; credit it) through an opened
  door and the platform screen door onto a platform the scene builds (closed box, lit ceiling, no signs), placed 400 m
  east of the street; a cut; then the last seconds up the start's exit kit: on the escalator lane at the kit's
  0.5 m/s when the exit has one, else up the stairs at 0.55 m/s, and 0.7 m off onto the apron at 1.2 m/s. The floor
  under the climb is ray-cast on the kit (never dropping, so a ray through a tread joint is ignored). At real speed
  a 2-3 s opener rides only the last 0.6-0.7 m (the escalator's top flat): to show the incline, give the opener 5-6 s.
  The exit's kind comes from the start checkpoint's `kit`; on the test route that is `subway_exit_stairs`
  ("stairs (unconfirmed)"), so check the road view before calling it an escalator.
- Then the walk with `--spans checkpoints` and the counter, as in the film. A preview job is two stages, `metro` and
  `walk`, at 480x854.

`spec.json` of the test route:

```json
{"name": "gwangju-exit2-to-xi-gate1", "mode": "walk",
 "start": {"lat": 37.399292203698444, "lon": 127.25300375480991, "name": "경기광주역 경강선 2번출구", "kind": "subway_exit"},
 "end": {"lat": 37.4037979151192, "lon": 127.253136365867, "name": "광주역자연앤자이아파트 GATE1", "kind": "gate"},
 "router": "osrm", "walk_speed_m_s": 1.3, "corridor_m": 60, "side": "right", "sidewalk_width_m": 3.0,
 "kakao": {"distance_m": 567, "duration_s": 541, "steps": ["41m 이동(역동로)", "횡단보도 이용 21m", "489m 이동(역동로)", "왼쪽길로 15m 이동"]}}
```

## What the code decides, and why

- **Where the effort goes** (user decisions, 2026-12-06):
  - Buildings and landmarks come before cars and small furniture. The viewer finds the way by recognising buildings,
    so storeys, roof shapes, facade colours, shopfront bays and their signs are built first, starting with the
    buildings at each turn and decision point. Cars are background: a few, and none that hide a facade.
  - A test route that will not become a film stops at verification of a few opening checkpoints: `--check`,
    `--dry`/preflight and 3 stills or so. Full checkpoint-by-checkpoint matching is for a real job. Write what was
    left out into "Not built yet" instead of polishing it.
- **Projection:** east/north metres on the WGS84 tangent plane at the start (exact ECEF to ENU). Plane distances fall
  short of ground distances by about d³/6R², under 1 mm within 5 km. The ground is flat unless the job has NGII
  contour sheets and the scene runs with `--terrain`: neither OSM nor this VWorld key gives heights (see "Terrain").
- **The walk line is not the router's line.** OSRM's foot profile follows road centrelines where no sidewalk is
  mapped and leads from an exit straight to the centreline. `route.walk_line` moves every stretch that runs along a
  carriageway (within its half width + 0.5 m, nearly parallel) to that road's sidewalk: the side a checkpoint says,
  else the side the walker came from, else `side`; half the carriageway plus half the sidewalk, past a slip lane
  beside it, eased over 8 m. Carriageway widths are the OSM `width`, else `lanes` x 3.25 m, else a default per class
  (`route.CAR_ROADS`), each with its source in `width_from`.
- **Crossings** are where the walk crosses a centreline at more than about 30 degrees; carriageways whose kerb-to-kerb
  spans are within 6 m of each other are one crossing (a dual carriageway with its slip lanes was four ways on the test
  route). A footway with `tunnel`/`bridge`/`layer` at the crossing, or a road on a bridge, makes it an `underpass` or
  `overpass` checkpoint; a road in a tunnel is no crossing. On the test route OSRM's line crossed the 경충대로 at
  360-388 m and kakao's guidance did not mention it: OSM had the footway there as `tunnel=yes, layer=-1`.
- **Ends** are the spec's points (the exit, the gate), not the router's snapped ones (10.2 m and 6.6 m away on the test
  route).
- **Kit pieces** are appended whole from `~/.blueprint/kit/korean_street.blend`; the exit stands 2.6 m behind the
  start with its street side along the walk (or `facing_deg`), a shelter with its kerb line on the road edge, a
  crosswalk is white bars 0.5 m wide every 1.0 m across each carriageway, 4.0 m long (defaults: compare them with the
  street view), with dot rows behind both kerbs from `korean_street.tactile_field` (left out, and reported, when that
  module cannot be imported). The gate is a 문주 (`streetscape.build_gate`), built against the test route's road view:
  charcoal granite pylons either side of a 16 m opening, a 1.6 m beam at 7.6 m with a wood-tone soffit, a rust
  (corten) panel on the left pylon, a grey guard house with dark glass inside the portal on the right, two barrier
  arms; its name, gate number and building number come only from `signs.json` (see "Text in 3D"). Its way in is the checkpoint's observed `facing_deg` (compass), else the walk's last
  direction. Trees are the park library's zelkova LOD every 9 m beside the walk, never coded trees, and none beside
  the village's narrow roads (`streetscape.VILLAGE`), which have none in the road view. `--wind 4,30` (m/s, and the
  direction it blows to in degrees from east) moves them, since the walk passes within a metre or two of their leaves;
  off by default, and give every stage of a render job the same value.
- **Buildings: VWorld first, OSM where VWorld has none.** A VWorld footprint replaces every OSM one it overlaps
  (either centroid inside the other). Height: VWorld's `height` when it fits the floor count (2.4-6 m a floor), else
  floors x storey height by use (`route.STOREY_M`: houses and apartments 3.0 m; shops and offices 4.2 m ground +
  3.3 m upper; industrial 4.5 + 4.0; others 3.3), the source in `height_from`. Use comes from the 건축물대장
  main-use code in `usability` (`route.USE_GROUPS`: 01 house, 02 apartment, 03/04/07 shop, 14 office, ...); with no
  code, a `101동` block name or 10+ floors means an apartment; a name ending in 역, 역사 or 역 N번 출구 means a
  station. No floor count: the overlapping OSM height, else two shop storeys (7.5 m) for a footprint of 200 m2 or more
  and one storey (3.3 m) below that. A footprint the walk passes through (3+ path samples inside) is no building: it
  goes to `route.json` `sites` and `source.buildings_walked_through`. On the test route that was a 143 x 132 m block,
  1 floor above ground and 2 below: the aerial and the 2025 road view show a cleared lot behind white hoarding (the
  2021 road view still has the old workshop), not the station. The station is the footprint named 경기광주역사.
- **Sites** get white 3 m construction hoarding of vertical panels (`streetscape.plan_hoarding`) along the
  boundary on the walk's side, 4 m off the walk and off carriageways. In the test route's road view the hoarding
  stands at the road edge; 4 m is a margin for the walk line, not a measurement.
- **Stations** (`facade.build_station`): the footprint's minimum-area rectangle (rotating calipers), a curtain-wall
  hall to a 7 m eave and a parabolic barrel roof across the short side (rise 0.28 x width, at most 8 m, 24 segments,
  standing seams), glazed gables and a soffit, 1 m overhang; a 3.2 m band of dark tinted glass at the ground storey
  and a dark roof edge (fascia) at the eaves, so the hall does not read as one white mass. Its name panel comes from
  the sign table. (Until 2026-12-06 `route_scene.buildings` sent a plan without street-front edges to massing, the
  station's among them: the round-3 hall was never in the scene. A station plan is now built by its own builder.)
- **Street fronts** (`tools/facade.py`: a plain-Python plan, then the Blender build; `python tools/facade.py
  --selftest`): only walls at least 2.5 m long that face the walk (it passes on their outward side) within 30 m. Ground
  floor of shops, offices and public buildings, and of about half the 2-7 storey houses and villas: shop bays about
  3.6 m wide, a blank coloured sign band per bay, awnings on a quarter, a roller shutter on about one in eight. A
  glazed bay is cut 1.4 m into the block (one exact boolean per building, materials transferred): clear glass
  (Cycles transmission) 0.12 m behind the wall face with aluminium mullions and a door frame, and behind it a dim
  warm room with two ceiling light strips and one or two dark counters or shelves at the back. Without the room the
  glazing reads as flat grey panels at 480x270. Upper floors: a window grid (glass, frame, sill) at about 2.8 m pitch, wider panes
  on offices; on 2-7 storey houses and villas an outdoor AC unit under about a fifth of the windows and railings in
  front of full-height windows. A parapet on every wall, and an FRP water tank on a steel stand on most 2-7 storey
  roofs of 60 m2 or more. Wall finish per building (tile, face brick, paint, stone panels), UV-mapped so the pattern
  keeps its size: houses and villas up to 6 floors lean to face brick (as the village in the road view); whites are
  off-white with grime. All seeded by the building id: the same route gives the same street. Apartment blocks of 10+
  floors get no street front: they take the facade material below, as the road views show towers.
- **Every other building and the context blocks** (`route_scene.facade_material`), storey by storey from the
  object's own floor (object coordinates, so it holds after `--terrain` lifts a building; wall-aligned from each
  wall's normal, so any direction works):
  - Towers (10+ floors, 2.9 m storeys): a light 0.25 m slab edge at every floor, balcony glazing rows 1.6 m tall
    over a 0.7 m spandrel, a 0.6 m pier every 4.2 m, a mullion and a balcony rail across the glass; off-white walls
    with vertical colour bands (4 m of every 14 m: terracotta, orange, slate or taupe, as the 2025 road views show
    the complex and the 행복주택 tower); a dark crown over the top 6 m and a stone base under 4 m.
  - Other blocks (3.2 m storeys): framed 1.6 x 1.5 m windows every 2.6 m. Villas: yellow-brown or red face brick,
    or peach render. Low blocks: grey-beige render.
  - Shops (kind shop, or other/office of 2-8 floors: 근린생활시설): a 4.2 m shop storey of 3.6 m glazed bays in
    dark frames (the glass a warm interior colour, rough, so it does not mirror the sky) under a 1 m sign board,
    one muted colour per bay, a third of them white; on the storey above, a board between each pair of windows, as on
    the 근린생활시설 along the walk. No lettering in the shader: real lettering is a `signs.json` text object.
  - Tinted glass (0.13, 0.16, 0.19) at roughness 0.06; nothing glazed above the roof line; roofs grey; grime.
  - Packed per object into the pass index (bit 1 brick, bit 2 tower, 4-32 band colour, 64 shops) and the colour's
    alpha (height / 200 m): custom properties read through Attribute nodes came back 0 in Cycles.
- **Roofs** (`route_scene.roof_parts`, every massing and context block): a 0.2 m parapet along every edge (1.0 m,
  towers 1.2 m), on roofs over 60 m² a stair and lift house along the longest edge (towers 3 m, others 2.4 m with two
  outdoor units), in the building's own material and colour.
- **The other walls of a street-front building** (sides, back) take the same facade material as a second material
  (`route_scene.side_walls`), so they are not blank painted walls when seen from the walk.
- **Ground materials** are Poly Haven CC0 texture sets (`route_scene.pbr`, world XY): `asphalt_02` (worn dark asphalt,
  3 m tile), `rectangular_paving` tinted grey-beige (2 m), `concrete_pavement` for kerbs. The carriageway top is a
  strip of quads, each facing up: one n-gon over a road band that folds at a sharp bend triangulated partly upside
  down, and Cycles drew those triangles black (the cp00 and cp05 voids of round 3).
- **Context** (`python tools/route.py context job/route.json --vworld-env <dotenv> --radius 300`): the same VWorld
  layer in a box 300 m round the walk, one cached paged request; footprints overlapping the corridor's buildings or
  inside the corridor are skipped; massing at floors x 3 m (no floor count: VWorld's height, else 6 m), with the
  facade material. Test route: 534 features, 367 context blocks (43 overlaps, 2 in the corridor, 122 beyond 300 m).
- **Noise barriers** (`streetscape.plan_noise_barrier`) from a checkpoint's `observed.noise_barrier` {road, side_deg
  (compass, road to barrier), half_length_m, height_m, optional way (OSM id) and kerb_offset_m}: kerb_offset_m
  (0.8 m) outside the kerb, on the side_deg side, of the named way, else of the way furthest toward that side; a
  concrete base to 0.7 m, a green-grey translucent band to 1.5 m, then ribbed panels in alternating light grey and
  pinkish-beige bands about 1.1 m tall, posts every 4 m, gapped 3 m round the walk. Test route: the cp05 road view
  stands on 경충대로's southern carriageway (way 973885907) and the barrier runs along its northern edge, between the
  two carriageways, by a yellow edge line: way, 0.5 m, 6 m. No barrier is mapped in OSM; the 120 m either side is the
  observation's estimate.
- **Observed street furniture** (`streetscape.observed`, a checkpoint's `observed.furniture` list): what OSM does
  not map, read off a road view, each item with x, y from the pano's bearing and distance and a `source` (pano,
  pan, pixels). Kinds: `hatched_island` {between: [way a, way b], posts_on, post_pitch_m, max_gap_m}: the gore
  where the two kerbs are 0.3-10 m apart is cut out of the sidewalk slab to carriageway level, hatched yellow at 45
  degrees every 1.5 m, edged, with black-and-yellow chain posts 0.3 m inside way a's kerb (no lamp stands on it);
  `bus_shelter` {kit}: the kit's shelter at the observed point (or kerb_offset_m from the kerb), facing the nearest
  carriageway; `billboard` {axis_deg, face_deg, w_m, h_m, bottom_m}: column, post, frame, blank face; `pole`
  {height_m, arm_deg, arm_m, face_deg, signal, boards [{along_m, z_m, w_m, h_m, face_deg, rgb}], ped_face_deg}:
  replaces the planned signal masts within 15 m, boards blank; `planted_strip` {way, side_deg, width_m}: a kerbed
  hedge bed past the kerb, cut 1.5 m short of the walk; `banner` {w_m, h_m, z_m, bg, stripe, stripe_at}: plain
  colour on the nearest hoarding run; `tree` {h_m, species: a park-library LOD name} and `no_trees` {r_m} correct the
  rule-placed street trees.
- **Road widths:** a `width` tag, else `lanes` x 3.25 m, else the highway's default; a oneway way with neither tag
  is one carriageway of a dual road and gets half the default, at least a lane (경충대로's two primary ways were
  20 m each until 2026-12-06, which pushed the barrier 20 m back from the cp05 view).
- **Facade assets:** the AC unit and the roller shutter are Poly Haven models (CC0) in `~/.blueprint/polyhaven`
  (`LICENCE.md` there): `exterior_aircon_unit_notext_2k.gltf` (the rating sticker painted out; kordoc on the sticker
  crop read "E A x F 제 2" before, nothing after) and `rollershutter_door_notext_1k.gltf` (the graffiti panel left
  out). Imported once and instanced; a missing file becomes a plain box and a warning. Searched and not taken
  (2026-12-06): Blendkit's free water tanks and storefronts are Blendkit Royalty Free (not among the licences this
  workflow takes: CC0, CC BY, Fab Standard) or the wrong shape (a 6.3 m tower tank). A Korean rooftop tank is a panel
  box, which the code draws. Sketchfab and Fab were not needed for these pieces.
- **The street** (`tools/streetscape.py`: plain-Python plans, then one Blender build; `python tools/streetscape.py
  --selftest`). Traffic keeps right. Markings on main roads (`streetscape.MAIN`): a double yellow centre line and
  white dashed lane lines, cut at every crosswalk, and a white stop line before each crosswalk on the approaching
  lanes. Street lamps every 30 m on both kerbs of main roads (9 m pole, 2 m arm), 4.2 m park lamps along footway
  stretches. Concrete utility poles every 30 m along village roads (`streetscape.VILLAGE`) with three sagging wires.
  A vehicle signal mast at a signalled crossing (`crossings.signals`, or a checkpoint within 15 m whose kit includes
  `crosswalk_signals` or whose `observed.crossing.signals` is true): the pole on the approach's right kerb, the arm
  over its lanes, a three-lamp head, no sign text. Cars from `~/.blueprint/cars/cars.blend` (above): moving in the
  lanes of main roads, parked along village roads, 1.2 m or more off the walk, none on a crosswalk, only within 60 m of
  the walk, none within 8 m of a `--views` camera. Everything is registered as an obstacle for `--check`.
- **Sky:** Blender's physical sky (multiple scattering when the build has it, sun disc off, the sun lamp lights the
  scene), strength 0.18; the old gradient when the node is missing, with a warning.
- **Exposure** (`--exposure`, stops, default 0.0 with these materials): set so each audit still's median luminance is
  within 15% of its road-view capture's (`python tools/route.py views job/views_final.json --stills <out>/stills
  --out job/compare_v4` prints both, the capture without Kakao's title, inset map and buttons). Round 3's stills,
  with flat light materials, were 1.12-1.38 times brighter.
- **Black patches fail the views.** Every `--views` still is measured after rendering: the largest connected
  near-black patch (display luminance under 3%) must stay under 0.5% of the frame, else the run exits 1 naming the
  views (a hole, or a face Cycles draws from behind). Find the object by ray-casting from the view camera through
  those pixels (`view_frame` corners lerped to the pixel), not from above.
- **Text in 3D: shop signs only.** The guide is a red emissive chevron ribbon on the pavement (emission 1.4, red
  stays red under Khronos Neutral) and an arrow at every turn 2.6 m up; place names, distances and minutes are 2D
  captions. The one exception is the real lettering of shop and building signs, because a viewer finds the way by
  them (user decision, 2026-12-06):
  - Legal basis (checked by the user): 저작권법 제35조 제2항 lets works permanently shown on a building's outside or
    in a place open to the public be reproduced by any means (sale-purpose copies and the like excepted), and a plain
    shop name is not a work; showing it in a route guide is not use as a trademark.
  - Re-create every sign yourself: type the name as read from the most recent road view (2025 panos; skip older ones
    whose shops may be gone, as the 2021 panos at cp03/cp04 show) in a font whose licence allows commercial video
    (Pretendard, SIL OFL 1.1, carried in the job's `assets/fonts` with its licence). Match the colour, the layout
    (channel letters, a panel, a vertical panel, painted letters) and the place on the facade. Never paste or trace
    road-view pixels into a texture (that image is Kakao's). Logos: plain shapes and colours (7-ELEVEN: the name on
    green with three colour stripes), never a copied logo design.
  - The job keeps a sign table, `job/signs.json`: per sign the building id (or `gate`), text, type, colours, place
    (`face_to` a point, `along`, `z` or `z_from_top`), and the source pano id and date; signs it could not place go
    in `not_built` with the reason. `route_scene.py --signs job/signs.json` builds them as text objects tagged
    `shop_sign` (panels `shop_sign_part`); `--check` fails on any other text object.
  - Each `--views` still lists the signs it should show (`signs_expected`: in frame, not hidden, letters 10 px or
    taller); kordoc OCR of the still gives the hit rate per checkpoint.
  - The station tags of apartment-complex films (2D) stay as they are.

## VWorld buildings

- Layer `LT_C_BLDGINFO` (GIS건물통합정보, 국토교통부: footprints from 연속지적, attributes from 건축물대장) through
  the VWorld Data API (`https://api.vworld.kr/req/data`, `request=GetFeature`, `geomFilter=BOX(...)`,
  `crs=EPSG:4326`, `size=1000`, paged by `page`). Read per feature: `grnd_flr`, `ugrnd_flr`, `height` ("0" means not
  recorded), `usability` (5-digit main-use code, often empty), `bld_nm`, `dong_nm`. `route.vworld_layer` pages until
  `page.current` reaches `page.total`, checks each page's feature count against `record.current` and the sum against
  `record.total`, and stops without caching on any mismatch: no partial building sets.
- `LT_C_SPBD` (도로명주소 건물, 행정안전부) also answers with floor counts (`gro_flo_co`), but VWorld lists it as
  **CC BY-NC-ND** (download page dsId=30056, checked 2026-12-06). A film of extruded footprints is a derivative, so
  it is not fetched. GIS건물통합정보 is listed as **CC BY** (dsId=18).
- **The key** lives in a dotenv file outside the repository (`VWORLD_API_KEY`, optional `VWORLD_DOMAIN`), passed as
  `--vworld-env <path>` or `BLUEPRINT_VWORLD_ENV`, else the `VWORLD_API_KEY` variable. The code reads it and never
  prints, logs, caches or commits it. HTTP errors are reported without the URL. Other errors and VWorld's error text
  pass through `route._scrub`, which removes the whole key, its URL-quoted forms and any piece of it 8+ characters
  long (a truncated echo holds its start). An answer that echoes the key is refused. The cache file holds the query
  without key or domain (`api_key_embedded: false`), and the code refuses to write it if the key is in the text.
  Never open the dotenv file with a shell command or print a raw answer while probing: VWorld's 3D endpoint echoes
  the key in its XML error. Without a key and without a cache, the plan warns and uses OSM buildings only. An
  explicit `--vworld-env` that fails stops the plan. A cached answer is reused offline without a key.

## Terrain

The scene is flat. VWorld was tried first, with the same key, on 2026-12-06:

- Data API layer names for contours, spot heights and a DEM (`LT_L_SPCONTOUR`, `LT_L_CONTOUR`, `LT_P_SPOTELEV`,
  `LT_C_DEM`, `LT_L_N3L_A0010000`) all gave `INVALID_RANGE` ("data 파라미터의 값이 유효한 범위를 넘었습니다"): they
  are not in the data list, and the list's 입체모형 and 건물·시설 groups hold no elevation layer.
- The 3D server's DEM tiles (`xdworld.vworld.kr` `XDServer/requestLayerNode`, and `XDServer3d` on port 8080 and
  on https, `Layer=dem`, level 15) gave HTTP 200 with `<Error code="ERROR_DB_GENERAL">`. That open DEM tile service
  closed in 2019, when saving 3D data was restricted (https://www.vw-lab.com/52). The vworldmcp manual says the same
  of the 2D Data API: no heights, terrain or mesh.

So the heights come from 국토지리정보원 (NGII), downloaded by the user with their own account. The files are for
that user's own use: never committed, never redistributed, never sent abroad (준수사항).

**Download** (the user does this; the agent can open the page in the T3 browser):

1. `https://map.ngii.go.kr` → 국토정보맵 → 수치지도 → 수치지형도Ver2.0(SHP) 1:5000. Pick the map sheets (도엽) the
   route and its 300 m context cross: an 8-digit number per sheet (the test route: 37709050, 37710031, 37710041).
2. 다운로드. The user picks the 사용목적 and agrees to the 준수사항; that is theirs to do, not the agent's.
3. The files arrive as `(B010)수치지도_<도엽>_<연도>_*.zip`. Unzip each into `job/terrain/<도엽>/` (the zips can stay in
   `job/terrain/zip/`). Each folder has one SHP per layer: `N3L_F0010000` contours (fields 구분, 등고수치, UFID; every 5 m)
   and `N3P_F0020000` spot heights (수치, UFID), Korea 2000 central belt 2010 (EPSG:5186, read from the `.prj`), EUC-KR
   attributes. The platform's 90 m DEM is too coarse for a street; its 5 m DEM is by supply request.

**Build** `python -I tools/route.py terrain job/route.json --sheets job/terrain` (tools/terrain.py, stdlib only):

- Reads the contours and spot heights of every sheet folder, maps them from the sheets' Transverse Mercator into the
  route's metres (an affine map fitted on 49 points, worst residual 0.1 mm on the test route) and keeps what lies
  within 390 m of the walk.
- A spot height further than one contour interval (5 m) from a surface of the contours alone is not ground: an
  embankment, a viaduct or deck, a wall top. It is left out and listed (`spots_off_ground`). On the test route a
  50.4 m spot 64 m from the walk stands 10 m from a 40.5 m one, beside the elevated station: 6.3 m above the contours.
- Fills two grids by harmonic interpolation (each cell the mean of its neighbours, every contour sample and spot
  fixed; solved coarse to fine): 8 m over the context, 2 m over the slab. A harmonic surface has no peak or pit away
  from the data, so no height is invented, and there are no terraces (a cell between the 40 and 45 m contours is a
  blend, not the nearer one's value). Two 3x3 smoothing passes round the cone a lone spot height leaves.
- Writes `job/terrain/ground.json` (beside the sheets, never committed) and `route.json` "terrain" (the file, the
  walk start's height `z_ref_m`, which is the scene's z 0, and the numbers below). Exit 1 if a walk point has no height.

**Scene** `route_scene.py ... --terrain` (flat without it; it refuses when route.json has no terrain):

- The slab, carriageways, markings, crossings, hoarding, barriers and poles (meshes built in world coordinates) follow
  the ground vertex by vertex, cut on a 4 m grid first where an edge is longer, so the kerb stays 15 cm everywhere.
- A building's floor is the mean ground 1 m in front of its wall facing the walk (sampled every metre), so its doors
  meet the sidewalk; a concrete plinth fills down to its lowest corner where the ground falls away, and the uphill
  back sinks into the ground. On the wall line itself a bank rising from the pavement would set the floor below the
  doorsteps (vw57: 0.64 m). Its street front and signs move with it. The gate is lifted
  level to its lowest corner. Kit, trees, cars and the tactile rows are lifted to the ground under their origin.
- Ground rings out from the slab's edge to the context buildings (8 m), meeting the slab's top.
- The camera walks at eye height over the ground's ±4 m average along the line it walks; stills and `--views` are
  taken at their height above the ground.
- `--check` adds "terrain": lowest, highest, total climb and descent, the steepest 10 m grade and where, route points
  without a height (must be 0), the sheets' seam gaps, buildings whose corners differ more than 1.5 m, the spots left
  out near the walk, the walk's farthest distance from any data, and the eye height range; and the doorsteps: for
  every building whose front is within 30 m of the walk (facade.REACH; further back the walk's sidewalk is not at
  its door), the largest floor-minus-sidewalk along that front. Over 0.3 m fails.

Test route (2026-12-06): 3 sheets, 38 contour lines and 91 spot heights in reach (4 left out). The walk rises from
41.7 m at the exit to 44.7 m at the gate (climb 3.0 m, descent 0.1 m); the steepest 10 m is 2.2% at s 359 m (the
underpass approach); all 551 points have a height. Sheet seams: 13 contours meet with no gap. The walk is up to 76 m
from the nearest contour or spot (a flat town between the 40 and 45 m lines): there the surface is a blend, not a
measurement. Two buildings stand on more than 1.5 m of slope: the station (vw6, 1.59 m) and vw57 (1.52 m). Eye height
1.58-1.62 m. Doorsteps on the 16 fronts within 30 m: at most 0.10 m (vw64). `route.py terrain` takes 10 s. Stills (864x540, flat beside terrain, `job/compare_terrain`) at
the exit and the gate: the same picture to within the 1-3 m the ground rises; nothing floats or sinks.

## Attribution

Every film from this workflow carries in its description:

- `지도 데이터 © OpenStreetMap contributors, ODbL 1.0 (https://www.openstreetmap.org/copyright)`: the street
  geometry, and the building footprints VWorld does not cover, come from OSM (`route.json` `attribution`).
- `경로 계산: OSRM (FOSSGIS routing.openstreetmap.de), 데이터 © OpenStreetMap contributors` when OSRM gave the line.
- `건물: 국토교통부 GIS건물통합정보(브이월드), CC BY` when VWorld buildings are in the scene (`route.json`
  `attribution` then carries the line).
- Poly Haven's AC unit and shutter are CC0: no credit needed, but list them with the assets.
- A short with the metro opener: `Subway by Monokuma_ (CC BY 4.0, Sketchfab)`, retouched (the METRO line's
  `credit`; the changes are in `~/.blueprint/sketchfab/LICENCE.md`).
- When cars are in the scene (the BUILT line's `street.cars_licence`): `Generic passenger car pack by Comrade1280,
  CC BY 4.0`, its link from `~/.blueprint/cars/LICENCE.md` and the changes (`tools/carkit.py` writes them to
  `cars.credits.json`; the copy in `~/.blueprint/cars/` has none, so take them from the film that built the pack or
  write "retouched: body colour, plates without text").
- The CC BY assets it shows (cars, furniture) as in `references/apartment-complex.md` section 3; the park library's
  trees and the code-built kit need no credit but stay in the asset list.
- Kakao and Naver are not credited because nothing of theirs is in the film.

## Measured on the test route (경기광주역 2번 출구 → 광주역자연앤자이 GATE1, 2026-12-06)

- kakao walk 567 m / 541 s; OSRM foot 532 m, with the spec's ends 549 m (-3% against kakao). 5 turns, 3 crossings
  (a one-lane slip road near the exit, the 경충대로 underpass, a residential street at the gate), 8 checkpoints.
- Overpass (kumi mirror; overpass-api.de was at capacity): 66 elements; 6 building footprints in the corridor,
  32 road ways, 11 footways (one a tunnel), 2 subway entrances mapped twice each, 2 bus stops with shelters.
- Scene: built in 23-37 s headless; `--check` passed with 0 frames inside anything, nearest approach 0.51 m (a tree
  trunk), 0 samples on a carriageway, every checkpoint with a kit or "none", 0 text objects; the walk line moved at
  most 0.75 m round kit footprints. `--spans checkpoints`: 2,402 frames at 24 fps (801 at step 3) with 5 cuts.
  `longrender.py --preflight` on the 270p job (opener 24 + walk 801 frames) passed in 62 s without rendering a frame.
- Seen in the comparison: OSM here lacks the station building and the shop row along 광주역4로; the scene needs those
  footprints (or the town generator of the apartment's `outside.py`) before stills can pass a side-by-side.
- With VWorld (same day): 81 GIS건물통합정보 features in the box, in one page; 45 in the 60 m corridor (OSM had 6).
  5 OSM footprints were replaced and 1 kept (a new apartment block not yet in VWorld). The station-plaza block was
  dropped. Built: 44 VWorld + 1 OSM. Floor counts on 41 of the 45 VWorld footprints (91%): recorded height used on
  27, floors x storey height on 14, one storey on 3. 16 buildings got street fronts (19,052 pieces, 54 AC units,
  9 shutters). Build 12 s. `--check` still passes (0 inside, nearest 0.52 m, 0 text objects), and the preflight
  passed in 51 s.
- In the cp00 still, a two-storey shop row with blank sign bands now stands behind the exit, where the old scene
  had nothing. The still looks back at the exit while the screenshot looks along the road, so they show different
  sides. At 480x270 the shop glazing reads as flat grey panels (it needs darker, more reflective glass). The cp07
  still is still the placeholder gate in front of a one-storey block, with the tower beside it out of frame.
- Audit against the road view (same day, `audit.md` in the job folder; 11 Kakao panos for 8 checkpoints and 3 points between,
  dated 2021-07 to 2025-11; 8 stills from the panos' own spots and headings). Built after it: 45 buildings (44
  VWorld + 1 OSM), 15 with street fronts (18,847 pieces, 58 AC units, 5 shutters), the station hall, 337 m of site
  hoarding, 61 marking strips, 16 lamps, 10 utility poles, 2 signal masts, 77 cars, 40 trees, the 문주. `--check`:
  0 inside, nearest 0.52 m, 0 on a carriageway, 0 text objects, the walk moved at most 0.85 m round kit. Preflight
  passed in 54 s. kordoc OCR on the 8 stills: nothing, apart from one "1" read off a wall corner.
- What the side-by-side still shows: the real views are dominated by 20-29 storey towers 100-300 m away, beyond the
  60 m corridor; the station reads as one bright mass (sky reflections on the curtain wall, the silver roof not
  separated from it); the whole frame is brighter than the road view; the hoarding stands 4 m further from the road
  than the real one; the real gate is about 30 m from the pano and ours about 19 m (the kakao GATE1 point is on the
  pedestrian side). The panos for cp03 and cp04 are 60 m from the walk and from 2021, before the village shops there
  were demolished.
- Second audit (2026-12-06, `job/compare_v4`, 864x540, 32 samples, GPU, the same 8 views): the station hall, its
  dark glass band and fascia now stand at cp00; 367 context blocks; 232.7 m of noise barrier at cp05; 6 shop signs.
  `--check` passed (0 untagged text objects, 6 shop signs). Largest near-black patch 0.14% (cp07; round 3 had voids
  at cp00 and cp05). Median luminance, scene / road view: cp00 1.02, cp05 1.06 within 15%; cp01 1.29, cp03 1.20,
  cp04 1.24 brighter (open lots and pale render walls where the real views have dark shopfronts, signs and
  clutter); cp02 0.75, cp06 0.80, cp07 0.78 darker (towers fill those frames and their window grid reads darker
  than the real white walls). One global exposure cannot fix both sides: the walls and the tower glass need
  tuning, not the camera. kordoc OCR: GATE1 0.998 (cp07); 광주역자연앤자이 read as "…엔자이" 0.92-0.94 (cp06, cp07);
  the GH panel on the 행복주택 tower (cp05) not read (letters about 10 px). Hits 1 of 4 exact, 3 of 4 within one
  letter.
- Third audit (2026-12-06, `job/compare_v5`, `--terrain`, the same 8 views and settings): the storey shader, roofs,
  the barrier on its carriageway edge, the 108 block number. Towers read as apartment blocks (window rows, slab
  lines, bands, crowns); the cp00 shop blocks have glazed bays and sign boards (no lettering: the nearest road
  views there are 2023-07 Kakao and 2024-02 Naver, so the 2025-only rule leaves them blank). Luminance ratios: cp00
  0.97, cp05 0.98 within 15%; cp01 1.29, cp03 1.19, cp04 1.22 brighter; cp02 0.75, cp06 0.71, cp07 0.73 darker.
  kordoc OCR: GATE1 1.00, 광주역자연앤자이 0.95 exact at cp07 ("…엔자이" at cp06), 108 read as "198", GH missed: 2 of
  5 exact, 4 of 5 within one letter. `--check` ok, 7 shop signs, doorsteps at most 0.10 m. After the stills, the
  complex's shop row (vw5, named 근린생활시설-1 with no use code) was found parsed as `other`, a shed to facade.py;
  route.py now reads that name as a shop (10 glass bays planned), not rendered yet.
- Fourth pass (2026-12-06, `job/compare_v6`, the opening views cp00-cp02 only, same settings): observed furniture at
  cp01 (hatched island with 14 chain posts, the smart shelter, the billboard, a 42 m planted strip) and cp02 (two
  signal poles with arms and a blank blue board, a banner on the hoarding, a maple for the rule-placed zelkova that
  stood 6 m from the camera and covered 48% of the frame). Ratios: cp00 0.97, cp01 1.31, cp02 0.89 (0.75 before).
  `--terrain --check` ok.

## Not built yet

- Terrain: retaining walls and embankment faces (the drape is one smooth surface; the spots it leaves out mark
  where they are), the underpass's ramp below the ground, and a slope across a building's own floor plate.
- Balconies, rooftop crowns as shapes (towers have a dark crown band, not a structure), block numbers (108동 stands
  outside the corridor, as massing); no clouds (the road views at cp05-cp07 are overcast).
- The underpass itself (stairs, tunnel): the film cuts across it.
- Arrows, kerb bollards, guardrails and pedestrian fences (cp02's railing with hanging banners), manholes, the
  overhead direction-sign gantry (not in the cp01 view; the billboard is), bus stop poles, the cp02 guard house,
  plaza pergola and benches (not in the VWorld data: an observed-building kind), the rail viaduct west of the
  station (cp00, cp01 skyline), hills and tree lines on the horizon.
- Exposure (measured, not applied; compare_v5 and four test stills): every view's lower third is 15-40% darker
  than its road view because the ground is too dark (texture mean albedo: asphalt_02 0.11, rectangular_paving
  0.215/0.151/0.094, concrete_pavement 0.218/0.179/0.137; current tints give asphalt 0.07, paving 0.12). Tints
  asphalt (1.40, 1.40, 1.45), paving (1.21, 1.59, 2.34), kerb (1.38, 1.68, 2.19) with glass (0.19, 0.22, 0.25), tower
  crown 0.30 and white paint 0.60 moved cp02 0.75 to 1.01 and cp07 0.73 to 0.97, and matched the lower thirds, but
  left cp01 (1.31) and cp03 (1.19) bright: their middle third is 0.71-0.75 against 0.49-0.56, an empty pale horizon
  (no hills, tree lines, viaduct) at cp01 and a sunlit painted wall where the 2021 road view has shutters, tarps
  and weeds at cp03. Apply the tints and fill the horizon together, then check all eight.
- cp01: the billboard face (albedo 0.60) reads white where the road view shows a grey frame; the hedge reads as a
  flat green band. vw5 (the complex's shop row) has not been rendered since it became a shop.
- People: no licensed, cheap walking figure on disk yet (Mixamo motions need a body such as MPFB2).
- The location map (`tools/locmap.py`) and info cards (`tools/infocard.py`) are not wired into a route film yet.
