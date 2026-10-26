"""The countryside around the city: roads out to the slab's edge, a railway with a
station, striped fields, orchards and dense woods.

All of it comes from the terrain seed, so appending data keeps it, except where a
new block takes the ground. The railway runs along one side of the city that does
not face the sea, from edge to edge of the slab (or up to the promenade), with a
station and a platform between the tracks and the city; it bridges the river and
the canal. Fields, orchards and woods are rectangles carved out of countryside
pieces, clear of the railway, the river's bank and each other.
"""

from fractions import Fraction
from math import isqrt
from typing import Any

from merkle_city.core.geometry import Rect, intersection, overlaps
from merkle_city.core.greenery import scatter
from merkle_city.core.poly import (
    bbox,
    point_along,
    polygon_within,
    polygons_overlap,
    polyline_length,
    project,
    rect_polygon,
    strip_polygon,
    toward,
)
from merkle_city.core.props import plan_lane
from merkle_city.core.river import BANK_MM, crossings, crossings_along, rect_near
from merkle_city.core.rng import Stream
from merkle_city.core.streets import along
from merkle_city.core.water import SIDES, Water

RAILWAY_CHANCE = (3, 4)
STATION_GAP_MM = 1_000
STATION_DEPTH_MM = 5_000
PLATFORM_MM = 3_000
RAIL_MM = 8_000
"""Two tracks on a ballast bed, from the platform outwards."""
TRACKS_MM = (2_000, 6_000)
"""Track centre lines, from the bed's edge on the city side (`city_edge`)."""
STATION_MM = 20_000
PLATFORM_LENGTH_MM = 44_000
STATION_OFFSETS_MM = (0, 40_000, -40_000, 80_000, -80_000)
COUNTRY_MARGIN_MM = 4_000
"""Countryside kept between the railway and the slab's edge."""
TRAIN = (2, 3)
TRAIN_CARS = (2, 4)
CAR_MM = 14_000
CROPS = 4
"""Crop colours the builder knows (wheat, greens, lavender, sunflowers...)."""
FIELDS = (2, 4)
ORCHARDS = (1, 2)
WOODS = (1, 3)
FIELD_MM = ((18_000, 40_000), (14_000, 30_000))
WOOD_MM = ((16_000, 36_000), (16_000, 30_000))
PLOT_GAP_MM = 3_000
WOOD_SPACING_MM = 3_200
WOOD_KEEP = (9, 10)


COUNTRY_ROAD_MM = 8_000
"""A country road: a 6 m carriageway between two 1 m shoulders."""
COUNTRY_CARRIAGEWAY_MM = 6_000
COUNTRY_LANES_MM = (-1_500, 1_500)
COUNTRY_ROADS = (1, 2)
RAY_ROADS = (3, 5)
"""Rays of a radial city carried on as country roads."""
RAY_START_MM = 8_000
"""A ray's road starts this far out from its outer intersection's middle."""
ROAD_BOX_MM = 6_000
ROAD_MIN_MM = 8_000
EDGE_REACH_MM = 12_000
"""Intersections this close to the city's edge may send a road out."""
"""Roads leaving the city on each side that does not face the sea."""
MAX_BRIDGE_MM = 32_000
"""A road that would run along the river for longer than this is not built."""


