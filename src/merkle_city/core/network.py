"""The street network as a graph: intersections are nodes, street corridors are edges.

A layout (`core/layouts.py`) draws the potential network of every cell a city may
have, from the terrain seed only: node centres, edges as centre lines from one node
centre to another, and the faces (cells) they enclose. `build_network` turns it into
ground pieces that tile exactly, sharing every vertex they have in common:

- each corridor is 16 m wide around its centre line; where two corridors meet at a
  node, the left edge of one and the right edge of the next (counter-clockwise) meet
  at a corner;
- a corridor ends at a cut across its centre line, as far from the node as its
  farther corner, and the intersection's polygon runs through the cuts and corners;
- a face (a block) runs along the corridors around it and through their corners.

Everything is computed on the whole potential network, so a block, a street or an
intersection never changes shape when data is appended; a city keeps the corridors
beside its blocks and the intersections they reach (`city_network`).
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from fractions import Fraction
from functools import cmp_to_key
from math import isqrt

from merkle_city.core.layout import STREET_MM
from merkle_city.core.poly import (
    Point,
    Polygon,
    area2,
    offset,
    offset_polyline,
    point_along,
    polyline_length,
    project,
    toward,
)

HALF_STREET_MM = STREET_MM // 2
SIDEWALK_MM = 3_500
"""Walkway squares at the corners of an intersection."""
MITRE_MM = 12_000
"""The back of a wide corner reaches at most this far from the node's middle (a square
corner of the grid reaches 11.3 m)."""
ROUNDABOUT_CUT_MM = 14_000
"""Corridors stop at least this far from the middle of a roundabout."""
Cell = tuple[int, int]


@dataclass(frozen=True)
class EdgeSpec:
    """A potential corridor: its centre line runs from node `a`'s centre to `b`'s."""

    id: str
    a: str
    b: str
    points: tuple[Point, ...]
    line: str
    """Corridors on the same line share a boulevard draw."""
    key: str
    """Seeds the corridor's kind."""
    species: str
    """Seeds the species of its trees."""
    grid: tuple[str, int, int] | None = None
    """`(kind, i, j)` of a grid corridor (the canal follows grid lines)."""


@dataclass(frozen=True)
class Layout:
    name: str
    nodes: dict[str, Point]
    node_grid: dict[str, tuple[int, int]]
    """Grid indices of nodes that sit on grid lines (the canal's bridges)."""
    edges: list[EdgeSpec]
    faces: dict[Cell, list[list[str]]]
    """The node cycles (counter-clockwise) that make up each cell's block."""


@dataclass(frozen=True)
class Edge:
    id: str
    start: str
    end: str
    points: tuple[Point, ...]
    """Centre line, from the cut at the start intersection to the cut at the end one."""
    polygon: Polygon
    cells: tuple[Cell | None, Cell | None]
    """The cells on its left and right (None outside the potential city)."""
    line: str
    key: str
    species: str
    grid: tuple[str, int, int] | None


@dataclass(frozen=True)
class Node:
    id: str
    point: Point
    polygon: Polygon
    sidewalks: tuple[Polygon, ...]
    """Walkway squares at the ends of the corridors' edges."""
    edges: tuple[str, ...]
    grid: tuple[int, int] | None = None
    roundabout: bool = False


@dataclass
class Network:
    edges: list[Edge]
    nodes: list[Node]
    faces: dict[Cell, list[Polygon]] = field(default_factory=dict)


# ----------------------------------------------------------------------- construction


def _arc_lengths(points: Sequence[Point]) -> list[int]:
    out = [0]
    for a, b in zip(points, points[1:], strict=False):
        out.append(out[-1] + polyline_length((a, b)))
    return out


