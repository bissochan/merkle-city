"""The futuristic style's dressing (docs/plan-format.md, "Styles").

A bright retro-futuristic city: towers of impossible shapes (needles with discs, cones,
glass drops, pyramids, glass pagodas, organ pipes, twisted stacks, curved blades, helices
and octagonal mushrooms) among glass cubes, domes and low white blocks. Everything is
drawn from the root, per lot.
"""

from typing import Any

from merkle_city.core.rng import Stream
from merkle_city.core.rome import lot_rect

TOWERS = ("needle", "cone", "drop", "pyramid", "pagoda", "organ", "twist", "blade", "helix",
          "mushroom")  # fmt: skip
LOW = ("cube", "dome", "block")
MIX = {
    "office": (("tower", 85), ("cube", 10), ("dome", 5)),
    "apartment": (("tower", 65), ("cube", 15), ("dome", 10), ("block", 10)),
    "small": (("tower", 40), ("cube", 20), ("dome", 20), ("block", 20)),
}  # fmt: skip
"""What a futuristic lot holds, by the building the plan first drew there."""
CIVIC = {"church": "dome", "cinema": "cube", "theatre": "dome", "skyscraper": "tower"}
TOWER_FLOORS = (20, 36)
TOWER_FLOOR_MM = 3_600
TOWER_MIN_SIDE_MM = 7_500
TOWER_MAX_SIDE_MM = 24_000
LOW_FLOORS = (2, 5)
LOW_FLOOR_MM = 3_600


def dress_futuristic(entries: list[dict[str, Any]], root: bytes, walls: int,
                     scale: int, low: frozenset = frozenset()) -> None:  # fmt: skip
    """Make every building futuristic: a tower of one of the ten shapes (`futur`; none in the
    `low` blocks), a glass cube, a dome or a low white block."""
    stream = Stream(root, "futuristic")
    for entry in entries:
        for lot in entry["lots"]:
            if lot["use"] != "build":
                continue
            s = stream.fork(lot["id"])
            b = lot["building"]
            kind = b["type"]
            if kind in CIVIC:
                role = CIVIC[kind]
            else:
                table = MIX.get(kind, MIX["small"])
                role = table[s.fork("kind").weighted_index([w for _, w in table])][0]
            rect = lot_rect(lot, b, CIVIC)
            if rect is None:
                lot["use"] = "garden"
                del lot["building"]
                continue
            x0, y0, x1, y1 = rect
            side = min(x1 - x0, y1 - y0)
            if role == "tower" and (side < TOWER_MIN_SIDE_MM or entry["index"] in low):
                role = "dome"
            if role == "tower":
                futur = s.fork("shape").choice(TOWERS)
                side = min(side, TOWER_MAX_SIDE_MM)
                cx, cy = (x0 + x1) // 2, (y0 + y1) // 2
                rect = [cx - side // 2, cy - side // 2, cx - side // 2 + side,
                        cy - side // 2 + side]  # fmt: skip
                floors = s.fork("floors").between(*TOWER_FLOORS) + 2 * scale
                height = TOWER_FLOOR_MM
            else:
                futur = role
                if role == "dome":
                    cx, cy = (x0 + x1) // 2, (y0 + y1) // 2
                    rect = [cx - side // 2, cy - side // 2, cx - side // 2 + side,
                            cy - side // 2 + side]  # fmt: skip
                floors, height = s.fork("floors").between(*LOW_FLOORS), LOW_FLOOR_MM
            b.update({
                "futur": futur, "type": kind if kind in ("rowhouse", "walkup", "apartment",
                                                         "office", "shop") else "office",
                "plan": "bar", "floors": floors, "floor_height": height, "footprint": rect,
                "tiers": [{"rect": rect, "z": [0, floors * height], "floors": floors,
                           "part": "body"}],
                "roof": "flat", "parapet": False, "roof_props": [], "roof_use": None,
                "cornice": False, "string_course": False, "facade": "plain",
                "colour2": None, "mural": None, "tower_cap": None, "windows": "curtain",
                "ground": "lobby", "awning": None, "balconies": False,
                "colour": s.fork("paint").below(walls), "shape": None,
            })  # fmt: skip
