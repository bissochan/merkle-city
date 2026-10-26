"""The ancient Rome style's dressing (docs/plan-format.md, "Styles").

Every building becomes Roman: insulae of three to five floors with shops and tiled hip
roofs, domus round an open atrium, temples on podiums, round tholoi, baths and basilicas.
Walls with gates ring the city on its dry sides, and an aqueduct strides in across the
countryside. Everything is drawn from the root, per lot.
"""

from typing import Any

from merkle_city.core.geometry import Rect, overlaps
from merkle_city.core.lots import inscribed_rect
from merkle_city.core.poly import as_rect, rect_polygon
from merkle_city.core.river import BANK_MM, point_near, polygon_near
from merkle_city.core.rng import Stream
from merkle_city.core.water import Water

ROMAN_MAJOR = (("amphitheatre", 30), ("grand_temple", 25), ("triumphal_arch", 15),
               ("colonnade", 15), ("column", 15))  # fmt: skip
ROMAN_MINOR = (("villa", 60), ("tholos", 40))
INSULA_FLOORS = (4, 4)
"""Masonry floors of an insula; 1–2 ramshackle wooden floors are piled on top."""
RICKETY = (1, 2)
INSULA_BAY_MM = 4_200
"""Wide bays: few, small windows on an insula's plastered walls."""
INSULA_FLOOR_MM = 3_200
DOMUS_FLOOR_MM = 3_600
CIVIC = {"church": "temple", "cinema": "baths", "theatre": "basilica", "skyscraper": "basilica"}
MIX = {
    "office": (("temple", 45), ("domus", 20), ("basilica", 15), ("baths", 10), ("insula", 10)),
    "apartment": (("domus", 45), ("insula", 25), ("temple", 20), ("tholos", 10)),
    "small": (("domus", 60), ("insula", 25), ("tholos", 15)),
}  # fmt: skip
"""What a Roman lot holds, by the building the plan first drew there: mostly domus and
temples, a few insulae."""
TEMPLES_PER_BLOCK = 2
TEMPLE_MIN_SIDE_MM = 12_000
THOLOS_MIN_SIDE_MM = 9_000
POLYGON_INSET_MM = 300
LOT_INSET_MM = 300
"""A Roman building fills its lot, keeping only a narrow gap to its neighbours."""
"""How far a building on an odd lot keeps in from the lot's largest rectangle."""
WALL_MARGIN_MM = 6_000
"""How far out from the city's edge the walls run."""
WALL_MM = 2_400
GATE_MM = 12_000
AQUEDUCT_CHANCE = (5, 6)
AQUEDUCT_MM = 3_000
TOMB_STEP_MM = 16_000
TOMB_OFFSET_MM = 7_500
TOMB_CLEAR_MM = 3_000
TOMBS = 3
"""Kinds by the roads outside the gates: a tomb under a pyramid, a round mausoleum, a
cypress."""
AQUEDUCT_HEIGHT_MM = (9_000, 12_000)


def dress_rome(entries: list[dict[str, Any]], root: bytes, walls: int,
               river=None) -> None:  # fmt: skip
    """Make every building Roman (`roman`: insula, domus, temple, tholos, baths or
    basilica) on one rectangle of its lot; `walls` colours in the palette."""
    stream = Stream(root, "rome")
    for entry in entries:
        fill_gardens(entry, river)
        temples = 0
        for lot in entry["lots"]:
            if lot["use"] != "build":
                continue
            s = stream.fork(lot["id"])
            b = lot["building"]
            rect = lot_rect(lot, b, CIVIC)
            if rect is None:
                # No room for a Roman building: the lot stays a garden.
                lot["use"] = "garden"
                del lot["building"]
                continue
            side = min(rect[2] - rect[0], rect[3] - rect[1])
            kind = b["type"]
            if kind in CIVIC:
                roman = CIVIC[kind]
            else:
                table = MIX.get(kind, MIX["small"])
                roman = table[s.fork("kind").weighted_index([w for _, w in table])][0]
                if roman == "temple" and (side < TEMPLE_MIN_SIDE_MM
                                          or temples >= TEMPLES_PER_BLOCK):  # fmt: skip
                    roman = "domus"
                if roman == "tholos" and side < THOLOS_MIN_SIDE_MM:
                    roman = "domus"
            temples += roman == "temple"
            if roman == "insula":
                floors = s.fork("floors").between(*INSULA_FLOORS)
                height = INSULA_FLOOR_MM
            elif roman == "domus":
                floors, height = s.fork("floors").between(1, 2), DOMUS_FLOOR_MM
            else:
                floors, height = 1, s.fork("height").between(8_000, 14_000)
            b.update({
                "roman": roman, "type": kind if kind in ("rowhouse", "walkup", "apartment",
                                                         "office", "shop") else "walkup",
                "plan": "bar", "floors": floors, "floor_height": height, "footprint": rect,
                "tiers": [{"rect": rect, "z": [0, floors * height], "floors": floors,
                           "part": "body"}],
                "roof": "flat" if roman == "insula" else "hip", "parapet": False,
                "roof_props": [], "roof_use": None,
                "cornice": False, "string_course": False, "facade": "plain",
                "colour2": None, "mural": None, "tower_cap": None, "windows": "single",
                "ground": "shop" if roman == "insula" and s.fork("shops").chance(2, 3)
                else "door",
                "awning": "striped" if roman == "insula" else None,
                "balconies": roman == "insula" and s.fork("balconies").chance(1, 2),
                "colour": s.fork("paint").below(walls), "shape": None, "bay": INSULA_BAY_MM,
                "rickety": s.fork("rickety").between(*RICKETY) if roman == "insula" else 0,
            })  # fmt: skip


