"""Slums for styles that have them (docs/plan-format.md, "Slums").

Residential megablocks: tall buildings of tiny flats, few and sickly lit windows, air
conditioners and grime. Favelas: shacks stacked one to four high in a loose grid with
narrow gaps, on the city's outer blocks and parks, and in clusters on the countryside
ring round the city. A shack is `[x0, y0, x1, y1, z0, z1, paint, lit, tank]` in plan
millimetres, z from the ground it stands on, `paint` an index into the builder's
shack colours, `lit` a lit window, `tank` a water tank on its roof.
"""

from typing import Any

from merkle_city.core.geometry import Rect, overlaps
from merkle_city.core.poly import contains_point, rect_polygon
from merkle_city.core.river import point_near
from merkle_city.core.rng import Stream
from merkle_city.core.water import Water

MEGABLOCK_TYPES = ("walkup", "apartment", "office")
MEGABLOCK_CHANCE = (1, 3)
MEGABLOCK_MIN_TOP_MM = 30_000
MEGABLOCK_BAY_MM = 1_600
"""Narrow bays: many tiny flats, each with its own small window."""

FAVELA_BLOCKS = (1, 2)
"""Building blocks turned into favelas, the ones farthest from the centre."""
FAVELA_MIN_BLOCKS = 4
SHACK_CELL_MM = 4_000
SHACK_SIZE_MM = (2_300, 3_300)
SHACK_LEVEL_MM = 2_600
SHACK_LEVELS = (1, 1, 2, 2, 2, 3, 3, 4)
SHACK_PAINTS = 6
SHACK_LIT = (1, 4)
SHACK_TANK = (1, 5)
RING_CLUSTERS = (3, 6)
RING_REACH_MM = (12_000, 26_000)
RING_OFFSET_MM = 16_000
"""How far out from the city's edge a ring cluster is centred."""
RING_CLEAR_MM = 2_000


def mark_megablocks(entries: list[dict[str, Any]], root: bytes) -> None:
    """Turn about a third of the tall residential and office buildings into megablocks."""
    stream = Stream(root, "megablocks")
    for entry in entries:
        for lot in entry["lots"]:
            if lot["use"] != "build":
                continue
            building = lot["building"]
            top = max(tier["z"][1] for tier in building["tiers"])
            if (building["type"] not in MEGABLOCK_TYPES or top < MEGABLOCK_MIN_TOP_MM
                    or not stream.fork(lot["id"]).chance(*MEGABLOCK_CHANCE)):  # fmt: skip
                building["megablock"] = False
                continue
            building.update({"megablock": True, "bay": MEGABLOCK_BAY_MM, "windows": "single",
                             "balconies": False, "cornice": False, "string_course": False,
                             "roof_use": None, "facade": "plain", "colour2": None,
                             "mural": None})  # fmt: skip


def _shacks(polygons, stream: Stream, keep=None) -> list[list[int]]:
    """Shacks on a grid of SHACK_CELL_MM cells lying wholly inside one of the polygons."""
    shacks = []
    for polygon in polygons:
        xs = [p[0] for p in polygon]
        ys = [p[1] for p in polygon]
        x = min(xs)
        while x + SHACK_CELL_MM <= max(xs):
            y = min(ys)
            while y + SHACK_CELL_MM <= max(ys):
                cell = (x, y, x + SHACK_CELL_MM, y + SHACK_CELL_MM)
                corners = rect_polygon(cell)
                if all(contains_point(polygon, c) for c in corners) and (
                        keep is None or keep(cell)):  # fmt: skip
                    shacks += _stack(cell, stream.fork(f"{x}/{y}"))
                y += SHACK_CELL_MM
            x += SHACK_CELL_MM
    return shacks


def _stack(cell: Rect, s: Stream) -> list[list[int]]:
    x0, y0, x1, y1 = cell
    levels = s.fork("levels").choice(SHACK_LEVELS)
    stack = []
    w = s.fork("w").between(*SHACK_SIZE_MM)
    d = s.fork("d").between(*SHACK_SIZE_MM)
    sx = x0 + s.fork("x").between(0, SHACK_CELL_MM - w)
    sy = y0 + s.fork("y").between(0, SHACK_CELL_MM - d)
    for level in range(levels):
        if level:
            # Each level sits on the one below, a little smaller or shifted.
            w = max(1_800, w - s.fork(f"shrink{level}").between(0, 500))
            d = max(1_800, d - s.fork(f"shrunk{level}").between(0, 500))
            sx = min(max(x0, sx + s.fork(f"dx{level}").between(-300, 300)), x1 - w)
            sy = min(max(y0, sy + s.fork(f"dy{level}").between(-300, 300)), y1 - d)
        z0 = level * SHACK_LEVEL_MM
        top = level == levels - 1
        stack.append([sx, sy, sx + w, sy + d, z0, z0 + SHACK_LEVEL_MM - 150,
                      s.fork(f"paint{level}").below(SHACK_PAINTS),
                      int(s.fork(f"lit{level}").chance(*SHACK_LIT)),
                      int(top and s.fork("tank").chance(*SHACK_TANK))])  # fmt: skip
    return stack


