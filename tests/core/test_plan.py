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
    (1, 0): "ccaee20927b699a64d2a02d83643c82f7419bd67aea3e10de0296b635f4bc5fe",
    (9, 0): "ea18614591bc3b276c3d07f5432c77dddb8bc2291ede31fe71514f5bf8cd9fee",
    (9, 1): "49d90a709e7af14cb8fa864e69bb8476fd218f108f30a0d34a0a3dff11b5da78",
    (9, 3): "8f1cf2c784d6fce7acb40898de1313e971dae743ff340aa4e602941790493f08",
    (9, 5): "7763be3900ed68dbc4ced95ed23b20228f950b00c383b48a9f02a051dca5e8fa",
    (9, 7): "5c70a6f26877f4c27b47830fcc72ae34dc43fe9c534a7a24e052943f09a58c35",
    (9, 9): "e630a02853f2c7247822ec52ed4cd2f77ccccc83a076971102330bc1ffd959a6",
    (9, 10): "73dbb165925d64ed911946d56cffd110a7311699fb6df118145b883c840e3203",
}


@pytest.mark.parametrize(("count", "start"), sorted(GOLDEN_PLAN_HASHES))
def test_golden_plan_hashes(count, start):
    assert (PLAN_VERSION, ALGORITHM) == (18, "planner/18")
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