def fill_gardens(entry: dict[str, Any], river=None) -> None:
    """Gardens left between buildings, off the river's bank, get a house of their own,
    like their neighbours."""
    built = [lot for lot in entry["lots"] if lot["use"] == "build"]
    for lot in entry["lots"]:
        rect = as_rect([tuple(p) for p in lot["polygon"]])
        wet = rect and river is not None and polygon_near(river, rect_polygon(rect), BANK_MM)
        if lot["use"] == "garden" and built and rect and not wet:
            lot["use"] = "build"
            lot["building"] = {
                **built[0]["building"],
                "type": "rowhouse",
                "plan": "bar",
                "frame": {"origin": [0, 0], "heading": 0},
                "fronts": ["s", "e", "n", "w"],
                "footprint": list(rect),
            }


def lot_rect(lot: dict[str, Any], b: dict[str, Any], civic) -> list[int] | None:
    """The rectangle a styled building fills: its rectangular lot 0.3 m in, an odd lot's
    largest rectangle (the building then square to the plan), else its footprint; None
    when it is too small or cannot be placed."""
    if b["plan"] == "polygon" or b["type"] in civic:
        found = inscribed_rect([tuple(p) for p in lot["polygon"]])
        if found is None:
            return None
        x0, y0, x1, y1 = found
        i = POLYGON_INSET_MM
        rect = [x0 + i, y0 + i, x1 - i, y1 - i]
        if b["plan"] == "polygon":
            b["frame"] = {"origin": [0, 0], "heading": 0}
            b["fronts"] = ["s", "e", "n", "w"]
        elif b["frame"]["heading"] != 0 or b["frame"]["origin"] != [0, 0]:
            return None
    elif b["frame"]["heading"] == 0 and b["frame"]["origin"] == [0, 0] and as_rect(
            [tuple(p) for p in lot["polygon"]]):  # fmt: skip
        x0, y0, x1, y1 = as_rect([tuple(p) for p in lot["polygon"]])
        i = LOT_INSET_MM
        rect = [x0 + i, y0 + i, x1 - i, y1 - i]
    else:
        rect = list(b["footprint"])
    if rect[2] - rect[0] < 4_000 or rect[3] - rect[1] < 4_000:
        return None
    return rect


