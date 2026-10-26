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
    (1, 0): "d92a881758bbd0b709990607dfe2d524ecadb7797d837ac20c8ae5ad5a5271b4",
    (9, 0): "023d0da06eb4c6cb7d8e2cd9a2e629b0dd7c5430db7d01cf19fa7297d0938099",
    (9, 1): "7a662f69af4e49169ff17ace0c8a88d1b9c22eab47d177f68b6b0140d48a2b3a",
    (9, 2): "29ba76ae37d0701844401b0a304d909e68f534223b070478c048ff17cc442359",
    (9, 3): "160a037822649018c6cc12ad4afdd37e90ce8e2bb76328ae795a929a19da5c8d",
    (9, 4): "58c6c0b12723c7718e6dd2190d8c893b08ee97c8f99c1a8ae13cee414bb66f85",
    (9, 5): "38e9c9df8b1651b4dd7950044c38125859fcb30c098483cf8973e8e2001f0dfa",
    (9, 6): "2e7c3233a475bab4e5f4b6d57c60209d31463f04e2926d7af30cf90b3245f00f",
    (9, 7): "6c33420668b743e1d42625a4ca7252e325fcdd7d60c848e6498f9feebbf78155",
    (9, 8): "6933c97ccdbbd39e20014846786394a8042958c16826e34d36f01d6d14d298dd",
    (9, 9): "9e85d695b48e0d590083c6c414b6e99af4aaa4174fd87b410c0f32ae4920e755",
    (9, 10): "46725838d3916e7f25b6e79e7b0663f7df6ef0897050b2f00858d85d9ab6462e",
    (9, 11): "8a9ac9d09ae4b3a84476ca7d8dd1832cbdf1fbf1ba61be3b16d348ed3eed3f00",
    (9, 12): "c3d6e710a422689a1b39602597be7c0136b1f7a57e2950f1aabfe112c6076dea",
    (9, 13): "b6a3075aeec3d0045fba11894892581bd2f1d4ad39680e3344dd7a8a40655532",
    (9, 14): "083915c0978369bd09a4a7d1456a0d3b4f18704aa42f5efc4bf106fc3b9383de",
    (9, 15): "49a2bcb2c2b4d71b026d4ec64c117f7629de72af1e5c521b0b258a06d0627bfd",
    (9, 16): "22fa5cd05bad66ec2840ba8169a58ef8a5adc36b6c533ca2d6284d855f96975f",
    (9, 17): "396b27e02d4b8d6e24a56744fe2b33a3e685a78cb314bfd65a7e04459e5aac5e",
    (9, 18): "43b65125f307734fa00ac4138b17e12e5fe875e5e6c0a7eeaf35a62b47944f99",
    (9, 19): "6ebfca6b86876ff185ed7125952131e265463fb7b323b19cd0c86291f79e4e0c",
    (9, 20): "e7dab3baab8b5446e4082a6085aa64e996a3b727d778c58c8ba9f1b37b055b0f",
    (9, 27): "f6291eb214004f883abe3279cbc5f0fe0fcea8aaf00b416b1b85ad9f02087481",
    (9, 28): "c807f10c45230a80518cf66c758cf73851258218a40ae565556cbc20ca996f59",
    (9, 29): "ae7637dbe6d8e6665f242016e087709811969a377fa6ed90e47c620fdc353df0",
    (9, 31): "decb9337c243b9e9ff0ef6fb3649e348f9d52e3858e6e66003b320d4fd2eb212",
    (9, 39): "291b6b71144b66c513b5ea7a2c59cc48998e71e889d8e776364d5f83f092c4f5",
    (9, 41): "c5aa91d789f58138bd68a54b1225c65adaa8847c972da15e591fcbbab7978171",
    (9, 42): "d78235fbed671e6436f82b63fa0158d0eface2a543b7d0a50e852f3a1ca099b9",
    (9, 44): "9efa561d6d8e08e47121550ff1c3ebc71980deee58908daa1d516f72118d06df",
    (9, 48): "2dcad8dd04e20633466e09334c18496b591e8e3aa601e8eefe6c7083f93ab8a8",
    (9, 52): "85e24ad43ce27017402e3305aa78387577fcc9fbd94101c4fc0eca43f911742c",
    (9, 58): "91a1e5e3f6c20fd5b0eb82b0d8dc1611843098cb653101f027622f3d4988971a",
    (9, 71): "4fdb488ac8b9be560662be4394facca96fbe325dc3a27518317c365f4cd4c67c",
    (9, 74): "54007396dc364476c4d67399feb32f99235c82a591f866e3d534073ffd3b5e6d",
    (9, 75): "0cdd0ff81ff183cfc8fdfd2e59461bbaf265aa307561d5e5bb81cc65c8939d32",
    (9, 76): "d0afd4840a35edff98f94b6c2d5c8013280cec8fe95521d494308ae064c527b8",
    (9, 77): "2a483ade9b61c4a81601e65d037d5920f3557ca7ba312ae1810f514eb6e29dcd",
    (9, 80): "1f1c3f54910222781f90008ceede95582e5fe0abd8faa66419b6affe0f9f9e8c",
    (9, 89): "3d426e8f833556351a3d0ce2af6cbb89cb2c9ac52ba2493bed06362f34ece74e",
    (9, 96): "eb9f7f67b3608be88035b1cbd077a64fd42b7306e04adb5b956d97ebaef1bb33",
    (9, 100): "619eb3db9de76bb32411724f5be59afab07b53c79e83d36c92eeda756fc7d137",
    (9, 118): "1788f7f83381b7c4c9078a34b3c0168ddd982960b5a3d8215d083c8691f725e5",
    (9, 137): "0f33c31e5b208e31eddc5317b89c83f22ab28a617c70dc6b56a798b90c1fe1b2",
}


@pytest.mark.parametrize(("count", "start"), sorted(GOLDEN_PLAN_HASHES))
def test_golden_plan_hashes(count, start):
    assert (PLAN_VERSION, ALGORITHM) == (31, "planner/31")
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
