"""An elevated railway over the streets (docs/plan-format.md, "Elevated railway").

The track follows the longest chain of driveable streets that runs on nearly straight
through its intersections, high over their centre lines, on portal frames whose legs
stand on the sidewalks (or verges), or on single columns in a boulevard's median. A
short train runs on it.
"""

from math import isqrt
from typing import Any

from merkle_city.core.poly import point_along, polyline_length
from merkle_city.core.rng import Stream

DRIVEABLE = ("street", "boulevard", "lane")
HEIGHT_MM = 12_000
PILLAR_STEP_MM = 24_000
PILLAR_END_MM = 7_000
"""No pillar this close to an intersection."""
LEGS_MM = {"street": 6_300, "lane": 4_000, "boulevard": 0}
"""How far each leg of a portal stands from the centre line; 0: one column in the median."""
LAMP_CLEAR_MM = 3_000
MAX_TURN_COS = 819
"""A chain runs on through an intersection when its streets turn less than 35° (cos > 0.819)."""
CARS = (2, 4)
CAR_MM = 14_000


def _away(street: dict[str, Any], node: str) -> list[tuple[int, int]]:
    points = [tuple(p) for p in street["points"]]
    return points if street["from"] == node else points[::-1]


def _turns_little(a, b) -> bool:
    """Do directions a (arriving) and b (leaving) differ by less than 35°?"""
    dot = a[0] * b[0] + a[1] * b[1]
    if dot <= 0:
        return False
    norm2 = (a[0] * a[0] + a[1] * a[1]) * (b[0] * b[0] + b[1] * b[1])
    return dot * dot * 1_000_000 > MAX_TURN_COS * MAX_TURN_COS * norm2


def _far(street: dict[str, Any], node: str) -> str:
    return street["to"] if street["from"] == node else street["from"]


def _run_on(street, node: str, streets_at, used: set) -> list[dict[str, Any]]:
    """The streets that carry on nearly straight from `street` beyond `node`, in order."""
    found = []
    current = street
    while True:
        arriving = _away(current, node)[::-1]
        direction = (arriving[-1][0] - arriving[-2][0], arriving[-1][1] - arriving[-2][1])
        best = None
        for other in streets_at.get(node, []):
            if other["id"] in used:
                continue
            leaving = _away(other, node)
            d = (leaving[1][0] - leaving[0][0], leaving[1][1] - leaving[0][1])
            if _turns_little(direction, d) and (best is None or other["id"] < best["id"]):
                best = other
        if best is None:
            return found
        used.add(best["id"])
        found.append(best)
        current, node = best, _far(best, node)


def _chain(street, streets_at) -> list[tuple[dict, str]]:
    """`street` and the streets that run on from it both ways, in order, each with the node
    it starts from."""
    used = {street["id"]}
    ahead = _run_on(street, street["to"], streets_at, used)
    behind = _run_on(street, street["from"], streets_at, used)
    chain = []
    node = street["from"]
    for other in behind:
        node = _far(other, node)
    for other in reversed(behind):
        chain.append((other, node))
        node = _far(other, node)
    chain.append((street, street["from"]))
    node = street["to"]
    for other in ahead:
        chain.append((other, node))
        node = _far(other, node)
    return chain


def plan_elevated(streets: list[dict[str, Any]], intersections: list[dict[str, Any]],
                  lamps: list, root: bytes) -> dict[str, Any] | None:  # fmt: skip
    driveable = sorted((s for s in streets if s["kind"] in DRIVEABLE), key=lambda s: s["id"])
    if not driveable:
        return None
    points_of = {x["id"]: tuple(x["point"]) for x in intersections}
    streets_at: dict[str, list] = {}
    for s in driveable:
        streets_at.setdefault(s["from"], []).append(s)
        streets_at.setdefault(s["to"], []).append(s)
    best, best_length = None, -1
    for s in driveable:
        chain = _chain(s, streets_at)
        total = sum(polyline_length(st["points"]) for st, _ in chain)
        if total > best_length:
            best, best_length = chain, total
    track: list[tuple[int, int]] = []
    pillars = []
    lamp_points = [(lamp[0], lamp[1]) for lamp in lamps]
    for street, start in best:
        end = street["to"] if start == street["from"] else street["from"]
        line = _away(street, start)
        if not track:
            track.append(points_of[start])
        track += line
        track.append(points_of[end])
        total = polyline_length(line)
        along = PILLAR_END_MM
        while along <= total - PILLAR_END_MM:
            if not any(a - 4_000 <= _along(street, start, along, total) <= b + 4_000
                       for a, b in street["bridges"]):  # fmt: skip
                p, d = point_along(line, along)
                if not any(abs(p[0] - q[0]) + abs(p[1] - q[1]) < LAMP_CLEAR_MM
                           for q in lamp_points):  # fmt: skip
                    norm = isqrt(d[0] * d[0] + d[1] * d[1]) or 1
                    pillars.append([p[0], p[1], d[0] * 1000 // norm, d[1] * 1000 // norm,
                                    LEGS_MM[street["kind"]]])  # fmt: skip
            along += PILLAR_STEP_MM
    track = [p for k, p in enumerate(track) if k == 0 or p != track[k - 1]]
    s = Stream(root, "elevated")
    total = polyline_length(track)
    cars = s.fork("cars").between(*CARS)
    span = cars * CAR_MM
    at = s.fork("at").between(0, max(0, total - span))
    return {"points": [list(p) for p in track], "height": HEIGHT_MM, "pillars": pillars,
            "train": {"at": at, "cars": cars, "car": CAR_MM}}  # fmt: skip


def _along(street, start: str, along: int, total: int) -> int:
    """Distance along the street's own centre line of a point `along` mm from `start`."""
    return along if street["from"] == start else total - along
