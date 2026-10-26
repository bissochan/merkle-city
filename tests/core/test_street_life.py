"""Street furniture and water life: every kind appears, placements are checked."""

from collections import Counter
from hashlib import sha256

import pytest

from merkle_city.core.clearance import Clearance, boat_shape, circles, turn, unit
from merkle_city.core.clearance import heading_of as heading_toward
from merkle_city.core.plan import build_plan
from merkle_city.core.poly import bbox
from merkle_city.core.validate import validate_plan
from merkle_city.core.waterlife import BOAT_NAMES, heading_of


def dataset(salt: bytes, count: int) -> list[bytes]:
    return [sha256(salt + i.to_bytes(4, "big")).digest() for i in range(count)]


def test_heading_table_is_a_unit_circle():
    for heading in range(360):
        c, s = unit(heading)
        assert 998_000 <= c * c + s * s <= 1_002_000
    assert unit(15) == (966, 259) and unit(135) == (-707, 707)
    assert turn(0, 0, 90, 1_000, 0) == (0, 1_000)
    assert heading_of(5, 1) == 15 and heading_of(-1, -1) == 225
    assert heading_toward(1, 1) == 45 and heading_toward(0, -3) == 270


def test_boat_shapes_cover_the_hull():
    for length, width in ((4_000, 1_600), (30_000, 8_000)):
        shape = boat_shape(length, width)
        assert shape[0][0] - shape[0][2] == -length // 2
        assert shape[-1][0] + shape[-1][2] == length // 2


def test_clearance_is_exact():
    clearance = Clearance()
    clearance.add(circles(((0, 0, 1_000),), 0, 0, 0))
    assert clearance.free([(2_000, 0, 1_000)])  # touching is not overlapping
    assert not clearance.free([(1_999, 0, 1_000)])


def test_every_kind_of_furniture_and_boat_appears():
    furniture: Counter = Counter()
    boats: Counter = Counter()
    ducks = jetties = 0
    for i in range(60):
        plan = build_plan(dataset(i.to_bytes(2, "big"), 9))
        furniture.update({k: len(v) for k, v in plan["furniture"].items()})
        boats.update(BOAT_NAMES[b[3]] for b in plan["water_life"]["boats"])
        ducks += len(plan["water_life"]["ducks"])
        jetties += len(plan["water_life"]["jetties"])
    assert all(furniture[k] > 0 for k in plan["furniture"]), furniture
    assert set(boats) == set(BOAT_NAMES)
    assert ducks > 0 and jetties > 0


def test_dehors_stand_in_front_of_shops_in_their_accent():
    plan = next(p for p in (build_plan(dataset(b"shops" + bytes([k]), 9)) for k in range(100))
                if p["traits"]["style"] == "contemporary" and p["furniture"]["dehors"])  # fmt: skip
    accents = {lot["building"]["accent"] for b in plan["blocks"] for lot in b["lots"]
               if lot["use"] == "build" and lot["building"]["ground"] == "shop"}  # fmt: skip
    assert plan["furniture"]["dehors"]
    assert {d[3] for d in plan["furniture"]["dehors"]} <= accents


def first(plan, key):
    if key in plan["furniture"] and plan["furniture"][key]:
        return plan["furniture"][key][0]
    return plan["water_life"][key][0]


@pytest.mark.parametrize(
    ("key", "move", "message"),
    [
        ("dehors", lambda item, plan: _onto_road(item, plan), "not on a walkway"),
        ("planters", lambda item, plan: item.__setitem__(slice(0, 2), plan["lamps"][0][:2]),
         "overlaps something"),
        ("boats", lambda item, plan: item.__setitem__(slice(0, 2), [0, 0]), "not in the water"),
        ("ducks", lambda item, plan: item.__setitem__(slice(0, 2), [0, 0]), "not in the water"),
    ],
)  # fmt: skip
def test_validator_reports_misplaced_street_life(key, move, message):
    for i in range(400):
        plan = build_plan(dataset(i.to_bytes(2, "big"), 9))
        if (plan["water"]["kind"] == "sea" and plan["furniture"]["dehors"]
                and plan["water_life"]["ducks"] and plan["water_life"]["boats"]):  # fmt: skip
            break
    assert validate_plan(plan) == []
    move(first(plan, key), plan)
    assert any(message in problem for problem in validate_plan(plan)), message


def _onto_road(item, plan):
    street = next(s for s in plan["streets"] if s["kind"] == "street")
    x0, y0, x1, y1 = bbox(street["polygon"])
    item[0], item[1] = (x0 + x1) // 2, (y0 + y1) // 2
