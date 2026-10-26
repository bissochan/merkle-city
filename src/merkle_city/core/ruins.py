"""The ruins style's dressing (docs/plan-format.md, "Styles").

An ancient city overgrown by nature: broken colonnades, crumbling walls, lone arches,
fallen towers, roofless houses and stepped terraces stand among sand, grass, trees and
pools. Everything is drawn from the root, per lot.
"""

from typing import Any

from merkle_city.core.rng import Stream
from merkle_city.core.rome import lot_rect

RUINS = (("colonnade", 20), ("walls", 20), ("arch", 10), ("tower", 12), ("house", 20),
         ("terrace", 10), ("pool", 8))  # fmt: skip
"""What a ruined lot holds."""
OPEN_CHANCE = (1, 5)
"""Chance a lot is left to grass, sand and trees, with no ruin."""
HEIGHT_MM = {"colonnade": (9_000, 13_000), "walls": (5_000, 9_000), "arch": (11_000, 16_000),
             "tower": (16_000, 26_000), "house": (5_000, 8_000), "terrace": (5_000, 8_000),
             "pool": (500, 500)}  # fmt: skip


def dress_ruins(entries: list[dict[str, Any]], root: bytes, walls: int) -> None:
    """Make every building a ruin (`ruin`: colonnade, walls, arch, tower, house, terrace
    or pool) on one rectangle of its lot, or leave the lot to nature."""
    stream = Stream(root, "ruins")
    for entry in entries:
        for lot in entry["lots"]:
            if lot["use"] != "build":
                continue
            s = stream.fork(lot["id"])
            b = lot["building"]
            rect = lot_rect(lot, b, ())
            if rect is None or s.fork("open").chance(*OPEN_CHANCE):
                lot["use"] = "garden"
                del lot["building"]
                continue
            ruin = RUINS[s.fork("kind").weighted_index([w for _, w in RUINS])][0]
            height = s.fork("height").between(*HEIGHT_MM[ruin])
            b.update({
                "ruin": ruin, "type": "walkup", "plan": "bar", "floors": 1,
                "floor_height": height, "footprint": rect,
                "tiers": [{"rect": rect, "z": [0, height], "floors": 1, "part": "body"}],
                "roof": "flat", "parapet": False, "roof_props": [], "roof_use": None,
                "cornice": False, "string_course": False, "facade": "plain",
                "colour2": None, "mural": None, "tower_cap": None, "windows": "single",
                "ground": "door", "awning": None, "balconies": False,
                "colour": s.fork("paint").below(walls), "shape": None,
                "decay": s.fork("decay").below(1 << 16),
            })  # fmt: skip
