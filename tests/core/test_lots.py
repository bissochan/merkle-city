from hashlib import sha256

import pytest

from merkle_city.core.layouts import plan_layout
from merkle_city.core.lots import (
    chamfer,
    cut,
    fit,
    from_frame,
    frontage,
    inscribed_rect,
    inset_edges,
    is_simple,
    subdivide,
)
from merkle_city.core.network import build_network
from merkle_city.core.poly import area2, polygon_within, polygons_overlap, rect_polygon
from merkle_city.core.rng import Stream


def test_a_cut_splits_a_square_into_two_halves_on_its_edge():
    square = rect_polygon((0, 0, 10_000, 10_000))
    left, right = cut(square, (5_000, 0), (0, 1))
    assert area2(left) == area2(right) == 100_000_000
    assert frontage(left, square) == frontage(right, square) == 20_000
    assert cut(square, (20_000, 0), (0, 1)) is None


def test_a_slanted_cut_stays_inside():
    square = rect_polygon((0, 0, 10_000, 10_000))
    for piece in cut(square, (3_333, 3_333), (7, 3)):
        assert polygon_within(square, piece)


@pytest.mark.parametrize("name", ["warped", "organic", "diagonal", "radial"])
def test_lots_cover_blocks_and_buildings_fit(name):
    net = build_network(plan_layout(name, sha256(name.encode()).digest()))
    for cell, parts in net.faces.items():
        for part in parts:
            lots = subdivide(part, Stream(b"lots", str(cell)), 1_000_000_000, 150_000_000,
                             8_000)  # fmt: skip
            missing = area2(part) - sum(map(area2, lots))
            assert 0 <= missing <= 2 * 400_000_000 // 1_000  # slivers under a millimetre
            assert not any(polygons_overlap(a, b) for i, a in enumerate(lots) for b in lots[:i])
            for lot in lots:
                assert polygon_within(part, lot)
                found = fit(lot, part)
                if found is None:
                    continue
                frame, rect, fronts = found
                assert fronts[0] == "s"
                world = [from_frame(tuple(frame["origin"]), frame["heading"], p)
                         for p in rect_polygon(rect)]  # fmt: skip
                assert polygon_within(lot, world)


def test_inscribed_squares():
    assert inscribed_rect(rect_polygon((0, 0, 48_000, 48_000)), square=True) == (
        0, 0, 48_000, 48_000)  # fmt: skip
    triangle = ((0, 0), (30_000, 0), (0, 30_000))
    rect = inscribed_rect(triangle)
    assert polygon_within(triangle, rect_polygon(rect))
    assert (rect[2] - rect[0]) * (rect[3] - rect[1]) >= 200_000_000


def test_insets_and_blunt_prows():
    square = rect_polygon((0, 0, 10_000, 10_000))
    # Edge k runs from vertex k: the east and west sides move 0.6 m in.
    assert inset_edges(square, [0, 600, 0, 600]) == (
        (600, 0), (9_400, 0), (9_400, 10_000), (600, 10_000))  # fmt: skip
    assert inset_edges(square, [6_000] * 4) is None
    sharp = ((0, 0), (40_000, 0), (0, 12_000))
    blunt = chamfer(sharp, 2_500, 500)
    assert len(blunt) == 4 and polygon_within(sharp, blunt)
    assert is_simple(blunt) and not is_simple(((0, 0), (10, 10), (10, 0), (0, 10)))
