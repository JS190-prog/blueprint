## Rules that cost a day each to learn

- **`scene.render.use_persistent_data = True`** on a film render: over twice as fast with the same frames (compared on
  three stretches of a construction film with animated parts: no pixel differed by more than 40 of 255).
- **An animated emission makes every face of that material a light.** Cycles counts a material as an emitter when its
  Emission Strength is linked, even while the link gives 0, and puts each of its triangles in the light tree. The
  courtyard film keys a landing flash and a wave edge into every material: with the instanced forest that was 32.5
  million emitters, 90-150 s a frame with the GPU idle while the light tree was built, and an out-of-memory stop at frame
  463 (2026-12-18). Once a material's glow is over for good, set `material.cycles.emission_sampling = "NONE"` (lamps and
  screens keep AUTO): 10,407 emitters, 119 s down to 26 s, the same picture within the seed-only noise (`tonecmp ab`).
  Set it in `frame_change_pre` and call `material.update_tag()`, or a render already running keeps the old setting
  (`houses/courtyard/film.py`, `glow_sampling`). A SLOW line from `longrender.py` with the cooling mode on high is the
  sign to look for this; `--debug-cycles` prints the emitter count.
- **A sky HDRI has its own sun.** Cap it (Vector Math MINIMUM with 2.0) and let the Sun lamp cast the only shadows, or
  shadows double and bright dots appear.
- **Overlapping faces on one plane give black dots.** Offset them.
- **Specular keeps far ground grey.** A dark ground still reads grey at a grazing angle because it reflects the sky.
  Fade the specular out with the colour.

- **Tone mapping:** Khronos PBR Neutral. AgX turns a sunset orange into beige. A dark, wet or lamp-lit scene is the
  exception: AgX with the High Contrast look (`houses/alley`).
- **Glass:** thin, Transparent mixed with Glossy by Fresnel, no refraction. Smooth shading on an unbevelled box
  turns glazing into lenses; smooth only with a bevel and harden normals.
- **Poly Haven "set" files** (a row of shrubs, a heap of rocks) are split into single plants (`model_variants`).
- **A Mix node clamps its factor** by default: turn `clamp_factor` off for a sun disc or a halo added over a sky.
- **Painted tile joints double up** once a slab is cut into real tiles for the film: drop the painted joints there.
- **The camera never faces a blank wall at close range.** Coming in through an opening it turns round to the view
  in the opening, then pulls back into the room.
- **Furniture is beige unless something says otherwise** (the person's rule, 2026-12-23): kitchen, bathroom, shoe and
  wardrobe units, wooden furniture, inner doors and their frames. The plan's own `theme`, a brochure, a reference or
  the person's word goes first. `lookkit.beige(principled, name)` makes it (linear 0.56 0.475 0.38, roughness 0.42; one
  material per part, so a film can still change one). The apartment builder does it by itself, and `--furniture wood`
  renders an earlier film with its old finishes. Floors keep their wood; skirting and switches stay white.
- **Films run a length that is not round** (18-25 s), and each house gets its own.
- **Images in the repo:** only what the person owns or CC0. A brochure plan stays with the person who brought it.
- **Each film picks its fonts, and only from open-licence fonts the project carries.** Choose them for the film the
  way the news-explainer-video skill picks a theme (`references/theme.md`: a pair from the Google Fonts with a Korean
  subset, all OFL (as of 2026-12-04), different from the last films), one pair for the 3D letters (station names, card titles) and the
  burned-in captions alike, and copy the files with their licence into the project's `assets/fonts`. Never a system
  font: the third presale film used Malgun Gothic everywhere, which is licensed to one Windows machine (as of 2026-12-04), so its 3D
  letters could not move to a cloud GPU unchanged (2026-12-04). Builders read the font relative to themselves, with an
  environment override; variable fonts open at their thinnest weight in Blender, so use one file per weight.
- **Build every stage before a long render renders any.** Each scene script takes `--dry` (build the scene against the
  current inputs, then exit before the first frame) and the long render runs all of them first (`longrender.py` stage
  `dry`). A scene copied from another film with that film's narration lines built in failed in 5 seconds, three and a
  half hours into a night render, and sat failed for an hour after the wait for the job had timed out.
