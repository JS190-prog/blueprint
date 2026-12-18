# Transit kit

Things learnt building the transit kit (bus, EMU, street; 2026-12-06):
- Check a built thing against real photos, not memory, side by side on one sheet. The person caught yellow grab poles
  in a metro car (they are stainless), straps on one side only and pink/blue alternating seats (a bench is all
  teal-blue, pink is one pregnant-woman seat at its end); a city bus's poles are green-coated, not stainless.
- A sign or lamp is a box lit on its outer face only, with an opaque housing behind it: a single emissive plane also
  glows into the cabin. Wind every outward part (lamps, glass, plates) so its normal points out of the vehicle; the
  kerb side is where mirrored code gets this wrong.
- A red lamp brighter than about 1.2 emission turns pink under Khronos Neutral; separate tail, brake and indicators
  and leave brake and indicators off by default, so a daytime still does not look like a braking bus.
- Moving parts are driven from root custom properties with simple-expression drivers, so an appended kit still opens
  its doors and switches its lights with Python auto-exec off; keyframe the root property, not the part.
- Textures on moving parts read baked rest-position coordinates, never world or root object space (`lookkit.wear`
  is world space: not on a vehicle); otherwise the grime swims when a door slides.
- Find nodes by type, never by name: a Korean-locale Blender names a new World node "배경", and a script looking for
  "Background" rendered every check still with a black sky behind the windows.
- OCR (`kordoc --ocr`) a crop of the sign or panel, not the whole still: on a whole still window-frame corners read
  as digits.
- Self-checks run in the root's own space and restore the pose they found; a check that only passes at the origin,
  or only at a door's end positions, missed a door that hit the mirror from 3.75% open.
- Street furniture follows the 교통약자 이동편의시설 설치·관리 매뉴얼 and 교통약자법 시행규칙 별표1 (sources and
  pages in `kit/check/tactile_refs/`): handrails 0.85/0.65 m over every nosing, 32-38 mm, 0.3 m level ends; KS F
  4561 tactile blocks (36 dots, 6±1 mm) laid by `korean_street.tactile_field` 0.3 m before stairs and escalators.
  Lay only what the guideline requires (warning rows at stairs, escalators, crossings and the guiding line between
  them): a first pass that paved 20.2 m² looked wrong to the person and was cut to 9.0 m², and the yellow is a
  muted safety yellow, not saturated and not brownish. An escalator appended into a scene of another fps needs `retime(root, scene_fps)`.
