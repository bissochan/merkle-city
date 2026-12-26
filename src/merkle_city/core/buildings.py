"""One building per `build` lot: type, massing, facade modules and roof props.

Each building draws from its own stream forked by lot id, so it depends only
on its block seed and lot. The city's `architecture` trait (from the root) only
tunes facade ornament and roof style, on a separate stream: data changes
restyle buildings but never move or resize them. The wall colour index is
given by the block, which keeps colours distinct within a block.
"""

from typing import Any

from merkle_city.core.geometry import Rect, area, height, overlaps, width
from merkle_city.core.lots import chamfer, front_on_rect, inset_edges
from merkle_city.core.poly import (
    area2,
    contains_point,
    polygon_within,
    segment_point_at_most,
    segment_point_within,
)
from merkle_city.core.poly import (
    bbox as poly_bbox,
)
from merkle_city.core.rng import Stream

# type -> (floors, ring-0 floors, floor height, front setback, window bay) in mm
TYPES = {
    "rowhouse": ((2, 3), (2, 3), 3_200, 3_000, 3_200),
    "walkup": ((4, 6), (5, 7), 3_200, 0, 3_000),
    "apartment": ((6, 9), (7, 11), 3_000, 0, 3_200),
    "office": ((9, 14), (12, 18), 3_600, 0, 2_800),
    "shop": ((1, 2), (1, 2), 4_200, 0, 4_000),
    "skyscraper": ((20, 28), (24, 34), 3_800, 4_000, 3_000),
    "church": ((1, 1), (1, 1), 10_000, 2_000, 4_000),
    "cinema": ((2, 2), (2, 2), 5_000, 0, 4_000),
    "theatre": ((2, 2), (2, 2), 6_500, 3_000, 4_000),
}
SPECIAL = ("skyscraper", "church", "cinema", "theatre")
"""Types the builder shapes as a whole instead of from facade modules."""
CIVIC = (("church", 40), ("cinema", 30), ("theatre", 30))
CIVIC_CHANCE = (1, 3)
"""Chance that a block of buildings gives one of its larger lots to a civic building."""
SKYSCRAPER_SHAPES = (("bullet", 40), ("pyramid", 35), ("stepped", 25))
"""A rounded ogive like a bullet, an extended pyramid with a spire, or stacked
cylinders narrowing to a crown."""
SKYSCRAPER_WEIGHT = {"large_centre": (35, 15), "large": (8, 8)}
"""Skyscraper weight on large lots: (base, added per scale step)."""
SMALL_LOT_MM2 = 450_000_000
LARGE_LOT_MM2 = 1_000_000_000
TYPE_WEIGHTS = {
    "small": (("rowhouse", 45), ("walkup", 30), ("shop", 25)),
    "medium": (("walkup", 40), ("apartment", 35), ("shop", 25)),
    "large": (("apartment", 55), ("office", 45)),
    "large_centre": (("apartment", 35), ("office", 65)),
}
FLOOR_BONUS = {
    "rowhouse": (0, 0, 0, 0, 0),
    "walkup": (0, 0, 1, 1, 2),
    "apartment": (0, 1, 2, 3, 4),
    "office": (0, 2, 4, 7, 10),
    "shop": (0, 0, 0, 0, 0),
    "skyscraper": (0, 2, 5, 8, 12),
    "church": (0, 0, 0, 0, 0),
    "cinema": (0, 0, 0, 0, 0),
    "theatre": (0, 0, 0, 0, 0),
}
"""Extra floors by city scale: bigger datasets make taller cities. A scale of -1 is a
low-rise quarter, without offices or skyscrapers."""
OFFICE_PER_SCALE = 12
"""Added to the office weight of large lots per scale step."""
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
ROOFS = {
    "classic": (("mansard", 40), ("hip", 20), ("garden", 10), ("flat", 30)),
    "mixed": (("mansard", 15), ("hip", 15), ("garden", 20), ("flat", 50)),
    "modern": (("garden", 25), ("flat", 75)),
}
"""Walkup and apartment roofs by architecture."""
ROOF_USES = {
    "classic": (("none", 50), ("terrace", 25), ("vegetables", 15), ("greenhouse", 10)),
    "mixed": (("none", 40), ("terrace", 20), ("solar", 15), ("vegetables", 15),
              ("greenhouse", 10)),
    "modern": (("none", 30), ("solar", 35), ("terrace", 20), ("greenhouse", 15)),
}  # fmt: skip
"""What half of a flat roof holds: umbrellas on a deck, solar panels, a greenhouse or
raised vegetable beds."""
ROOF_USE_INSET_MM = 1_500
ROOF_USE_MIN_MM = 4_000
FACADES = (("plain", 78), ("two_tone", 14), ("mural", 8))
PLANS = (("bar", 35), ("L", 40), ("U", 25))
WING_TYPES = ("walkup", "apartment", "office")
WING_MIN_SIDE_MM = 18_000
WING_DEPTH_PERMILLE = (420, 560)
"""The street bar's depth, as a share of the footprint's depth."""
WING_WIDTH_PERMILLE = (300, 400)
TOWER_TYPES = ("walkup", "apartment")
TOWER_CHANCE = (1, 3)
TOWER_SIDE_MM = (6_000, 7_500)
TOWER_CAPS = {"classic": "dome", "mixed": "pyramid", "modern": "flat"}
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
        return [{"rect": list(footprint), "z": [0, floors * floor_height], "floors": floors,
                 "part": "body"}]  # fmt: skip
    lower = stream.between(floors // 2, floors - 3)
    share = stream.between(*TIER_INSET_PERMILLE)
    dx, dy = width(footprint) * share // 1000, height(footprint) * share // 1000
    top = (footprint[0] + dx, footprint[1] + dy, footprint[2] - dx, footprint[3] - dy)
    split = lower * floor_height
    return [
        {"rect": list(footprint), "z": [0, split], "floors": lower, "part": "body"},
        {"rect": list(top), "z": [split, floors * floor_height], "floors": floors - lower,
         "part": "setback"},
    ]  # fmt: skip


def _roof_props(top: Rect, stream: Stream, keep_out: list[Rect]) -> list[list]:
    """A few props on free spots of a coarse grid inside the roof, clear of `keep_out`."""
    i = ROOF_PROP_INSET_MM
    spots = [
        (x, y)
        for x in range(top[0] + i, top[2] - i + 1, ROOF_PROP_STEP_MM)
        for y in range(top[1] + i, top[3] - i + 1, ROOF_PROP_STEP_MM)
        if not any(r[0] - i <= x <= r[2] + i and r[1] - i <= y <= r[3] + i for r in keep_out)
    ]
    count = min(len(spots), stream.between(*ROOF_PROP_COUNT))
    return [[_pick(stream, ROOF_PROPS), x, y] for x, y in stream.shuffled(spots)[:count]]


def _share(stream: Stream, length: int, permille: tuple[int, int]) -> int:
    """`length` times a drawn share, rounded down to whole decimetres."""
    return length * stream.between(*permille) // 1000 // 100 * 100


def _wings(footprint: Rect, fronts: list[str], kind: str, floors: int, floor_height: int,
           stream: Stream) -> tuple[str, list[dict[str, Any]]]:  # fmt: skip
    """An L or U plan: a bar along the street and one or two wings back towards the side
    that faces no street, around a small yard. Returns the plan and the volumes."""
    x0, y0, x1, y1 = footprint
    backs = [side for side in "nsew" if side not in fronts]
    if kind not in WING_TYPES or not backs or min(x1 - x0, y1 - y0) < WING_MIN_SIDE_MM:
        return "bar", []
    plan = _pick(stream.fork("plan"), PLANS)
    if plan == "bar":
        return plan, []
    back = backs[0]
    across = (y1 - y0) if back in "ns" else (x1 - x0)
    along = (x1 - x0) if back in "ns" else (y1 - y0)
    depth = max(MIN_SIDE_MM, _share(stream.fork("depth"), across, WING_DEPTH_PERMILLE))
    width = max(MIN_SIDE_MM, _share(stream.fork("width"), along, WING_WIDTH_PERMILLE))
    bar = {"n": (x0, y0, x1, y0 + depth), "s": (x0, y1 - depth, x1, y1),
           "e": (x0, y0, x0 + depth, y1), "w": (x1 - depth, y0, x1, y1)}[back]  # fmt: skip
    wings = {
        "n": [("w", (x0, y0 + depth, x0 + width, y1)), ("e", (x1 - width, y0 + depth, x1, y1))],
        "s": [("w", (x0, y0, x0 + width, y1 - depth)), ("e", (x1 - width, y0, x1, y1 - depth))],
        "e": [("s", (x0 + depth, y0, x1, y0 + width)), ("n", (x0 + depth, y1 - width, x1, y1))],
        "w": [("s", (x0, y0, x1 - depth, y0 + width)), ("n", (x0, y1 - width, x1 - depth, y1))],
    }[back]
    if plan == "L":
        # One wing, on a street side when there is one, so corner buildings wrap the corner.
        on_street = [w for w in wings if w[0] in fronts]
        wings = [on_street[0] if on_street else wings[stream.fork("side").below(2)]]
    volumes = [{"rect": list(bar), "z": [0, floors * floor_height], "floors": floors,
                "part": "body"}]  # fmt: skip
    for k, (_, rect) in enumerate(wings):
        lower = max(2, floors - stream.fork(f"wing{k}").between(0, 2))
        volumes.append({"rect": list(rect), "z": [0, lower * floor_height], "floors": lower,
                        "part": "wing"})  # fmt: skip
    return plan, volumes


def _corner_tower(fronts: list[str], top: dict[str, Any], kind: str, floor_height: int,
                  stream: Stream) -> dict[str, Any] | None:  # fmt: skip
    """A square tower one or two floors above the roof, on a street corner of the body."""
    corners = {("s", "w"): "sw", ("s", "e"): "se", ("n", "e"): "ne", ("n", "w"): "nw"}
    found = [c for (a, b), c in corners.items() if a in fronts and b in fronts]
    if kind not in TOWER_TYPES or not found or not stream.fork("tower").chance(*TOWER_CHANCE):
        return None
    corner = found[stream.fork("tower-corner").below(len(found))]
    side = stream.fork("tower-size").between(*TOWER_SIDE_MM) // 100 * 100
    x0, y0, x1, y1 = top["rect"]
    if min(x1 - x0, y1 - y0) < 2 * side:
        return None
    x = x0 if "w" in corner else x1 - side
    y = y0 if "s" in corner else y1 - side
    extra = stream.fork("tower-floors").between(1, 2)
    z = top["z"][1]
    return {"rect": [x, y, x + side, y + side], "z": [z, z + extra * floor_height],
            "floors": extra, "part": "tower"}  # fmt: skip


def _roof_use(top: Rect, keep_out: list[Rect], architecture: str, stream: Stream):
    """Something to do on a flat roof, on one half of it, away from a corner tower."""
    kind = _pick(stream.fork("kind"), ROOF_USES[architecture])
    if kind == "none":
        return None
    x0, y0, x1, y1 = top
    i = ROOF_USE_INSET_MM
    if x1 - x0 >= y1 - y0:
        mid = (x0 + x1) // 2
        halves = [(x0 + i, y0 + i, mid - i // 2, y1 - i), (mid + i // 2, y0 + i, x1 - i, y1 - i)]
    else:
        mid = (y0 + y1) // 2
        halves = [(x0 + i, y0 + i, x1 - i, mid - i // 2), (x0 + i, mid + i // 2, x1 - i, y1 - i)]
    free = [h for h in halves
            if min(h[2] - h[0], h[3] - h[1]) >= ROOF_USE_MIN_MM
            and not any(overlaps(h, k) for k in keep_out)]  # fmt: skip
    if not free:
        return None
    return {"kind": kind, "rect": list(free[stream.fork("half").below(len(free))])}


def _special(kind: str, lot: Rect, block: Rect | None, ring: int, colour: int,
             palette: dict[str, Any], stream: Stream, scale: int,
             fronts: list[str] | None = None) -> dict[str, Any]:  # fmt: skip
    """A skyscraper or a civic building: one volume the builder shapes whole. A skyscraper
    stands on the largest square of its footprint; its `shape` is massing, from the block."""
    floor_range, centre_range, floor_height, setback, bay = TYPES[kind]
    floors = stream.fork("floors").between(*(centre_range if ring == 0 else floor_range))
    floors += FLOOR_BONUS[kind][scale]
    fronts = fronts if fronts is not None else front_sides(lot, block)
    footprint = _footprint(lot, fronts, setback, lot == block)
    rect = footprint
    shape = None
    if kind == "skyscraper":
        shape = _pick(stream.fork("shape"), SKYSCRAPER_SHAPES)
        x0, y0, x1, y1 = footprint
        side = min(x1 - x0, y1 - y0)
        cx, cy = (x0 + x1) // 2, (y0 + y1) // 2
        rect = (cx - side // 2, cy - side // 2, cx - side // 2 + side, cy - side // 2 + side)
    return {
        "type": kind,
        "floors": floors,
        "floor_height": floor_height,
        "fronts": fronts,
        "footprint": list(footprint),
        "plan": "bar",
        "tiers": [
            {"rect": list(rect), "z": [0, floors * floor_height], "floors": floors, "part": "body"}
        ],  # fmt: skip
        "colour": colour,
        "accent": stream.fork("accent").below(len(palette["accents"])),
        "trim": 0,
        "windows": "curtain" if kind == "skyscraper" else "single",
        "bay": bay,
        "cornice": False,
        "string_course": False,
        "balconies": False,
        "ground": "lobby",
        "awning": None,
        "roof": "special",
        "parapet": False,
        "roof_props": [],
        "roof_use": None,
        "tower_cap": None,
        "facade": "plain",
        "colour2": None,
        "mural": None,
        "shape": shape,
        "lit_seed": stream.fork("lights").below(1 << 32),
    }


def plan_building(
    lot: Rect, lot_id: str, block: Rect | None, ring: int, colour: int, architecture: str,
    palette: dict[str, Any], seed_stream: Stream, scale: int = 0, civic: str | None = None,
    fronts: list[str] | None = None, lot_area: int | None = None,
) -> dict[str, Any]:  # fmt: skip
    """The building on a lot; `civic` forces a church, cinema or theatre. The lot is a
    rectangle of the building's frame; its sides on the `block` rectangle face streets,
    unless `fronts` names them (a lot on a polygonal block, which has no rectangle; then
    `lot_area`, the whole lot's, sizes the building instead of the rectangle's)."""
    stream = seed_stream.fork("building").fork(lot_id)
    style = seed_stream.fork("style").fork(lot_id)
    whole_block = lot == block
    # A lot's own area sizes its building, as long as the rectangle that fits is not much
    # smaller (a long thin rectangle on a big wedge is no place for a tower).
    measure = area(lot) if lot_area is None else min(lot_area, area(lot) * 3 // 2)
    low, scale = scale < 0, max(scale, 0)
    size = "small" if measure < SMALL_LOT_MM2 else "medium" if measure < LARGE_LOT_MM2 else (
        "large_centre" if ring == 0 else "large")  # fmt: skip
    weights = tuple((name, w + OFFICE_PER_SCALE * scale if name == "office" else w)
                    for name, w in TYPE_WEIGHTS[size])  # fmt: skip
    if low:
        weights = tuple(w for w in weights if w[0] != "office")
    elif size in SKYSCRAPER_WEIGHT:
        base, per_scale = SKYSCRAPER_WEIGHT[size]
        if base + per_scale * scale:
            weights += (("skyscraper", base + per_scale * scale),)
    kind = civic or _pick(stream.fork("type"), weights)
    if kind in SPECIAL:
        return _special(kind, lot, block, ring, colour, palette, stream, scale, fronts)
    floor_range, centre_range, floor_height, setback, bay = TYPES[kind]
    floors = stream.fork("floors").between(*(centre_range if ring == 0 else floor_range))
    floors += FLOOR_BONUS[kind][scale]
    fronts = fronts if fronts is not None else front_sides(lot, block)
    footprint = _footprint(lot, fronts, setback, whole_block)
    plan, tiers = _wings(footprint, fronts, kind, floors, floor_height, stream.fork("wings"))
    if not tiers:
        tiers = _tiers(footprint, floors, floor_height, kind, stream.fork("tiers"))
    stack = [t for t in tiers if t["part"] in ("body", "setback")]
    top = tuple(stack[-1]["rect"])
    tower = _corner_tower(fronts, stack[-1], kind, floor_height, stream)
    if tower:
        tiers.append(tower)

    cornice, string_course, balconies, shop = ORNAMENT[kind]
    bonus = CLASSIC_BONUS[architecture]
    if kind == "rowhouse":
        roof = "gable" if _percent(style.fork("roof"), GABLE[architecture]) else "flat"
    elif kind in ("walkup", "apartment"):
        roof = _pick(style.fork("roof"), ROOFS[architecture])
    else:
        roof = "flat"
    ground = "shop" if _percent(stream.fork("ground"), shop) else (
        "door" if kind == "rowhouse" else "lobby")  # fmt: skip
    keep_out = [tuple(tower["rect"])] if tower else []
    roof_use = None
    if roof == "flat":
        roof_use = _roof_use(top, keep_out, architecture, style.fork("roof-use"))
    if roof_use:
        keep_out.append(tuple(roof_use["rect"]))
    facade = _pick(style.fork("facade"), FACADES)
    walls = len(palette["walls"])
    back_walls = [side for side in "senw" if side not in fronts]
    if facade == "mural" and not back_walls:
        facade = "plain"
    accents = len(palette["accents"])
    return {
        "type": kind,
        "floors": floors,
        "floor_height": floor_height,
        "fronts": fronts,
        "footprint": list(footprint),
        "plan": plan,
        "tiers": tiers,
        "colour": colour,
        "accent": stream.fork("accent").below(accents),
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
        "roof_props": _roof_props(top, stream.fork("roof-props"), keep_out)
        if roof == "flat"
        else [],
        "roof_use": roof_use,
        "tower_cap": TOWER_CAPS[architecture] if tower else None,
        "facade": facade,
        "colour2": (colour + 1 + style.fork("colour2").below(walls - 1)) % walls
        if facade == "two_tone"
        else None,
        "mural": {
            "side": style.fork("mural-side").choice(back_walls),
            "accents": style.fork("mural-paints").shuffled(range(accents))[:2],
        }
        if facade == "mural"
        else None,
        "shape": None,
        "lit_seed": stream.fork("lights").below(1 << 32),
    }


POLYGON_TYPES = {
    "small": (("walkup", 55), ("shop", 45)),
    "medium": (("walkup", 40), ("apartment", 35), ("shop", 25)),
    "large": (("apartment", 55), ("office", 45)),
}
"""Buildings that fill an odd lot: no rowhouses, towers or wings."""
POLYGON_ROOFS = {"classic": (("flat", 80), ("garden", 20)),
                 "mixed": (("flat", 65), ("garden", 35)),
                 "modern": (("flat", 60), ("garden", 40))}  # fmt: skip
PROW_CUT_MM = 2_500
PROW_PERMILLE = 500
"""Corners sharper than 60 degrees are cut back into a blunt prow."""
SETBACK_MM = (2_500, 4_000)
FRONT_INSET_MM = 50
"""Street fronts stand 5 cm back, so rounding never pushes a corner out of the lot."""
FRONT_SLIVER_MM = 2


def _edges_of(poly):
    return list(zip(poly, list(poly[1:]) + [poly[0]], strict=True))


def polygon_footprint(lot, fronts: list[bool]):
    """The lot inset by the party gap on its sides off the street, with its sharp
    corners blunted; and which of its edges face the street. None if nothing fits."""
    inset = inset_edges(lot, [FRONT_INSET_MM if f else PARTY_GAP_MM for f in fronts])
    if inset is None:
        return None
    street = [e for e, f in zip(_edges_of(inset), fronts, strict=True) if f]
    blunt = chamfer(inset, PROW_CUT_MM, PROW_PERMILLE)
    faces = [any(segment_point_at_most(a, b, p, FRONT_SLIVER_MM)
                 and segment_point_at_most(a, b, q, FRONT_SLIVER_MM) for a, b in street)
             for p, q in _edges_of(blunt)]  # fmt: skip
    return blunt, [k for k, f in enumerate(faces) if f]


def _polygon_roof_props(top, stream: Stream) -> list[list]:
    """Props on free spots of a coarse grid, at least ROOF_PROP_INSET inside the roof."""
    x0, y0, x1, y1 = poly_bbox(top)
    i = ROOF_PROP_INSET_MM
    edges = _edges_of(top)
    spots = [(x, y) for x in range(x0 + i, x1 - i + 1, ROOF_PROP_STEP_MM)
             for y in range(y0 + i, y1 - i + 1, ROOF_PROP_STEP_MM)
             if contains_point(top, (x, y), strict=True)
             and not any(segment_point_within(a, b, (x, y), i) for a, b in edges)]  # fmt: skip
    count = min(len(spots), stream.between(*ROOF_PROP_COUNT))
    return [[_pick(stream, ROOF_PROPS), x, y] for x, y in stream.shuffled(spots)[:count]]


def curved_front_footprint(lot, fronts: list[bool], frame: dict, rect) -> tuple | None:
    """A building squared off on three sides by the lot's rectangle (in its frame), whose
    street front follows the lot (along a curved street); and its edges on the street."""
    inset = inset_edges(lot, [FRONT_INSET_MM if f else PARTY_GAP_MM for f in fronts])
    if inset is None:
        return None
    outline = front_on_rect(inset, frame, rect)
    if outline is None or not polygon_within(lot, outline):
        return None
    street = [e for e, f in zip(_edges_of(lot), fronts, strict=True) if f]
    reach = FRONT_INSET_MM + FRONT_SLIVER_MM
    faces = [any(segment_point_at_most(a, b, p, reach) and segment_point_at_most(a, b, q, reach)
                 for a, b in street) for p, q in _edges_of(outline)]  # fmt: skip
    if not any(faces):
        return None
    return outline, [k for k, f in enumerate(faces) if f]


def plan_polygon_building(
    lot, fronts: list[bool], lot_id: str, ring: int, colour: int, architecture: str,
    palette: dict[str, Any], seed_stream: Stream, scale: int = 0, shaped=None,
) -> dict[str, Any] | None:  # fmt: skip
    """A building whose footprint is a polygon: the lot inset 0.6 m off the street and
    blunted at sharp corners (a wedge, a flatiron), or `shaped`, a (footprint, fronts)
    already made (a curved front). Its fronts are the indices of the footprint's edges on
    the street."""
    found = shaped or polygon_footprint(lot, fronts)
    if found is None:
        return None
    footprint, front_edges = found
    stream = seed_stream.fork("building").fork(lot_id)
    style = seed_stream.fork("style").fork(lot_id)
    lot_area = area2(lot) // 2
    low, scale = scale < 0, max(scale, 0)
    size = "small" if lot_area < SMALL_LOT_MM2 else "medium" if lot_area < LARGE_LOT_MM2 else (
        "large")  # fmt: skip
    weights = tuple((name, w + OFFICE_PER_SCALE * scale if name == "office" else w)
                    for name, w in POLYGON_TYPES[size]
                    if not (low and name == "office"))  # fmt: skip
    kind = _pick(stream.fork("type"), weights)
    floor_range, centre_range, floor_height, _, bay = TYPES[kind]
    floors = stream.fork("floors").between(*(centre_range if ring == 0 else floor_range))
    floors += FLOOR_BONUS[kind][scale]
    tiers = [{"polygon": [list(p) for p in footprint], "z": [0, floors * floor_height],
              "floors": floors, "part": "body"}]  # fmt: skip
    top = footprint
    if kind == "office" and floors >= 9 and stream.fork("tiers").chance(1, 2):
        lower = stream.fork("tier-floors").between(floors // 2, floors - 3)
        upper = inset_edges(footprint, [stream.fork("setback").between(*SETBACK_MM)]
                            * len(footprint))  # fmt: skip
        if upper is not None:
            split = lower * floor_height
            tiers = [{"polygon": [list(p) for p in footprint], "z": [0, split], "floors": lower,
                      "part": "body"},
                     {"polygon": [list(p) for p in upper], "z": [split, floors * floor_height],
                      "floors": floors - lower, "part": "setback"}]  # fmt: skip
            top = upper
    cornice, string_course, balconies, shop = ORNAMENT[kind]
    bonus = CLASSIC_BONUS[architecture]
    roof = _pick(style.fork("roof"), POLYGON_ROOFS[architecture]) if kind != "office" else "flat"
    ground = "shop" if _percent(stream.fork("ground"), shop) else "lobby"
    facade = _pick(style.fork("facade"), FACADES)
    facade = "plain" if facade == "mural" else facade
    walls = len(palette["walls"])
    accents = len(palette["accents"])
    return {
        "type": kind,
        "floors": floors,
        "floor_height": floor_height,
        "fronts": front_edges,
        "footprint": [list(p) for p in footprint],
        "plan": "polygon",
        "tiers": tiers,
        "frame": {"origin": [0, 0], "heading": 0},
        "colour": colour,
        "accent": stream.fork("accent").below(accents),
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
        "roof_props": _polygon_roof_props(top, stream.fork("roof-props")) if roof == "flat" else [],
        "roof_use": None,
        "tower_cap": None,
        "facade": facade,
        "colour2": (colour + 1 + style.fork("colour2").below(walls - 1)) % walls
        if facade == "two_tone"
        else None,
        "mural": None,
        "shape": None,
        "lit_seed": stream.fork("lights").below(1 << 32),
    }
