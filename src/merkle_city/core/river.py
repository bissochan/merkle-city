"""A natural river with up to five bends, in integer millimetres.

The course comes from the terrain seed in absolute coordinates, so appending
data never moves it. Control points run along the flow axis across a fixed
span; each bend changes the cross offset. The course is smoothed with integer
Chaikin subdivision, so the plan and the builder share the exact same polyline.
All distance tests are exact integer arithmetic.
"""

from dataclasses import dataclass

from merkle_city.core.clearance import turn
from merkle_city.core.geometry import Rect
from merkle_city.core.poly import (
    contains_point,
    point_along,
    polyline_length,
    rect_polygon,
)
from merkle_city.core.rng import Stream

SPAN_MM = 150_000
"""The course runs from -SPAN to +SPAN along its flow axis, just past the largest site's
edge, so its bends fall inside the visible slab."""
WIDTH_MM = (10_000, 16_000)
BENDS = (0, 5)
FIRST_OFFSET_MM = (-40_000, 40_000)
MEANDER_MM = (25_000, 45_000)
"""How far each bend swings the river off its axis."""
MAX_OFFSET_MM = 70_000
SMOOTHING = 3
BANK_MM = 3_000
"""Grass bank on either side of the water that nothing may be built on."""


@dataclass(frozen=True)
class River:
    flow: str
    """`x` or `y`: the axis the river runs along."""
    width: int
    bends: int
    points: tuple[tuple[int, int], ...]
    """Smoothed centre line."""
    closed: bool = False
    """A lake: the water ends round its first and last points instead of running on out
    of the slab."""

    @property
    def half(self) -> int:
        return self.width // 2


