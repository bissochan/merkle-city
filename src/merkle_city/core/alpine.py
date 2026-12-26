"""What stands on a rocky city's mountain (docs/plan-format.md, "Sights of the mountain").

Bridges from its top to a pinnacle in the next block, cable cars, funiculars and lifts, a
sight of the city's own style, waterfalls, caves, rock arches, stairs, lookouts and tents.
Every one has a chance of its own and is left out where it does not fit, so no mountain has
them all and some have none.

They are the last things planned, on top of a finished city: a bridge or a cable must clear
every building as it stands. A lot they need loses its building.
"""

from typing import Any

from merkle_city.core.clearance import heading_of, unit_micro
from merkle_city.core.elevation import height_on
from merkle_city.core.greenery import TREE_VARIANTS, tree
from merkle_city.core.lots import from_frame, inscribed_rect, to_frame
from merkle_city.core.massif import (
    ESPLANADE_MM,
    LEDGE_MM,
    ROAD_IN_MM,
    TURN_MM,
    ledge_height,
    summit,
)
from merkle_city.core.poly import (
    area2,
    bbox,
    contains_point,
    length,
    point_near_polygon,
    rect_polygon,
    segment_point_at_most,
)
from merkle_city.core.rng import Stream

Point = tuple[int, int]

SIGHTS = {
    "contemporary": (("skywalk",), ("observatory",)),
    "metropolis": ((), ("grand_hotel",)),
    "cyberpunk": (("neon_sign",), ("relay",)),
    "futuristic": ((), ("halo",)),
    "solarpunk": ((), ("terraces",)),
    "rome": ((), ("temple",)),
    "medieval": ((), ("castle", "monastery")),
    "countryside": ((), ("refuge",)),
    "ruins": ((), ("colossus",)),
    "asian": (("cliff_temple",), ("monastery",)),
}
"""A style's sights: those that hang on the rim of the cliff, and those with a lot on the
top."""
BRIDGES = {"contemporary": "suspension", "metropolis": "arch", "cyberpunk": "truss",
           "futuristic": "tube", "solarpunk": "garden", "rome": "viaduct", "medieval": "stone",
           "countryside": "rope", "ruins": "broken", "asian": "red"}  # fmt: skip
PIERED = ("viaduct", "stone", "broken")
"""Bridges that need piers down to the ground."""
ASCENTS = {"contemporary": ("cableway", "funicular"), "metropolis": ("cableway", "funicular"),
           "cyberpunk": ("cableway", "lift"), "futuristic": ("cableway", "lift"),
           "solarpunk": ("cableway", "lift"), "medieval": ("hoist",), "countryside": ("hoist",),
           "asian": ("hoist",), "rome": (), "ruins": ()}  # fmt: skip
MODERN = ("contemporary", "metropolis", "cyberpunk", "futuristic", "solarpunk")

CHANCES = {"sight": 75, "bridge": 90, "ascent": 80, "fall": 50, "arch": 25, "cave": 45,
           "mine": 75, "stairs": 55, "lookout": 60, "ferrata": 35, "camp": 45}  # fmt: skip
"""Percent, before anything is left out for want of room."""
RICH_FALL = 80
"""A solarpunk mountain's chance of a waterfall."""
MINES = ("contemporary", "medieval", "countryside", "ruins", "rome")
CAMPS = ("contemporary", "medieval", "countryside", "solarpunk", "rome", "asian")

ROOF_MM = 4_000
"""What may stand on a building's highest volume."""
GIVEN = ("build", "garden", "field", "parking", "plaza")
"""Uses of the lots that may be given to a pinnacle or a station."""
BRIDGE_MM = (12_000, 75_000)
BRIDGE_WIDTH_MM = 3_000
BRIDGE_SIDE_MM = 4_500
BRIDGE_UNDER_MM = 4_000
STACK_MM = (4_000, 9_500)
"""Radius of the pinnacle at a bridge's far end."""
STACK_PERMILLE = 85
"""And at least this share of its height."""
FUNICULAR_GRADE = (300, 1_300)
FUNICULAR_WIDTH_MM = 3_000
FUNICULAR_SIDE_MM = 3_800
PLATFORM_MM = 2_600
STREET_ROOM_MM = 7_000
CABLE_MM = (38_000, 170_000)
CABLE_TOP_MM = 7_000
CABLE_FOOT_MM = 8_000
CABLE_UNDER_MM = 6_000
"""Room for a cabin under its cable."""
CABLE_SIDE_MM = 4_000
SAG_PERMILLE = 45
PIER_STEP_MM = 9_000
LIFT_OUT_MM = 3_000
WALL_STEP_MM = 3_000
RAIL_GAP_MM = 1_200
STAIR_GRADE = 750
STAIR_WIDTH_MM = 1_300
STAIR_IN_MM = 1_250
"""The stair's middle from the cliff it climbs."""
SNOW_PERMILLE = 350
SIGHT_MM = 6_500
"""The least side of a sight's lot."""
SIGHT_MOST_MM = (34_000, 28_000)
SIGHT_MARGIN_MM = 900
VIEW_MM = 26_000
"""How far before a cave the needles that would hide it go."""


