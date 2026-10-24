"""Lots on polygonal blocks, and the frame a building takes on its lot.

A block that is not a 48 m square (any layout but the grid) is cut into lots by
straight cuts across the longer side of its oriented bounding box, near the middle,
until the lots are small enough. A straight cut leaves both pieces on the block's
edge, hence on a street; a cut is kept only if both pieces keep enough frontage.
Cut points are rounded to the block's side of the edge they fall on, so a lot never
pokes out of its block; the lots cover the block up to slivers under a millimetre.

A building stands in its own frame on the lot: x along the lot's longest frontage, y
into the lot. Its lot is the largest rectangle of that frame that fits inside the
lot, with its south side on the street.
"""

from collections.abc import Sequence
from fractions import Fraction
from math import floor

from merkle_city.core.clearance import heading_of, unit_micro
from merkle_city.core.geometry import Rect
from merkle_city.core.poly import (
    Point,
    Polygon,
    area2,
    bbox,
    contains_point,
    length,
    orient,
    polygon_within,
    rect_polygon,
    segment_point_at_most,
)
from merkle_city.core.rng import Stream

CUT_PERMILLE = (420, 580)
"""Where along the longer side a cut falls."""
SLIVER_MM = 2
"""A lot side within this of the block's edge lies on it."""
INSCRIBED_STEP_MM = 1_000
LOT_MARGIN_MM = 300
"""A building's lot rectangle keeps this far inside the lot polygon."""
FRONT_PROBE_MM = 1_500
FRONT_REACH_MM = 3_000


def _edges(poly: Sequence[Point]):
    return zip(poly, list(poly[1:]) + [poly[0]], strict=True)


# --------------------------------------------------------------------------- cutting


