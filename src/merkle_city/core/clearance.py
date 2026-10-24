"""Footprints of small things as circles, and an index that keeps them apart.

Street furniture, boats and ducks are placed so that their footprints do not
overlap each other, lamps, plants or benches. A footprint is a few circles in
the item's own frame (x along its heading), turned by the heading. Headings are
whole degrees and turn through an integer table, so every test is exact integer
arithmetic, in the planner and the validator alike. Water life keeps to multiples
of 15 degrees.
"""

from collections.abc import Iterable

from merkle_city.core.geometry import Rect

COS_MICRO = (
    1000000, 999848, 999391, 998630, 997564, 996195, 994522, 992546, 990268, 987688,
    984808, 981627, 978148, 974370, 970296, 965926, 961262, 956305, 951057, 945519,
    939693, 933580, 927184, 920505, 913545, 906308, 898794, 891007, 882948, 874620,
    866025, 857167, 848048, 838671, 829038, 819152, 809017, 798636, 788011, 777146,
    766044, 754710, 743145, 731354, 719340, 707107, 694658, 681998, 669131, 656059,
    642788, 629320, 615661, 601815, 587785, 573576, 559193, 544639, 529919, 515038,
    500000, 484810, 469472, 453990, 438371, 422618, 406737, 390731, 374607, 358368,
    342020, 325568, 309017, 292372, 275637, 258819, 241922, 224951, 207912, 190809,
    173648, 156434, 139173, 121869, 104528, 87156, 69756, 52336, 34899, 17452,
    0,
)  # fmt: skip
"""cos(0..90 degrees) in millionths, rounded; the rest of the circle by symmetry."""
HEADING_STEP = 15
"""Boats and ducks turn in steps of this many degrees."""


def unit_micro(heading: int) -> tuple[int, int]:
    """(cos, sin) of a whole-degree heading, in millionths."""
    quarter, k = divmod(heading % 360, 90)
    c, s = COS_MICRO[k], COS_MICRO[90 - k]
    return ((c, s), (-s, c), (-c, -s), (s, -c))[quarter]


def heading_of(dx: int, dy: int, step: int = 1) -> int:
    """The heading, a multiple of `step` degrees, closest to the direction (dx, dy), by
    exact integer dot products."""

    def score(h: int) -> int:
        c, s = unit_micro(h)
        return c * dx + s * dy

    return max(range(0, 360, step), key=score)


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
    """(cos, sin) of a whole-degree heading, in thousandths."""
    c, s = unit_micro(heading)
    return ((c + 500) // 1000 if c >= 0 else -((-c + 500) // 1000),
            (s + 500) // 1000 if s >= 0 else -((-s + 500) // 1000))  # fmt: skip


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
