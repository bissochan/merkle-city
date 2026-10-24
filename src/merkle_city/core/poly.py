"""Polygons and polylines in integer millimetres.

A polygon is a tuple of `(x, y)` vertices, counter-clockwise, without repeating the
first one. A polyline is a sequence of at least two points. Every predicate is exact
integer arithmetic; constructions that need a square root (lengths, offsets) use
`math.isqrt` and round to the nearest millimetre, so the plan and the validator always
agree on the result.
"""

from collections.abc import Sequence
from math import isqrt

from merkle_city.core.geometry import Rect

Point = tuple[int, int]
Polygon = tuple[Point, ...]


def rect_polygon(rect: Rect) -> Polygon:
    x0, y0, x1, y1 = rect
    return ((x0, y0), (x1, y0), (x1, y1), (x0, y1))


def as_rect(poly: Sequence[Point]) -> Rect | None:
    """The rectangle, when the polygon is an axis-aligned rectangle."""
    box = bbox(poly)
    if len(poly) == 4 and set(map(tuple, poly)) == set(rect_polygon(box)):
        return box
    return None


def bbox(poly: Sequence[Point]) -> Rect:
    xs = [p[0] for p in poly]
    ys = [p[1] for p in poly]
    return (min(xs), min(ys), max(xs), max(ys))


def area2(poly: Sequence[Point]) -> int:
    """Twice the signed area: positive for counter-clockwise polygons."""
    total = 0
    for k, (x0, y0) in enumerate(poly):
        x1, y1 = poly[(k + 1) % len(poly)]
        total += x0 * y1 - x1 * y0
    return total


