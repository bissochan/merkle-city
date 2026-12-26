"""The medieval style's dressing (docs/plan-format.md, "Styles").

Every building becomes medieval: half-timbered houses with jettied upper floors and
steep roofs, stone houses, thatched cottages, shops, taverns, smithies, parish churches
with their bell towers and tall civic towers. Walls ring the town with a moat outside
them, and a gallows stands by a road outside the gates.
"""

from typing import Any

from merkle_city.core.geometry import Rect, overlaps
from merkle_city.core.rng import Stream
from merkle_city.core.rome import fill_gardens, lot_rect

CIVIC = {"church": "church", "cinema": "tavern", "theatre": "tower", "skyscraper": "tower"}
MIX = {
    "office": (("timber", 35), ("church", 20), ("tavern", 15), ("tower", 15), ("stone", 15)),
    "apartment": (("timber", 50), ("shop", 20), ("tavern", 10), ("stone", 15), ("tower", 5)),
    "small": (("timber", 35), ("thatch", 30), ("stone", 15), ("shop", 15), ("smithy", 5)),
}  # fmt: skip
"""What a medieval lot holds, by the building the plan first drew there."""
CHURCHES_PER_BLOCK = 1
TOWERS_PER_BLOCK = 1
FLOORS = {"timber": (1, 2), "stone": (1, 1), "thatch": (1, 1), "shop": (1, 2), "tavern": (2, 2),
          "smithy": (1, 1)}  # fmt: skip
"""Small, poor houses: one or two floors."""
FLOOR_MM = 3_000
HEIGHT_MM = {"church": (12_000, 16_000), "tower": (22_000, 32_000),
             "cathedral": (24_000, 30_000)}  # fmt: skip
CATHEDRAL_MM = (18_000, 28_000)
"""The smallest lot a cathedral fits on: its short and long sides."""
CATHEDRAL_CHANCE = (1, 2)
FIELD_CHANCE = (1, 7)
"""Lots inside the town that are fields."""
CROPS = 4
MOAT_MM = 5_000
GALLOWS_CLEAR_MM = 4_000


def dress_medieval(entries: list[dict[str, Any]], root: bytes, walls: int,
                   river=None) -> None:  # fmt: skip
    """Make every building medieval (`medieval`: timber, stone, thatch, shop, tavern, smithy,
    church or tower) on one rectangle of its lot; `walls` colours in the palette."""
    stream = Stream(root, "medieval")
    for entry in entries:
        fill_gardens(entry, river)
        churches = towers = 0
        for lot in entry["lots"]:
            if lot["use"] != "build":
                continue
            s = stream.fork(lot["id"])
            b = lot["building"]
            if b["type"] not in CIVIC and s.fork("field").chance(*FIELD_CHANCE):
                # A field inside the town, in stripes of one crop.
                lot["use"] = "field"
                lot["crop"] = s.fork("crop").below(CROPS)
                del lot["building"]
                continue
            rect = lot_rect(lot, b, CIVIC)
            if rect is None:
                # No room for a medieval building: the lot stays a garden.
                lot["use"] = "garden"
                del lot["building"]
                continue
            side = min(rect[2] - rect[0], rect[3] - rect[1])
            kind = b["type"]
            if kind in CIVIC:
                medieval = CIVIC[kind]
            else:
                table = MIX.get(kind, MIX["small"])
                medieval = table[s.fork("kind").weighted_index([w for _, w in table])][0]
            if medieval == "church" and (churches >= CHURCHES_PER_BLOCK or side < 12_000):
                medieval = "timber"
            if medieval == "tower" and (towers >= TOWERS_PER_BLOCK or side < 7_000):
                medieval = "timber"
            churches += medieval == "church"
            towers += medieval == "tower"
            if medieval in FLOORS:
                floors = s.fork("floors").between(*FLOORS[medieval])
                height = FLOOR_MM
            else:
                floors, height = 1, s.fork("height").between(*HEIGHT_MM[medieval])
            b.update({
                "medieval": medieval, "type": kind if kind in ("rowhouse", "walkup", "apartment",
                                                               "office", "shop") else "walkup",
                "plan": "bar", "floors": floors, "floor_height": height, "footprint": rect,
                "tiers": [{"rect": rect, "z": [0, floors * height], "floors": floors,
                           "part": "body"}],
                "roof": "gable", "parapet": False, "roof_props": [], "roof_use": None,
                "cornice": False, "string_course": False, "facade": "plain",
                "colour2": None, "mural": None, "tower_cap": None, "windows": "single",
                "ground": "shop" if medieval in ("shop", "tavern") else "door",
                "awning": "striped" if medieval == "shop" else None, "balconies": False,
                "colour": s.fork("paint").below(walls), "shape": None,
                "thatch": medieval == "thatch" or s.fork("thatch").chance(1, 3),
            })  # fmt: skip
    # Half the towns build a cathedral on their largest lot that can hold one.
    lots = [lot for e in entries for lot in e["lots"] if lot["use"] == "build"
            and lot["building"].get("medieval") not in (None, "church", "tower")]  # fmt: skip
    roomy = []
    for lot in lots:
        x0, y0, x1, y1 = lot["building"]["tiers"][0]["rect"]
        short, long = sorted((x1 - x0, y1 - y0))
        if short >= CATHEDRAL_MM[0] and long >= CATHEDRAL_MM[1]:
            roomy.append((-(x1 - x0) * (y1 - y0), lot["id"], lot))
    if roomy and stream.fork("cathedral").chance(*CATHEDRAL_CHANCE):
        b = min(roomy, key=lambda r: r[:2])[2]["building"]
        height = stream.fork("cathedral-height").between(*HEIGHT_MM["cathedral"])
        b.update({"medieval": "cathedral", "floors": 1, "floor_height": height,
                  "tiers": [{**b["tiers"][0], "z": [0, height], "floors": 1}]})  # fmt: skip


def plan_moat(walls: list[list[int]], city: Rect, blocked: list[Rect]) -> list[list[int]]:
    """A moat outside every stretch of wall, as long as the stretch, but not where it would
    reach into the sea or its promenade (`blocked`)."""
    x0, y0, x1, y1 = city
    cx, cy = (x0 + x1) // 2, (y0 + y1) // 2
    moat = []
    for w in walls:
        along_x = w[2] - w[0] > w[3] - w[1]
        if along_x:
            out = -1 if (w[1] + w[3]) // 2 < cy else 1
            y = w[1] if out < 0 else w[3]
            moat.append([w[0], y - MOAT_MM, w[2], y] if out < 0 else [w[0], y, w[2], y + MOAT_MM])
        else:
            out = -1 if (w[0] + w[2]) // 2 < cx else 1
            x = w[0] if out < 0 else w[2]
            moat.append([x - MOAT_MM, w[1], x, w[3]] if out < 0 else [x, w[1], x + MOAT_MM, w[3]])
    return [m for m in moat if not any(overlaps(tuple(m), b) for b in blocked)]
