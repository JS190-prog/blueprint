# A room, photographed

**`tools/staging.py`** stages every room of a furnished flat for a photograph; **`tools/stagekit.py`** makes its pieces. It knows
no particular flat: it reads `walls.json` and `plan.json`, closes the doors and tells the rooms apart (living, bedroom, bath,
powder, dressing, laundry, entrance, kitchen), and places ceiling, curtains, stone wall, lamps, tiles, fittings, clothes, towels
and one camera per room (`room_living1`, `room_bath2`, ...) from each room's own size. Two ways in:

- **The apartment has it on by default**, in `build.py`'s stills and in `film.py` alike. `houses/apartment/photo.py` is the
  worked example of a builder calling it: `staging.add(G)`, then its own hand-framed shots `photo_ldk`, `photo_living`, `photo_tv`,
  `photo_dining`, `photo_detail`, `photo_bed`, `photo_bed3`, `photo_master`. `--plain` leaves the staging out. The daylight is
  `build.py`'s `INSIDE` (`--exposure --sun --sky --sun_az --sun_el` override it). The `outside_*` shots draw the curtains back.
- **Any other unit** whose builder was copied from the apartment's is staged from outside; its files are only read:

```
blender -b --factory-startup --python-exit-code 1 -P tools/softkit.py -- --items <unit>/plan.json --key furniture --out <abs>/soft
blender -b --factory-startup --python-exit-code 1 -P tools/staging.py -- <unit>/build.py --list
blender -b --factory-startup --python-exit-code 1 -P tools/staging.py -- <unit>/build.py --soft <abs>/soft --out <abs>/rooms \
    --res 1920x1080 --samples 128
```

`--list` first: it prints each room with its size and furniture, and `CHECK staging`. A wrong room there (two joined, one
missing) is a wall or an opening missing in the plan, not something to place by hand. Room names after the command render only those.
These stills are metered; a film sets its own exposure. `"staging"` in `plan.json` can give the ceiling `rise`, the
wall for the `stone` and cameras (`shots`) where the rule's choice is not wanted. `--selftest` checks the reading of a plan without GPU or assets.

`--wind 2` lets the curtains billow into the room as at an open window (`tools/wind.py`; the apartment's stills and film take
it too). Say it only of a window that opens; the outdoor trees of the apartment stay still.

