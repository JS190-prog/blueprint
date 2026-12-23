# An apartment complex from its sale documents

A presale film of a real, unbuilt complex (four blocks, 379 homes, three unit types) was made from the sale notice, the
site plan and the unit plans: the blocks rise in building order, the finished complex, the person's unit, then a
furnished home. These are the things the person corrected or the build had to refuse. Read this before the first
render; the general method stays in `SKILL.md`.

## 1. A real complex follows its own documents first

Order of sources for how a home looks: the complex's official unit plan (sheet drawings show the sash split, sills and
railings), then its official VR tour, then model-house visitor photos read only as measurements (a sill height, a
cabinet run), never shipped in the film. Another complex by the same builder is not a source: its split-pane windows
were set aside.

- **No full-glass curtain walls on a Korean apartment.** The person's first look at a facade built with floor-to-ceiling
  glass: "no such window exists". The official plan showed double sliding sashes, a living-room split of 1:2, bedrooms
  1:1, and a rail only where the sill is low. The values (`sill`, `head`, `split`, `rail`) sit in the unit's
  `plan.json` for the interior and in the facade module's table for the outside: both carry them, so change both.
- **A sill under 1.1 m needs a rail** (rail at least 1.2 m high, bars at most 10 cm apart; Regulation on Housing
  Construction Standards, art. 18). The build asserts it for every window.
- **The kitchen window sits low and wide directly under the wall cabinets, and the cabinets run to the wall's end.** The
  person asked "is the kitchen window placement realistic? check", and the official VR tour settled it: the first model
  had split the cabinets around a window. Measured there: window 1.12-1.54 m, cabinet underside 1.58 m. The build now
  stops when no window is found in the kitchen wall or when it does not clear the worktop and the cabinets. Three causes
  were found and are the checklist for any hidden window: (a) the cabinet run was cut at the window, (b) the tile panel
  covered the window's lowest 38 cm, (c) a wall made of several strips made `snap()` take a neighbouring thin strip's
  thickness and the window sat 10 cm too deep.
- **Nothing stands across the aisle from the sink, and the wall behind the worktop is tiled.** On 114A2 (2026-12-17) the
  plan was read as a U kitchen with a peninsula 1.38 m in front of the sink. In the kitchen still the aisle was hidden, so
  the peninsula read as a block in front of the tap. The person's words: "you cannot cook with that there". They had it
  taken out. The same wall was clad in the worktop's marble up to the wall units: "the wall should be tiled". So:
  - Read only the run and the legs that meet it at a corner (the L, the U's sides) as counters.
  - A counter or an island parallel to the sink run stays out of `plan.json` unless the person keeps it. Then the reason
    goes in `"staging": {"peninsula": "..."}`, and the kitchen still must show the floor between the two.
  - `CHECK staging` fails on one (`kitchen_faults`: `kitchen.counters`, an `*island*` piece, or `boxes` named
    `peninsula_*`/`island_*`/`bar_*` as 59D draws its own). Staging tiles every `splashback` (600 × 300 glazed, item
    `kitchen_tile`) whatever the builder clad it in.
  - When the plan draws one, the report says it was left out, and the unit's `NOTES.md` records it as a difference from
    the plan.
  - Search the sale documents before taking one out. On Gwangju 84E and 59D and Wangsuk 59A (2026-12-17) they showed the
    island. Gwangju's notice says fitted furniture cannot be moved "(아일랜드 식탁 포함)", and a Wangsuk article lists
    "아일랜드 식탁형 주방" as an option with the balcony extension. The person kept all three. The aisles were 1.15-1.40 m,
    room to cook. What had gone wrong was the photograph.
  - A kept island needs a kitchen camera that sees the floor where one stands at the run (`KITCHEN frame`, `aisle floor
    seen` 25% or more) and the island whole. All three first cameras saw 0% of that floor. On 84E the island hid the
    units' feet, so the two read as one deep block. The good frames stand at the island's open end, often at 14 mm. Seen
    from beside the island, the aisle floor is below the frame at any eye height.
- Where a window's height is a guess (the plan shows position and width only), say "estimate" in the plan file and in
  the report.
- **The sale documents become `facts.json` before a line is written.** A buyer looks for the same things on every
  builder's sale page (사업개요, 단지·동호 배치, 기본제공품목, 평형, 분양일정, 공급안내, 계약 안내; benchmark of 15
  presale films and one sale site, 2026-12-06), and a film that skipped them gave the furniture's colours instead.
  `tools/clock.py facts facts.json --script film/script.json` lists every buyer-essential item (`clock.ESSENTIAL`:
  시행·시공사, 대지면적·용적률, 세대·동·층, 타입별 전용·세대수·분양가, 계약금·중도금·잔금, 중도금 대출 조건, 발코니
  확장비, 유상 옵션, 기본 제공 품목, 주차 대수, 배정 예정 초등학교, 난방·구조, 청약 일정, 자격·거주 요건, 전매·
  재당첨·실거주, 입주 예정, 커뮤니티, 역까지) that has neither a value with its source nor a `skip` with a reason, every
  value without a source, every `find` string its local source does not contain, unit types without their numbers, and
  every line that says a number with no `basis`, `facts` or `claims`. Exit 1 until it is clean. The info cards
  (`tools/infocard.py`: the type table, 시행·시공 line, section band, recap) read only this file, and refuse a number a
  row's facts do not hold and selling words ("프리미엄", "탁월", "1위" …).

