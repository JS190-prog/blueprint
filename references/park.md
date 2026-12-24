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
   `N trees (M from models)`: when M is short, add only the missing species to the library. First
   `python tools/plantgen.py find <botanical or English name>` (1,362 generated plant presets (as of 2026-12-15); the Korean
   landscape species are there under their English names: 소나무 Japanese Red Pine, 느티나무 Japanese Zelkova, 잣나무
   Korean Pine, 메타세쿼이아 Dawn Redwood, 은행나무 Ginkgo, 왕벚나무 Japanese Cherry, 영산홍 Satsuki Azalea, 회양목
   Common Box), then `plantgen.py add <the table's species name> --preset "<name>"` with the season's leaf colour,
   which writes the model and the manifest entry in a few seconds. When the species is not in the catalog, take the
   preset closest in habit and say in the report which species stands in for which. A scan is still the choice for
   a plant the camera stops beside (`make/` beside the manifest holds the scripts and notes of how the scanned
   models were made). `--no-assets` gives stand-in trees for a first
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
   built: say so when the drawing calls for them. A tree in a grate or planter, where a tripod does not fit, takes a
   triangle or square stake shaped to the grate (LHCS 3.1.9 note 1); the square one is not built either, so model it
   by hand. A scene of the park years after planting shows none, since stakes come off once the trees root: render
   it with `--no-stakes` and say so. A park built by a script of its own, outside `houses/park/`, follows the same
   rules.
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
   - **Wind:** `--wind 4,30` (m/s, and the direction it blows to in degrees from plan +x) moves the trees, in the film
     and in `--paths`; staked trees bend above the tie. Hedges, shrub masses and stand-in trees stay still. Every frame
     then moves geometry, so time two frames before a long render. See `wind.py` in [the tools](tools.md).
   - **Compositing:** the line drawing turning into the 3D is done in compositing, over the static first frame. For
     example, a wipe with the plan's lines lingering behind its edge, ending in an alpha fade to whatever comes next.
