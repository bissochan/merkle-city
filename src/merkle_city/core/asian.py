"""The Asian style's dressing (docs/plan-format.md, "Styles").

A mountain town between Japan, China and the martial-arts world of the murim: wooden
row houses and courtyard houses under curved tiled roofs, teahouses and inns with
balconies and lanterns, temples, pagodas, bell towers and watchtowers, training yards
and duelling stages, raked gravel gardens and shrines. Karst pillars rise from the
mountains around it, with houses clinging to their cliffs.
"""

from typing import Any

from merkle_city.core.lots import inscribed_rect
from merkle_city.core.poly import (
    area2,
    bbox,
    polygon_within,
    rect_polygon,
    segment_point_within,
)
from merkle_city.core.river import BANK_MM, polygon_near, rect_near
from merkle_city.core.rng import Stream
from merkle_city.core.rome import fill_gardens, lot_rect

CIVIC = {"church": "temple", "cinema": "inn", "theatre": "bell_tower", "skyscraper": "pagoda"}
MIX = {
    "office": (("teahouse", 30), ("courtyard", 25), ("inn", 15), ("temple", 10),
               ("watchtower", 10), ("yard", 10)),
    "apartment": (("machiya", 35), ("teahouse", 25), ("courtyard", 20), ("inn", 10),
                  ("watchtower", 5), ("yard", 5)),
    "small": (("machiya", 40), ("hut", 25), ("courtyard", 15), ("teahouse", 10),
              ("shrine", 5), ("zen", 5)),
}  # fmt: skip
"""What an Asian lot holds, by the building the plan first drew there."""
DENSE_MIX = {
    "office": (("teahouse", 35), ("inn", 20), ("courtyard", 20), ("machiya", 15),
               ("temple", 5), ("watchtower", 5)),
    "apartment": (("machiya", 50), ("teahouse", 30), ("inn", 10), ("courtyard", 10)),
    "small": (("machiya", 70), ("hut", 15), ("teahouse", 10), ("shrine", 5)),
}  # fmt: skip
"""A dense town's mix: rows of houses and teahouses nearly everywhere."""
FLOORS = {"machiya": (1, 2), "teahouse": (2, 3), "inn": (2, 3), "courtyard": (1, 1),
          "hut": (1, 1)}  # fmt: skip
FLOOR_MM = 3_200
HEIGHT_MM = {"temple": (9_000, 13_000), "watchtower": (12_000, 18_000),
             "bell_tower": (10_000, 14_000), "pagoda": (16_000, 26_000),
             "shrine": (4_000, 6_000), "yard": (500, 500), "arena": (1_500, 1_500),
             "zen": (500, 500)}  # fmt: skip
MIN_SIDE_MM = {"temple": 12_000, "pagoda": 8_000, "bell_tower": 6_000, "watchtower": 5_000,
               "courtyard": 12_000, "yard": 10_000, "zen": 8_000, "shrine": 5_000}  # fmt: skip
"""The shortest side each kind needs; on a smaller lot it is a row house."""
TALL = ("temple", "pagoda", "bell_tower", "watchtower")
TALL_PER_BLOCK = 1
ARENA_CHANCE = (1, 2)
"""Chance the town's first training yard is a raised duelling stage instead."""
TILES = (("black", 35), ("teal", 20), ("orange", 15), ("slate", 15), ("jade", 10), ("red", 5))
"""The colour of a building's roof tiles."""
PILLARS = (4, 8)
PILLAR_RADIUS_MM = (2_500, 5_000)
PILLAR_HEIGHT_MM = (14_000, 34_000)
PILLAR_GROUND_MM = 8_000
"""A karst pillar rises where the mountains are at least this high."""
CLIFF_HOUSES = (4, 9)
CLIFF_GROUND_MM = (5_000, 30_000)
PILLAR_GAP_MM = 12_000
HOUSE_GAP_MM = 9_000
EDGE_MM = 6_000
"""Pillars and cliff houses stand at least this far inside the slab's edge."""


