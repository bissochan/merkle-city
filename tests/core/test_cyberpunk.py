"""The cyberpunk style: its traits, dressing and slums (docs/plan-format.md, "Styles")."""

from collections import Counter
from hashlib import sha256

from merkle_city.core.neon import CORPORATIONS
from merkle_city.core.plan import build_plan, root_leaves
from merkle_city.core.validate import validate_plan


def plans(style: str, count: int):
    found = []
    for i in range(400):
        root = sha256(b"style" + i.to_bytes(2, "big")).digest()
        plan = build_plan(root_leaves(root), root)
        if plan["traits"]["style"] == style:
            found.append(plan)
        if len(found) == count:
            return found
    return found


def test_cyberpunk_cities_are_valid_and_dressed():
    seen: Counter = Counter()
    for plan in plans("cyberpunk", 8):
        assert validate_plan(plan) == []
        assert plan["plants"]["items"] == []
        assert plan["traits"]["palette"]["name"] == "neon"
        seen["holograms"] += len(plan["holograms"])
        seen["manholes"] += len(plan["sewers"]["manholes"])
        seen["outfalls"] += len(plan["sewers"]["outfalls"])
        seen["elevated"] += plan["elevated"] is not None and len(plan["elevated"]["points"]) > 1
        seen["skybridges"] += len(plan["skybridges"])
        seen["favelas"] += len(plan["favelas"])
        seen["favela blocks"] += sum(b["kind"] == "favela" for b in plan["blocks"])
        for ring in plan["corporate"]:
            assert (ring["name"], tuple(ring["colour"])) in CORPORATIONS
            seen["corporate"] += 1
        for block in plan["blocks"]:
            for lot in block["lots"]:
                if lot["use"] != "build":
                    continue
                building = lot["building"]
                seen["megablocks"] += bool(building.get("megablock"))
                seen["neon"] += bool(building.get("neon"))
                assert not (building.get("megablock") and building["neon"]
                            and building["neon"]["bands"])  # fmt: skip
    assert all(seen[k] for k in ("holograms", "manholes", "outfalls", "elevated", "skybridges",
                                 "favelas", "favela blocks", "corporate", "megablocks",
                                 "neon")), seen  # fmt: skip


def test_contemporary_cities_have_none_of_it():
    for plan in plans("contemporary", 4):
        assert not plan["traits"]["rain"]
        assert plan["holograms"] == plan["corporate"] == plan["favelas"] == []
        assert plan["sewers"] == {"manholes": [], "outfalls": []}
        assert plan["elevated"] is None and plan["skybridges"] == []
        assert all(b["kind"] != "favela" for b in plan["blocks"])


def test_validator_reports_misplaced_shacks_and_manholes():
    plan = next(p for p in plans("cyberpunk", 8) if p["favelas"] and p["sewers"]["manholes"])
    street = next(s for s in plan["streets"] if s["kind"] == "street")
    x, y = street["points"][len(street["points"]) // 2]
    plan["favelas"][0][:4] = [x - 1_000, y - 1_000, x + 1_000, y + 1_000]
    plan["sewers"]["manholes"][0][:2] = [plan["site"]["rect"][0] + 1, plan["site"]["rect"][1] + 1]
    problems = validate_plan(plan)
    assert any("stands on a street" in p for p in problems)
    assert any("manhole" in p for p in problems)
