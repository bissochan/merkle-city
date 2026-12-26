"""Soft hills in the countryside, on a regular grid of integer heights.

The city stays flat: every grid vertex within FLAT_MM of the city's ground
(streets, intersections, blocks), the water, the promenade, the countryside
landmarks or the river and its bank is at height 0. Beyond that, hills from the
terrain seed rise through a smooth ramp RAMP_MM wide, so the river runs in a
valley and the slab's cut shows the relief.

A hill `(x, y, radius, height)` adds `height * (r² - d²)² / r⁴` within its
radius. The ramp uses a chamfer distance (3-4 weights) from the flat vertices,
all in integers. The builder interpolates the grid bilinearly; since FLAT_MM
exceeds a cell's diagonal, the interpolated surface is exactly 0 on flat ground.
"""

from typing import Any

from merkle_city.core.geometry import Rect
from merkle_city.core.river import BANK_MM, River, _segment_point_within
from merkle_city.core.rng import Stream

STEP_MM = 4_000
FLAT_MM = 6_000
"""Greater than a cell's diagonal (5.66 m), so flat zones interpolate to exactly 0."""
RAMP_MM = 16_000
HILLS = (6, 10)
HILL_RADIUS_MM = (26_000, 50_000)
HILL_HEIGHT_MM = (4_000, 10_000)
MAX_HEIGHT_MM = 14_000
HILL_OFFSET_MM = (-14_000, 10_000)
"""Hill centres lie near the slab's edge, from outside (negative) to inside, so the
countryside border gets them and the slab's cut runs through them."""
MOUNTAINS = (10, 14)
MOUNTAIN_RADIUS_MM = (30_000, 60_000)
MOUNTAIN_HEIGHT_MM = (22_000, 42_000)
MOUNTAIN_MAX_MM = 48_000
MOUNTAIN_OFFSET_MM = (-20_000, 6_000)
"""A mountain style's steep peaks round the valley, rising over the same ramp."""
CRAGS = (9, 13)
CRAG_RADIUS_MM = (18_000, 34_000)
CRAG_HEIGHT_MM = (9_000, 19_000)
CRAG_MAX_MM = 38_000
CRAG_OFFSET_MM = (-8_000, 12_000)
"""Round a city on rocky ground (core/elevation.py): narrower, steeper hills."""
PEAK_RADIUS_MM = (52_000, 66_000)
PEAK_HEIGHT_MM = (28_000, 36_000)
"""A rocky city's mountain, on the slab's corner behind the main crest."""


