"""Axis-aligned rectangles `(x0, y0, x1, y1)` in integer millimetres, x0 < x1 and y0 < y1."""

Rect = tuple[int, int, int, int]


def width(rect: Rect) -> int:
    return rect[2] - rect[0]


def height(rect: Rect) -> int:
    return rect[3] - rect[1]


def area(rect: Rect) -> int:
    return width(rect) * height(rect)


def intersection(a: Rect, b: Rect) -> Rect | None:
    """Overlap with positive area, or None."""
    x0, y0 = max(a[0], b[0]), max(a[1], b[1])
    x1, y1 = min(a[2], b[2]), min(a[3], b[3])
    return (x0, y0, x1, y1) if x0 < x1 and y0 < y1 else None


def overlaps(a: Rect, b: Rect) -> bool:
    return intersection(a, b) is not None


def contains(outer: Rect, inner: Rect) -> bool:
    return (
        outer[0] <= inner[0]
        and outer[1] <= inner[1]
        and inner[2] <= outer[2]
        and inner[3] <= outer[3]
    )


def touches(a: Rect, b: Rect) -> bool:
    """Overlapping, or sharing an edge segment of positive length (corners do not count)."""
    dx = min(a[2], b[2]) - max(a[0], b[0])
    dy = min(a[3], b[3]) - max(a[1], b[1])
    return dx >= 0 and dy >= 0 and (dx > 0 or dy > 0)


def subtract(rect: Rect, cutter: Rect) -> list[Rect]:
    """`rect` minus `cutter` as at most four disjoint rectangles: bottom, top, left, right."""
    cut = intersection(rect, cutter)
    if cut is None:
        return [rect]
    x0, y0, x1, y1 = rect
    cx0, cy0, cx1, cy1 = cut
    pieces = [
        (x0, y0, x1, cy0),
        (x0, cy1, x1, y1),
        (x0, cy0, cx0, cy1),
        (cx1, cy0, x1, cy1),
    ]
    return [p for p in pieces if p[0] < p[2] and p[1] < p[3]]


def subtract_all(rect: Rect, cutters: list[Rect]) -> list[Rect]:
    pieces = [rect]
    for cutter in cutters:
        pieces = [piece for current in pieces for piece in subtract(current, cutter)]
    return pieces
