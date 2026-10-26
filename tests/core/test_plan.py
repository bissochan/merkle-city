import json

import pytest

from merkle_city.core.merkle import leaf_hash
from merkle_city.core.plan import ALGORITHM, PLAN_VERSION, build_plan, canonical_json, plan_hash


def leaves(count: int, start: int = 0) -> list[bytes]:
    return [leaf_hash(i.to_bytes(4, "big")) for i in range(start, start + count)]


# Regression goldens: a change here means every city changes. Update them only
# together with a bump of ALGORITHM (or PLAN_VERSION for schema changes).
# (count, first leaf index) -> plan hash. Nine leaves give contemporary cities from 5 (an
# inland warp), 11 (a warped lake), 16 (a lake grid), 19 (a three-bend river), 22 (a
# seafront), 62 (a canal), 70 (a river) and 80 (a radial seafront); cyberpunk ones from 21
# (inland), 24 (a seafront), 38 (a river in the rain), 42 (a canal) and 90 (a lake);
# metropolises from 10 (a radial river), 13 (a river grid), 28 (a lake), 34 (a canal) and
# 50 (inland); Roman towns from 1 (a seafront), 3 (inland), 7 (a river) and 17 (a lake);
# medieval towns from 6 (a lake), 14 (inland), 15 (a river) and 45 (a seafront); farming
# towns from 8 (a river), 23 (a seafront), 53 (a lake) and 58 (inland); solarpunk cities
# from 9 (a river), 27 (dense, inland), 56 (a seafront), 60 (a dense river) and 93 (a
# dense lake); futuristic ones from 4 (a river), 30 (a seafront), 39 (a canal) and 79 (a
# lake); and ruins from 0 (a lake), 2 (a seafront), 55 (a river) and 88 (an organic river).
GOLDEN_PLAN_HASHES = {
    (1, 0): "05c5185db7828b2e6b8ca72259f2aab2de44848c1fa697c5aab676d53952c067",
    (9, 0): "7785ed98d809bf3e97c9b04b1bd609bf23b64eb6f3b706995f32d0d367fceb0b",
    (9, 1): "05e6648f3c2f0a6972e2f50195f3d1abdb02f2e2fe6304c3b77410cf812c6b15",
    (9, 2): "029ec1a010148bfb49e837f40b7a477f4eb7afcb2079174cf8e34e7ca118558d",
    (9, 3): "e8d6ec976fa272bd2953677f20bba18b3326a167497e55d7e5b55b007d9c7db8",
    (9, 4): "4a97d21a2eefb2d8198bb8ae9251010a1791f2eae2b23da1e8889f4335eadedd",
    (9, 5): "def7ba2f8e88be7771c4f5d89998be2b14074bb012f441f07ac0d986547fbcea",
    (9, 6): "1764b4825d48cebcad997457222849c52b9f6a7bb6bf5d0026f19892133d3c16",
    (9, 7): "031ab5739140354eede7abed8c1324c126358bc741871c746aa3f1e4bf35121e",
    (9, 8): "d5ed1981574518a433eac20e1d0bcab53929d4a15925ddbcc63498d87a6118d9",
    (9, 9): "afb95a0c5f01c717f9a88aeb44c2cd7f8fb5a4fa8353118887c91c84013e9178",
    (9, 10): "055c472cd3787914b377202b8c7f8b9ba9616c3a351648e26642367de223cf2e",
    (9, 11): "45c022770561417cb4a890fbd4170459e08b8eaf09b1b5f8f28ddeacf2b4d06e",
    (9, 13): "0693d7ff9d001b3a82b1bbf4bbe1dcea44be023cdfde9d48963bc1e267b7d5a1",
    (9, 14): "f50a76c9634a7f38d02aadd5c77f789854311a2f2df4e884aa6b27ace8956650",
    (9, 15): "425aabb79b168303ec65bba630a9722a24dd69de4608da891c9fbc1c3b764640",
    (9, 16): "7772e3fe204d42306b7f297d4423169b4cc9c06cc1a97ed3d7b9e1b02944df2c",
    (9, 17): "a886b0004fdfbb13ace5587e7d42f4fe7c05f89524271d7d385cb4ce58c73c33",
    (9, 19): "def57d9fa99425d80275d791a5f35e76ca1178ff47d8632293aee13ae078db7d",
    (9, 21): "457c1e42f0b213a698a61906c58af9779992edfa8989fd3b9498776a391fde6d",
    (9, 22): "c34266ee02ca730ede5ba99779d0091cd98027700dcf3ca31334a52638f00ec4",
    (9, 23): "51cf2fd35e676afdc8ad309c931b48550cd06d24f6bfca16679b5cebf5ccf1b5",
    (9, 24): "e0b493009269da90174e2edcf9d8bb7334e1673ce1d0ef502d52b2df41e68f1b",
    (9, 27): "7effe00b7289f38aec67506f924d58f0ea40ba5f398618d55d3b410fc90b510e",
    (9, 28): "a3146a23789cc5330aea8bad330b41d0ae2d75a1eb36a5c5b09949189277016e",
    (9, 30): "981afab9f7f19085e4ea432c5a6a220ce8988f6cb102f865f36acfc328a6caac",
    (9, 34): "75a7010f1b86f826963fbefde061b49c2d44534c9ff02c8b93af9e736618295e",
    (9, 38): "de43f4b1a02e755940bf80191fb036fc3c85ca67a96b25c3ad2fd647081c4104",
    (9, 39): "420ee84ffa4132797ab36ff1cb6a07b227f2917cfd86094c2df8e7e626102c9c",
    (9, 42): "13a2f4b4ed28e828672388030fa5738417e19e2a3beb263c5d059cb2f8c5dc47",
    (9, 45): "bbc97d80800512eea9118da96d392dc2fcfb01e6d21eedf9b62d4300519a0e86",
    (9, 50): "fa051c89e9f727b13f834aea9d9463f6fb09d34c6725a792d602f99976314f27",
    (9, 53): "b19d501e5086a385a5eeccbb5135f5ab364db0b9fe270edf7cd542bbbdc523aa",
    (9, 55): "1fd21a0c565515669f917144497cf1f147099e08c09dbb4a6ac56e0d26d2b110",
    (9, 56): "8afd0cb4ba7d7ce19114c09ef93f86d1940cb4ea24a8cda0b19f61634aa46400",
    (9, 58): "54299b45d3134813b6840d01559fd453a4c44eee2a0b506bc1f7ba3824e9b64d",
    (9, 60): "d3614c57de7c6ffec75bf3324e20cbf47f41c575978ff747c2261b463bcc971a",
    (9, 62): "630038b9a5b09f2e7b5bd5ba649ab3e5db7f0db6e03c255ce50af3d779e382b4",
    (9, 70): "06d73253ec57a48f9662a801ff45b10849b845f3dc989947e4826b849c3258f5",
    (9, 79): "d07df837d2a2eb82ecb6baeef45efbb5a6106e7a36785c3be394b7dc40e0a405",
    (9, 80): "14b7cef9fd3b84445959960622e4969347d7f306d8a06834829b468815c5b2b3",
    (9, 88): "95d1e65090b135c17c9ee21adad6eee7ed5e1b67f514e0e3d91ed0dea03a79ee",
    (9, 90): "5e863e0a1f3d4b5d2bd69c348008d96726915513be270f67f11cc08d66d0d157",
    (9, 93): "660a1812137e9e2fd5f4cfe62a62e435cbf78052ab74bafd01576f8f11a8ddb7",
}


@pytest.mark.parametrize(("count", "start"), sorted(GOLDEN_PLAN_HASHES))
def test_golden_plan_hashes(count, start):
    assert (PLAN_VERSION, ALGORITHM) == (30, "planner/30")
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
    sea = build_plan(leaves(9, 22))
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
