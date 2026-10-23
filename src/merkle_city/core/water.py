"""Water from the terrain seed: a straight river band or a sea beyond a coastline.

Water depends only on the first leaf, so appending data never moves it.
Coordinates are absolute (not relative to the city's bounds) for the same reason;
water rectangles are clipped to a fixed world extent large enough for 64 cells.
"""

from dataclasses import dataclass, field

from merkle_city.core.geometry import Rect, area, height, intersection, subtract_all, width
from merkle_city.core.layout import CELL_PITCH_MM
from merkle_city.core.rng import Stream

WORLD_HALF_MM = 10 * CELL_PITCH_MM
RIVER_OFFSET_MM = (-300_000, 300_000)
RIVER_WIDTH_MM = (40_000, 70_000)
COAST_DISTANCE_MM = (CELL_PITCH_MM * 16 // 10, CELL_PITCH_MM * 34 // 10)
COAST_SIDES = ("north", "east", "south", "west")
MIN_ROAD_WIDTH_MM = 6_000
"""Narrowest dry strip still kept as a road (a pedestrian lane)."""


@dataclass(frozen=True)
class Water:
    kind: str
    """`none`, `river` or `coast`."""
    rects: list[Rect] = field(default_factory=list)
    flow: str = ""
    """River only: `x` or `y`, the axis the river runs along."""
    side: str = ""
    """Coast only: the side of the city the sea is on."""


def plan_water(terrain: str, terrain_seed: bytes) -> Water:
    stream = Stream(terrain_seed, "water")
    w = WORLD_HALF_MM
    if terrain == "river":
        flow = stream.fork("flow").choice(("x", "y"))
        band = stream.fork("width").between(*RIVER_WIDTH_MM)
        low = stream.fork("offset").between(*RIVER_OFFSET_MM) - band // 2
        rect = (-w, low, w, low + band) if flow == "x" else (low, -w, low + band, w)
        return Water("river", [rect], flow=flow)
    if terrain == "coast":
        side = stream.fork("side").choice(COAST_SIDES)
        d = stream.fork("distance").between(*COAST_DISTANCE_MM)
        rect = {
            "north": (-w, d, w, w),
            "east": (d, -w, w, w),
            "south": (-w, -w, w, -d),
            "west": (-w, -w, -d, w),
        }[side]
        return Water("coast", [rect], side=side)
    return Water("none")


def water_area(rect: Rect, water: Water) -> int:
    return sum(area(cut) for wet in water.rects if (cut := intersection(rect, wet)))


def is_mostly_water(rect: Rect, water: Water) -> bool:
    return 2 * water_area(rect, water) > area(rect)


def land_pieces(rect: Rect, water: Water) -> list[Rect]:
    return subtract_all(rect, water.rects)


def clip_road(rect: Rect, water: Water) -> tuple[list[Rect], Rect | None]:
    """Land pieces of a road and, if it crosses a river head-on, its wet part as a bridge.

    A road crosses head-on when it runs perpendicular to the river's flow. Roads
    running along the river, and anything in the sea, lose their wet part. Dry
    pieces narrower than MIN_ROAD_WIDTH_MM across the road are not roads and are dropped.
    """
    runs_along_y = height(rect) > width(rect)
    land = [
        piece
        for piece in land_pieces(rect, water)
        if (width(piece) if runs_along_y else height(piece)) >= MIN_ROAD_WIDTH_MM
    ]
    if water.kind != "river":
        return land, None
    wet = intersection(rect, water.rects[0])
    if wet is None:
        return land, None
    crosses = runs_along_y if water.flow == "x" else not runs_along_y
    return land, wet if crosses else None
