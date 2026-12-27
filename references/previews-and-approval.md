# Previews and approval

**Approval is what the person says after seeing the last preview.** A check that passes, by you or a child agent, is not
approval, and an approval given before the picture changed no longer counts. The 1080p render waits for it (the person,
2026-12-23).

**Check frames, not code.** Contact sheets every second of the film at low resolution before the long render.
**A narrated film is approved three times, cheapest first: a plan film before anything is built, a browser preview
of the built scenes, then 1080p** (between the last two, Cycles stills for the look and a 270p preview only of the
shots the browser cannot show; a film without narration starts at the browser preview). The plan film
(`tools/animatic.py`) is the script spoken by the film's own voice over one generated still per shot (a `shot` field on the line that starts it, the lines after it keep it) with the
film's captions, and a numbered sheet of the shots. Generate the stills with the machine's image model (Codex:
`animatic.py images plan/shots.json --imagegen <codex_imagegen.py> --homes main,alt`, one job per account at a time;
check the accounts' credit first); the plan is shown only when every shot has its image, a grey card with words is not a plan (the person, 2026-12-04). The
person settles on it what the film says and shows: the opening hook, which rooms and places appear, what a route or
a label should look like, every sentence and how it is read (the takes are named by their text, so the film reuses
them). On the third presale film (2026-12-04) all ten points of the first preview review and the stray commas after
it were of this kind, and each round of them cost a rebuild and an hour of 270p render; the plan film takes the
voice time plus a few minutes. The stills are a brief, not the look: they are never cut into the film, and their
text is drawn by the tool, never by the image model.
**The built scene is approved in the browser before any Cycles film (the person, 2026-12-15).** `tools/webpreview.py`
writes the film script's own scene, camera, moving parts, suns and lamps into one HTML file that plays in three.js
through the photoreal kit (physical sky and sky light, sun shadows, ambient occlusion, motion blur, AgX), at the
scene's own exposure. The person drags the time bar, plays it with the narration (`--audio`), steps frames and jumps
to the film's moments (`--markers timeline.json`), with nothing to install and no GPU render:

    blender -b --factory-startup --python-exit-code 1 -P tools/webpreview.py -- --out blueprint-out/courtyard/preview.html \
        --markers houses/courtyard/timeline.json [--audio voice.wav] [--step 3] houses/courtyard/film.py --no-render

On it they approve the path, the timing, the framing, the layout and the build order, and where the sun stands;
a fix found there is exported again (minutes), never rendered. It is not where a look is approved, so say so when
showing it: each material is its Principled colour, roughness and normal image (box mapping kept), node effects
show as the finished material throughout (the courtyard's clay-to-real wave and flashes do not play), the sky is
the kit's for the scene's sun, lamps light without bounce, glass is a tinted mirror. Those are approved on Cycles
stills of the moments concerned (step 4). Only object motion is exported: a mesh that deforms (a rig, cloth, shape
keys, wind in leaves and curtains) keeps its first pose, so shots with people keep the number checks below and get a 270p Cycles preview of
those shots alone. Scanned plants are thinned to `--mesh-tris` (cards kept at random and grown, bark clustered);
a single flat sheet (the input sketch or plan) keeps its picture at 2,048 px. Measured on the courtyard
(2026-12-15): 2,750 objects, 32 M polygons of trees thinned to 513 k triangles, 720 frames sampled on the CPU in
8 minutes (`--step 3`: 4.5), a 25 MB file, about 20 ms a frame on the RTX 5050. It opens by double-click; the
person's browser needs WebGL 2 (as of 2026-12-15).
A planted garden exports too: a geometry-nodes scatter is written once and drawn at every place (`--scatter-frame` a
frame where the beds stand at full height), and a film with cuts names them in `--cuts`. Measured on a 2,100 m2 garden
(2026-12-27): 19,588 plants and 31 trees, 200 s at `--step 4`, 95 s to export, 1.7 GB of memory, a 37 MB file, 17 ms a
frame. Small flowers keep a few cards each there: colour the bed under them with the plant's mean colour, and judge
planting density on Cycles stills.
After the 270p preview, a fix is checked the cheapest way that shows it, never with a whole new preview:
a sentence, a reading or a comma: speak the line again, `clock.py frames`, and cut the approved 270p frames of the
scenes whose length changed to the new length (trim the end, or drop frames evenly) under the new voice, minutes;
a look (a colour, a sign, a piece of furniture): two to four stills of that scene; a camera move or an order:
render only that scene at 270p, every other clip reused. The 1080p render then makes everything at its true length.
The resumable job builds only the stages it still has to render for its preflight (`tools/longrender.py`); a
pipeline that preflights every stage, reused or not, spent 38 of its 60 minutes of a one-line fix doing so.
**Check first, then make the final: the first whole film the person sees is the browser preview; after it, a 270p
preview only of the shots it cannot show (people and other deforming meshes, a material change the film is about,
lights coming on in a dark room), then 1080p. Nothing in between.** Render those clips at 480x270 (upright
270x480) with 6 samples and `--step 3`, cut it with the narration at a third of the frame rate and show that: the apartment's 24.6 s film takes about 8 minutes
this way, against about 43 for every frame at 854x480. In those shots it settles what the browser could not: the
motion of what deforms and the timing of what changes look. What it cannot show is settled on stills, before it: materials, small fittings and the view outside on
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
A person a shot shows taller than about a third of the frame height is a Humanoit figure by default (the
`humanoit-people` skill; the person, 2026-12-23): at that size an MPFB face, hands and hair read as a mannequin, more
so at 1080p. Run the number checks above on the MPFB rig first, because the replacement copies its motion, then
replace the figure and look at the stills of hands, mouth and hair again before the 270p preview. People smaller than
that in every shot stay MPFB. The replacement is required whatever the number checks say (they find bad motion, not a
mannequin face), and its procedure is not here: invoke the `humanoit-people` skill, or read
`~/.agents/skills/humanoit-people/SKILL.md`, before the first still or preview of that person.
Fix by the cheapest check above (a pose or a timing: stills of that range, never a new whole preview).
Before that long render, render about one second at 1080p from the busiest stretch (`film.py --from 21.5 --to 22`):
it measures the frame time and shows what only full size and motion blur show. On the apartment (RTX 5050, 64
samples, 2026-12-03) a frame took 35 s in the kitchen and 52 s facing the windows, so the whole 738-frame film is
about 8-9 hours: run it overnight as a resumable job and tell the person that range. Its 1080p frames passed
`frameqc.py --flicker` (boil median 0.5-0.6 levels), and the white dashes it counted as fireflies by the balcony
plant were sun glints on its leaves smeared by the camera's turn: they sit in the same place in neighbouring
frames and `--clamp 4` did not change them. Noise moves between frames; a glint stays.
