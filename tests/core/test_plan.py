import json

import pytest

from merkle_city.core.merkle import leaf_hash
from merkle_city.core.plan import ALGORITHM, PLAN_VERSION, build_plan, canonical_json, plan_hash


def leaves(count: int, start: int = 0) -> list[bytes]:
    return [leaf_hash(i.to_bytes(4, "big")) for i in range(start, start + count)]


# Regression goldens: a change here means every city changes. Update them only
# together with a bump of ALGORITHM (or PLAN_VERSION for schema changes).
# (count, first leaf index) -> plan hash. Nine leaves from 20, 1, 3, 5 and 11 give a
# canal (on the grid), a seafront, a three-bend river, an inland city and a lake; from 0,
# 7, 9 and 10, a radial seafront, a radial, a diagonal and an organic layout.
GOLDEN_PLAN_HASHES = {
    (1, 0): "a35f92bf7c76eb2d8eb5d29b86d5b2d73b74be8f604d6f0646527291810cb475",
    (9, 0): "fd9f2485dad2b156bb85cd2ffd8e2a189e5d5af774f820e4e8d83593a4c1793f",
    (9, 1): "fb1ae5c6cccd26e51d25ce3c2a498bb0b08769b8ea290fb830a577785d805fe4",
    (9, 3): "85ea426e6470ea8dbfdcf32905d7abcb5ab711f484d3bc99b99c043eaecb9769",
    (9, 5): "71242b53b1865c47cc2c0e46552c361ba2b17ba0a72b2a20181822b5c0deb690",
    (9, 7): "9ef647c2d62922b185e2197c44c54efe443d010796e2bf5382e9cf76ee364421",
    (9, 9): "9aa07254f43dffadb88ace8f7605b54eafb64641e8cc20f1853a3d8284341f61",
    (9, 10): "782e4eefa2210aafc41d1676c34a885961149ca285bf8b6cb60c911c92521d6a",
    (9, 11): "639e055d6cdabe615609f90d1bfe94f739a38553cd67ffdee3dcdb85ac7e1736",
    (9, 20): "7a54edac46587717ff5ea57fe6ad9716460383d1dd7927f00ba3338b64b05309",
}


@pytest.mark.parametrize(("count", "start"), sorted(GOLDEN_PLAN_HASHES))
def test_golden_plan_hashes(count, start):
    assert (PLAN_VERSION, ALGORITHM) == (22, "planner/22")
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
