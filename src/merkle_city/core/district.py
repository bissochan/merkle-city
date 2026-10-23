"""Inside a neighbourhood: zone, street BSP, blocks and lots (docs/plan-format.md, "Districts").

Rectangles are `(x0, y0, x1, y1)` in integer millimetres with x0 < x1 and y0 < y1.
"""

from dataclasses import dataclass
from typing import Any

from merkle_city.core.buildings import plan_building
from merkle_city.core.layout import Neighbourhood
from merkle_city.core.rng import Stream

Rect = tuple[int, int, int, int]

STREET_WIDTH_MM = 12_000
LANE_WIDTH_MM = 6_000
MAX_BLOCK_SHORT_MM = 80_000
MAX_BLOCK_LONG_MM = 160_000
MIN_BLOCK_SIDE_MM = 30_000
MIN_LOT_DEPTH_MM = 20_000
LANE_MIN_DEPTH = 2
"""BSP depth from which centre and mixed zones use pedestrian lanes instead of streets."""

ZONE_BY_RING = ("centre", "mixed", "residential", "residential")
OUTER_ZONE = "green"
LOT_WIDTH_MM = {
    "centre": (25_000, 40_000),
    "mixed": (18_000, 30_000),
    "residential": (14_000, 22_000),
    "green": (30_000, 60_000),
}
EXCEPTION_CHANCE = (1, 10)
"""Per lot: a park in a built zone, or a building in the green belt."""
PARK_EVERY = 4
PLAZA_MAX_RING = 1


@dataclass(frozen=True)
class Street:
    kind: str
    """`street` (2 lanes) or `lane` (pedestrian)."""
    rect: Rect


def width(rect: Rect) -> int:
    return rect[2] - rect[0]


def height(rect: Rect) -> int:
    return rect[3] - rect[1]


def area(rect: Rect) -> int:
    return width(rect) * height(rect)


def zone_for(ring: int) -> str:
    return ZONE_BY_RING[ring] if ring < len(ZONE_BY_RING) else OUTER_ZONE


def _split(
    rect: Rect,
    depth: int,
    zone: str,
    regularity: int,
    stream: Stream,
    streets: list[Street],
    blocks: list[Rect],
) -> None:
    """Cut the longer side with a street until the rectangle fits the block limits."""
    x0, y0, x1, y1 = rect
    along_x = width(rect) >= height(rect)
    long_side, short_side = (width(rect), height(rect)) if along_x else (height(rect), width(rect))
    lane = depth >= LANE_MIN_DEPTH and zone in ("centre", "mixed")
    street_width = LANE_WIDTH_MM if lane else STREET_WIDTH_MM
    fits = long_side <= MAX_BLOCK_LONG_MM and short_side <= MAX_BLOCK_SHORT_MM
    if fits or long_side < 2 * MIN_BLOCK_SIDE_MM + street_width:
        blocks.append(rect)
        return
    low = MIN_BLOCK_SIDE_MM
    high = long_side - street_width - MIN_BLOCK_SIDE_MM
    middle = (low + high) // 2
    jitter = (high - low) // 2 * (100 - regularity) // 100
    cut = stream.between(middle - jitter, middle + jitter)
    kind = "lane" if lane else "street"
    if along_x:
        street = (x0 + cut, y0, x0 + cut + street_width, y1)
        first, second = (x0, y0, street[0], y1), (street[2], y0, x1, y1)
    else:
        street = (x0, y0 + cut, x1, y0 + cut + street_width)
        first, second = (x0, y0, x1, street[1]), (x0, street[3], x1, y1)
    streets.append(Street(kind, street))
    _split(first, depth + 1, zone, regularity, stream, streets, blocks)
    _split(second, depth + 1, zone, regularity, stream, streets, blocks)


def _cuts(start: int, end: int, min_width: int, max_width: int, stream: Stream) -> list[int]:
    """Boundaries splitting [start, end) into widths in range; the last lot takes the rest."""
    edges = [start]
    while (remaining := end - edges[-1]) > max_width and remaining >= 2 * min_width:
        edges.append(edges[-1] + stream.between(min_width, min(max_width, remaining - min_width)))
    edges.append(end)
    return edges


