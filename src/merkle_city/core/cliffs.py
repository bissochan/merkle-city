"""What clings to a sea cliff (docs/plan-format.md, "Sea cliffs"): a fishing hamlet on
rock ledges either side of the jetty, stepping down from the promenade to the water, and
sea stacks standing off the shore."""

from typing import Any

from merkle_city.core.clearance import circle_overlaps_rect
from merkle_city.core.geometry import Rect, contains, overlaps
from merkle_city.core.rng import Stream

LEDGES = 3
LEDGE_MM = 5_200
"""Depth of each ledge; the highest one lies against the cliff."""
HAMLET_MM = (15_000, 24_000)
"""Length of the ledges on each side of the jetty."""
STAIR_GAP_MM = 1_000
HOUSE_WIDTH_MM = (3_600, 5_200)
HOUSE_FLOORS = (2, 4)
STACKS = (3, 6)
STACK_RADIUS_MM = (1_400, 3_400)
STACK_DEPTH_MM = (6_500, 25_000)


def _placed(side: str, s0: int, a: int, b: int, near: int, far: int) -> Rect:
    """The rectangle from `a` to `b` along the shore and `near` to `far` out to sea."""
    return {"north": (a, s0 + near, b, s0 + far), "south": (a, -s0 - far, b, -s0 - near),
            "east": (s0 + near, a, s0 + far, b),
            "west": (-s0 - far, a, -s0 - near, b)}[side]  # fmt: skip


def plan_hamlet(side: str, s0: int, jetty: Rect, site: Rect, decks: list[Rect], cliff: int,
                walls: int, stream: Stream) -> dict[str, Any]:  # fmt: skip
    """`ledges` `[x0, y0, x1, y1, top]` and `houses` `[x0, y0, x1, y1, base, floors, wall]`;
    the ledges join `decks`, so boats keep off them."""
    along = (jetty[0], jetty[2]) if side in ("north", "south") else (jetty[1], jetty[3])
    ledges, houses = [], []
    for sign, edge in ((-1, along[0] - STAIR_GAP_MM), (1, along[1] + STAIR_GAP_MM)):
        s = stream.fork("low" if sign < 0 else "high")
        reach = s.between(*HAMLET_MM)
        far = edge + sign * reach
        whole = _placed(side, s0, min(edge, far), max(edge, far), 0, LEDGES * LEDGE_MM)
        if not contains(site, whole) or any(overlaps(whole, d) for d in decks if d != jetty):
            continue
        decks.append(whole)
        for k in range(LEDGES):
            # Lower ledges are shorter: the hamlet tapers down to the water.
            end = edge + sign * (reach - k * reach // 5)
            top = cliff * (LEDGES - k) // (LEDGES + 1)
            near, out = k * LEDGE_MM, (k + 1) * LEDGE_MM
            ledges.append([*_placed(side, s0, min(edge, end), max(edge, end), near, out), top])
            at, row = 0, s.fork(str(k))
            while True:
                width = row.between(*HOUSE_WIDTH_MM)
                if at + width > abs(end - edge):
                    break
                a, b = edge + sign * at, edge + sign * (at + width)
                if not row.chance(1, 7):
                    setback = row.between(300, 900)
                    houses.append([*_placed(side, s0, min(a, b), max(a, b), near + 100,
                                            out - setback), top, row.between(*HOUSE_FLOORS),
                                   row.below(walls)])  # fmt: skip
                at += width
    return {"ledges": ledges, "houses": houses}


def plan_stacks(side: str, s0: int, site: Rect, decks: list[Rect], clearance, cliff: int,
                stream: Stream) -> list[list[int]]:  # fmt: skip
    """Sea stacks `[x, y, radius, height]`, clear of boats, piers and ledges."""
    stacks: list[list[int]] = []
    low, high = (site[0], site[2]) if side in ("north", "south") else (site[1], site[3])
    for k in range(stream.fork("count").between(*STACKS)):
        for attempt in range(12):
            s = stream.fork(f"{k}/{attempt}")
            r = s.between(*STACK_RADIUS_MM)
            a = s.between(low + r + 1_000, high - r - 1_000)
            x, y, *_ = _placed(side, s0, a, a, *(2 * (s.between(*STACK_DEPTH_MM),)))
            circle = (x, y, min(4_000, r + 600))
            if (not contains(site, (x - r, y - r, x + r, y + r))
                    or any(circle_overlaps_rect(*circle, d) for d in decks)
                    or not clearance.free([circle])):  # fmt: skip
                continue
            clearance.add([circle])
            stacks.append([x, y, r, cliff * s.between(45, 115) // 100])
            break
    return stacks