## 2. The construction film follows the real order

Excavation, then the retaining wall (CIP piles, cap beam), staged digging with walers, anchors and corner struts,
basement slabs, tower crane, gang-form frames floor by floor, windows, painting from the top down, the crane taken
down, hoarding removed, then paving and trees. The person asked for exactly this (2026-11-30) instead of floors that
stack up. Around it:

- Equipment that is seen working: excavators on the benches, dump trucks carrying spoil out, mixer trucks and a pump at
  the pours, a hoist, a site office, material yards. Hoarding stands until the crane is down and has a gap at the gate.
- **Put the hoist on the face that looks at the camera** (the person's instruction, 2026-11-30).
- **Trucks are booked, not animated by eye.** `tools/traffic.py` keeps a booking list where no two vehicles may touch
  (0.25 m added round every body), separates the way in from the way out, treats standing trucks, material and the crane
  as obstacles (book them as trips too, or as kinds of your own with `set_bodies`), runs its own check with
  `python tools/traffic.py --selftest`, and is imported by both the route planner and the scene builder, so the two
  cannot disagree. Body sizes, the pump's outrigger width, the mixer queue (11 m) and the speed (8 m a frame) are module
  values of the finished project: assign your own for another site.
- **Never show parked cars where the excavation can still be seen.** A roof lifted off a car park so that earth walls
  showed read as "cars parked in a dig". Parked cars appear only inside a finished interior.
- **Vehicle speed has to look real.** A camera-follow car played at 2.7x read as over 90 km/h, and even the original
  35 km/h looked fast: 0.20 m a frame at 24 fps (17.28 km/h) reads as driving. The build asserts the car stays at least
  0.2 m from parked cars and the camera (finished: 0.41 m and 1.35 m). Lowering the speed changes the frame count, so
  the length table of section 5 must follow.

## 3. Cars and furniture from licensed assets

- **Real shapes, licensed.** Cars: a CC BY 4.0 car pack, retouched (body colour as object colour, plates without text,
  a lit hatch for the car the camera follows), with kinds and paint colours in written ratios: `tools/carkit.py` does the
  retouching (pack, its licence file and a kinds table as arguments; it stops without the licence file and writes
  `cars.credits.json` with the changes). Furniture: CC BY pieces and Poly Haven CC0 pieces. Every CC BY piece's title,
  author, link, licence and what was changed go into the film's `credits`, and **the upload description carries them**; the
  CC0 ones only need the merge into the shared asset list. The assets are downloaded by the person and kept outside this
  repository, with their licence files. Copy the finished `cars.blend` and its licence file to `~/.blueprint/cars/`:
  a film's own folder gets cleaned, and other scenes look there first (the apartment's town outside the windows uses
  it, so a film that shows that view carries the pack's credit too).
- **What was not taken, and why:** a sofa whose description says it copies a real product; a chair whose page and file
  disagree on the licence; a chair that resembles a famous design; a bed from a furniture brand; a wall clock with a
  visible trademark; Sketchfab "public domain" pieces whose real terms were Standard; car models in Poly Haven that
  were covered cars only; a car set that looked like toys. Filter Sketchfab by `license=cc0` or `by` and check that a
  file can be downloaded without a login before planning on it.
- **Soft goods are cloth simulations** (beds, sofa): a sheet pinned along the wall side, pillows and cushions inflated
  apart and then placed by measured contact distance (inflated cloth that touches a body is thrown across the room), a
  sofa seat made as foam without any simulation (`tools/softkit.py`: an items JSON of beds, sofas and armchairs in, one
  `.blend` of named parts per item out, about 40 s for a bed on the CPU). A texture that carries a colour (a blue duvet came
  from a rough-linen image) is replaced by a pattern-only material.
- **An overlap check stops the build**: furniture overlapping a wall or another piece by 12 mm or more (armchair and
  plant were caught this way). A scene file loaded from a `.blend` also holds its copy-source collections: skip them, or
  the copies are placed too (an armchair and a plant stood overlapped in front of the kitchen).
- **Small rooms are furnished differently** (the person: make the two small bedrooms unlike each other), and what does
  not suit the room is changed or removed: the leather chair became one that matches the living-room sofa, the TV left
  the master bedroom. Realism goes to every visible piece, desks and chairs included ("the same goes for desks"), not
  only beds and sofas.

## 4. One clock for the length of every scene

- A sentence's length comes from the spoken, tidied narration, written once into one file (`frames.json`;
  `python tools/clock.py frames script.json --voice voice/ --out frames.json`). Scenes are rendered to those lengths and the
  assembler stops when a clip's frame count differs (`python tools/clock.py check frames.json s01=clip.mp4 ...`). Tidying
  trims the silence round the words, caps a pause at 0.30 s at a comma and 0.45 s between two sentences, cuts the breath
  after a sentence, and fades the ends; the voice then gets one fixed gain, never loudnorm. A word the converter reads
  wrongly gets a reading override (`--reading`), the caption keeps the written form. **Never stretch or freeze a clip
  to fit a sentence.** The first cut had a scene stretched 4.42x, eight scenes that were still photographs, and
  information cameras that stopped on arrival: 27.8% of neighbouring frames were still. Rendering real in-between frames,
  a walk-through instead of a photograph, and a camera that keeps drifting after it arrives brought it to 0.4%.
