from hashlib import sha256

import pytest

from merkle_city.core.bridges import merge, plan_bridges
from merkle_city.core.geometry import height, width
from merkle_city.core.water import (
    COAST_DISTANCE_MM,
    MIN_ROAD_WIDTH_MM,
    RIVER_WIDTH_MM,
    Water,
    clip_road,
    is_mostly_water,
    plan_water,
)


def seed(i: int) -> bytes:
    return sha256(i.to_bytes(4, "big")).digest()


RIVER_X = Water("river", [(-1_000_000, 0, 1_000_000, 50_000)], flow="x")


def test_inland_has_no_water():
    assert plan_water("inland", seed(0)) == Water("none")


@pytest.mark.parametrize("i", range(20))
def test_river_band_width_and_flow(i):
    water = plan_water("river", seed(i))
    [band] = water.rects
    across = height(band) if water.flow == "x" else width(band)
    assert RIVER_WIDTH_MM[0] <= across <= RIVER_WIDTH_MM[1]
    assert water == plan_water("river", seed(i))


@pytest.mark.parametrize("i", range(20))
def test_coast_never_covers_the_centre_cell(i):
    water = plan_water("coast", seed(i))
    assert water.side in ("north", "east", "south", "west")
    assert not is_mostly_water((-100_000, -100_000, 100_000, 100_000), water)
    distance = min(abs(value) for value in water.rects[0] if abs(value) < 2_000_000)
    assert COAST_DISTANCE_MM[0] <= distance <= COAST_DISTANCE_MM[1]


def test_road_crossing_the_river_gets_a_bridge():
    land, bridge = clip_road((0, -100_000, 12_000, 100_000), RIVER_X)
    assert land == [(0, -100_000, 12_000, 0), (0, 50_000, 12_000, 100_000)]
    assert bridge == (0, 0, 12_000, 50_000)


def test_road_along_the_river_loses_its_wet_part():
    land, bridge = clip_road((-100_000, 40_000, 100_000, 60_000), RIVER_X)
    assert bridge is None
    assert land == [(-100_000, 50_000, 100_000, 60_000)]


def test_dry_slivers_are_not_roads():
    land, _ = clip_road((-100_000, 45_000, 100_000, 50_000 + MIN_ROAD_WIDTH_MM - 1), RIVER_X)
    assert land == []


def test_coast_has_no_bridges():
    sea = Water("coast", [(0, -1_000_000, 1_000_000, 1_000_000)], side="east")
    land, bridge = clip_road((-50_000, 0, 50_000, 12_000), sea)
    assert bridge is None and land == [(-50_000, 0, 0, 12_000)]


def test_merge_uses_the_flow_not_the_piece_shape():
    # Regression: the second piece is wider (24 m) than long (14 m) but still runs along y.
    pieces = [
        ("av_v_0_m1", (0, -147_700, 24_000, -112_000)),
        ("av_v_0_0", (0, -112_000, 24_000, -97_909)),
    ]
    assert merge(pieces, "y") == [("av_v_0_0", (0, -147_700, 24_000, -97_909))]


def test_bridges_need_a_road_on_both_banks():
    candidates = [("a", (0, 0, 12_000, 50_000)), ("b", (100_000, 0, 112_000, 50_000))]
    roads = [(0, -50_000, 12_000, 0), (0, 50_000, 12_000, 100_000), (100_000, -50_000, 112_000, 0)]
    bridges = plan_bridges(candidates, roads, "x", seed(0))
    assert [b["id"] for b in bridges] == ["br_a"]
    assert bridges[0]["span"] == 50_000 and bridges[0]["axis"] == "y"


def test_bridge_styles_respect_span():
    for span in (40_000, 70_000):
        candidates = [(f"r{i}", (i * 20_000, 0, i * 20_000 + 12_000, span)) for i in range(60)]
        roads = [(i * 20_000, -10, i * 20_000 + 12_000, 0) for i in range(60)]
        roads += [(i * 20_000, span, i * 20_000 + 12_000, span + 10) for i in range(60)]
        styles = {b["style"] for b in plan_bridges(candidates, roads, "x", seed(1))}
        assert ("suspension" in styles) == (span >= 45_000)
        assert ("arch" in styles) == (span <= 60_000)
