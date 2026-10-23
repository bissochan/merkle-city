"""One building per `build` lot: type, massing, facade modules and roof props.

Each building draws from its own stream forked by lot id, so it depends only
on its block seed and lot. The city's `architecture` trait (from the root) only
tunes facade ornament and roof style, on a separate stream: data changes
restyle buildings but never move or resize them. The wall colour index is
given by the block, which keeps colours distinct within a block.
"""

from typing import Any

from merkle_city.core.geometry import Rect, area, height, width
from merkle_city.core.rng import Stream

# type -> (floors, ring-0 floors, floor height, front setback, window bay) in mm
TYPES = {
    "rowhouse": ((2, 3), (2, 3), 3_200, 3_000, 3_200),
    "walkup": ((4, 6), (5, 7), 3_200, 0, 3_000),
    "apartment": ((6, 9), (7, 11), 3_000, 0, 3_200),
    "office": ((9, 14), (12, 18), 3_600, 0, 2_800),
    "shop": ((1, 2), (1, 2), 4_200, 0, 4_000),
}
SMALL_LOT_MM2 = 450_000_000
LARGE_LOT_MM2 = 1_000_000_000
TYPE_WEIGHTS = {
    "small": (("rowhouse", 45), ("walkup", 30), ("shop", 25)),
    "medium": (("walkup", 40), ("apartment", 35), ("shop", 25)),
    "large": (("apartment", 55), ("office", 45)),
    "large_centre": (("apartment", 35), ("office", 65)),
}
PARTY_GAP_MM = 600
"""Inset on lot sides that face another lot, so neighbours read as separate buildings."""
FORECOURT_MM = 10_000
"""Inset on every side of a building that fills a whole block."""
MIN_SIDE_MM = 6_000

WINDOWS = {
    "rowhouse": (("single", 1),),
    "walkup": (("single", 60), ("pair", 40)),
    "apartment": (("pair", 45), ("single", 35), ("band", 20)),
    "office": (("curtain", 60), ("band", 40)),
    "shop": (("single", 1),),
}
# (cornice, string course, balconies, shop ground floor) chances in percent, per type
ORNAMENT = {
    "rowhouse": (30, 20, 0, 0),
    "walkup": (70, 60, 25, 60),
    "apartment": (45, 35, 70, 40),
    "office": (0, 0, 0, 0),
    "shop": (40, 0, 0, 100),
}
CLASSIC_BONUS = {"classic": 20, "mixed": 0, "modern": -20}
"""Added to cornice and string-course chances by the architecture trait."""
GABLE = {"classic": 90, "mixed": 70, "modern": 40}
"""Rowhouse gable-roof chance in percent by architecture."""
ROOF_GARDEN = 20
PARAPET = 60
DARK_TRIM = 25
STRIPED_AWNING = 60

ROOF_PROPS = (("ac", 45), ("tank", 20), ("antenna", 15), ("skylight", 20))
ROOF_PROP_COUNT = (1, 4)
ROOF_PROP_STEP_MM = 3_000
ROOF_PROP_INSET_MM = 2_000
TIER_INSET_PERMILLE = (120, 200)


def _pick(stream: Stream, table: tuple[tuple[str, int], ...]) -> str:
    return table[stream.weighted_index([weight for _, weight in table])][0]


def _percent(stream: Stream, value: int) -> bool:
    return stream.chance(max(0, min(100, value)), 100)


def front_sides(lot: Rect, block: Rect) -> list[str]:
    """Lot sides that lie on the block edge, hence face a street: s, e, n, w."""
    sides = []
    if lot[1] == block[1]:
        sides.append("s")
    if lot[2] == block[2]:
        sides.append("e")
    if lot[3] == block[3]:
        sides.append("n")
    if lot[0] == block[0]:
        sides.append("w")
    return sides


def _footprint(lot: Rect, fronts: list[str], front_setback: int, whole_block: bool) -> Rect:
    if whole_block:
        f = FORECOURT_MM
        return (lot[0] + f, lot[1] + f, lot[2] - f, lot[3] - f)
    inset = {side: (front_setback if side in fronts else PARTY_GAP_MM) for side in "senw"}
    return (lot[0] + inset["w"], lot[1] + inset["s"], lot[2] - inset["e"], lot[3] - inset["n"])