- When a sentence changes, the order is: narration, `frames` file, re-render only the scenes whose length changed,
  assemble.
- **A scene timed line by line takes its lines from this script, never from the film it was copied from.** An
  information card that moves on at each narration line (money, supply, dates, limits) was ported from the previous
  film with that film's 2-3-3-3 lines while the new script had 1-2-3-2: its checks were rendered at 16:20 on default
  lengths, the clock was written at 17:15, and the card failed only when the 1080p job reached it. When a builder is
  ported, rewrite its phases for the new lines (which sentences, in which order; a clip's lines need not be next to each
  other in the film) and keep an assert that the count matches. Check frames taken before the clock was written prove
  nothing about the scenes: after every `frames` write, build every scene against it (`--dry`, below).
- **Measure it:** mean absolute difference of 8-bit luma between neighbouring frames, in the caption-free band
  (720p: rows 140-579); a pair under 0.12 is still (`python tools/stillness.py cut.mp4`). The finished cut had 13 of
  4,748 pairs (0.27%).
- **Music under the voice** is a fixed-gain bed 18 LU below it, so the pauses are never silent (`python tools/music.py bed
  track.mp3 --film cut.mp4 --out beds/`): a commercial track fades out and ends in silence, so each repeat crosses over
  2.5 s into the start of the track at a point where the beats line up. A licensed track, credited in the description.
