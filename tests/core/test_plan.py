import json

import pytest

from merkle_city.core.merkle import leaf_hash
from merkle_city.core.plan import ALGORITHM, PLAN_VERSION, build_plan, canonical_json, plan_hash


def leaves(count: int, start: int = 0) -> list[bytes]:
    return [leaf_hash(i.to_bytes(4, "big")) for i in range(start, start + count)]


# Regression goldens: a change here means every city changes. Update them only
# together with a bump of ALGORITHM (or PLAN_VERSION for schema changes).
# (count, first leaf index) -> plan hash. Nine leaves from 0, 1, 3 and 5 give a canal,
# a seafront, a three-bend river and an inland city.
GOLDEN_PLAN_HASHES = {
    (1, 0): "1ba497224ab759604c50b105d9056dced424736f1f4443ea3ed6f41e63f7202a",
    (9, 0): "d8e6f8122df036c090f8d2615b672b26d02368e3585042e7ba9347a041d2dfe6",
    (9, 1): "2ffb28ba26d013771add10eb9cb748b5924ff94b8796604bcd43e3e4d0523cf3",
    (9, 3): "4101347ca868050d60f93a9c0534023485b7666f08c8677b116c60559c5cdda5",
    (9, 5): "c97182658c4db01e9e7e91732a67f746b75eda4a59656fc3d85f4bbfe94a1fbe",
}


@pytest.mark.parametrize(("count", "start"), sorted(GOLDEN_PLAN_HASHES))
def test_golden_plan_hashes(count, start):
    assert (PLAN_VERSION, ALGORITHM) == (14, "planner/14")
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
    plan["blocks"][0]["rect"][0] = 0.5
    with pytest.raises(TypeError, match=r"blocks\[0\]\.rect\[0\]"):
        canonical_json(plan)