class _Arm:
    """An edge seen from one of its nodes, oriented away from it: its centre line and its
    left and right offset lines. A point on an offset line has a `key`, its position
    along that line: the segment index plus the fraction of the segment, exactly."""

    def __init__(self, spec: EdgeSpec, at_start: bool, lefts, rights) -> None:
        self.spec, self.at_start = spec, at_start
        if at_start:
            self.points = list(spec.points)
            self.left, self.right = lefts, rights
        else:
            self.points = list(spec.points)[::-1]
            # Seen from the end, the edge's left side is on the arm's right.
            self.left, self.right = rights[::-1], lefts[::-1]
        self.n = len(self.points)
        self.length = polyline_length(self.points)
        self.direction = (self.points[1][0] - self.points[0][0],
                          self.points[1][1] - self.points[0][1])  # fmt: skip

    def line(self, side: str) -> list[Point]:
        return self.left if side == "L" else self.right

    def inner(self, side: str, low: Fraction, high: Fraction) -> list[Point]:
        """The vertices of a side strictly between two keys, ordered away from the node
        (never the ends, which are the offsets of the node centres)."""
        line = self.line(side)
        return [line[j] for j in range(1, self.n - 1) if low < j < high]

    def locate(self, side: str, p: Point) -> Fraction:
        """The key of the point of a side nearest to p."""
        line = self.line(side)
        best = None
        for i in range(self.n - 1):
            a, b = line[i], line[i + 1]
            dx, dy = b[0] - a[0], b[1] - a[1]
            length2 = dx * dx + dy * dy
            if length2 == 0:
                continue
            dot = max(0, min(length2, (p[0] - a[0]) * dx + (p[1] - a[1]) * dy))
            ex, ey = (p[0] - a[0]) * length2 - dx * dot, (p[1] - a[1]) * length2 - dy * dot
            gap = Fraction(ex * ex + ey * ey, length2 * length2)
            if best is None or gap < best[0]:
                best = (gap, i + Fraction(dot, length2))
        return best[1]

    def flip(self, key: Fraction) -> Fraction:
        """A key of the same physical line, seen from the other node."""
        return (self.n - 1) - key


@dataclass(frozen=True)
class _Corner:
    """Where an arm's left edge meets the next arm's right edge: one point, or two when
    the edges run on together (a straight road through the node)."""

    points: list[Point]
    left_key: Fraction
    """Position on the first arm's left line."""
    right_key: Fraction
    """Position on the next arm's right line."""


@dataclass(frozen=True)
class _Cut:
    """A corridor's end at a node: its right and left points and their keys."""

    right: Point
    right_key: Fraction
    left: Point
    left_key: Fraction
    distance: int


def _half(d: Point) -> int:
    return 0 if d[1] > 0 or (d[1] == 0 and d[0] > 0) else 1


def _compare(a: Point, b: Point) -> int:
    """Orders directions counter-clockwise from +x, exactly."""
    ha, hb = _half(a), _half(b)
    if ha != hb:
        return ha - hb
    cross = a[0] * b[1] - a[1] * b[0]
    return -1 if cross > 0 else (1 if cross < 0 else 0)


_ccw_key = cmp_to_key(_compare)


def _round_div(n: int, d: int) -> int:
    if d < 0:
        n, d = -n, -d
    q, rem = divmod(abs(n), d)
    if 2 * rem >= d:
        q += 1
    return q if n >= 0 else -q


def _segment_meet(a, b, c, d) -> tuple[Fraction, Fraction, Point] | None:
    """Where segments a-b and c-d cross (touching counts): the fractions along each, and
    the point, or None."""
    r = (b[0] - a[0], b[1] - a[1])
    q = (d[0] - c[0], d[1] - c[1])
    den = r[0] * q[1] - r[1] * q[0]
    if den == 0:
        return None
    t = (c[0] - a[0]) * q[1] - (c[1] - a[1]) * q[0]
    u = (c[0] - a[0]) * r[1] - (c[1] - a[1]) * r[0]
    if den < 0:
        den, t, u = -den, -t, -u
    if not (0 <= t <= den and 0 <= u <= den):
        return None
    point = (a[0] + _round_div(r[0] * t, den), a[1] + _round_div(r[1] * t, den))
    return Fraction(t, den), Fraction(u, den), point


def _line_meet(a, b, c, d) -> Point | None:
    """Where the lines through a-b and c-d meet, or None when they are parallel."""
    r = (b[0] - a[0], b[1] - a[1])
    q = (d[0] - c[0], d[1] - c[1])
    den = r[0] * q[1] - r[1] * q[0]
    if den == 0:
        return None
    t = (c[0] - a[0]) * q[1] - (c[1] - a[1]) * q[0]
    return (a[0] + _round_div(r[0] * t, den), a[1] + _round_div(r[1] * t, den))


