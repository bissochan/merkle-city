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
    return problems
