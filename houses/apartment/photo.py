"""The flat as an interiors photographer would find it. `build.py` and `film.py` use it by default; `--plain` leaves it out.

tools/staging.py reads the rooms out of the plan and stages them: daylight through full-width sheers against warm lamps, a raised
ceiling with light in its edge, a stone wall behind the television, cloth with its weave, fittings, clothes, towels. This file adds
the one thing that is this flat's own and the cameras that were set by hand; every room also has an automatic one (room_*).

`--spec official` leaves out whatever is fixed to the building and not in the plan; `--spec cove=off,stone_wall=off` single items.
"""
import staging

_stage = None


def add(G):
    global _stage
    _stage = staging.add(G)
    if _stage.on["styling"]:
        G["STAGE"][0] = "decor"
        G["place"]("ceramic_vase_04", 10.3, 14.5, z=0.9, height=0.27)
    _stage.report(G["OUT"])


def check(G):
    """What is wrong with what was placed (empty is a pass)."""
    return _stage.check()


def shots(G):
    """Camera positions in plan metres: what a photographer would take from this plan."""
    shot = _stage.shot
    return {
        "photo_ldk": shot((10.30, 15.0), (7.95, 19.7), 18, 1.35, 1.25),
        "photo_living": shot((10.45, 17.1), (7.85, 19.1), 18.5, 1.25, 1.10),
        "photo_tv": shot((8.42, 17.22), (10.62, 18.75), 20, 1.25, 1.05),
        "photo_dining": shot((9.95, 19.35), (8.35, 15.2), 21, 1.30, 1.15),
        "photo_detail": shot((10.15, 17.15), (8.15, 18.7), 50, 0.95, 0.52, 2.8),
        "photo_bed": shot((16.75, 17.75), (14.6, 16.35), 21, 1.20, 0.95, ev=0.45),
        "photo_bed3": shot((11.45, 17.0), (13.45, 18.95), 19, 1.25, 1.0, ev=0.2),
        "photo_master": shot((18.1, 15.5), (20.3, 17.6), 19, 1.25, 1.0, ev=0.2),
    }