class _Hill:
    """The finished mountain, as the things on it need to know it."""

    def __init__(self, m: dict[str, Any], massif: dict[str, Any], entries: list[dict],
                 grid: dict[str, Any] | None, camera: Point) -> None:  # fmt: skip
        self.m, self.grid, self.camera = m, grid, camera
        self.height, _, self.heading, self.origin, self.front, self.legs, self.left, self.right = (
            massif["face"])  # fmt: skip
        self.rim = self.front + self.legs * LEDGE_MM
        """The esplanade's edge over the cliff, as a y of the frame."""
        self.flip = massif["flip"]
        self.top = m["base"] + m["height"]
        self.entries = [e for e in entries if e["kind"] == "massif"]
        lots = [lot for e in self.entries for lot in e["lots"]]
        self.flanks = [_poly(lot["polygon"]) for lot in lots if lot["use"] == "flank"]
        self.whole = [_poly(p) for e in self.entries for p in e["polygons"]]
        self.bodies = [tuple(p) for p in massif["polygons"].values()]
        self.over = [(z0, z1, _poly(p)) for z0, z1, p in m["over"]]
        self.summit = [lot for e in self.entries for lot in summit(e["lots"])]
        self.tops = [_poly(lot["polygon"]) for lot in self.summit]
        self.road = [tuple(p[:2]) for p in m["road"]]

    def place(self, x: int, y: int) -> Point:
        return from_frame(self.origin, self.heading, (x, y))

    def frame(self, p: Point) -> Point:
        return to_frame(self.origin, self.heading, p)

    def rock(self, p: Point) -> int:
        """The height of the rock over the mountain's base, 0 off it."""
        if any(contains_point(t, p) for t in self.tops):
            return self.height
        z = ledge_height(self.m, *p)
        if z is not None:
            return z
        return next((min(z0, z1) for z0, z1, q in self.over if contains_point(q, p)), 0)

    def on_flank(self, p: Point, r: int) -> bool:
        """Is the ground round a point free, off the body and on the mountain's own block?"""
        return all(any(contains_point(f, q) for f in self.flanks) for q in _circle(p, r))

    def ground(self, p: Point) -> int:
        return height_on(self.grid, *p) if self.grid else 0

    def off_approach(self, p: Point, r: int) -> bool:
        way = self.m["approach"]
        return not way or not segment_point_at_most(tuple(way), self.road[0], p, r)


def _poly(points) -> tuple[Point, ...]:
    return tuple(tuple(p) for p in points)


