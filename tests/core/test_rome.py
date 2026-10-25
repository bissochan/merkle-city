"""The ancient Rome style: Roman buildings, landmarks, walls, aqueduct and tombs."""

from collections import Counter
from hashlib import sha256

from merkle_city.core.plan import build_plan, root_leaves
from merkle_city.core.styles import ROME
from merkle_city.core.validate import validate_plan


def towns(count: int):
    found = []
    for i in range(600):
        root = sha256(b"rome" + i.to_bytes(2, "big")).digest()
        plan = build_plan(root_leaves(root), root)
        if plan["traits"]["style"] == "rome":
            found.append(plan)
        if len(found) == count:
            break
    return found


def test_roman_towns_are_valid_and_roman():
    seen: Counter = Counter()
    for plan in towns(12):
        assert validate_plan(plan) == []
        assert plan["traits"]["palette"]["name"] == "roman"
        furniture = plan["furniture"]
        assert not (furniture["traffic_lights"] or furniture["bus_stops"] or furniture["kiosks"])
        assert plan["countryside"]["railway"] is None and plan["water_life"]["port"] is None
        kinds = {k for k, _ in ROME.major_landmarks} | {k for k, _ in ROME.minor_landmarks}
        assert all(lm["kind"] in kinds | {"lighthouse"} for lm in plan["landmarks"])
        for block in plan["blocks"]:
            for lot in block["lots"]:
                if lot["use"] == "build" and lot["building"].get("roman"):
                    seen[lot["building"]["roman"]] += 1
                    if lot["building"]["roman"] == "insula":
                        assert 1 <= lot["building"]["rickety"] <= 2
        seen["walls"] += bool(plan["walls"])
        seen["aqueduct"] += plan["aqueduct"] is not None
        seen["tombs"] += len(plan["tombs"])
    assert seen["domus"] > seen["insula"] and seen["temple"] and seen["tholos"], seen
    assert seen["walls"] == 12 and seen["aqueduct"] >= 6 and seen["tombs"], seen


def test_validator_reports_a_wall_in_the_city():
    plan = next(p for p in towns(6) if p["walls"])
    block = plan["blocks"][0]["polygons"][0]
    x, y = block[0]
    plan["walls"][0] = [x, y, x + 3_000, y + 3_000]
    assert any("Roman work" in p for p in validate_plan(plan))
