import pytest
from hypothesis import given
from hypothesis import strategies as st

from merkle_city.core.layout import (
    AVENUE_WIDTH_MM,
    MAX_NEIGHBOURHOODS,
    block_size,
    neighbourhoods,
    spiral_cell,
)
from merkle_city.core.merkle import EmptyTreeError, leaf_hash, merkle_root


def leaves(count: int) -> list[bytes]:
    return [leaf_hash(i.to_bytes(4, "big")) for i in range(count)]


@pytest.mark.parametrize(
    ("count", "size"),
    [(1, 1), (64, 1), (65, 2), (128, 2), (129, 4), (4096, 64), (4097, 128), (1_000_000, 16384)],
)
def test_block_size_thresholds(count, size):
    assert block_size(count) == size


@given(st.integers(min_value=1, max_value=10**9))
def test_never_more_than_64_neighbourhoods(count):
    size = block_size(count)
    assert -(-count // size) <= MAX_NEIGHBOURHOODS
    assert size == 1 or -(-count // (size // 2)) > MAX_NEIGHBOURHOODS


def test_empty_input_is_an_error():
    with pytest.raises(EmptyTreeError):
        block_size(0)


def test_spiral_first_ring():
    assert [spiral_cell(i) for i in range(10)] == [
        (0, 0),
        (1, 0),
        (1, 1),
        (0, 1),
        (-1, 1),
        (-1, 0),
        (-1, -1),
        (0, -1),
        (1, -1),
        (2, -1),
    ]


def test_spiral_fills_squares_ring_by_ring():
    for ring in range(5):
        side = 2 * ring + 1
        cells = {spiral_cell(i) for i in range(side * side)}
        assert cells == {(x, y) for x in range(-ring, ring + 1) for y in range(-ring, ring + 1)}


def test_neighbourhoods_cover_leaves_and_rebuild_the_root():
    hashes = leaves(200)
    blocks = neighbourhoods(hashes)
    assert [n.index for n in blocks] == list(range(len(blocks)))
    assert blocks[0].leaf_start == 0 and blocks[-1].leaf_end == 200
    assert all(a.leaf_end == b.leaf_start for a, b in zip(blocks, blocks[1:], strict=False))
    assert [n.complete for n in blocks] == [True] * 50
    assert merkle_root([n.seed for n in blocks]) == merkle_root(hashes)


def test_trailing_block_may_be_incomplete():
    blocks = neighbourhoods(leaves(67))
    assert block_size(67) == 2
    assert [n.complete for n in blocks][-2:] == [True, False]


@given(st.integers(min_value=1, max_value=300), st.integers(min_value=1, max_value=40))
def test_appending_keeps_complete_neighbourhoods(count, extra):
    if block_size(count) != block_size(count + extra):
        return  # regrouping at the 64 * 2^k thresholds is documented, not stable
    before = [n for n in neighbourhoods(leaves(count)) if n.complete]
    after = neighbourhoods(leaves(count + extra))
    assert after[: len(before)] == before


def test_cells_are_separated_by_avenues():
    blocks = neighbourhoods(leaves(64))
    by_cell = {n.cell: n for n in blocks}
    centre, east = by_cell[(0, 0)], by_cell[(1, 0)]
    assert east.min_mm[0] - centre.max_mm[0] == AVENUE_WIDTH_MM
    assert centre.min_mm == (-centre.max_mm[0], -centre.max_mm[1])
    assert {n.ring for n in blocks} == {0, 1, 2, 3, 4}
