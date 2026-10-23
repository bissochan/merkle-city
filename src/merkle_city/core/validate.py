"""Plan validator: the measurable part of "a sensible city" (project brief, U4).

Returns human-readable violations; an empty list means the plan is valid.
"""

from typing import Any

from merkle_city.core.geometry import Rect, area, contains, intersection, overlaps, touches


def _rects(items: list[list[int]]) -> list[Rect]:
    return [tuple(item) for item in items]


def _connected(nodes: list[Rect]) -> bool:
    """All rectangles form one component under `touches`, via a sweep along x."""
    if not nodes:
        return True
    parent = list(range(len(nodes)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    order = sorted(range(len(nodes)), key=lambda i: nodes[i][0])
    active: list[int] = []
    for i in order:
        active = [j for j in active if nodes[j][2] >= nodes[i][0]]
        for j in active:
            if touches(nodes[i], nodes[j]):
                parent[find(i)] = find(j)
        active.append(i)
    return len({find(i) for i in range(len(nodes))}) == 1


def validate_plan(plan: dict[str, Any]) -> list[str]:
    problems: list[str] = []
    water = _rects(plan["water"]["rects"])
    roads: list[Rect] = [tuple(p) for a in plan["avenues"] for p in a["land"]]
    roads += [tuple(p) for n in plan["neighbourhoods"] for s in n["streets"] for p in s["land"]]
    bridges = [tuple(b["rect"]) for b in plan["bridges"]]

    for road in roads:
        if any(overlaps(road, wet) for wet in water):
            problems.append(f"road piece {road} is under water")

    lots = [lot for n in plan["neighbourhoods"] for lot in n["lots"]]
    for n in plan["neighbourhoods"]:
        cell = (*n["min"], *n["max"])
        for block in n["blocks"]:
            for piece in _rects(block["land"]):
                if not contains(cell, piece):
                    problems.append(f"{block['id']} leaves its cell")
                if any(overlaps(piece, wet) for wet in water):
                    problems.append(f"{block['id']} is under water")
                if any(overlaps(piece, road) for road in roads + bridges):
                    problems.append(f"{block['id']} overlaps a road")

    lot_rects = sorted((tuple(lot["rect"]), lot["id"]) for lot in lots)
    for i, (rect, lot_id) in enumerate(lot_rects):
        for other, other_id in lot_rects[i + 1 :]:
            if other[0] >= rect[2]:
                break
            if overlaps(rect, other):
                problems.append(f"{lot_id} overlaps {other_id}")

    for lot in lots:
        rect = tuple(lot["rect"])
        if any(overlaps(rect, wet) for wet in water):
            problems.append(f"{lot['id']} is under water")
        if lot["use"] == "build":
            if not any(touches(rect, road) for road in roads):
                problems.append(f"{lot['id']} has no road access")
            for tier in lot["building"]["tiers"]:
                if not contains(rect, tuple(tier["rect"])):
                    problems.append(f"{lot['id']} building leaves its lot")

    for bridge in bridges:
        if not any(intersection(bridge, wet) for wet in water):
            problems.append(f"bridge {bridge} is not over water")

    if not _connected(roads + bridges):
        problems.append("the road network is not connected")

    site = tuple(plan["site"]["rect"])
    tiles = [tuple(p) for n in plan["neighbourhoods"] for p in n["ground"]]
    tiles += _rects(plan["site"]["fill"]) + _rects(plan["site"]["water"])
    if any(not contains(site, tile) for tile in tiles):
        problems.append("the site does not contain every ground, fill and water piece")
    if sum(map(area, tiles)) != area(site) or any(
        overlaps(a, b) for i, a in enumerate(tiles) for b in tiles[i + 1 :]
    ):
        problems.append("ground, fill and water do not tile the site")

    problems += _validate_props(plan, roads, water, lots, site)
    return problems


class _Grid:
    """Rectangles bucketed by 50 m cells, for point and rectangle lookups."""

    SIZE = 50_000

    def __init__(self, rects: list[Rect]) -> None:
        self.cells: dict[tuple[int, int], list[Rect]] = {}
        for rect in rects:
            for key in self._keys(rect):
                self.cells.setdefault(key, []).append(rect)

    def _keys(self, rect: Rect):
        s = self.SIZE
        for gx in range(rect[0] // s, rect[2] // s + 1):
            for gy in range(rect[1] // s, rect[3] // s + 1):
                yield gx, gy

    def near(self, rect: Rect) -> set[Rect]:
        return {r for key in self._keys(rect) for r in self.cells.get(key, ())}


def _validate_props(plan, roads: list[Rect], water: list[Rect], lots, site: Rect) -> list[str]:
    from merkle_city.core.props import vehicle_footprint

    problems: list[str] = []
    lanes = {tuple(p) for n in plan["neighbourhoods"] for s in n["streets"] if s["kind"] == "lane"
             for p in s["land"]}  # fmt: skip
    driveable = _Grid([road for road in roads if road not in lanes])
    footprints = [vehicle_footprint(v) for v in plan["vehicles"]["items"]]
    for footprint in footprints:
        if not any(contains(road, footprint) for road in driveable.near(footprint)):
            problems.append(f"vehicle at {footprint} is off the road")
    parked = _Grid(footprints)
    for footprint in footprints:
        if any(
            other != footprint and overlaps(footprint, other) for other in parked.near(footprint)
        ):
            problems.append(f"vehicles overlap at {footprint}")

    road_grid = _Grid(roads)
    for x, y, _ in plan["lamps"]:
        point = (x, y, x, y)
        if not any(contains(road, point) for road in road_grid.near(point)):
            problems.append(f"lamp at {x}, {y} is off the road")

    solid = [
        tuple(t["rect"]) for lot in lots if lot["use"] == "build" for t in lot["building"]["tiers"]
    ]
    solid += [tuple(lm["rect"]) for lm in plan["landmarks"]]
    blocked = _Grid(solid + water)
    for x, y, *_ in plan["trees"]["items"]:
        point = (x, y, x, y)
        if not contains(site, point):
            problems.append(f"tree at {x}, {y} is off the site")
        elif any(intersection(r, (x - 1, y - 1, x + 1, y + 1)) for r in blocked.near(point)):
            problems.append(f"tree at {x}, {y} stands in a building, landmark or water")

    sites = {lot["id"]: tuple(lot["rect"]) for lot in lots}
    sites.update({f"fill_{k}": tuple(p) for k, p in enumerate(plan["site"]["fill"])})
    for landmark in plan["landmarks"]:
        if not contains(sites.get(landmark["lot"], (0, 0, 0, 0)), tuple(landmark["rect"])):
            problems.append(f"{landmark['id']} leaves its site {landmark['lot']}")
    return problems
