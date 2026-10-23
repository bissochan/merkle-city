"""Vehicles: catalogue, lane placement and footprints.

A vehicle is `[x, y, heading, type, paint]`, with headings in degrees (0 = +x,
90 = +y) and `type`/`paint` indexing VEHICLE_TYPES and PAINTS.
"""

from typing import Any

from merkle_city.core.geometry import Rect
from merkle_city.core.rng import Stream

# name -> (length, width, height) in mm
VEHICLE_TYPES = {
    "car": (4_200, 1_800, 1_500),
    "van": (5_000, 2_000, 2_200),
    "taxi": (4_300, 1_800, 1_500),
    "bus": (10_000, 2_500, 3_100),
}
TYPE_NAMES = tuple(VEHICLE_TYPES)
TYPE_WEIGHTS = (68, 12, 14, 6)
PAINTS = (
    (620, 210, 27),
    (960, 5, 100),
    (600, 170, 255),
    (330, 20, 260),
    (780, 170, 145),
    (720, 180, 55),
    (700, 30, 250),
)
"""Car paints as integer OKLCH; taxis always use TAXI."""
TAXI = (860, 175, 95)
GAP_MM = {0: (4_000, 16_000), 1: (7_000, 30_000)}
"""Gap between vehicles in a lane, by ring of the nearest block."""
END_CLEARANCE_MM = 3_500


def plan_lane(start: int, end: int, place, heading: int, ring: int, stream: Stream,
              scale: int = 0) -> list:  # fmt: skip
    """Vehicles along one lane from `start` to `end`; `place(position)` maps a distance
    along the lane to `(x, y)`. Bigger cities (`scale`) have denser traffic."""
    vehicles = []
    low, high = GAP_MM[min(ring, 1)]
    gap = (low * 4 // (4 + scale), high * 4 // (4 + scale))
    position = start + END_CLEARANCE_MM + stream.between(*gap)
    while True:
        kind = stream.weighted_index(TYPE_WEIGHTS)
        length = VEHICLE_TYPES[TYPE_NAMES[kind]][0]
        if position + length > end - END_CLEARANCE_MM:
            break
        x, y = place(position + length // 2)
        vehicles.append([x, y, heading, kind, stream.below(len(PAINTS))])
        position += length + stream.between(*gap)
    return vehicles


def vehicle_footprint(vehicle: list[int]) -> Rect:
    x, y, heading, kind, _ = vehicle
    length, breadth, _ = VEHICLE_TYPES[TYPE_NAMES[kind]]
    along_x = heading in (0, 180)
    half_x, half_y = (length // 2, breadth // 2) if along_x else (breadth // 2, length // 2)
    return (x - half_x, y - half_y, x + half_x, y + half_y)


def catalogue() -> dict[str, Any]:
    """Shared dimensions and paints the builder needs to draw vehicles."""
    return {
        "types": [[name, *VEHICLE_TYPES[name]] for name in TYPE_NAMES],
        "paints": [list(paint) for paint in PAINTS],
        "taxi": list(TAXI),
    }
