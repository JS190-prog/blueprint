# Browser deliverable

When a browser result is requested, build it from the same approved dimensions, footprint and room names as the film or
stills. Export the relevant Blender objects as a glTF/GLB asset for the web scene, or use the same numeric plan data to
build lightweight geometry directly in Three.js. Preserve metre scale, room IDs and assembly stages across the handoff.
Bake visible modifiers and texture-dependent materials when needed. Check material appearance in the browser.

For a four-season comparison in a single image, split one continuous scene into spring, summer, autumn and winter
regions. Keep the same camera and geometry across each boundary, change the seasonal appearance within each region,
and label all four regions. Use the same composition in the browser and the exported still.

Deliver an entry HTML and its local assets together. If loading a GLB or ES modules requires HTTP, provide the preview
URL and a local launch command for the package. If the user requests a file that opens directly, bundle the scene and
code so the HTML works without a server. Verify the delivered entry point on desktop and mobile, including room or
chapter navigation, keyboard controls, reduced motion and any replay or seasonal control in the request.
