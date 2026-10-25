"""The metropolis style: towers, historic walkups, heliports and car parks."""

from collections import Counter
from hashlib import sha256

from merkle_city.core.metropolis import TOWER_SHAPES
from merkle_city.core.plan import build_plan, root_leaves
from merkle_city.core.validate import validate_plan


def metropolises(count: int):
    found = []
    for i in range(400):
        root = sha256(b"metro" + i.to_bytes(2, "big")).digest()
        plan = build_plan(root_leaves(root), root)
        if plan["traits"]["style"] == "metropolis":
            found.append(plan)
        if len(found) == count:
            break
    return found


def test_metropolises_are_valid_and_dressed():
    seen: Counter = Counter()
    for plan in metropolises(10):
        assert validate_plan(plan) == []
        assert plan["traits"]["palette"]["name"] == "metro"
        assert plan["plants"]["items"]
        for block in plan["blocks"]:
            for lot in block["lots"]:
                seen["parked"] += len(lot.get("cars", []))
                if lot["use"] != "build":
                    continue
                building = lot["building"]
                if building["type"] == "skyscraper":
                    assert building["shape"] in {name for name, _ in TOWER_SHAPES}
                    seen[building["shape"]] += 1
                seen["historic"] += bool(building.get("historic"))
                seen["heliport"] += bool(building.get("heliport"))
    assert seen["parked"] and seen["historic"] and seen["heliport"], seen
    assert sum(seen[name] for name, _ in TOWER_SHAPES) >= 30, seen
    assert len([name for name, _ in TOWER_SHAPES if seen[name]]) >= 8, seen


def test_validator_reports_a_car_out_of_its_car_park():
    plan = next(p for p in metropolises(10)
                if any(lot.get("cars") for b in p["blocks"] for lot in b["lots"]))  # fmt: skip
    lot = next(lot for b in plan["blocks"] for lot in b["lots"] if lot.get("cars"))
    lot["cars"][0][0] += 100_000
    assert any("parked car" in p for p in validate_plan(plan))