def dress_asian(entries: list[dict[str, Any]], root: bytes, walls: int, river=None,
                dense: bool = False) -> None:  # fmt: skip
    """Make every building Asian (`asian`: machiya, teahouse, inn, courtyard, hut, temple,
    pagoda, bell_tower, watchtower, shrine, yard, arena or zen) on one rectangle of its
    lot; `walls` colours in the palette."""
    stream = Stream(root, "asian")
    arena = stream.fork("arena").chance(*ARENA_CHANCE)
    for entry in entries:
        fill_gardens(entry, river)
        tall = 0
        for lot in entry["lots"]:
            if lot["use"] != "build":
                continue
            s = stream.fork(lot["id"])
            b = lot["building"]
            rect = lot_rect(lot, b, CIVIC)
            if rect is None:
                lot["use"] = "garden"
                del lot["building"]
                continue
            side = min(rect[2] - rect[0], rect[3] - rect[1])
            kind = b["type"]
            if kind in CIVIC:
                asian = CIVIC[kind]
            else:
                mix = DENSE_MIX if dense else MIX
                table = mix.get(kind, mix["small"])
                asian = table[s.fork("kind").weighted_index([w for _, w in table])][0]
            if side < MIN_SIDE_MM.get(asian, 0) or (asian in TALL and tall >= TALL_PER_BLOCK):
                asian = "machiya"
            tall += asian in TALL
            if asian == "yard" and arena:
                asian, arena = "arena", False
            if asian in FLOORS:
                low, high = FLOORS[asian]
                floors = s.fork("floors").between(low, high + (dense and asian != "hut"))
                height = FLOOR_MM
            else:
                floors, height = 1, s.fork("height").between(*HEIGHT_MM[asian])
            tiles = TILES[s.fork("tiles").weighted_index([w for _, w in TILES])][0]
            b.update({
                "asian": asian, "type": kind if kind in ("rowhouse", "walkup", "apartment",
                                                         "office", "shop") else "walkup",
                "plan": "bar", "floors": floors, "floor_height": height, "footprint": rect,
                "tiers": [{"rect": rect, "z": [0, floors * height], "floors": floors,
                           "part": "body"}],
                "roof": "hip", "parapet": False, "roof_props": [], "roof_use": None,
                "cornice": False, "string_course": False, "facade": "plain",
                "colour2": None, "mural": None, "tower_cap": None, "windows": "single",
                "ground": "shop" if asian in ("teahouse", "inn") else "door",
                "awning": None, "balconies": asian in ("teahouse", "inn"),
                "colour": s.fork("paint").below(walls), "shape": None,
                "tiles": tiles, "thatch": asian == "hut", "dense": dense,
            })  # fmt: skip


def plan_peaks(relief: dict[str, Any], site, root: bytes) -> dict[str, list[list[int]]]:
    """Karst pillars on the mountains (`[x, y, radius, height]`) and houses clinging to
    their slopes (`[x, y, heading, floors]`, facing the slab's middle), on relief
    vertices high enough inside the slab, apart from one another."""
    stream = Stream(root, "peaks")
    step, (ox, oy), heights = relief["step"], relief["origin"], relief["heights"]
    x0, y0, x1, y1 = (v + d for v, d in zip(site, (EDGE_MM, EDGE_MM, -EDGE_MM, -EDGE_MM),
                                             strict=True))  # fmt: skip
    vertices = [(ox + i * step, oy + j * step, h) for j, row in enumerate(heights)
                for i, h in enumerate(row) if h and x0 <= ox + i * step <= x1
                and y0 <= oy + j * step <= y1]  # fmt: skip
    mid_x, mid_y = (x0 + x1) // 2, (y0 + y1) // 2

    def apart(x, y, items, gap):
        return all((x - p[0]) ** 2 + (y - p[1]) ** 2 >= gap * gap for p in items)

    pillars: list[list[int]] = []
    count = stream.fork("pillars").between(*PILLARS)
    for x, y, _ in stream.fork("pillar-order").shuffled(
            [v for v in vertices if v[2] >= PILLAR_GROUND_MM]):  # fmt: skip
        if len(pillars) == count:
            break
        if apart(x, y, pillars, PILLAR_GAP_MM):
            s = stream.fork(f"pillar{x},{y}")
            pillars.append([x, y, s.between(*PILLAR_RADIUS_MM), s.between(*PILLAR_HEIGHT_MM)])
    houses: list[list[int]] = []
    count = stream.fork("houses").between(*CLIFF_HOUSES)
    low, high = CLIFF_GROUND_MM
    for x, y, _ in stream.fork("house-order").shuffled(
            [v for v in vertices if low <= v[2] <= high]):  # fmt: skip
        if len(houses) == count:
            break
        if apart(x, y, houses, HOUSE_GAP_MM) and apart(x, y, pillars, PILLAR_GAP_MM):
            dx, dy = mid_x - x, mid_y - y
            heading = (0 if dx > 0 else 180) if abs(dx) >= abs(dy) else (90 if dy > 0 else 270)
            houses.append([x, y, heading, stream.fork(f"house{x},{y}").between(1, 2)])
    return {"pillars": pillars, "cliff_houses": houses}


