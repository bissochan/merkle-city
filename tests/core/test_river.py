import math
from hashlib import sha256

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from merkle_city.core.river import (
    BENDS,
    SPAN_MM,
    WIDTH_MM,
    River,
    crossings,
    plan_river,
    point_near,
    rect_near,
)


def seed(i: int) -> bytes:
    return sha256(i.to_bytes(4, "big")).digest()


STRAIGHT = River("x", 10_000, 0, ((-100_000, 0), (100_000, 0)))
"""Water from y = -5000 to 5000."""


@pytest.mark.parametrize("i", range(30))
def test_course_is_deterministic_and_bounded(i):
    river = plan_river(seed(i))
    assert river == plan_river(seed(i))
    assert BENDS[0] <= river.bends <= BENDS[1]
    assert WIDTH_MM[0] <= river.width <= WIDTH_MM[1]
    along = [p[0] if river.flow == "x" else p[1] for p in river.points]
    assert along[0] == -SPAN_MM and along[-1] == SPAN_MM
    assert along == sorted(along)
    assert all(isinstance(v, int) for p in river.points for v in p)


def test_bends_appear_as_turns():
    """The smoothed course changes lateral direction once per bend."""
    for i in range(40):
        river = plan_river(seed(i))
        lateral = [p[1] if river.flow == "x" else p[0] for p in river.points]
        steps = [b - a for a, b in zip(lateral, lateral[1:], strict=False) if b != a]
        turns = sum(1 for a, b in zip(steps, steps[1:], strict=False) if (a > 0) != (b > 0))
        assert turns <= river.bends + 1


def test_point_distance_is_exact():
    assert point_near(STRAIGHT, (0, 4_999))
    assert not point_near(STRAIGHT, (0, 5_000))
    assert point_near(STRAIGHT, (0, 7_999), margin=3_000)
    assert not point_near(STRAIGHT, (150_000, 0))


@settings(max_examples=200)
@given(st.integers(-120_000, 120_000), st.integers(-30_000, 30_000), st.integers(1_000, 20_000),
       st.integers(1_000, 20_000))  # fmt: skip
def test_rect_near_matches_a_dense_sampling(x, y, w, h):
    river = River("x", 10_000, 1, ((-100_000, -20_000), (0, 15_000), (100_000, -5_000)))
    rect = (x, y, x + w, y + h)
    sampled = any(
        point_near(river, (x + w * i // 20, y + h * j // 20)) for i in range(21) for j in range(21)
    )
    if sampled:
        assert rect_near(river, rect)


def test_crossings_cover_the_wet_span_of_a_corridor():
    corridor = (-8_000, -24_000, 8_000, 24_000)  # runs along y, across the river
    [[start, end]] = crossings(STRAIGHT, corridor, "y", margin=2_000)
    assert start == -6_500 and end == 6_500
    assert crossings(STRAIGHT, (-8_000, 20_000, 8_000, 60_000), "y", margin=2_000) == []


def test_meanders_swing_off_the_axis():
    swings = []
    for i in range(40):
        river = plan_river(seed(i))
        if river.bends:
            lateral = [p[1] if river.flow == "x" else p[0] for p in river.points]
            swings.append(max(lateral) - min(lateral))
    assert sum(swings) / len(swings) > 30_000
    assert math.isfinite(sum(swings))
