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

from merkle_city.core.clearance import heading_of, unit_micro
from merkle_city.core.geometry import Rect
from merkle_city.core.poly import (
    Point,
    Polygon,
    area2,
    bbox,
    contains_point,
    length,
    offset,
    orient,
    polygon_within,
    rect_polygon,
    segment_point_at_most,
    segments_cross,
    toward,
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
    ups, downs = [], []
    for (x0, y0), (x1, y1) in _edges(poly):
        if y0 == y1:
            if y == y0:
                ups += [x0, x1]
                downs += [x0, x1]
        elif y0 <= y <= y1 or y1 <= y <= y0:
            run, rise = (x1 - x0) * (y - y0), y1 - y0
            ups.append(x0 - (-run // rise))
            downs.append(x0 + run // rise)
    if len(ups) < 2:
        return None
    return min(ups), max(downs)


def inscribed_rect(poly: Sequence[Point], square: bool = False, bottoms=None,
                   step: int = INSCRIBED_STEP_MM) -> Rect | None:  # fmt: skip
    """A large axis-aligned rectangle (or square) inside the polygon, searched on a grid
    of `step`; with `bottoms`, its lower side lies on one of those lines."""
    _, y_low, _, y_high = bbox(poly)
    lows = list(bottoms) if bottoms is not None else list(range(y_low, y_high, step))
    candidates = []
    # Every pair of lines on the grid is tried: cut the polygon once per line.
    slices: dict[int, tuple[int, int] | None] = {}

    def slice_at(y: int) -> tuple[int, int] | None:
        if y not in slices:
            slices[y] = _slice(poly, y)
        return slices[y]

    for y0 in lows:
        s0 = slice_at(y0)
        if s0 is None:
            continue
        for y1 in range(y0 + step, y_high + 1, step):
            s1 = slice_at(y1)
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


MIN_FIT_MM = 6_000
"""A lot whose largest rectangle is narrower than this gets no rectangular building."""
FIT_BACK_MM = 8_000
"""A building's lot rectangle may stand this far back from the street chord, behind a
curved front."""


RUN_TURN_PERMILLE = 577
"""tan(30 degrees): a street edge that turns more than this from the previous one starts a
new run (a corner), one that turns less carries on along a curve."""


def front_runs(lot: Sequence[Point], block: Sequence[Point]) -> list[list[tuple]]:
    """The lot's street edges in runs that bend gently from one edge to the next."""
    return _runs(lot, _fronts(lot, block))


def _fronts(lot: Sequence[Point], block: Sequence[Point]) -> list[tuple]:
    """(length, start, end) of the lot's edges on the block's edge, hence on a street."""
    out = []
    edges = list(_edges(block))
    for p, q in _edges(lot):
        near = [(a, b) for a, b in edges if segment_point_at_most(a, b, p, SLIVER_MM)]
        if any(segment_point_at_most(a, b, q, SLIVER_MM) for a, b in near):
            out.append((length(p, q), p, q))
    return out


def _left_of(p: Point, q: Point, lot: Sequence[Point]) -> bool:
    """Most of the lot (its vertices' mean) lies on the left of p-q."""
    n = len(lot)
    mean = (sum(v[0] for v in lot) // n, sum(v[1] for v in lot) // n)
    return orient(p, q, mean) > 0


def _longest_run(lot: Sequence[Point], fronts) -> tuple[Point, Point]:
    """The ends of the longest run of consecutive street edges that bend gently from one
    to the next, end to end."""
    runs = [(run[0][0], run[-1][1]) for run in _runs(lot, fronts)]
    return max(runs, key=lambda r: (length(*r), r))


def _runs(lot: Sequence[Point], fronts) -> list[list[tuple]]:
    on = {(p, q) for _, p, q in fronts}
    edges = list(_edges(lot))
    n = len(edges)

    def joins(k: int) -> bool:
        """Edge k carries on the run of edge k - 1."""
        (a, b), (c, d) = edges[k - 1], edges[k]
        if (a, b) not in on or (c, d) not in on:
            return False
        u, v = (b[0] - a[0], b[1] - a[1]), (d[0] - c[0], d[1] - c[1])
        dot, cross = u[0] * v[0] + u[1] * v[1], u[0] * v[1] - u[1] * v[0]
        return dot > 0 and abs(cross) * 1000 <= RUN_TURN_PERMILLE * dot

    starts = [k for k in range(n) if edges[k] in on and not joins(k)]
    if not starts:  # the whole outline bends gently: each edge on its own
        return [[(p, q)] for _, p, q in fronts]
    runs = []
    for k in starts:
        run, j = [edges[k]], k
        while joins((j + 1) % n) and (j + 1) % n != k:
            j = (j + 1) % n
            run.append(edges[j])
        runs.append(run)
    return runs


def fit(lot: Sequence[Point], block: Sequence[Point]) -> tuple[dict, Rect, list[str]] | None:
    """The frame of a building on the lot (its x along the lot's longest frontage), the
    lot as a rectangle of that frame, and the rectangle's sides that face a street."""
    fronts = _fronts(lot, block)
    if not fronts:
        return None
    # The frame runs along the chord of the longest run of street edges, so a front that
    # follows a curve faces the street as a whole.
    p, q = _longest_run(lot, fronts)
    if not _left_of(p, q, lot):
        # A front that curls round the lot (a half moon) leaves the lot behind its chord:
        # face the longest street edge instead.
        _, p, q = max(fronts, key=lambda f: (f[0], f[1], f[2]))
    heading = heading_of(q[0] - p[0], q[1] - p[1])
    local = [to_frame(p, heading, v) for v in lot]
    rect = inscribed_rect(local, bottoms=range(-FIT_BACK_MM // 4, FIT_BACK_MM + 1, 500))
    if rect is None:
        return None
    m = LOT_MARGIN_MM
    rect = (rect[0] + m, rect[1] + m, rect[2] - m, rect[3] - m)
    if min(rect[2] - rect[0], rect[3] - rect[1]) < MIN_FIT_MM:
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


# ------------------------------------------------------------------- polygonal outlines


def _meet(p0: Point, d0: Point, p1: Point, d1: Point) -> Point | None:
    """Where the lines p0 + t·d0 and p1 + s·d1 meet, rounded, or None if parallel."""
    cross = d0[0] * d1[1] - d0[1] * d1[0]
    if cross == 0:
        return None
    num = (p1[0] - p0[0]) * d1[1] - (p1[1] - p0[1]) * d1[0]
    return (p0[0] + round(Fraction(num * d0[0], cross)),
            p0[1] + round(Fraction(num * d0[1], cross)))  # fmt: skip


def is_simple(poly: Sequence[Point]) -> bool:
    """No two edges that do not share a vertex cross or touch."""
    edges = list(_edges(poly))
    n = len(edges)
    for i in range(n):
        for j in range(i + 1, n):
            if j == i + 1 or (i == 0 and j == n - 1):
                continue
            (a, b), (c, d) = edges[i], edges[j]
            if (
                segments_cross(a, b, c, d)
                or any(segment_point_at_most(c, d, p, 0) for p in (a, b))
                or any(segment_point_at_most(a, b, p, 0) for p in (c, d))
            ):
                return False
    return True


def inset_edges(poly: Sequence[Point], distances: Sequence[int]) -> Polygon | None:
    """The counter-clockwise polygon with edge k moved `distances[k]` mm inwards, its
    corners where neighbouring edges meet; None when that undoes the polygon."""
    n = len(poly)
    lines = []
    for k in range(n):
        a, b = poly[k], poly[(k + 1) % n]
        d = (b[0] - a[0], b[1] - a[1])
        if d == (0, 0):
            return None  # a repeated corner has no edge to move
        lines.append((offset(a, d, distances[k]), d))
    out = []
    for k in range(n):
        (p0, d0), (p1, d1) = lines[k - 1], lines[k]
        met = _meet(p0, d0, p1, d1)
        out.append(met if met is not None else p1)
    result = tuple(out)
    if len(set(result)) != n or area2(result) <= 0 or not is_simple(result):
        return None
    for k in range(n):
        # Every edge keeps its direction: an inset past a short edge turns it round.
        a, b = poly[k], poly[(k + 1) % n]
        c, d = result[k], result[(k + 1) % n]
        if (b[0] - a[0]) * (d[0] - c[0]) + (b[1] - a[1]) * (d[1] - c[1]) <= 0:
            return None
    if not polygon_within(poly, result):
        return None
    return result


def chamfer(poly: Sequence[Point], cut_mm: int, sharp_permille: int) -> Polygon:
    """The polygon with every corner sharper than acos(sharp/1000) cut back `cut_mm` along
    both of its edges, as flatiron buildings blunt their prows."""
    n = len(poly)
    out: list[Point] = []
    for k in range(n):
        prev, here, nxt = poly[k - 1], poly[k], poly[(k + 1) % n]
        u = (prev[0] - here[0], prev[1] - here[1])
        w = (nxt[0] - here[0], nxt[1] - here[1])
        dot = u[0] * w[0] + u[1] * w[1]
        lu, lw = length(here, prev), length(here, nxt)
        sharp = dot > 0 and dot * 1000 > sharp_permille * lu * lw
        if sharp and lu > 3 * cut_mm and lw > 3 * cut_mm and orient(prev, here, nxt) > 0:
            out += [toward(here, prev, cut_mm), toward(here, nxt, cut_mm)]
        else:
            out.append(here)
    return tuple(out)


def keep_left(poly: Sequence[Point], m: Point, u: Point) -> Polygon | None:
    """The part of the polygon on the left of the line through m along u (all of it, or
    None when it lies wholly on the right)."""
    values = [u[0] * (p[1] - m[1]) - u[1] * (p[0] - m[0]) for p in poly]
    if all(v >= 0 for v in values):
        return tuple(poly)
    if all(v <= 0 for v in values):
        return None
    for nudge in range(4):  # step off a vertex the line would touch
        found = cut(poly, (m[0] + nudge * u[1], m[1] - nudge * u[0]), u)
        if found:
            return found[0]
    return None


def front_on_rect(outline: Sequence[Point], frame: dict, rect: Rect) -> Polygon | None:
    """The outline (a lot inset from its sides) cut by the sides and back of a rectangle of
    the frame: a building squared off behind, its street front following the lot."""
    origin, heading = tuple(frame["origin"]), frame["heading"]
    local = tuple(to_frame(origin, heading, p) for p in outline)
    x0, _, x1, y1 = rect
    for m, u in (((x0, 0), (0, -1)), ((x1, 0), (0, 1)), ((0, y1), (-1, 0))):
        local = keep_left(local, m, u)
        if local is None:
            return None
    world = tuple(from_frame(origin, heading, p) for p in local)
    if len(set(world)) != len(world) or area2(world) <= 0 or not is_simple(world):
        return None
    return world
