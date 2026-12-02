"""Site trucks: rounded paths, the pose at any moment, and a booking list in which no two trucks may touch.

Plain Python (no Blender, no numpy). A route planner checks the paths with it and the scene builder drives the trucks with
it, both through this one module, so the two cannot disagree:

    from traffic import Path, Traffic, travel, QUEUE        (put tools/ on sys.path first)

    way = [Path(points) for points in routes]                # one for the way in, one for the way out (may be the same)
    tr = Traffic()
    pump = tr.book("pump", way, ((f0 + k, f1 + j) for k in range(60) for j in range(30)))   # first free (f_in, f_out), else None
    mixer = tr.book("mixer", way, options, back=QUEUE)       # a mixer queues QUEUE metres behind the pump's stand
    tr.linger(mixer, latest)                                 # let a booked truck stand longer while it touches nobody
    tr.check()                                               # every pair again on a finer step, the bodies themselves
    x, y, heading = mixer.pose(frame)                        # where to put the truck's mesh (its own +x is the nose)

A truck is booked for a whole trip: in along ways[0] from frame f_in, standing from `there` until f_out, then out in
reverse along ways[1]. Around every body 0.25 m (GAP) is added when booking, so two trucks are never closer than half a
metre, and a standing truck that is booked first blocks the way for the rest.

The numbers below are those of the finished project and are the defaults: change them for another site by assigning
(`traffic.SPEED = 6.0`) or with `set_bodies({...})`. BODY maps a kind to (rear, front, half width) in metres along the
truck's own x axis; a pump takes LEGS as its half width while it stands (outriggers).

Run it to test it:  python -I tools/traffic.py --selftest
"""
import math
import sys

# truck bodies along their own x axis: rear, front, half width (metres). A pump needs its outriggers' width while it stands.
BODY = {"dump": (-3.7, 3.7, 1.25), "mixer": (-4.3, 3.9, 1.25), "pump": (-5.6, 4.7, 1.3)}
LEGS = 2.6
QUEUE = 11.0  # a mixer stops this far behind the pump
SPEED = 8.0  # metres a frame


def set_bodies(bodies):
    """Replace or add truck kinds: {kind: (rear, front, half_width)} in metres."""
    for kind, (rear, front, half) in bodies.items():
        assert rear < 0 < front and half > 0, (kind, rear, front, half)
        BODY[kind] = (float(rear), float(front), float(half))


def rounded(way, step=0.5, reach=10):
    """Points every half metre along `way`, with the corners rounded; both ends stay where they are."""
    pts = []
    for (x0, y0), (x1, y1) in zip(way, way[1:]):
        n = max(1, int(math.hypot(x1 - x0, y1 - y0) / step))
        pts += [(x0 + (x1 - x0) * k / n, y0 + (y1 - y0) * k / n) for k in range(n)]
    pts.append(tuple(way[-1]))
    out = []
    for k in range(len(pts)):
        r = min(reach, k, len(pts) - 1 - k)
        w = pts[k - r:k + r + 1]
        out.append((sum(p[0] for p in w) / len(w), sum(p[1] for p in w) / len(w)))
    return out


class Path:
    def __init__(self, way):
        self.pts = rounded(way)
        self.run = [0.0]
        for a, b in zip(self.pts, self.pts[1:]):
            self.run.append(self.run[-1] + math.hypot(b[0] - a[0], b[1] - a[1]))
        self.length = self.run[-1]

    def at(self, s):
        """(x, y, heading) at distance s. The heading is that of the chord between the two axles."""
        x, y = self._point(s)
        (xa, ya), (xb, yb) = self._point(s - 2.5), self._point(s + 2.5)
        return x, y, math.atan2(yb - ya, xb - xa)

    def _point(self, s):
        s = min(max(s, 0.0), self.length)
        lo, hi = 0, len(self.run) - 1
        while hi - lo > 1:
            mid = (lo + hi) // 2
            lo, hi = (mid, hi) if self.run[mid] <= s else (lo, mid)
        f = (s - self.run[lo]) / max(1e-9, self.run[hi] - self.run[lo])
        a, b = self.pts[lo], self.pts[hi]
        return a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f


def corners(x, y, yaw, rear, front, half):
    c, s = math.cos(yaw), math.sin(yaw)
    return [(x + u * c - v * s, y + u * s + v * c) for u, v in ((rear, -half), (front, -half), (front, half), (rear, half))]


def touch(A, B):
    """Do two convex quadrilaterals overlap? (separating axis)"""
    for P in (A, B):
        for (x0, y0), (x1, y1) in zip(P, P[1:] + P[:1]):
            nx, ny = y1 - y0, x0 - x1
            a = [nx * x + ny * y for x, y in A]
            b = [nx * x + ny * y for x, y in B]
            if max(a) < min(b) or max(b) < min(a):
                return False
    return True


