## From a pen drawing to the render

A still or a fixed-camera film can open as a pen drawing on paper, take its colour wash by wash, and then turn into
the render in place. Every edge of the drawing is the render's own, because the drawing is painted from that render's
geometry passes:

```
blender -b --factory-startup --python-exit-code 1 -P houses/courtyard/build.py -- aerial --samples 128 --res 1920x1080 --passes --tag _pp
python tools/paintover.py paint blueprint-out/courtyard/render_aerial_pp.png --out blueprint-out/courtyard/drawn_aerial.png
python tools/paintover.py film --real blueprint-out/courtyard/render_aerial_pp.png --drawn blueprint-out/courtyard/drawn_aerial.png --origin 6.1,7.6 --out-dir <frames> --step 3 --size 480x270
```

`--passes` (`tools/paintpass.py`) writes depth, normal, position, diffuse colour and object/material index beside
each still as `<still>.npz`. `tools/paintover.py` runs in the `anime` conda env (numpy, opencv, numba;
`~/miniconda3/envs/anime/python.exe`, no activation needed: it puts the env's `Library\bin` on PATH itself, without
which numpy's LAPACK kills the process with no message, exit 0xC06D007F). `paint` writes the drawing, its ink and
`.layers.npz`; `film` writes the frames: blank paper, the pen (`--pen` s), the colour (`--colour` s), the turn from
`--origin` (x,y in metres, the tree the house is built round) outward with the sky last (`--turn` s). Every stage
can be set to 0. Strokes and the pen's breaks are fixed to the surfaces, so in a moving camera's frames they stay on
the house instead of sliding over it; the paper's grain stays on the screen on purpose, as the sheet in front of the
lens. A film is CPU work only: the preview (`--step 3 --size 480x270`) of a 15 s film takes under a minute.

Before a moving shot is painted, render a few frames of the move with the passes and count the strokes that come
back on the same surface point (`--cpu`: half the cores, while another job has the GPU):

```
blender -b --factory-startup --python-exit-code 1 -P tools/paintmove.py -- --out blueprint-out/courtyard/move_test --frames 6 --truck 0.3 --target 8,8.5,1.4 --cpu houses/courtyard/build.py corner --samples 32 --res 960x540
python tools/paintover.py persist blueprint-out/courtyard/move_test/render_0?.png
```

- **What holds is how far apart the strokes are on the screen, not their layer.** On a 30 cm-a-frame truck, strokes
  9 px apart came back 97 %, 4.5-5 px 95 %, 2.5-3 px 88 %, 1.5 px 68-73 %, under a pixel 15-35 % (the same move
  rendered at 1080p, 540p and 180p). So the film at 1080p keeps all three layers (97 / 95 / 88 %), while a 270p
  preview of a moving shot blinks far more than the film will: judge the blinking from `persist`, not from that
  preview. The 1080p check (6 frames, 32 samples, GPU) took 3.5 min to render and 40 s to measure.
- **Count strokes, not pixels.** Comparing two painted frames pixel by pixel, even warped onto each other with the
  passes, measured mostly the render's own change from frame to frame (about 6/255 at 32 CPU samples) and barely told
  screen-fixed paint from world-fixed paint. A pan cut from one 1080p frame (no render change) did: 4.20/255 to
  0.34/255.
- Leaving out the lattice cells a surface only grazes made the large strokes worse (95 to 90 %): kept as it is.
