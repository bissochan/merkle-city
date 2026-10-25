import json

import pytest

from merkle_city.core.merkle import leaf_hash
from merkle_city.core.plan import ALGORITHM, PLAN_VERSION, build_plan, canonical_json, plan_hash


def leaves(count: int, start: int = 0) -> list[bytes]:
    return [leaf_hash(i.to_bytes(4, "big")) for i in range(start, start + count)]


# Regression goldens: a change here means every city changes. Update them only
# together with a bump of ALGORITHM (or PLAN_VERSION for schema changes).
# (count, first leaf index) -> plan hash. Nine leaves give contemporary cities from 1 (a
# warped seafront), 18 (a three-bend river, radial), 7 (an inland radial), 32 (an inland
# diagonal), 31 (a lake), 54 (a canal on the grid), 51 (inland, organic) and 0 (a radial
# seafront); cyberpunk ones from 4 (an organic seafront), 15 (a river in the rain), 26 (an
# inland grid in the rain) and 11 (a lake); metropolises from 3 (a river on the grid), 8
# (an inland diagonal), 16 (a canal), 24 (a radial lake), 68 (a seafront) and 25 (a radial
# river); and Roman towns from 5 (a river on the grid), 17 (a lake), 2 (a radial
# seafront), 66 (a seafront on the grid) and 9 (a warped river).
GOLDEN_PLAN_HASHES = {
    (1, 0): "cf11db1814436154ab3c484f4b1aed278b0c0d2dbd1db353cc89534d28be26fc",
    (9, 0): "0650f6f6c105bf0380f15aa1ef2233feb3682915e7d33683d64212cb1edb4eee",
    (9, 1): "58225abca92c5ade84be9ceb45db1cf9115441d1ec314c9759b9e6c932c6a0ec",
    (9, 2): "56081c39996ac93227b6fd8679aa29bc29d1846bf4c39ee6113f38a2a45b6cb6",
    (9, 3): "8efed9adf6869fe61f37681ef0ce3edba61fa51f3b1275d5ad8f8964117c166c",
    (9, 4): "9e451b01a7ef96c3f7825907bbc701ee49ff0abdf08c755a93feed079b283fa1",
    (9, 5): "24c784b99a6703b602c400cc628b27ad6cdf8ece96e3d309ace587fb2c9095e6",
    (9, 7): "2e95c3fc1f0a032009204343cb498bc916aae59e929eab7200f94e386ebc6378",
    (9, 8): "01a7885077d61421dd2da703ccc1a5eefe0f49969d907f9b365e7fc1d209f274",
    (9, 9): "3498643f7322b83b7dce357d7eca344c3938a0246621bec255ce39b4e59036b7",
    (9, 11): "ee6cb223f1907de7f8a71f32415114fa22c18160a09241122a2169740021e24d",
    (9, 15): "64d2f39396eec1e9c29ad39e025532bc6971575326b76d6e26c3d8e6fc968278",
    (9, 16): "35ed65d8b68ff3fb124437dc06e0a0dce733faf2275e428a0d9dbbf03b6c0e20",
    (9, 17): "53a77a07c0874154e2e8ad35c9276b99c1f972167aaab0b24bd24e47ce975010",
    (9, 18): "abbb5a035bdb4087ee900828e6e2754be92a0236f24aebeb973c0d223684f59f",
    (9, 24): "58a202233a784a4822902d57caf94d74519882c9c1d8c9c3c114cf1ea4811ce9",
    (9, 25): "09eff6b0813fbecbcc6e2b33bc0feba3f1e64140043da3342330fca69674f2b4",
    (9, 26): "f198aa7487660af1d70e494b50e90add41f160af7f586e9658f1d5ec62a31b29",
    (9, 31): "6c2aae19a63beb88edb1f3baae1ff7579e5ec3f4f54d5bc6648c10682bab0ab7",
    (9, 32): "e7ae25ed35d97e16da11500eb0b4024c73fa1384d071c2ff5a517b15e471104c",
    (9, 51): "9242e8a5780705eaa30dde1b7db7c46c887f1f4cfb5e4a52129bc76baef53b7d",
    (9, 54): "aa0b5a2048aead94febc60061bbf6e26c7cc5db5e4a90bb93b0f4ef0115bb85d",
    (9, 66): "10127321e354bff14f68cb6b541f35b529833af307e734492cc3ea50fa1cc635",
    (9, 68): "bb82ab8e4fcf5e01b34a2a69db77d9162c8fafe93bde7591cb1dc60a2cd84cdb",
}


@pytest.mark.parametrize(("count", "start"), sorted(GOLDEN_PLAN_HASHES))
def test_golden_plan_hashes(count, start):
    assert (PLAN_VERSION, ALGORITHM) == (25, "planner/25")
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
    canal = build_plan(leaves(9, 54))
    x0, y0, x1, y1 = canal["site"]["rect"]
    assert x1 - x0 == y1 - y0
    assert canal["water"]["kind"] == "canal" and canal["site"]["water"]
    assert any(s["kind"] == "canal" for s in canal["streets"])
    assert any(x["bridge"] for x in canal["intersections"])
    sea = build_plan(leaves(9, 1))
    assert sea["water"]["kind"] == "sea" and sea["site"]["water"] and sea["site"]["promenade"]
    river = build_plan(leaves(9, 18))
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
