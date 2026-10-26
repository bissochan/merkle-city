"""The countryside style: farm buildings, open lots, pastures and its landmarks."""

from collections import Counter
from hashlib import sha256

from merkle_city.core.plan import build_plan, root_leaves
from merkle_city.core.styles import COUNTRYSIDE
from merkle_city.core.validate import validate_plan


def towns(count: int):
    found = []
    for i in range(800):
        root = sha256(b"farm" + i.to_bytes(2, "big")).digest()
        plan = build_plan(root_leaves(root), root)
        if plan["traits"]["style"] == "countryside":
            found.append(plan)
        if len(found) == count:
            break
    return found


def test_farming_towns_are_valid_and_rural():
    seen: Counter = Counter()
    kinds = {k for k, _ in COUNTRYSIDE.major_landmarks} | {
        k for k, _ in COUNTRYSIDE.minor_landmarks} | {"lighthouse"}  # fmt: skip
    for plan in towns(15):
        assert validate_plan(plan) == []
        assert plan["traits"]["palette"]["name"] == "farm"
        assert not plan["furniture"]["traffic_lights"]
        assert all(lm["kind"] in kinds for lm in plan["landmarks"])
        for pasture in plan["countryside"]["pastures"]:
            x0, y0, x1, y1 = pasture["rect"]
            assert all(x0 <= x <= x1 and y0 <= y <= y1 for x, y, _, _ in pasture["animals"])
            seen["pasture animals"] += len(pasture["animals"])
        for block in plan["blocks"]:
            for lot in block["lots"]:
                seen[lot["use"]] += 1
                if lot["use"] == "build":
                    seen[lot["building"].get("farm")] += 1
                seen["pen animals"] += len(lot.get("animals", []))
    for key in ("house", "barn", "field", "orchard", "pen", "pen animals", "pasture animals"):
        assert seen[key], (key, seen)
