import json

import pytest

from merkle_city.core.merkle import leaf_hash
from merkle_city.core.plan import ALGORITHM, PLAN_VERSION, build_plan, canonical_json, plan_hash


def leaves(count: int, start: int = 0) -> list[bytes]:
    return [leaf_hash(i.to_bytes(4, "big")) for i in range(start, start + count)]


# Regression goldens: a change here means every city changes. Update them only
# together with a bump of ALGORITHM (or PLAN_VERSION for schema changes).
# (count, first leaf index) -> plan hash; (9, 0) is a seafront, (9, 3) a canal city.
GOLDEN_PLAN_HASHES = {
    (1, 0): "400212d63bada93f39f904487c208cacbca5a15ce471fd37792ce516a08df518",
    (9, 0): "1249fccdd3c8d082b8e40d9049528100b763f4ea238fb5eefc8485b609b9f91f",
    (9, 3): "6402a957f31f30581b46883f1339566b380f0db23fed580b63bf1b50de16808a",
}


@pytest.mark.parametrize(("count", "start"), sorted(GOLDEN_PLAN_HASHES))
def test_golden_plan_hashes(count, start):
    assert (PLAN_VERSION, ALGORITHM) == (7, "planner/7")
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
    plan = build_plan(leaves(9, 3))
    x0, y0, x1, y1 = plan["site"]["rect"]
    assert x1 - x0 == y1 - y0
    assert plan["water"]["kind"] == "canal" and plan["site"]["water"]
    assert any(s["kind"] == "canal" for s in plan["streets"])
    assert any(x["bridge"] for x in plan["intersections"])
    sea = build_plan(leaves(1, 0))
    assert sea["water"]["kind"] == "sea" and sea["site"]["water"] and sea["site"]["promenade"]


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