def _corner(first: _Arm, second: _Arm) -> _Corner:
    """The first crossing of `first`'s left line and `second`'s right line; else where the
    lines of their first segments meet (behind the node, for a wide angle); else, when
    those run on together, the node's own offsets."""
    left, right = first.left, second.right
    for i in range(len(left) - 1):
        found = None
        for j in range(len(right) - 1):
            met = _segment_meet(left[i], left[i + 1], right[j], right[j + 1])
            if met and (found is None or met[0] < found[0]):
                found = (met[0], j + met[1], met[2])
        if found:
            return _Corner([found[2]], i + found[0], found[1])
    zero = Fraction(0)
    met = _line_meet(left[0], left[1], right[0], right[1])
    centre = first.points[0]
    # Round the back of a wide corner the edges meet behind the node; when they would meet
    # far out (streets not square to each other), bevel it instead of drawing a spike.
    if met is not None and (met[0] - centre[0]) ** 2 + (met[1] - centre[1]) ** 2 <= MITRE_MM**2:
        return _Corner([met], zero, zero)
    points = [left[0]] if right[0] == left[0] else [left[0], right[0]]
    return _Corner(points, zero, zero)


def _dedupe(points: list[Point]) -> list[Point]:
    out = []
    for p in points:
        if not out or out[-1] != p:
            out.append(p)
    while len(out) > 1 and out[0] == out[-1]:
        out.pop()
    return out


