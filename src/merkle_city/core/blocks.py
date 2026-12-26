"""Inside a block: buildings on lots from a template, or a park.

Templates are drawn on a 12 × 12 grid of 4 m units over the 48 m block, and may
be transposed. Every `build` lot touches the block edge, hence a street. The
block seed picks the template, the lots' uses, the buildings, and the wall
colours, which are distinct within a block.
"""

from fractions import Fraction
from typing import Any

from merkle_city.core.buildings import (
    CIVIC,
    CIVIC_CHANCE,
    curved_front_footprint,
    plan_building,
    plan_polygon_building,
)
from merkle_city.core.clearance import heading_of, unit
from merkle_city.core.geometry import Rect, area
from merkle_city.core.greenery import bush, scatter, tree
from merkle_city.core.layout import Block
from merkle_city.core.lots import SLIVER_MM, fit, front_runs, subdivide
from merkle_city.core.poly import (
    area2,
    bbox,
    contains_point,
    length,
    polygon_within,
    rect_polygon,
    segment_point_at_most,
    segment_point_within,
)
from merkle_city.core.river import BANK_MM, River, point_near, polygon_near, rect_near
from merkle_city.core.rng import Stream

UNIT_MM = 4_000
TEMPLATES = {
    "halves": [(0, 0, 6, 12), (6, 0, 12, 12)],
    "quads": [(0, 0, 6, 6), (6, 0, 12, 6), (0, 6, 6, 12), (6, 6, 12, 12)],
    "rows6": [(0, 0, 4, 6), (4, 0, 8, 6), (8, 0, 12, 6), (0, 6, 4, 12), (4, 6, 8, 12),
              (8, 6, 12, 12)],
    "rows8": [(0, 0, 3, 6), (3, 0, 6, 6), (6, 0, 9, 6), (9, 0, 12, 6), (0, 6, 3, 12),
              (3, 6, 6, 12), (6, 6, 9, 12), (9, 6, 12, 12)],
    "L3": [(0, 0, 12, 6), (0, 6, 6, 12), (6, 6, 12, 12)],
    "court": [(0, 0, 12, 4), (0, 8, 12, 12), (0, 4, 4, 8), (8, 4, 12, 8)],
    "single": [(0, 0, 12, 12)],
}  # fmt: skip
COURTYARD = (4, 4, 8, 8)
"""The `court` template's inner garden, which faces no street."""
TEMPLATE_WEIGHTS = {
    0: (("single", 25), ("quads", 20), ("L3", 20), ("halves", 15), ("court", 20)),
    1: (("quads", 20), ("rows6", 20), ("rows8", 15), ("L3", 15), ("halves", 10), ("court", 20)),
}
PARK_CHANCE = (1, 6)
PARK_RARITY_PER_SCALE = 4
"""Bigger cities have fewer parks: 1 in 6, then 1 in 10, 14, ... per scale step."""
POCKET_GARDEN = (1, 9)
CIVIC_MIN_LOT_MM2 = 500_000_000
"""A church, cinema or theatre needs a lot of at least 500 m²."""
"""Chance that a lot of a template with three or more lots is a small garden instead."""
PATH_MM = 3_000
POND_CHANCE = (1, 2)
MIN_POND_MM = 4_000


def _rect(block: Rect, cells: tuple[int, int, int, int], transpose: bool) -> Rect:
    x0, y0, x1, y1 = (cells[1], cells[0], cells[3], cells[2]) if transpose else cells
    u = UNIT_MM
    return (block[0] + x0 * u, block[1] + y0 * u, block[0] + x1 * u, block[1] + y1 * u)


def _polygon(rect: Rect) -> list[list[int]]:
    return [list(p) for p in rect_polygon(rect)]


def _bench(x: int, y: int, heading: int) -> list[int]:
    return [x, y, heading]


