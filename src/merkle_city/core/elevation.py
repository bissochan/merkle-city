"""The city's own hills (docs/plan-format.md, "Elevation").

One city in four stands on uneven ground up to MAX_MM (five storeys) high: `smooth`
rolling hills or `rocky` crags. On a seafront the ground also ends in a sea cliff. The
shape comes from the terrain seed in absolute coordinates, so appending data keeps it.

`site.elevation` is a grid of integer heights over the slab, on the vertices of
`site.relief`; the relief's own hills stand on top of it. Between vertices the surface is
the triangle of the cell's corners, cut along the diagonal from the low to the high corner.

- Water lies at height 0 in a valley (the sea under a cliff is off the grid's land).
- Streets are level across and climb along their centre line; intersections are level.
- Railways, moats, aqueducts, ponds and landmarks get level ground.
- Every lot is a level terrace: `lot["base"]` is the ground at its building's front door.
"""

from math import isqrt
from typing import Any

from merkle_city.core.blocks import scatter_inside
from merkle_city.core.geometry import Rect
from merkle_city.core.lots import SIDES, cut, from_frame
from merkle_city.core.massif import summit
from merkle_city.core.poly import (
    bbox,
    contains_point,
    length,
    point_along,
    polyline_length,
    project,
    segment_point_at_most,
)
from merkle_city.core.relief import STEP_MM, chamfer, flat_grid
from merkle_city.core.river import BANK_MM, plan_lake, point_near, polygon_near, rect_near
from merkle_city.core.rng import Stream
from merkle_city.core.water import PROMENADE_MM, QUAY_MM, Water, sea_side

SLOPES = (("flat", 75), ("smooth", 13), ("rocky", 12))
"""How often a city has each kind of ground: one in four has hills."""
MAX_MM = 76_000
"""The highest the ground may stand, before a rocky city's massif on top of it."""
GRADE = {"smooth": 320, "rocky": 420}
"""Steepest ground (thousandths)."""
STREET_GRADE = {"smooth": 270, "rocky": 310}
"""Steepest climb (thousandths) from one intersection to the next."""
SLOPE_HEIGHT_MM = (58_000, 70_000)
"""A smooth city lies on one long hillside, this much higher at its top than at its foot."""
SLOPE_REACH_MM = 290_000
"""The hillside's length, square to the climb, its middle at the city's centre."""
VALLEY_REACH_MM = 230_000
VALLEY_START_MM = -70_000
"""Over a river or a canal it starts nearer: the bank by the camera stays low."""
SHORE_GRADE = 250
"""Behind a cliff the ground rises from the level promenade no faster than this."""
LOW_SHARE, HIGH_SHARE = 420, 570
"""How far up the hillside (thousandths) the low quarter ends and the high one starts."""
TOWER_FLOORS = 10
TOWER_MAX_FLOORS = 75
MASSIF_BACK_MM = 30_000
CREST_HEIGHT_MM = (15_000, 20_000)
ROCKY_CRESTS = (3, 4)
ROCKY_RADIUS_MM = (76_000, 90_000)
TOP_SHARE = 45
"""How much of a crest's radius is level at the top, in percent."""
ROCKY_HEIGHT_MM = (8_000, 13_000)
CREST_MM = (0, 14_000)
"""The main crest stands this near the city's centre on both axes, in one quarter: the
city's middle, with its tallest buildings, stands on top."""
LAKE_CREST_MM = (15_000, 35_000)
BANK_CREST_MM = 50_000
"""In a river city a hill rises on each bank, its top this far from the water."""
CREST_REACH_MM = 70_000
"""A rocky city's other crests stand within this of the centre on both axes."""
CLIFF_MM = (5_500, 7_500)
CLIFF_CREST_MM = 12_000
"""Behind a cliff, the main crest stands this far inland of the city's centre."""
VALLEY_MM = 8_000
"""Ground this near the river's bank, a canal or a beach promenade stays at height 0."""
CORRIDOR_MM = 14_000
"""Half a street and a cell's diagonal: the ground is level across this much each side."""
STREET_MM = 7_000
"""The ground this near a street's centre line follows it, even beside a level block."""
LEVEL_MM = 8_000
"""Level ground reaches this far around a landmark's block."""
RELAXATIONS = 24


def crest_quarter(terrain_seed: bytes, terrain: str) -> tuple[int, int]:
    """The signs of the x and y of the city's high quarter; away from a lake or the sea."""
    s = Stream(terrain_seed, "elevation").fork("quarter")
    x, y = s.choice((-1, 1)), s.choice((-1, 1))
    if terrain == "seafront":
        side = sea_side(terrain_seed)
        return ({"east": -1, "west": 1}.get(side, x), {"north": -1, "south": 1}.get(side, y))
    if terrain == "lake":
        points = plan_lake(terrain_seed).points
        return tuple(-1 if sum(p[k] for p in points) > 0 else 1 for k in (0, 1))
    return x, y


