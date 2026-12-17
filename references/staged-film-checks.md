# Checks for a new film of a staged flat

Go through this when a film shows the inside of a flat staged by `tools/staging.py`. That covers a new unit builder, a
new complex, or any change to `staging.py`, `stagekit.py` or `softkit.py`. Run the checks in this order. Each costs
less than the one after it, and a check that fails stops the run until it is fixed. Every fault in step 3 was found
by eye on a finished still in December 2026, after the number checks had passed.

`B` below stands for `blender -b --factory-startup --python-exit-code 1 -P`.

## 1. Before anything

- **The GPU is free.** Run `nvidia-smi --query-gpu=utilization.gpu,memory.used --format=csv`. Render only when nothing
  else holds the GPU: two jobs at once crashed this laptop.
- **The sewn furniture is kept in the unit's own folder.** Give `<unit>/soft` to `softkit.py --out` and to `--soft`.
  Gwangju 84E's sewn pieces were first written to a session scratchpad that a three-day cleanup empties. Once that
  folder is gone, the builder's own boxy sofa and bed come back, with only a `not sewn` line in the log. `staging.py`
  now refuses a `--soft` folder inside the temp folder. In `--list`, a `staging: ... is not sewn in ...` line means a
  piece is missing from the folder. A unit that was never sewn shows the builder's boxy pieces: sew it with
  `softkit.py` before its stills. Gwangju 59D and 114A2 and Wangsuk 59A were sewn on 2026-12-17 in about 3-4 minutes
  each, on the CPU.
  114A2's living-room sofa, the theme's `curved_sofa`, was sewn on 2026-12-18 (`curved_sofa_96x215`, 64 s); give its plan
  entry `"mats"` for the builder's own materials (114A2: `{"sofa": "sofa_body", "oak": "case_base"}`).

## 2. Number checks, no GPU (minutes)

