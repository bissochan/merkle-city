import json

import pytest

from merkle_city.core.merkle import leaf_hash
from merkle_city.core.plan import ALGORITHM, PLAN_VERSION, build_plan, canonical_json, plan_hash


def leaves(count: int, start: int = 0) -> list[bytes]:
    return [leaf_hash(i.to_bytes(4, "big")) for i in range(start, start + count)]


# Regression goldens: a change here means every city changes. Update them only
# together with a bump of ALGORITHM (or PLAN_VERSION for schema changes).
# (count, first leaf index) -> plan hash. Nine leaves give contemporary cities from 1 (a
# warped seafront), 3 (a three-bend river), 5 (inland, warped), 7 (an inland radial), 9 (an
# inland diagonal), 11 (a lake), 35 (a canal on the grid) and 51 (inland, organic);
# cyberpunk ones from 4 (an organic seafront), 15 (a river in the rain), 26 (an inland
# grid in the rain) and 45 (a lake); and metropolises from 0 (inland, warped), 8 (an inland
# diagonal), 13 (a river on the grid), 23 (a canal), 32 (a diagonal seafront) and 2 (a
# radial by a lake).
GOLDEN_PLAN_HASHES = {
    (1, 0): "5df7aa5535d0bef09770a0e68218fd051e9dda4aae8c4142084b26f57851f475",
    (9, 0): "1b5f30193e6e9e801d2df812e4bf68fa81c86d1138a846c666c8386d589564d4",
    (9, 1): "aba4057088b5bb4d54173d81e76af052e74898ad98b41171eb41ab997afca748",
    (9, 2): "f3c3b9c84f372b53c788a2c5c8c35c21ad3755dd5d3442563d619e24e1e09bed",
    (9, 3): "25b96b4fec6889c0bcbd7c5bd284f1a7a0181132caf6f623c2c7be28205a7fca",
    (9, 4): "a149fa0dcb3d3cb1941a6d7c68e48d5aff1f703da5f52f7f28da2177e44b949f",
    (9, 5): "6f9228f4e76b328145976b076e89b48585f95eaf8598a0bbe4d0beacec157e95",
    (9, 7): "9c101fc79a3fdd5466e26dd84a0456ab0c9f2ff77a0711bef3affb7c7132f4bb",
    (9, 8): "2fe61e545e93037755303446e3ef8a646335bc8c4420c99a19aa047745823606",
    (9, 9): "ceec9a0f4ba2fab09fcc80a3cb52df4814f3b18cf2edb126967592756fc2be07",
    (9, 11): "3746a9a79d5d61ca4b090abd4c98f8eeffc6664c625655fc2e6fb9e9683e2a5f",
    (9, 13): "430a3920ef04ef6e4550b622e4aae25de327d958c6997e69a6b944e3e0f4ccb1",
    (9, 15): "30982938430e204106274b9aebdaa0d9d246171d0c006353930fa78891b20571",
    (9, 23): "532b55129756a87deabb19eaf3dc9f179df5b96c37d5db9b4b8e13fcf72fd5e3",
    (9, 26): "95bdd824a5feaeaf9586e1bba0c1d760032291e536e306c63ac8655c04a0c273",
    (9, 32): "dea239a163ad6e470e3a05a725540747fec613f8d0958de79c47f3165fc8d471",
    (9, 35): "52b2d8e76c7f6c42cbd299d2370e730a87211007bdbdfa74455da8a4e9517696",
    (9, 45): "ccda42ca3350d9eebee611e71e9d361b694502a698635e6d65d0ba134f0dff6e",
    (9, 51): "4c191c47f432f37b0de369ee4a0bb70b1e39fe7a936800db126d1e406c33c895",
}


@pytest.mark.parametrize(("count", "start"), sorted(GOLDEN_PLAN_HASHES))
def test_golden_plan_hashes(count, start):
    assert (PLAN_VERSION, ALGORITHM) == (24, "planner/24")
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
    canal = build_plan(leaves(9, 35))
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
