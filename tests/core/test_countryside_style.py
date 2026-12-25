"""The countryside style: farm buildings, open lots, pastures and its landmarks."""

from collections import Counter

from style_cities import styled_plans

from merkle_city.core.styles import COUNTRYSIDE
from merkle_city.core.validate import validate_plan


def towns(count: int):
    return styled_plans("countryside", b"farm", count)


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
