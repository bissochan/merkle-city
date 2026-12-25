"""The futuristic style: towers of impossible shapes, glass cubes, domes and blocks."""

from collections import Counter

from style_cities import styled_plans

from merkle_city.core.futuristic import LOW, TOWERS
from merkle_city.core.styles import FUTURISTIC
from merkle_city.core.validate import validate_plan


def test_futuristic_cities_are_valid_and_futuristic():
    seen: Counter = Counter()
    kinds = {k for k, _ in FUTURISTIC.major_landmarks} | {
        k for k, _ in FUTURISTIC.minor_landmarks} | {"lighthouse"}  # fmt: skip
    found = 0
    for plan in styled_plans("futuristic", b"future", 16):
        assert validate_plan(plan) == []
        assert plan["traits"]["palette"]["name"] == "future"
        assert all(lm["kind"] in kinds for lm in plan["landmarks"])
        assert plan["elevated"] is not None
        for block in plan["blocks"]:
            for lot in block["lots"]:
                if lot["use"] == "build" and lot["building"].get("futur"):
                    seen[lot["building"]["futur"]] += 1
        found += 1
    assert found == 16
    assert all(seen[k] for k in (*TOWERS, *LOW)), seen
    assert sum(seen[k] for k in TOWERS) > sum(seen[k] for k in LOW) // 2, seen
