"""The city plan: the deterministic JSON document the Blender builder translates 1:1.

See docs/plan-format.md. The plan holds only hashes, indices and integer
millimetres, never input content or floats.
"""

import json
from collections.abc import Sequence
from hashlib import sha256
from typing import Any

from merkle_city.core.blocks import plan_block
from merkle_city.core.geometry import Rect, intersection, subtract_all
from merkle_city.core.greenery import plan_variants, scatter
from merkle_city.core.landmarks import plan_landmarks
from merkle_city.core.layout import (
    BLOCK_MM,
    PITCH_MM,
    SIDEWALK_MM,
    STREET_MM,
    blocks,
    group_size,
)
from merkle_city.core.merkle import merkle_root
from merkle_city.core.props import catalogue
from merkle_city.core.rng import Stream
from merkle_city.core.streets import plan_streets
from merkle_city.core.traits import city_traits
from merkle_city.core.water import PROMENADE_MM, QUAY_MM, SEA_START_MM, Water, plan_water

PLAN_VERSION = 7
"""Schema of the JSON document."""
ALGORITHM = "planner/7"
"""Bump whenever the same leaves would produce a different plan."""
SITE_BORDER_MM = 22_000
"""Countryside around the outer streets on the diorama slab."""
SEA_VIEW_MM = 30_000
"""Sea shown beyond the promenade when the slab is widened to include it."""
MEADOW_SPACING_MM = 7_000
MEADOW_KEEP = (1, 3)
MEADOW_BUSHES = (1, 2)

LIT_PERMILLE = {
    "day": {"rowhouse": 0, "walkup": 0, "apartment": 0, "office": 0, "shop": 0},
    "dawn": {"rowhouse": 150, "walkup": 150, "apartment": 200, "office": 250, "shop": 500},
    "sunset": {"rowhouse": 200, "walkup": 200, "apartment": 250, "office": 350, "shop": 700},
    "night": {"rowhouse": 400, "walkup": 450, "apartment": 500, "office": 350, "shop": 900},
}
"""Share of windows lit, by time of day and building type."""


def lighting(time_of_day: str) -> dict[str, Any]:
    """Window shares, and whether street lights, shop signs and landmark lights are on."""
    return {"lit_permille": dict(LIT_PERMILLE[time_of_day]), "lamps_on": time_of_day != "day"}


def _site(ground: list[Rect], water: Water, terrain_seed: bytes) -> dict[str, Any]:
    """The diorama slab: the smallest square around the streets plus a countryside border,
    widened on a seafront to show the promenade and some sea.

    Streets, intersections and blocks (`ground`), `water`, `promenade` and `fill`
    tile the slab exactly; canal water inside the street corridors belongs to them.
    """
    b = SITE_BORDER_MM
    x0 = min(r[0] for r in ground) - b
    y0 = min(r[1] for r in ground) - b
    x1 = max(r[2] for r in ground) + b
    y1 = max(r[3] for r in ground) + b
    reach = SEA_START_MM + SEA_VIEW_MM
    if water.side == "north":
        y1 = max(y1, reach)
    elif water.side == "south":
        y0 = min(y0, -reach)
    elif water.side == "east":
        x1 = max(x1, reach)
    elif water.side == "west":
        x0 = min(x0, -reach)
    side = max(x1 - x0, y1 - y0)
    cx, cy = (x0 + x1) // 2, (y0 + y1) // 2
    rect: Rect = (cx - side // 2, cy - side // 2, cx - side // 2 + side, cy - side // 2 + side)
    wet = [p for w in water.rects if (c := intersection(rect, w)) for p in subtract_all(c, ground)]
    promenade = []
    if water.promenade and (c := intersection(rect, water.promenade)):
        promenade = subtract_all(c, ground)
    fill = subtract_all(rect, ground + wet + promenade)
    meadow = Stream(terrain_seed, "meadow")
    plants = [
        plant
        for piece in fill
        for plant in scatter(
            piece,
            MEADOW_SPACING_MM,
            MEADOW_KEEP,
            1_500,
            meadow.fork(f"{piece[0]},{piece[1]}"),
            [],
            MEADOW_BUSHES,
        )  # fmt: skip
    ]
    site = {"rect": list(rect), "water": [list(p) for p in wet],
            "promenade": [list(p) for p in promenade], "fill": [list(p) for p in fill]}  # fmt: skip
    return site, plants


def build_plan(leaves: Sequence[bytes]) -> dict[str, Any]:
    """Plan for already-hashed leaves in dataset order."""
    root = merkle_root(leaves)
    terrain_seed = leaves[0]
    traits = city_traits(root, terrain_seed)
    water = plan_water(traits["terrain"], terrain_seed)
    city = blocks(leaves)
    landmarks, plants, benches = plan_landmarks(root, city, water)
    landmark_blocks = {lm["block"] for lm in landmarks}

    entries = []
    for block in city:
        entry, block_plants, block_benches = plan_block(
            block, traits["architecture"], traits["palette"], block.index in landmark_blocks
        )
        entries.append(entry)
        plants += block_plants
        benches += block_benches

    streets = plan_streets([b.cell for b in city], {b.cell: b.ring for b in city}, water,
                           terrain_seed)  # fmt: skip
    plants += streets["trees"]
    ground = [tuple(s["rect"]) for s in streets["streets"]]
    ground += [tuple(x["rect"]) for x in streets["intersections"]]
    ground += [b.rect for b in city]
    site, meadow = _site(ground, water, terrain_seed)
    plants += meadow

    return {
        "plan_version": PLAN_VERSION,
        "algorithm": ALGORITHM,
        "units": "mm",
        "root": root.hex(),
        "leaf_count": len(leaves),
        "group_size": group_size(len(leaves)),
        "terrain_seed": terrain_seed.hex(),
        "traits": traits,
        "grid": {
            "block": BLOCK_MM,
            "street": STREET_MM,
            "sidewalk": SIDEWALK_MM,
            "pitch": PITCH_MM,
            "quay": QUAY_MM,
            "promenade": PROMENADE_MM,
        },  # fmt: skip
        "water": {
            "kind": water.kind,
            "line": list(water.line) if water.line else None,
            "side": water.side,
            "rects": [list(r) for r in water.rects],
        },
        "site": site,
        "lighting": lighting(traits["time_of_day"]),
        "streets": streets["streets"],
        "intersections": streets["intersections"],
        "blocks": entries,
        "landmarks": landmarks,
        "plants": {"variants": plan_variants(terrain_seed), "items": plants},
        "benches": benches,
        "lamps": streets["lamps"],
        "vehicles": {**catalogue(), "items": streets["vehicles"]},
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