def plan_park(block: Block, stream: Stream) -> tuple[dict[str, Any], list, list]:
    """Lawn with two crossing paths, an optional pond and flower beds; trees and bushes
    fill the quadrants, benches face the paths."""
    x0, y0, x1, y1 = block.rect
    cx, cy = (x0 + x1) // 2, (y0 + y1) // 2
    h = PATH_MM // 2
    paths = [(x0, cy - h, x1, cy + h), (cx - h, y0, cx + h, y1)]
    quadrants = [(x0, y0, cx - h, cy - h), (cx + h, y0, x1, cy - h),
                 (x0, cy + h, cx - h, y1), (cx + h, cy + h, x1, y1)]  # fmt: skip
    order = stream.fork("layout").shuffled(range(4))
    pond = None
    if stream.fork("pond").chance(*POND_CHANCE):
        q = quadrants[order[0]]
        pond = (q[0] + 4_000, q[1] + 4_000, q[2] - 4_000, q[3] - 4_000)
        if min(pond[2] - pond[0], pond[3] - pond[1]) < MIN_POND_MM:
            pond = None  # a small park on a polygonal block has no room for it
    q = quadrants[order[1]]
    beds = [(q[0] + 3_000, q[1] + 3_000, q[0] + 9_000, q[1] + 6_000),
            (q[2] - 9_000, q[3] - 6_000, q[2] - 3_000, q[3] - 3_000)]  # fmt: skip
    if q[2] - q[0] < 18_000 or q[3] - q[1] < 12_000:
        beds = beds[:1] if q[2] - q[0] >= 12_000 and q[3] - q[1] >= 9_000 else []
    avoid = paths + beds + ([pond] if pond else [])
    grown = [(r[0] - 1_500, r[1] - 1_500, r[2] + 1_500, r[3] + 1_500) for r in avoid]
    plants = []
    for k, quadrant in enumerate(quadrants):
        plants += scatter(quadrant, 6_500, (2, 3), 2_000, stream.fork(f"q{k}"), grown, (1, 2))
    benches = [
        _bench(cx - 8_000, cy + h + 900, 270),
        _bench(cx + 8_000, cy - h - 900, 90),
        _bench(cx + h + 900, cy + 8_000, 180),
        _bench(cx - h - 900, cy - 8_000, 0),
    ]
    park = {"paths": [list(p) for p in paths], "walks": [], "pond": list(pond) if pond else None,
            "beds": [list(b) for b in beds]}  # fmt: skip
    return park, plants, benches


def plan_block(block: Block, architecture: str, palette: dict[str, Any], landmark: bool,
               river: River | None = None, scale: int = 0, parts: list | None = None,
               layout: str = "grid",
               parks: tuple[int, int] | None = None) -> dict[str, Any]:  # fmt: skip
    """The block's plan entry plus the plants and benches it adds to the city. Nothing is
    planted, seated or built on the river or its banks. `parts` are the block's polygons
    on a layout other than the grid; a grid block is its cell's square."""
    if parts is None:
        entry, plants, benches = _plan_block(block, architecture, palette, landmark, river,
                                             scale, parks)  # fmt: skip
    else:
        entry, plants, benches = _plan_polygon_block(block, parts, architecture, palette,
                                                     landmark, river, scale, layout,
                                                     parks)  # fmt: skip
    if river:
        plants = [p for p in plants if not point_near(river, (p[0], p[1]), BANK_MM)]
        benches = [b for b in benches if not point_near(river, (b[0], b[1]), BANK_MM)]
    return entry, plants, benches


def _wet(river: River | None, rect) -> bool:
    return bool(river) and rect_near(river, tuple(rect), BANK_MM)


