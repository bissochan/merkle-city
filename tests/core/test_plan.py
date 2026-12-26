import json

import pytest

from merkle_city.core.merkle import leaf_hash
from merkle_city.core.plan import ALGORITHM, PLAN_VERSION, build_plan, canonical_json, plan_hash


def leaves(count: int, start: int = 0) -> list[bytes]:
    return [leaf_hash(i.to_bytes(4, "big")) for i in range(start, start + count)]


# Regression goldens: a change here means every city changes. Update them only
# together with a bump of ALGORITHM (or PLAN_VERSION for schema changes).
# (count, first leaf index) -> plan hash. Nine leaves give contemporary cities from 1 (a
# seafront), 10 (a five-bend river), 44 (a lake), 48 (inland), 74 (a three-bend river) and
# 118 (a canal); cyberpunk ones from 5 (inland), 42 (a canal), 58 (a river) and 137 (a
# river in the rain); metropolises from 7 (a seafront), 41 (a canal), 75 (a river) and 80
# (a lake); Roman towns from 12 (a seafront), 17 (a lake), 19 (a river) and 52 (inland);
# medieval towns from 20 (inland), 28 (a lake), 31 (a seafront) and 77 (a river); farming
# towns from 2 (a lake), 11 (a seafront), 29 (a river) and 76 (inland); solarpunk cities
# from 0 (a dense lake), 6 (a lake), 18 (a seafront), 71 (a dense river) and 89 (a
# river); futuristic ones from 4 (a river), 14 (a lake), 15 (a seafront) and 27 (a canal);
# ruins from 3 (a river), 8 (a lake) and 16 (a seafront); and Asian towns from 9 (a
# river), 13 (a dense lake), 39 (inland, walled), 96 (a dense river) and 100 (a dense
# seafront).
GOLDEN_PLAN_HASHES = {
    (1, 0): "9af7d3ec79aac6ccfe8d5203101b358f49b9270fab502e96017f83fa81e63b1e",
    (9, 0): "0dd1b4475fc5f0a46e589d71953a97ede98a77ad09911c7176c47f87c666cecd",
    (9, 1): "28c8d2d5825d9a1c5440349255470a8b18e5014f39dbebb280669c1f7b015226",
    (9, 2): "3f937c6735f5fcd6c8dec328b6c56f4b03e023562c9ca2e9d31ce202c9a8a182",
    (9, 3): "5519f4cb4da796b5f1ff2dc290ac67458bc754e05d0f279cb7961ea3672e45ad",
    (9, 4): "5858d406cc42b06de01784541585422340441e9ba1719fea7fadd5c9665f412d",
    (9, 5): "4535209b60b12a8a83ed8c414201a12d4af690c43396887c05c185a6d87342cf",
    (9, 6): "5f1eb06518712007b70cece913b1df5fb21f9cca02df83c4b02ff5f8dcbca6b1",
    (9, 7): "38f8fdf8fcb5116dcfa9004f54d1abad3081627c7552e93cd23d4a7c382a4771",
    (9, 8): "7dbbb33cd6acb1ef88d978d98fec979690e4cfcbdb328326a84b3d7f84a4d17f",
    (9, 9): "2179735e476db67ad8dae4c22f3c9be9670bd820d55bb4898b568f4298c614fd",
    (9, 10): "80c1b2d84a04183281b56e25d6ada577529795be2e688a9a00e1625412ffbf41",
    (9, 11): "85d129dae01d5af9462a85e0309e06ad2f9d6c77788babf54059c5b1d645cc24",
    (9, 12): "41fb0a57dfebc1d8ab5dfdae79d1bc02a2fc1e33930b1c0044c206c4ff711a8b",
    (9, 13): "401857ba5755db3f7a1d7ac5ce87e1c7630f125864b8675c71c990b057e73aa2",
    (9, 14): "f5552666f69383ed27f8014a67b417ec1c27b6865efbb9a7e02908e67989e5f5",
    (9, 15): "6c77cb15cdc9ea979acac2c95220eacb6b8152342bc8aef37ab9fb0ac12cfb89",
    (9, 16): "8e453f13ba6358151c4149e39b5c87739c9401d4524261b5c699facbd46a0d00",
    (9, 17): "e524910137a9f32f1b5b54f68e03193168f47fc734ec40e13f049b691fceed9b",
    (9, 18): "f3f4aa0416953e8580917f1204aecc38018b312765331c91fa940c31916321d0",
    (9, 19): "bc3cb07e3d542a3cf05a418e4cf11cd89f52d65fa233abe5cea202b74d593772",
    (9, 20): "23b26d640f97d83ee5d9bd21c356992930be833b768e295482c97781b3597184",
    (9, 27): "210370fcf7f16131afd78b1912f4886404cbcab2f21e5cbad3fbbeb6b62c4352",
    (9, 28): "ac37cc89761bcd9dbe60f190504020542ca474a56fb9ae28bc971e374c151201",
    (9, 29): "49981703d9c5f89d2e180f7dac42abaeccfa41f633645b5e8e68ffe798195827",
    (9, 31): "c9a66fc8b4084e9d84fe284725c95cb3cbb31d1092d93fdb404cb351a8c1f28a",
    (9, 39): "bd311608300be2c3febd5a23ad7b477af328940bbfe3c4a0df3b30bde3db6225",
    (9, 41): "69db6d71643087ed7f22d692aecea64971b6423af7fe4869470019914c90acf3",
    (9, 42): "b44331528d5716ce539d388df4212b7830f40ddc26185505249b4a744ceb6d1d",
    (9, 44): "84b121bc5c04b804b197f0dad543c78db659382f634c080a655e4f8e58172832",
    (9, 48): "eb7e4ba5c9659113493856635510c6f4eef413f81e5e4fe01c8df1e823fd0047",
    (9, 52): "23fd371adf3c1f8e88c674a68ca9a7ee17d90b4b33b0e5d75c1548a784e67005",
    (9, 58): "b43390b13709f6344b528f477f7dd37ceaf18d8d155c345cd5115912c00c945b",
    (9, 71): "ad3ab321ebf5b3d7d5ad0e2726d29b28a6ba18b30e1872aa2fe2d6825cf6c70c",
    (9, 74): "75f2e04c4b31c9fada4c3451726ef24cdfbf449c5a5f6bd2f14bc786480b1250",
    (9, 75): "d03bc27ea092cabfe8fe7d2675ac28e55923d7738f68dc4d30a4681003a61a5c",
    (9, 76): "7bf90a8a2b08a5a4d75ab757f19c75fd5a18b0c7fea0ede569da144b5a516c39",
    (9, 77): "931e9e5a3eb496679c07468c90370dd7278f4c9b9c8c96803ceeb18ed42cc8cc",
    (9, 80): "e72c950892d5cf73ab38db1df56bffd0ccb14a90a59c3e50051e6259016fa271",
    (9, 89): "e3790f372463790b578a25b537749fc749e304ec5b90823ca9ebbdc0948aad72",
    (9, 96): "f7897c6af1d55350048af69f4977f1211a7b46a9957303cf36c1d21ffc74f48e",
    (9, 100): "bc76aa21b6f316bd3e726ebe3d99c73d43c64e87fbd44c41033b0a98779baf93",
    (9, 118): "68323c333209eb87dd8de03d199fbbbaf55d5d6f3c8ace38c37ebe582e45361b",
    (9, 137): "f32930c23fa42a59200356a719417e63e485629849ea935f69c9ea656011269d",
}


@pytest.mark.parametrize(("count", "start"), sorted(GOLDEN_PLAN_HASHES))
def test_golden_plan_hashes(count, start):
    assert (PLAN_VERSION, ALGORITHM) == (32, "planner/32")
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
    canal = build_plan(leaves(9, 118))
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
