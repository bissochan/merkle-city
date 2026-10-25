"""Sewers for styles that show them (docs/plan-format.md, "Sewers").

Manhole covers along the carriageways, some of them steaming, and outfall pipes that
pour into the river, the lake or the sea from the bank or the promenade's quay.
"""

from typing import Any

from merkle_city.core.poly import (
    contains_point,
    length,
    offset,
    point_along,
    polygons_overlap,
    polyline_length,
    rect_polygon,
)
from merkle_city.core.river import point_near
from merkle_city.core.rng import Stream
from merkle_city.core.water import Water

DRIVEABLE = ("street", "boulevard", "lane")
MANHOLE_SPACING_MM = 26_000
MANHOLE_END_MM = 9_000
"""No manhole this close to either end of a street, where it meets an intersection."""
STEAM_CHANCE = (2, 5)
OUTFALLS = (2, 4)
OUTFALL_STEP_MM = 12_000
OUTFALL_BACK_MM = 2_800
"""How far into the bank (or under the promenade) an outfall pipe runs."""
OUTFALL_OUT_MM = 800
"""How far it sticks out over the water."""
OUTFALL_CLEAR_MM = 6_000


def plan_sewers(streets: list[dict[str, Any]], water: Water, site: dict[str, Any],
                avoid: list, root: bytes) -> dict[str, Any]:  # fmt: skip
    """`avoid`: polygons an outfall must keep clear of (corridors, intersections, jetties,
    the port's quay)."""
    stream = Stream(root, "sewers")
    manholes = []
    for street in streets:
        if street["kind"] not in DRIVEABLE:
            continue
        points = [tuple(p) for p in street["points"]]
        total = polyline_length(points)
        s = stream.fork(street["id"])
        along = MANHOLE_END_MM + s.fork("first").below(MANHOLE_SPACING_MM // 2)
        k = 0
        while along <= total - MANHOLE_END_MM:
            if not any(a - 2_000 <= along <= b + 2_000 for a, b in street["bridges"]):
                p, _ = point_along(points, along)
                manholes.append([p[0], p[1], int(s.fork(f"steam{k}").chance(*STEAM_CHANCE))])
            along += MANHOLE_SPACING_MM
            k += 1
    candidates = _outfall_spots(water, site)
    slab = rect_polygon(tuple(site["rect"]))
    outfalls = []
    o = stream.fork("outfalls")
    wanted = o.fork("count").between(*OUTFALLS)
    for shore, out in o.fork("order").shuffled(candidates):
        if len(outfalls) == wanted:
            break
        back = _step(shore, out, -OUTFALL_BACK_MM)
        tip = _step(shore, out, OUTFALL_OUT_MM)
        reach = _step(shore, out, OUTFALL_CLEAR_MM)
        box = _box(back, reach, OUTFALL_CLEAR_MM // 2)
        if not all(contains_point(slab, p) for p in box):
            continue
        if any(polygons_overlap(box, a) for a in avoid):
            continue
        if any(abs(f["point"][0] - shore[0]) + abs(f["point"][1] - shore[1]) < 30_000
               for f in outfalls):  # fmt: skip
            continue
        outfalls.append({"point": list(shore), "back": list(back), "tip": list(tip)})
    return {"manholes": manholes, "outfalls": outfalls}


def _step(a, b, distance: int) -> tuple[int, int]:
    """The point `distance` mm from a along the line through b (behind a when negative)."""
    d = length(a, b)
    return (a[0] + (b[0] - a[0]) * distance // d, a[1] + (b[1] - a[1]) * distance // d)


def _box(a, b, half: int) -> list[tuple[int, int]]:
    direction = (b[0] - a[0], b[1] - a[1])
    return [offset(a, direction, -half), offset(b, direction, -half),
            offset(b, direction, half), offset(a, direction, half)]  # fmt: skip


def _outfall_spots(water: Water, site: dict[str, Any]) -> list[tuple]:
    """(point on the shore, point out over the water) pairs."""
    spots = []
    if water.river:
        river = water.river
        points = list(river.points)
        total = polyline_length(points)
        for along in range(OUTFALL_STEP_MM, total, OUTFALL_STEP_MM):
            p, direction = point_along(points, along)
            for side in (1, -1):
                shore = offset(p, direction, side * river.half)
                # Where the centre line bends, the nearest water may be elsewhere.
                if point_near(river, offset(p, direction, side * (river.half + 400))):
                    continue
                spots.append((shore, p))
    elif water.kind == "sea":
        x0, y0, x1, y1 = site["promenade"][0]
        sea = {"south": ((x0, y0), (x1, y0), (0, -1)), "north": ((x0, y1), (x1, y1), (0, 1)),
               "west": ((x0, y0), (x0, y1), (-1, 0)),
               "east": ((x1, y0), (x1, y1), (1, 0))}[water.side]  # fmt: skip
        a, b, (dx, dy) = sea
        total = polyline_length([a, b])
        for along in range(OUTFALL_STEP_MM, total, OUTFALL_STEP_MM):
            shore, _ = point_along([a, b], along)
            spots.append((shore, (shore[0] + dx * 10_000, shore[1] + dy * 10_000)))
    return spots
