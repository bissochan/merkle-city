import json

import pytest

from merkle_city.core.merkle import leaf_hash
from merkle_city.core.plan import ALGORITHM, PLAN_VERSION, build_plan, canonical_json, plan_hash


def leaves(count: int, start: int = 0) -> list[bytes]:
    return [leaf_hash(i.to_bytes(4, "big")) for i in range(start, start + count)]


# Regression goldens: a change here means every city changes. Update them only
# together with a bump of ALGORITHM (or PLAN_VERSION for schema changes).
# (count, first leaf index) -> plan hash. Nine leaves give contemporary cities from 0 (a
# radial seafront), 33 (inland, warped), 40 (an inland grid), 41 (a lake), 62 (a canal) and
# 24 (an organic seafront); cyberpunk ones from 5 (inland), 18 (a river in the rain), 28 (a
# diagonal seafront) and 17 (a canal); metropolises from 1 (a diagonal lake), 19 (a
# three-bend river), 45 (a canal), 77 (a seafront) and 47 (inland); Roman towns from 15 (a
# river), 31 (a lake), 8 (a seafront) and 13 (inland); medieval towns from 29 (inland), 21
# (a warped river), 34 (a seafront) and 61 (a radial river); farming towns from 3 (a
# three-bend river), 16 (a seafront), 25 (inland) and 72 (a river); and solarpunk cities
# from 6 (a lake), 14 (a seafront), 20 (a dense lake), 32 (a dense river) and 11 (inland).
GOLDEN_PLAN_HASHES = {
    (1, 0): "c45dea7c717bf070562b400873a270d48a8e0eefc027bc8c47ecd534827b5603",
    (9, 0): "155c185afd64bffa439f802819e04a1614ef70dc0a3a0447238eb1b17c319f48",
    (9, 1): "d5c47c47f3e88d8efa3c164a13f6c4cc1dc01f012b1f0f3d2767b14732161903",
    (9, 3): "5bdbf9b84956f5ce9abe5c6573ca0d3b3f88dd1aa178576f2a1c25663051d036",
    (9, 5): "9da110e9220c9c0c322be9ff035c80ed9bd2779d3822eb2889c6f8511095b064",
    (9, 6): "351f753f7cf49f1813b60c2e071d66b1869853d83c2eae08682e994ce739a7bf",
    (9, 8): "ef3b2243b63a15e6f9c83ebca64b7a66763812c2f3b015e1bd7cae65477aa2b5",
    (9, 11): "5be8c3c276f5c47c3f3d096aeaf3972240ff2a9669ead4a9ab1a2bb13d507b83",
    (9, 13): "7e3a8ebe7b6d73d4711a9bf02d6a364f27757268af187ff37c89ededbddcec27",
    (9, 14): "acf49dcb9bb95dc89e08fbecf0b7cfa969253cbf9029a7f7c39e75bdfd5f6a1b",
    (9, 15): "fc8fbdc2e1e10613a5977b4b9985219f7859bd1bd8976cb725bd9d2cd10d734c",
    (9, 16): "5518d18db7b85d1fa6bb10289fa56bd484906c1f351cfb5500e41593c84b9ebb",
    (9, 17): "5068ed39b6cb9edfd210b420a0e98035b98c74ba0d016871d65813844fad2ccf",
    (9, 18): "b466dba7aad7646123bed6b099506e509bce3b7d20585f9191a9d49ad71e2a20",
    (9, 19): "daae79dc4e96d3c2796ead74e0bf8d2677c2dd36041b83d4e0bfc9663015e0de",
    (9, 20): "277fba089ac993cf9cb525a1bdc21ab0fe5b88530422634fbef81f584ffdc518",
    (9, 21): "e9b872f5b152b85e77496e8b7cf3666f68dc255436caeecb2b2cd85b1f85398a",
    (9, 24): "0985ba956ae8d8581540205a8db7dba0f0ae09f86ff73b3b2f81a8c602aa106c",
    (9, 25): "6ac859336e453cffbac7115a1e143a12fecb2492f27bf48f62618dc9f4012d5a",
    (9, 28): "69bc739255600caec3b8741c1211e60f2bf5484f7c3d08b8b3b3ac95cb67b318",
    (9, 29): "d4f607cf705939bfdbfc9aa35963b2f730e3cc55262f68aa71bfb2c86b0f88cc",
    (9, 31): "4024591f79123f56040e2dd3c23a330b6a5d39450a9a437c6fe8210f787006d4",
    (9, 32): "76cd4dd3ab56ff4eb0da262cf8892a7c46f506595f59ab2195bf4e7511ad1157",
    (9, 33): "9f408ebc3ffe26474f7d8736534551f6278d999787ad0bc72715e60548995704",
    (9, 34): "f0f5a03aef87c515fa630ca309b9dea637fa4af6ae839ec2be71355741b5dd94",
    (9, 40): "c1e6e7ee7b1da7f7e8b212a4673afd144b63b1b2e784adbde8b8c577b502d490",
    (9, 41): "d099f8ea08e18b1cac59807aa52d9795038c1dc4c71c380fa62b1f189328465c",
    (9, 45): "90fa2adfe5885b3dd310cbfc2bf360ed23cfda38e72ee82e269ec7f4f3593542",
    (9, 47): "d5b843ed36ae53a43297d3ad9aa674428557b9074557d55a33f85a49b9939ab2",
    (9, 61): "b25ed9bb955ed42818b77655240ede5bf6dc5474f109143c772895ad01dee4f0",
    (9, 62): "fd60073767c2d5f6d924e0bf4475f7d0e82f6770def42533096511c272c4b942",
    (9, 72): "e9ba95fe4187a89126dc5e1ee8c741b0dec04e5943d40d1469ebe687c438fcd5",
    (9, 77): "db7db905241e90277249717c56b9d883137fae6fcd46976fa07a04ef7be58b12",
}


@pytest.mark.parametrize(("count", "start"), sorted(GOLDEN_PLAN_HASHES))
def test_golden_plan_hashes(count, start):
    assert (PLAN_VERSION, ALGORITHM) == (28, "planner/28")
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
    sea = build_plan(leaves(9, 0))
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
