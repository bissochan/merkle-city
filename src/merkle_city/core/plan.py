"""The city plan: the deterministic JSON document the Blender builder translates 1:1.

See docs/plan-format.md. The plan holds only hashes, indices and integer
millimetres, never input content or floats.
"""

import json
from collections.abc import Sequence
from hashlib import sha256
from typing import Any

from merkle_city.core.bridges import plan_bridges
from merkle_city.core.buildings import lighting
from merkle_city.core.district import build_district
from merkle_city.core.geometry import Rect, intersection, subtract_all, touches
from merkle_city.core.layout import (
    AVENUE_WIDTH_MM,
    NEIGHBOURHOOD_SIZE_MM,
    avenues,
    block_size,
    neighbourhoods,
)
from merkle_city.core.merkle import merkle_root
from merkle_city.core.traits import city_traits
from merkle_city.core.water import Water, clip_road, is_mostly_water, land_pieces, plan_water

PLAN_VERSION = 5
"""Schema of the JSON document."""
ALGORITHM = "planner/5"
"""Bump whenever the same leaves would produce a different plan."""
SITE_BORDER_MM = 60_000
"""Land around the outermost cells on the diorama slab."""


def build_plan(leaves: Sequence[bytes]) -> dict[str, Any]:
    """Plan for already-hashed leaves in dataset order."""
    root = merkle_root(leaves)
    traits = city_traits(root, leaves[0])
    water = plan_water(traits["terrain"], leaves[0])
    blocks = neighbourhoods(leaves, lambda rect: is_mostly_water(rect, water))

    # Avenues serve cells: a dry avenue piece cut off from every cell by water is dropped.
    cell_land = [piece for n in blocks for piece in land_pieces((*n.min_mm, *n.max_mm), water)]
    avenue_entries = []
    land_roads: list[Rect] = []
    candidates: list[tuple[str, Rect]] = []
    for avenue_id, rect in avenues(n.cell for n in blocks):
        land, bridge = clip_road(rect, water)
        land = [piece for piece in land if any(touches(piece, dry) for dry in cell_land)]
        land_roads.extend(land)
        avenue_entries.append(
            {"id": avenue_id, "rect": list(rect), "land": [list(piece) for piece in land]}
        )
        if bridge:
            candidates.append((avenue_id, bridge))

    margin = AVENUE_WIDTH_MM // 2
    entries = []
    for n in blocks:
        cell: Rect = (*n.min_mm, *n.max_mm)
        around = (cell[0] - margin, cell[1] - margin, cell[2] + margin, cell[3] + margin)
        nearby = [road for road in land_roads if touches(road, around)]
        district = build_district(n, traits["architecture"], water, nearby)
        candidates.extend(district.bridge_candidates)
        land_roads.extend(
            tuple(piece) for street in district.plan["streets"] for piece in street["land"]
        )
        entries.append(
            {
                "index": n.index,
                "leaves": [n.leaf_start, n.leaf_end],
                "complete": n.complete,
                "seed": n.seed.hex(),
                "cell": list(n.cell),
                "ring": n.ring,
                "min": list(n.min_mm),
                "max": list(n.max_mm),
                "ground": [list(piece) for piece in land_pieces(around, water)],
                **district.plan,
            }
        )

    low = (min(n.min_mm[0] for n in blocks), min(n.min_mm[1] for n in blocks))
    high = (max(n.max_mm[0] for n in blocks), max(n.max_mm[1] for n in blocks))
    ground = [tuple(piece) for entry in entries for piece in entry["ground"]]

    return {
        "plan_version": PLAN_VERSION,
        "algorithm": ALGORITHM,
        "units": "mm",
        "root": root.hex(),
        "leaf_count": len(leaves),
        "block_size": block_size(len(leaves)),
        "terrain_seed": leaves[0].hex(),
        "traits": traits,
        "neighbourhood_size": NEIGHBOURHOOD_SIZE_MM,
        "avenue_width": AVENUE_WIDTH_MM,
        "bounds": {"min": list(low), "max": list(high)},
        "site": _site(low, high, ground, water),
        "lighting": lighting(traits["time_of_day"]),
        "water": {
            "kind": water.kind,
            "flow": water.flow,
            "side": water.side,
            "rects": [list(rect) for rect in water.rects],
        },
        "avenues": avenue_entries,
        "bridges": plan_bridges(candidates, land_roads, water.flow, leaves[0]),
        "neighbourhoods": entries,
    }


def _site(
    low: tuple[int, int], high: tuple[int, int], ground: list[Rect], water: Water
) -> dict[str, Any]:
    """The diorama slab: a square around the occupied cells with a border on every side.

    `water` is the water inside the slab and `fill` the dry land not covered by any
    cell's ground, so ground, fill and water tile the slab exactly.
    """
    side = max(high[0] - low[0], high[1] - low[1]) + 2 * SITE_BORDER_MM
    cx, cy = (low[0] + high[0]) // 2, (low[1] + high[1]) // 2
    rect: Rect = (cx - side // 2, cy - side // 2, cx - side // 2 + side, cy - side // 2 + side)
    wet = [cut for wet in water.rects if (cut := intersection(rect, wet))]
    return {
        "rect": list(rect),
        "water": [list(piece) for piece in wet],
        "fill": [list(piece) for piece in subtract_all(rect, wet + ground)],
    }


def _reject_floats(value: Any, path: str = "$") -> None:
    if isinstance(value, float):
        raise TypeError(f"floats are not allowed in a plan ({path} = {value!r})")
    if isinstance(value, dict):
        for key, item in value.items():
            _reject_floats(item, f"{path}.{key}")
    elif isinstance(value, list):
        for index, item in enumerate(value):
            _reject_floats(item, f"{path}[{index}]")


def canonical_json(plan: dict[str, Any]) -> bytes:
    """Sorted keys, no whitespace, ASCII only: the bytes the plan hash is taken over."""
    _reject_floats(plan)
    return json.dumps(plan, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode(
        "ascii"
    )


def plan_hash(plan: dict[str, Any]) -> str:
    return sha256(canonical_json(plan)).hexdigest()
