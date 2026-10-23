"""Bridges: wet parts of roads crossing a river, merged, kept only when both banks hold a road.

Every bridge runs perpendicular to the river's flow; its axis comes from the
flow, never from the shape of a wet piece (a short piece can be wider than long).
"""

from collections.abc import Sequence
from typing import Any

from merkle_city.core.geometry import Rect, height, width
from merkle_city.core.rng import Stream

STYLES = ("beam", "arch", "suspension")
STYLE_WEIGHT = {"beam": 40, "arch": 35, "suspension": 25}
ARCH_MAX_SPAN_MM = 60_000
SUSPENSION_MIN_SPAN_MM = 45_000


def merge(candidates: Sequence[tuple[str, Rect]], axis: str) -> list[tuple[str, Rect]]:
    """Join wet pieces with the same cross-section that meet end to end along `axis`
    (consecutive avenue segments split by a grid line), keeping the smallest road id."""
    along_y = axis == "y"

    def key(item: tuple[str, Rect]) -> tuple:
        rect = item[1]
        cross = (rect[0], rect[2]) if along_y else (rect[1], rect[3])
        start = rect[1] if along_y else rect[0]
        return (cross, start, item[0])

    merged: list[tuple[str, Rect]] = []
    for road_id, rect in sorted(candidates, key=key):
        if merged:
            last_id, last = merged[-1]
            if along_y and (last[0], last[2], last[3]) == (rect[0], rect[2], rect[1]):
                merged[-1] = (min(last_id, road_id), (last[0], last[1], last[2], rect[3]))
                continue
            if not along_y and (last[1], last[3], last[2]) == (rect[1], rect[3], rect[0]):
                merged[-1] = (min(last_id, road_id), (last[0], last[1], rect[2], last[3]))
                continue
        merged.append((road_id, rect))
    return merged


def _end_supported(bridge: Rect, axis: str, at_start: bool, roads: Sequence[Rect]) -> bool:
    if axis == "y":
        y = bridge[1] if at_start else bridge[3]
        return any(
            r[1] <= y <= r[3] and min(bridge[2], r[2]) - max(bridge[0], r[0]) > 0 for r in roads
        )
    x = bridge[0] if at_start else bridge[2]
    return any(r[0] <= x <= r[2] and min(bridge[3], r[3]) - max(bridge[1], r[1]) > 0 for r in roads)


def plan_bridges(
    candidates: Sequence[tuple[str, Rect]],
    land_roads: Sequence[Rect],
    flow: str,
    terrain_seed: bytes,
) -> list[dict[str, Any]]:
    if not candidates:
        return []
    axis = "y" if flow == "x" else "x"
    stream = Stream(terrain_seed, "bridges")
    bridges = []
    for road_id, rect in merge(candidates, axis):
        ends = (_end_supported(rect, axis, start, land_roads) for start in (True, False))
        if not all(ends):
            continue
        span = height(rect) if axis == "y" else width(rect)
        allowed = [
            style
            for style in STYLES
            if not (style == "arch" and span > ARCH_MAX_SPAN_MM)
            and not (style == "suspension" and span < SUSPENSION_MIN_SPAN_MM)
        ]
        style = allowed[stream.fork(road_id).weighted_index([STYLE_WEIGHT[s] for s in allowed])]
        bridges.append(
            {
                "id": f"br_{road_id}",
                "road": road_id,
                "rect": list(rect),
                "axis": axis,
                "span": span,
                "style": style,
            }
        )
    return bridges
