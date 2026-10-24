"""The countryside around the city: roads out to the slab's edge, a railway with a
station, striped fields, orchards and dense woods.

All of it comes from the terrain seed, so appending data keeps it, except where a
new block takes the ground. The railway runs along one side of the city that does
not face the sea, from edge to edge of the slab (or up to the promenade), with a
station and a platform between the tracks and the city; it bridges the river and
the canal. Fields, orchards and woods are rectangles carved out of countryside
pieces, clear of the railway, the river's bank and each other.
"""

from typing import Any

from merkle_city.core.geometry import Rect, intersection, overlaps
from merkle_city.core.greenery import scatter
from merkle_city.core.poly import bbox, polygons_overlap, rect_polygon
from merkle_city.core.props import plan_lane
from merkle_city.core.river import BANK_MM, crossings, rect_near
from merkle_city.core.rng import Stream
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
EDGE_REACH_MM = 12_000
"""Intersections this close to the city's edge may send a road out."""
"""Roads leaving the city on each side that does not face the sea."""
MAX_BRIDGE_MM = 32_000
"""A road that would run along the river for longer than this is not built."""


def plan_country_roads(site: Rect, intersections: list[dict], ground: list[Rect], water: Water,
                       terrain_seed: bytes, city=()) -> list[dict[str, Any]]:  # fmt: skip
    """Roads from the outer intersections of the street network straight out to the slab's
    edge, one or two on every side that does not face the sea, each from the middle of an
    intersection near the city's edge and clear of the city's other pieces (`city`).
    They bridge the river and the canal where they cross them."""
    stream = Stream(terrain_seed, "country-roads")
    half = COUNTRY_ROAD_MM // 2
    roads = []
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
            low, high = min(start, far), max(start, far)
            if high - low < 4_000:
                continue
            rect = (low, centre - half, high, centre + half) if along_x else (
                centre - half, low, centre + half, high)  # fmt: skip
            axis = "x" if along_x else "y"
            bridges = crossings(water.river, rect, axis, 3_000) if water.river else []
            if sum(b - a for a, b in bridges) > MAX_BRIDGE_MM:
                continue
            for w in water.rects if water.kind == "canal" else ():
                if cut := intersection(rect, w):
                    a, b = (cut[0], cut[2]) if along_x else (cut[1], cut[3])
                    bridges.append([a - 3_000, b + 3_000])
            if water.promenade and overlaps(rect, water.promenade):
                continue
            if any(polygons_overlap(rect_polygon(rect), piece) for piece in city):
                continue
            vehicles = []
            for lane, offset in enumerate(COUNTRY_LANES_MM):
                forward = offset < 0  # as on the city streets
                heading = (0 if forward else 180) if along_x else (90 if forward else 270)

                def place(d, o=offset, start=low, c=centre, ax=along_x):
                    return (start + d, c + o) if ax else (c + o, start + d)

                cars = plan_lane(0, high - low, place, heading, 1, s.fork(f"lane{lane}/{centre}"))
                for car in cars:
                    position = car[0] if along_x else car[1]
                    if not any(a - 6_000 <= position <= b + 6_000 for a, b in bridges):
                        vehicles.append(car)
            roads.append({"side": side, "axis": axis, "from": corner["id"], "rect": list(rect),
                          "bridges": bridges, "vehicles": vehicles})  # fmt: skip
    return roads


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


def plan_farmland(fill: list[list[int]], avoid: list[Rect], water: Water,
                  terrain_seed: bytes) -> dict[str, Any]:  # fmt: skip
    """Fields with crops in stripes, orchards in rows and dense woods, plus the woods' trees."""
    stream = Stream(terrain_seed, "farmland")
    pieces = [tuple(p) for p in fill]
    taken = list(avoid)
    result: dict[str, Any] = {"fields": [], "orchards": [], "woods": [], "plants": []}
    for kind, count, size in (("woods", WOODS, WOOD_MM), ("fields", FIELDS, FIELD_MM),
                              ("orchards", ORCHARDS, FIELD_MM)):  # fmt: skip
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
            else:
                result["woods"].append(list(rect))
                result["plants"] += scatter(rect, WOOD_SPACING_MM, WOOD_KEEP, 1_000,
                                            a.fork("trees"), [], (1, 2))  # fmt: skip
    return result
