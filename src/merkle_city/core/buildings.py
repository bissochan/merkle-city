"""One building per `build` lot: type, massing tiers and roof (docs/plan-format.md, "Buildings").

Each building draws from its own stream forked by lot id, so it depends only on
its neighbourhood seed and lot. The city's `architecture` trait (from the root)
only picks roof styles, on a separate stream: data changes restyle roofs but
never move or resize buildings.
"""

from typing import Any

from merkle_city.core.geometry import Rect
from merkle_city.core.rng import Stream

TYPE_WEIGHTS = {
    "centre": (("tower", 45), ("apartment", 35), ("shop", 20)),
    "mixed": (("apartment", 50), ("shop", 30), ("tower", 10), ("house", 10)),
    "residential": (("house", 75), ("apartment", 15), ("shop", 10)),
    "green": (("house", 100),),
}
FLOORS = {"house": (1, 3), "apartment": (4, 9), "shop": (1, 2), "tower": (12, 24)}
CENTRE_TOWER_FLOORS = (20, 40)
FLOOR_HEIGHT_MM = {"house": 3_000, "apartment": 3_000, "shop": 4_000, "tower": 3_500}
SETBACK_MM = {"house": 3_000, "apartment": 1_500, "shop": 500, "tower": 3_000}
HOUSE_MAX_SIDE_MM = (10_000, 16_000)
MIN_SIDE_MM = 6_000
TOWER_TIERS = (1, 3)
TIER_INSET_PERMILLE = (100, 200)
"""Each upper tier shrinks by this share of the tier below, on every side."""
WALL_ROLES = ("wall_a", "wall_b", "wall_c")
GABLE_CHANCE = {
    "house": {"classic": (9, 10), "mixed": (13, 20), "modern": (2, 5)},
    "apartment": {"classic": (1, 2), "mixed": (1, 4), "modern": (0, 1)},
}
ROOF_PITCH_PERMILLE = (400, 700)
"""Ridge height as a share of half the span."""
WINDOW_BAY_MM = {"house": 3_500, "apartment": 3_200, "shop": 5_000, "tower": 2_800}
"""Target width of one window bay; the builder fits a whole number of bays per wall."""
LIT_PERMILLE = {
    "day": {"house": 0, "apartment": 0, "shop": 0, "tower": 0},
    "dawn": {"house": 100, "apartment": 150, "shop": 300, "tower": 200},
    "sunset": {"house": 100, "apartment": 150, "shop": 300, "tower": 200},
    "night": {"house": 350, "apartment": 450, "shop": 650, "tower": 400},
}
"""Share of windows lit, by time of day and building type."""


def lighting(time_of_day: str) -> dict[str, Any]:
    """Window shares, and whether street lights and landmark lights are on."""
    return {"lit_permille": dict(LIT_PERMILLE[time_of_day]), "lamps_on": time_of_day != "day"}


def _pick(stream: Stream, table: tuple[tuple[str, int], ...]) -> str:
    return table[stream.weighted_index([weight for _, weight in table])][0]


def _inset(rect: Rect, dx: int, dy: int) -> Rect:
    return (rect[0] + dx, rect[1] + dy, rect[2] - dx, rect[3] - dy)


def _footprint(lot: Rect, kind: str, stream: Stream) -> Rect:
    width, depth = lot[2] - lot[0], lot[3] - lot[1]
    setback = min(SETBACK_MM[kind], (min(width, depth) - MIN_SIDE_MM) // 2)
    footprint = _inset(lot, setback, setback)
    if kind == "house":
        cap = stream.between(*HOUSE_MAX_SIDE_MM)
        dx = max(0, (footprint[2] - footprint[0] - cap) // 2)
        dy = max(0, (footprint[3] - footprint[1] - cap) // 2)
        footprint = _inset(footprint, dx, dy)
    return footprint


def _tiers(footprint: Rect, kind: str, floors: int, stream: Stream) -> list[dict[str, Any]]:
    """Stacked boxes; towers step back on upper tiers, everything else is one box."""
    count = stream.between(*TOWER_TIERS) if kind == "tower" else 1
    count = min(count, floors)
    floor_height = FLOOR_HEIGHT_MM[kind]
    tiers, rect, bottom, floors_left = [], footprint, 0, floors
    for index in range(count):
        tier_floors = (
            floors_left
            if index == count - 1
            else stream.between(1, floors_left - (count - 1 - index))
        )
        if index:
            share = stream.between(*TIER_INSET_PERMILLE)
            dx = (rect[2] - rect[0]) * share // 1000
            dy = (rect[3] - rect[1]) * share // 1000
            if min(rect[2] - rect[0] - 2 * dx, rect[3] - rect[1] - 2 * dy) < MIN_SIDE_MM:
                dx = dy = 0
            rect = _inset(rect, dx, dy)
        top = bottom + tier_floors * floor_height
        tiers.append({"rect": list(rect), "z": [bottom, top], "floors": tier_floors})
        bottom, floors_left = top, floors_left - tier_floors
    return tiers


def _roof(kind: str, top: Rect, architecture: str, stream: Stream) -> dict[str, Any]:
    chance = GABLE_CHANCE.get(kind, {}).get(architecture, (0, 1))
    if not stream.chance(*chance):
        return {"kind": "flat"}
    along_x = top[2] - top[0] >= top[3] - top[1]
    half_span = (top[3] - top[1] if along_x else top[2] - top[0]) // 2
    height = half_span * stream.between(*ROOF_PITCH_PERMILLE) // 1000
    return {"kind": "gable", "ridge": "x" if along_x else "y", "height": height}


def plan_building(
    lot: Rect, lot_id: str, zone: str, ring: int, architecture: str, district: Stream
) -> dict[str, Any]:
    stream = district.fork("building").fork(lot_id)
    kind = _pick(stream.fork("type"), TYPE_WEIGHTS[zone])
    floor_range = CENTRE_TOWER_FLOORS if kind == "tower" and ring == 0 else FLOORS[kind]
    floors = stream.fork("floors").between(*floor_range)
    footprint = _footprint(lot, kind, stream.fork("footprint"))
    tiers = _tiers(footprint, kind, floors, stream.fork("tiers"))
    top: Rect = tuple(tiers[-1]["rect"])
    return {
        "type": kind,
        "floors": floors,
        "wall": "accent" if kind == "shop" else stream.fork("wall").choice(WALL_ROLES),
        "tiers": tiers,
        "roof": _roof(kind, top, architecture, district.fork("roof").fork(lot_id)),
        "bay": WINDOW_BAY_MM[kind],
        "lit_seed": stream.fork("lights").below(1 << 32),
    }