def _lots(block: Rect, zone: str, stream: Stream) -> list[Rect]:
    """One or two strips along the block's long side, cut into lots that all face its edge."""
    x0, y0, x1, y1 = block
    along_x = width(block) >= height(block)
    short_start, short_end = (y0, y1) if along_x else (x0, x1)
    long_start, long_end = (x0, x1) if along_x else (y0, y1)
    if short_end - short_start >= 2 * MIN_LOT_DEPTH_MM:
        middle = (short_start + short_end) // 2
        strips = [(short_start, middle), (middle, short_end)]
    else:
        strips = [(short_start, short_end)]
    min_width, max_width = LOT_WIDTH_MM[zone]
    lots = []
    for strip_start, strip_end in strips:
        edges = _cuts(long_start, long_end, min_width, max_width, stream)
        for a, b in zip(edges, edges[1:], strict=False):
            lots.append(
                (a, strip_start, b, strip_end) if along_x else (strip_start, a, strip_end, b)
            )
    return lots


def _centre_distance(rect: Rect, centre: tuple[int, int]) -> int:
    cx, cy = (rect[0] + rect[2]) // 2, (rect[1] + rect[3]) // 2
    return (cx - centre[0]) ** 2 + (cy - centre[1]) ** 2


def build_district(neighbourhood: Neighbourhood, architecture: str) -> dict[str, Any]:
    stream = Stream(neighbourhood.seed, "district")
    zone = zone_for(neighbourhood.ring)
    regularity = stream.fork("regularity").between(0, 100)
    cell: Rect = (*neighbourhood.min_mm, *neighbourhood.max_mm)
    streets: list[Street] = []
    blocks: list[Rect] = []
    _split(cell, 0, zone, regularity, stream.fork("bsp"), streets, blocks)

    special: dict[int, str] = {}
    centre = ((cell[0] + cell[2]) // 2, (cell[1] + cell[3]) // 2)
    order = range(len(blocks))
    if neighbourhood.ring <= PLAZA_MAX_RING:
        special[min(order, key=lambda i: (_centre_distance(blocks[i], centre), i))] = "plaza"
    if neighbourhood.index % PARK_EVERY == PARK_EVERY - 1:
        free = [i for i in order if i not in special]
        if free:
            special[max(free, key=lambda i: (area(blocks[i]), -i))] = "park"

    prefix = f"q{neighbourhood.index:02d}"
    lot_stream = stream.fork("lots")
    use_stream = stream.fork("use")
    default_use, exception_use = ("field", "build") if zone == OUTER_ZONE else ("build", "park")
    lots = []
    for block_index, block in enumerate(blocks):
        block_id = f"{prefix}_b{block_index:02d}"
        if block_index in special:
            lots.append(
                {
                    "id": f"{block_id}_l00",
                    "block": block_id,
                    "use": special[block_index],
                    "rect": list(block),
                }
            )
            continue
        for lot_index, lot in enumerate(_lots(block, zone, lot_stream)):
            use = exception_use if use_stream.chance(*EXCEPTION_CHANCE) else default_use
            lot_id = f"{block_id}_l{lot_index:02d}"
            entry: dict[str, Any] = {"id": lot_id, "block": block_id, "use": use, "rect": list(lot)}
            if use == "build":
                entry["building"] = plan_building(
                    lot, lot_id, zone, neighbourhood.ring, architecture, stream
                )
            lots.append(entry)

    return {
        "zone": zone,
        "regularity": regularity,
        "streets": [
            {"id": f"{prefix}_s{i:02d}", "kind": street.kind, "rect": list(street.rect)}
            for i, street in enumerate(streets)
        ],
        "blocks": [
            {"id": f"{prefix}_b{i:02d}", "rect": list(block)} for i, block in enumerate(blocks)
        ],
        "lots": lots,
    }
