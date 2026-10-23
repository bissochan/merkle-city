import json

import pytest

from merkle_city.core.merkle import leaf_hash
from merkle_city.core.plan import ALGORITHM, PLAN_VERSION, build_plan, canonical_json, plan_hash


def leaves(count: int, start: int = 0) -> list[bytes]:
    return [leaf_hash(i.to_bytes(4, "big")) for i in range(start, start + count)]


# Regression goldens: a change here means every city changes. Update them only
# together with a bump of ALGORITHM (or PLAN_VERSION for schema changes).
# (count, first leaf index) -> plan hash; (100, 3) is a river city with bridges.
GOLDEN_PLAN_HASHES = {
    (1, 0): "7379f7aa15d5edb95eaaf20f5d79966920437e649ef2c5b306f36f981db1ea96",
    (100, 0): "9be96deb240d830f86bfe12f2658310972b99e6d35f10a62925edb1a48c96309",
    (100, 3): "1bbdee7af53e0dbb0032fdfd7398ccb001885f8c1fd9ceb4954bf5b6d14c8c41",
}


@pytest.mark.parametrize(("count", "start"), sorted(GOLDEN_PLAN_HASHES))
def test_golden_plan_hashes(count, start):
    assert (PLAN_VERSION, ALGORITHM) == (6, "planner/6")
    assert plan_hash(build_plan(leaves(count, start))) == GOLDEN_PLAN_HASHES[(count, start)]


def test_plan_is_stable_across_calls():
    assert canonical_json(build_plan(leaves(100))) == canonical_json(build_plan(leaves(100)))


def test_plan_summary_fields():
    plan = build_plan(leaves(100))
    assert plan["units"] == "mm"
    assert plan["leaf_count"] == 100
    assert plan["block_size"] == 2
    assert len(plan["neighbourhoods"]) == 50
    assert plan["terrain_seed"] == leaves(1)[0].hex()


def test_site_is_a_square_around_the_cells():
    plan = build_plan(leaves(100, 3))
    x0, y0, x1, y1 = plan["site"]["rect"]
    assert x1 - x0 == y1 - y0
    assert x0 < plan["bounds"]["min"][0] and plan["bounds"]["max"][1] < y1
    assert plan["site"]["water"]  # the river crosses the slab


def test_lighting_follows_time_of_day():
    plan = build_plan(leaves(100))
    lit = plan["lighting"]["lit_permille"]
    assert (max(lit.values()) == 0) == (plan["traits"]["time_of_day"] == "day")
    buildings = [lot["building"] for n in plan["neighbourhoods"] for lot in n["lots"]
                 if "building" in lot]  # fmt: skip
    assert all(0 <= b["lit_seed"] < 2**32 and b["bay"] > 0 for b in buildings)


def test_canonical_json_round_trips():
    plan = build_plan(leaves(10))
    assert json.loads(canonical_json(plan)) == plan


def test_floats_are_rejected():
    plan = build_plan(leaves(1))
    plan["neighbourhoods"][0]["min"][0] = 0.5
    with pytest.raises(TypeError, match=r"neighbourhoods\[0\]\.min\[0\]"):
        canonical_json(plan)
