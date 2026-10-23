"""Plan validator: the measurable part of "a sensible city" (project brief, U4).

Returns human-readable violations; an empty list means the plan is valid.
"""

from typing import Any

from merkle_city.core.geometry import Rect, area, contains, overlaps, touches
from merkle_city.core.props import vehicle_footprint


def _rects(items) -> list[Rect]:
    return [tuple(item) for item in items]


def _connected(nodes: list[Rect]) -> bool:
    """All rectangles form one component under `touches`."""
    if not nodes:
        return True
    parent = list(range(len(nodes)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i, a in enumerate(nodes):
        for j in range(i):
            if touches(a, nodes[j]):
                parent[find(i)] = find(j)
    return len({find(i) for i in range(len(nodes))}) == 1


def _carriageway(entry: dict[str, Any], sidewalk: int) -> Rect:
    x0, y0, x1, y1 = entry["rect"]
    if entry["axis"] == "y":
        return (x0 + sidewalk, y0, x1 - sidewalk, y1)
    return (x0, y0 + sidewalk, x1, y1 - sidewalk)


def validate_plan(plan: dict[str, Any]) -> list[str]:
    problems: list[str] = []
    grid = plan["grid"]
    streets = [tuple(s["rect"]) for s in plan["streets"]]
    crossings = [tuple(x["rect"]) for x in plan["intersections"]]
    blocks = [tuple(b["rect"]) for b in plan["blocks"]]
    site = tuple(plan["site"]["rect"])

    # Streets, intersections, blocks, outside water, promenade and meadow tile the slab.
    tiles = streets + crossings + blocks
    tiles += _rects(plan["site"]["water"]) + _rects(plan["site"]["promenade"])
    tiles += _rects(plan["site"]["fill"])
    if any(not contains(site, tile) for tile in tiles):
        problems.append("a ground piece leaves the site")
    if sum(map(area, tiles)) != area(site) or any(
        overlaps(a, b) for i, a in enumerate(tiles) for b in tiles[i + 1 :]
    ):
        problems.append("the ground pieces do not tile the site")

    roads = [r for s, r in zip(plan["streets"], streets, strict=True) if s["kind"] == "street"]
    if not _connected(roads + crossings):
        problems.append("the street network is not connected")

    landmark_blocks = {lm["block"] for lm in plan["landmarks"] if lm["block"] is not None}
    solid: list[Rect] = []
    for block in plan["blocks"]:
        rect = tuple(block["rect"])
        if block["kind"] == "landmark" and block["index"] not in landmark_blocks:
            problems.append(f"block {block['index']} is a landmark block without a landmark")
        lots = [tuple(lot["rect"]) for lot in block["lots"]]
        if block["kind"] == "buildings" and sum(map(area, lots)) != area(rect):
            problems.append(f"block {block['index']}: lots do not tile the block")
        for lot in block["lots"]:
            lot_rect = tuple(lot["rect"])
            if not contains(rect, lot_rect):
                problems.append(f"{lot['id']} leaves its block")
            if lot["use"] != "build":
                continue
            if not lot["building"]["fronts"]:
                problems.append(f"{lot['id']} faces no street")
            for tier in lot["building"]["tiers"]:
                tier_rect = tuple(tier["rect"])
                solid.append(tier_rect)
                if not contains(lot_rect, tier_rect):
                    problems.append(f"{lot['id']} building leaves its lot")

    drive = [_carriageway(s, grid["sidewalk"]) for s in plan["streets"] if s["kind"] == "street"]
    footprints = [vehicle_footprint(v) for v in plan["vehicles"]["items"]]
    for footprint in footprints:
        if not any(contains(road, footprint) for road in drive):
            problems.append(f"vehicle at {footprint} is off the carriageway")
    for i, a in enumerate(footprints):
        if any(overlaps(a, b) for b in footprints[i + 1 :]):
            problems.append(f"vehicles overlap at {a}")

    corridors = streets + crossings
    for x, y, _ in plan["lamps"]:
        point = (x, y, x, y)
        if not any(contains(c, point) for c in corridors) or any(contains(d, point) for d in drive):
            problems.append(f"lamp at {x}, {y} is not on a sidewalk or quay")

    water = _rects(plan["site"]["water"])
    for x, y, *_ in plan["plants"]["items"]:
        point = (x, y, x, y)
        if not contains(site, point):
            problems.append(f"plant at {x}, {y} is off the site")
        elif any(overlaps(r, (x - 1, y - 1, x + 1, y + 1)) for r in solid + water + drive):
            problems.append(f"plant at {x}, {y} stands in a building, water or a carriageway")
    return problems