- **The music is chosen with the preview, and the final assembly refuses to run without it.** One presale film reached
  its upload slot (to go public 30 minutes later) with no music, because the assembler quietly made a voice-only cut;
  the track was then picked without the person's audition and laid under the finished picture without re-encoding it.
  Pick the track (audition, the person's choice) while the preview is reviewed, and let the 1080p assembly stop when
  the script names none.
- **Minutes and metres carry their basis.** 'N분' is the number viewers doubt most, and the builders' own ads hedge
  it in a footnote ("※네이버지도 경로 검색 기준", "GTX-C노선(국토부 '18.12 보도자료) 참조"); independent channels
  say "서울역까지 10분" for a line not yet open with no source at all. Every minute, hour, km, metre or stop count in a
  line (`say`, `top`, `label`, `caption`) is a claim: `{"text", "mode" (도보/차/철도/버스/셔틀/직선/자전거), "from", "to",
  "value", "source", "date", "planned": {"target_year", "by"}}` in `script["claims"]` by id, named by the line's
  `"claims"`. `tools/clock.py claims script.json` lists every phrase no claim covers, and `clock.py frames` refuses
  to write the clock until there are none (`--no-claims-check` only for a film made before the rule). On screen the
  claim's footnote is drawn small at the right above the captions (`tools/overlay.py`, `claim_note`): route, source,
  date, and for a planned line "예정: <who> 발표, <year>년 개통 목표". Walking times come from the route guide's
  measured walk and kakaomap's `get_route` (references/route-guide.md), never from an ad.

## 5. The long render

(Persistent data, the HDRI sun cap and coplanar black dots are in "Rules that cost a day" in `SKILL.md`.)

- **Two passes only: a 270p preview of every third frame, then 1080p.** The cut the person reviews is rendered at
  480x270 (Shorts 270x480) with 6 samples and a frame step of 3, every scene at its clock length, assembled with the
  voice and captions at a third of the frame rate (the assembler's picture size is a setting; captions are laid out
  once and scaled; judge a caption's size on one 1080p frame, not on the preview). Both presale films showed a 720p
  rough cut first (about two hours of renders for one) and then rendered everything again at 1080p; on the apartment
  a 270p, step-3 preview is an estimated fifth of a full 480p one (8 minutes measured against 43 estimated) and stills
  at the two sizes read the same for path and framing. Every frame at 640x360 is for a question that preview raised
  and could not answer. Size the 1080p job from the first 1080p frames of each scene family (next item).

- **First-frame cost per scene family sizes the whole render.** At 1920x1080 and 32 samples on an RTX 5050 laptop: tower
  7.4 s, car park 9.3 s, home interior 9.8 s, exterior 9.8 s, information cards 2.1 s a frame. For 5,218 frames that
  gave 10 h 24 min by first frame and 5 h 51 min by scaling the 720p intervals by the pixel ratio (2.25); tell the
  person the range (6 to 10.7 h with preparation and encoding). The real first seven frames averaged 5.8 s. A furnished
  flat with the town outside its windows costs far more: 35-52 s a frame at 64 samples (the apartment house, 2026-12-03).
- **The final 1080p is 16 samples, not 32** (Gwangju, 2026-12-05, user decision on the test below). Same 48 consecutive
  1080p frames at 16 and 32 samples on the laptop: the orbit 8.91 → 6.17 s a frame, the 59 m² living-room walk 12.37 →
  8.60 s (about 30% less; on a Modal L40S 1.40 → 0.88 s). Flicker, the mean |f(t+1) − 2f(t) + f(t−1)| of the luma, was
  the same (16 ÷ 32 = 0.98 and 1.02), the two renders differ by 36.5 / 38.8 dB PSNR, and 1:1 crops of trees, windows,
  leather and curtains read the same. Transit and the community rooms were not part of the test, so look at them in the
  270p preview. Set this in a new film's `render_all.py` when the folder is made; changing it in a finished film's
  `render_all.py` changes every stage's signature and renders the whole film again.
- **A long 1080p render is a resumable job** (`tools/longrender.py job.json`; a scheduled task if you like, but not
  required): one job file lists the stages (frames, clip, the Blender command, a first guess of seconds a frame), and the
  job keeps a status file with the phase and the ETA, a stop request file (it stops after the current frame, or after the
  running tool returns while encoding) and reuses every valid frame or clip already on disk. It logs a "SLOW" line with
  the cooling mode when the average of the last 20 frames passes twice that of the first 20. It starts a stage only on an
  idle GPU; after a crash or a reboot, run the same line again. `--plan` shows what is left, `--smoke` renders two frames
  of the first stage somewhere else first.
- **The assembly holds the GPU lock too.** The Remotion assembly of a 254 s film (it decodes every clip in a browser)
  failed at frame 7,509 of 7,621 after a run of frame timeouts while a Shorts preview was being prepared beside it
  (2026-12-08; the load is the likely cause, not proven). Run again under the GPU lock, with nothing beside it, it
  finished in 13 minutes. The clips were all encoded, so only the assembly ran again.
- **Preflight before the first frame.** Every scene script takes `--dry`: it builds the scene against the current
  `frames.json` (and plan, script, site files) and exits before rendering, a few seconds each. The job file gives each
  stage that command as `dry`, and `longrender.py` runs every stage still to do this way before touching the GPU and stops
  naming each failure (`--preflight` alone runs just this). Run it once by hand right after writing `frames.json`, too.
- **Distance needs air.** A site seen from above ends in ground as crisp at 800 m as at 80 m. `lookkit.haze(scene, OPTS)`
  just before the render (`--haze 8000`) fades things to the world's own horizon colour by distance: at 8 km visibility the
  far ground softens and the towers 400 m away keep their contrast; at 3 km the towers themselves go grey (measured on a
  six-tower site). Measure the cost of a frame on the GPU before a long render.
- **A wait has a limit; the job does not.** The tool that waits for the job in the background stops after 2 hours. When it
  stops, read the status file at once and set a new wait if the job is still running; a stopped wait says nothing about
  the job. The failure above sat unseen for an hour that way.
- **The film says what it is at the end, not at the start.** The first lines are a hook and the complex itself (see
  section 7), then the question the film answers; the last line says once, plainly, that part of it is an estimate and
  the homes and facility interiors are examples, with the same on screen over that shot and once in the description
  (see `news-explainer-video`). A presale film that spent its second and third lines (about 10 s) on why it was built
  in 3D and that it may differ started its story late. **Nothing in between says "example", "styled as", or where a
  fact came from** (2026-12-04 review): no "공사 과정 예시" label, no "이해를 돕기 위한 예시로", no "미드센추리 스타일로
  꾸몄습니다", no "가구와 꾸밈은 예시입니다", no "롯데캐슬 공식 공사 현황 사진에도". Say the fact ("비탈에는 낙석
  방지망과 물길을 냅니다"); the sources stay in the script's `basis` and the description. A unit is named once as
  "<type> 예시" (narration and top label) and then described by what is in it.
  No standing "3D 예상도" corner label either (decided 2026-12-06): the builders' 3D films run a small disclaimer on
  every frame, but the notice here is said once, as the last sentence, with one screen and the description; source
  footnotes for claims are not notices and stay. YouTube's altered or synthetic content disclosure is for
  photorealistic AI-generated footage (people, places or events that look real); these films are 3D renders of
  documents, so it is not ticked, unless a film adds generated photoreal footage.
- **Moving or dropping a line need not mean a new render.** Each clip is cut from its rendered film in script order, so
  when an opening line goes, the next line of the same film takes `"start": <frames to skip>` and the frames already
  rendered stay usable; the render job counts a clip's length as its first `start` plus its lines, the way the
  assembler does. Only a clip whose lines change length renders again.

## 6. Shorts from the same scenes, and the upload

- **A Short is a list of lines, each naming a scene the film already has** (`"shorts": [{"lines": [{"film": "open",
  "say": ...}, ...]}]` in the script). Lines naming the same scene take its frames one after another; the scene code
  reads the Short's lines and lengths the same way it reads the film's, and renders them upright (1080x1920) into the
  Short's own folder, so nothing of the film is overwritten. Reuse the film's spoken lines where they fit (no new take);
  a Short opens on a new hook line, and its last line is the same estimate sentence with the notice on screen.
- **Upright framing.** With the sensor fitted to the long side, an upright frame at the same lens shows only the middle
  strip of the landscape view. Aerial and tower shots: lens x0.72. The furnished model from above: x0.6. Rooms: keep the
  lens and look a little down (`shift_y` -0.06 more). Check first, middle and last frame of every stage at 540x960
  before the long render; one room walk that ran its whole landscape path in a short line ended facing a cupboard, so
  a line can ask for a longer render of the walk and use only its first frames (`"walk": 100`).
  A builder that sets its own lens shift every frame can be framed upright without editing it: set the sensor fit and
  width (36 mm x k) and add an offset to the builder's shift on every frame change and just before the render (the
  Seocho `vstage.py`, `FILM_V_SHIFT`; refuse a keyed shift, and render wider and crop those stages instead).
- **People must stay inside the upright frame.** A frame that keeps a seated pair in landscape can lose one of them at
  the edge upright: the first Seocho lounge preview pushed the woman off the left edge by the end of the shot. Before the
  preview, print where each person's head and hands land in the upright frame on every frame (`FILM_V_PROBE`) and flag
  any outside the frame or under the caption rows; then look at 540x960 stills of the flagged frames.
- **Upright rooms are slower**: 13-19 s a frame at 1080x1920 and 32 samples against 6-10 s for tower and aerial shots
  (RTX 5050 laptop); two 29 s Shorts took 3 h 45 min. Say so when giving the time.
- **Read the caption rows before the encode.** The Short's assembler prints each line's rows; a row break inside a
  phrase ("작은 / 방이", "옆의 / 흙이", "칠한 / 뒤") was only seen after a 15-minute encode. Print the rows first
  (`shorts.py N --rows`), add the phrase to the never-break list, then encode.
- **Captions inside the estimated safe zones from the first layout.** Upright: rows between 288 and 1440 px of 1920
  (top 15%, bottom 25%); landscape: the band ends by 95% of the height. The Gwangju, Wangsuk and Yongin Shorts kept
  `BOTTOM=1480`, so their last row ended at 76.5%, and the Gwangju film's band at 96.7% (`caption_check.py`,
  2026-12-18). The zones are an estimate of YouTube's overlay, so a hit is a warning, but set new layouts inside them.