def orient(p: Point, q: Point, r: Point) -> int:
    """1 if p, q, r turn left, -1 if right, 0 if collinear."""
    value = (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
    return (value > 0) - (value < 0)


def on_segment(p: Point, a: Point, b: Point) -> bool:
    return (
        orient(a, b, p) == 0
        and min(a[0], b[0]) <= p[0] <= max(a[0], b[0])
        and min(a[1], b[1]) <= p[1] <= max(a[1], b[1])
    )


def segments_cross(a: Point, b: Point, c: Point, d: Point) -> bool:
    """The segments cross at a single point inside both (touching does not count)."""
    return orient(a, b, c) * orient(a, b, d) < 0 and orient(c, d, a) * orient(c, d, b) < 0


def _edges(poly: Sequence[Point]):
    return zip(poly, list(poly[1:]) + [poly[0]], strict=True)


def contains_point(poly: Sequence[Point], p: Point, strict: bool = False) -> bool:
    """Inside the polygon, or on its boundary unless `strict`."""
    for a, b in _edges(poly):
        if on_segment(p, a, b):
            return not strict
    x, y = p
    inside = False
    for (x0, y0), (x1, y1) in _edges(poly):
        if (y0 > y) != (y1 > y):
            # Where the edge meets the horizontal line through p, compared exactly.
            cross = (x1 - x0) * (y - y0) - (x - x0) * (y1 - y0)
            if (cross > 0) == (y1 > y0):
                inside = not inside
    return inside


def _doubled(poly: Sequence[Point]) -> list[Point]:
    return [(2 * x, 2 * y) for x, y in poly]


def _midpoints2(poly: Sequence[Point]) -> list[Point]:
    """Edge midpoints in doubled coordinates, so they stay integers."""
    return [(a[0] + b[0], a[1] + b[1]) for a, b in _edges(poly)]


def _boxes_overlap(a: Rect, b: Rect) -> bool:
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def polygons_overlap(a: Sequence[Point], b: Sequence[Point]) -> bool:
    """The interiors overlap: an edge crosses another, or a vertex or an edge midpoint of
    one lies strictly inside the other. Sharing edges or vertices does not count; together
    with an area sum this tells a tiling apart."""
    if not _boxes_overlap(bbox(a), bbox(b)):
        return False
    for p, q in _edges(a):
        for r, s in _edges(b):
            if segments_cross(p, q, r, s):
                return True
    if any(contains_point(b, p, strict=True) for p in a):
        return True
    if any(contains_point(a, p, strict=True) for p in b):
        return True
    a2, b2 = _doubled(a), _doubled(b)
    if any(contains_point(b2, m, strict=True) for m in _midpoints2(a)):
        return True
    if any(contains_point(a2, m, strict=True) for m in _midpoints2(b)):
        return True
    # Only coinciding boundaries are left (two equal squares): test an inner point.
    a3, b3 = [(3 * x, 3 * y) for x, y in a], [(3 * x, 3 * y) for x, y in b]
    return contains_point(b3, _inner_point3(a), strict=True) or contains_point(
        a3, _inner_point3(b), strict=True
    )


def _inner_point3(poly: Sequence[Point]) -> Point:
    """A point strictly inside the polygon, in tripled coordinates: the centroid of an ear."""
    n = len(poly)
    for k in range(n):
        p, q, r = poly[k - 1], poly[k], poly[(k + 1) % n]
        if orient(p, q, r) <= 0:
            continue
        ear = (p, q, r)
        others = [v for v in poly if v not in ear]
        if not any(contains_point(ear, v) for v in others):
            return (p[0] + q[0] + r[0], p[1] + q[1] + r[1])
    raise ValueError("degenerate polygon")


def polygon_within(outer: Sequence[Point], inner: Sequence[Point]) -> bool:
    """Every point of `inner` lies inside `outer` or on its boundary."""
    if not all(contains_point(outer, p) for p in inner):
        return False
    for p, q in _edges(inner):
        for r, s in _edges(outer):
            if segments_cross(p, q, r, s):
                return False
    outer2 = _doubled(outer)
    return all(contains_point(outer2, m) for m in _midpoints2(inner))


def _segment_distance2(a: Point, b: Point, p: Point) -> tuple[int, int]:
    """Squared distance from p to segment a-b as a fraction (numerator, denominator)."""
    ax, ay = a
    bx, by = b
    px, py = p
    dx, dy = bx - ax, by - ay
    length2 = dx * dx + dy * dy
    dot = (px - ax) * dx + (py - ay) * dy
    if length2 == 0 or dot <= 0:
        return (px - ax) ** 2 + (py - ay) ** 2, 1
    if dot >= length2:
        return (px - bx) ** 2 + (py - by) ** 2, 1
    cross = (px - ax) * dy - (py - ay) * dx
    return cross * cross, length2


def segment_point_within(a: Point, b: Point, p: Point, radius: int) -> bool:
    """Exactly: is point p closer than `radius` to segment a-b?"""
    num, den = _segment_distance2(a, b, p)
    return num < radius * radius * den


def segment_point_at_most(a: Point, b: Point, p: Point, radius: int) -> bool:
    """Exactly: is point p at most `radius` from segment a-b?"""
    num, den = _segment_distance2(a, b, p)
    return num <= radius * radius * den


def point_near_polygon(poly: Sequence[Point], p: Point, margin: int) -> bool:
    """Inside the polygon (boundary included) or at most `margin` from it."""
    if contains_point(poly, p):
        return True
    return any(segment_point_at_most(a, b, p, margin) for a, b in _edges(poly))


def circle_overlaps_polygon(cx: int, cy: int, r: int, poly: Sequence[Point]) -> bool:
    """Exactly: does the open disc overlap the polygon with positive area?"""
    if contains_point(poly, (cx, cy), strict=True):
        return True
    return any(segment_point_within(a, b, (cx, cy), r) for a, b in _edges(poly))


# ------------------------------------------------------------------------------ polylines


def _round_div(n: int, d: int) -> int:
    """n / d rounded to the nearest integer, halves away from zero."""
    if d < 0:
        n, d = -n, -d
    q, rem = divmod(abs(n), d)
    if 2 * rem >= d:
        q += 1
    return q if n >= 0 else -q


def length(a: Point, b: Point) -> int:
    """Euclidean distance, rounded down to the millimetre."""
    return isqrt((b[0] - a[0]) ** 2 + (b[1] - a[1]) ** 2)


def polyline_length(points: Sequence[Point]) -> int:
    return sum(length(a, b) for a, b in zip(points, points[1:], strict=False))


def point_along(points: Sequence[Point], s: int) -> tuple[Point, Point]:
    """The point `s` mm along the polyline (clamped to its ends) and the direction of the
    segment it lies on, as an integer vector."""
    for a, b in zip(points, points[1:], strict=False):
        seg = length(a, b)
        if s <= seg or b == points[-1]:
            t = max(0, min(s, seg))
            dx, dy = b[0] - a[0], b[1] - a[1]
            if seg == 0:
                return a, (dx, dy)
            return (a[0] + _round_div(dx * t, seg), a[1] + _round_div(dy * t, seg)), (dx, dy)
        s -= seg
    raise ValueError("a polyline needs at least two points")


def toward(a: Point, b: Point, distance: int) -> Point:
    """The point `distance` mm from a towards b."""
    return point_along((a, b), distance)[0]


def project(points: Sequence[Point], p: Point) -> int:
    """Distance along the polyline (rounded down) of the point on it nearest to p."""
    best, best_num, best_den, start = 0, None, 1, 0
    for a, b in zip(points, points[1:], strict=False):
        seg = length(a, b)
        dx, dy = b[0] - a[0], b[1] - a[1]
        length2 = dx * dx + dy * dy
        if length2 == 0:
            continue
        dot = max(0, min(length2, (p[0] - a[0]) * dx + (p[1] - a[1]) * dy))
        # Squared distance to the foot a + (dot / length2) · (b - a), as num / length2².
        ex = (p[0] - a[0]) * length2 - dx * dot
        ey = (p[1] - a[1]) * length2 - dy * dot
        num, den = ex * ex + ey * ey, length2 * length2
        if best_num is None or num * best_den < best_num * den:
            best, best_num, best_den = start + dot * seg // length2, num, den
        start += seg
    return best


def offset(p: Point, direction: Point, distance: int) -> Point:
    """`p` moved `distance` mm to the left of `direction` (to the right when negative)."""
    dx, dy = direction
    norm2 = dx * dx + dy * dy
    return (p[0] - _round_sqrt_div(dy * distance, norm2),
            p[1] + _round_sqrt_div(dx * distance, norm2))  # fmt: skip


def _round_sqrt_div(n: int, norm2: int) -> int:
    """n / sqrt(norm2) rounded to the nearest integer (halves away from zero), exactly."""
    n2 = n * n
    q = isqrt(n2 // norm2)  # floor(|n| / sqrt(norm2))
    # Round up when q + 1/2 < |n| / sqrt(norm2), i.e. (2q + 1)² · norm2 <= 4 n².
    if (2 * q + 1) ** 2 * norm2 <= 4 * n2:
        q += 1
    return -q if n < 0 else q


def offset_polyline(points: Sequence[Point], distance: int) -> list[Point]:
    """The polyline moved `distance` mm to its left, with mitred joints."""
    if len(points) == 2:
        a, b = points
        d = (b[0] - a[0], b[1] - a[1])
        return [offset(a, d, distance), offset(b, d, distance)]
    out = [offset(points[0], _dir(points[0], points[1]), distance)]
    for prev, here, nxt in zip(points, points[1:], points[2:], strict=False):
        d0, d1 = _dir(prev, here), _dir(here, nxt)
        p0, p1 = offset(here, d0, distance), offset(here, d1, distance)
        cross = d0[0] * d1[1] - d0[1] * d1[0]
        if cross == 0:
            out.append(p0)
            continue
        # Where the two offset lines meet: p0 + t · d0 with t = ((p1 - p0) × d1) / (d0 × d1).
        num = (p1[0] - p0[0]) * d1[1] - (p1[1] - p0[1]) * d1[0]
        out.append((p0[0] + _round_div(num * d0[0], cross),
                    p0[1] + _round_div(num * d0[1], cross)))  # fmt: skip
    out.append(offset(points[-1], _dir(points[-2], points[-1]), distance))
    return out


def _dir(a: Point, b: Point) -> Point:
    return (b[0] - a[0], b[1] - a[1])


def strip_polygon(points: Sequence[Point], low: int, high: int) -> Polygon:
    """The band between the offsets `low` < `high` (left positive) of a polyline,
    counter-clockwise."""
    right = offset_polyline(points, low)
    left = offset_polyline(points, high)
    return tuple(right + left[::-1])
