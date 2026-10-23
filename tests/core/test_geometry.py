from hypothesis import given
from hypothesis import strategies as st

from merkle_city.core.geometry import area, contains, intersection, overlaps, subtract, touches


@st.composite
def rects(draw):
    x0 = draw(st.integers(-50, 50))
    y0 = draw(st.integers(-50, 50))
    return (x0, y0, x0 + draw(st.integers(1, 60)), y0 + draw(st.integers(1, 60)))


@given(rects(), rects())
def test_subtract_tiles_the_remainder(rect, cutter):
    pieces = subtract(rect, cutter)
    cut = intersection(rect, cutter)
    assert all(contains(rect, piece) and not overlaps(piece, cutter) for piece in pieces)
    assert all(not overlaps(a, b) for i, a in enumerate(pieces) for b in pieces[i + 1 :])
    assert sum(map(area, pieces)) == area(rect) - (area(cut) if cut else 0)


def test_touches_needs_a_shared_edge_not_a_corner():
    assert touches((0, 0, 10, 10), (10, 0, 20, 5))
    assert touches((0, 0, 10, 10), (5, 5, 15, 15))
    assert not touches((0, 0, 10, 10), (10, 10, 20, 20))
    assert not touches((0, 0, 10, 10), (11, 0, 20, 10))