- **Check the finished files**: `caption_check.py` (`--upright` for a Short) and `deliver_check.py` (`--preset shorts`)
  on every cut. The Seocho film went out yuvj420p with its sound 0.09 s longer than the picture: its Remotion render
  was already yuvj420p and the final mux copied it (`-c:v copy`), and `-shortest` did not trim the AAC to the copied
  picture (254.122 s against 254.033 s). Run `deliver_check.py` on the raw render before the mux, encode the picture with
  `-pix_fmt yuv420p` where it is not, and cut the sound to the picture's own length (`-t`) instead of `-shortest`.
- **Before the upload**: music under the film, a thumbnail, chapters from the cut's subtitle times, the CC BY
  credits, the estimate notice once.
- **Title and thumbnail give a reason to click, with facts only.** A title that only says what the film is ("2029년
  입주할 ○○ 아파트, 3D로 먼저 지어봤습니다") and a thumbnail that repeats it in a band drew few clicks. Open the title
  with what people search (the complex name, then 청약), then the hook after a comma: a question the film answers
  ("아파트에서 한 집만 꺼내 보면?"), or the surprise ("아직 짓지도 않은 84A 집 안을"). Name the unit type that is
  shown. Write five candidates and drop any the film does not keep (a film about one home cannot promise a comparison
  of three). The thumbnail is `tools/thumbnail.py <spec.json>`: the pulled-out home large on the left in a red ring,
  the furnished room it leads to on the right, a reaction of 2-6 letters ("이 집 안은?", "아직 없는 집") instead of
  the title, and a small "3D 예상도" tag. The Short that opens on the pulled-out home held viewers best, so use its
  frame. Pick crop boxes between the burned-in caption rows (count bright pixels per row; one first box clipped the
  caption above and the next the caption below), check it at full size and at 320 px wide, and keep the older
  thumbnail as `thumbnail_v1.png`. A title band over a frame must cover its caption completely: at 88% opacity the
  caption showed through. Titles can be changed after the upload only in YouTube Studio when the token is upload-only;
  `thumbnails.set` works with it. Give a Short its publish time in the upload itself (`publish_at`): an
  upload-only token cannot schedule a video afterwards, which then has to be done by hand in YouTube Studio. The same
  goes for the film: ask before the upload whether it goes public now, on a time, or stays private, and put that in the
  upload. The Seocho film went up private and was made public in Studio, which first asked for Google's identity check
  on the person's phone (2026-12-09); the agent cannot pass that, and the check's tab stayed open in the browser. Link each
  Short's "related video" to the film only after the film is public (the picker lists public videos only).
- **What the channel's own presale films measured** (YouTube Studio, lifetime to 2026-12-12; OpenCrab YouTube project
  `4f21aae5-b561-4c89-b34f-6321ee09ce17`, pack `11c6359b-…`): the three presale films (190-255 s) are the channel's best
  long-forms. Thumbnail click-through 9.5-12.3%, average percentage viewed 49-62%, still watching at 0:30 65.8-79.4%,
  against 1.8-6.1% / 7-30% / 29-59% for the MCPWorld lectures. Most views come from YouTube search on the complex name
  (Wangsuk: 423 of 463 views; searches '왕숙 한신더휴센텀', '서초 롯데캐슬 아트팰리스'), so keep the complex name first in
  the title and keep the film short; lengthen it only for what buyers ask (the plan's weak points per unit type, price,
  who may apply). The long-form audience is 95.8% men, 80% aged 45-64, watching 59% on a computer or TV (last 28 days),
  so captions and cards stay large. Viewers of other presale films commented on plan flaws ("화장실 옆 화장실"); name a
  unit's weak point when the plan shows one, as a fact of the plan, not an opinion.
