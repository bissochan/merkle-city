"""The solarpunk style's dressing (docs/plan-format.md, "Styles").

A dense city of green towers and condominiums: vertical forests, ringed and stacked
towers wrapped in hedges and terraces, white modules with trees growing out of them, and
low condominiums under roof gardens, greenhouses and solar panels. Between them, urban
canyons open into paved plazas with pools. Everything is drawn from the root, per lot.
"""

from typing import Any

from merkle_city.core.rng import Stream
from merkle_city.core.rome import lot_rect

TOWERS = ("forest", "rings", "pebbles", "waves", "modules")
MIX = {
    "office": (("forest", 20), ("rings", 15), ("pebbles", 15), ("waves", 15), ("modules", 15),
               ("plaza", 20)),
    "apartment": (("condo", 40), ("forest", 15), ("rings", 10), ("waves", 10), ("modules", 10),
                  ("plaza", 15)),
    "small": (("condo", 45), ("forest", 15), ("rings", 15), ("waves", 10), ("plaza", 15)),
}  # fmt: skip
"""What a solarpunk lot holds, by the building the plan first drew there."""
DENSE_MIX = {
    "office": (("forest", 20), ("rings", 20), ("pebbles", 15), ("waves", 20), ("modules", 15),
               ("plaza", 10)),
    "apartment": (("forest", 20), ("rings", 15), ("waves", 15), ("modules", 15), ("condo", 25),
                  ("plaza", 10)),
    "small": (("rings", 20), ("forest", 20), ("waves", 15), ("condo", 35), ("plaza", 10)),
}  # fmt: skip
"""A dense city's lots: mostly towers, the rest tall condominiums."""
DENSE_CONDO_FLOORS = (8, 14)
DENSE_TOWER_MIN_SIDE_MM = 7_000
WATER = (("none", 55), ("falls", 25), ("pool", 20))
"""Water on a building: a waterfall down one wall, or a pool on its roof."""
CIVIC = {"church": "condo", "cinema": "condo", "theatre": "condo", "skyscraper": "forest"}
PLAZAS_PER_BLOCK = 1
TOWER_FLOORS = (18, 34)
TOWER_FLOOR_MM = 3_400
TOWER_MIN_SIDE_MM = 9_000
TOWER_MAX_SIDE_MM = 26_000
CONDO_FLOORS = (4, 8)
CONDO_FLOOR_MM = 3_200
ROOFS = (("garden", 40), ("greenhouse", 20), ("solar", 25), ("turbines", 15))
POOLS = (2, 4)
POOL_MM = (3_000, 7_000)
"""Radius of a plaza's pools."""


def dress_solar(entries: list[dict[str, Any]], root: bytes, walls: int, scale: int,
                dense: bool = False, low: frozenset = frozenset()) -> None:  # fmt: skip
    """Make every lot solarpunk: a green tower (`solar` forest, rings, pebbles, waves or
    modules), a condominium (`condo`) with its `roof`, or a water plaza (`use` `plaza`
    with `pools` `[x, y, r]`). The `low` blocks have no towers."""
    stream = Stream(root, "solar")
    for entry in entries:
        plazas = 0
        for lot in entry["lots"]:
            if lot["use"] != "build":
                continue
            s = stream.fork(lot["id"])
            b = lot["building"]
            kind = b["type"]
            if kind in CIVIC:
                solar = CIVIC[kind]
            else:
                mix = DENSE_MIX if dense else MIX
                table = mix.get(kind, mix["small"])
                solar = table[s.fork("kind").weighted_index([w for _, w in table])][0]
            if solar == "plaza" and plazas >= PLAZAS_PER_BLOCK:
                solar = "condo"
            rect = lot_rect(lot, b, CIVIC)
            if rect is None and plazas >= PLAZAS_PER_BLOCK:
                # No room for a building: a planted garden.
                lot["use"] = "garden"
                del lot["building"]
                continue
            if solar == "plaza" or rect is None:
                water_plaza(lot, s)
                plazas += 1
                continue
            x0, y0, x1, y1 = rect
            side = min(x1 - x0, y1 - y0)
            if solar in TOWERS and (entry["index"] in low or side < (
                    DENSE_TOWER_MIN_SIDE_MM if dense else TOWER_MIN_SIDE_MM)):  # fmt: skip
                solar = "condo"
            if solar in TOWERS:
                side = min(side, TOWER_MAX_SIDE_MM)
                cx, cy = (x0 + x1) // 2, (y0 + y1) // 2
                rect = [cx - side // 2, cy - side // 2, cx - side // 2 + side,
                        cy - side // 2 + side]  # fmt: skip
                floors = s.fork("floors").between(*TOWER_FLOORS) + 2 * scale
                height = TOWER_FLOOR_MM
            else:
                span = DENSE_CONDO_FLOORS if dense else CONDO_FLOORS
                floors, height = s.fork("floors").between(*span), CONDO_FLOOR_MM
            b.update({
                "solar": solar, "type": kind if kind in ("rowhouse", "walkup", "apartment",
                                                         "office", "shop") else "apartment",
                "plan": "bar", "floors": floors, "floor_height": height, "footprint": rect,
                "tiers": [{"rect": rect, "z": [0, floors * height], "floors": floors,
                           "part": "body"}],
                "roof": "flat", "parapet": False, "roof_props": [], "roof_use": None,
                "cornice": False, "string_course": False, "facade": "plain",
                "colour2": None, "mural": None, "tower_cap": None, "windows": "band",
                "ground": "shop", "awning": None, "balconies": False,
                "colour": s.fork("paint").below(walls), "shape": None,
                "green_roof": ROOFS[s.fork("roof").weighted_index([w for _, w in ROOFS])][0],
                "vines": s.fork("vines").chance(1, 2),
                "water": WATER[s.fork("water").weighted_index([w for _, w in WATER])][0],
            })  # fmt: skip


def water_plaza(lot: dict[str, Any], s: Stream) -> None:
    """A lot opened into a paved plaza with round pools of different sizes, stepping down
    one into the next."""
    lot["use"] = "plaza"
    lot.pop("building", None)
    xs = [p[0] for p in lot["polygon"]]
    ys = [p[1] for p in lot["polygon"]]
    x0, y0, x1, y1 = min(xs), min(ys), max(xs), max(ys)
    pools = []
    for k in range(s.fork("pools").between(*POOLS)):
        p = s.fork(f"pool{k}")
        r = p.between(*POOL_MM)
        if x1 - x0 < 2 * r + 4_000 or y1 - y0 < 2 * r + 4_000:
            continue
        x = p.between(x0 + r + 2_000, x1 - r - 2_000)
        y = p.between(y0 + r + 2_000, y1 - r - 2_000)
        if any((x - q[0]) ** 2 + (y - q[1]) ** 2 < (r + q[2] + 1_000) ** 2 for q in pools):
            continue
        pools.append([x, y, r])
    lot["pools"] = pools
    lot["feature"] = {"kind": "fountain", "point": [(x0 + x1) // 2, (y0 + y1) // 2]}
