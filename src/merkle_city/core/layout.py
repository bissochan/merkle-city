"""Neighbourhoods: aligned leaf blocks placed on a square spiral (docs/plan-format.md)."""

from collections.abc import Sequence
from dataclasses import dataclass
from math import isqrt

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


def neighbourhoods(leaves: Sequence[bytes]) -> list[Neighbourhood]:
    size = block_size(len(leaves))
    result = []
    for index, start in enumerate(range(0, len(leaves), size)):
        end = min(start + size, len(leaves))
        x, y = spiral_cell(index)
        half = NEIGHBOURHOOD_SIZE_MM // 2
        centre = (x * CELL_PITCH_MM, y * CELL_PITCH_MM)
        result.append(
            Neighbourhood(
                index=index,
                leaf_start=start,
                leaf_end=end,
                complete=end - start == size,
                seed=merkle_root(leaves[start:end]),
                cell=(x, y),
                ring=max(abs(x), abs(y)),
                min_mm=(centre[0] - half, centre[1] - half),
                max_mm=(centre[0] + half, centre[1] + half),
            )
        )
    return result