- **Four hooks that held viewers in other people's presale videos, each only when a fact carries it** (benchmark,
  2026-12-06; views per subscriber, because the builders' own view counts follow their ad spend):
  - the number that does not fit: "17억대 분양가 … 대장 아파트 실거래가는 16억 5천 … 그런데 저렴하다는 말이 나온다"
    (실거주부동산, 9.4만 views, 1.0x subscribers). Only with the real-sale price and its source in `facts.json`.
  - who may apply: "수도권 전 지역 청약 가능?", answered by the sale notice.
  - the home first: "84A타입 내부공개", a walk through the rooms with the price, the commute and the loan terms as
    big captions (모델하우스 전체관람가, 12x its subscribers in views, the best of the set).
  - a resident's day: the service the film shows (section 7, the hook rooms). The walk from the station is a 2D map
    beat, not a hook (see "Getting there is a flat map").
  The title takes the same hook after the complex name and 청약. Films that opened on a legal notice, a white logo or
  a greeting drew the fewest views per subscriber of the set.
- **What not to copy from those videos**: a minute or a distance with no basis ("역까지 5분"), or a time on a line that
  is not open yet; superlatives, awards, "프리미엄", "투자 가치", 시세 차익 talk (infocard refuses them); a legal
  notice, a builder's logo or a greeting as the opening; brand logos and the builder's CI; a phone number or "지금
  상담 예약" call to action; screen captures of Naver/Kakao maps or road view (draw the map with locmap.py from OSM);
  photoreal AI lifestyle scenes; long stretches of a presenter or a captured price table (one card per fact instead).

## 7. What the person sent back after the 270p preview (third presale film, 2026-12-04)

- **Open on what a resident gets, not on how it is built.** "산을 깎아 짓는…" as the first line lost the person: nobody
  wonders how a slope is cut. The film now opens on a hook scene (the residents' restaurant serving lunch and dinner,
  the indoor golf range, the managed study room, each 2-4 s at eye height), then names the complex over the bird's-eye
  view, then asks its question. The construction stays, after the complex is introduced. Write the title the same way
  (the service or the price first, the construction last or not at all).
