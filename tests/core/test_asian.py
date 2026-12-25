"""The Asian style: curved roofs, pagodas and training yards among mountains and pillars."""

from collections import Counter

from style_cities import styled_plans

from merkle_city.core.asian import MIX
from merkle_city.core.poly import contains_point
from merkle_city.core.styles import ASIAN
from merkle_city.core.validate import validate_plan


def test_asian_towns_are_valid_and_asian():
    seen: Counter = Counter()
    kinds = {k for k, _ in ASIAN.major_landmarks} | {
        k for k, _ in ASIAN.minor_landmarks} | {"lighthouse"}  # fmt: skip
    found = dense = mountains = gates = hamlets = pillars = 0
    for plan in styled_plans("asian", b"asian", 16):
        assert validate_plan(plan) == []
        assert plan["traits"]["palette"]["name"] == "asian"
        assert all(lm["kind"] in kinds for lm in plan["landmarks"])
        assert not plan["water_life"]["port"]
        dense += plan["dense"]
        gates += bool(plan["water_torii"])
        pillars += bool(plan["peaks"]["pillars"])
        rocks = [e for e in plan["blocks"] if e["kind"] == "mountain"]
        mountains += bool(rocks)
        for entry in rocks:
            # Nothing grows or stands on a mountain block but the mountain.
            assert not entry["lots"] and entry["mountain"]["peak"]
            for x, y, *_ in plan["plants"]["items"]:
                assert not any(contains_point([tuple(p) for p in part], (x, y))
                               for part in entry["polygons"])  # fmt: skip
        hamlets += any(e.get("park", {}).get("houses") for e in plan["blocks"])
        for block in plan["blocks"]:
            for lot in block["lots"]:
                if lot["use"] == "build":
                    seen[lot["building"]["asian"]] += 1
        found += 1
    assert found == 16
    assert dense and dense < found, dense
    assert mountains and gates and hamlets and pillars == found
    everyday = {k for table in MIX.values() for k, _ in table} - {"yard"}
    assert all(seen[k] for k in everyday), seen