def _plan_block(block: Block, architecture: str, palette: dict[str, Any], landmark: bool,
                river: River | None, scale: int, parks: tuple[int, int] | None = None):  # fmt: skip
    stream = Stream(block.seed, "block")
    entry: dict[str, Any] = {
        "index": block.index,
        "leaves": [block.leaf_start, block.leaf_end],
        "complete": block.complete,
        "seed": block.seed.hex(),
        "cell": list(block.cell),
        "ring": block.ring,
        "polygons": [[list(p) for p in rect_polygon(block.rect)]],
    }
    if landmark:
        return {**entry, "kind": "landmark", "lots": []}, [], []
    weights = TEMPLATE_WEIGHTS[min(block.ring, 1)]
    template = weights[stream.fork("template").weighted_index([w for _, w in weights])][0]
    transpose = stream.fork("transpose").chance(1, 2)
    cells = TEMPLATES[template]
    all_wet = all(_wet(river, _rect(block.rect, cell, transpose)) for cell in cells)
    park_chance = parks or (PARK_CHANCE[0], PARK_CHANCE[1] + PARK_RARITY_PER_SCALE * max(scale, 0))
    if (block.index > 0 and stream.fork("park").chance(*park_chance)) or all_wet:
        park, plants, benches = plan_park(block, stream.fork("park-layout"))
        if park["pond"] and _wet(river, park["pond"]):
            park["pond"] = None
        return {**entry, "kind": "park", "park": park, "lots": []}, plants, benches

    colours = stream.fork("colours").shuffled(range(len(palette["walls"])))
    # At most one civic building per block, on one of its larger lots.
    civic_stream = stream.fork("civic")
    civic_lot, civic_kind = None, None
    larger = [
        k
        for k, cell in enumerate(cells)
        if area(_rect(block.rect, cell, transpose)) >= CIVIC_MIN_LOT_MM2
        and _rect(block.rect, cell, transpose) != block.rect
    ]
    if larger and civic_stream.chance(*CIVIC_CHANCE):
        civic_lot = civic_stream.choice(larger)
        civic_kind = CIVIC[civic_stream.weighted_index([w for _, w in CIVIC])][0]
    gardens = stream.fork("gardens")
    lots, plants, benches = [], [], []
    for k, cell in enumerate(cells):
        rect = _rect(block.rect, cell, transpose)
        lot_id = f"b{block.index}_l{k}"
        pocket = len(cells) >= 3 and gardens.chance(*POCKET_GARDEN) and k < len(cells) - 1
        pocket = pocket and k != civic_lot
        if _wet(river, rect):
            # A riverside lot: lawn and trees down to the bank.
            lots.append({"id": lot_id, "use": "garden", "polygon": _polygon(rect)})
            plants += scatter(rect, 5_500, (1, 2), 1_500, gardens.fork(f"river/{lot_id}"), [],
                              (1, 2))  # fmt: skip
            continue
        if pocket:
            lots.append({"id": lot_id, "use": "garden", "polygon": _polygon(rect)})
            plants += scatter(rect, 5_000, (1, 2), 1_800, gardens.fork(lot_id), [], (2, 3))
            benches.append(_bench((rect[0] + rect[2]) // 2, rect[1] + 1_500, 90))
            continue
        colour = colours[k % len(colours)]
        building = plan_building(
            rect,
            lot_id,
            block.rect,
            block.ring,
            colour,
            architecture,
            palette,
            stream,
            scale,
            civic_kind if k == civic_lot else None,
        )
        building["frame"] = {"origin": [0, 0], "heading": 0}
        lots.append({"id": lot_id, "use": "build", "polygon": _polygon(rect),
                     "building": building})  # fmt: skip
    if template == "court":
        rect = _rect(block.rect, COURTYARD, transpose)
        lots.append({"id": f"b{block.index}_court", "use": "garden", "polygon": _polygon(rect)})
        c = stream.fork("court")
        cx, cy = (rect[0] + rect[2]) // 2, (rect[1] + rect[3]) // 2
        plants += [tree(c.fork("t"), cx, cy), bush(c.fork("b1"), rect[0] + 2_000, rect[1] + 2_000),
                   bush(c.fork("b2"), rect[2] - 2_000, rect[3] - 2_000)]  # fmt: skip
    if template == "single":
        # Forecourt trees at the four corners around the tower.
        f = stream.fork("forecourt")
        x0, y0, x1, y1 = block.rect
        for k, (x, y) in enumerate(((x0 + 4_000, y0 + 4_000), (x1 - 4_000, y0 + 4_000),
                                    (x0 + 4_000, y1 - 4_000), (x1 - 4_000, y1 - 4_000),
                                    (x0 + 4_000, (y0 + y1) // 2), (x1 - 4_000, (y0 + y1) // 2),
                                    ((x0 + x1) // 2, y0 + 4_000),
                                    ((x0 + x1) // 2, y1 - 4_000))):  # fmt: skip
            plants.append(tree(f.fork(str(k)), x, y))
    return {**entry, "kind": "buildings", "template": template, "lots": lots}, plants, benches


LOT_AREA_MM2 = {"any": (1_800_000_000, 1_200_000_000), "radial": (1_200_000_000, 520_000_000)}
"""Largest lot cut on a polygonal block, on the centre block and further out: a radial
city's wedges fill with several squared buildings rather than a few big wedges."""
MIN_LOT_MM2 = 150_000_000
MIN_FRONT_MM = 8_000


def largest(parts: list) -> tuple:
    return max(parts, key=lambda p: (area2(p), p))


def scatter_inside(polygon, spacing: int, keep, inset: int, stream: Stream, bushes):
    """`scatter` over the polygon's bounding box, keeping what lies at least `inset`
    inside the polygon."""
    edges = list(zip(polygon, list(polygon[1:]) + [polygon[0]], strict=True))
    kept = []
    for plant in scatter(bbox(polygon), spacing, keep, 0, stream, [], bushes):
        point = (plant[0], plant[1])
        if contains_point(polygon, point, strict=True) and not any(
            segment_point_within(a, b, point, inset) for a, b in edges
        ):
            kept.append(plant)
    return kept


def _wet_polygon(river: River | None, polygon) -> bool:
    return bool(river) and polygon_near(river, polygon, BANK_MM)


def _plan_polygon_block(block: Block, parts: list, architecture: str, palette: dict[str, Any],
                        landmark: bool, river: River | None, scale: int,
                        layout: str = "warped", parks: tuple[int, int] | None = None):  # fmt: skip
    """A block of any outline: lots cut from its parts, each with a building in its own
    frame, or a park or a landmark on the largest rectangle that fits."""
    stream = Stream(block.seed, "block")
    entry: dict[str, Any] = {
        "index": block.index,
        "leaves": [block.leaf_start, block.leaf_end],
        "complete": block.complete,
        "seed": block.seed.hex(),
        "cell": list(block.cell),
        "ring": block.ring,
        "polygons": [[list(p) for p in part] for part in parts],
    }
    if landmark:
        return {**entry, "kind": "landmark", "lots": []}, [], []
    all_wet = all(_wet_polygon(river, part) for part in parts)
    park_chance = parks or (PARK_CHANCE[0], PARK_CHANCE[1] + PARK_RARITY_PER_SCALE * max(scale, 0))
    if (block.index > 0 and stream.fork("park").chance(*park_chance)) or all_wet:
        park, plants, benches = plan_polygon_park(parts, stream.fork("park-layout"))
        if park["pond"] and _wet(river, park["pond"]):
            park["pond"] = None
        return {**entry, "kind": "park", "park": park, "lots": []}, plants, benches

    pieces, plazas = [], set()
    for k, part in enumerate(parts):
        if is_plaza(part, stream.fork(f"plaza{k}")):
            pieces.append((part, part))
            plazas.add(len(pieces) - 1)
            continue
        largest_lot = LOT_AREA_MM2.get(layout, LOT_AREA_MM2["any"])[min(block.ring, 1)]
        lots = subdivide(part, stream.fork(f"lots{k}"), largest_lot, MIN_LOT_MM2, MIN_FRONT_MM)
        pieces += [(lot, part) for lot in lots]
    wet = [_wet_polygon(river, lot) for lot, _ in pieces]
    fits = [None if w else fit(lot, part) for w, (lot, part) in zip(wet, pieces, strict=True)]
    colours = stream.fork("colours").shuffled(range(len(palette["walls"])))
    civic_stream = stream.fork("civic")
    civic_lot, civic_kind = None, None
    larger = [k for k, f in enumerate(fits) if f and area(f[1]) >= CIVIC_MIN_LOT_MM2]
    if larger and civic_stream.chance(*CIVIC_CHANCE):
        civic_lot = civic_stream.choice(larger)
        civic_kind = CIVIC[civic_stream.weighted_index([w for _, w in CIVIC])][0]
    gardens = stream.fork("gardens")
    lots, plants, benches = [], [], []
    for k, ((polygon, part), found) in enumerate(zip(pieces, fits, strict=True)):
        lot_id = f"b{block.index}_l{k}"
        pocket = len(pieces) >= 3 and gardens.chance(*POCKET_GARDEN) and k < len(pieces) - 1
        pocket = pocket and k != civic_lot
        shape = [list(p) for p in polygon]
        if k in plazas and not _wet_polygon(river, part):
            lot, lot_plants, lot_benches = plan_plaza(lot_id, polygon, gardens.fork(lot_id))
            lots.append(lot)
            plants += lot_plants
            benches += lot_benches
            continue
        if not wet[k] and not pocket and k != civic_lot:
            # Buildings are squared off as a rule. A lot no rectangle fits gets one that
            # follows it; a wedge sometimes does too (often a flatiron on a diagonal); a
            # front along a curve sometimes follows the street, squared off behind.
            fronts = lot_fronts(polygon, part)
            shape_stream = stream.fork("shape").fork(lot_id)
            shaped = None
            follow = FOLLOW_LOT.get(layout, (1, 6))
            if found is None or (poor_fill(polygon, found) and shape_stream.chance(*follow)):
                shaped = "lot"
            elif curved_front(polygon, part) and shape_stream.chance(
                *CURVED_FRONT.get(layout, (1, 4))
            ):
                shaped = curved_front_footprint(polygon, fronts, *found[:2])
            if shaped is not None:
                building = plan_polygon_building(
                    polygon,
                    fronts,
                    lot_id,
                    block.ring,
                    colours[k % len(colours)],
                    architecture,
                    palette,
                    stream,
                    scale,
                    None if shaped == "lot" else shaped,
                )
                if building is not None:
                    lots.append({"id": lot_id, "use": "build", "polygon": shape,
                                 "building": building})  # fmt: skip
                    continue
        if found is None or pocket:
            # A riverside lawn, a pocket garden, or a lot no building fits.
            lots.append({"id": lot_id, "use": "garden", "polygon": shape})
            plants += scatter_inside(polygon, 5_000, (1, 2), 1_800, gardens.fork(lot_id), (2, 3))
            continue
        frame, rect, fronts = found
        colour = colours[k % len(colours)]
        building = plan_building(rect, lot_id, None, block.ring, colour, architecture, palette,
                                 stream, scale, civic_kind if k == civic_lot else None,
                                 fronts, area2(polygon) // 2)  # fmt: skip
        building["frame"] = frame
        lots.append({"id": lot_id, "use": "build", "polygon": shape, "building": building})
    return {**entry, "kind": "buildings", "template": None, "lots": lots}, plants, benches


PLAZA_PART_MM2 = 450_000_000
"""A block part smaller than this is a plaza."""
PLAZA_TRIANGLE_MM2 = 800_000_000
PLAZA_TRIANGLE = (1, 2)
"""A triangle smaller than this (cut off by a diagonal) is a plaza half the time."""
TRIANGLE_VERTICES = 5
"""A triangle's corners may be cut, so a part this simple still counts as one."""


def is_plaza(part, stream: Stream) -> bool:
    if area2(part) < 2 * PLAZA_PART_MM2:
        return True
    triangle = len(part) <= TRIANGLE_VERTICES and area2(part) < 2 * PLAZA_TRIANGLE_MM2
    return triangle and stream.chance(*PLAZA_TRIANGLE)


PLAZA_FEATURES = (("fountain", 30), ("statue", 25), ("tree", 30), ("obelisk", 15))
FILL_PERMILLE = 760
"""A lot whose largest rectangle fills less than this share of it gets a building that
follows its outline instead."""
CURVED_FRONT_EDGES = 3
BEND_PERMILLE = 213
"""tan(12 degrees): a front that turns more than this is curved."""


FOLLOW_LOT = {"diagonal": (2, 3), "radial": (1, 5), "warped": (1, 8), "organic": (1, 5)}
"""Chance that a lot its rectangle fills poorly gets a building that follows it."""
CURVED_FRONT = {"diagonal": (1, 4), "radial": (1, 4), "warped": (1, 6), "organic": (1, 3)}
"""Chance that a lot on a curved street gets a front that follows the curve."""


def poor_fill(polygon, found) -> bool:
    """The lot's largest rectangle fills less than FILL_PERMILLE of it (a wedge)."""
    _, rect, _ = found
    return area(rect) * 1000 < FILL_PERMILLE * (area2(polygon) // 2)


def curved_front(polygon, part) -> bool:
    """A run of street edges that turns more than 12 degrees end to end."""
    for run in front_runs(polygon, part):
        if len(run) < CURVED_FRONT_EDGES:
            continue
        (a, b), (p, q) = run[0], run[-1]
        u, v = (b[0] - a[0], b[1] - a[1]), (q[0] - p[0], q[1] - p[1])
        dot, cross = u[0] * v[0] + u[1] * v[1], u[0] * v[1] - u[1] * v[0]
        if dot <= 0 or abs(cross) * 1000 > BEND_PERMILLE * dot:
            return True
    return False


def lot_fronts(polygon, part) -> list[bool]:
    """Which of the lot's edges lie on its block's edge, hence on a street."""
    block = list(zip(part, list(part[1:]) + [part[0]], strict=True))

    def on_edge(p, q) -> bool:
        return any(segment_point_at_most(a, b, p, SLIVER_MM)
                   and segment_point_at_most(a, b, q, SLIVER_MM) for a, b in block)  # fmt: skip

    return [on_edge(p, q) for p, q in zip(polygon, list(polygon[1:]) + [polygon[0]], strict=True)]


def centroid(polygon) -> tuple[int, int]:
    """The area centroid, rounded."""
    a = cx = cy = 0
    for (x0, y0), (x1, y1) in zip(polygon, list(polygon[1:]) + [polygon[0]], strict=True):
        cross = x0 * y1 - x1 * y0
        a += cross
        cx += (x0 + x1) * cross
        cy += (y0 + y1) * cross
    return (round(Fraction(cx, 3 * a)), round(Fraction(cy, 3 * a)))


def plan_plaza(lot_id: str, polygon, stream: Stream):
    """A small paved plaza: a fountain, a statue, an obelisk or a big tree in the middle,
    trees towards its corners and two benches facing the middle."""
    c = centroid(polygon)
    kind = PLAZA_FEATURES[stream.fork("feature").weighted_index([w for _, w in PLAZA_FEATURES])][0]
    lot = {"id": lot_id, "use": "plaza", "polygon": [list(p) for p in polygon],
           "feature": {"kind": kind, "point": list(c)}}  # fmt: skip
    edges = list(zip(polygon, list(polygon[1:]) + [polygon[0]], strict=True))

    def inside(p, margin: int) -> bool:
        return contains_point(polygon, p, strict=True) and not any(
            segment_point_within(a, b, p, margin) for a, b in edges
        )

    plants, benches = [], []
    if kind == "tree":
        plants.append(tree(stream.fork("big"), *c))
    corners = sorted(polygon, key=lambda v: (v[0] - c[0]) ** 2 + (v[1] - c[1]) ** 2)[-4:]
    for k, v in enumerate(corners):
        p = ((v[0] + c[0]) // 2, (v[1] + c[1]) // 2)
        if inside(p, 2_000) and (p[0] - c[0]) ** 2 + (p[1] - c[1]) ** 2 > 5_000**2:
            plants.append(tree(stream.fork(f"tree{k}"), *p))
    for dx, heading in ((-3_500, 0), (3_500, 180)):
        p = (c[0] + dx, c[1])
        if inside(p, 1_500) and kind != "tree":
            benches.append([p[0], p[1], heading])
    return lot, plants, benches


WALK_MM = 3_000
"""Walks across a polygonal park."""


def _ray_hit(polygon, start, direction):
    """Where the ray from `start` along `direction` first leaves the polygon."""
    far = (start[0] + direction[0] * 400, start[1] + direction[1] * 400)
    best = None
    for a, b in zip(polygon, list(polygon[1:]) + [polygon[0]], strict=True):
        r = (far[0] - start[0], far[1] - start[1])
        q = (b[0] - a[0], b[1] - a[1])
        den = r[0] * q[1] - r[1] * q[0]
        if den == 0:
            continue
        t = Fraction((a[0] - start[0]) * q[1] - (a[1] - start[1]) * q[0], den)
        u = Fraction((a[0] - start[0]) * r[1] - (a[1] - start[1]) * r[0], den)
        if 0 < t <= 1 and 0 <= u <= 1 and (best is None or t < best):
            best = t
    if best is None:
        return None
    return (
        start[0] + round(best * (far[0] - start[0])),
        start[1] + round(best * (far[1] - start[1])),
    )


def plan_polygon_park(parts, stream: Stream):
    """A park that follows its block: lawn, walks from the middle of its largest part out
    to its edges (three in a triangle, else four, square to its longest edge), an optional
    pond in the middle, trees clear of the walks and benches beside them."""
    main = largest(parts)
    c = centroid(main)
    pond = None
    if stream.fork("pond").chance(*POND_CHANCE):
        candidate = (c[0] - 4_000, c[1] - 3_000, c[0] + 4_000, c[1] + 3_000)
        room = (candidate[0] - 3_000, candidate[1] - 3_000, candidate[2] + 3_000,
                candidate[3] + 3_000)  # fmt: skip
        if polygon_within(main, rect_polygon(room)):
            pond = candidate
    edges = list(zip(main, list(main[1:]) + [main[0]], strict=True))
    a, b = max(edges, key=lambda e: (length(*e), e))
    base = heading_of(b[0] - a[0], b[1] - a[1])
    count = 3 if len(main) == 3 else 4
    walks = []
    for k in range(count):
        heading = (base + 90 + 360 * k // count) % 360
        ux, uy = unit(heading)
        hit = _ray_hit(main, c, (ux * 1_000, uy * 1_000))
        if hit and length(c, hit) > 8_000:
            walks.append([list(c), list(hit)])
    plants, benches = [], []

    def clear(p, margin: int) -> bool:
        if any(segment_point_within(tuple(w[0]), tuple(w[1]), p, margin) for w in walks):
            return False
        return not (pond and pond[0] - margin < p[0] < pond[2] + margin
                    and pond[1] - margin < p[1] < pond[3] + margin)  # fmt: skip

    for k, part in enumerate(parts):
        for plant in scatter_inside(part, 6_500, (2, 3), 2_000, stream.fork(f"q{k}"), (1, 2)):
            if clear((plant[0], plant[1]), 3_000):
                plants.append(plant)
    for start, end in walks:
        sx, sy = start
        ex, ey = end
        mx, my = sx + (ex - sx) * 3 // 5, sy + (ey - sy) * 3 // 5
        heading = heading_of(ex - sx, ey - sy)
        ox, oy = unit((heading + 90) % 360)
        bench = (mx + ox * 2_400 // 1000, my + oy * 2_400 // 1000)
        if contains_point(main, bench, strict=True):
            benches.append([bench[0], bench[1], (heading + 270) % 360])
    park = {"paths": [], "walks": walks, "pond": list(pond) if pond else None, "beds": []}
    return park, plants, benches
