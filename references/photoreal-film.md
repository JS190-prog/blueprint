## Photoreal, like a reference film

"Make it look like this video" means the finished picture: surfaces, light, weather and things, then the camera. The worked
example is **`houses/alley/`**, an old Korean alley after rain built to stand next to such a clip:

```
python houses/alley/fetch_assets.py
blender -b --factory-startup -P houses/alley/build.py -- start mid end --samples 192 --res 1920x1080
blender -b --factory-startup --python-exit-code 1 -P tools/refcam.py -- --solve houses/alley/move.json --clear 0.3 \
    --step 3 --out blueprint-out/alley/preview houses/alley/build.py start --seconds 15 --samples 16 --res 480x270
```

Copy its materials and helpers for a street, a courtyard or any outdoor scene seen from eye height; take the reference's
quality, never its shop names, signs, logos or exact layout.

1. **Read the clip for look, not for things.** Three full-size frames (first, middle, last), and for each: where the light
   is cold and where warm, what is wet, where dirt sits, what stands at the edges. Look at faults you would call "CG".
2. **Surfaces are scans that have been outdoors.** `K.textured(...)` then `lookkit.weather(m, ao, streak, damp, soak, moss)`:
   dirt in corners, rain runs under eaves, damp rising from the ground, all in world space. A floor gets `lookkit.wet(m,
   water, size, ripple, seconds, pools)`: damp ground, a soaked rim and puddles from one mask. Put `pools` where the picture
   needs a mirror, in front of something bright. `lookkit.rain` falls through the shot.
   - Measure a scan's mean colour before using it as paint: `green_metal_rust` has a mean of 0.07, so a tint over it came
     out eight times too dark until it was scaled by 13.
   - A plank scan already has its seams: on single boards it reads as tiles. Use a plain grain (`rough_wood`) there.
   - Give parts cut from one wall a `rest` property equal to their location, or the bricks jump at every joint.
3. **Two lights that disagree.** An overcast sky (cool, `--sky`) and small warm lamps you can see (bulbs in shades, the shop's
   tubes, a lit window). View transform AgX with the High Contrast look for a dark, wet scene: with plain AgX and more
   haze its blacks sat at 0.13 where the reference had 0.02 (haze now 1,400 m of visibility). Check that every lamp reaches
   its room: the masses behind the side walls had swallowed the lamps of the side windows.
4. **Things at the edges.** Pots, jars, crates, a meter with its cable, pipes with brackets, wires, weeds in the joint, a few
   leaves. Scans at their own size (`scale`, not a guessed `height`: guessed tins came out as washbasins); code for what
   has no scan, with its small parts (the bicycle's spokes, the gate's rivets).
5. **Match the tones before judging materials:** `python tools/tonecmp.py reference.png render.png` says blacks, middle,
   highlights, warmth. Then put the pairs on one sheet, write one list of differences, fix, render again (960x540 at 48
   samples is 6 s a view on the RTX 5050). The alley took five rounds.
6. **Film it.** The rain, rings and reflections do not exist in the browser preview, so this kind of scene shows its first
   whole film as a 270p Cycles preview (`--step 3`, 16 samples: about two minutes for 15 s). 1080p at 96 samples took
   26 s a frame: 3.3 hours for the 451 frames, a resumable job after approval. `frameqc.py` counts 300-400 "fireflies" a
   frame here: they are glints on spokes, water and shelves, and nine in ten sit in the same place a frame later.

Close up, what still tells: rice sacks and other soft things made in code, foreign labels on the scanned tins, and the same
packet repeated along a shelf. Keep those more than 4 m from the lens, or sew and draw them for the shot.
