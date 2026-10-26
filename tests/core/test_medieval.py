"""The medieval style: castle, houses, cathedrals, fields, walls, gallows and forests."""

from collections import Counter
from hashlib import sha256

from merkle_city.core.plan import build_plan, root_leaves
from merkle_city.core.styles import MEDIEVAL
from merkle_city.core.validate import validate_plan


def towns(count: int):
    found = []
    for i in range(800):
        root = sha256(b"medieval" + i.to_bytes(2, "big")).digest()
        plan = build_plan(root_leaves(root), root)
        if plan["traits"]["style"] == "medieval":
            found.append(plan)
        if len(found) == count:
            break
    return found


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
