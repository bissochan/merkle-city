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
    (1, 0): "becc5b038066caea40b60f93394ecdbaab31dd12f970806982534357831de3b6",
    (9, 0): "24041784e26fdc9d3fbaef1c2aa246f40a4fc4a170946fce395fba57abe5a7b7",
    (9, 1): "6234c394a77b76ed76af2e309156eba27cc6c11adbb9559d742bcc94f61feafb",
    (9, 3): "c30f4443e9ceb00c18a0df14dcd07bdf7682ad2481f1bea739266bd92d929538",
    (9, 5): "9a3bc252a0f19868d07ce9ea7881bf1867f487a3a7118fccc5671a90fd3e4768",
    (9, 7): "13ce16e23bb246baa4bd5f941c2debdfb12ab6dfd8a56474a656df9cb70e69fb",
    (9, 9): "463e5f783677b8f80863c8851eb44ced8d3713e3382197ea8570209baae27e6f",
    (9, 10): "cfdf0612a93d8605cd96ca5d9c0c30ba9b57930cdf387d0e7467f748ff1827e6",
    (9, 11): "f36c4bcf1ca4efb28fd3d41ac844a6660edb9520f6f04fd4aa6ed0e52902c55e",
    (9, 20): "992b93f5e1b227a76ae01ac219bd4ce656e6f93b1803b0229c537b452437dd69",
}


@pytest.mark.parametrize(("count", "start"), sorted(GOLDEN_PLAN_HASHES))
def test_golden_plan_hashes(count, start):
    assert (PLAN_VERSION, ALGORITHM) == (21, "planner/21")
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
