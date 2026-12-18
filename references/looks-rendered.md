# When a frame still looks rendered

Read this when a still or a film frame reads as CG, a model or a toy, before turning any setting up. Find the cause
first: one look can come from the light, the surface or the geometry, and the fix for one makes the others worse.
`archviz-checks` (its photoreal diagnosis) is the general order of work; this page is what to look at in a Blueprint
scene and which tool changes it.

## 1. Judge at the size it is delivered

Look at the whole frame at delivery size, then only the part in question enlarged. What can be seen at that size
decides what is worth modelling or fixing, and it differs inside one frame (the near street tree and the far forest).

A member facing the camera near the middle of the frame is about

    pixels = frame height (px) x width (m) / (2 x distance (m) x tan(vertical field / 2))

wide. In a 1920 x 1080 frame with a 40° vertical field an 8 cm mullion is 4 px at 30 m and 1 px at 120 m.

- Under a pixel a member becomes a tone or a band. Do not thicken it to make it read, and do not leave it out.
  Keep the tone it makes.
- In a film, a row of members under about 2 px (mullions, louvres, tile joints, railings) crawls and shimmers
  as the camera moves. Where the camera passes them at that distance, give the row a texture or a band of its
  average colour. Look at those frames full size at speed: `frameqc.py` finds flashes, not a slow crawl.
- Detail that only shows enlarged adds render time and nothing else.

## 2. Tell the causes apart

| What is seen | First tell apart | The fix in the scene | Too far |
|---|---|---|---|
| A house, a chair or a tree floats | Does it touch? Does its shadow start where it stands? | Make it touch (sink a base 1-2 cm; a gap is a modelling fault, not a lighting one). Then the narrowest dark line at the contact, fading out. | Every edge outlined in black; two shadows (an HDRI with its own sun beside the Sun lamp, see `render-rules.md`). |
| A wall reads as plastic | Compare the same material in sun and in shade. If the odd change runs across several materials, it is the light or the exposure. If it stops at the material's edges, it is the surface. | Light: the sun, the sky's strength, the exposure. Surface: roughness that wanders (`lookkit.wear`), the normal map's strength and its Non-Color space. Matte paint is a broad, weak highlight; polished metal is a sharp, directional one; rough stone scatters. | Every face glossy as if wet; a material that crosses a joint. |
| Glass or metal glints without a world behind it | Does each pane show the same sky and the same buildings across the street? Does the reflection turn at a corner? | One flat pane is one continuous reflection. The world the camera sees is the one the glass reflects. Opaque spandrel panels between floors are not mirrors. | A different sky in every window; reflected buildings that do not exist. |
| A room is flat, or the soffit under an eave is black | Is there a path from the opening: sun on the floor, light off the floor onto the wall? Is the window or the room at its exposure limit? | Light falls off from the opening inward. The floor's colour faintly tints the wall near it. Deep gaps keep their dark (`interiors.md`). | A new lamp nobody would have; walls that glow; one flat grey for every shadow. |
| A night view looks pasted together | Does every lit lamp light something: the floor under it, the ceiling, a column? | Light and reflection come only from lamps that are on. Keep some dark places outside the light. | Every window lit; glow with no source. |
| Planting looks cloned | Repeated outlines, one green, no gaps showing the sky? | Variants, turned and scaled, with a little hue shift (`plantgen.py`, the park library). Near crowns: gaps and inner shade. Far: overlapping clumps with big lights and darks. | White rims on leaves; saturated green; new trees hiding the facade. |
| The distance is flat | Is the depth already in the overlaps and the shadows? | Air on the far things only (`lookkit.haze`); the near and middle ground keep their contrast. | Grey fog over the main building; a miniature's shallow focus on a wide exterior. |

## 3. Wear only where water, dirt and hands go

`lookkit.weather` and `lookkit.wear` add years outdoors and use. Decide first whether they belong at all. A new
building, a white model or a restored finish gets none; its showroom look is cured by roughness, joints and
contact, not dirt.

- **Where:** runs start where water leaves an edge (under a sill, a coping, a joint's end) and fade on the way
  down. A wall under a deep eave or a balcony stays dry and unstreaked. The middle of a white wall and glass stay
  clean. Level tops keep a little residue. Hand wear is at hand height on doors and rails. Outdoor water marks do
  not go on indoor handles.
- **How:** `weather` cannot see an eave. Give the faces under one their own material, or a lower `streak` and
  `soak`, in the scene script. A light gate tried on 2026-12-18 made every wall in the alley drier: in a narrow
  street it measured how closed in a wall is, not whether rain reaches it. It changed 13.5 % of the alley still's
  pixels by more than 8 of 255 and was taken out.
- **Stop:** when, at delivery size, the stains read before the material, take away the broad darkening and the long
  runs first. Keep the real joints and the contact shadows.
- Across views the stains stay on the surface. Shadows move with the light, reflections with the camera.

## 4. Change one thing, and know the noise

- Change one thing between two renders. Keep the camera, the size, the samples and the seed. If several things
  changed, do not credit the result to one of them.
- A path tracer's noise alone moves pixels. Render the "before" again with only Cycles' seed changed. A difference
  under that floor proves nothing:

      blender -b --factory-startup --python-expr "import bpy; bpy.app.handlers.render_init.append(lambda *a: setattr(bpy.context.scene.cycles, 'seed', 7))" -P <scene.py> -- <same options>
      python tools/tonecmp.py ab before.png after.png --noise seed7.png --region "the wall" 0 20 110 200 --region "the street" 200 250 240 100

- Put what the change was for in one region and what it must leave alone in others.
- On the alley still (640 x 360, 48 samples, CPU, 2026-12-18):
  - the same seed rendered twice was identical;
  - the seed alone moved luma by 2.1 on average;
  - the rejected weather gate moved the left wall by 7.3 (floor 1.9, real);
  - it left the street at 0.9, under its floor of 2.5.

## Sources

The order of judging (size first, then the cause, then the smallest fix, then stop) and the weathering and A/B
rules are adapted from arch-retouch-prompt (`references/realism.md`, `references/urban-realism.md`,
`references/render-evidence.md`, commit 5085dfb). That skill writes prompts for image models; here the same
judgements are turned into changes to the scene. The perception and weathering work it draws on:
- Krecklau et al., view-dependent facade detail (what is visible at a distance)
- Fleming, Dror & Adelson 2003, real-world illumination and perceived reflectance
- O'Shea et al. 1994, contrast as a depth cue
- work on cast shadows and perceived ground contact
- Dorsey et al. 1996, flow and changes in appearance
- Wong et al. 1997, geometry-dependent surface imperfections

The thresholds on this page are Blueprint's own measurements, not those papers'.
