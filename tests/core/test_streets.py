from hashlib import sha256

import pytest

from merkle_city.core.layout import STREET_MM, spiral_cell
from merkle_city.core.poly import bbox
from merkle_city.core.streets import DRIVEABLE, PROFILES, corridor_kind, plan_streets
from merkle_city.core.water import Water


def seed(i: int) -> bytes:
    return sha256(i.to_bytes(4, "big")).digest()


@pytest.mark.parametrize("kind", sorted(PROFILES))
def test_profiles_fill_the_corridor(kind):
    assert sum(width for _, width in PROFILES[kind]) == STREET_MM


def test_outer_corridors_are_always_driveable():
    for i in range(200):
        assert corridor_kind("v", 0, 0, False, Water("none"), seed(i)) in DRIVEABLE


def test_inner_corridors_vary_and_kinds_are_stable():
    kinds = {corridor_kind("h", 0, 0, True, Water("none"), seed(i)) for i in range(300)}
    assert {"street", "lane", "pedestrian", "garden", "boulevard"} <= kinds
    assert corridor_kind("h", 0, 0, True, Water("none"), seed(7)) == corridor_kind(
        "h", 0, 0, True, Water("none"), seed(7)
    )


def test_a_nine_block_city_is_not_a_checkerboard():
    mixed = 0
    for i in range(40):
        cells = [spiral_cell(k) for k in range(9)]
        streets = plan_streets(cells, dict.fromkeys(cells, 1), Water("none"), seed(i))
        kinds = {s["kind"] for s in streets["streets"]}
        mixed += len(kinds) >= 3
    assert mixed >= 30


def test_no_traffic_on_walkways():
    cells = [spiral_cell(k) for k in range(9)]
    for i in range(20):
        streets = plan_streets(cells, dict.fromkeys(cells, 1), Water("none"), seed(i))
        walkways = [bbox(s["polygon"]) for s in streets["streets"] if s["kind"] not in DRIVEABLE]
        for x, y, *_ in streets["vehicles"]:
            assert not any(r[0] <= x <= r[2] and r[1] <= y <= r[3] for r in walkways)
