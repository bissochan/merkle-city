import json

import pytest

from merkle_city.core.merkle import leaf_hash
from merkle_city.core.plan import ALGORITHM, PLAN_VERSION, build_plan, canonical_json, plan_hash


def leaves(count: int, start: int = 0) -> list[bytes]:
    return [leaf_hash(i.to_bytes(4, "big")) for i in range(start, start + count)]


# Regression goldens: a change here means every city changes. Update them only
# together with a bump of ALGORITHM (or PLAN_VERSION for schema changes).
# (count, first leaf index) -> plan hash. Nine leaves give contemporary cities from 1 (a
# warped seafront), 3 (a three-bend river), 7 (an inland radial), 16 (a lake on the grid),
# 62 (a canal) and 51 (inland, organic); cyberpunk ones from 4 (an organic seafront), 15 (a
# river in the rain) and 26 (an inland grid in the rain); metropolises from 0 (inland,
# warped), 8 (an inland diagonal), 10 (a radial river), 28 (a diagonal lake), 31 (a canal)
# and 32 (a diagonal seafront); Roman towns from 5 (a river on the grid), 11 (a lake), 22 (a
# warped seafront) and 35 (an inland radial); medieval towns from 6 (a lake), 25 (a radial
# river), 38 (a warped river), 44 (a seafront) and 54 (inland); and farming towns from 2 (a
# lake), 13 (a river on the grid), 23 (a seafront) and 58 (inland).
GOLDEN_PLAN_HASHES = {
    (1, 0): "cbb3cd0ae29e4c756a1dd32ab123a2ff91f4eb55a56530c5c9265c650275b3dd",
    (9, 0): "02cc9b6611edfb0c79bbaacac440d71fc902ab80a779d75d6f39fa4f52325ad8",
    (9, 1): "83358387359d0a92c5a20dfe4da528e53ab91cc5e657b690c8bf20c96f453b3e",
    (9, 2): "03c88906376d7382f40e4f87f7d543536fc52cb29473ed6cd915df996fe8c6a5",
    (9, 3): "2f6f8078f0c84813259d8eb7c8163aaf4eb2a2218acd4d530d1b93a09842b323",
    (9, 4): "aaadc47816564f8a068704199e7b359c87dff5b66d6d92fb9ec7bd7310840802",
    (9, 5): "285b672aecd5f8e5a8ec06a4faca8d7705997e7d338f222cca14fb07671aada5",
    (9, 6): "cd39c0b46670a0601160e84f6d561634b0abcfb13268ad545303c84cee94ee0c",
    (9, 7): "4dfd53a56ffa387426bd923f7196d40f73975273113aea9db6b6ac05816012e5",
    (9, 8): "2c0d212a6fc66aebccafc33b03578e4e21894a2f4504ae56aa2e9ff6afe89951",
    (9, 10): "820266692791b7c37f0dc90cb96e5878e6f18d2acf8a2d71bb46915652eb3fc3",
    (9, 11): "14e4b085bd857baa4716036af7a8bb3500926718e5677a9889269a2645b81edc",
    (9, 13): "7450a09dc0611fb65e7589ef682eaa06811e4bb238dc608d3bbdc702e9d9d180",
    (9, 15): "6b51d87db1efffb632f44422c7f14eb6f9e8447fb1772a404469de0377c95069",
    (9, 16): "46081d43c1a3e98ef802facbfb1f2556cae5ec085ecfd19f36f683d5d63f1f92",
    (9, 22): "833a6dea528b0293e474e3f281a0e1f5c1e4c8f900c7e0c032ff52ae40d3f66a",
    (9, 23): "f3c1877e74e9bc5cb336c5cd80c650b3308c6d1040df9335f2c8c95813484898",
    (9, 25): "638c5bba2b4b7d90e1944a08377a029b6d1171f35f867591aa60d51bb5a1dcba",
    (9, 26): "cec7bee697f5613e1a90c83cfbfd341739274b9c04c1944cfa7f4e202caf31ee",
    (9, 28): "35df6927dd0b45c15ae8c548b946b00e1ff44b935d3446427cc03f22ba04d4f0",
    (9, 31): "cf023881882ff2b274a0484ae67140079cf3343f0625177aa3df64f76630e662",
    (9, 32): "e91f42a365e433212ed808ba56f42f31584602e8a19eca9230da252b619b5863",
    (9, 35): "27aebdbb98332bb4359f2927ef2b3929e19b45c7ce7142f5fb2f6704624b484a",
    (9, 38): "c1074f318ab19445a3177e0b9d9187251875585dec2a1706f799d49acc7e3401",
    (9, 44): "4965b0221c24e1c67932782ce084f1586afef321cac4414ddd0e266db36c7155",
    (9, 51): "bf0c34fa76cac1dd338025ecd8536161b8a1f5862260cb09485b7a78b8b49505",
    (9, 54): "9ee17b1303a682f781c2152ea4effea1617ab970ccd697b2cfff850e07c83ddb",
    (9, 58): "76e09622f66aa2eef20fcd6277a6d77fe56e874a871f912a032f3af4ba2de53e",
    (9, 62): "90417cde20a9760514f493c0976580f59afaff5d59146a4b671e3a7503ffb205",
}


@pytest.mark.parametrize(("count", "start"), sorted(GOLDEN_PLAN_HASHES))
def test_golden_plan_hashes(count, start):
    assert (PLAN_VERSION, ALGORITHM) == (27, "planner/27")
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
    canal = build_plan(leaves(9, 62))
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