def plan_walls(city: Rect, site: Rect, roads: list[Rect], water: Water,
               blocked: list[Rect]) -> list[list[int]]:  # fmt: skip
    """Walls along the city's dry sides, `WALL_MARGIN_MM` out, as rectangles; a gate gap
    wherever a country road leaves, and no wall over water or the slab's edge."""
    x0, y0, x1, y1 = (city[0] - WALL_MARGIN_MM, city[1] - WALL_MARGIN_MM,
                      city[2] + WALL_MARGIN_MM, city[3] + WALL_MARGIN_MM)  # fmt: skip
    w = WALL_MM
    sides = [(x0 - w, y0 - w, x1 + w, y0), (x0 - w, y1, x1 + w, y1 + w),
             (x0 - w, y0, x0, y1), (x1, y0, x1 + w, y1)]  # fmt: skip
    pieces = []
    for side in sides:
        along_x = side[2] - side[0] > side[3] - side[1]
        cuts = []
        for r in roads + blocked:
            if overlaps(side, r):
                lo, hi = (r[0], r[2]) if along_x else (r[1], r[3])
                cuts.append((lo - GATE_MM // 4, hi + GATE_MM // 4))
        start, end = (side[0], side[2]) if along_x else (side[1], side[3])
        for lo, hi in sorted(cuts) + [(end, end)]:
            if lo - start >= 6_000:
                piece = ((start, side[1], lo, side[3]) if along_x
                         else (side[0], start, side[2], lo))  # fmt: skip
                if (site[0] <= piece[0] and site[1] <= piece[1] and piece[2] <= site[2]
                        and piece[3] <= site[3]):  # fmt: skip
                    pieces.append(list(piece))
            start = max(start, hi)
    return pieces


def plan_aqueduct(city: Rect, site: Rect, taken: list[Rect], water: Water,
                  root: bytes) -> dict[str, Any] | None:  # fmt: skip
    """An aqueduct straight in from the slab's edge to the walls, on a dry side, clear of
    the countryside's landmarks and water: `{rect, axis, height}`."""
    stream = Stream(root, "aqueduct")
    if not stream.fork("exists").chance(*AQUEDUCT_CHANCE):
        return None
    m = WALL_MARGIN_MM + WALL_MM
    x0, y0, x1, y1 = city
    half = AQUEDUCT_MM // 2
    options = []
    for k, side in enumerate(("south", "north", "west", "east")):
        s = stream.fork(side)
        if side in ("south", "north"):
            x = s.between(x0 + 20_000, x1 - 20_000) if x1 - x0 > 40_000 else (x0 + x1) // 2
            rect = ((x - half, site[1], x + half, y0 - m) if side == "south"
                    else (x - half, y1 + m, x + half, site[3]))  # fmt: skip
            axis = "y"
        else:
            y = s.between(y0 + 20_000, y1 - 20_000) if y1 - y0 > 40_000 else (y0 + y1) // 2
            rect = ((site[0], y - half, x0 - m, y + half) if side == "west"
                    else (x1 + m, y - half, site[2], y + half))  # fmt: skip
            axis = "x"
        if rect[2] - rect[0] < 6_000 or rect[3] - rect[1] < 6_000 and axis == "y":
            continue
        if any(overlaps(rect, t) for t in taken):
            continue
        if water.kind == "sea" and water.side == side:
            continue
        options.append((k, rect, axis))
    if not options:
        return None
    _, rect, axis = stream.fork("side").choice(options)
    return {"rect": list(rect), "axis": axis,
            "height": stream.fork("height").between(*AQUEDUCT_HEIGHT_MM)}  # fmt: skip


def plan_tombs(roads: list[dict[str, Any]], site: Rect, city: Rect, taken: list[Rect],
               water: Water, root: bytes) -> list[list[int]]:  # fmt: skip
    """Tombs, mausolea and cypresses along both sides of the roads outside the walls, like
    the Appian Way: `[x, y, kind]`, clear of anything taken, the water and the city."""
    stream = Stream(root, "tombs")
    m = WALL_MARGIN_MM + WALL_MM + 4_000
    town = (city[0] - m, city[1] - m, city[2] + m, city[3] + m)
    blocked = list(taken) + [town]
    items = []
    for k, road in enumerate(roads):
        (ax, ay), (bx, by) = road["points"][0], road["points"][-1]
        length = max(1, int(((bx - ax) ** 2 + (by - ay) ** 2) ** 0.5))
        dx, dy = (bx - ax) / length, (by - ay) / length
        along = TOMB_STEP_MM // 2
        while along < length:
            for side in (-1, 1):
                x = int(ax + dx * along - dy * side * TOMB_OFFSET_MM)
                y = int(ay + dy * along + dx * side * TOMB_OFFSET_MM)
                c = TOMB_CLEAR_MM
                spot = (x - c, y - c, x + c, y + c)
                if not (site[0] < spot[0] and site[1] < spot[1] and spot[2] < site[2]
                        and spot[3] < site[3]):  # fmt: skip
                    continue
                if any(overlaps(spot, b) for b in blocked):
                    continue
                if water.river and point_near(water.river, (x, y), 8_000):
                    continue
                items.append([x, y, stream.fork(f"{k}/{along}/{side}").below(TOMBS)])
            along += TOMB_STEP_MM
    return items
