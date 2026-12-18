## A walking route guide

A film of the walk from a subway exit to a complex's gate is a 3D re-creation of the street; street view (Kakao,
Naver) is only looked at, to learn what stands at each checkpoint, and none of it goes into the film. Read
[references/route-guide.md](route-guide.md) before starting. `tools/route.py` (plain Python) turns
coordinates from the kakaomap MCP into `route.json`: the path from one cached OSRM foot request (or manual waypoints),
the street from one cached Overpass request, building footprints with floor counts from VWorld's GIS건물통합정보 when
a key file is given (`--vworld-env`; the key is never printed or cached), turns, crossings (underpasses marked), and
checkpoints with street-view links and fields the agent fills after looking. When one map of the way is all the film
needs, `tools/route_map.py` (Blender) renders that `route.json` as a single 3D map shot for an upright frame, without
text, with the pins' places per frame for the film's own labels (route-guide.md, "The route as one 3D map shot").
`tools/route_scene.py` (Blender) builds
the corridor with the street kit at the checkpoints and Korean street fronts on the walls facing the walk
(`tools/facade.py`), walks a camera at eye height along it (whole, or round the checkpoints with cuts), writes the
2D caption data, and `--check` measures that the walk clears everything and that no text is in the scene except shop
signs: real sign lettering re-created by hand from the latest (2025) road view in an open-licence font, from the job's
`signs.json`, tagged `shop_sign` (never road-view pixels; logos as plain shapes; the rule and its legal basis are in the
route guide). Both have a `--selftest`.