def _flat_rect(heights_flat, origin, n, rect: Rect, margin: int) -> None:
    ox, oy = origin
    nx, ny = n
    x0, y0, x1, y1 = rect
    i0, i1 = max(0, (x0 - margin - ox) // STEP_MM), min(nx - 1, (x1 + margin - ox) // STEP_MM + 1)
    j0, j1 = max(0, (y0 - margin - oy) // STEP_MM), min(ny - 1, (y1 + margin - oy) // STEP_MM + 1)
    m2 = margin * margin
    for j in range(j0, j1 + 1):
        y = oy + j * STEP_MM
        dy = max(y0 - y, 0, y - y1)
        for i in range(i0, i1 + 1):
            x = ox + i * STEP_MM
            dx = max(x0 - x, 0, x - x1)
            if dx * dx + dy * dy <= m2:
                heights_flat[j][i] = True


def _flat_river(flat, origin, n, river: River, margin: int) -> None:
    ox, oy = origin
    nx, ny = n
    radius = river.half + BANK_MM + margin
    for a, b in zip(river.points, river.points[1:], strict=False):
        x0, x1 = min(a[0], b[0]) - radius, max(a[0], b[0]) + radius
        y0, y1 = min(a[1], b[1]) - radius, max(a[1], b[1]) + radius
        for j in range(max(0, (y0 - oy) // STEP_MM), min(ny - 1, (y1 - oy) // STEP_MM + 1) + 1):
            for i in range(max(0, (x0 - ox) // STEP_MM), min(nx - 1, (x1 - ox) // STEP_MM + 1) + 1):
                if not flat[j][i]:
                    p = (ox + i * STEP_MM, oy + j * STEP_MM)
                    # Within (not merely closer than) the radius, like the rectangles.
                    if _segment_point_within(a, b, p, radius + 1):
                        flat[j][i] = True


def flat_grid(site: Rect, rects: list[Rect], river: River | None,
              margin: int) -> list[list[bool]]:  # fmt: skip
    """Grid vertices within `margin` of a rectangle, or of the river and its bank."""
    x0, y0, x1, y1 = site
    nx, ny = (x1 - x0) // STEP_MM + 2, (y1 - y0) // STEP_MM + 2
    flat = [[False] * nx for _ in range(ny)]
    for rect in rects:
        _flat_rect(flat, (x0, y0), (nx, ny), rect, margin)
    if river:
        _flat_river(flat, (x0, y0), (nx, ny), river, margin)
    return flat


def chamfer(flat: list[list[bool]]) -> list[list[int]]:
    """Distance from the nearest flat vertex in thirds of a step (3 across, 4 diagonally)."""
    ny, nx = len(flat), len(flat[0])
    far = 3 * (nx + ny) * 4
    dist = [[0 if flat[j][i] else far for i in range(nx)] for j in range(ny)]
    for j in range(ny):
        for i in range(nx):
            d = dist[j][i]
            if i > 0:
                d = min(d, dist[j][i - 1] + 3)
            if j > 0:
                d = min(d, dist[j - 1][i] + 3)
                if i > 0:
                    d = min(d, dist[j - 1][i - 1] + 4)
                if i < nx - 1:
                    d = min(d, dist[j - 1][i + 1] + 4)
            dist[j][i] = d
    for j in range(ny - 1, -1, -1):
        for i in range(nx - 1, -1, -1):
            d = dist[j][i]
            if i < nx - 1:
                d = min(d, dist[j][i + 1] + 3)
            if j < ny - 1:
                d = min(d, dist[j + 1][i] + 3)
                if i < nx - 1:
                    d = min(d, dist[j + 1][i + 1] + 4)
                if i > 0:
                    d = min(d, dist[j + 1][i - 1] + 4)
            dist[j][i] = d
    return dist


def plan_relief(site: Rect, flat_rects: list[Rect], river: River | None,
                terrain_seed: bytes, mountains: bool = False,
                rocky: tuple[int, int] | None = None) -> dict[str, Any]:  # fmt: skip
    """Hills, crags or mountains, and the height grid over the slab (a vertex every STEP_MM from
    its corner). `rocky` gives the signs of the corner a rocky city's mountain stands on."""
    stream = Stream(terrain_seed, "relief")
    count, radius_mm, height_mm, offset_mm, top = (
        (MOUNTAINS, MOUNTAIN_RADIUS_MM, MOUNTAIN_HEIGHT_MM, MOUNTAIN_OFFSET_MM, MOUNTAIN_MAX_MM)
        if mountains
        else (CRAGS, CRAG_RADIUS_MM, CRAG_HEIGHT_MM, CRAG_OFFSET_MM, CRAG_MAX_MM)
        if rocky
        else (HILLS, HILL_RADIUS_MM, HILL_HEIGHT_MM, HILL_OFFSET_MM, MAX_HEIGHT_MM)
    )
    x0, y0, x1, y1 = site
    nx, ny = (x1 - x0) // STEP_MM + 2, (y1 - y0) // STEP_MM + 2
    side = x1 - x0
    hills = []
    for k in range(stream.fork("count").between(*count)):
        s = stream.fork(f"hill{k}")
        edge, along = divmod(s.below(4 * side), side)
        inward = s.between(*offset_mm)
        x, y = (
            (x0 + along, y0 + inward),
            (x1 - inward, y0 + along),
            (x1 - along, y1 - inward),
            (x0 + inward, y1 - along),
        )[edge]
        hills.append([x, y, s.between(*radius_mm), s.between(*height_mm)])

    if rocky:
        s = stream.fork("peak")
        inward = s.between(4_000, 14_000)
        hills.append([x1 - inward if rocky[0] > 0 else x0 + inward,
                      y1 - inward if rocky[1] > 0 else y0 + inward,
                      s.between(*PEAK_RADIUS_MM), s.between(*PEAK_HEIGHT_MM)])  # fmt: skip

    flat = flat_grid(site, flat_rects, river, FLAT_MM)
    dist = chamfer(flat)

    heights = []
    for j in range(ny):
        y = y0 + j * STEP_MM
        row = []
        for i in range(nx):
            if flat[j][i]:
                row.append(0)
                continue
            x = x0 + i * STEP_MM
            total = 0
            for hx, hy, radius, height in hills:
                d2 = (x - hx) ** 2 + (y - hy) ** 2
                r2 = radius * radius
                if d2 < r2:
                    total += height * (r2 - d2) ** 2 // (r2 * r2)
            t = min(1000, dist[j][i] * STEP_MM * 1000 // (3 * RAMP_MM))
            smooth = t * t * (3000 - 2 * t) // 1_000_000
            row.append(min(top, total) * smooth // 1000)
        heights.append(row)
    return {"step": STEP_MM, "origin": [x0, y0], "hills": hills, "heights": heights}


def height_at(relief: dict[str, Any], x: int, y: int) -> int:
    """Bilinear height (mm, rounded down) at a point of the slab."""
    step = relief["step"]
    ox, oy = relief["origin"]
    heights = relief["heights"]
    i = min(max((x - ox) // step, 0), len(heights[0]) - 2)
    j = min(max((y - oy) // step, 0), len(heights) - 2)
    fx = min(max(x - ox - i * step, 0), step)
    fy = min(max(y - oy - j * step, 0), step)
    h00, h10 = heights[j][i], heights[j][i + 1]
    h01, h11 = heights[j + 1][i], heights[j + 1][i + 1]
    low = h00 * (step - fx) + h10 * fx
    high = h01 * (step - fx) + h11 * fx
    return (low * (step - fy) + high * fy) // (step * step)
