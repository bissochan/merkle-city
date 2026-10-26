"""Whole plans from random datasets must pass the validator (project brief, U4)."""

from collections import Counter
from hashlib import sha256

from hypothesis import given, settings
from hypothesis import strategies as st

from merkle_city.core.landmarks import MAJOR, MINOR, _pick
from merkle_city.core.layouts import plan_layout
from merkle_city.core.lots import is_simple
from merkle_city.core.network import build_network
from merkle_city.core.plan import LAYOUT_ATTEMPTS, build_plan, root_leaves
from merkle_city.core.rng import Stream
from merkle_city.core.styles import STYLES
from merkle_city.core.validate import validate_plan


def dataset(salt: bytes, count: int) -> list[bytes]:
    return [sha256(salt + i.to_bytes(4, "big")).digest() for i in range(count)]


@settings(max_examples=60, deadline=None)
@given(st.binary(min_size=1, max_size=8), st.integers(min_value=1, max_value=40))
def test_random_plans_are_valid(salt, count):
    assert validate_plan(build_plan(dataset(salt, count))) == []


@settings(max_examples=60, deadline=None)
@given(st.binary(min_size=32, max_size=32), st.integers(min_value=1, max_value=9))
def test_random_roots_are_valid(root, blocks):
    assert validate_plan(build_plan(root_leaves(root, blocks), root)) == []


def test_every_city_has_a_landmark_and_every_kind_appears():
    kinds: Counter = Counter()
    water = set()
    land = set()
    for i in range(300):
        plan = build_plan(dataset(i.to_bytes(2, "big"), (1, 2, 3, 5, 9)[i % 5]))
        assert plan["landmarks"], i
        kinds.update(lm["kind"] for lm in plan["landmarks"])
        water.add(plan["water"]["kind"])
        land.add((plan["traits"]["layout"], plan["water"]["kind"]))
    assert water == {"none", "river", "lake", "canal", "sea"}
    layouts = ("grid", "warped", "organic", "diagonal", "radial")
    assert {(layout, kind) for layout in layouts for kind in water - {"canal"}} <= land
    assert ("grid", "canal") in land
    tables = [MAJOR, MINOR] + [t for s in STYLES.values()
                               for t in (s.major_landmarks, s.minor_landmarks)]  # fmt: skip
    assert set(kinds) <= {k for table in tables for k, _ in table} | {"lighthouse"}
    # Every kind of every table can be drawn (the full plans above sample only some).
    for table in filter(None, tables):
        drawn = {_pick(Stream(sha256(bytes([k])).digest(), "t"), table) for k in range(200)}
        assert drawn == {k for k, _ in table}


STYLE = ("roof", "parapet", "cornice", "string_course", "windows", "trim", "awning",
         "balconies", "roof_props", "roof_use", "tower_cap", "facade", "colour2",
         "mural")  # fmt: skip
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
    if before["traits"]["style"] != after["traits"]["style"]:
        return  # the style follows the root and weighs the land: documented, not stable
    assert before["water"] == after["water"]
    if before["group_size"] != after["group_size"]:
        return  # regrouping at 9 · 2^k leaves is documented, not stable
    if before["traits"]["style"] != "contemporary":
        return  # a cyberpunk city stretches its buildings and dresses them from the root
    # The major landmark follows the root, so its block may change; the others keep
    # their structure.
    landmark_blocks = {lm["block"] for p in (before, after) for lm in p["landmarks"]}
    kept = [b for b in before["blocks"] if b["complete"] and b["index"] not in landmark_blocks]
    by_index = {b["index"]: b for b in after["blocks"]}
    assert [structure(by_index[b["index"]]) for b in kept] == [structure(b) for b in kept]


def test_validator_reports_problems():
    plan = build_plan(dataset(b"x", 9))
    lot = next(lot for b in plan["blocks"] for lot in b["lots"] if lot["use"] == "build")
    lot["building"]["tiers"][0]["rect"][0] -= 50_000
    assert any("leaves its lot" in problem for problem in validate_plan(plan))
    plan["landmarks"] = []
    assert "the city has no landmark" in validate_plan(plan)


def test_a_fallback_landmark_keeps_its_plaza_trees_out_of_the_river():
    # One block crossed by the river: a block landmark may stand on the wet block, and its
    # plaza trees must stay off the banks.
    found = 0
    for i in range(600):
        plan = build_plan(dataset(i.to_bytes(2, "big"), 1))
        if plan["water"]["kind"] != "river" or not any(
                lm["block"] is not None for lm in plan["landmarks"]):  # fmt: skip
            continue
        assert validate_plan(plan) == []
        found += 1
        if found == 5:
            break
    assert found


def test_traffic_lights_keep_off_the_river_bank():
    # A warped intersection by the river: its walkway square reaches the bank.
    plan = build_plan(dataset(b"\x86\x10\xef\x87", 1))
    assert plan["water"]["kind"] == "river"
    assert validate_plan(plan) == []


def test_odd_lots_get_buildings_that_follow_them_and_plazas_appear():
    seen: Counter = Counter()
    for i in range(80):
        root = sha256(b"odd" + i.to_bytes(2, "big")).digest()
        plan = build_plan(root_leaves(root), root)
        for block in plan["blocks"]:
            for lot in block["lots"]:
                if lot["use"] == "plaza":
                    seen["plaza"] += 1
                elif lot["use"] == "build" and lot["building"]["plan"] == "polygon":
                    seen["polygon"] += 1
                    assert all(isinstance(k, int) for k in lot["building"]["fronts"])
            if block["kind"] == "park" and block["park"]["walks"]:
                seen["walks"] += 1
    assert seen["plaza"] and seen["polygon"] and seen["walks"], seen


def test_roundabouts_appear_with_traffic_and_without_lights():
    seen: Counter = Counter()
    for i in range(60):
        root = sha256(b"rb" + i.to_bytes(2, "big")).digest()
        plan = build_plan(root_leaves(root), root)
        rings = [x for x in plan["intersections"] if x["roundabout"]]
        seen["roundabouts"] += len(rings)
        for x in rings:
            r = x["roundabout"]
            assert r["island"] + 4_500 <= r["ring"]
            cx, cy = x["point"]
            lights = [t for t in plan["furniture"]["traffic_lights"]
                      if (t[0] - cx) ** 2 + (t[1] - cy) ** 2 < r["ring"] ** 2]  # fmt: skip
            assert not lights
            seen["ring cars"] += sum(
                1
                for v in plan["vehicles"]["items"]
                if r["island"] ** 2 < (v[0] - cx) ** 2 + (v[1] - cy) ** 2 < r["ring"] ** 2
            )
    assert seen["roundabouts"] and seen["ring cars"], seen


def test_a_folded_winding_layout_is_drawn_afresh():
    # Organic lanes from this terrain seed fold an intersection over itself on the first
    # draw; a later attempt (as the planner makes) gives a clean network.
    seed = dataset(b"f\xabd\xa8", 2)[0]

    def clean(attempt):
        network = build_network(plan_layout("organic", seed, attempt))
        return all(is_simple([tuple(p) for p in n.polygon]) for n in network.nodes)

    assert not clean(0)
    assert any(clean(k) for k in range(1, LAYOUT_ATTEMPTS))