MOUNTAIN_BLOCKS = ((2, 3), (1, 3))
"""Chance of a first, then of a second, block that is a rocky mountain instead of a
town block, in a town of at least MOUNTAIN_MIN_BLOCKS blocks."""
MOUNTAIN_MIN_BLOCKS = 4
MOUNTAIN_HEIGHT_MM = (26_000, 40_000)
SPIRES = (2, 4)
SPIRE_RADIUS_MM = (3_000, 6_000)
SPIRE_HEIGHT_MM = (12_000, 28_000)
MOUNTAIN_INSET_MM = 1_500


def raise_mountains(entries: list[dict[str, Any]], root: bytes, river=None) -> list:
    """Turn one or two dry town blocks into rocky mountains (`kind` `mountain`): a main
    peak over the block's largest rectangle, `spires` round it (`[x, y, radius, height]`)
    and houses on its flanks (`[x, y, heading, z]`, facing its nearest edge). Returns the
    mountains' polygons, which nothing else may stand on."""
    stream = Stream(root, "mountain-blocks")
    dry = [e for e in entries if e["kind"] in ("buildings", "park") and e["index"] > 0
           and not (river and any(polygon_near(river, [tuple(p) for p in part], BANK_MM)
                                  for part in e["polygons"]))]  # fmt: skip
    if len(entries) < MOUNTAIN_MIN_BLOCKS:
        return []
    chosen = []
    for k, chance in enumerate(MOUNTAIN_BLOCKS):
        if not dry or not stream.fork(f"mountain{k}").chance(*chance):
            break
        chosen.append(dry.pop(stream.fork(f"pick{k}").below(len(dry))))
    polygons = []
    for entry in chosen:
        s = stream.fork(f"block{entry['index']}")
        part = max(entry["polygons"], key=lambda p: area2([tuple(q) for q in p]))
        rect = inscribed_rect([tuple(p) for p in part])
        if rect is None:
            continue
        i = MOUNTAIN_INSET_MM
        x0, y0, x1, y1 = rect[0] + i, rect[1] + i, rect[2] - i, rect[3] - i
        cx, cy = (x0 + x1) // 2, (y0 + y1) // 2
        half = min(x1 - x0, y1 - y0) // 2
        main = [cx, cy, half * 6 // 10, s.fork("height").between(*MOUNTAIN_HEIGHT_MM)]
        spires = []
        for n in range(s.fork("spires").between(*SPIRES)):
            t = s.fork(f"spire{n}")
            r = min(t.between(*SPIRE_RADIUS_MM), half // 3)
            x = t.between(x0 + r, max(x0 + r, x1 - r))
            y = t.between(y0 + r, max(y0 + r, y1 - r))
            spires.append([x, y, r, t.between(*SPIRE_HEIGHT_MM)])
        houses = []
        for n, (dx, dy, heading) in enumerate(((0, -1, 270), (1, 0, 0), (0, 1, 90), (-1, 0, 180))):
            if not s.fork(f"house{n}").chance(1, 2):
                continue
            reach = main[2] + 1_500
            houses.append([cx + dx * reach, cy + dy * reach, heading,
                           main[3] * s.fork(f"house{n}-z").between(25, 55) // 100])  # fmt: skip
        entry.update({"kind": "mountain", "lots": [],
                      "mountain": {"peak": main, "spires": spires, "houses": houses}})  # fmt: skip
        polygons += [[tuple(p) for p in part] for part in entry["polygons"]]
    return polygons


WATER_TORII = {"river": (1, 2), "lake": (1, 2), "sea": (1, 1)}
TORII_CLEAR_MM = 12_000
"""A gate in the water stands this far from any street (and so from any bridge)."""
TORII_BOAT_MM = 9_000


def plan_water_torii(water, site, streets: list[dict], water_life: dict[str, Any],
                     root: bytes) -> list[list[int]]:  # fmt: skip
    """Red gates standing in the river, the lake or the sea (`[x, y, heading]`, the
    heading along the water's flow or the shore), clear of the streets and the slab's
    edge; boats too close to one are taken away."""
    stream = Stream(root, "water-torii")
    if water.kind not in WATER_TORII:
        return []
    x0, y0, x1, y1 = site
    m = TORII_CLEAR_MM
    candidates = []
    if water.river:
        points = water.river.points
        for a, b in zip(points, points[1:], strict=False):
            heading = 0 if abs(b[0] - a[0]) >= abs(b[1] - a[1]) else 90
            for t in range(1, 4):
                candidates.append([a[0] + (b[0] - a[0]) * t // 4, a[1] + (b[1] - a[1]) * t // 4,
                                   heading])  # fmt: skip
    elif water.kind == "sea" and water.rects:
        sx0, sy0, sx1, sy1 = water.rects[0]
        out = 14_000
        for t in range(1, 8):
            if water.side in ("north", "south"):
                y = sy0 + out if water.side == "north" else sy1 - out
                candidates.append([x0 + (x1 - x0) * t // 8, y, 0])
            else:
                x = sx0 + out if water.side == "east" else sx1 - out
                candidates.append([x, y0 + (y1 - y0) * t // 8, 90])
    corridors = [bbox(s["polygon"]) for s in streets]

    def clear(x, y):
        if not (x0 + m <= x <= x1 - m and y0 + m <= y <= y1 - m):
            return False
        return all(x < c[0] - m or x > c[2] + m or y < c[1] - m or y > c[3] + m
                   for c in corridors)  # fmt: skip

    count = stream.fork("count").between(*WATER_TORII[water.kind])
    gates: list[list[int]] = []
    for x, y, heading in stream.fork("order").shuffled([c for c in candidates if clear(*c[:2])]):
        if len(gates) == count:
            break
        if all((x - g[0]) ** 2 + (y - g[1]) ** 2 >= (3 * m) ** 2 for g in gates):
            gates.append([x, y, heading])
    near = TORII_BOAT_MM * TORII_BOAT_MM
    water_life["boats"] = [b for b in water_life["boats"]
                           if all((b[0] - g[0]) ** 2 + (b[1] - g[1]) ** 2 > near
                                  for g in gates)]  # fmt: skip
    return gates


HAMLET_HOUSE_MM = (6_000, 7_500)
HAMLET_STEP_MM = (8_500, 10_000)
DENSE_HAMLET_STEP_MM = (7_000, 8_500)
HAMLET_KEEP = (2, 3)
DENSE_HAMLET_KEEP = (9, 10)
HAMLET_CLEAR_MM = 1_000
"""Hamlet houses keep this far from a park's paths, beds and pond."""


def park_hamlets(entries: list[dict[str, Any]], root: bytes, river=None,
                 dense: bool = False) -> list:  # fmt: skip
    """Small wooden houses among the trees of the town's parks (`park.houses`:
    `[x0, y0, x1, y1, floors, tiles]`), on a grid, inside the block, off its paths, beds
    and pond and away from the river's banks. Returns their rectangles."""
    stream = Stream(root, "hamlets")
    w, d = HAMLET_HOUSE_MM
    sx, sy = DENSE_HAMLET_STEP_MM if dense else HAMLET_STEP_MM
    keep = DENSE_HAMLET_KEEP if dense else HAMLET_KEEP
    m = HAMLET_CLEAR_MM
    rects = []
    for entry in entries:
        if entry["kind"] != "park":
            continue
        park = entry["park"]
        avoid = [tuple(r) for r in park["paths"] + park["beds"]]
        if park["pond"]:
            avoid.append(tuple(park["pond"]))
        houses = []

        def fits(poly, rect, walks=park["walks"], avoid=avoid) -> bool:
            if not polygon_within(poly, rect_polygon(rect)):
                return False
            if river and rect_near(river, rect, BANK_MM + m):
                return False
            if any(rect[0] < a[2] + m and a[0] - m < rect[2] and rect[1] < a[3] + m
                   and a[1] - m < rect[3] for a in avoid):  # fmt: skip
                return False
            middle = ((rect[0] + rect[2]) // 2, (rect[1] + rect[3]) // 2)
            return not any(segment_point_within(tuple(k[0]), tuple(k[1]), c, 2_500 + m)
                           for k in walks for c in [*rect_polygon(rect), middle])  # fmt: skip

        for part in entry["polygons"]:
            poly = [tuple(p) for p in part]
            x0, y0, x1, y1 = bbox(poly)
            y = y0 + (sy - d) // 2
            while y + d <= y1:
                x = x0 + (sx - w) // 2
                while x + w <= x1:
                    rect = (x, y, x + w, y + d)
                    s = stream.fork(f"{entry['index']}:{x},{y}")
                    if s.fork("keep").chance(*keep) and fits(poly, rect):
                        tiles = TILES[s.fork("tiles").weighted_index([t for _, t in TILES])][0]
                        houses.append([*rect, s.fork("floors").between(1, 3 if dense else 2),
                                       tiles])  # fmt: skip
                    x += sx
                y += sy
        if houses:
            park["houses"] = houses
            rects += [tuple(h[:4]) for h in houses]
    return rects