def travel(path, back=0.0):
    """Frames needed to drive to `back` metres before the end."""
    return max(8, math.ceil((path.length - back) / SPEED))


class Trip:
    """In along ways[0] from frame f_in, standing until f_out, then out in reverse along ways[1].

    Both ways end on the same stand with the same straight, so the truck does not jump between them."""

    def __init__(self, kind, ways, f_in, f_out, back=0.0):
        self.kind, self.ways, self.f_in, self.back = kind, ways, f_in, back
        self.there = f_in + travel(ways[0], back)
        self.f_out = max(f_out, self.there + 1)
        self.end = self.f_out + travel(ways[1], back)

    def pose(self, t):
        if t < self.f_out:
            return self.ways[0].at((self.ways[0].length - self.back) * min(1.0, (t - self.f_in) / (self.there - self.f_in)))
        return self.ways[1].at((self.ways[1].length - self.back) * (1 - (t - self.f_out) / (self.end - self.f_out)))

    def body(self, t, gap=0.0):
        rear, front, half = BODY[self.kind]
        if self.kind == "pump" and self.there <= t <= self.f_out:
            half = LEGS
        return corners(*self.pose(t), rear - gap, front + gap, half + gap)


class Traffic:
    GAP = 0.25  # metres added round every body, so two trucks are never closer than half a metre

    def __init__(self):
        self.trips = []

    def clash(self, a, b, step=0.1, gap=GAP):
        t, end = max(a.f_in, b.f_in), min(a.end, b.end)
        while t <= end:
            (xa, ya, _), (xb, yb, _) = a.pose(t), b.pose(t)
            if math.hypot(xa - xb, ya - yb) < 13.0 and touch(a.body(t, gap), b.body(t, gap)):
                return t
            t += step
        return None

    def book(self, kind, ways, options, back=0.0):
        """Take the first (f_in, f_out) of `options` that keeps clear of everything booked so far; None if there is none."""
        for f_in, f_out in options:
            trip = Trip(kind, ways, f_in, f_out, back)
            if all(self.clash(trip, other) is None for other in self.trips):
                self.trips.append(trip)
                return trip
        return None

    def linger(self, trip, latest):
        """Let a booked truck stand longer, as long as it is away by `latest` and still touches nobody."""
        others = [o for o in self.trips if o is not trip]
        while trip.end < latest:
            trip.f_out, trip.end = trip.f_out + 1, trip.end + 1
            if any(self.clash(trip, o) is not None for o in others):
                trip.f_out, trip.end = trip.f_out - 1, trip.end - 1
                return

    def check(self):
        """Every pair again: the bodies themselves, on a finer time step than the booking (which adds GAP round each)."""
        for k, a in enumerate(self.trips):
            for b in self.trips[k + 1:]:
                t = self.clash(a, b, 0.07, 0.0)
                assert t is None, f"{a.kind} and {b.kind} touch at frame {t}"


def selftest():
    p = Path([(0, 0), (40, 0), (40, 40)])
    assert p.pts[0] == (0, 0) and p.pts[-1] == (40, 40)
    assert abs(p.at(5)[2]) < 1e-6 and abs(p.at(p.length - 5)[2] - math.pi / 2) < 1e-6
    sq = corners(0, 0, 0, -1, 1, 1)
    assert touch(sq, corners(1.9, 0, 0.3, -1, 1, 1)) and not touch(sq, corners(2.6, 0, 0.3, -1, 1, 1))
    tr = Traffic()
    w = (p, p)
    a = tr.book("mixer", w, [(0, 30)])
    b = tr.book("mixer", w, ((f, f + 30) for f in range(200)))  # same way, so it must wait until the first one is out
    assert a and b and b.f_in > a.f_out
    assert tr.book("dump", w, [(5, 10)]) is None
    # a mixer may queue behind a pump that stands at the end of the same way
    tr = Traffic()
    assert tr.book("pump", w, [(0, 100)]) and tr.book("mixer", w, [(30, 60)], back=QUEUE)
    tr.check()
    # a truck that stands longer stays clear of the others
    tr = Traffic()
    first = tr.book("dump", w, [(0, 20)])
    second = tr.book("dump", w, ((f, f + 20) for f in range(300)))
    before = first.f_out
    tr.linger(first, 10 ** 6)
    assert first.f_out >= before and tr.clash(first, second) is None
    tr.check()
    # a kind that is not built in
    set_bodies({"crane": (-6.0, 6.0, 1.5)})
    assert Trip("crane", w, 0, 5).body(0)[0][0] != 0
    del BODY["crane"]
    print("traffic selftest ok")


if __name__ == "__main__":
    if sys.argv[1:] in (["--selftest"], ["selftest"], []):
        selftest()
    else:
        sys.exit(__doc__)
