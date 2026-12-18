## A camera move from a clip

A clip's **camera move** is measured, not imitated by eye:

1. **Solve the shot** with the `video-to-blender` skill (one continuous shot, about 4 minutes on the CPU). Open its
   `solve_points.jpg`, and stop on `NO SOLVE` or `WARNING PARTIAL SOLVE`: a locked-off camera, a cut or a zoom has no
   path to take. Give it a real height to scale by (`--scale`/`--at`, a thing standing on the floor), else its metres and
   speeds are assumed and the report says so.
2. **Put the move into the house** with `tools/refcam.py`. It starts (`--anchor end`: ends) at the camera of one of the
   house's shots, under that shot's light, and turns and scales as one piece:

   ```
   blender -b --factory-startup --python-exit-code 1 -P tools/refcam.py -- --solve <abs>/camera_solve.json \
       --out blueprint-out/apartment/refmove --scale 0.4 --stills 0,7,14 --cpu \
       houses/apartment/build.py living --samples 32 --res 960x540
   ```

   `MATCH` is the transfer checked against the clip's own tracked pixels (3 px or less); it says nothing of how the house
   looks. `CLEARANCE` names each thing the path goes through or passes nearer than 0.45 m to, and nothing is rendered
   until it is clear: a smaller `--scale`, another `--at`, or move the thing. Read `REFCAM`'s peak speed after scaling
   (a walk is about 1.4 m/s) and set `--seconds` by it. `compare.jpg` puts the clip beside the house at the same moments.
3. **Approve it in the browser** (step 9): `tools/webpreview.py -- --out <abs>/preview.html tools/refcam.py ...
   --no-render <build.py> <shot>`. Then the same command without `--stills` renders the frames and resumes.
   A `film.py` that mixes the move with its own camera calls `refcam.Move(...).at(t)` from its `cam_at`.

When the clip shows a **building or a room to rebuild**, the solve is also a survey: its points are in metres, in
`starter.blend` as `REF_points` with the clip behind the camera. Read widths, heights and openings off them into
`plan.json` ([Building a new house](../SKILL.md#building-a-new-house), step 1), each marked as measured from the clip, and check two known sizes first; what the clip never
shows is asked or chosen with a reason, as with a drawing. Build in that scene's axes and its camera is the reference
framing for step 4.

In the report keep what was measured from the clip (lens, path, angles) apart from what was chosen (light, roughness,
shutter). The move is the reference here; its people, signs, logos and footage do not go into the film.