def _circle(p: Point, r: int, steps: int = 8) -> list[Point]:
    return [p] + [(p[0] + r * c // 1_000_000, p[1] + r * s // 1_000_000)
                  for c, s in (unit_micro(360 * k // steps) for k in range(steps))]  # fmt: skip


def _along(a, b, s: int, total: int) -> tuple[int, ...]:
    return tuple(u + (v - u) * s // total for u, v in zip(a, b, strict=True))


def _cos(d: Point, e: Point) -> int:
    """The cosine (thousandths) between two directions."""
    size = length((0, 0), d) * length((0, 0), e)
    return (d[0] * e[0] + d[1] * e[1]) * 1_000 // max(size, 1)


def building_shapes(entries: list[dict], landmarks: list[dict]) -> list[tuple]:
    """`(lot, polygon, box, top)` of every volume a bridge or a cable must clear."""
    found = []
    for lot in (lot for e in entries for lot in e["lots"] if lot["use"] == "build"):
        b = lot["building"]
        frame = (tuple(b["frame"]["origin"]), b["frame"]["heading"])
        for tier in b["tiers"]:
            shape = (
                _poly(tier["polygon"])
                if "polygon" in tier
                else tuple(from_frame(*frame, p) for p in rect_polygon(tuple(tier["rect"])))
            )
            found.append((lot["id"], shape, bbox(shape), lot["base"] + tier["z"][1] + ROOF_MM))
    for lm in landmarks:
        shape = rect_polygon(tuple(lm["rect"]))
        found.append((lm["id"], shape, bbox(shape), lm["base"] + lm["height"]))
    return found


def clear_line(shapes: list[tuple], line, side: int, under: int, spare=()) -> bool:
    """Do all the shapes but the `spare` lots' stay `side` beside or `under` below a line
    `[(x, y, z)]`?"""
    for x, y, z in line:
        for name, polygon, r, top in shapes:
            if (top > z - under and name not in spare
                    and r[0] - side <= x <= r[2] + side and r[1] - side <= y <= r[3] + side
                    and point_near_polygon(polygon, (x, y), side)):  # fmt: skip
                return False
    return True


def cable_line(a, b, step: int = 2_500) -> list[tuple[int, int, int]]:
    """Points along a cable that hangs between two ends."""
    total = length(tuple(a[:2]), tuple(b[:2]))
    n = max(2, total // step)
    sag = total * SAG_PERMILLE // 1_000
    return [(*_along(a, b, k, n)[:2], _along(a, b, k, n)[2] - 4 * sag * k * (n - k) // (n * n))
            for k in range(n + 1)]  # fmt: skip


def straight_line(a, b, step: int = 2_000) -> list[tuple[int, int, int]]:
    n = max(2, length(tuple(a[:2]), tuple(b[:2])) // step)
    return [_along(a, b, k, n) for k in range(n + 1)]


def street_room(line, streets: list[tuple], ground, room: int = STREET_ROOM_MM) -> bool:
    """Does traffic pass below the line wherever it crosses a street?"""
    return all(z >= ground((x, y)) + room or not any(
        r[0] <= x <= r[2] and r[1] <= y <= r[3] and contains_point(q, (x, y)) for q, r in streets)
        for x, y, z in line)  # fmt: skip


def _middle(polygon, most: int) -> tuple[Point, int]:
    """The centre and radius of a wide circle inside a polygon, `most` at the widest."""
    x0, y0, x1, y1 = bbox(polygon)
    best = ((x0, y0), 0)
    for i in range(1, 8):
        for j in range(1, 8):
            p = (x0 + (x1 - x0) * i // 8, y0 + (y1 - y0) * j // 8)
            r = best[1]
            while r < most and all(contains_point(polygon, q) for q in _circle(p, r + 500, 12)):
                r += 500
            if r > best[1]:
                best = (p, r)
    return best


def _targets(entries: list[dict], taken: set[str]) -> list[tuple]:
    """Lots of town blocks that may be given away: `(lot, centre, radius)`."""
    found = []
    for e in entries:
        lots = [lot for lot in e["lots"] if lot["use"] in GIVEN and "pools" not in lot]
        if e["kind"] != "buildings" or len(e["lots"]) < 2:
            continue
        for lot in lots:
            if lot["id"] in taken:
                continue
            c, radius = _middle(_poly(lot["polygon"]), STACK_MM[1])
            if radius >= STACK_MM[0]:
                found.append((lot, c, radius))
    return found


def _give(lot: dict[str, Any], use: str, what: dict[str, Any]) -> None:
    """Hand a lot over to one of the mountain's sights."""
    for key in [k for k in lot if k not in ("id", "polygon", "base")]:
        lot.pop(key)
    lot["use"] = use
    lot[use] = what


def _ends(hill: _Hill) -> list[tuple[Point, Point]]:
    """The two ends of the esplanade over a sheer drop: `(point, way out)`."""
    y = hill.rim + ESPLANADE_MM // 2
    solid = hill.bodies + [p for z0, z1, p in hill.over if z0 == z1 == hill.height]
    c, s = unit_micro(hill.heading)

    def on_top(x: int, v: int) -> bool:
        return any(contains_point(p, hill.place(x, v)) for p in solid)

    found = []
    for side, x in ((-1, (hill.left + hill.right) // 2), (1, (hill.left + hill.right) // 2)):
        while on_top(x + side * 250, y - 1_600) and on_top(x + side * 250, y + 1_600):
            x += side * 250
        if on_top(x, y) and not on_top(x + side * 3_000, y):
            found.append((hill.place(x, y), (side * c, side * s)))
    return found


def _bridge(hill: _Hill, ends: list, targets: list, shapes: list, kind: str,
            streets: list) -> tuple | None:  # fmt: skip
    """The best bridge from an end of the esplanade to a pinnacle at the same height."""
    options = []
    peaks = [(x, y, r) for x, y, r, _ in hill.m["peaks"]]
    for p, out in ends:
        for lot, c, radius in targets:
            d = (c[0] - p[0], c[1] - p[1])
            size = length(p, c)
            tall = hill.top - lot["base"]
            if (not BRIDGE_MM[0] <= size - radius <= BRIDGE_MM[1] or _cos(d, out) < 550
                    or radius < tall * STACK_PERMILLE // 1_000):  # fmt: skip
                continue
            options.append((size + abs(_cos(d, hill.camera)) * 20, lot["id"], p, c, radius, lot))
    for *_, p, c, radius, lot in sorted(options, key=lambda o: o[:2]):
        size = length(p, c)
        a, b = (*p, hill.top), (*_along(p, c, size - radius * 6 // 10, size), hill.top)
        line = straight_line(a, b)
        if not clear_line(shapes, line, BRIDGE_SIDE_MM, BRIDGE_UNDER_MM, (lot["id"],)):
            continue
        if any(segment_point_at_most(p, b[:2], (x, y), r + 1_500) for x, y, r in peaks):
            continue
        piers = _piers(hill, line, shapes, streets, lot["id"]) if kind in PIERED else []
        return {"kind": kind, "from": list(a), "to": list(b), "width": BRIDGE_WIDTH_MM,
                "piers": piers}, lot, c, radius  # fmt: skip
    return None


def _piers(hill: _Hill, line, shapes: list, streets: list, spare: str) -> list[list[int]]:
    """Feet `[x, y, z]` along a line, on open ground beside the streets."""
    found, last = [], None
    for x, y, z in line[1:-1]:
        near = last is not None and length(last, (x, y)) < PIER_STEP_MM
        end = min(length((x, y), tuple(line[k][:2])) for k in (0, -1)) < 4_000
        if near or end or hill.rock((x, y)):
            continue
        ring = _circle((x, y), 1_500)
        if any(r[0] - 1_500 <= x <= r[2] + 1_500 and r[1] - 1_500 <= y <= r[3] + 1_500
               and any(contains_point(q, p) for p in ring) for q, r in streets):  # fmt: skip
            continue
        if any(name != spare and point_near_polygon(q, (x, y), 1_800)
               for name, q, _, _ in shapes) or z < hill.ground((x, y)) + 1_500:  # fmt: skip
            continue
        found.append([x, y, hill.ground((x, y))])
        last = (x, y)
    return found


def _funicular(hill: _Hill, ends: list, targets: list, shapes: list,
               streets: list) -> tuple | None:  # fmt: skip
    options = []
    for p, out in ends:
        for lot, c, radius in targets:
            size, foot = length(p, c), lot["base"] + PLATFORM_MM
            grade = (hill.top - foot) * 1_000 // max(size, 1)
            if (_cos((c[0] - p[0], c[1] - p[1]), out) >= 600
                    and FUNICULAR_GRADE[0] <= grade <= FUNICULAR_GRADE[1]):  # fmt: skip
                # Rather down the side the picture shows.
                hidden = _cos((c[0] - p[0], c[1] - p[1]), hill.camera)
                options.append((size - hidden * 40, lot["id"], p, (*c, foot), lot, radius))
    for _, _, p, b, lot, radius in sorted(options, key=lambda o: o[:2]):
        a = (*p, hill.top)
        line = straight_line(a, b, 1_500)
        if (clear_line(shapes, line, FUNICULAR_SIDE_MM, 6_000, (lot["id"],))
                and street_room(line, streets, hill.ground)):  # fmt: skip
            return {"kind": "funicular", "from": list(a), "to": list(b),
                    "width": FUNICULAR_WIDTH_MM,
                    "piers": _piers(hill, line, shapes, streets, lot["id"]),
                    }, lot, radius  # fmt: skip
    return None


class _Rim:
    """The esplanade's edge, handed out in stretches (as x of the frame)."""

    def __init__(self, hill: _Hill) -> None:
        self.hill, self.taken = hill, []
        end, _ = hill.frame(hill.road[-1])
        self.taken.append((end - 3_000, end + 3_000))

    def spots(self, width: int, reach: int, drop: int, s: Stream) -> list[int]:
        """Free middles for something `width` wide that hangs `reach` out over ledges at
        least `drop` below, in the stream's order."""
        hill, half, found = self.hill, width // 2, []
        for x in range(hill.left + half, hill.right - half + 1, 1_500):
            if any(a < x + half and x - half < b for a, b in self.taken):
                continue
            xs = (x - half, x, x + half)
            if any(hill.rock(hill.place(u, hill.rim + 600)) != hill.height for u in xs):
                continue
            if drop and any(hill.rock(hill.place(u, hill.rim - v)) > hill.height - drop
                            for u in xs for v in range(600, reach + 1, 1_200)):  # fmt: skip
                continue
            found.append(x)
        return s.shuffled(found)

    def take(self, x: int, width: int) -> None:
        self.taken.append((x - width // 2 - 500, x + width // 2 + 500))


def _cableway(hill: _Hill, rim: _Rim, targets: list, shapes: list, streets: list,
              s: Stream) -> tuple | None:  # fmt: skip
    """A cable from the rim down to a station before the mountain, clear of roofs and roads."""
    c, n = unit_micro(hill.heading)
    options = []
    for lot, p, radius in targets:
        d = (p[0] - hill.place(0, hill.rim)[0], p[1] - hill.place(0, hill.rim)[1])
        if (d[0] * n - d[1] * c) > 0:
            options.append((lot, p, radius))
    spots = rim.spots(5_000, 0, 0, s.fork("spots"))
    tries = []
    for k, x in enumerate(spots[:8]):
        a = (*hill.place(x, hill.rim + 400), hill.top + CABLE_TOP_MM)
        for lot, p, radius in options:
            size = length(a[:2], p)
            if CABLE_MM[0] <= size <= CABLE_MM[1] and _cos(
                    (p[0] - a[0], p[1] - a[1]), (n, -c)) >= 600:  # fmt: skip
                # Rather a long ride than a short one.
                tries.append((abs(size - 95_000), k, lot["id"], a, p, lot, radius, x))
    for *_, a, p, lot, radius, x in sorted(tries, key=lambda t: t[:3])[:60]:
        b = (*p, lot["base"] + CABLE_FOOT_MM)
        line = cable_line(a, b)
        if any(z - CABLE_UNDER_MM < hill.m["base"] + hill.rock((u, v)) for u, v, z in line[1:]):
            continue
        if (clear_line(shapes, line, CABLE_SIDE_MM, CABLE_UNDER_MM, (lot["id"],))
                and street_room(line, streets, hill.ground, 11_000)):  # fmt: skip
            rim.take(x, 5_000)
            return {"kind": "cableway", "from": list(a), "to": list(b), "width": 3_200,
                    "piers": []}, lot, radius  # fmt: skip
    return None


def _walls(hill: _Hill, keep: list[Point]) -> list[tuple]:
    """Places along the mountain's outer walls that the picture shows, over its own flank and
    away from `keep`: `(rim, facing, p, heading outwards)`, the highest first."""
    found = []
    for body in hill.bodies:
        ring = body if area2(body) > 0 else body[::-1]
        for a, b in zip(ring, [*ring[1:], ring[0]], strict=True):
            size = length(a, b)
            if size < 4_000:
                continue
            out = heading_of(b[1] - a[1], a[0] - b[0])
            c, s = unit_micro(out)
            facing = _cos((c, s), hill.camera)
            if facing < 250:
                continue
            count = max(1, (size - 3_000) // WALL_STEP_MM)
            for k in range(count):
                p = _along(a, b, 2 * k + 1, 2 * count)
                q = (p[0] + 1_500 * c // 1_000_000, p[1] + 1_500 * s // 1_000_000)
                if not hill.on_flank(q, 900) or any(length(p, t) < 8_000 for t in keep):
                    continue
                inner = (p[0] - 700 * c // 1_000_000, p[1] - 700 * s // 1_000_000)
                found.append((hill.rock(inner), facing, p, out))
    return sorted(found, reverse=True)


def _before(p: Point, out: int, d: int) -> Point:
    c, s = unit_micro(out)
    return p[0] + d * c // 1_000_000, p[1] + d * s // 1_000_000


def _fall(hill: _Hill, spots: list, shapes: list) -> dict[str, Any] | None:
    for z, _, p, out in spots:
        if z * 100 < hill.height * 55 or z < 14_000:
            break
        inner = _before(p, out, -1_600)
        if any(point_near_polygon(q, inner, 1_800) and top > hill.top
               for _, q, _, top in shapes):  # fmt: skip
            continue
        for r in (4_200, 3_600, 3_000, 2_400):
            pool = _before(p, out, r + 900)
            if hill.on_flank(pool, r - 200) and hill.off_approach(pool, r + 3_500):
                return {"at": [*p, hill.m["base"] + z], "heading": out,
                        "width": 2_600 + hill.height // 25, "pool": [*pool, r]}  # fmt: skip
    return None


def _view(hill: _Hill, p: Point) -> Point:
    """A point some way from p towards the camera."""
    x, y = hill.camera
    size = max(length((0, 0), (x, y)), 1)
    return p[0] + VIEW_MM * x // size, p[1] + VIEW_MM * y // size


def _mouth(hill: _Hill, spots: list, kind: str, stacks: list) -> dict[str, Any] | None:
    """The mouth of a cave or of a mine at the foot of a wall, with no pinnacle before it."""
    # Those that look at the camera most squarely first.
    for z, _, p, out in sorted(spots, key=lambda w: (-(w[1] // 150), w[2])):
        before = _before(p, out, 3_400)
        if any(segment_point_at_most(p, _view(hill, p), tuple(t["at"][:2]), t["radius"] + 2_500)
               for t in stacks):  # fmt: skip
            continue
        if z >= 9_000 and hill.on_flank(before, 2_800) and hill.off_approach(before, 6_500):
            return {"kind": kind, "at": list(p), "heading": out, "clear": [*before, 6_500]}
    return None


def _arch(hill: _Hill, clear: list, s: Stream) -> list[int] | None:
    """A natural arch on a flank: `[x, y, heading, half its span, height]`."""
    if not hill.flanks:
        return None
    best = None
    for k in range(90):
        t = s.fork(f"try{k}")
        polygon = hill.flanks[t.fork("where").below(len(hill.flanks))]
        r = bbox(polygon)
        p = (t.fork("x").between(r[0], r[2]), t.fork("y").between(r[1], r[3]))
        half, heading = t.fork("half").between(3_200, 6_000), t.fork("turn").below(180)
        c, n = unit_micro(heading)
        feet = [(p[0] + side * half * c // 1_000_000, p[1] + side * half * n // 1_000_000)
                for side in (-1, 1)]  # fmt: skip
        if (all(hill.on_flank(q, 1_500) and hill.off_approach(q, 5_500) for q in feet)
                and all(length(p, q[:2]) > half + q[2] + 1_000 for q in clear)):  # fmt: skip
            # The widest that faces the camera.
            facing = abs(_cos((-n, c), hill.camera))
            score = (half * (500 + facing) // 1_000, -k)
            if best is None or score > best[0]:
                high = half * t.fork("high").between(210, 280) // 100
                best = (score, [*p, heading, half, high])
    return best[1] if best else None


def _stairs(hill: _Hill, s: Stream, count: int) -> list[list]:
    """Flights `[a, b]` that cut a bend of the road short, from a ledge to the next along the
    cliff between them; the houses there make way."""
    ua, ub = hill.left + TURN_MM, hill.right - TURN_MM
    run, rise, m = ub - ua, hill.height // hill.legs, hill.m
    found = []
    for k in s.shuffled(range(hill.legs)):
        if len(found) == count:
            break
        # Shares of the ramp: up from t0 until the flight meets the ledge above.
        last = k == hill.legs - 1
        t0 = 120 if last else 200
        steep = STAIR_GRADE * run // rise
        t1 = ((1_000 + steep * t0 // 1_000) if last else
              (2_000 + steep * t0 // 1_000)) * 1_000 // (1_000 + steep)  # fmt: skip
        if t1 > 900:
            continue
        climbs = (k % 2 == 0) != hill.flip
        y = hill.front + (k + 1) * LEDGE_MM - STAIR_IN_MM
        x0, x1 = (ua + run * t // 1_000 if climbs else ub - run * t // 1_000 for t in (t0, t1))
        z0, z1 = k * rise + rise * t0 // 1_000, k * rise + rise * (1_000 if last else
                                                                   2_000 - t1) // 1_000  # fmt: skip
        a, b = hill.place(x0, y), hill.place(x1, y)
        if any(ledge_height(m, *_along(a, b, n, 4)) is None for n in range(5)):
            continue
        low, high = min(x0, x1) - 1_000, max(x0, x1) + 1_000

        def beside(house, low=low, high=high, y=y) -> bool:
            x, v = hill.frame(tuple(house[:2]))
            half = house[3] // 2
            return abs(v - y) < 3_000 and low < x + half and x - half < high

        left = [h for h in m["houses"] if not beside(h)]
        if len(left) < 2:
            continue
        m["houses"] = left
        found.append([[*a, m["base"] + z0], [*b, m["base"] + z1]])
    return found


def _open(polygon, p: Point, r: int) -> bool:
    return all(contains_point(polygon, q) for q in _circle(p, r))


def _pines(hill: _Hill, avoid: list, pines: list[int], s: Stream) -> list[list[int]]:
    """Conifers on the ledges beyond the road's bends."""
    found: list[list[int]] = []
    for k, (z0, z1, polygon) in enumerate(hill.m["ledges"]):
        if z0 != z1 or not z0 or z0 == hill.height:
            continue
        polygon, r = _poly(polygon), bbox(polygon)
        for n in range(5):
            t = s.fork(f"{k}/{n}")
            p = (t.fork("x").between(r[0], r[2]), t.fork("y").between(r[1], r[3]))
            if not _open(polygon, p, 1_100) or any(
                    segment_point_at_most(a, b, p, 4_000)
                    for a, b in zip(hill.road, hill.road[1:], strict=False)):  # fmt: skip
                continue
            if any(length(p, q[:2]) < q[2] + 1_500 for q in avoid) or any(
                    length(p, q[:2]) < 2_400 for q in found):  # fmt: skip
                continue
            found.append(tree(t, *p, pines[t.fork("kind").below(len(pines))]))
    return found


def plan_alpine(m: dict[str, Any], massif: dict[str, Any], entries: list[dict], style: str,
                season: str, streets: list[dict], intersections: list[dict],
                landmarks: list[dict], grid: dict[str, Any] | None, camera: Point,
                busy: set[str], variants: list[dict], terrain_seed: bytes
                ) -> tuple[dict[str, Any], list, list]:  # fmt: skip
    """The mountain's `features`, more trees for it, and circles `[x, y, r]` where nothing
    planted before may stay. It takes lots, the `busy` ones apart, and moves away the needles
    and the houses in the way."""
    s = Stream(terrain_seed, "massif").fork("alpine")
    hill = _Hill(m, massif, entries, grid, camera)
    drawn = {k: s.fork(f"{k}?").chance(RICH_FALL if k == "fall" and style == "solarpunk" else v,
                                       100) for k, v in CHANCES.items()}  # fmt: skip
    roads = [(q, bbox(q)) for q in (_poly(x["polygon"]) for x in streets + intersections)]
    f: dict[str, Any] = {"rim": None, "bridge": None, "ascent": None, "fall": None, "arch": None,
                         "mouths": [], "ferrata": None, "stairs": [], "railings": [],
                         "telescopes": [], "tents": [], "clear": [],
                         "snow": None}  # fmt: skip
    rim = _Rim(hill)

    # The style's own sight, on the rim or on the lot of the top nearest to the camera.
    if drawn["sight"]:
        t = s.fork("sight")
        hanging, standing = SIGHTS[style]
        if hanging and t.fork("rim").chance(3, 4):
            kind = hanging[t.fork("kind").below(len(hanging))]
            width, reach, drop = {"skywalk": (15_000, 9_600, 5_500), "neon_sign": (17_000, 0, 0),
                                  "cliff_temple": (17_000, 5_000, 6_500)}[kind]  # fmt: skip
            spots = rim.spots(width, reach, drop, t.fork("spots"))
            if spots:
                rim.take(spots[0], width)
                f["rim"] = {"kind": kind, "at": [*hill.place(spots[0], hill.rim), hill.top],
                            "heading": hill.heading, "width": width, "reach": reach}  # fmt: skip
                if drop:
                    # Nothing leans out of the cliff right below.
                    keep = [h for h in m["houses"] if not (
                        abs(hill.frame(tuple(h[:2]))[0] - spots[0]) < (width + h[3]) // 2
                        and abs(hill.frame(tuple(h[:2]))[1] - hill.rim) < 1_000)]  # fmt: skip
                    m["houses"] = keep or m["houses"]
        plots = [(lot, *_plot(hill, lot)) for lot in hill.summit
                 if lot["use"] in ("build", *GIVEN) and "pools" not in lot]  # fmt: skip
        plots = [p for p in plots if min(_size(p[2])) >= SIGHT_MM]
        if not f["rim"] and plots:
            lot, frame, rect = min(plots, key=lambda p: (
                hill.frame(_middle(_poly(p[0]["polygon"]), 1_000)[0])[1] // 8_000,
                -min(_size(p[2])), p[0]["id"]))  # fmt: skip
            _give(
                lot,
                "sight",
                {
                    "kind": standing[t.fork("lot").below(len(standing))],
                    "frame": frame,
                    "rect": rect,
                    "height": min(max(min(_size(rect)) * 3 // 2, 13_000), 34_000),
                },
            )

    shapes = building_shapes(entries, landmarks)
    shapes += [
        (lot["id"], q, bbox(q), lot["base"] + lot["sight"]["height"])
        for lot in hill.summit
        if lot["use"] == "sight"
        for q in (_poly(lot["polygon"]),)
    ]
    ends = s.fork("ends").shuffled(_ends(hill))
    used: list[Point] = []

    if drawn["bridge"]:
        found = _bridge(hill, ends, _targets(entries, busy), shapes, BRIDGES[style], roads)
        if found:
            f["bridge"], lot, c, radius = found
            _give(lot, "stack", {"at": list(c), "radius": radius,
                                 "height": hill.top - lot["base"]})  # fmt: skip
            shapes = [q for q in shapes if q[0] != lot["id"]]
            shapes.append((lot["id"], _poly(lot["polygon"]), bbox(lot["polygon"]),
                           hill.top + 8_000))  # fmt: skip
            used.append(tuple(f["bridge"]["from"][:2]))

    if drawn["ascent"] and ASCENTS[style]:
        free = [e for e in ends if e[0] not in used]
        for kind in s.fork("ascent").shuffled(ASCENTS[style]):
            t, found = s.fork(kind), None
            if kind == "cableway":
                found = _cableway(hill, rim, _targets(entries, busy), shapes, roads, t)
            elif kind == "funicular":
                found = _funicular(hill, free, _targets(entries, busy), shapes, roads)
            elif kind == "lift":
                # Up a wall the picture shows.
                shown = [e for e in free if _cos(e[1], hill.camera) > 0]
                for p, out in shown:
                    foot = _along(p, (p[0] + out[0], p[1] + out[1]), LIFT_OUT_MM, 1_000_000)
                    if hill.on_flank(foot, 2_000) and hill.off_approach(foot, 6_000):
                        f["ascent"] = {"kind": kind, "from": [*p, hill.top],
                                       "to": [*foot, hill.ground(foot)], "width": 3_600,
                                       "piers": []}  # fmt: skip
                        f["clear"].append([*foot, 3_600])
                        used.append(p)
                        break
            else:
                spots = rim.spots(6_000, 4_000, 6_500, t)
                if spots:
                    rim.take(spots[0], 6_000)
                    p = hill.place(spots[0], hill.rim)
                    foot = hill.place(spots[0], hill.rim - 2_600)
                    f["ascent"] = {"kind": kind, "from": [*p, hill.top],
                                   "to": [*foot, m["base"] + hill.rock(foot)], "width": 6_000,
                                   "piers": []}  # fmt: skip
            if found:
                f["ascent"], lot, radius = found
                _give(lot, "station", {"kind": kind, "at": f["ascent"]["to"][:2],
                                       "radius": radius})  # fmt: skip
                shapes = [q for q in shapes if q[0] != lot["id"]]
                used.append(tuple(f["ascent"]["from"][:2]))
            if f["ascent"]:
                break

    # At the foot of the walls the picture shows.
    keep = list(used)
    if drawn["fall"]:
        f["fall"] = _fall(hill, _walls(hill, keep), shapes)
        if f["fall"]:
            keep.append(tuple(f["fall"]["at"][:2]))
            f["clear"].append(f["fall"]["pool"][:2] + [f["fall"]["pool"][2] + 500])
    for kind in s.fork("mouths").shuffled(("cave", "mine")):
        if drawn[kind] and (kind == "cave" or style in MINES):
            spots = _walls(hill, keep)
            stacks = [lot["stack"] for e in entries for lot in e["lots"] if lot["use"] == "stack"]
            found = _mouth(hill, spots, kind, stacks)
            if found:
                keep.append(tuple(found["at"]))
                f["mouths"].append(found)
                f["clear"].append(found["clear"])
    if drawn["ferrata"] and style in MODERN + ("countryside",):
        spots = [w for w in _walls(hill, keep) if w[0] * 2 >= hill.height]
        if spots:
            z, _, p, out = spots[s.fork("ferrata").below(min(len(spots), 6))]
            f["ferrata"] = {"at": [*p, m["base"] + z], "heading": out}
    if drawn["arch"]:
        f["arch"] = _arch(hill, f["clear"], s.fork("arch"))
        if f["arch"]:
            x, y, heading, half, _ = f["arch"]
            c, n = unit_micro(heading)
            f["clear"] += [[x + side * half * c // 1_000_000, y + side * half * n // 1_000_000,
                            1_700] for side in (-1, 0, 1)]  # fmt: skip

    # On the ledges and along the rim.
    if drawn["stairs"]:
        t = s.fork("stairs")
        f["stairs"] = _stairs(hill, t, 1 + t.fork("count").below(2))
    if drawn["lookout"]:
        gaps, x = [], hill.left + 1_500
        for a, b in sorted(rim.taken):
            gaps.append((x, a - RAIL_GAP_MM // 2))
            x = max(x, b + RAIL_GAP_MM // 2)
        gaps.append((x, hill.right - 1_500))
        for a, b in gaps:
            while a + 3_000 <= b and hill.rock(hill.place(a, hill.rim + 350)) != hill.height:
                a += 500
            stop = a
            while stop + 500 <= b:
                if hill.rock(hill.place(stop + 500, hill.rim + 350)) != hill.height:
                    break
                stop += 500
            if stop - a >= 3_000:
                f["railings"].append([list(hill.place(u, hill.rim + 350)) for u in (a, stop)])
                for u in range(a + 2_000, stop - 1_000, 9_000):
                    f["telescopes"].append(list(hill.place(u, hill.rim + 1_100)))
        f["telescopes"] = f["telescopes"][:4]
    if drawn["camp"] and style in CAMPS:
        f["tents"] = _camp(hill, s.fork("camp"))
    if season == "winter":
        f["snow"] = m["base"] + m["height"] * SNOW_PERMILLE // 1_000

    # The needles in the way go; trees keep off everything that was added.
    lines = [(f[k]["from"], f[k]["to"]) for k in ("bridge", "ascent") if f[k]]
    m["needles"] = [q for q in m["needles"] if not (
        any(length((q[0], q[1]), (c[0], c[1])) < q[2] + c[2] for c in f["clear"])
        or any(segment_point_at_most(tuple(a[:2]), tuple(b[:2]), (q[0], q[1]), q[2] + 2_500)
               for a, b in lines)
        or any(segment_point_at_most(tuple(w["at"]), _view(hill, w["at"]), (q[0], q[1]),
                                     q[2] + 2_000) for w in f["mouths"])
        or (f["ferrata"] and length((q[0], q[1]), tuple(f["ferrata"]["at"][:2])) < q[2] + 3_000)
    )]  # fmt: skip
    avoid = [list(c) for c in f["clear"]] + [[x, y, 2_600] for x, y, _ in f["tents"]]
    for a, b in f["stairs"]:
        avoid += [[*_along(a, b, n, 8)[:2], 1_500] for n in range(9)]
    if f["rim"]:
        x, _ = hill.frame(tuple(f["rim"]["at"][:2]))
        half = f["rim"]["width"] // 2
        avoid += [[*hill.place(u, hill.rim + v), 2_600]
                  for u in range(x - half, x + half + 1, 2_500)
                  for v in (2_000, -2_500, -5_000)]  # fmt: skip
    for a, b in lines:
        avoid += [[x, y, 3_000] for x, y, _ in straight_line(a, b) if hill.rock((x, y))][:6]
    for lot in (lot for e in entries for lot in e["lots"]):
        if lot["use"] in ("sight", "stack", "station"):
            r = bbox(lot["polygon"])
            avoid.append([(r[0] + r[2]) // 2, (r[1] + r[3]) // 2,
                          length((r[0], r[1]), (r[2], r[3])) // 2])  # fmt: skip
    pines = [k for k, v in enumerate(variants[:TREE_VARIANTS]) if v["kind"] == "conifer"]
    pines = pines or [k for k, v in enumerate(variants[:TREE_VARIANTS]) if v["kind"] == "poplar"]
    pines = pines or list(range(TREE_VARIANTS))
    return f, _pines(hill, avoid, pines, s.fork("pines")), avoid


def _plot(hill: _Hill, lot: dict[str, Any]) -> tuple[dict, list[int]]:
    """The frame and the rectangle for a sight on a lot, its front along the rectangle's low
    y, towards the esplanade."""
    r = inscribed_rect([hill.frame(p) for p in _poly(lot["polygon"])])
    frame = {"origin": list(hill.origin), "heading": hill.heading}
    if not r:
        return frame, [0, 0, 0, 0]
    x, y = (r[0] + r[2]) // 2, (r[1] + r[3]) // 2
    w, d = ((min(v, most) - 2 * SIGHT_MARGIN_MM) // 2
            for v, most in zip(_size(r), SIGHT_MOST_MM, strict=True))  # fmt: skip
    return frame, [x - w, y - d, x + w, y + d]


def _size(r) -> tuple[int, int]:
    return r[2] - r[0], r[3] - r[1]


def _camp(hill: _Hill, s: Stream) -> list[list[int]]:
    """Tents `[x, y, heading]` on the open top, over a covered street or in a garden."""
    grounds = [p for z0, z1, p in hill.over if z0 == z1 == hill.height]
    grounds += [_poly(lot["polygon"]) for lot in hill.summit if lot["use"] == "garden"]
    if not grounds:
        # Else on the last of the top's lots, when it has some to spare.
        built = [lot for lot in hill.summit if lot["use"] == "build"]
        if len(built) < 4:
            return []
        lot = built[s.fork("lot").below(len(built))]
        lot.pop("building")
        lot["use"] = "garden"
        grounds = [_poly(lot["polygon"])]
    found: list[list[int]] = []
    road = hill.road[-1]
    for k in range(60):
        t = s.fork(f"try{k}")
        polygon = grounds[t.fork("where").below(len(grounds))]
        r = bbox(polygon)
        p = (t.fork("x").between(r[0], r[2]), t.fork("y").between(r[1], r[3]))
        if (_open(polygon, p, 2_300) and length(p, road) > 6_000
                and hill.frame(p)[1] > hill.rim + ESPLANADE_MM + ROAD_IN_MM
                and all(length(p, (q[0], q[1])) > 4_600 for q in found)
                and all(length(p, (q[0], q[1])) > q[2] + 2_600
                        for q in hill.m["peaks"])):  # fmt: skip
            found.append([*p, t.fork("turn").below(360)])
        if len(found) == 4:
            break
    return found if len(found) > 1 else []


def sight_lots(plan: dict[str, Any], use: str) -> list[dict[str, Any]]:
    return [lot for b in plan["blocks"] for lot in b["lots"] if lot["use"] == use]
