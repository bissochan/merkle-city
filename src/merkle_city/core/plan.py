"""The city plan: the deterministic JSON document the Blender builder translates 1:1.

See docs/plan-format.md. The plan holds only hashes, indices and integer
millimetres, never input content or floats.
"""

import json
from collections.abc import Sequence
from hashlib import sha256
from typing import Any

from merkle_city.core.district import build_district
from merkle_city.core.layout import (
    AVENUE_WIDTH_MM,
    NEIGHBOURHOOD_SIZE_MM,
    block_size,
    neighbourhoods,
)
from merkle_city.core.merkle import merkle_root
from merkle_city.core.traits import city_traits

PLAN_VERSION = 3
"""Schema of the JSON document."""
ALGORITHM = "planner/3"
"""Bump whenever the same leaves would produce a different plan."""


def build_plan(leaves: Sequence[bytes]) -> dict[str, Any]:
    """Plan for already-hashed leaves in dataset order."""
    blocks = neighbourhoods(leaves)
    root = merkle_root(leaves)
    traits = city_traits(root, leaves[0])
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
        "bounds": {
            "min": [min(n.min_mm[0] for n in blocks), min(n.min_mm[1] for n in blocks)],
            "max": [max(n.max_mm[0] for n in blocks), max(n.max_mm[1] for n in blocks)],
        },
        "neighbourhoods": [
            {
                "index": n.index,
                "leaves": [n.leaf_start, n.leaf_end],
                "complete": n.complete,
                "seed": n.seed.hex(),
                "cell": list(n.cell),
                "ring": n.ring,
                "min": list(n.min_mm),
                "max": list(n.max_mm),
                **build_district(n, traits["architecture"]),
            }
            for n in blocks
        ],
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