def _tiers(footprint: Rect, floors: int, floor_height: int, kind: str, stream: Stream):
    count = 2 if kind == "office" and floors >= 9 and stream.chance(1, 2) else 1
    if count == 1:
        return [{"rect": list(footprint), "z": [0, floors * floor_height], "floors": floors}]
    lower = stream.between(floors // 2, floors - 3)
    share = stream.between(*TIER_INSET_PERMILLE)
    dx, dy = width(footprint) * share // 1000, height(footprint) * share // 1000
    top = (footprint[0] + dx, footprint[1] + dy, footprint[2] - dx, footprint[3] - dy)
    split = lower * floor_height
    return [
        {"rect": list(footprint), "z": [0, split], "floors": lower},
        {"rect": list(top), "z": [split, floors * floor_height], "floors": floors - lower},
    ]


def _roof_props(top: Rect, stream: Stream) -> list[list]:
    """A few props on free spots of a coarse grid inside the roof."""
    i = ROOF_PROP_INSET_MM
    spots = [
        (x, y)
        for x in range(top[0] + i, top[2] - i + 1, ROOF_PROP_STEP_MM)
        for y in range(top[1] + i, top[3] - i + 1, ROOF_PROP_STEP_MM)
    ]
    count = min(len(spots), stream.between(*ROOF_PROP_COUNT))
    return [[_pick(stream, ROOF_PROPS), x, y] for x, y in stream.shuffled(spots)[:count]]


def plan_building(
    lot: Rect, lot_id: str, block: Rect, ring: int, colour: int, architecture: str,
    palette: dict[str, Any], seed_stream: Stream,
) -> dict[str, Any]:  # fmt: skip
    stream = seed_stream.fork("building").fork(lot_id)
    style = seed_stream.fork("style").fork(lot_id)
    whole_block = lot == block
    size = "small" if area(lot) < SMALL_LOT_MM2 else "medium" if area(lot) < LARGE_LOT_MM2 else (
        "large_centre" if ring == 0 else "large")  # fmt: skip
    kind = _pick(stream.fork("type"), TYPE_WEIGHTS[size])
    floor_range, centre_range, floor_height, setback, bay = TYPES[kind]
    floors = stream.fork("floors").between(*(centre_range if ring == 0 else floor_range))
    fronts = front_sides(lot, block)
    footprint = _footprint(lot, fronts, setback, whole_block)
    tiers = _tiers(footprint, floors, floor_height, kind, stream.fork("tiers"))
    top = tuple(tiers[-1]["rect"])

    cornice, string_course, balconies, shop = ORNAMENT[kind]
    bonus = CLASSIC_BONUS[architecture]
    if kind == "rowhouse":
        roof = "gable" if _percent(style.fork("roof"), GABLE[architecture]) else "flat"
    elif kind in ("walkup", "apartment") and _percent(style.fork("roof"), ROOF_GARDEN):
        roof = "garden"
    else:
        roof = "flat"
    ground = "shop" if _percent(stream.fork("ground"), shop) else (
        "door" if kind == "rowhouse" else "lobby")  # fmt: skip
    return {
        "type": kind,
        "floors": floors,
        "floor_height": floor_height,
        "fronts": fronts,
        "tiers": tiers,
        "colour": colour,
        "accent": stream.fork("accent").below(len(palette["accents"])),
        "trim": 1 if _percent(style.fork("trim"), DARK_TRIM) else 0,
        "windows": _pick(style.fork("windows"), WINDOWS[kind]),
        "bay": bay,
        "cornice": _percent(style.fork("cornice"), cornice + bonus),
        "string_course": _percent(style.fork("string"), string_course + bonus),
        "balconies": _percent(style.fork("balconies"), balconies),
        "ground": ground,
        "awning": ("striped" if _percent(style.fork("awning"), STRIPED_AWNING) else "plain")
        if ground == "shop"
        else None,
        "roof": roof,
        "parapet": roof == "flat" and _percent(style.fork("parapet"), PARAPET),
        "roof_props": _roof_props(top, stream.fork("roof-props")) if roof == "flat" else [],
        "lit_seed": stream.fork("lights").below(1 << 32),
    }
