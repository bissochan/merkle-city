from hashlib import sha256

from merkle_city.core.layout import HALF, PITCH_MM, STREET_MM
from merkle_city.core.water import (
    QUAY_MM,
    SEA_START_MM,
    Water,
    intersection_on_canal,
    on_canal,
    pier,
    plan_water,
)


def seed(i: int) -> bytes:
    return sha256(i.to_bytes(4, "big")).digest()


def test_inland_has_no_water():
    assert plan_water("inland", seed(0)) == Water("none")


def test_canal_fills_a_street_line_between_its_quays():
    lines = set()
    for i in range(40):
        water = plan_water("canal", seed(i))
        axis, position = water.line
        lines.add(water.line)
        [rect] = water.rects
        low = position * PITCH_MM + HALF
        across = (rect[1], rect[3]) if axis == "h" else (rect[0], rect[2])
        assert across == (low + QUAY_MM, low + STREET_MM - QUAY_MM)
        assert water == plan_water("canal", seed(i))
    assert lines == {("h", -1), ("h", 0), ("v", -1), ("v", 0)}


def test_canal_membership():
    water = Water("canal", line=("h", 0))
    assert on_canal("h", (1, 0), water) and not on_canal("v", (0, 0), water)
    assert intersection_on_canal(-1, 0, water) and not intersection_on_canal(0, 1, water)


def test_sea_starts_beyond_a_full_city_and_its_promenade():
    for i in range(20):
        water = plan_water("seafront", seed(i))
        [sea] = water.rects
        outer_street = PITCH_MM + HALF + STREET_MM
        distance = {"north": sea[1], "east": sea[0], "south": -sea[3], "west": -sea[2]}[water.side]
        assert distance == SEA_START_MM > outer_street
        p = pier(water)
        assert (p[2] - p[0]) * (p[3] - p[1]) > 0


def test_a_lake_is_a_closed_rounded_water_on_the_city_edge():
    from merkle_city.core.river import LAKE_DISTANCE_MM, plan_lake, point_near

    for i in range(40):
        lake = plan_lake(sha256(b"lake" + bytes([i])).digest())
        assert lake.closed and 2 <= len(lake.points) <= 4
        cx = sum(p[0] for p in lake.points) // len(lake.points)
        cy = sum(p[1] for p in lake.points) // len(lake.points)
        assert point_near(lake, (cx, cy))
        assert not point_near(lake, (0, 0))  # the city's centre stays dry
        assert (cx * cx + cy * cy) ** 0.5 >= LAKE_DISTANCE_MM[0] - 30_000