| Command | Pass |
|---|---|
| `B tools/staging.py -- --selftest` | `staging selftest ok` |
| `B tools/staging.py -- <unit>/build.py --list` | see below |
| `B houses/apartment/film.py -- --no-render --check` (or the unit's own film script) | exit 0, `CAMERA CHECK: 0 offences`, `CHECK photo: []` |

What to read in `--list`:
- **A run that stops** on `NEEDS`: the builder is missing a name the stager reads. Add it the way the apartment's
  builder defines it.
- **One `ROOM` line per room of the plan**, with the right sizes. Two rooms joined into one, or a room missing, means a
  wall or an opening is missing from `plan.json`. Do not place the room by hand. Check that the furniture listed is
  that room's own: 114A2's utility room first took in the outdoor unit's space, and its "washer" was the
  air-conditioner unit.
- **`staging: N wall faces of the trace levelled`.** On 2026-12-17 the units gave Gwangju 84E 28, 59D 8 and 114A2 6.
  A builder with `clean_walls` (the apartment) prints nothing. A much larger number on a new unit means its trace is
  rough: look at its walls in a still.
- **`frame: ...` on each room line.** The camera was replaced when its cut was above 8%, its main pieces were less
  than 50% whole, or one other piece covered more than 20% of the frame. A room that still reports such numbers after
  the search had no better way in. Look at its still first. `cut at the edge` is reported only: the largest sliver of
  furniture (under half of it in the frame) within 2.5 m that the frame's sides or bottom cut. Over 3% in a living room or
  a bedroom, look for a chair in the foreground. A camera set by hand in `plan.json` (`"staging": {"shots": ...}`) is
  measured the same way and its line reads `frame (set by hand)`. Until 2026-12-18 the line measured the stager's own
  camera there, and Wangsuk 59A bedroom 2 printed a 14% cut that its still did not show.
- **`KITCHEN frame: ...`**: the kitchen's share of the frame, its units and refrigerator whole, other things near the lens,
  and the hanging shade. The rule's camera was replaced when the units were less than 90% whole, the kitchen had less
  than 70% of the frame, other things near were over 5%, or a shade was over 1.5%. With a kept island the line ends
  in `aisle floor seen`: the share of the floor 0.4 m in front of the run, along the island, that the camera sees with
  nothing in front. Under 25% the island reads as one block with the units; the search then looks for a camera that sees
  that floor and the island whole, and costs every point of the frame the kitchen fills under 70%. The sixteen places
  measured closely stand at least 0.45 m apart, so the search is not spent on one corner.
- **`CHECK staging: []`.** A kitchen entry means a counter or an island stands across the aisle from the sink. Take it
  out of `plan.json` only with the person's word. Keep a copy of the old plan and record the change in the unit's
  `NOTES.md`, as 114A2 did. If the sale's own documents show the piece, give the reason in `"staging": {"peninsula": ...}`
  instead, as 84E, 59D and Wangsuk 59A did. Search the notice for 아일랜드 first: Gwangju's furniture clause says island
  tables are fixed once fitted ("(아일랜드 식탁 포함)"). See [apartment-complex.md](apartment-complex.md) section 1.
  A `bed at` entry means a bed's `"wall"` side has no wall within 10 cm. In softkit's frame +y is the head turned a
  quarter clockwise on the plan, so `"head": "-x"` with `"wall": -1` is the north side, not the south. Give the side that
  touches a wall, or no `"wall"`, and sew that bed again.
- **`STAGED`**, the list of things fixed to the building. Check it against the complex's official documents, and
  switch off with `--spec` whatever they do not include.

## 3. Room stills (GPU, about 45 s each at 1080p and 128 samples)

```
B tools/staging.py -- <unit>/build.py --soft <abs>/soft --out <abs>/rooms --res 1920x1080 --samples 128
```

Put every room on one sheet and look at each still for the faults found before:

| What it looks like | Seen in | Cause and fix |
|---|---|---|
| A wall fills a third of one side of the kitchen | 59D kitchen; Wangsuk 59A kitchen (2026-12-18, the wall at the end of the tall units) | Measured now: `KITCHEN frame` gave the kitchen 9% of the frame. 59A's had 55%: a kept island's search allowed down to 50%, and its sixteen best places were all at the end of one corridor. The floor is now 70% and the places are spread out, and it shows 87%. If a kitchen still looks wrong, set its camera by hand: `"staging": {"shots": {"room_kitchen": {"from": [x, y], "to": [x, y], "lens": 18}}}` |
| A thin dark line up a wall | 84E bedroom | A trace step of 1.7 cm, levelled now. Cast a ray before blaming the material |
| Black or hollow inside a thing at the frame's edge | apartment bath | The near clip cuts a piece (the washer's back). Read the room's `cut` |
| The end of a wardrobe fills the foreground | 84E bedroom 3 | Read the room's `largest other piece`. The search now turns the camera to avoid it |
| Something stands across the aisle from the sink, or the wall behind the worktop is bare | 114A2 kitchen | `CHECK staging` and `kitchen_tile` |
| Chairs fill the front of the kitchen | 114A2 kitchen | Measured now (`other things near`) |
| A kept island reads as one block with the units, or shows as a corner of worktop at the frame's edge | 84E, 59D, Wangsuk 59A kitchens | `aisle floor seen` was 0%: the island hid the floor in front of the run. The camera now needs 25% of that floor and the island whole, and goes to the island's open end (a 14 mm lens is tried) |
| Close enough to fill the frame, but the tops of the uppers or the refrigerator cut off | 59D kitchen, first fix | The kitchen's share stops counting at 75%, the units and refrigerator must be whole to their tops, and a 16 mm lens is tried |
| A chair cut by the frame's edge in the foreground | 59D living room (a dining chair's back), 114A2 bedrooms 2 and 3 (office chairs), 84E bedrooms 2 and 3 | `cut at the edge` over 3%. Do what a photographer does: push an office chair in to its desk (its `at` 0.2 m from the desk, no `turn`), or set the room's camera by hand with a `_why`. A search weighing it moved 59D's camera to a worse corner |
| A white sheet edge stands up beside the pillow of a bed against a wall | Wangsuk 59A bedroom 2 (a `"wall"` bed; also 59D bedroom 2 while it wrongly had one) | The turned-down band's wall edge is pinned where it starts. From 0.70 m it stood 10 cm over the duvet. `softkit.py` now starts it at 0.63 m, like the throw. Sew a wall bed again if its `.blend` is older than 2026-12-17 |
| The throw lies on a single bed as a flat board, and the duvet stops at the mattress on the side facing the camera | 59D bedroom 2 | Its `"wall": -1` pointed into the room, 1.82 m from any wall (the window wall was 0.36 m off the other side). `CHECK staging` now names such a bed. Without `"wall"` the duvet and throw hang down both sides, like the double bed's |
| A pendant globe takes the top of the frame | 84E kitchen, first fix | `hanging shade`: a shade's projected share over 1.5% costs the frame |
| The utility room is as dark as night | 114A2 utility | A ceiling panel is added when the room has no window and no light |
| The washer is seen from its side | 59D utility | The camera prefers the ways that face the room's main pieces |
| A sofa or bed looks like a box | 59D, 114A2 | Not sewn: step 1 |
| Big flat cushions and a throw sit on a sewn sofa | 114A2 living room, first sewn curved sofa | The builder drew that sofa itself, and its pieces carry no `part`, so the stager left its cushions and throw. It now also takes out the builder's `sofa_` pieces inside the sofa's rectangle |
| The edge of a pocket ceiling is black | 114A2, `--cpu` only | Render the still again on the GPU before fixing anything |
| A niche shows the wall round it | apartment utility (0.90 x 0.62 m) | A known limit: no way in did better |

