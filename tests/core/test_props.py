from hashlib import sha256

from merkle_city.core.geometry import contains
from merkle_city.core.greenery import garden_trees, median_trees, plan_variants, scatter
from merkle_city.core.landmarks import plan_landmarks
from merkle_city.core.plan import build_plan
from merkle_city.core.props import (
    FULL_WIDTH_MM,
    TYPE_NAMES,
    plan_lamps,
    plan_vehicles,
    vehicle_footprint,
)
from merkle_city.core.rng import Stream

STREAM = Stream(bytes(32), "test")
STREET = (0, 0, 200_000, 12_000)


def test_vehicles_stay_in_their_lanes_and_never_touch():
    vehicles = plan_vehicles(STREET, "street", "centre", STREAM)
    footprints = sorted(vehicle_footprint(v) for v in vehicles)
    assert vehicles and all(contains(STREET, f) for f in footprints)
    for lane in (0, 6_000):
        row = [f for f in footprints if f[1] < 6_000] if lane == 0 else [
            f for f in footprints if f[1] >= 6_000]  # fmt: skip
        assert all(a[2] <= b[0] for a, b in zip(row, row[1:], strict=False))
    # Right-hand traffic: the lower lane runs towards +x.
    assert {v[2] for v in vehicles if v[1] < 6_000} == {0}
    assert "bus" not in {TYPE_NAMES[v[3]] for v in vehicles}


def test_no_props_on_narrowed_or_pedestrian_roads():
    narrowed = (0, 0, 200_000, FULL_WIDTH_MM["street"] - 1)
    assert plan_vehicles(narrowed, "street", "centre", STREAM) == []
    assert plan_lamps(narrowed, "street", STREAM) == []
    assert plan_vehicles((0, 0, 6_000, 100_000), "lane", "centre", STREAM) == []
    assert plan_lamps((0, 0, 6_000, 100_000), "lane", STREAM)


def test_lamps_alternate_sides_inside_the_road():
    lamps = plan_lamps(STREET, "street", STREAM)
    assert len(lamps) >= 5
    assert all(contains(STREET, (x, y, x, y)) for x, y, _ in lamps)
    sides = [y > 6_000 for _, y, _ in lamps]
    assert all(a != b for a, b in zip(sides, sides[1:], strict=False))


def test_trees_avoid_and_stay_inside():
    park = (0, 0, 60_000, 40_000)
    pond = (20_000, 10_000, 40_000, 30_000)
    trees = scatter(park, 9_000, (1, 1), 3_000, STREAM, [pond])
    assert trees
    assert all(contains((3_000, 3_000, 57_000, 37_000), (x, y, x, y)) for x, y, *_ in trees)
    assert not any(contains(pond, (x, y, x, y)) for x, y, *_ in trees)


def test_garden_trees_stay_in_the_yard():
    lot, house = (0, 0, 20_000, 30_000), (4_000, 6_000, 16_000, 18_000)
    for i in range(20):
        for x, y, *_ in garden_trees(lot, house, Stream(bytes([i]), "g")):
            assert contains(lot, (x, y, x, y)) and not contains(house, (x, y, x, y))


def test_median_trees_run_along_the_centre_line():
    avenue = (0, 0, 24_000, 224_000)
    trees = median_trees(avenue, STREAM)
    assert trees and {x for x, *_ in trees} == {12_000}


def test_variants_depend_on_the_terrain_seed_only():
    assert plan_variants(b"a") == plan_variants(b"a") != plan_variants(b"b")


def test_landmarks_are_distinct_and_lighthouses_need_a_coast():
    for i in range(40):
        plan = build_plan([sha256(bytes([i, k])).digest() for k in range(9)])
        kinds = [lm["kind"] for lm in plan["landmarks"]]
        assert len(kinds) == len(set(kinds)) <= 3
        if plan["water"]["kind"] != "coast":
            assert "lighthouse" not in kinds
        again = plan_landmarks(bytes.fromhex(plan["root"]), plan["neighbourhoods"],
                               plan["site"]["fill"], [], False)  # fmt: skip
        assert "lighthouse" not in [lm["kind"] for lm in again]
