"""City blocks: aligned leaf groups on a 3 × 3 spiral, and the street grid around them.

A city has 1 to 9 blocks (`isolati`). Block `i` takes cell `i` of a square
spiral from the centre, so a block's cell never depends on how many blocks
exist. Every occupied block is surrounded by street corridors; corridors meet
at intersections. See docs/plan-format.md.
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from math import isqrt

from merkle_city.core.geometry import Rect
from merkle_city.core.merkle import EmptyTreeError, merkle_root

MAX_BLOCKS = 9

BLOCK_MM = 48_000
STREET_MM = 16_000
"""A street corridor: sidewalk, carriageway, sidewalk."""
SIDEWALK_MM = 3_500
PITCH_MM = BLOCK_MM + STREET_MM
HALF = BLOCK_MM // 2


@dataclass(frozen=True)
class Block:
    index: int
    leaf_start: int
    leaf_end: int
    """Exclusive."""
    complete: bool
    """False only for a trailing group with fewer than `group_size` leaves."""
    seed: bytes
    """Merkle root of the group, a complete subtree of the dataset tree when complete."""
    cell: tuple[int, int]
    ring: int
    rect: Rect


def group_size(leaf_count: int) -> int:
    """Smallest power of two that splits `leaf_count` leaves into at most 9 groups."""
    if leaf_count < 1:
        raise EmptyTreeError("a city needs at least one leaf")
    size = 1
    while -(-leaf_count // size) > MAX_BLOCKS:
        size *= 2
    return size


MAX_SCALE = 4


def city_scale(size: int) -> int:
    """How big the dataset is, 0 to MAX_SCALE: a step for every 8-fold growth of the
    group size. It changes only when the city is regrouped, so appending data keeps it."""
    return min(MAX_SCALE, (size.bit_length() - 1) // 3)


def spiral_cell(index: int) -> tuple[int, int]:
    """Cell of the index-th position on a square spiral starting at (0, 0).

    Ring r holds indices (2r-1)^2 .. (2r+1)^2 - 1, walked counter-clockwise from (r, -r+1).
    """
    if index < 0:
        raise ValueError(f"index must be non-negative, got {index}")
    ring = (isqrt(index) + 1) // 2
    if ring == 0:
        return (0, 0)
    side, step = divmod(index - (2 * ring - 1) ** 2, 2 * ring)
    if side == 0:
        return (ring, -ring + 1 + step)
    if side == 1:
        return (ring - 1 - step, ring)
    if side == 2:
        return (-ring, ring - 1 - step)
    return (-ring + 1 + step, -ring)


def cell_rect(cell: tuple[int, int]) -> Rect:
    x, y = cell[0] * PITCH_MM, cell[1] * PITCH_MM
    return (x - HALF, y - HALF, x + HALF, y + HALF)


def blocks(leaves: Sequence[bytes]) -> list[Block]:
    size = group_size(len(leaves))
    result = []
    for index, start in enumerate(range(0, len(leaves), size)):
        end = min(start + size, len(leaves))
        cell = spiral_cell(index)
        result.append(
            Block(
                index=index,
                leaf_start=start,
                leaf_end=end,
                complete=end - start == size,
                seed=merkle_root(leaves[start:end]),
                cell=cell,
                ring=max(abs(cell[0]), abs(cell[1])),
                rect=cell_rect(cell),
            )
        )
    return result


def label(value: int) -> str:
    return f"m{-value}" if value < 0 else str(value)


def corridor_rect(kind: str, i: int, j: int) -> Rect:
    """`v`: between columns i and i+1 along row j; `h`: between rows j and j+1 along column i."""
    if kind == "v":
        low = i * PITCH_MM + HALF
        return (low, j * PITCH_MM - HALF, low + STREET_MM, j * PITCH_MM + HALF)
    low = j * PITCH_MM + HALF
    return (i * PITCH_MM - HALF, low, i * PITCH_MM + HALF, low + STREET_MM)


def intersection_rect(i: int, j: int) -> Rect:
    """The square where columns i/i+1 and rows j/j+1 meet."""
    x, y = i * PITCH_MM + HALF, j * PITCH_MM + HALF
    return (x, y, x + STREET_MM, y + STREET_MM)


def street_grid(
    cells: Iterable[tuple[int, int]],
) -> tuple[list[tuple[str, str, int, int, Rect]], list[tuple[str, int, int, Rect]]]:
    """Corridors `(id, kind, i, j, rect)` beside occupied cells and intersections
    `(id, i, j, rect)` at their corners, in a stable order."""
    occupied = set(cells)
    corridors = set()
    corners = set()
    for x, y in occupied:
        corridors.update({("v", x, y), ("v", x - 1, y), ("h", x, y), ("h", x, y - 1)})
        corners.update({(x, y), (x - 1, y), (x, y - 1), (x - 1, y - 1)})
    return (
        [(f"st_{k}_{label(i)}_{label(j)}", k, i, j, corridor_rect(k, i, j))
         for k, i, j in sorted(corridors)],
        [(f"x_{label(i)}_{label(j)}", i, j, intersection_rect(i, j)) for i, j in sorted(corners)],
    )  # fmt: skip
