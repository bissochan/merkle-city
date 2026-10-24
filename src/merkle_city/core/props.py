"""Vehicles: catalogue, lane placement and footprints.

A vehicle is `[x, y, heading, type, paint]`, with headings in degrees (0 = +x,
90 = +y) and `type`/`paint` indexing VEHICLE_TYPES and PAINTS.
"""

from typing import Any

from merkle_city.core.clearance import boat_shape, circles, corners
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


def plan_lane(start: int, end: int, place, heading, ring: int, stream: Stream,
              scale: int = 0) -> list:  # fmt: skip
    """Vehicles along one lane from `start` to `end`; `place(position)` maps a distance
    along the lane to `(x, y)`, and `heading` is a heading or a function of that distance.
    Bigger cities (`scale`) have denser traffic."""
    vehicles = []
    low, high = GAP_MM[min(ring, 1)]
    gap = (low * 4 // (4 + scale), high * 4 // (4 + scale))
    position = start + END_CLEARANCE_MM + stream.between(*gap)
    while True:
        kind = stream.weighted_index(TYPE_WEIGHTS)
        length = VEHICLE_TYPES[TYPE_NAMES[kind]][0]
        if position + length > end - END_CLEARANCE_MM:
            break
        middle = position + length // 2
        x, y = place(middle)
        h = heading(middle) if callable(heading) else heading
        vehicles.append([x, y, h, kind, stream.below(len(PAINTS))])
        position += length + stream.between(*gap)
    return vehicles


def vehicle_corners(vehicle: list[int]) -> list[tuple[int, int]]:
    x, y, heading, kind, _ = vehicle
    length, breadth, _ = VEHICLE_TYPES[TYPE_NAMES[kind]]
    return corners(x, y, heading, length, breadth)


def vehicle_circles(vehicle: list[int]) -> list[tuple[int, int, int]]:
    """Circles of the vehicle's half width along its length, as for boats."""
    x, y, heading, kind, _ = vehicle
    length, breadth, _ = VEHICLE_TYPES[TYPE_NAMES[kind]]
    return circles(boat_shape(length, breadth), x, y, heading)


def vehicle_footprint(vehicle: list[int]) -> Rect:
    """The bounding box of the vehicle."""
    points = vehicle_corners(vehicle)
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    return (min(xs), min(ys), max(xs), max(ys))


def catalogue() -> dict[str, Any]:
    """Shared dimensions and paints the builder needs to draw vehicles."""
    return {
        "types": [[name, *VEHICLE_TYPES[name]] for name in TYPE_NAMES],
        "paints": [list(paint) for paint in PAINTS],
        "taxi": list(TAXI),
    }