def camera_corner(terrain_seed: bytes, terrain: str, slopes: str) -> tuple[int, int]:
    """The signs of the x and y of the corner the camera looks from. A smooth city's
    hillside runs across the picture, from its left to its right or back: seen from its foot
    or from its top it would look flat. A rocky city is seen from opposite its crest."""
    x, y = crest_quarter(terrain_seed, terrain)
    if slopes != "smooth":
        return -x, -y
    if terrain == "seafront":
        return (-x, y) if sea_side(terrain_seed) in ("east", "west") else (x, -y)
    flip = Stream(terrain_seed, "elevation").fork("view").choice((-1, 1))
    return x * flip, -y * flip


def view_of_crest(terrain_seed: bytes, terrain: str, slopes: str) -> str:
    x, y = camera_corner(terrain_seed, terrain, slopes)
    return ("north" if y > 0 else "south") + ("east" if x > 0 else "west")


def cliff_height(terrain_seed: bytes) -> int:
    return Stream(terrain_seed, "elevation").fork("cliff").between(*CLIFF_MM)


def _terrain(water: Water) -> str:
    return {"lake": "lake", "sea": "seafront"}.get(water.kind, "")


def _slope(water: Water, cliff: int | None, terrain_seed: bytes) -> list[int]:
    """A smooth city's hillside `[ux, uy, start, reach, height]`: the direction it climbs in
    (thousandths), where along it the climb starts, how long and how high it is."""
    height = Stream(terrain_seed, "elevation").fork("slope").between(*SLOPE_HEIGHT_MM)
    if cliff:
        height -= cliff
    x, y = crest_quarter(terrain_seed, _terrain(water))
    if water.kind in ("river", "canal"):
        return [x * 707, y * 707, VALLEY_START_MM, VALLEY_REACH_MM, height]
    return [x * 707, y * 707, -SLOPE_REACH_MM // 2, SLOPE_REACH_MM, height]


def _shape(kind: str, water: Water, cliff: int | None, terrain_seed: bytes) -> dict[str, Any]:
    """The hills before the streets are laid: one hillside, or crests."""
    if kind == "smooth":
        return {"slope": _slope(water, cliff, terrain_seed), "crests": []}
    return {"slope": None, "crests": _crests(water, cliff, terrain_seed)}


def _inland(water: Water, x: int, y: int) -> int:
    """How far a point lies behind a seafront's promenade."""
    along = {"north": -y, "south": y, "east": -x, "west": x}[water.side]
    return max(0, along + water.sea_start - PROMENADE_MM)


def climb_share(shape: dict[str, Any], x: int, y: int) -> int:
    """How far up a hillside a point lies, in thousandths."""
    ux, uy, start, reach, _ = shape["slope"]
    return min(max(((x * ux + y * uy) // 1_000 - start) * 1_000 // reach, 0), 1_000)


def massif_spot(water: Water, cliff: int | None, terrain_seed: bytes) -> tuple[int, int]:
    """Where a rocky city's massif should stand: just behind the city's middle as the
    camera sees it."""
    x, y = camera_side(water, cliff, terrain_seed)
    return -x * MASSIF_BACK_MM, -y * MASSIF_BACK_MM


def skyline(kind: str, centres: dict[int, tuple[int, int]], water: Water, cliff: int | None,
            terrain_seed: bytes) -> tuple[frozenset, frozenset]:  # fmt: skip
    """The blocks at the foot of a hillside, which stay low, and those near its top, where
    the towers rise, by block index. `centres` holds every block's middle."""
    if kind != "smooth":
        return frozenset(), frozenset()
    shape = _shape(kind, water, cliff, terrain_seed)
    share = {k: climb_share(shape, *p) for k, p in centres.items()}
    return (frozenset(k for k, v in share.items() if v < LOW_SHARE),
            frozenset(k for k, v in share.items() if v > HIGH_SHARE))  # fmt: skip


def raise_towers(blocks: list[dict], high: frozenset) -> None:
    """Make the tall buildings of the `high` blocks half as tall again."""
    for lot in (lot for b in blocks if b["index"] in high for lot in b["lots"]):
        b = lot.get("building")
        if not b or b["floors"] < TOWER_FLOORS:
            continue
        old, unit = b["floors"], b["floor_height"]
        new = max(old, min(old * 3 // 2, TOWER_MAX_FLOORS))
        if any(z % unit for tier in b["tiers"] for z in tier["z"]):
            continue
        for tier in b["tiers"]:
            z0, z1 = (z // unit * new // old for z in tier["z"])
            tier["z"], tier["floors"] = [z0 * unit, z1 * unit], z1 - z0
        b["floors"] = new


def _main_crests(water: Water, cliff: int | None, terrain_seed: bytes) -> list[tuple[int, int]]:
    """Where the city's main tops stand: in its middle; one on each bank of a river or a
    canal; a little inland of a cliff; off a lake."""
    s = Stream(terrain_seed, "elevation").fork("crests").fork("main")
    quarter = crest_quarter(terrain_seed, _terrain(water))
    along = s.between(-CREST_REACH_MM // 3, CREST_REACH_MM // 3)
    if cliff:
        return [{"north": (along, -CLIFF_CREST_MM), "south": (along, CLIFF_CREST_MM),
                 "east": (-CLIFF_CREST_MM, along),
                 "west": (CLIFF_CREST_MM, along)}[water.side]]  # fmt: skip
    if water.kind == "canal":
        x0, y0, x1, y1 = water.rects[0]
        gap = BANK_CREST_MM + QUAY_MM
        # The canal runs along its longer side.
        if x1 - x0 > y1 - y0:
            return [(along, y0 - gap), (-along, y1 + gap)]
        return [(x0 - gap, along), (x1 + gap, -along)]
    river = water.river
    if river and not river.closed:
        tops = []
        for side in (-1, 1):
            t = side * along
            k = 0 if river.flow == "x" else 1
            across = min(river.points, key=lambda p, t=t, k=k: abs(p[k] - t))[1 - k]
            c = across + side * (river.half + BANK_CREST_MM)
            tops.append((t, c) if river.flow == "x" else (c, t))
        return tops
    if river:
        a, b = s.between(*LAKE_CREST_MM), s.between(*LAKE_CREST_MM)
        spots = [(i * a, j * b) for i in (-1, 1) for j in (-1, 1)]
        return [max(spots, key=lambda p: min((p[0] - x) ** 2 + (p[1] - y) ** 2
                                             for x, y in river.points))]  # fmt: skip
    return [(quarter[0] * s.between(*CREST_MM), quarter[1] * s.between(*CREST_MM))]


def _crests(water: Water, cliff: int | None, terrain_seed: bytes) -> list[list[int]]:
    """`[x, y, radius, height]`, the main ones first and lower ones around."""
    stream = Stream(terrain_seed, "elevation").fork("crests")
    crests = []
    for k, (x, y) in enumerate(_main_crests(water, cliff, terrain_seed)):
        s = stream.fork(f"main/{k}")
        crests.append([x, y, s.between(*ROCKY_RADIUS_MM), s.between(*CREST_HEIGHT_MM)])
    for k in range(stream.fork("count").between(*ROCKY_CRESTS)):
        s = stream.fork(str(k))
        crests.append([s.between(-CREST_REACH_MM, CREST_REACH_MM),
                       s.between(-CREST_REACH_MM, CREST_REACH_MM),
                       s.between(*ROCKY_RADIUS_MM) // 2, s.between(*ROCKY_HEIGHT_MM)])  # fmt: skip
    return crests


def peak_corner(kind: str, water: Water, cliff: int | None,
                terrain_seed: bytes) -> tuple[int, int] | None:  # fmt: skip
    """The signs of the slab's corner a rocky city's mountain stands on, away from the
    camera; inland of a cliff."""
    if kind != "rocky":
        return None
    x, y = crest_quarter(terrain_seed, _terrain(water))
    if cliff:
        x = {"east": -1, "west": 1}.get(water.side, x)
        y = {"north": -1, "south": 1}.get(water.side, y)
    return x, y


def _raw(shape: dict[str, Any], x: int, y: int) -> int:
    """A hillside easing in and out, or a tableland round every crest, wide enough for a
    block and its streets, and an even scarp."""
    if shape["slope"]:
        t = climb_share(shape, x, y)
        # Halfway between an even ramp and an S-curve.
        return shape["slope"][4] * (t + t * t * (3_000 - 2 * t) // 1_000_000) // 2_000
    best = 0
    for cx, cy, radius, top in shape["crests"]:
        flat = radius * TOP_SHARE // 100
        d = isqrt((x - cx) ** 2 + (y - cy) ** 2)
        if d < radius:
            t = min(1_000, (radius - d) * 1_000 // (radius - flat))
            best = max(best, top * t // 1_000)
    return best


def _hill(shape: dict[str, Any], water: Water, cliff: int | None, x: int, y: int) -> int:
    """`_raw`, a hillside behind a cliff rising no faster than it may from the shore."""
    z = _raw(shape, x, y)
    if cliff and shape["slope"]:
        z = min(z, _inland(water, x, y) * SHORE_GRADE // 1_000)
    return z


def _limit(h: list[list[int]], grade: int) -> None:
    """Lower whatever is steeper than `grade` thousandths, by two chamfer sweeps."""
    ny, nx = len(h), len(h[0])
    side, slant = STEP_MM * grade // 1000, STEP_MM * grade * 4 // 3000
    sweeps = ((range(ny), range(nx), -1), (range(ny - 1, -1, -1), range(nx - 1, -1, -1), 1))
    for rows, columns, d in sweeps:
        for j in rows:
            for i in columns:
                v = h[j][i]
                if 0 <= i + d < nx:
                    v = min(v, h[j][i + d] + side)
                if 0 <= j + d < ny:
                    v = min(v, h[j + d][i] + side)
                    if i > 0:
                        v = min(v, h[j + d][i - 1] + slant)
                    if i < nx - 1:
                        v = min(v, h[j + d][i + 1] + slant)
                h[j][i] = v


def height_on(grid: dict[str, Any], x: int, y: int) -> int:
    """Height (mm, rounded down) of the triangulated grid at a point, clamped to it."""
    step, (ox, oy), h = grid["step"], grid["origin"], grid["heights"]
    i = min(max((x - ox) // step, 0), len(h[0]) - 2)
    j = min(max((y - oy) // step, 0), len(h) - 2)
    fx = min(max(x - ox - i * step, 0), step)
    fy = min(max(y - oy - j * step, 0), step)
    a, c = h[j][i], h[j + 1][i + 1]
    if fx >= fy:
        b = h[j][i + 1]
        return (a * (step - fx) + b * (fx - fy) + c * fy) // step
    b = h[j + 1][i]
    return (a * (step - fy) + b * (fy - fx) + c * fx) // step


def _cells(site: Rect, box: Rect, nx: int, ny: int):
    """Grid vertices `(i, j, x, y)` inside a box."""
    x0, y0 = site[:2]
    for j in range(max(0, -((y0 - box[1]) // STEP_MM)), min(ny - 1, (box[3] - y0) // STEP_MM) + 1):
        for i in range(max(0, -((x0 - box[0]) // STEP_MM)),
                       min(nx - 1, (box[2] - x0) // STEP_MM) + 1):  # fmt: skip
            yield i, j, x0 + i * STEP_MM, y0 + j * STEP_MM


def _grown(r, m: int) -> Rect:
    return (r[0] - m, r[1] - m, r[2] + m, r[3] + m)


def valley_rects(water: Water, site: dict[str, Any], cliff: int | None) -> list[Rect]:
    """Water and shores at height 0, besides the river: the canal, or a beach."""
    if water.kind == "canal":
        return [_grown(r, QUAY_MM) for r in water.rects]
    if water.kind == "sea" and not cliff:
        return [tuple(r) for r in site["water"] + site["promenade"]]
    return []


def _level_blocks(blocks: list[dict]) -> list[Rect]:
    """Blocks drawn as one piece, on level ground."""
    found = []
    for b in blocks:
        whole = b["kind"] in ("landmark", "mountain", "massif") or b.get("shacks") or (
            b["kind"] == "park" and b["park"].get("houses"))  # fmt: skip
        if whole:
            found.append(_grown(bbox([p for part in b["polygons"] for p in part]), LEVEL_MM))
        elif b["kind"] == "park" and b["park"]["pond"]:
            found.append(_grown(b["park"]["pond"], 6_000))
    return found


def plan_elevation(kind: str, water: Water, site: dict[str, Any], streets: list[dict],
                   intersections: list[dict], blocks: list[dict], level: list[Rect],
                   terrain_seed: bytes, cliff: int | None) -> dict[str, Any]:  # fmt: skip
    """The height grid. `level` lists countryside works that need level ground."""
    rect: Rect = tuple(site["rect"])
    x0, y0, x1, y1 = rect
    nx, ny = (x1 - x0) // STEP_MM + 2, (y1 - y0) // STEP_MM + 2
    grade = GRADE[kind]
    shape = _shape(kind, water, cliff, terrain_seed)
    low = cliff or 0  # behind a cliff the hills stand on the plateau
    h = [[low + _hill(shape, water, cliff, x0 + i * STEP_MM, y0 + j * STEP_MM)
          for i in range(nx)] for j in range(ny)]  # fmt: skip
    grid = {"step": STEP_MM, "origin": [x0, y0], **shape, "cliff": cliff, "heights": h}

    valley = flat_grid(rect, valley_rects(water, site, cliff), water.river, VALLEY_MM)
    # The highest the ground may stand this near the water.
    dry = not any(map(any, valley))
    away = chamfer(valley)

    def rising(slope: int) -> list[list[int]]:
        return [[MAX_MM if dry else d * STEP_MM * slope // 3000 for d in row] for row in away]

    cap, street_cap = rising(grade), rising(STREET_GRADE[kind])
    for j in range(ny):
        for i in range(nx):
            h[j][i] = min(h[j][i], cap[j][i])
    _limit(h, grade)

    def flatten(r: Rect, value: int) -> None:
        """Level `r` at `value`, the ground around it sloping away at most at `grade`,
        or lower if it lies near the water."""
        value = min([value] + [cap[j][i] for i, j, _, _ in _cells(rect, r, nx, ny)])
        reach = MAX_MM * 1000 // grade + STEP_MM
        for i, j, x, y in _cells(rect, _grown(r, reach), nx, ny):
            d = isqrt(max(r[0] - x, 0, x - r[2]) ** 2 + max(r[1] - y, 0, y - r[3]) ** 2)
            slack = d * grade // 1000
            h[j][i] = min(max(h[j][i], value - slack), value + slack, cap[j][i])

    # A margin of a cell's diagonal keeps the interpolated surface level up to the edge.
    fixed = [[v for v in row] for row in valley]
    pieces = [_grown(r, 6_000) for r in level]
    pieces += _level_blocks(blocks)
    for r in pieces:
        flatten(r, height_on(grid, (r[0] + r[2]) // 2, (r[1] + r[3]) // 2))
    if cliff:
        shore = bbox([p for r in site["promenade"] + site["water"]
                      for p in ((r[0], r[1]), (r[2], r[3]))])  # fmt: skip
        flatten(_grown(shore, 6_000), cliff)
        for i, j, _, _ in _cells(rect, _grown(shore, 6_000), nx, ny):
            fixed[j][i] = True
    # The water and the shore never move; a level block gives way to the streets.
    firm = [row[:] for row in fixed]
    for r in pieces:
        for i, j, _, _ in _cells(rect, r, nx, ny):
            fixed[j][i] = True

    # Streets: level across, and between two level intersections along.
    levels = {}
    for n in intersections:
        polygon = [tuple(p) for p in n["polygon"]]
        # No higher than the water allows, or than a level block reaching into it.
        near = [h[j][i] if firm[j][i] else min(street_cap[j][i], h[j][i] if fixed[j][i] else MAX_MM)
                for i, j, x, y in _cells(rect, bbox(polygon), nx, ny)
                if contains_point(polygon, (x, y))]  # fmt: skip
        levels[n["id"]] = min([height_on(grid, *n["point"]), *near])
    climbs = [(s["from"], s["to"], polyline_length([tuple(p) for p in s["points"]])
               * STREET_GRADE[kind] // 1000) for s in streets]  # fmt: skip
    # Where a short street would be too steep, its higher end comes down.
    changed = True
    while changed:
        changed = False
        for a, b, climb in climbs:
            for high, low_end in ((a, b), (b, a)):
                if levels[high] > levels[low_end] + climb:
                    levels[high] = levels[low_end] + climb
                    changed = True
    nearest: dict[tuple[int, int], tuple[int, int]] = {}
    for s in streets:
        points = [tuple(p) for p in s["points"]]
        total = polyline_length(points)
        for i, j, x, y in _cells(rect, _grown(bbox(points), CORRIDOR_MM), nx, ny):
            if not any(segment_point_at_most(a, b, (x, y), CORRIDOR_MM)
                       for a, b in zip(points, points[1:], strict=False)):  # fmt: skip
                continue
            u = project(points, (x, y))
            (px, py), _ = point_along(points, u)
            d = length((px, py), (x, y))
            if (i, j) in nearest and nearest[i, j][0] <= d:
                continue
            # An even climb between the two intersections, down to the water between them.
            z = (levels[s["from"]] * (total - u) + levels[s["to"]] * u) // total
            nearest[i, j] = (d, min(z, street_cap[j][i]))
    for n in intersections:
        polygon = [tuple(p) for p in n["polygon"]]
        for i, j, x, y in _cells(rect, bbox(polygon), nx, ny):
            if contains_point(polygon, (x, y)):
                nearest[i, j] = (0, levels[n["id"]])
    for (i, j), (d, value) in nearest.items():
        if not fixed[j][i] or (d <= STREET_MM and not firm[j][i]):
            h[j][i] = value
            fixed[j][i] = True

    # Beyond the streets the ground meets them no steeper than it may be anywhere.
    far = 10 * MAX_MM
    above = [[h[j][i] if fixed[j][i] else far for i in range(nx)] for j in range(ny)]
    below = [[-h[j][i] if fixed[j][i] else far for i in range(nx)] for j in range(ny)]
    _limit(above, grade)
    _limit(below, grade)
    for j in range(ny):
        for i in range(nx):
            if not fixed[j][i]:
                h[j][i] = min(max(h[j][i], -below[j][i]), above[j][i], cap[j][i])

    # Inside the blocks the ground settles between the streets around them.
    city = bbox([p for s in streets for p in s["polygon"]] + [p for n in intersections
                                                              for p in n["polygon"]])  # fmt: skip
    loose = [(i, j) for i, j, _, _ in _cells(rect, city, nx, ny)
             if not fixed[j][i] and 0 < i < nx - 1 and 0 < j < ny - 1]  # fmt: skip
    for _ in range(RELAXATIONS):
        for i, j in loose:
            h[j][i] = (h[j][i - 1] + h[j][i + 1] + h[j - 1][i] + h[j + 1][i]) // 4
    return grid


def _door(lot: dict[str, Any]) -> tuple[int, int]:
    """The middle of the building's first front, or of the lot."""
    b = lot.get("building")
    if b and b["fronts"] and b["fronts"][0] in SIDES and "rect" in b["tiers"][0]:
        x0, y0, x1, y1 = b["tiers"][0]["rect"]
        mx, my = (x0 + x1) // 2, (y0 + y1) // 2
        p = {"s": (mx, y0), "n": (mx, y1), "e": (x1, my), "w": (x0, my)}[b["fronts"][0]]
        return from_frame(tuple(b["frame"]["origin"]), b["frame"]["heading"], p)
    n = len(lot["polygon"])
    return sum(p[0] for p in lot["polygon"]) // n, sum(p[1] for p in lot["polygon"]) // n


def set_bases(grid: dict[str, Any] | None, blocks: list[dict], landmarks: list[dict],
              water: Water, massif: dict[str, Any] | None = None) -> None:  # fmt: skip
    """The level of every lot's terrace and of every landmark, 0 in a flat city."""
    if massif:
        r = bbox(next(b for b in blocks if b["index"] == massif["blocks"][0])["polygons"][0])
        # High enough over the streets that run through it, wherever they climb.
        massif["base"] = max(height_on(grid, (r[0] + r[2]) // 2, (r[1] + r[3]) // 2),
                             *(height_on(grid, *p) - 500 for t in massif["tunnels"]
                               for p in t["points"]), 0)  # fmt: skip
    for b in blocks:
        top = []
        if b["kind"] == "massif":
            top = [lot["id"] for lot in summit(b["lots"])]
        for lot in b["lots"]:
            if b["kind"] == "massif" and (lot["use"] == "rock" or lot["id"] in top):
                lot["base"] = massif["base"] + (massif["height"] if lot["id"] in top else 0)
                continue
            polygon = tuple(tuple(p) for p in lot["polygon"])
            low = grid is None or (water.river
                                   and polygon_near(water.river, polygon, BANK_MM))  # fmt: skip
            lot["base"] = 0 if low else height_on(grid, *_door(lot))
            if lot["use"] == "hillside":
                # From the street below to the one above, in even steps.
                steps, ends = lot["terraces"], lot["stairs"]
                z = [0 if low else height_on(grid, *p) for p in ends] or [lot["base"]] * 2
                if z[0] > z[1]:
                    # The streets around it turned the slope the other way.
                    z.reverse()
                    steps.reverse()
                    ends.reverse()
                for k, step in enumerate(steps):
                    step[0] = z[0] + (z[1] - z[0]) * k // max(1, len(steps) - 1)
    for lm in landmarks:
        r = lm["rect"]
        lm["base"] = (0 if grid is None or lm["kind"] == "lighthouse"
                      else height_on(grid, (r[0] + r[2]) // 2, (r[1] + r[3]) // 2))  # fmt: skip


def raise_attached(blocks: list[dict], holograms, corporate, skybridges) -> None:
    """Holograms, corporate rings and skybridges follow the terraces they stand on."""
    lots = [lot for b in blocks for lot in b["lots"]]
    base = {lot["id"]: lot["base"] for lot in lots}
    for item in holograms + corporate:
        item["z"] += base[item["lot"]]
    for bridge in skybridges:
        ends = [lot["base"] for p in (tuple(bridge[:2]), tuple(bridge[2:4])) for lot in lots
                if contains_point([tuple(q) for q in lot["polygon"]], p)]  # fmt: skip
        bridge[4] += min(ends, default=0)


OUTCROPS = (90, 130)
OUTCROP_RADIUS_MM = (1_200, 3_600)
PARK_OUTCROPS = (2, 4)
HILLSIDE_ROCKS = 14


def plan_outcrops(site: dict[str, Any], keep_off: list[Rect], blocks: list[dict], benches,
                  water: Water, terrain_seed: bytes) -> list[list[int]]:  # fmt: skip
    """Bare rocks `[x, y, radius, height]` on rocky ground: the countryside and the parks."""
    stream = Stream(terrain_seed, "elevation").fork("outcrops")
    x0, y0, x1, y1 = site["rect"]
    wet = [tuple(r) for r in site["water"] + site["promenade"]]
    out: list[list[int]] = []

    def rock(s: Stream, x: int, y: int) -> None:
        r = s.between(*OUTCROP_RADIUS_MM)
        reach = r + 1_500
        box = (x - reach, y - reach, x + reach, y + reach)
        if water.river and rect_near(water.river, box, BANK_MM):
            return
        if any((x - a) ** 2 + (y - b) ** 2 < (r + c + 1_000) ** 2 for a, b, c, _ in out):
            return
        out.append([x, y, r, r * s.between(80, 170) // 100])

    def off(x: int, y: int, m: int, rects) -> bool:
        return not any(a - m < x < c + m and b - m < y < d + m for a, b, c, d in rects)

    m = OUTCROP_RADIUS_MM[1] + 1_500
    for k in range(stream.fork("count").between(*OUTCROPS)):
        s = stream.fork(str(k))
        x, y = s.between(x0 + m, x1 - m), s.between(y0 + m, y1 - m)
        if off(x, y, m, keep_off + wet):
            rock(s, x, y)
    for lot in (lot for b in blocks for lot in b["lots"] if lot["use"] == "hillside"):
        polygon = [tuple(p) for p in lot["polygon"]]
        r = bbox(polygon)
        for k in range(HILLSIDE_ROCKS):
            s = stream.fork(f"{lot['id']}/{k}")
            x, y = s.between(r[0], r[2]), s.between(r[1], r[3])
            if any(not contains_point(polygon, (x + i * m, y + j * m))
                   for i in (-1, 1) for j in (-1, 1)):  # fmt: skip
                continue
            if lot["stairs"] and segment_point_at_most(*map(tuple, lot["stairs"]), (x, y), m):
                continue
            rock(s, x, y)
    for b in blocks:
        if b["kind"] != "park" or b["park"].get("houses"):
            continue
        pond = [b["park"]["pond"]] if b["park"]["pond"] else []
        paths = [tuple(p) for p in b["park"]["paths"] + b["park"]["beds"]]
        for k in range(stream.fork(f"park{b['index']}").between(*PARK_OUTCROPS)):
            s = stream.fork(f"park{b['index']}/{k}")
            polygon = [tuple(p) for p in s.choice(b["polygons"])]
            r = bbox(polygon)
            x, y = s.between(r[0], r[2]), s.between(r[1], r[3])
            box = _grown((x, y, x, y), m)
            corners = ((box[0], box[1]), (box[2], box[1]), (box[2], box[3]), (box[0], box[3]))
            walks = b["park"].get("walks", [])
            if (all(contains_point(polygon, p) for p in corners) and off(x, y, m, pond + paths)
                    and not any(segment_point_at_most(tuple(p), tuple(q), (x, y), m)
                                for p, q in walks)
                    and not any((x - v[0]) ** 2 + (y - v[1]) ** 2 < m * m
                                for v in benches)):  # fmt: skip
                rock(s, x, y)
    return out


HILLSIDE_DROP_MM = 4_000
"""A lot that falls more than this towards the camera is left open."""
STAIR_STEP_MM = 500
STEP_RISE_MM = 5_000
CLIFF_SHARE = 68
"""A rocky lot's cliff stands this far up it, in percent, so that what is built at its foot
does not hide it."""


def camera_side(water: Water, cliff: int | None, terrain_seed: bytes,
                kind: str = "rocky") -> tuple[int, int]:  # fmt: skip
    """The direction a slope faces when the picture shows it."""
    if kind == "smooth":
        return camera_corner(terrain_seed, _terrain(water), kind)
    if cliff:
        return {"north": (0, 1), "south": (0, -1), "east": (1, 0), "west": (-1, 0)}[water.side]
    x, y = crest_quarter(terrain_seed, _terrain(water))
    return -x, -y


def open_hillsides(entry: dict[str, Any], plants: list, benches: list, kind: str, water: Water,
                   cliff: int | None, terrain_seed: bytes) -> tuple[list, list]:  # fmt: skip
    """Leave the steepest lots of a block unbuilt where the hill faces the camera, so that it
    shows between the houses at its foot and those on its top: grass or rock, trees, and
    stairs. A third of the houses in a block of several lots stay. Returns the block's plants
    and benches. It looks only at the crests, so appended data never changes it."""
    if entry["kind"] != "buildings":
        return plants, benches
    shape = _shape(kind, water, cliff, terrain_seed)
    low = cliff or 0

    def rough(x: int, y: int) -> int:
        z = low + _hill(shape, water, cliff, x, y)
        if water.river:
            reach = min(isqrt((x - a) ** 2 + (y - b) ** 2) for a, b in water.river.points)
            z = min(z, max(0, reach - water.river.half - VALLEY_MM) * GRADE[kind] // 1000)
        return z

    fx, fy = camera_side(water, cliff, terrain_seed, kind)
    steep = []
    for lot in entry["lots"]:
        polygon = [tuple(p) for p in lot["polygon"]]
        n = len(polygon)
        cx, cy = sum(p[0] for p in polygon) // n, sum(p[1] for p in polygon) // n
        heights = [rough(*p) for p in polygon]
        drop = max(heights) - min(heights)
        m = 6_000
        gx, gy = rough(cx + m, cy) - rough(cx - m, cy), rough(cx, cy + m) - rough(cx, cy - m)
        if kind == "smooth":
            # The hillside runs across the picture: cut the lot along the axis it climbs
            # away from the camera, or its walls would be seen edge on.
            gx, gy = (gx if gx * fx < 0 else 0), (gy if gy * fy < 0 else 0)
        if lot["use"] != "plaza" and drop > HILLSIDE_DROP_MM and gx * fx + gy * fy < 0:
            steep.append((drop, lot, (cx, cy), (gx, gy)))
    steep.sort(key=lambda item: (-item[0], item[1]["id"]))
    built = sum(lot["use"] == "build" for lot in entry["lots"])
    # A whole hillside city faces the camera: one open lot a block is enough there.
    kept = built - built // 3 if kind == "smooth" else (built + 2) // 3
    for drop, lot, centre, (gx, gy) in steep:
        if lot["use"] == "build":
            if built <= kept and len(entry["lots"]) > 1:
                continue
            built -= 1
        polygon = [tuple(p) for p in lot["polygon"]]
        stairs = []
        size = max(1, isqrt(gx * gx + gy * gy))
        if contains_point(polygon, centre, strict=True):
            for sign in (-1, 1):
                k = 0
                while contains_point(polygon, _along(centre, gx, gy, size, sign * (k + 1)),
                                     strict=True):  # fmt: skip
                    k += 1
                stairs.append(list(_along(centre, gx, gy, size, sign * k)))
        lot.pop("building", None)
        lot["use"] = "hillside"
        lot["stairs"] = stairs
        lot["terraces"] = [[0, piece] for piece in _steps(polygon, stairs, drop, kind)]
        spacing = 8_000
        s = Stream(terrain_seed, "hillside").fork(lot["id"])
        trees = scatter_inside(polygon, spacing, (1, 2), 1_800, s, (1, 2))
        if water.river:
            trees = [t for t in trees if not point_near(water.river, (t[0], t[1]), BANK_MM)]
        if stairs:
            a, b = map(tuple, stairs)
            trees = [t for t in trees if a == b
                     or not segment_point_at_most(a, b, (t[0], t[1]), 3_000)]  # fmt: skip
        plants = [p for p in plants if not contains_point(polygon, (p[0], p[1]))] + trees
        benches = [b for b in benches if not contains_point(polygon, (b[0], b[1]))]
    return plants, benches


def _steps(polygon: list, stairs: list, drop: int, kind: str) -> list[list[list[int]]]:
    """The lot cut across its stairs into even strips, the lowest first: two on rocky ground,
    with a cliff between them, and one for every storey or so on smooth ground."""
    if not stairs or stairs[0] == stairs[1]:
        return [[list(p) for p in polygon]]
    (ax, ay), (bx, by) = stairs
    count = 2 if kind == "rocky" else max(2, min(3, 1 + (drop + 2_000) // STEP_RISE_MM))
    rest, found = tuple(polygon), []
    for k in range(1, count):
        share = CLIFF_SHARE if kind == "rocky" else 100 * k // count
        m = (ax + (bx - ax) * share // 100, ay + (by - ay) * share // 100)
        pieces = cut(rest, m, (ay - by, bx - ax))
        if not pieces:
            continue
        # The line runs square to the climb, so the lower piece lies on its left.
        lower, rest = pieces
        found.append(lower)
    return [[list(p) for p in piece] for piece in [*found, rest]]


def _along(p: tuple[int, int], gx: int, gy: int, size: int, k: int) -> tuple[int, int]:
    return p[0] + gx * STAIR_STEP_MM * k // size, p[1] + gy * STAIR_STEP_MM * k // size
