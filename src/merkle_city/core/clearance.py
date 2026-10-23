"""Footprints of small things as circles, and an index that keeps them apart.

Street furniture, boats and ducks are placed so that their footprints do not
overlap each other, lamps, plants or benches. A footprint is a few circles in
the item's own frame (x along its heading), turned by the heading. Headings are
multiples of 15 degrees and turn through an integer table, so every test is
exact integer arithmetic, in the planner and the validator alike.
"""

from collections.abc import Iterable

from merkle_city.core.geometry import Rect

UNIT_PERMILLE = (
    (1000, 0), (966, 259), (866, 500), (707, 707), (500, 866), (259, 966), (0, 1000),
    (-259, 966), (-500, 866), (-707, 707), (-866, 500), (-966, 259), (-1000, 0),
    (-966, -259), (-866, -500), (-707, -707), (-500, -866), (-259, -966), (0, -1000),
    (259, -966), (500, -866), (707, -707), (866, -500), (966, -259),
)  # fmt: skip
"""(cos, sin) in thousandths for headings 0, 15, ..., 345 degrees."""
HEADING_STEP = 15

SHAPES = {
    "lamp": ((0, 0, 300),),
    "tree": ((0, 0, 1_500),),
    "bush": ((0, 0, 800),),
    "bench": ((0, 0, 900),),
    "dehors": ((0, 0, 1_000),),
    "traffic_light": ((0, 0, 400),),
    "bus_stop": ((0, -1_100, 1_000), (0, 1_100, 1_000)),
    "kiosk": ((0, 0, 1_700),),
    "planter": ((0, 0, 600),),
    "bicycle": ((-500, 0, 400), (500, 0, 400)),
    "hydrant": ((0, 0, 300),),
    "duck": ((0, 0, 300),),
}
"""Circles `(along, across, radius)` in mm, in the item's frame."""
CELL_MM = 4_000
MAX_RADIUS_MM = 4_000
"""No footprint circle is larger (a ferry's half width)."""


def unit(heading: int) -> tuple[int, int]:
    if heading % HEADING_STEP:
        raise ValueError(f"heading must be a multiple of {HEADING_STEP}, got {heading}")
    return UNIT_PERMILLE[heading % 360 // HEADING_STEP]


def turn(x: int, y: int, heading: int, along: int, across: int) -> tuple[int, int]:
    """The point `along`/`across` mm from (x, y) in the frame of `heading`."""
    c, s = unit(heading)
    return x + (along * c - across * s) // 1000, y + (along * s + across * c) // 1000


def boat_shape(length: int, width: int) -> tuple[tuple[int, int, int], ...]:
    """Circles of the boat's half width along its length, covering it from bow to stern."""
    half, r = length // 2, width // 2
    count = max(1, -(-length // width))
    if count == 1:
        return ((0, 0, max(half, r)),)
    return tuple((-half + r + (length - width) * k // (count - 1), 0, r) for k in range(count))


def circles(shape, x: int, y: int, heading: int) -> list[tuple[int, int, int]]:
    return [(*turn(x, y, heading, along, across), r) for along, across, r in shape]


def corners(x: int, y: int, heading: int, length: int, width: int) -> list[tuple[int, int]]:
    """The four corners of a `length` × `width` rectangle centred on (x, y) along `heading`."""
    return [turn(x, y, heading, a * length // 2, b * width // 2)
            for a, b in ((1, 1), (-1, 1), (-1, -1), (1, -1))]  # fmt: skip


def circle_overlaps_rect(cx: int, cy: int, r: int, rect: Rect) -> bool:
    """Exactly: does the open disc overlap the rectangle with positive area?"""
    nx = min(max(cx, rect[0]), rect[2])
    ny = min(max(cy, rect[1]), rect[3])
    return (cx - nx) ** 2 + (cy - ny) ** 2 < r * r


class Clearance:
    """Circles already placed, bucketed on a grid, for exact overlap tests."""

    def __init__(self) -> None:
        self._cells: dict[tuple[int, int], list[tuple[int, int, int]]] = {}

    def _keys(self, x: int, y: int, r: int) -> Iterable[tuple[int, int]]:
        for i in range((x - r) // CELL_MM, (x + r) // CELL_MM + 1):
            for j in range((y - r) // CELL_MM, (y + r) // CELL_MM + 1):
                yield (i, j)

    def free(self, items: list[tuple[int, int, int]]) -> bool:
        """No circle of `items` overlaps a placed circle."""
        for x, y, r in items:
            for key in self._keys(x, y, r + MAX_RADIUS_MM):
                for px, py, pr in self._cells.get(key, ()):
                    if (x - px) ** 2 + (y - py) ** 2 < (r + pr) ** 2:
                        return False
        return True

    def add(self, items: list[tuple[int, int, int]]) -> None:
        for x, y, r in items:
            self._cells.setdefault((x // CELL_MM, y // CELL_MM), []).append((x, y, r))
