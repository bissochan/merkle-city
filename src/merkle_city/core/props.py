"""Street lights and parked-in-lane vehicles along full-width road pieces.

Everything is placed from a stream forked by the road id, so a road's props
never move when other roads change. Positions are road-local: an offset across
the road from its centre line and a distance along it. Pieces narrowed by water
get no props.

A lamp is `[x, y, heading]`; a vehicle is `[x, y, heading, type, paint]`, with
headings in degrees (0 = +x, 90 = +y) and `type`/`paint` indexing VEHICLE_TYPES
and PAINTS.
"""

from typing import Any

from merkle_city.core.geometry import Rect, height, width
from merkle_city.core.rng import Stream

# name -> (length, width, height) in mm
VEHICLE_TYPES = {
    "car": (4_400, 1_800, 1_500),
    "van": (5_400, 2_000, 2_300),
    "taxi": (4_500, 1_800, 1_500),
    "bus": (12_000, 2_500, 3_200),
}
TYPE_NAMES = tuple(VEHICLE_TYPES)
STREET_WEIGHTS = (70, 12, 12, 0)
AVENUE_WEIGHTS = (66, 12, 12, 10)
PAINTS = (
    (300, 20, 250),
    (920, 10, 250),
    (560, 160, 25),
    (480, 120, 255),
    (640, 30, 240),
    (520, 140, 145),
)
"""Car paints as integer OKLCH (L and C in thousandths, H in degrees); taxis are always TAXI."""
TAXI = (850, 170, 95)

# Cross-section offsets from the centre line, in mm, for each road kind.
LANES_MM = {"avenue": (-7_500, -4_000, 4_000, 7_500), "street": (-3_000, 3_000), "lane": ()}
LAMP_OFFSET_MM = {"avenue": 11_000, "street": 5_300, "lane": 2_400}
LAMP_SPACING_MM = {"avenue": 32_000, "street": 30_000, "lane": 25_000}
LAMP_HEADING = {(True, True): 180, (True, False): 0, (False, True): 270, (False, False): 90}
"""(road runs along y, lamp on the positive side) -> heading; the arm points across the road."""
FULL_WIDTH_MM = {"avenue": 24_000, "street": 12_000, "lane": 6_000}
END_CLEARANCE_MM = {"avenue": 16_000, "street": 10_000, "lane": 6_000}
GAP_MM = {
    "centre": (3_000, 20_000),
    "mixed": (5_000, 30_000),
    "residential": (10_000, 50_000),
    "green": (30_000, 120_000),
    "avenue": (6_000, 35_000),
}


def _frame(rect: Rect) -> tuple[bool, int, int, int]:
    """(runs along y, start, end, centre-line coordinate)."""
    along_y = height(rect) > width(rect)
    if along_y:
        return True, rect[1], rect[3], (rect[0] + rect[2]) // 2
    return False, rect[0], rect[2], (rect[1] + rect[3]) // 2


def _cross(rect: Rect) -> int:
    return width(rect) if height(rect) > width(rect) else height(rect)


def _point(along_y: bool, position: int, centre: int, offset: int) -> tuple[int, int]:
    return (centre + offset, position) if along_y else (position, centre + offset)


def plan_lamps(piece: Rect, kind: str, stream: Stream) -> list[list[int]]:
    if _cross(piece) < FULL_WIDTH_MM[kind]:
        return []
    along_y, start, end, centre = _frame(piece)
    lamps = []
    side = 1 if stream.chance(1, 2) else -1
    position = start + END_CLEARANCE_MM[kind]
    while position <= end - END_CLEARANCE_MM[kind]:
        x, y = _point(along_y, position, centre, side * LAMP_OFFSET_MM[kind])
        lamps.append([x, y, LAMP_HEADING[(along_y, side > 0)]])
        side = -side
        position += LAMP_SPACING_MM[kind]
    return lamps


def plan_vehicles(piece: Rect, kind: str, zone: str, stream: Stream) -> list[list[int]]:
    if _cross(piece) < FULL_WIDTH_MM[kind] or not LANES_MM[kind]:
        return []
    along_y, start, end, centre = _frame(piece)
    weights = AVENUE_WEIGHTS if kind == "avenue" else STREET_WEIGHTS
    gap_range = GAP_MM["avenue" if kind == "avenue" else zone]
    vehicles = []
    for lane_index, offset in enumerate(LANES_MM[kind]):
        lane = stream.fork(f"lane{lane_index}")
        # Right-hand traffic: lanes on the negative side run towards +axis.
        forward = offset < 0
        heading = (90 if forward else 270) if along_y else (0 if forward else 180)
        position = start + END_CLEARANCE_MM[kind] + lane.between(*gap_range)
        while True:
            vehicle_type = lane.weighted_index(weights)
            length = VEHICLE_TYPES[TYPE_NAMES[vehicle_type]][0]
            if position + length > end - END_CLEARANCE_MM[kind]:
                break
            paint = lane.below(len(PAINTS))
            x, y = _point(along_y, position + length // 2, centre, offset)
            vehicles.append([x, y, heading, vehicle_type, paint])
            position += length + lane.between(*gap_range)
    return vehicles


def vehicle_footprint(vehicle: list[int]) -> Rect:
    x, y, heading, vehicle_type, _ = vehicle
    length, breadth, _ = VEHICLE_TYPES[TYPE_NAMES[vehicle_type]]
    half_x, half_y = (
        (length // 2, breadth // 2) if heading in (0, 180) else (breadth // 2, length // 2)
    )
    return (x - half_x, y - half_y, x + half_x, y + half_y)


def catalogue() -> dict[str, Any]:
    """Shared dimensions and paints the builder needs to draw vehicles."""
    return {
        "types": [[name, *VEHICLE_TYPES[name]] for name in TYPE_NAMES],
        "paints": [list(paint) for paint in PAINTS],
        "taxi": list(TAXI),
    }
