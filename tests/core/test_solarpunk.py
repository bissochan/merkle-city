"""The solarpunk style: green towers, condominiums, water plazas and the dense variant."""

from collections import Counter
from hashlib import sha256

from merkle_city.core.plan import build_plan, root_leaves
from merkle_city.core.solar import TOWERS
from merkle_city.core.styles import SOLARPUNK
from merkle_city.core.validate import validate_plan


def cities(count: int):
    found = []
    for i in range(900):
        root = sha256(b"solar" + i.to_bytes(2, "big")).digest()
        plan = build_plan(root_leaves(root), root)
        if plan["traits"]["style"] == "solarpunk":
            found.append(plan)
        if len(found) == count:
            break
    return found


def towers(plan) -> int:
    return sum(1 for b in plan["blocks"] for lot in b["lots"]
               if lot["use"] == "build" and lot["building"].get("solar") in TOWERS)  # fmt: skip


def test_solarpunk_cities_are_valid_and_green():
    seen: Counter = Counter()
    kinds = {k for k, _ in SOLARPUNK.major_landmarks} | {
        k for k, _ in SOLARPUNK.minor_landmarks} | {"lighthouse"}  # fmt: skip
    plans = cities(16)
    for plan in plans:
        assert validate_plan(plan) == []
        assert plan["traits"]["palette"]["name"] == "solar"
        assert all(lm["kind"] in kinds for lm in plan["landmarks"])
        seen["dense"] += plan["dense"]
        for block in plan["blocks"]:
            for lot in block["lots"]:
                if lot["use"] == "plaza":
                    seen["pools"] += len(lot.get("pools", []))
                if lot["use"] == "build" and lot["building"].get("solar"):
                    b = lot["building"]
                    seen[b["solar"]] += 1
                    seen[b["water"]] += 1
    assert all(seen[k] for k in (*TOWERS, "condo", "pools", "falls", "pool")), seen
    assert 0 < seen["dense"] < len(plans), seen
    dense = [p for p in plans if p["dense"]]
    airy = [p for p in plans if not p["dense"]]
    assert sum(map(towers, dense)) / len(dense) > sum(map(towers, airy)) / len(airy)
