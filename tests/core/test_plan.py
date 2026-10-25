import json

import pytest

from merkle_city.core.merkle import leaf_hash
from merkle_city.core.plan import ALGORITHM, PLAN_VERSION, build_plan, canonical_json, plan_hash


def leaves(count: int, start: int = 0) -> list[bytes]:
    return [leaf_hash(i.to_bytes(4, "big")) for i in range(start, start + count)]


# Regression goldens: a change here means every city changes. Update them only
# together with a bump of ALGORITHM (or PLAN_VERSION for schema changes).
# (count, first leaf index) -> plan hash. Nine leaves give contemporary cities from 20 (a
# canal on the grid), 1 (a warped seafront), 3 (a three-bend river), 16 (a lake), 0 (a
# radial seafront), 7 (an inland radial), 32 (an inland diagonal) and 10 (an organic
# river); and cyberpunk ones from 5 (inland, warped), 9 (inland, diagonal), 11 (a lake)
# and 33 (a river in the rain).
GOLDEN_PLAN_HASHES = {
    (1, 0): "b9e31a3e57d403d6909b36ff74f1072a43dcabd23bc5b0262e3779b31a1a3f39",
    (9, 0): "2a0260692a7389087e4e16ce19d0f6f4d417e825d31cdb59c17200a8fd691790",
    (9, 1): "57140b059ef4376eb2ec9c6e225fe39ed70669de913126af329d92afd52f53d5",
    (9, 3): "ac8b96089ba743b2ca1f8a645b2edfd98cf69a36a4abf05affaa1a88d5f32791",
    (9, 5): "074acd290d62351c19111538c678385059fd6e45814981284b69d9286d753672",
    (9, 7): "b930915d983b7e918003dbabe0df0411d6f830f2d6a714a5e5a5a4d327c211c3",
    (9, 9): "23e6e34ecb9e531260e2c92606ee5356460fb637dc193f33f1436530f34b4594",
    (9, 10): "bcb6e3ab03e0107201e042ca1ff6524c2aee849125f7ddb930866c81e4cdc208",
    (9, 11): "a1e95f08987eeee7a8d071f8b2b8912c1fb5e77af1b022ec07a151ce621677c0",
    (9, 16): "6ed2592bcba42442bb73d56ba314ddf6493f6d1c7f3568b207726d3c89c99b5f",
    (9, 20): "b123bf1a4ebf4d2176b82d3d166a5bb312acabc1a6610e2dc83214aeb4836eaf",
    (9, 32): "11071b1c209c19a38e4f8ec2f6fc9059ffacb7623c2d48f1a87869040f6383b2",
    (9, 33): "ad8eeed03b5e9b220b7050bc6359afa50de5441e49bc3d7332bcb1550a41a350",
}


@pytest.mark.parametrize(("count", "start"), sorted(GOLDEN_PLAN_HASHES))
def test_golden_plan_hashes(count, start):
    assert (PLAN_VERSION, ALGORITHM) == (23, "planner/23")
    assert plan_hash(build_plan(leaves(count, start))) == GOLDEN_PLAN_HASHES[(count, start)]


def test_plan_is_stable_across_calls():
    assert canonical_json(build_plan(leaves(30))) == canonical_json(build_plan(leaves(30)))


def test_plan_summary_fields():
    plan = build_plan(leaves(30))
    assert plan["units"] == "mm"
    assert plan["leaf_count"] == 30
    assert plan["group_size"] == 4
    assert len(plan["blocks"]) == 8
    assert plan["terrain_seed"] == leaves(1)[0].hex()


def test_site_is_a_square_that_shows_the_water():
    canal = build_plan(leaves(9, 20))
    x0, y0, x1, y1 = canal["site"]["rect"]
    assert x1 - x0 == y1 - y0
    assert canal["water"]["kind"] == "canal" and canal["site"]["water"]
    assert any(s["kind"] == "canal" for s in canal["streets"])
    assert any(x["bridge"] for x in canal["intersections"])
    sea = build_plan(leaves(9, 1))
    assert sea["water"]["kind"] == "sea" and sea["site"]["water"] and sea["site"]["promenade"]
    river = build_plan(leaves(9, 3))
    assert river["water"]["kind"] == "river" and river["water"]["river"]["bends"] == 3
    assert any(s["bridges"] for s in river["streets"])


def test_lighting_follows_time_of_day():
    plan = build_plan(leaves(9))
    lit = plan["lighting"]["lit_permille"]
    assert (max(lit.values()) == 0) == (plan["traits"]["time_of_day"] == "day")
    assert plan["lighting"]["lamps_on"] == (plan["traits"]["time_of_day"] != "day")


def test_canonical_json_round_trips():
    plan = build_plan(leaves(10))
    assert json.loads(canonical_json(plan)) == plan


def test_floats_are_rejected():
    plan = build_plan(leaves(1))
    plan["blocks"][0]["polygons"][0][0][0] = 0.5
    with pytest.raises(TypeError, match=r"blocks\[0\]\.polygons\[0\]\[0\]\[0\]"):
        canonical_json(plan)