def _chaikin(points: list[tuple[int, int]]) -> list[tuple[int, int]]:
    out = [points[0]]
    for (x0, y0), (x1, y1) in zip(points, points[1:], strict=False):
        out.append(((3 * x0 + x1) // 4, (3 * y0 + y1) // 4))
        out.append(((x0 + 3 * x1) // 4, (y0 + 3 * y1) // 4))
    out.append(points[-1])
    return out


def plan_river(terrain_seed: bytes) -> River:
    stream = Stream(terrain_seed, "river")
    flow = stream.fork("flow").choice(("x", "y"))
    width = stream.fork("width").between(*WIDTH_MM)
    bends = stream.fork("bends").between(*BENDS)
    shape = stream.fork("shape")
    axis = shape.between(*FIRST_OFFSET_MM)
    direction = 1 if shape.chance(1, 2) else -1
    # Each bend is a meander swinging to alternate sides of the river's axis.
    offsets = [axis]
    for _ in range(bends):
        swing = shape.between(*MEANDER_MM)
        offsets.append(max(-MAX_OFFSET_MM, min(MAX_OFFSET_MM, axis + direction * swing)))
        direction = -direction
    offsets.append(axis)
    count = len(offsets)
    along = [-SPAN_MM + 2 * SPAN_MM * k // (count - 1) for k in range(count)]
    points = [(a, o) if flow == "x" else (o, a) for a, o in zip(along, offsets, strict=True)]
    for _ in range(SMOOTHING):
        points = _chaikin(points)
    return River(flow, width, bends, tuple(points))


LAKE_DISTANCE_MM = (115_000, 150_000)
"""How far a lake's middle lies from the city's centre: on its edge or just beyond."""
LAKE_WIDTH_MM = (36_000, 56_000)
LAKE_POINTS = (2, 4)
LAKE_SPACING_MM = (14_000, 22_000)
LAKE_JITTER_MM = 6_000


def plan_lake(terrain_seed: bytes) -> River:
    """A lake: a short wide line of 2–4 points, its water within half its width of it,
    so its shore is a soft rounded outline (round, bean-shaped or long)."""
    stream = Stream(terrain_seed, "lake")
    angle = stream.fork("angle").below(360)
    cx, cy = turn(0, 0, angle, stream.fork("distance").between(*LAKE_DISTANCE_MM), 0)
    axis = stream.fork("axis").below(180)
    count = stream.fork("count").between(*LAKE_POINTS)
    spacing = stream.fork("spacing").between(*LAKE_SPACING_MM)
    shape = stream.fork("shape")
    points = []
    for k in range(count):
        along = k * spacing - (count - 1) * spacing // 2
        points.append(turn(cx, cy, axis, along, shape.between(-LAKE_JITTER_MM, LAKE_JITTER_MM)))
    width = stream.fork("width").between(*LAKE_WIDTH_MM)
    flow = "x" if axis < 45 or axis >= 135 else "y"
    return River(flow, width, 0, tuple(points), closed=True)


def _segment_point_within(a, b, p, radius: int) -> bool:
    """Exactly: is point p closer than `radius` to segment a-b?"""
    ax, ay = a
    bx, by = b
    px, py = p
    dx, dy = bx - ax, by - ay
    length2 = dx * dx + dy * dy
    dot = (px - ax) * dx + (py - ay) * dy
    r2 = radius * radius
    if length2 == 0 or dot <= 0:
        return (px - ax) ** 2 + (py - ay) ** 2 < r2
    if dot >= length2:
        return (px - bx) ** 2 + (py - by) ** 2 < r2
    cross = (px - ax) * dy - (py - ay) * dx
    return cross * cross < r2 * length2


def _segments_cross(a, b, c, d) -> bool:
    def orient(p, q, r):
        value = (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
        return (value > 0) - (value < 0)

    return orient(a, b, c) * orient(a, b, d) < 0 and orient(c, d, a) * orient(c, d, b) < 0


def point_near(river: River, point: tuple[int, int], margin: int = 0) -> bool:
    radius = river.half + margin
    return any(
        _segment_point_within(a, b, point, radius)
        for a, b in zip(river.points, river.points[1:], strict=False)
    )


def rect_near(river: River, rect: Rect, margin: int = 0) -> bool:
    """Exactly: does the water (plus `margin`) touch the rectangle?"""
    return polygon_near(river, rect_polygon(rect), margin)


def polygon_near(river: River, polygon, margin: int = 0) -> bool:
    """Exactly: does the water (plus `margin`) touch the polygon?"""
    radius = river.half + margin
    corners = tuple(polygon)
    edges = list(zip(corners, corners[1:] + corners[:1], strict=True))
    for a, b in zip(river.points, river.points[1:], strict=False):
        if contains_point(corners, a):
            return True
        if any(_segments_cross(a, b, c, d) for c, d in edges):
            return True
        if any(_segment_point_within(a, b, c, radius) for c in corners):
            return True
        if any(_segment_point_within(c, d, p, radius) for c, d in edges for p in (a, b)):
            return True
    return False


def crossings(river: River, rect: Rect, axis: str, margin: int, step: int = 500) -> list[list[int]]:
    """Intervals `[start, end]` (mm, absolute along `axis`) where the corridor `rect`'s centre
    line runs within the water plus `margin`: the spans a bridge must cover."""
    if not rect_near(river, rect, margin):
        return []
    if axis == "y":
        centre = (rect[0] + rect[2]) // 2
        positions, place = range(rect[1], rect[3] + 1, step), lambda u: (centre, u)
    else:
        centre = (rect[1] + rect[3]) // 2
        positions, place = range(rect[0], rect[2] + 1, step), lambda u: (u, centre)
    return _runs(river, positions, place, margin, step)


def crossings_along(river: River, points, outline, margin: int,
                    step: int = 500) -> list[list[int]]:  # fmt: skip
    """Intervals `[start, end]` (mm along the centre line `points`, from its start) where
    it runs within the water plus `margin`; `outline` is the corridor around it."""
    if not polygon_near(river, outline, margin):
        return []
    positions = range(0, polyline_length(points) + 1, step)
    return _runs(river, positions, lambda s: point_along(points, s)[0], margin, step)


def _runs(river: River, positions, place, margin: int, step: int) -> list[list[int]]:
    runs: list[list[int]] = []
    for u in positions:
        if point_near(river, place(u), margin):
            if runs and runs[-1][1] == u - step:
                runs[-1][1] = u
            else:
                runs.append([u, u])
    return runs