def plan_country_roads(
    site: Rect, intersections: list[dict], ground: list[Rect], water: Water, terrain_seed: bytes,
    city=(), rays=None,
) -> list[dict[str, Any]]:  # fmt: skip
    """Roads out to the slab's edge, clear of the city's pieces (`city`): one or two on
    every side that does not face the sea, each straight out from the middle of an
    intersection near the city's edge, or, given `rays` (a radial city: its outer
    intersections and the directions of its rays), some of the rays carried on out.
    They bridge the river and the canal where they cross them."""
    stream = Stream(terrain_seed, "country-roads")
    roads: list[dict[str, Any]] = []
    if rays is not None:
        s = stream.fork("rays")
        wanted = s.fork("count").between(*RAY_ROADS)
        for node, direction in s.fork("order").shuffled(sorted(rays.items())):
            if len(roads) == wanted:
                break
            corner = next(x for x in intersections if x["id"] == node)
            if corner["bridge"]:
                continue
            centre = tuple(corner["point"])
            # Start where the intersection ends along the ray.
            norm = isqrt(direction[0] ** 2 + direction[1] ** 2)
            reach = max(((v[0] - centre[0]) * direction[0] + (v[1] - centre[1]) * direction[1])
                        // norm for v in corner["polygon"])  # fmt: skip
            start = _ahead(centre, direction, max(reach + 1, RAY_START_MM))
            end = _exit(site, start, direction)
            # A slanting road's square end would poke out of the slab: draw it back.
            half = COUNTRY_ROAD_MM // 2
            while end is not None and not polygon_within(
                rect_polygon(site), strip_polygon((start, end), -half, half)
            ):
                end = toward(end, start, 1_000)
                if polyline_length((start, end)) < ROAD_MIN_MM:
                    end = None
            if end is None:
                continue
            road = _road(_compass(direction), node, start, end, None, water, city,
                         s.fork(node))  # fmt: skip
            if road:
                roads.append(road)
        return roads
    for side in SIDES:
        if side == water.side:
            continue
        along_x = side in ("east", "west")
        edge = {
            "north": max(r[3] for r in ground),
            "south": min(r[1] for r in ground),
            "east": max(r[2] for r in ground),
            "west": min(r[0] for r in ground),
        }[side]
        index = {"north": 3, "south": 1, "east": 2, "west": 0}[side]
        corners = [x for x in intersections
                   if abs(bbox(x["polygon"])[index] - edge) <= EDGE_REACH_MM
                   and not x["bridge"]]  # fmt: skip
        s = stream.fork(side)
        wanted = s.fork("count").between(*COUNTRY_ROADS)
        for corner in s.fork("order").shuffled(corners):
            if sum(1 for r in roads if r["side"] == side) == wanted:
                break
            start = bbox(corner["polygon"])[index]
            centre = corner["point"][1] if along_x else corner["point"][0]
            far = {"north": site[3], "south": site[1], "east": site[2], "west": site[0]}[side]
            if abs(far - start) < 4_000:
                continue
            a, b = ((start, centre), (far, centre)) if along_x else ((centre, start), (centre, far))
            road = _road(side, corner["id"], a, b, "x" if along_x else "y", water, city,
                         s.fork(f"lane/{centre}"))  # fmt: skip
            if road:
                roads.append(road)
    return roads


def _road(side: str, node: str, a, b, axis, water: Water, city, s: Stream) -> dict | None:
    """A road from a to b: its outline, bridges (mm along it) and traffic; None if it
    would run along the river, reach the promenade or cross the city."""
    points = (tuple(a), tuple(b))
    half = COUNTRY_ROAD_MM // 2
    outline = strip_polygon(points, -half, half)
    if water.promenade and polygons_overlap(outline, rect_polygon(water.promenade)):
        return None
    if any(polygons_overlap(outline, piece) for piece in city):
        return None
    bridges = crossings_along(water.river, points, outline, 3_000) if water.river else []
    if sum(e - f for f, e in bridges) > MAX_BRIDGE_MM:
        return None
    length = polyline_length(points)
    for w in water.rects if water.kind == "canal" else ():
        if cut := intersection(bbox(outline), w):
            ends = [project(points, c) for c in rect_polygon(cut)]
            bridges.append([max(0, min(ends) - 3_000), min(length, max(ends) + 3_000)])
    place, heading = along(points)
    vehicles = []
    for lane, offset in enumerate(COUNTRY_LANES_MM):
        forward = offset < 0  # right-hand traffic, as on the city streets

        def lane_point(d, o=offset):
            return place(d, o)

        def lane_heading(d, ahead=forward):
            return heading(d) if ahead else (heading(d) + 180) % 360

        for car in plan_lane(0, length, lane_point, lane_heading, 1, s.fork(f"lane{lane}")):
            d = project(points, (car[0], car[1]))
            if not any(f - 6_000 <= d <= e + 6_000 for f, e in bridges):
                vehicles.append(car)
    return {"side": side, "axis": axis, "from": node, "points": [list(a), list(b)],
            "polygon": [list(p) for p in outline], "rect": list(bbox(outline)),
            "bridges": bridges, "vehicles": vehicles}  # fmt: skip


def road_boxes(road: dict) -> list[Rect]:
    """Rectangles that cover a road: itself when it runs along an axis, else short pieces
    of it (for the relief, farmland and boats to keep clear of)."""
    if road["axis"]:
        return [tuple(road["rect"])]
    points = [tuple(p) for p in road["points"]]
    length = polyline_length(points)
    half = COUNTRY_ROAD_MM // 2
    boxes = []
    for d in range(0, length, ROAD_BOX_MM):
        piece = (point_along(points, d)[0], point_along(points, min(length, d + ROAD_BOX_MM))[0])
        boxes.append(bbox(strip_polygon(piece, -half, half)))
    return boxes


def _ahead(p, direction, distance: int):
    return toward(p, (p[0] + direction[0], p[1] + direction[1]), distance)


def _exit(site: Rect, start, direction):
    """Where the ray from `start` along `direction` leaves the site (clamped to it), or None
    when that leaves too short a road."""
    x0, y0, x1, y1 = site
    dx, dy = direction
    steps = []
    if dx:
        steps.append(Fraction((x1 if dx > 0 else x0) - start[0], dx))
    if dy:
        steps.append(Fraction((y1 if dy > 0 else y0) - start[1], dy))
    t = min(steps)
    end = (min(x1, max(x0, round(start[0] + dx * t))), min(y1, max(y0, round(start[1] + dy * t))))
    return end if polyline_length((start, end)) >= ROAD_MIN_MM else None


def _compass(direction) -> str:
    dx, dy = direction
    if abs(dx) >= abs(dy):
        return "east" if dx > 0 else "west"
    return "north" if dy > 0 else "south"


def _span(side: str, ground: list[Rect], low: int, high: int) -> tuple[int, int]:
    """(inner, outer) coordinates across the strip `low`..`high` mm out from the city."""
    if side == "north":
        edge = max(r[3] for r in ground)
        return edge + low, edge + high
    if side == "south":
        edge = min(r[1] for r in ground)
        return edge - high, edge - low
    if side == "east":
        edge = max(r[2] for r in ground)
        return edge + low, edge + high
    edge = min(r[0] for r in ground)
    return edge - high, edge - low


def _strip(side: str, across: tuple[int, int], along: tuple[int, int]) -> Rect:
    a0, a1 = across
    b0, b1 = along
    return (b0, a0, b1, a1) if side in ("north", "south") else (a0, b0, a1, b1)


def plan_railway(site: Rect, ground: list[Rect], water: Water, terrain_seed: bytes,
                 roads: list[Rect] = ()) -> dict[str, Any] | None:  # fmt: skip
    stream = Stream(terrain_seed, "railway")
    if not stream.fork("exists").chance(*RAILWAY_CHANCE):
        return None
    side = stream.fork("side").choice([s for s in SIDES if s != water.side])
    along_x = side in ("north", "south")
    lo, hi = (site[0], site[2]) if along_x else (site[1], site[3])
    station_gap, platform = STATION_GAP_MM, STATION_GAP_MM + STATION_DEPTH_MM
    bed = platform + PLATFORM_MM
    across = _span(side, ground, bed, bed + RAIL_MM)
    room = (site[1], site[3]) if along_x else (site[0], site[2])
    if across[0] < room[0] + COUNTRY_MARGIN_MM or across[1] > room[1] - COUNTRY_MARGIN_MM:
        return None
    rail = _strip(side, across, (lo, hi))
    # Stop at the promenade: the line ends on the land side of the sea.
    if water.promenade and (cut := intersection(rail, water.promenade)):
        if water.side == "north":
            rail = (rail[0], rail[1], rail[2], cut[1])
        elif water.side == "south":
            rail = (rail[0], cut[3], rail[2], rail[3])
        elif water.side == "east":
            rail = (rail[0], rail[1], cut[0], rail[3])
        else:
            rail = (cut[2], rail[1], rail[2], rail[3])
        lo, hi = (rail[0], rail[2]) if along_x else (rail[1], rail[3])
    axis = "x" if along_x else "y"
    bridges = crossings(water.river, rail, axis, 3_000) if water.river else []
    for w in water.rects if water.kind == "canal" else ():
        if cut := intersection(rail, w):
            a, b = (cut[0], cut[2]) if along_x else (cut[1], cut[3])
            bridges.append([a - 3_000, b + 3_000])
    station = platform_rect = None
    for offset in STATION_OFFSETS_MM:
        half = STATION_MM // 2
        building = _strip(side, _span(side, ground, station_gap, platform),
                          (offset - half, offset + half))  # fmt: skip
        deck = _strip(
            side,
            _span(side, ground, platform, bed),
            (offset - PLATFORM_LENGTH_MM // 2, offset + PLATFORM_LENGTH_MM // 2),
        )
        if not lo <= offset - PLATFORM_LENGTH_MM // 2 < offset + PLATFORM_LENGTH_MM // 2 <= hi:
            continue
        if water.river and rect_near(water.river, deck, BANK_MM):
            continue
        if any(overlaps(deck, r) or overlaps(building, r) for r in roads):
            continue
        if any(overlaps(deck, w) or overlaps(building, w) for w in water.rects):
            continue
        station, platform_rect = building, deck
        break
    train = None
    t = stream.fork("train")
    if t.chance(*TRAIN):
        cars = t.between(*TRAIN_CARS)
        length = cars * CAR_MM
        if hi - lo > length + 20_000:
            position = t.between(lo + 10_000, hi - 10_000 - length)
            train = {"start": position, "track": t.below(2), "cars": cars,
                     "forward": t.chance(1, 2)}  # fmt: skip
    return {
        "side": side,
        "axis": axis,
        "rect": list(rail),
        "city_edge": "low" if side in ("north", "east") else "high",
        "tracks": list(TRACKS_MM),
        "bridges": bridges,
        "station": list(station) if station else None,
        "platform": list(platform_rect) if platform_rect else None,
        "train": train,
    }


def _carve(piece, size, stream: Stream, avoid: list[Rect], water: Water):
    (w0, w1), (h0, h1) = size
    w, h = stream.between(w0, w1), stream.between(h0, h1)
    if stream.chance(1, 2):
        w, h = h, w
    x0, y0, x1, y1 = piece
    if x1 - x0 < w + 2 * PLOT_GAP_MM or y1 - y0 < h + 2 * PLOT_GAP_MM:
        return None
    x = stream.between(x0 + PLOT_GAP_MM, x1 - PLOT_GAP_MM - w)
    y = stream.between(y0 + PLOT_GAP_MM, y1 - PLOT_GAP_MM - h)
    rect = (x, y, x + w, y + h)
    g = PLOT_GAP_MM
    grown = (x - g, y - g, x + w + g, y + h + g)
    if any(overlaps(grown, a) for a in avoid):
        return None
    if water.river and rect_near(water.river, rect, BANK_MM + 2_000):
        return None
    return rect


GRAZING_SPACING_MM = 4_000
GRAZING_KEEP = (1, 3)


def _grazing(rect, s: Stream) -> list[list[int]]:
    """Animals of one kind scattered in a pasture: `[x, y, heading, kind]`."""
    kind = s.fork("kind").below(3)
    x0, y0, x1, y1 = rect
    animals = []
    x, k = x0 + GRAZING_SPACING_MM, 0
    while x < x1 - 1_500:
        y = y0 + GRAZING_SPACING_MM
        while y < y1 - 1_500:
            a = s.fork(str(k))
            if a.chance(*GRAZING_KEEP):
                animals.append([x + a.between(-1_000, 1_000), y + a.between(-1_000, 1_000),
                                a.below(360), kind])  # fmt: skip
            y += GRAZING_SPACING_MM
            k += 1
        x += GRAZING_SPACING_MM
    return animals


def plan_farmland(fill: list[list[int]], avoid: list[Rect], water: Water,
                  terrain_seed: bytes, counts: dict | None = None) -> dict[str, Any]:  # fmt: skip
    """Fields with crops in stripes, orchards in rows and dense woods, plus the woods' trees;
    with `counts`, a style's own ranges, and pastures with grazing animals."""
    stream = Stream(terrain_seed, "farmland")
    pieces = [tuple(p) for p in fill]
    taken = list(avoid)
    counts = {"woods": WOODS, "fields": FIELDS, "orchards": ORCHARDS, "pastures": (0, 0),
              **(counts or {})}  # fmt: skip
    result: dict[str, Any] = {"fields": [], "orchards": [], "woods": [], "pastures": [],
                              "plants": []}  # fmt: skip
    for kind, size in (("woods", WOOD_MM), ("fields", FIELD_MM), ("orchards", FIELD_MM),
                       ("pastures", FIELD_MM)):  # fmt: skip
        count = counts[kind]
        if count == (0, 0):
            continue
        s = stream.fork(kind)
        wanted = s.fork("count").between(*count)
        for attempt in range(40):
            if len(result[kind]) == wanted or not pieces:
                break
            a = s.fork(str(attempt))
            rect = _carve(a.choice(pieces), size, a, taken, water)
            if rect is None:
                continue
            taken.append(rect)
            if kind == "fields":
                result["fields"].append([*rect, a.below(CROPS)])
            elif kind == "orchards":
                result["orchards"].append(list(rect))
            elif kind == "pastures":
                result["pastures"].append(
                    {"rect": list(rect), "animals": _grazing(rect, a.fork("animals"))}
                )
            else:
                result["woods"].append(list(rect))
                result["plants"] += scatter(rect, WOOD_SPACING_MM, WOOD_KEEP, 1_000,
                                            a.fork("trees"), [], (1, 2))  # fmt: skip
    return result
