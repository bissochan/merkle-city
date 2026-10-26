"""The ruins style: an overgrown ancient city among sand, trees and wide water."""

from collections import Counter
from hashlib import sha256

from merkle_city.core.plan import build_plan, root_leaves
from merkle_city.core.ruins import RUINS
from merkle_city.core.styles import RUINS as STYLE
from merkle_city.core.validate import validate_plan


def test_ruined_cities_are_valid_and_ruined():
    seen: Counter = Counter()
    kinds = {k for k, _ in STYLE.major_landmarks} | {
        k for k, _ in STYLE.minor_landmarks} | {"lighthouse"}  # fmt: skip
    found = 0
    for i in range(1200):
        root = sha256(b"ruins" + i.to_bytes(2, "big")).digest()
        plan = build_plan(root_leaves(root), root)
        if plan["traits"]["style"] != "ruins":
            continue
        assert validate_plan(plan) == []
        assert plan["traits"]["palette"]["name"] == "ruin"
        assert plan["water"]["kind"] in ("river", "lake", "sea")
        assert not plan["vehicles"]["items"] and not plan["water_life"]["port"]
        assert all(lm["kind"] in kinds for lm in plan["landmarks"])
        for block in plan["blocks"]:
            for lot in block["lots"]:
                if lot["use"] == "build":
                    seen[lot["building"]["ruin"]] += 1
        found += 1
        if found == 12:
            break
    assert found == 12
    assert all(seen[k] for k, _ in RUINS), seen
