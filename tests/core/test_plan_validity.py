"""Whole plans from random datasets must pass the validator (project brief, U4)."""

from hashlib import sha256

from hypothesis import given, settings
from hypothesis import strategies as st

from merkle_city.core.plan import build_plan
from merkle_city.core.validate import validate_plan


def dataset(salt: bytes, count: int) -> list[bytes]:
    return [sha256(salt + i.to_bytes(4, "big")).digest() for i in range(count)]


@settings(max_examples=60, deadline=None)
@given(st.binary(min_size=1, max_size=8), st.integers(min_value=1, max_value=40))
def test_random_plans_are_valid(salt, count):
    assert validate_plan(build_plan(dataset(salt, count))) == []


def test_every_water_kind_and_landmark_is_exercised():
    plans = [build_plan(dataset(bytes([i]), 9)) for i in range(60)]
    assert {p["water"]["kind"] for p in plans} == {"none", "canal", "sea"}
    kinds = {lm["kind"] for p in plans for lm in p["landmarks"]}
    assert kinds == {"fountain", "ferris_wheel", "chapel", "clock_tower", "lighthouse"}


STYLE = ("roof", "parapet", "cornice", "string_course", "windows", "trim", "awning",
         "balconies", "roof_props")  # fmt: skip
"""Building fields that follow the root's architecture trait and may change on append."""


def structure(block: dict) -> dict:
    lots = [
        {**lot, "building": {k: v for k, v in lot["building"].items() if k not in STYLE}}
        if "building" in lot
        else lot
        for lot in block["lots"]
    ]
    return {**block, "lots": lots}


@settings(max_examples=25, deadline=None)
@given(st.binary(min_size=1, max_size=8), st.integers(min_value=2, max_value=30))
def test_appending_keeps_water_and_complete_blocks(salt, count):
    before = build_plan(dataset(salt, count))
    after = build_plan(dataset(salt, count + 1))
    assert before["water"] == after["water"]
    if before["group_size"] != after["group_size"]:
        return  # regrouping at 9 · 2^k leaves is documented, not stable
    # Block 0 can turn into a landmark (chosen by the root); the others keep their structure.
    kept = [structure(b) for b in before["blocks"][1:] if b["complete"]]
    assert [structure(b) for b in after["blocks"][1 : len(kept) + 1]] == kept


def test_validator_reports_problems():
    plan = build_plan(dataset(b"x", 9))
    lot = next(lot for b in plan["blocks"] for lot in b["lots"] if lot["use"] == "build")
    lot["building"]["tiers"][0]["rect"][0] -= 50_000
    assert any("leaves its lot" in problem for problem in validate_plan(plan))
