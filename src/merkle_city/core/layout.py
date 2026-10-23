"""Neighbourhoods: aligned leaf blocks placed on a square spiral (docs/plan-format.md)."""

from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from math import isqrt

from merkle_city.core.geometry import Rect
from merkle_city.core.merkle import EmptyTreeError, merkle_root

MAX_NEIGHBOURHOODS = 64

# Integer millimetres. A neighbourhood cell is surrounded by half an avenue on each side.
NEIGHBOURHOOD_SIZE_MM = 200_000
AVENUE_WIDTH_MM = 24_000
CELL_PITCH_MM = NEIGHBOURHOOD_SIZE_MM + AVENUE_WIDTH_MM


@dataclass(frozen=True)
class Neighbourhood:
    index: int
    leaf_start: int
    leaf_end: int
    """Exclusive."""
    complete: bool
    """False only for a trailing block with fewer than `block_size` leaves."""
    seed: bytes
    """Merkle root of the block, which is a complete subtree of the dataset tree when complete."""
    cell: tuple[int, int]
    ring: int
    """Chebyshev distance of the cell from the centre; 0 is the centre."""
    min_mm: tuple[int, int]
    max_mm: tuple[int, int]


def block_size(leaf_count: int) -> int:
    """Smallest power of two that splits `leaf_count` leaves into at most 64 blocks."""
    if leaf_count < 1:
        raise EmptyTreeError("a city needs at least one leaf")
    size = 1
    while -(-leaf_count // size) > MAX_NEIGHBOURHOODS:
        size *= 2
    return size


def spiral_cell(index: int) -> tuple[int, int]:
    """Cell of the index-th position on a square spiral starting at (0, 0).

    Ring r holds indices (2r-1)^2 .. (2r+1)^2 - 1, walked counter-clockwise from (r, -r+1).
    A position never depends on how many neighbourhoods exist.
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
    half = NEIGHBOURHOOD_SIZE_MM // 2
    x, y = cell[0] * CELL_PITCH_MM, cell[1] * CELL_PITCH_MM
    return (x - half, y - half, x + half, y + half)


def neighbourhoods(
    leaves: Sequence[bytes], unusable: Callable[[Rect], bool] = lambda rect: False
) -> list[Neighbourhood]:
    """Blocks in leaf order on the spiral, skipping cells `unusable` rejects (e.g. under water).

    `unusable` must depend only on data that is stable when leaves are appended.
    """
    size = block_size(len(leaves))
    result = []
    position = 0
    for index, start in enumerate(range(0, len(leaves), size)):
        while unusable(cell_rect(spiral_cell(position))):
            position += 1
        x, y = spiral_cell(position)
        position += 1
        end = min(start + size, len(leaves))
        rect = cell_rect((x, y))
        result.append(
            Neighbourhood(
                index=index,
                leaf_start=start,
                leaf_end=end,
                complete=end - start == size,
                seed=merkle_root(leaves[start:end]),
                cell=(x, y),
                ring=max(abs(x), abs(y)),
                min_mm=rect[:2],
                max_mm=rect[2:],
            )
        )
    return result


def _grid_label(value: int) -> str:
    return f"m{-value}" if value < 0 else str(value)


def avenues(cells: Iterable[tuple[int, int]]) -> list[tuple[str, Rect]]:
    """Avenue segments on the cell grid next to at least one occupied cell, in a stable order.

    `av_v_i_j` runs along y between columns i and i+1 for row j; `av_h_i_j` runs
    along x between rows j and j+1 for column i. Each spans one pitch, so
    consecutive segments of an avenue meet end to end.
    """
    occupied = set(cells)
    half = NEIGHBOURHOOD_SIZE_MM // 2
    reach = CELL_PITCH_MM // 2
    edges: set[tuple[str, int, int]] = set()
    for x, y in occupied:
        edges.update({("v", x, y), ("v", x - 1, y), ("h", x, y), ("h", x, y - 1)})
    result = []
    for kind, i, j in sorted(edges):
        if kind == "v":
            low = i * CELL_PITCH_MM + half
            rect = (
                low,
                j * CELL_PITCH_MM - reach,
                low + AVENUE_WIDTH_MM,
                j * CELL_PITCH_MM + reach,
            )
        else:
            low = j * CELL_PITCH_MM + half
            rect = (
                i * CELL_PITCH_MM - reach,
                low,
                i * CELL_PITCH_MM + reach,
                low + AVENUE_WIDTH_MM,
            )
        result.append((f"av_{kind}_{_grid_label(i)}_{_grid_label(j)}", rect))
    return result
