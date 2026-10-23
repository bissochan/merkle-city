"""Gather trees, street lights and vehicles for a whole city from its planned pieces.

Streams: avenue props and median trees from the terrain seed and the avenue id;
street props from the neighbourhood seed and the street id; park and garden
trees from the neighbourhood seed and the lot id; meadow trees from the terrain
seed and the fill piece's corner. All are stable when leaves are appended,
except meadow trees, which follow the site and so grow with the city.
"""

from typing import Any

from merkle_city.core.geometry import Rect
from merkle_city.core.greenery import (
    FILL_INSET_MM,
    FILL_KEEP,
    FILL_SPACING_MM,
    PARK_INSET_MM,
    PARK_KEEP,
    PARK_SPACING_MM,
    garden_trees,
    median_trees,
    plan_variants,
    scatter,
)
from merkle_city.core.props import catalogue, plan_lamps, plan_vehicles
from merkle_city.core.rng import Stream

LANDMARK_CLEARANCE_MM = 6_000


def furnish(
    terrain_seed: bytes,
    avenues: list[dict[str, Any]],
    neighbourhoods: list[dict[str, Any]],
    site: dict[str, Any],
    landmarks: list[dict[str, Any]],
) -> dict[str, Any]:
    trees: list[list[int]] = []
    lamps: list[list[int]] = []
    vehicles: list[list[int]] = []
    c = LANDMARK_CLEARANCE_MM
    avoid: list[Rect] = [
        (r[0] - c, r[1] - c, r[2] + c, r[3] + c) for r in (lm["rect"] for lm in landmarks)
    ]

    avenue_stream = Stream(terrain_seed, "avenue-props")
    for avenue in avenues:
        for k, piece in enumerate(avenue["land"]):
            s = avenue_stream.fork(f"{avenue['id']}/{k}")
            trees += median_trees(tuple(piece), s.fork("trees"))
            lamps += plan_lamps(tuple(piece), "avenue", s.fork("lamps"))
            vehicles += plan_vehicles(tuple(piece), "avenue", "avenue", s.fork("vehicles"))

    for n in neighbourhoods:
        district = Stream(bytes.fromhex(n["seed"]), "district")
        props = district.fork("props")
        for street in n["streets"]:
            for k, piece in enumerate(street["land"]):
                s = props.fork(f"{street['id']}/{k}")
                lamps += plan_lamps(tuple(piece), street["kind"], s.fork("lamps"))
                vehicles += plan_vehicles(
                    tuple(piece), street["kind"], n["zone"], s.fork("vehicles")
                )
        planting = district.fork("trees")
        for lot in n["lots"]:
            rect = tuple(lot["rect"])
            if lot["use"] == "park":
                trees += scatter(rect, PARK_SPACING_MM, PARK_KEEP, PARK_INSET_MM,
                                 planting.fork(lot["id"]), avoid)  # fmt: skip
            elif lot["use"] == "build" and lot["building"]["type"] == "house":
                footprint = tuple(lot["building"]["tiers"][0]["rect"])
                trees += garden_trees(rect, footprint, planting.fork(lot["id"]))

    meadow = Stream(terrain_seed, "meadow-trees")
    for piece in site["fill"]:
        trees += scatter(tuple(piece), FILL_SPACING_MM, FILL_KEEP, FILL_INSET_MM,
                         meadow.fork(f"{piece[0]},{piece[1]}"), avoid)  # fmt: skip

    return {
        "trees": {"variants": plan_variants(terrain_seed), "items": trees},
        "lamps": lamps,
        "vehicles": {**catalogue(), "items": vehicles},
    }