What the room cameras do, and what `--list` reports with each room (`frame: ...`):
- **Each frame is measured before anything is rendered:** rays on a coarse grid of the frame show the share inside the room,
  bare wall within 0.8 m, the inside of something the near clip cut, a thing at the lens or just behind the cut, the largest
  piece the room is not for (a wardrobe's end in a bedroom), and how much of each main piece's body is in. The rule's camera
  stays unless one of those is wrong. Then every other way in is tried: cut away from each wall, through each door (standing in
  it or back from it, to either side), and for a living room or a bedroom every other place, turned up to 12° either way. A
  new one is taken only when it is clearly better.
- **A builder that does not clean its trace** (no `clean_walls`, as the units copied from Yongin's) leaves face steps of a
  centimetre or two. They showed as a dark line up a wall behind a bed. Staging levels steps up to 3 cm and builds the walls and
  the skirting again. Steps over 3 cm are the building's own (a column, a duct) and stay. The run prints how many it levelled.
- **What a builder must define** is `NEEDS` in `staging.py`; a missing name stops the run with the list. Every unit builder copied
  from the apartment's, or from a copy of it, has them all (2026-12-17: the apartment, Gwangju 84E, 59D, 114A2). Pieces hung on a
  wall (`"wall": [axis, face, way], "at": along it`) and any `*sofa*` kind (`curved_sofa`) are read. A bathroom or a utility
  room open to another space (114A2's to the outdoor unit's) is the rectangle round its own fittings, not the widest one. A
  utility room with neither a window nor a light of its own gets a ceiling panel; without it the photograph was night.
- A `--cpu` check still can show a pocket ceiling's edge black (114A2, 2026-12-17). The same shot on the GPU is right: judge the
  cove on a GPU still.
- In 16:9 a niche (the apartment's 0.90 × 0.62 m laundry) still shows the wall round it: no way in did better, so the frame
  through its door stays.
- `STAGING_DEBUG=1` prints every candidate's numbers when a room's camera is chosen again.
- A camera set by hand (`"staging": {"shots": {"room_<name>": {"from", "to", "lens", ...}}}` in `plan.json`) is measured like
  the stager's own, and the room's line says `frame (set by hand)`: read its numbers the same way.
- **The kitchen's camera is measured the same way** (`KITCHEN frame`): the run, its uppers and the refrigerator whole to their
  tops, the kitchen's share counted up to 75% (closer only shows cupboard doors), things near the lens, and a hanging shade's
  size in the frame. Sixteen places, each turned 8° either way and at 20, 18 and 16 mm, are tried.
- A bed's `"wall"` (`softkit.py`) cuts its duvet and throw off at the mattress on that side. `CHECK staging` fails when that
  side has no wall within 10 cm: 59D's pointed into the room, and its throw read as a board (2026-12-18).
- **The kitchen:** the wall behind the worktop is tiled (`kitchen_tile`), and `CHECK staging` fails while a counter or an
  island stands across the aisle from the sink. An island the sale's documents show stays, with the reason in
  `"staging": {"peninsula": ...}`. The kitchen's camera must then see the floor where one stands at the sink
  (`aisle floor seen`, 25% or more) and the island whole. The rule, the 114A2 case (taken out) and the 84E, 59D and
  Wangsuk 59A cases (kept) are in [references/apartment-complex.md](apartment-complex.md) section 1.

**Before a new film of a staged flat**, and after any change to `staging.py`, go through
[references/staged-film-checks.md](staged-film-checks.md). It lists the number checks and what passes, the
faults seen in finished stills and their causes, the film's measured times and frame checks, and the regression run on
four units.

**A presale film has to say what the buyer gets.** Every run prints `STAGED` and writes `staging.json`: what was added that is
fixed to the building (raised ceiling, stone wall, tiles, sanitary ware, closets...) apart from what is loose, with the note
for the screen. Check the fixed list against the complex's official documents and switch off what is not in them:
`--spec official` (nothing fixed is added, only furniture and loose things), `--spec cove=off,stone_wall=off`, or the same in
`plan.json` (`"spec": {"cove": false}`). An unknown name stops the run. The names are in `ITEMS`.

```
blender -b --factory-startup -P houses/apartment/build.py -- photo_ldk photo_bed --samples 128 --res 1920x1080
blender -b --factory-startup --python-exit-code 1 -P tools/refcam.py -- --solve houses/apartment/photo_move.json \
    --step 3 --out blueprint-out/apartment/walk houses/apartment/build.py photo_ldk --samples 16 --res 480x270
```

In the order they mattered:
1. **Daylight through full-width sheers.** Bare glass showed the coded town and a hard sun; voile (`sheer`: part passes
   straight, the rest glows) turns the window into the big soft light and hides the town. Heavy drapes at the ends, clear
   of the wall: a fold that dips into it shows as white stripes.
2. **Lamps that are on, weaker than the window:** a lowered ceiling with light hidden in its edge, a floor lamp, bedside
   lamps. White balance between the two (`--kelvin 5700`), or the whole flat goes yellow. Walls at 0.75, not darker.
3. **Cloth, wood and floor are scans at their true size** (cloth 0.27 m, boards 1.7 m), recoloured by dividing by the
   scan's own brightness (`cloth`, `scan_level`). A rug is hair curves, not a bumped plane.
4. **Few things, each whole:** plates, books, a cup, candles, a vase. Poly Haven's `dry_branches` are tree limbs and filled
   the room; twigs are drawn as curves.
5. **The camera is level and the lens shifts** (`shift_y`), so verticals stay upright. Look at the frame's edges for a chair
   cut in half.
6. **An appliance is built to its data sheet.** The refrigerator read as a white box until its sizes came from the maker (a
   kitchen-fit body of 912 or 595 x 1853 mm, the doors proud of a 610 mm body), with gaskets, gaps, recessed grips, feet and a
   cabinet round it. The split height of the doors had no source and is a guess.
7. **A small room is shot square on from behind its own wall**, which the near clip cuts away; door leaves are hidden for that
   shot only. A room under 1.1 m deep is seen through its door. Nothing with a shade stands within 1.9 m of the lens.
Measured on the RTX 5050 (2026-12-17): a 1080p still at 128 samples about 45 s, a film frame at 64 samples 22 s, the 8.6 s walk
about 1.6 hours; flicker median 0.67. `frameqc.py` counts some 100 "fireflies" a frame: gaps between the plant's leaves
against the window, which stay put from frame to frame.
A line across the floor was a real 11 mm gap between two traced floor strips, not a texture: cast a ray before repainting
(`close_strips` now shuts such gaps in floor and walls, except where that would move a window or door).
