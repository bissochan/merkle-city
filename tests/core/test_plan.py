import json

import pytest

from merkle_city.core.merkle import leaf_hash
from merkle_city.core.plan import ALGORITHM, PLAN_VERSION, build_plan, canonical_json, plan_hash


def leaves(count: int, start: int = 0) -> list[bytes]:
    return [leaf_hash(i.to_bytes(4, "big")) for i in range(start, start + count)]


# Regression goldens: a change here means every city changes. Update them only
# together with a bump of ALGORITHM (or PLAN_VERSION for schema changes).
# (count, first leaf index) -> plan hash. Nine leaves give contemporary cities from 1 (a
# warped seafront), 6 (a seafront grid), 7 (an inland radial), 10 (a five-bend river), 32
# (an inland diagonal), 45 (a lake), 62 (a canal) and 74 (a three-bend river); cyberpunk
# ones from 11 (a lake), 13 (a river in the rain), 14 (a seafront), 26 (inland, in the
# rain) and 42 (a canal); metropolises from 3 (a river grid), 25 (a radial river), 34 (a
# canal) and 47 (inland); Roman towns from 2 (a seafront), 5 (a river) and 17 (a lake);
# medieval towns from 0 (a lake), 18 (a river), 31 (a seafront) and 54 (inland); farming
# towns from 4 (a lake), 35 (a river), 39 (a seafront) and 49 (inland); solarpunk cities
# from 8 (a lake), 16 (dense, inland), 20 (a dense lake), 36 (inland) and 68 (a dense
# river); and futuristic ones from 19 (a seafront grid), 56 (a lake), 59 (an organic
# seafront) and 65 (a river).
GOLDEN_PLAN_HASHES = {
    (1, 0): "dd011688a6cfadbf0236ddb332bedcdb304d9a4e4397bc745886273c5c51049f",
    (9, 0): "4277392206b9e5367e97d5cbbef627351d435d72cc727eea1f62f07d5fe00ff8",
    (9, 1): "166f3e8087ce739e3c8b0aa271bd160df70ea4899552b0287f385a9197ec9684",
    (9, 2): "9eba3172633bf54e0ef19bb1b239e2f3c78634701b65dc1faf680c1a2ffe15f4",
    (9, 3): "14f7b8d48aea90b0a88da0f79f863f0d7220aa458d6afb7e8c51f4629a8837bb",
    (9, 4): "4d3a4c0271552ed74b127db303e82a44b37c3d123801b9575bf48357d9366735",
    (9, 5): "18aea33a8597c39fe17acf774f5823e9ecb1165fe0b61ac9ff4ec611a2784380",
    (9, 6): "f7cb116444b9b65be8754495698d95d1ce4f539d20c36f872d06cff2f7a3eac9",
    (9, 7): "7433eff7edbd2f045e63539c9a5fcd69b59bc54c98a9be0526ba427ca5c1ef35",
    (9, 8): "6d1fe279c5db7704fa982c31395efe19346a60ef87651b042c9f7611b10a6e6f",
    (9, 10): "8e382faf9d5ada6c6f0ebc6af612d111b995c63c9494a8753b8ddc3defa90a5b",
    (9, 11): "8efc60781648b006e7e9ccb93f1b0f4425cda84d5a02febaf0d9b453100db445",
    (9, 13): "94d45a1851135e3661b3204d3ae2c82c642b2ef8b470cb795740dfc25746edf9",
    (9, 14): "36d84c90a3a8a89ebacecd15252f854e5a98fbc22af97b214281a18dca3b1520",
    (9, 16): "c5616e0b65969d3f0de034a0183b91bdba0da46de49e48902e8b23087f241a3f",
    (9, 17): "1f416d83e1af73370d66d739bac56201e67030526c77be026b6020e3e8aa5b31",
    (9, 18): "9cee6568710e08cb098c49574754d7065d2166660600a72f189654f493032a84",
    (9, 19): "c80292032cba92e97893f67b4a75dd1fb604419ce0a554dd9c8bae14fa7c2844",
    (9, 20): "91332ffe60202ffd06a825cae9884bffcfb462a431bfbd049b3539ae781a7b39",
    (9, 25): "9687dd9b3ac5d4b4a8e4fce6c566d103010941cfe76f4314188ec04c1c732de3",
    (9, 26): "778a5585f35240265c1e4b93bbaf7db2d97363760a72ca065fd9eb497c5dec94",
    (9, 31): "5b4ea2d6187ac3c6ddde9224c0ac3f932cfb1b052a857df324e7544fdb458511",
    (9, 32): "184cc56653f3f51b8ac776ef33e002860a6e762eccdb55ec946ab6ee0ab04856",
    (9, 34): "7f0e3bb1e1d35231901636ac13bc01a2a7c1d4dc8e7eb326e5136f3782e5348c",
    (9, 35): "c252a551c124e223d15d883d03b6c8b2802340ad9fb360b40f97d77ea255f3e2",
    (9, 36): "a0abef1992bfe7eb6301e92ed1683627f6e0b108f7e4e27023a0e7600b063d7f",
    (9, 39): "4d04cf8af4fca0aadfa9f2468f1aa7e0afd927ccac5ff43862cb389db57533e3",
    (9, 42): "1c948ec65bd66f06e7694240d2745ab20f449666369a576a9407558cc9ec7c69",
    (9, 45): "b99b1aeb8029c4725c0b81d0c6c7183c51c5b37066039d9d21fa398cad1664d3",
    (9, 47): "2289e2952fae7fd9df60546250e5d30be42e514020e1829407a3bb7718dbcadb",
    (9, 49): "1bc7d8843394bc45c33aeaadaa13b59074e211c576d5632af616e989aae1844d",
    (9, 54): "c0db56db915f5898961195104d0d8dedab7e4185f657690f0ddc32c6230ce26e",
    (9, 56): "e07178def66698b297b0e35adccbe8f5c405493bba9a2f107df82bc3bda40986",
    (9, 59): "e57a92c685b74be9558c602246ca1e85acb73889d453121fcf80309765653b48",
    (9, 62): "4e10a2b604e26817a81d5d9430c9ff19af47cfe68408324b702344554f59c181",
    (9, 65): "44984c3891c1eeb134acf0a78cea0a089b9e81a220e43de18edc840d2de888d9",
    (9, 68): "3698fd4389f47e3f6a09e56c952f1f4e4ecd1ca43e5c21fd348c5df9e2937ab9",
    (9, 74): "0d0cae22549fb488f3d9fda639ffa056b39fe2a3fb9c3a584f41fef52544bf02",
}


@pytest.mark.parametrize(("count", "start"), sorted(GOLDEN_PLAN_HASHES))
def test_golden_plan_hashes(count, start):
    assert (PLAN_VERSION, ALGORITHM) == (29, "planner/29")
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
    river = build_plan(leaves(9, 74))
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