def build_network(layout: Layout, roundabouts=frozenset()) -> Network:
    """Corridors, intersections and blocks of the whole potential network. At the nodes
    in `roundabouts`, corridors stop at least ROUNDABOUT_CUT_MM from the middle and the
    corners between them are cut off straight, from one corridor's end to the next."""
    specs = {e.id: e for e in layout.edges}
    arms: dict[str, list[_Arm]] = {n: [] for n in layout.nodes}
    for e in layout.edges:
        lefts = offset_polyline(e.points, HALF_STREET_MM)
        rights = offset_polyline(e.points, -HALF_STREET_MM)
        arms[e.a].append(_Arm(e, True, lefts, rights))
        arms[e.b].append(_Arm(e, False, lefts, rights))

    # Corners, then where each corridor ends, node by node.
    corners: dict[tuple[str, str], _Corner] = {}
    """(node, edge) -> the corner on that arm's left."""
    cuts: dict[tuple[str, str], _Cut] = {}
    order: dict[str, list[_Arm]] = {}
    for node, around in arms.items():
        around.sort(key=lambda arm: _ccw_key(arm.direction))  # noqa: B023
        order[node] = around
        n = len(around)
        for k, arm in enumerate(around):
            corners[(node, arm.spec.id)] = _corner(arm, around[(k + 1) % n])
        for k, arm in enumerate(around):
            left = corners[(node, arm.spec.id)]
            right = corners[(node, around[k - 1].spec.id)]
            pl = max(project(arm.points, p) for p in left.points)
            pr = max(project(arm.points, p) for p in right.points)
            t = max(pl, pr, 1, ROUNDABOUT_CUT_MM if node in roundabouts else 0)
            centre, direction = point_along(arm.points, t)
            if pr == t:
                rp, rk = right.points[-1], right.right_key
            else:
                rp = offset(centre, direction, -HALF_STREET_MM)
                rk = arm.locate("R", rp)
            if pl == t:
                lp, lk = left.points[0], left.left_key
            else:
                lp = offset(centre, direction, HALF_STREET_MM)
                lk = arm.locate("L", lp)
            cuts[(node, arm.spec.id)] = _Cut(rp, rk, lp, lk, t)

    def arm_of(node: str, edge: str) -> _Arm:
        return next(a for a in order[node] if a.spec.id == edge)

    def cut_off(node: str, edge: str) -> bool:
        """The corner on `edge`'s left at a roundabout lies behind both corridors' ends,
        so the intersection runs straight from one end to the next instead."""
        if node not in roundabouts:
            return False
        around = order[node]
        k = next(j for j, a in enumerate(around) if a.spec.id == edge)
        nxt = around[(k + 1) % len(around)]
        corner = corners[(node, edge)]
        here, there = cuts[(node, edge)], cuts[(node, nxt.spec.id)]
        if here.left in corner.points or there.right in corner.points:
            return False
        # Only a corner narrower than 135 degrees: across a wider one (between two arcs of
        # a ring road) a straight cut would reach into the block.
        u, v = around[k].direction, nxt.direction
        cross, dot = u[0] * v[1] - u[1] * v[0], u[0] * v[0] + u[1] * v[1]
        size = isqrt(u[0] ** 2 + u[1] ** 2) * isqrt(v[0] ** 2 + v[1] ** 2)
        return cross > 0 and dot * 1000 > -707 * size

    # Corridors.
    edges = []
    cells_of = _edge_cells(layout)
    for e in layout.edges:
        a_arm, b_arm = arm_of(e.a, e.id), arm_of(e.b, e.id)
        ca, cb = cuts[(e.a, e.id)], cuts[(e.b, e.id)]
        total = a_arm.length
        s = _arc_lengths(e.points)
        centre = [point_along(e.points, ca.distance)[0]]
        centre += [e.points[k] for k in range(1, len(s) - 1)
                   if ca.distance < s[k] < total - cb.distance]  # fmt: skip
        centre.append(point_along(e.points, total - cb.distance)[0])
        right = [ca.right, *a_arm.inner("R", ca.right_key, b_arm.flip(cb.left_key)), cb.left]
        left = [ca.left, *a_arm.inner("L", ca.left_key, b_arm.flip(cb.right_key)), cb.right]
        outline = tuple(_dedupe(right + left[::-1]))
        edges.append(Edge(e.id, e.a, e.b, tuple(centre), outline, cells_of[e.id], e.line,
                          e.key, e.species, e.grid))  # fmt: skip

    # Intersections.
    nodes = []
    for node, around in order.items():
        ring: list[Point] = []
        n = len(around)
        for k, arm in enumerate(around):
            nxt = around[(k + 1) % n]
            corner = corners[(node, arm.spec.id)]
            here, there = cuts[(node, arm.spec.id)], cuts[(node, nxt.spec.id)]
            ring += [here.right, here.left]
            if not cut_off(node, arm.spec.id):
                ring += arm.inner("L", corner.left_key, here.left_key)[::-1]
                ring += corner.points
                ring += nxt.inner("R", corner.right_key, there.right_key)
        polygon = tuple(_dedupe(ring))
        if node in roundabouts:
            walks = _ring_walks(around, cuts, node, layout.nodes[node])
        else:
            walks = _sidewalks(around, cuts, node)
        nodes.append(Node(node, layout.nodes[node], polygon, walks,
                          tuple(a.spec.id for a in around), layout.node_grid.get(node),
                          node in roundabouts))  # fmt: skip

    # Blocks.
    faces: dict[Cell, list[Polygon]] = {}
    for cell, cycles in layout.faces.items():
        for cycle in cycles:
            ring = []
            m = len(cycle)
            for i in range(m):
                here, there, before = cycle[i], cycle[(i + 1) % m], cycle[i - 1]
                leave = _edge_between(specs, here, there)
                arrive = _edge_between(specs, here, before)
                around = order[here]
                k = next(j for j, a in enumerate(around) if a.spec.id == leave)
                if around[(k + 1) % len(around)].spec.id != arrive:
                    raise ValueError(f"face {cycle} is not a face at node {here}")
                corner = corners[(here, leave)]
                arm = around[k]
                near, far = cuts[(here, leave)], cuts[(there, leave)]
                far_arm = arm_of(there, leave)
                far_corner = corners[(there, _previous(order[there], leave))]
                if not cut_off(here, leave):
                    ring += corner.points
                    ring += arm.inner("L", corner.left_key, near.left_key)
                ring.append(near.left)
                ring += arm.inner("L", near.left_key, far_arm.flip(far.right_key))
                ring.append(far.right)
                if not cut_off(there, _previous(order[there], leave)):
                    ring += far_arm.inner("R", far_corner.right_key, far.right_key)[::-1]
            polygon = tuple(_dedupe(ring))
            if area2(polygon) <= 0:
                raise ValueError(f"face {cycle} of cell {cell} is not counter-clockwise")
            faces.setdefault(cell, []).append(polygon)
    return Network(edges, nodes, faces)


