"""The medieval style: castle, houses, cathedrals, fields, walls, gallows and forests."""

from collections import Counter
from hashlib import sha256

from style_cities import styled_plans

from merkle_city.core.plan import build_plan
from merkle_city.core.styles import MEDIEVAL
from merkle_city.core.validate import validate_plan


def towns(count: int):
    return styled_plans("medieval", b"medieval", count)


def test_medieval_towns_are_valid_and_medieval():
    seen: Counter = Counter()
    plans = towns(20)
    for plan in plans:
        assert validate_plan(plan) == []
        assert plan["traits"]["palette"]["name"] == "medieval"
        assert [lm["kind"] for lm in plan["landmarks"] if lm["block"] is not None] == ["castle"]
        assert not plan["furniture"]["traffic_lights"] and plan["countryside"]["railway"] is None
        kinds = {k for k, _ in MEDIEVAL.minor_landmarks} | {"castle", "lighthouse"}
        assert all(lm["kind"] in kinds for lm in plan["landmarks"])
        if plan["walls"]:
            assert len(plan["blocks"]) >= MEDIEVAL.walls_min_blocks and plan["moat"]
            seen["walls"] += 1
        for block in plan["blocks"]:
            for lot in block["lots"]:
                seen[lot["use"]] += 1
                if lot["use"] == "build" and lot["building"].get("medieval"):
                    seen[lot["building"]["medieval"]] += 1
                    assert lot["building"]["floors"] <= 2 or lot["building"]["medieval"] in (
                        "church", "tower", "cathedral")  # fmt: skip
        seen["gallows"] += any(lm["kind"] == "gallows" for lm in plan["landmarks"])
    assert seen["timber"] and seen["thatch"] and seen["cathedral"] and seen["field"], seen
    assert 0 < seen["walls"] < len(plans) and seen["gallows"] >= len(plans) // 3, seen


def test_the_moat_stays_out_of_the_sea():
    # A radial seafront whose sea wall stands closer to the water than a moat is wide.
    salt = bytes.fromhex("838d25b2abf23cb8")
    plan = build_plan([sha256(salt + i.to_bytes(4, "big")).digest() for i in range(14)])
    assert plan["water"]["kind"] == "sea" and plan["moat"]
    assert validate_plan(plan) == []
