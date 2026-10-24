from hypothesis import given
from hypothesis import strategies as st

from merkle_city.core.clearance import circle_overlaps_rect
from merkle_city.core.geometry import contains, overlaps
from merkle_city.core.poly import (
    area2,
    as_rect,
    circle_overlaps_polygon,
    contains_point,
    offset,
    offset_polyline,
    point_along,
    point_near_polygon,
    polygon_within,
    polygons_overlap,
    polyline_length,
    rect_polygon,
    strip_polygon,
)

coord = st.integers(min_value=-50, max_value=50)


@st.composite
def rects(draw):
    x0, x1 = sorted(draw(st.lists(coord, min_size=2, max_size=2, unique=True)))
    y0, y1 = sorted(draw(st.lists(coord, min_size=2, max_size=2, unique=True)))
    return (x0, y0, x1, y1)


@given(rects(), coord, coord)
def test_points_in_rectangles(rect, x, y):
    poly = rect_polygon(rect)
    inside = rect[0] <= x <= rect[2] and rect[1] <= y <= rect[3]
    strict = rect[0] < x < rect[2] and rect[1] < y < rect[3]
    assert contains_point(poly, (x, y)) == inside
    assert contains_point(poly, (x, y), strict=True) == strict


@given(rects(), rects())
def test_rectangle_overlap_and_containment_agree(a, b):
    assert polygons_overlap(rect_polygon(a), rect_polygon(b)) == overlaps(a, b)
    assert polygon_within(rect_polygon(a), rect_polygon(b)) == contains(a, b)


@given(rects(), coord, coord, st.integers(min_value=1, max_value=30))
def test_circles_and_margins_on_rectangles(rect, x, y, r):
    poly = rect_polygon(rect)
    assert circle_overlaps_polygon(x, y, r, poly) == circle_overlaps_rect(x, y, r, rect)
    dx = max(rect[0] - x, 0, x - rect[2])
    dy = max(rect[1] - y, 0, y - rect[3])
    assert point_near_polygon(poly, (x, y), r) == (dx * dx + dy * dy <= r * r)


def test_concave_polygons():
    ell = ((0, 0), (20, 0), (20, 10), (10, 10), (10, 20), (0, 20))
    assert area2(ell) == 2 * 300
    assert contains_point(ell, (5, 15)) and not contains_point(ell, (15, 15))
    notch = ((10, 10), (20, 10), (20, 20), (10, 20))
    assert not polygons_overlap(ell, notch)
    assert polygons_overlap(ell, ((5, 5), (15, 5), (15, 15), (5, 15)))
    # A square spanning the notch has every vertex in the L but an edge outside it.
    assert not polygon_within(ell, ((0, 0), (20, 0), (20, 20), (0, 20)))
    assert polygon_within(ell, ((0, 0), (10, 0), (10, 20), (0, 20)))


def test_offsets_are_exact_on_axes_and_rounded_elsewhere():
    assert offset((0, 0), (5, 0), 3) == (0, 3)
    assert offset((0, 0), (0, 5), 3) == (-3, 0)
    assert offset((0, 0), (3, 4), 10) == (-8, 6)
    assert offset((0, 0), (1, 1), 1_000) == (-707, 707)
    assert offset_polyline([(0, 0), (10, 0), (10, 10)], 2) == [(0, 2), (8, 2), (8, 10)]
    assert as_rect(strip_polygon([(0, 0), (40, 0)], -8, 8)) == (0, -8, 40, 8)


def test_points_along_a_polyline():
    line = [(0, 0), (30, 0), (30, 40)]
    assert polyline_length(line) == 70
    assert point_along(line, 10) == ((10, 0), (30, 0))
    assert point_along(line, 50) == ((30, 20), (0, 40))
    assert point_along(line, 99)[0] == (30, 40)