def _previous(around: list[_Arm], edge: str) -> str:
    """The arm before `edge` counter-clockwise, whose left corner is `edge`'s right one."""
    k = next(j for j, a in enumerate(around) if a.spec.id == edge)
    return around[k - 1].spec.id


def _edge_between(specs: dict[str, EdgeSpec], a: str, b: str) -> str:
    for e in specs.values():
        if {e.a, e.b} == {a, b}:
            return e.id
    raise ValueError(f"no edge between {a} and {b}")


def _edge_cells(layout: Layout) -> dict[str, tuple[Cell | None, Cell | None]]:
    """For every edge, the cells whose blocks lie on its left and on its right."""
    specs = {e.id: e for e in layout.edges}
    found: dict[str, list[Cell | None]] = {e.id: [None, None] for e in layout.edges}
    for cell, cycles in layout.faces.items():
        for cycle in cycles:
            for i, here in enumerate(cycle):
                there = cycle[(i + 1) % len(cycle)]
                e = specs[_edge_between(specs, here, there)]
                # A counter-clockwise face lies on the left of its boundary.
                found[e.id][0 if e.a == here else 1] = cell
    return {k: (v[0], v[1]) for k, v in found.items()}


def _sidewalks(around: list[_Arm], cuts: dict, node: str) -> tuple[Polygon, ...]:
    """A walkway square at each end of a corridor's edges: along that edge into the node,
    and along the next corridor's edge (or across its own end when none follows)."""
    w = SIDEWALK_MM
    done: dict[Point, Polygon] = {}
    n = len(around)
    for k, arm in enumerate(around):
        cut = cuts[(node, arm.spec.id)]
        back = (-arm.direction[0], -arm.direction[1])
        for point, other, mate in ((cut.right, around[k - 1], cut.left),
                                   (cut.left, around[(k + 1) % n], cut.right)):  # fmt: skip
            if point in done:
                continue
            theirs = cuts[(node, other.spec.id)]
            if other is not arm and point in (theirs.right, theirs.left):
                across = (-other.direction[0], -other.direction[1])
            else:
                across = (mate[0] - point[0], mate[1] - point[1])
            a = _step(point, back, w)
            c = _step(point, across, w)
            opposite = (a[0] + c[0] - point[0], a[1] + c[1] - point[1])
            # The corridor's end point first and the opposite corner third, either way round.
            square = (point, a, opposite, c)
            if area2(square) < 0:
                square = (point, c, opposite, a)
            if area2(square) > 0:
                done[point] = square
    return tuple(done.values())


def _ring_walks(around: list[_Arm], cuts: dict, node: str, centre: Point) -> tuple:
    """Around a roundabout: a walkway along each cut-off corner, from one corridor's end to
    the next, SIDEWALK_MM deep towards the middle."""
    walks = []
    n = len(around)
    for k, arm in enumerate(around):
        a = cuts[(node, arm.spec.id)].left
        b = cuts[(node, around[(k + 1) % n].spec.id)].right
        if a == b:
            continue
        d = (b[0] - a[0], b[1] - a[1])
        inward = (-d[1], d[0])
        if inward[0] * (centre[0] - a[0]) + inward[1] * (centre[1] - a[1]) < 0:
            inward = (d[1], -d[0])
        strip = (a, b, _step(b, inward, SIDEWALK_MM), _step(a, inward, SIDEWALK_MM))
        if area2(strip) < 0:
            strip = strip[::-1]
        if area2(strip) > 0:
            walks.append(strip)
    return tuple(walks)


def _step(p: Point, direction: Point, distance: int) -> Point:
    return toward(p, (p[0] + direction[0], p[1] + direction[1]), distance)


def city_network(network: Network, cells: Iterable[Cell]) -> Network:
    """The corridors beside the occupied cells, the intersections they reach and the
    occupied cells' blocks."""
    occupied = set(cells)
    edges = [e for e in network.edges if occupied & {c for c in e.cells if c is not None}]
    reached = {n for e in edges for n in (e.start, e.end)}
    nodes = [n for n in network.nodes if n.id in reached]
    faces = {c: p for c, p in network.faces.items() if c in occupied}
    return Network(edges, nodes, faces)
