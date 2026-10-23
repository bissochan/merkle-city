"""Validity of the inside of neighbourhoods: the measurable part of "a sensible city"."""

from hypothesis import given, settings
from hypothesis import strategies as st

from merkle_city.core.district import (
    MIN_BLOCK_SIDE_MM,
    area,
    build_district,
    zone_for,
)
from merkle_city.core.layout import Neighbourhood, neighbourhoods
from merkle_city.core.merkle import leaf_hash


def neighbourhood(seed: bytes, index: int) -> Neighbourhood:
    """The neighbourhood at spiral position `index`, with an arbitrary seed."""
    real = neighbourhoods([leaf_hash(i.to_bytes(4, "big")) for i in range(index + 1)])[index]
    return Neighbourhood(**{**real.__dict__, "seed": seed})


def overlaps(a, b) -> bool:
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def inside(inner, outer) -> bool:
    return (
        outer[0] <= inner[0]
        and outer[1] <= inner[1]
        and inner[2] <= outer[2]
        and inner[3] <= outer[3]
    )


def side_is_on_road(block, side: str, streets, cell) -> bool:
    """The whole side of a block lies on the cell edge (avenue) or on one street's edge."""
    x0, y0, x1, y1 = block
    if side in ("left", "right"):
        x = x0 if side == "left" else x1
        if x in (cell[0], cell[2]):
            return True
        edge = 2 if side == "left" else 0
        return any(s[edge] == x and s[1] <= y0 and y1 <= s[3] for s in streets)
    y = y0 if side == "bottom" else y1
    if y in (cell[1], cell[3]):
        return True
    edge = 3 if side == "bottom" else 1
    return any(s[edge] == y and s[0] <= x0 and x1 <= s[2] for s in streets)


def lot_faces_block_edge(lot, block) -> bool:
    return lot[0] == block[0] or lot[1] == block[1] or lot[2] == block[2] or lot[3] == block[3]


seeds = st.binary(min_size=32, max_size=32)
indices = st.integers(min_value=0, max_value=63)


@settings(max_examples=150, deadline=None)
@given(seeds, indices)
def test_district_is_valid(seed, index):
    n = neighbourhood(seed, index)
    district = build_district(n, "classic")
    cell = (*n.min_mm, *n.max_mm)
    streets = [tuple(s["rect"]) for s in district["streets"]]
    blocks = {b["id"]: tuple(b["rect"]) for b in district["blocks"]}
    lots = [(lot["block"], tuple(lot["rect"])) for lot in district["lots"]]

    # Streets and blocks tile the cell exactly.
    pieces = streets + list(blocks.values())
    assert all(inside(p, cell) for p in pieces)
    assert all(not overlaps(a, b) for i, a in enumerate(pieces) for b in pieces[i + 1 :])
    assert sum(area(p) for p in pieces) == area(cell)

    # Every block side borders a road, and is never thinner than the minimum.
    for block in blocks.values():
        assert min(block[2] - block[0], block[3] - block[1]) >= MIN_BLOCK_SIDE_MM
        for side in ("left", "right", "bottom", "top"):
            assert side_is_on_road(block, side, streets, cell)

    # Lots tile their block, and every lot faces the block edge, hence a road.
    for block_id, block in blocks.items():
        block_lots = [rect for owner, rect in lots if owner == block_id]
        assert all(inside(rect, block) for rect in block_lots)
        assert all(
            not overlaps(a, b) for i, a in enumerate(block_lots) for b in block_lots[i + 1 :]
        )
        assert sum(area(rect) for rect in block_lots) == area(block)
        assert all(lot_faces_block_edge(rect, block) for rect in block_lots)


@settings(max_examples=60, deadline=None)
@given(seeds, indices)
def test_plazas_and_parks(seed, index):
    n = neighbourhood(seed, index)
    uses = [lot["use"] for lot in build_district(n, "classic")["lots"]]
    assert (uses.count("plaza") == 1) == (n.ring <= 1)
    if index % 4 == 3:
        assert "park" in uses


def test_zone_by_ring():
    assert [zone_for(ring) for ring in range(6)] == [
        "centre",
        "mixed",
        "residential",
        "residential",
        "green",
        "green",
    ]


def test_ids_are_unique_and_stable():
    n = neighbourhood(bytes(32), 5)
    first, second = build_district(n, "classic"), build_district(n, "classic")
    assert first == second
    ids = [s["id"] for s in first["streets"]] + [b["id"] for b in first["blocks"]]
    ids += [lot["id"] for lot in first["lots"]]
    assert len(ids) == len(set(ids))
    assert all(i.startswith("q05_") for i in ids)
