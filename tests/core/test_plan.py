import json

import pytest

from merkle_city.core.merkle import leaf_hash
from merkle_city.core.plan import ALGORITHM, PLAN_VERSION, build_plan, canonical_json, plan_hash


def leaves(count: int, start: int = 0) -> list[bytes]:
    return [leaf_hash(i.to_bytes(4, "big")) for i in range(start, start + count)]


# Regression goldens: a change here means every city changes. Update them only
# together with a bump of ALGORITHM (or PLAN_VERSION for schema changes).
# (count, first leaf index) -> plan hash. Nine leaves from 0, 1, 3 and 5 give a canal,
# a seafront, a three-bend river and an inland city (the last two on warped grids); from
# 7, 9 and 10, a radial, a diagonal and an organic layout.
GOLDEN_PLAN_HASHES = {
    (1, 0): "dd6bf23412980dbfa63d8723090c0fb1e0e27575d0c14ca687d768420d2efade",
    (9, 0): "9920d64fb9ebb180aca6e6ebe480edc3a9001781c6ccbfa56fb07a203308d017",
    (9, 1): "66c7466191b0832ab0c056dc16cecce78133e15168301a56656f0cb31208fbb2",
    (9, 3): "4aa0bf158b5505e9f276e35557853f64c7fcfb2ef448da70765c9de0f6415fea",
    (9, 5): "25cc18e2180dfd964ce1ef408c1ec944e79160f3efd73dfb4b714cf9bf608250",
    (9, 7): "e9622709d0f9c17d8243b1260407ca9742775d10cb6e8fc9ca54b2b25d39316e",
    (9, 9): "209a48eccbddc9d65ee5eb18519cb7e850646a267cfdddc7c0b5590ac3e2a068",
    (9, 10): "3d8de514163034bccc95b99d0e27c23cfb84b6b3ccb1cf052f6bc3d5a519e289",
}


@pytest.mark.parametrize(("count", "start"), sorted(GOLDEN_PLAN_HASHES))
def test_golden_plan_hashes(count, start):
    assert (PLAN_VERSION, ALGORITHM) == (17, "planner/17")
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
    canal = build_plan(leaves(9, 0))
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
