"""The countryside style's dressing (docs/plan-format.md, "Styles").

A small, scattered farming town: wooden houses with porches, red barns with their silos,
a general store and a white chapel, and between them fields, vegetable plots, orchards,
beehives and fenced pens of sheep, pigs and cows. Everything is drawn from the root, per
lot.
"""

from typing import Any

from merkle_city.core.rng import Stream
from merkle_city.core.rome import lot_rect

CIVIC = {"church": "chapel", "cinema": "store", "theatre": "store", "skyscraper": "barn"}
MIX = {
    "office": (("barn", 35), ("field", 25), ("house", 15), ("store", 10), ("pen", 15)),
    "apartment": (("house", 30), ("barn", 20), ("field", 20), ("pen", 15), ("orchard", 15)),
    "small": (("house", 40), ("field", 15), ("pen", 15), ("orchard", 15), ("hives", 10),
              ("store", 5)),
}  # fmt: skip
"""What a farming lot holds, by the building the plan first drew there."""
OPEN = ("field", "pen", "orchard", "hives")
"""Lot uses with no building."""
FLOORS = {"house": (1, 2), "store": (1, 2)}
FLOOR_MM = 3_200
HEIGHT_MM = {"barn": (7_000, 10_000), "chapel": (7_000, 9_000)}
CROPS = 4
HOUSE_MM = {"house": (12_000, 9_000), "store": (14_000, 10_000), "chapel": (18_000, 10_000)}
"""The largest a house, a store or a chapel grows along and across its lot."""
ANIMAL_KINDS = 3
"""Sheep, pigs and cows."""
ANIMAL_SPACING_MM = 3_500
ANIMAL_KEEP = (2, 5)
PEN_INSET_MM = 1_500


def dress_farm(entries: list[dict[str, Any]], root: bytes, walls: int) -> None:
    """Make every lot of the town a farm's: `farm` (house, barn, store or chapel) for a
    building on one rectangle of its lot, else a field, a pen, an orchard or beehives."""
    stream = Stream(root, "farm")
    for entry in entries:
        chapels = 0
        for lot in entry["lots"]:
            if lot["use"] != "build":
                continue
            s = stream.fork(lot["id"])
            b = lot["building"]
            kind = b["type"]
            if kind in CIVIC:
                farm = CIVIC[kind]
            else:
                table = MIX.get(kind, MIX["small"])
                farm = table[s.fork("kind").weighted_index([w for _, w in table])][0]
            if farm == "chapel" and chapels:
                farm = "house"
            rect = None if farm in OPEN else lot_rect(lot, b, CIVIC)
            if farm in OPEN or rect is None:
                open_lot(lot, farm if farm in OPEN else "field", s)
                continue
            chapels += farm == "chapel"
            if farm in HOUSE_MM:
                # A house or a store sits in the middle of its lot, with a yard round it.
                x0, y0, x1, y1 = rect
                w, d = HOUSE_MM[farm]
                if x1 - x0 < y1 - y0:
                    w, d = d, w
                w, d = min(w, x1 - x0), min(d, y1 - y0)
                cx, cy = (x0 + x1) // 2, (y0 + y1) // 2
                rect = [cx - w // 2, cy - d // 2, cx - w // 2 + w, cy - d // 2 + d]
            if farm in FLOORS:
                floors, height = s.fork("floors").between(*FLOORS[farm]), FLOOR_MM
            else:
                floors, height = 1, s.fork("height").between(*HEIGHT_MM[farm])
            b.update({
                "farm": farm, "type": kind if kind in ("rowhouse", "walkup", "apartment",
                                                       "office", "shop") else "walkup",
                "plan": "bar", "floors": floors, "floor_height": height, "footprint": rect,
                "tiers": [{"rect": rect, "z": [0, floors * height], "floors": floors,
                           "part": "body"}],
                "roof": "gable", "parapet": False, "roof_props": [], "roof_use": None,
                "cornice": False, "string_course": False, "facade": "plain",
                "colour2": None, "mural": None, "tower_cap": None, "windows": "single",
                "ground": "shop" if farm == "store" else "door", "awning": None,
                "balconies": False, "colour": s.fork("paint").below(walls), "shape": None,
                "silo": farm == "barn" and s.fork("silo").chance(2, 3),
                "gambrel": farm == "barn" and s.fork("gambrel").chance(1, 2),
            })  # fmt: skip


def open_lot(lot: dict[str, Any], use: str, s: Stream) -> None:
    """A lot without a building: a field of one crop, an orchard, beehives, or a fenced pen
    with animals of one kind grazing in it (`animals` `[x, y, heading, kind]`)."""
    lot["use"] = use
    lot.pop("building", None)
    if use == "field":
        lot["crop"] = s.fork("crop").below(CROPS)
    if use != "pen":
        return
    kind = s.fork("animal").below(ANIMAL_KINDS)
    xs = [p[0] for p in lot["polygon"]]
    ys = [p[1] for p in lot["polygon"]]
    x0, y0 = min(xs) + PEN_INSET_MM, min(ys) + PEN_INSET_MM
    x1, y1 = max(xs) - PEN_INSET_MM, max(ys) - PEN_INSET_MM
    animals = []
    x = x0 + ANIMAL_SPACING_MM // 2
    k = 0
    while x < x1:
        y = y0 + ANIMAL_SPACING_MM // 2
        while y < y1:
            a = s.fork(f"a{k}")
            if a.chance(*ANIMAL_KEEP):
                animals.append([x + a.between(-800, 800), y + a.between(-800, 800),
                                a.below(360), kind])  # fmt: skip
            y += ANIMAL_SPACING_MM
            k += 1
        x += ANIMAL_SPACING_MM
    lot["animals"] = animals
