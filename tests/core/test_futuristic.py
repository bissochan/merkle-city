"""The futuristic style: towers of impossible shapes, glass cubes, domes and blocks."""

from collections import Counter
from hashlib import sha256

from merkle_city.core.futuristic import LOW, TOWERS
from merkle_city.core.plan import build_plan, root_leaves
from merkle_city.core.styles import FUTURISTIC
from merkle_city.core.validate import validate_plan


def test_futuristic_cities_are_valid_and_futuristic():
    seen: Counter = Counter()
    kinds = {k for k, _ in FUTURISTIC.major_landmarks} | {
        k for k, _ in FUTURISTIC.minor_landmarks} | {"lighthouse"}  # fmt: skip
    found = 0
    for i in range(1200):
        root = sha256(b"future" + i.to_bytes(2, "big")).digest()
        plan = build_plan(root_leaves(root), root)
        if plan["traits"]["style"] != "futuristic":
            continue
        assert validate_plan(plan) == []
        assert plan["traits"]["palette"]["name"] == "future"
        assert all(lm["kind"] in kinds for lm in plan["landmarks"])
        assert plan["elevated"] is not None
        for block in plan["blocks"]:
            for lot in block["lots"]:
                if lot["use"] == "build" and lot["building"].get("futur"):
                    seen[lot["building"]["futur"]] += 1
        found += 1
        if found == 16:
            break
    assert found == 16
    assert all(seen[k] for k in (*TOWERS, *LOW)), seen
    assert sum(seen[k] for k in TOWERS) > sum(seen[k] for k in LOW) // 2, seen
