import json

import pytest

from merkle_city.core.merkle import leaf_hash
from merkle_city.core.plan import ALGORITHM, PLAN_VERSION, build_plan, canonical_json, plan_hash


def leaves(count: int, start: int = 0) -> list[bytes]:
    return [leaf_hash(i.to_bytes(4, "big")) for i in range(start, start + count)]


# Regression goldens: a change here means every city changes. Update them only
# together with a bump of ALGORITHM (or PLAN_VERSION for schema changes).
# (count, first leaf index) -> plan hash. Nine leaves give contemporary cities from 1 (a
# warped seafront), 29 (a river), 48 (inland, warped), 11 (a lake), 35 (a canal on the
# grid), 10 (a five-bend organic river) and 2 (an organic seafront); cyberpunk ones from 0
# (a seafront on the grid), 5 (inland, warped), 18 (a diagonal river in the rain) and 24 (a
# radial seafront in the rain); metropolises from 4 (a lake on the grid), 14 (a radial
# river), 41 (a canal), 15 (a diagonal seafront) and 60 (a seafront on the grid); Roman
# towns from 3 (inland, grid), 16 (a lake), 49 (a river) and 50 (a radial seafront); and
# medieval towns from 13 (inland, organic), 9 (a warped river), 25 (a radial river), 28 (a
# lake) and 36 (a seafront).
GOLDEN_PLAN_HASHES = {
    (1, 0): "7385d39e4131002daf9fe8099522dec025b7ba9d1d4987f9e97f4136a36c9613",
    (9, 0): "31ade679f661bef63c5c079606231ff94328a9bff6c96c748638cfabb936ddcc",
    (9, 1): "297ccf75d5df5ae61793807fedf7ab6fa6d8cdeeadf9a8cdb414f9895efc0069",
    (9, 2): "3064d913cb5904259c8d46741f8d671216e69a259a3812ca813aeba312ebd021",
    (9, 3): "896c5fe8e7844b1684e79bdfcc40e4a4cdd047046f08fe2cd5f1b1d02dbaf36d",
    (9, 4): "8f088a28c8571dd133cc94c5f1bf11e81a472f10ae83a4d8a0b2839cab93774d",
    (9, 5): "d575635e05bf1b1f2699657b548b4bf1ddf7194882d0f9e76aa22cef01b677b4",
    (9, 9): "4f93daef0f62a9f9e698b2a875cbcc4e1dcb6fe7e5522d5699a78f565f9a0399",
    (9, 10): "8ec6c0f543678f4feaf9b710bddd1fdea29c55553416146848c7c382f9c7d46b",
    (9, 11): "7d86effd278490a7211e1ed5fab044a8aba06b3d9f5a7c82f2edcb56c9553cb6",
    (9, 13): "5411c82b020a506bf7f1cdeda2db227a0a2256a7ddb6c95e5b1a1b41661991b1",
    (9, 14): "c29c7e3db253ab6d441a5cd7e1f7adcd76e02b49e6b9278be76edcfca6499128",
    (9, 15): "e38854768752c262ad5fa61060644b485b485df5d801ff4b66c9d03d7a1c95ab",
    (9, 16): "a4bff1db4cbc4180086a0b8b292bb4ceebfd8bf3e6d5a3875378b039c31a0c54",
    (9, 18): "ba5e70c9d2f8516056f5fe425f16cf6b89def803afc562674a8d67f8c5e9a6d6",
    (9, 24): "6086717ca9a7b666f3c73921699f77c1f049bf2aa5f59ecdd23d7960017215f1",
    (9, 25): "8c6f287d0c4ed12fc5e7a84cb56894665de1cadc3e60e0b261d065b0ccd7082b",
    (9, 28): "047e4e3df173b02939aa108b19da742b7a91ca2d41cc090b94713553a1ed20d9",
    (9, 29): "5b17072dd2480a4608cc691fd8d30a951f12f1908a7ecaaa03bdc168903b45d4",
    (9, 35): "f825cdb13c7345f4adf62ac4a555d7d7b33c34f32773625ebccb0b8f31e9fc80",
    (9, 36): "62d4d590671835965f0cf8b8cb053f639b5ffef2a0f9e661db42fc3a55f5d5ff",
    (9, 41): "2d186402719b5cd79dcdc46f8a3284d36c25ac4fade00bb214fd5192cec29829",
    (9, 48): "588a0a63869d0d57e89dd911d0dd5d197f297af2e64912559de3145d394b9304",
    (9, 49): "c8f40d826c8ed53b6fd1fbf935c04879571c8a44e29cc4fc489d771184a044c9",
    (9, 50): "01ec2995882e3ced72585f5318bb7450922750dbfe58d7735bce6c273cdb276d",
    (9, 60): "f88f54b98a2a0160888c57e4c1cf6a9625ecf6105e8d2f63753c77c11b1ec876",
}


@pytest.mark.parametrize(("count", "start"), sorted(GOLDEN_PLAN_HASHES))
def test_golden_plan_hashes(count, start):
    assert (PLAN_VERSION, ALGORITHM) == (26, "planner/26")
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
    river = build_plan(leaves(9, 19))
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
