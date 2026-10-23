import pytest
from hypothesis import given
from hypothesis import strategies as st

from merkle_city.core.blocks import COURTYARD, TEMPLATES
from merkle_city.core.geometry import touches
from merkle_city.core.layout import (
    MAX_BLOCKS,
    blocks,
    group_size,
    spiral_cell,
    street_grid,
)
from merkle_city.core.merkle import EmptyTreeError, leaf_hash, merkle_root


def leaves(count: int) -> list[bytes]:
    return [leaf_hash(i.to_bytes(4, "big")) for i in range(count)]


@pytest.mark.parametrize(
    ("count", "size"), [(1, 1), (9, 1), (10, 2), (18, 2), (19, 4), (1_000, 128)]
)
def test_group_size_thresholds(count, size):
    assert group_size(count) == size


@given(st.integers(min_value=1, max_value=10**7))
def test_never_more_than_nine_blocks(count):
    assert -(-count // group_size(count)) <= MAX_BLOCKS


def test_empty_input_is_an_error():
    with pytest.raises(EmptyTreeError):
        group_size(0)


def test_nine_blocks_fill_the_three_by_three_grid():
    assert {spiral_cell(i) for i in range(9)} == {(x, y) for x in (-1, 0, 1) for y in (-1, 0, 1)}


def test_blocks_rebuild_the_root_and_stay_stable_when_appending():
    hashes = leaves(40)
    city = blocks(hashes)
    assert merkle_root([b.seed for b in city]) == merkle_root(hashes)
    before = [b for b in blocks(leaves(39)) if b.complete]
    assert city[: len(before)] == before


@pytest.mark.parametrize(("count", "corridors", "corners"), [(1, 4, 4), (2, 7, 6), (9, 24, 16)])
def test_every_block_is_ringed_by_streets(count, corridors, corners):
    cells = [spiral_cell(i) for i in range(count)]
    streets, crossings = street_grid(cells)
    assert (len(streets), len(crossings)) == (corridors, corners)
    for block in blocks(leaves(count)):
        assert sum(touches(block.rect, s[4]) for s in streets) == 4


@pytest.mark.parametrize("name", sorted(TEMPLATES))
def test_templates_tile_the_block_and_face_a_street(name):
    cells = TEMPLATES[name] + ([COURTYARD] if name == "court" else [])
    covered = {(x, y) for x0, y0, x1, y1 in cells for x in range(x0, x1) for y in range(y0, y1)}
    assert covered == {(x, y) for x in range(12) for y in range(12)}
    assert sum((x1 - x0) * (y1 - y0) for x0, y0, x1, y1 in cells) == 144
    for x0, y0, x1, y1 in TEMPLATES[name]:
        assert x0 == 0 or y0 == 0 or x1 == 12 or y1 == 12
