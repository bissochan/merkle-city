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
    (1, 0): "a34a294eab5f06a9ff55bb6b8d3329e982ca52b41dc5ef5e59a19d783a81dc70",
    (9, 0): "c5ff67e640c284aa0c82d58883e8b828927bbbab8d9545dc16d62f0b3f14cd79",
    (9, 1): "ceb63f118a40caf0601ef3ed5ce480168d64a81cc63b481f5d7109ea8351c56d",
    (9, 3): "9ae8670aa808238308c17a82c986866faa600e880f340bdfe52457802950c78f",
    (9, 5): "1a84b5603ae130052a211f89d58ddd84346f4c2370a11b76c86f531eca3967a3",
    (9, 7): "caae9a9f1eaed471a9b870a3d4d9bf58ddcd5742b15804ce3c5b49d25266ae26",
    (9, 9): "e2334e43af978f8594d988172fabe44e1b9f04e47eccef2f55411a1225b42f9e",
    (9, 10): "8d75bd4b798fba4da7621b200ed60b29fcfc1566f3de2e31c59a78e929dd32a6",
}


@pytest.mark.parametrize(("count", "start"), sorted(GOLDEN_PLAN_HASHES))
def test_golden_plan_hashes(count, start):
    assert (PLAN_VERSION, ALGORITHM) == (19, "planner/19")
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
