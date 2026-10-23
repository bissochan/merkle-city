"""Whole plans from random datasets must pass the validator (project brief, U4)."""

from hashlib import sha256

from hypothesis import given, settings
from hypothesis import strategies as st

from merkle_city.core.plan import build_plan
from merkle_city.core.validate import validate_plan


def dataset(salt: bytes, count: int) -> list[bytes]:
    return [sha256(salt + i.to_bytes(4, "big")).digest() for i in range(count)]


@settings(max_examples=40, deadline=None)
@given(st.binary(min_size=1, max_size=8), st.integers(min_value=1, max_value=200))
def test_random_plans_are_valid(salt, count):
    assert validate_plan(build_plan(dataset(salt, count))) == []


def test_every_water_kind_is_exercised():
    kinds = {build_plan(dataset(bytes([i]), 1))["water"]["kind"] for i in range(30)}
    assert kinds == {"none", "river", "coast"}


def without_roofs(neighbourhood: dict) -> dict:
    """Roof styles follow the root's architecture trait and may change on append by design."""
    lots = [
        {**lot, "building": {k: v for k, v in lot["building"].items() if k != "roof"}}
        if "building" in lot
        else lot
        for lot in neighbourhood["lots"]
    ]
    return {**neighbourhood, "lots": lots}


@settings(max_examples=25, deadline=None)
@given(st.binary(min_size=1, max_size=8), st.integers(min_value=2, max_value=60))
def test_appending_keeps_water_and_complete_neighbourhoods(salt, count):
    before = build_plan(dataset(salt, count))
    after = build_plan(dataset(salt, count + 1))
    assert before["water"] == after["water"]
    kept = [without_roofs(n) for n in before["neighbourhoods"] if n["complete"]]
    assert [without_roofs(n) for n in after["neighbourhoods"][: len(kept)]] == kept


def test_validator_reports_problems():
    plan = build_plan(dataset(b"x", 9))
    lot = next(lot for n in plan["neighbourhoods"] for lot in n["lots"] if lot["use"] == "build")
    plan["water"]["rects"].append(lot["rect"])
    assert any("under water" in problem for problem in validate_plan(plan))