- **Services the official page lists are shown, not listed.** "중식·석식 · 실내 골프 · 관리형 독서실" over an orbit was a
  caption the eye skips. Build the rooms as estimated interiors (a separate builder with the unit builders' CLI:
  `--walk name:frames --step N --dry --cpu`, out `$BLUEPRINT_OUT/<group>/walk_<name>[_check]/%04d.png`): a serving
  counter with sneeze guard and 4-6 seat tables by a window on the forest; 3-4 screen-golf bays with padded partitions,
  a procedural fairway on each screen (no brand); rows of high-partition carrels with a lamp each, lockers and a
  manager's desk. No readable text anywhere. One later line says they are planned services.
  People make the hook read as a service in use (the person asked for diners and golfers): seated diners in still
  poses (people at a table barely move), plates and cups in front of them, one guest with a tray; a golfer only with a
  real swing, never a pose frozen mid-swing. A login-free licensed route that worked: MakeHuman/MPFB2 humans, clothes
  and hair (CC0), posed through their rig in code, and the CMU motion-capture golf swing (64_01, free for any use)
  retargeted and resampled from 120 to 24 fps, impact near the middle of the shot and the ball flying on the screen
  after it. A thin tint over a casual suit read as a grey bodysuit; check every standing figure's clothes on a still.
  Where a shot shows one of them taller than about a third of the frame height, the MPFB figure only carries the
  motion and a Humanoit figure replaces it before the 270p preview (the `humanoit-people` skill: seated, standing and
  walking on flat ground; in the golf swing the retargeted left hand folds back and leaves the club for a few frames,
  so check the grip on stills).
  Seated people get Mixamo sway layered on the code-solved pose, never a raw Mixamo clip (Gwangju follow-up test,
  2026-12-06, the person chose this). Raw retargeted clips (sitting talking, drinking, writing) know no table: one
  diner stared up and sideways, forearms went 2-3 cm into the table top, the writing student lay face-down on the desk
  with hands under it (the clip's chair and desk sit ~8 cm off ours), feet floated 6-17 cm. What they do better is the
  small sway of spine, neck and shoulders. So solve hands, gaze, feet and pelvis on the seat in code as before, take
  only the spine/neck/head/clavicle rotations of the clip as a delta from its own mean over the window (scale 1.0
  spine, 0.6 neck/head, 0.5 clavicles; caps 4-6 degrees a bone, the drinking clip lifts a shoulder 21), clamp gaze within
  10 degrees of its target and re-solve the arms after the layer: `layer_sway(seat, clip, clip.busiest(4.0), frames,
  area=<table top world xy range>)` in place of `Seat.perform()` and before any `grip()`, checked by `check_sway`.
  Measured honestly: the layer removed every raw-clip defect but adds only 1-5 degrees of torso motion, which hides
  under the code pose's own breathing (8.5 degrees on the colleague); on screen it is barely different. Match the clip
  to the action (the drinking clip's head fought the chopsticks and pressed on the 10-degree clamp). The bigger win of
  the test was the hands: `Pose.aim` keeps the A-pose roll, so a hand "on the table" stood on its edge and the little
  finger went 4.6-6 cm into the top in every frame. Lay table and hold hands palm-down, lift the wrist target until the
  deformed skin clears the surface, swivel the elbow to free the forearm and lift the fingers joint by joint
  (`flatten_hand`, `clear_surface`, `SkinProbe` measures the real skin; fold these into the next film's `Seat.limb`).
  Clips live in `~/.blueprint/mixamo` (free Adobe ID, royalty-free, credit "인물 동작 일부: Adobe Mixamo"; how to
  re-export in its LICENCE.md); code and the A/B/C sheets are in `D:/tmp/mixamo-test` (`mixamo_retarget.py`, built on
  the Gwangju `houses/community/community_people.py`). Mixamo has no eating motion. Free props for these rooms
  (cafeteria table and chair, task chair, clamp lamp, books, golf iron and ball) are in `~/.blueprint/blendkit`, each
  with its licence; the book covers carry readable titles, so use the `_notext.blend` beside each. For a station,
  street or bus scene (only when the person asks for a rendered commute) use the Korean transit kit in `~/.blueprint/kit` and the metro-car interior in
  `~/.blueprint/sketchfab/korean_subway_interior` (glass windows: the scene supplies what is outside).
- **A garden is planted, not a lawn with one pergola.** The person called the first garden "성의없다". At eye height:
  a curving paver path with edging, layered beds (ground cover, flowering shrubs, grasses, feature trees of several
  species from the park library), benches, bollard lights, a pergola plaza, a dry stream, a play corner in the back,
  lawn with colour variation; ~7.5 s a 1080p frame (RTX 5050, 32 samples).
- **A unit is built on its plan before it is shown furnished.** Pulling the unit out of the tower and cutting to the
  finished furnished model skipped the part the person wanted: from the drawing, the walls go up and each room gets
  its themed furniture one piece at a time. `tools/unit_assemble.py` does this in the dollhouse orbit of any builder
  that tags objects with a build wave (`PARTS` of `(object, stage)`): the walls start as 3 cm lines (the drawing), the
  floors rise from under it, the walls rise with their doors and windows (scaled about the floor), the built-ins drop
  in run by run, then rugs, furniture, decor and lamps land room after room, biggest first, with a small overshoot.
  Two traps measured on three units: the builders make one sofa out of a dozen root objects (group consecutive roots
  of one wave within 1.2 m into a piece, or 269 parts rain down at once), and floor rectangles are not rooms (one wood
  floor runs through the flat), so two pieces share a room when a level ray between them just under the wall tops
  (above the door heads, with the lintels of the openings wave included) meets no wall. A third trap, seen by the
  person as "the colour suddenly changes just before the end": the builders link the sun while their stage label is
  still "light", so the sun was scheduled like a lamp, stayed hidden through 70 % of the build and then lit the whole
  model at once (mean luminance 96 -> 154 in one step). Only geometry is assembled; lights and cameras never are, and
  the selftest refuses a scheduled light. Measure the mean luminance of the frames of an assembly before showing it:
  it should only drift as the floors and furniture come in.
- **집 안 문장은 꾸밈보다 품목(기본/유상)과 치수.** The builders' unit films tag what a buyer pays for on the object
  itself ("유상 3연동 중문", "기본 제공 품목 시스템에어컨", "발코니 확장 무상"), and keep a floor-plan minimap with a
  pin in a corner for the whole walk (푸르지오 84㎡B unit film, 2:02). "월넛 가구와 머스터드색 의자로 따뜻한 느낌" tells
  the buyer nothing they can buy: the furniture is an example. So a room's line says what comes with the home, what is
  a paid option, and a size where it helps ("안방 붙박이장은 기본, 시스템에어컨은 유상 옵션입니다"), from the notice's
  기본제공품목 and 유상옵션 tables in `facts.json` (`included_items`, `paid_options`). On screen: an item anchor on the
  object (`overlay.Recorder`, `"kind": "item", "badge": "기본"|"유상"`) and the minimap (`"minimap"` in the compose
  spec: a `rooms.json` of room rectangles or polygons read off the plan, in plan metres, with the builder's
  `walls.json`; the camera goes to plan metres as the builders' `P(x, y) = (x - cx, cy - y)` does, the pin shows where
  it stands, a wedge where it looks, and the room's name under the map). Furniture gets no badge.
- **Getting there is a flat map, not a render** (2026-12-06, the person: "오는 길 같은 걸 렌더해서 실제로 보여 주는 건
  너무 비효율적 … 어느 골목에서 가면 된다 정도로 평면도에서만 보여 줘도 사람들은 쉽게 이해할 거야. 어차피 오는
  사람들은 다른 앱을 통해서 올 거기 때문에 … 지루해지기만 할 거 같아"). Show the way from the station, the road and the
  alley to the gate on the 2D location map (`tools/locmap.py`), one short beat, with the walking time and its source.
  No 3D aerial route, no animated walk, no station, street, bus or metro-car scene for the commute. Spend the render
  time on the complex, the community and the home. The 3D route rules in the next item apply only when the person
  asks for a rendered route.
- **A route on an aerial shot is red, above the trees, and something follows it.** A pale blue ribbon 1.2 m over the
  ground disappeared under the canopy at 1.5 km. Draw it red (emission ~1.4 so it stays red, not pink, after the view
  transform), 20+ m above the ground and 20 m wide, with a map pin riding its head. Names are 2D tags, not 3D letters
  (changed 2026-12-06: the 3D station name in Malgun Gothic broke both the no-text-in-3D rule and the font rule): the
  scene records an anchor on the station, the moving vehicle ("셔틀버스", "경강선") and the gate with
  `overlay.Recorder` (Blender's own `world_to_camera_view` and one ray cast each, so a name hidden behind a tower fades
  out), and `tools/overlay.py compose` draws each as a tag with a leader line in the film's fonts, outside the caption
  band. Add the ribbon and pins to the recorder's `ignore`. A wider view of lines, stations and schools is the 2D
  location map (`tools/locmap.py`: OSM through route.py's cached fetch, line colours, planned lines dashed with their
  source, a circular inset on the complex, the route drawing itself, the OSM attribution on every frame).
- **Numbers the voice must say the Korean way are written that way.** "4정거장" was read as 사정거장; the narration
  says "네 정거장, 여덟 정거장, 두 정거장" while the top caption keeps digits. A word the voice softens is respelt as
  said in the assembler's reading table only (`"깎은": "까끈"`), so the caption keeps the spelling.
- **A comma is a pause, so it goes only where a clause ends.** The second preview still had "점심과 저녁을, 단지 안
  식당에서", "바로, 경기광주역…", "살기 좋은, 방 세 개짜리": the voice stops mid-phrase and the caption shows it. Keep a
  comma after a clause ending (-고, -며, -면, -는데, -어서) or between listed items, nowhere else. Run
  `python -I <news-explainer-video>/scripts/pron.py check film/script.json` before recording; its `[쉼표]` lines
  (a comma after 을·를·은·는·에·에서·부터·으로·에게, or after a lone opening adverb) must come back empty. Only the
  edited lines are spoken again (takes are named by their text).
- **Story frame windows are keyed by line id.** The tower's construction scene maps line ids (`s06`…`s12`) to its
  660-step timeline, so new opening lines take ids that sort before them (`s00a`…) instead of renumbering the film.