def _centre(entry: dict[str, Any]) -> tuple[int, int]:
    points = [p for part in entry["polygons"] for p in part]
    return (sum(p[0] for p in points) // len(points), sum(p[1] for p in points) // len(points))


def favela_blocks(entries: list[dict[str, Any]], root: bytes) -> None:
    """Turn the parks and the outermost building blocks into favelas (kind `favela`, with
    `shacks`): the buildings' lots become `favela` lots holding their own shacks."""
    stream = Stream(root, "favelas")
    if len(entries) < FAVELA_MIN_BLOCKS:
        return
    for entry in entries:
        if entry["kind"] == "park":
            entry["kind"] = "favela"
            entry["shacks"] = _shacks(entry["polygons"], stream.fork(f"b{entry['index']}"))
    built = [e for e in entries if e["kind"] == "buildings"]
    built.sort(key=lambda e: (-(_centre(e)[0] ** 2 + _centre(e)[1] ** 2), e["index"]))
    for entry in built[: stream.fork("count").between(*FAVELA_BLOCKS)]:
        if len(built) <= 2:
            break
        entry["kind"] = "favela"
        entry["shacks"] = []
        for lot in entry["lots"]:
            if lot["use"] != "build":
                continue
            lot["use"] = "favela"
            del lot["building"]
            lot["shacks"] = _shacks([lot["polygon"]], stream.fork(lot["id"]))


def ring_favelas(site: dict[str, Any], city_box: Rect, taken: list[Rect], water: Water,
                 root: bytes) -> list[list[int]]:  # fmt: skip
    """Clusters of shacks on the countryside ring just outside the city."""
    stream = Stream(root, "ring-favelas")
    x0, y0, x1, y1 = city_box
    o = RING_OFFSET_MM
    perimeter = [
        ((x0 - o, y0 - o), (x1 + o, y0 - o)),
        ((x1 + o, y0 - o), (x1 + o, y1 + o)),
        ((x1 + o, y1 + o), (x0 - o, y1 + o)),
        ((x0 - o, y1 + o), (x0 - o, y0 - o)),
    ]
    clusters = []
    for k in range(stream.fork("count").between(*RING_CLUSTERS)):
        s = stream.fork(f"cluster{k}")
        (ax, ay), (bx, by) = s.fork("side").choice(perimeter)
        t = s.fork("at").between(0, 1000)
        centre = (ax + (bx - ax) * t // 1000, ay + (by - ay) * t // 1000)
        clusters.append((centre, s.fork("reach").between(*RING_REACH_MM)))
    blocked = [tuple(r) for r in site["water"]] + [tuple(r) for r in site["promenade"]]
    blocked += list(taken)
    sx0, sy0, sx1, sy1 = site["rect"]
    river = water.river

    def keep(cell: Rect) -> bool:
        cx, cy = (cell[0] + cell[2]) // 2, (cell[1] + cell[3]) // 2
        if not any((cx - p[0]) ** 2 + (cy - p[1]) ** 2 <= r * r for p, r in clusters):
            return False
        if overlaps(cell, city_box):
            return False
        grown = (cell[0] - RING_CLEAR_MM, cell[1] - RING_CLEAR_MM, cell[2] + RING_CLEAR_MM,
                 cell[3] + RING_CLEAR_MM)  # fmt: skip
        if any(overlaps(grown, b) for b in blocked):
            return False
        return not (river and any(point_near(river, c, 6_000) for c in rect_polygon(cell)))

    slab = [(sx0 + 3_000, sy0 + 3_000), (sx1 - 3_000, sy0 + 3_000), (sx1 - 3_000, sy1 - 3_000),
            (sx0 + 3_000, sy1 - 3_000)]  # fmt: skip
    return _shacks([slab], stream.fork("shacks"), keep)