Show the sheet to the person before the film.

## 4. The film

The order is the one in SKILL.md step 9.
1. Approve the path, timing and framing in the browser preview (`tools/webpreview.py`). A staged flat needs
   `--mesh-tris 15000 --step 2`. With the default 40,000 the apartment passed the 1.5 million triangle budget at frame
   421 of 738, 13 minutes in, because of the scanned plants and the sewn sofa and beds. With these options it took
   6.5 minutes and wrote 1.24 million triangles in a 35.7 MB file. A file over 25 MB does not show inline in a chat; open
   it in a browser.
2. Approve materials, glass and lamps on Cycles stills of three or four moments.
3. Render a 270p preview only of the shots the browser cannot show.
4. Preflight the 1080p job, then render it.
5. Run `frameqc.py` and then `finish.py`.

On the RTX 5050 a 1080p film frame at 64 samples took 22 s, and the apartment's 8.6 s walk about 1.6 hours.
With this staging (2026-12-17) the walk, frames 451-709 at 64 samples, took 24.8 s a frame and 1 h 47 min in all, with
no SLOW line. `frameqc.py --flicker` gave fireflies median 0 (max 10), flicker median 0.605 (p90 0.725), no pops, and
one warning: frame 658 is 1.1% clipped white, the underside of the pendant shade blurred by the turn. `finish.py` took
85 s.

## 5. After a change to the stager

Run `--selftest`, then `--list` on the apartment and on the Gwangju 84E, 59D and 114A2 units. Compare against the
numbers in step 2:
- the levelled counts: 28, 8, 6, and nothing for the apartment;
- `CHECK staging`: empty for all four (84E and 59D keep their islands with a reason).
- `KITCHEN frame` (2026-12-17): 59D kitchen 91%, whole 75%, aisle floor seen 50%; 84E 97%, 83%, aisle 25%; 114A2 97%,
  100%; the apartment 70%, 100%, shade 1.4%. Wangsuk 59A, if it is run: 87%, 92%, aisle 25% (55%, 100%, 31% before 2026-12-18).
- the rooms with a camera set by hand (2026-12-18), `cut at the edge`: 59D living room 2%, 84E bedroom 3 1%, 114A2
  bedroom 3 0%, Wangsuk 59A bedroom 2 0%.

Then render only the rooms whose `frame:` line changed. Put each before and after still side by side on one sheet.
