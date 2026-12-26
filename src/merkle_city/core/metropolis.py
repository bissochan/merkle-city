"""The metropolis style's dressing (docs/plan-format.md, "Styles").

A forest of glass towers, each of a recognisable shape, rising from podiums among
historic brick and stucco walkups with water tanks; heliports on tall flat roofs and
surface car parks on some small lots. Everything is drawn per lot from the root.
"""

from typing import Any

from merkle_city.core.buildings import TYPES
from merkle_city.core.lots import inscribed_rect
from merkle_city.core.poly import as_rect
from merkle_city.core.rng import Stream

TOWER_SHAPES = (("tubes", 12), ("rings", 10), ("bullet", 10), ("sail", 10), ("taipei", 8),
                ("deco", 12), ("oneworld", 12), ("dome", 8), ("fins", 10),
                ("pyramid", 8))  # fmt: skip
"""Willis-like stacked tubes, stacked cylinders, a gherkin, a tapering sail, flared
Taipei segments, art deco setbacks with a spire, a square base chamfered to an octagon,
a domed tower, a glass box with light fins, an extended pyramid."""
PROMOTE_TYPES = ("office", "apartment", "walkup")
PROMOTE_CHANCE = (3, 4)
"""Chance that an office, apartment or walkup block on a roomy lot becomes a tower."""
PROMOTE_MIN_SIDE_MM = 13_000
TOWER_INSET_MM = 1_500
"""How far a tower on an odd lot keeps in from the lot's largest square."""
TOWER_FLOORS = (24, 42)
PODIUM_CHANCE = (2, 3)
HISTORIC_TYPES = ("rowhouse", "walkup", "apartment", "shop")
HISTORIC_CHANCE = (1, 3)
HISTORIC_MAX_FLOORS = 8
HISTORIC_WALLS = 4
"""The palette's first walls are brick, terracotta, pastel pink and beige stucco."""
HELIPORT_CHANCE = (1, 3)
HELIPORT_MIN_TOP_MM = 36_000
HELICOPTER_CHANCE = (1, 2)
PARKING_TYPES = ("shop", "rowhouse")
PARKING_CHANCE = (1, 4)
STALL_MM = (2_600, 5_200)
"""Width and depth of a parking stall."""
PARKED_CHANCE = (3, 4)


def dress_metropolis(entries: list[dict[str, Any]], root: bytes, paints: int,
                     low: frozenset = frozenset()) -> None:  # fmt: skip
    """Towers (none in the `low` blocks), historic walkups, heliports and car parks;
    `paints` vehicle colours."""
    stream = Stream(root, "metropolis")
    floor_height = TYPES["skyscraper"][2]
    for entry in entries:
        for lot in entry["lots"]:
            if lot["use"] != "build":
                continue
            s = stream.fork(lot["id"])
            building = lot["building"]
            kind = building["type"]
            rect = as_rect([tuple(p) for p in lot["polygon"]])
            if kind in PARKING_TYPES and rect and s.fork("parking").chance(*PARKING_CHANCE):
                lot["use"] = "parking"
                lot["cars"] = _stalls(rect, s.fork("cars"), paints)
                del lot["building"]
                continue
            if kind in PROMOTE_TYPES and entry["index"] not in low:
                if building["plan"] == "polygon":
                    # An odd lot: the tower stands square to the plan on its largest square.
                    square = inscribed_rect([tuple(p) for p in lot["polygon"]], square=True)
                    x0, y0, x1, y1 = square or (0, 0, 0, 0)
                    x0, y0, x1, y1 = (x0 + TOWER_INSET_MM, y0 + TOWER_INSET_MM,
                                      x1 - TOWER_INSET_MM, y1 - TOWER_INSET_MM)  # fmt: skip
                else:
                    x0, y0, x1, y1 = building["footprint"]
                side = min(x1 - x0, y1 - y0)
                if side >= PROMOTE_MIN_SIDE_MM and s.fork("promote").chance(*PROMOTE_CHANCE):
                    if building["plan"] == "polygon":
                        building["frame"] = {"origin": [0, 0], "heading": 0}
                        building["footprint"] = [x0, y0, x1, y1]
                    cx, cy = (x0 + x1) // 2, (y0 + y1) // 2
                    floors = s.fork("floors").between(*TOWER_FLOORS)
                    square = [cx - side // 2, cy - side // 2, cx - side // 2 + side,
                              cy - side // 2 + side]  # fmt: skip
                    building.update({
                        "type": "skyscraper", "plan": "bar", "floors": floors,
                        "floor_height": floor_height, "windows": "curtain",
                        "tiers": [{"rect": square, "z": [0, floors * floor_height],
                                   "floors": floors, "part": "body"}],
                        "ground": "lobby", "roof": "special", "roof_props": [],
                        "roof_use": None, "balconies": False, "cornice": False,
                        "string_course": False, "facade": "plain", "colour2": None,
                        "mural": None, "awning": None, "tower_cap": None, "trim": 0,
                    })  # fmt: skip
                    kind = "skyscraper"
            if kind == "skyscraper":
                building["shape"] = _pick(s.fork("shape"), TOWER_SHAPES)
                building["podium"] = s.fork("podium").chance(*PODIUM_CHANCE)
                continue
            top = max(tier["z"][1] for tier in building["tiers"])
            if (kind in HISTORIC_TYPES and top <= HISTORIC_MAX_FLOORS * building["floor_height"]
                    and s.fork("historic").chance(*HISTORIC_CHANCE)):  # fmt: skip
                building["historic"] = True
                building["colour"] = s.fork("brick").below(HISTORIC_WALLS)
                building["cornice"] = True
                continue
            if (kind in ("office", "apartment") and building["roof"] == "flat"
                    and top >= HELIPORT_MIN_TOP_MM
                    and s.fork("heliport").chance(*HELIPORT_CHANCE)):  # fmt: skip
                building["heliport"] = {"helicopter": s.fork("heli").chance(*HELICOPTER_CHANCE)}
                building["roof_props"] = []
                building["roof_use"] = None


def _pick(stream: Stream, table) -> str:
    return table[stream.weighted_index([w for _, w in table])][0]


def _stalls(rect, s: Stream, paints: int) -> list[list[int]]:
    """Two rows of stalls along the lot's longer side, facing an aisle between them:
    `[x, y, heading, paint]` for each parked car."""
    x0, y0, x1, y1 = rect
    width, depth = STALL_MM
    along_x = x1 - x0 >= y1 - y0
    length = (x1 - x0) if along_x else (y1 - y0)
    span = (y1 - y0) if along_x else (x1 - x0)
    if span < 2 * depth + 4_000:
        return []
    cars = []
    count = (length - 1_000) // width
    start = (x0 if along_x else y0) + (length - count * width) // 2
    low = (y0 if along_x else x0) + 500 + depth // 2
    high = (y1 if along_x else x1) - 500 - depth // 2
    for k in range(count):
        u = start + k * width + width // 2
        for row, (v, heading) in enumerate(((low, 90 if along_x else 0),
                                            (high, 270 if along_x else 180))):  # fmt: skip
            if not s.fork(f"{k}/{row}").chance(*PARKED_CHANCE):
                continue
            x, y = (u, v) if along_x else (v, u)
            cars.append([x, y, heading, s.fork(f"paint{k}/{row}").below(paints)])
    return cars