def _inward_point(a: Point, b: Point, num_x: int, num_y: int, den: int) -> Point:
    """The lattice point nearest (num_x / den, num_y / den), a point of segment a-b, that
    lies on its left (the inside of a counter-clockwise polygon) or on it."""
    best = None
    for x in (num_x // den, -(-num_x // den)):
        for y in (num_y // den, -(-num_y // den)):
            if orient(a, b, (x, y)) < 0:
                continue
            gap = (x * den - num_x) ** 2 + (y * den - num_y) ** 2
            if best is None or gap < best[0]:
                best = (gap, (x, y))
    if best is None:  # cannot happen for a non-degenerate edge, but stay on it
        return (num_x // den, num_y // den)
    return best[1]


def cut(poly: Sequence[Point], m: Point, u: Point) -> tuple[Polygon, Polygon] | None:
    """The polygon cut by the line through m along u, into (left, right) pieces; None when
    the line misses it, touches a vertex or crosses it more than twice."""

    def side(p: Point) -> int:
        return u[0] * (p[1] - m[1]) - u[1] * (p[0] - m[0])

    values = [side(p) for p in poly]
    if any(v == 0 for v in values) or all(v > 0 for v in values) or all(v < 0 for v in values):
        return None
    pieces: tuple[list[Point], list[Point]] = ([], [])
    current = 0 if values[0] > 0 else 1
    crossings = 0
    n = len(poly)
    for k in range(n):
        a, b = poly[k], poly[(k + 1) % n]
        sa, sb = values[k], values[(k + 1) % n]
        pieces[current].append(a)
        if (sa > 0) != (sb > 0):
            den = sa - sb
            num_x = a[0] * den + (b[0] - a[0]) * sa
            num_y = a[1] * den + (b[1] - a[1]) * sa
            if den < 0:
                den, num_x, num_y = -den, -num_x, -num_y
            c = _inward_point(a, b, num_x, num_y, den)
            pieces[current].append(c)
            current = 1 - current
            pieces[current].append(c)
            crossings += 1
    if crossings != 2:
        return None
    left, right = tuple(pieces[0]), tuple(pieces[1])
    if area2(left) <= 0 or area2(right) <= 0:
        return None
    return left, right


def frontage(lot: Sequence[Point], block: Sequence[Point]) -> int:
    """How much of the lot's outline lies on the block's edge (mm)."""
    total = 0
    for p, q in _edges(lot):
        for a, b in _edges(block):
            if segment_point_at_most(a, b, p, SLIVER_MM) and segment_point_at_most(
                a, b, q, SLIVER_MM
            ):
                total += length(p, q)
                break
    return total


def _axes(poly: Sequence[Point]) -> tuple[Point, Point]:
    """(longer, shorter) axes of the polygon's smallest bounding box among the directions
    of its edges, as integer vectors."""
    best = None
    for p, q in _edges(poly):
        d = (q[0] - p[0], q[1] - p[1])
        if d == (0, 0):
            continue
        along = [p_[0] * d[0] + p_[1] * d[1] for p_ in poly]
        across = [d[0] * p_[1] - d[1] * p_[0] for p_ in poly]
        ea, ec = max(along) - min(along), max(across) - min(across)
        score = Fraction(ea * ec, d[0] * d[0] + d[1] * d[1])
        if best is None or score < best[0]:
            perp = (-d[1], d[0])
            best = (score, (d, perp) if ea >= ec else (perp, d))
    return best[1]


def _middle_cut(poly: Sequence[Point], axis: Point, stream: Stream):
    """A cut across `axis`, between 42 % and 58 % of the polygon's extent along it."""
    along = [p[0] * axis[0] + p[1] * axis[1] for p in poly]
    low, high = min(along), max(along)
    t = low + (high - low) * stream.between(*CUT_PERMILLE) // 1000
    norm2 = axis[0] * axis[0] + axis[1] * axis[1]
    m = (round(Fraction(axis[0] * t, norm2)), round(Fraction(axis[1] * t, norm2)))
    for nudge in range(3):  # step off a vertex the line would touch
        found = cut(poly, (m[0] + nudge, m[1]), (-axis[1], axis[0]))
        if found:
            return found
    return None


def subdivide(block: Sequence[Point], stream: Stream, max_area: int, min_area: int,
              min_front: int) -> list[Polygon]:  # fmt: skip
    """Lots that cover the block, each at most about `max_area` mm² where cuts allow, at
    least `min_area`, with at least `min_front` mm on the block's edge."""

    def split(poly: Polygon, label: str) -> list[Polygon]:
        if area2(poly) <= 2 * max_area:
            return [poly]
        s = stream.fork(label)
        for axis in _axes(poly):
            found = _middle_cut(poly, axis, s)
            if found and all(area2(p) >= 2 * min_area and frontage(p, block) >= min_front
                             for p in found):  # fmt: skip
                return split(found[0], label + "a") + split(found[1], label + "b")
        return [poly]

    return split(tuple(block), "l")


# ------------------------------------------------------------------------------ fitting


def _slice(poly: Sequence[Point], y: int) -> tuple[int, int] | None:
    """The outermost crossings (rounded inwards) of the polygon with the line at y."""
    xs = []
    for (x0, y0), (x1, y1) in _edges(poly):
        if (y0 <= y <= y1 or y1 <= y <= y0) and y0 != y1:
            xs.append(Fraction(x0) + Fraction((x1 - x0) * (y - y0), y1 - y0))
        elif y0 == y1 == y:
            xs += [Fraction(x0), Fraction(x1)]
    if len(xs) < 2:
        return None
    return -floor(-min(xs)), floor(max(xs))


def inscribed_rect(poly: Sequence[Point], square: bool = False, bottom: int | None = None,
                   step: int = INSCRIBED_STEP_MM) -> Rect | None:  # fmt: skip
    """A large axis-aligned rectangle (or square) inside the polygon, searched on a grid
    of `step`; with `bottom`, its lower side lies on that line."""
    _, y_low, _, y_high = bbox(poly)
    lows = [bottom] if bottom is not None else list(range(y_low, y_high, step))
    candidates = []
    for y0 in lows:
        s0 = _slice(poly, y0)
        if s0 is None:
            continue
        for y1 in range(y0 + step, y_high + 1, step):
            s1 = _slice(poly, y1)
            if s1 is None:
                continue
            x0, x1 = max(s0[0], s1[0]), min(s0[1], s1[1])
            if x1 - x0 < step:
                continue
            if square:
                side = min(x1 - x0, y1 - y0)
                cx = (x0 + x1) // 2
                rect = (cx - side // 2, y0, cx - side // 2 + side, y0 + side)
            else:
                rect = (x0, y0, x1, y1)
            candidates.append(((rect[2] - rect[0]) * (rect[3] - rect[1]), rect))
    for _, rect in sorted(candidates, key=lambda c: (-c[0], c[1])):
        if polygon_within(poly, rect_polygon(rect)):
            return rect
    return None


def to_frame(origin: Point, heading: int, p: Point) -> Point:
    """A plan point in the frame (origin, heading), to the millimetre."""
    c, s = unit_micro(heading)
    dx, dy = p[0] - origin[0], p[1] - origin[1]
    return ((dx * c + dy * s) // 1_000_000, (-dx * s + dy * c) // 1_000_000)


def from_frame(origin: Point, heading: int, p: Point) -> Point:
    """A point of the frame (origin, heading) in the plan, to the millimetre."""
    c, s = unit_micro(heading)
    return (origin[0] + (p[0] * c - p[1] * s) // 1_000_000,
            origin[1] + (p[0] * s + p[1] * c) // 1_000_000)  # fmt: skip


SIDES = {"s": ((0, -1), 1), "e": ((1, 0), 2), "n": ((0, 1), 3), "w": ((-1, 0), 0)}
"""A rectangle side's outward direction and the coordinate it lies on."""


def fit(lot: Sequence[Point], block: Sequence[Point]) -> tuple[dict, Rect, list[str]] | None:
    """The frame of a building on the lot (its x along the lot's longest frontage), the
    lot as a rectangle of that frame, and the rectangle's sides that face a street."""
    fronts = []
    for p, q in _edges(lot):
        if any(
            segment_point_at_most(a, b, p, SLIVER_MM) and segment_point_at_most(a, b, q, SLIVER_MM)
            for a, b in _edges(block)
        ):
            fronts.append((length(p, q), p, q))
    if not fronts:
        return None
    _, p, q = max(fronts, key=lambda f: (f[0], f[1], f[2]))
    heading = heading_of(q[0] - p[0], q[1] - p[1])
    local = [to_frame(p, heading, v) for v in lot]
    rect = inscribed_rect(local, bottom=max(0, max(to_frame(p, heading, q)[1], 0)))
    if rect is None:
        return None
    m = LOT_MARGIN_MM
    rect = (rect[0] + m, rect[1] + m, rect[2] - m, rect[3] - m)
    if rect[2] <= rect[0] or rect[3] <= rect[1]:
        return None
    local_fronts = [(to_frame(p, heading, a), to_frame(p, heading, b)) for _, a, b in fronts]
    sides = ["s"]
    for name, ((ox, oy), _) in SIDES.items():
        if name == "s":
            continue
        x = (rect[0] + rect[2]) // 2 if ox == 0 else (rect[2] if ox > 0 else rect[0])
        y = (rect[1] + rect[3]) // 2 if oy == 0 else (rect[3] if oy > 0 else rect[1])
        probe = (x + ox * FRONT_PROBE_MM, y + oy * FRONT_PROBE_MM)
        if not contains_point(local, probe) and any(
            segment_point_at_most(a, b, probe, FRONT_REACH_MM) for a, b in local_fronts
        ):
            sides.append(name)
    order = [s for s in "senw" if s in sides]
    return {"origin": list(p), "heading": heading}, rect, order
