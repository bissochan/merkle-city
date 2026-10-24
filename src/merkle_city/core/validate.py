"""Plan validator: the measurable part of "a sensible city" (project brief, U4).

Returns human-readable violations; an empty list means the plan is valid. Streets,
intersections, blocks, lots and buildings are polygons (`core/poly.py`); every test is
exact integer arithmetic.
"""

from typing import Any

from merkle_city.core.clearance import SHAPES, Clearance, circle_overlaps_rect, circles, turn
from merkle_city.core.furniture import WALKS, obstacles
from merkle_city.core.geometry import Rect, contains
from merkle_city.core.layout import STREET_MM
from merkle_city.core.poly import (
    Polygon,
    area2,
    bbox,
    circle_overlaps_polygon,
    contains_point,
    polygon_within,
    polygons_overlap,
    rect_polygon,
    strip_polygon,
    toward,
)
from merkle_city.core.props import vehicle_circles, vehicle_corners
from merkle_city.core.relief import FLAT_MM, MAX_HEIGHT_MM, STEP_MM, flat_grid
from merkle_city.core.river import BANK_MM, River, point_near, polygon_near, rect_near
from merkle_city.core.waterlife import (
    BRIDGE_MARGIN_MM,
    WATER_MARGIN_MM,
    boat_circles,
    boat_corners,
    in_water,
)

DRIVEABLE = ("street", "boulevard", "lane")


def _rects(items) -> list[Rect]:
    return [tuple(item) for item in items]


def _poly(points) -> Polygon:
    return tuple(tuple(p) for p in points)


class Shapes:
    """Polygons with their bounding boxes, for quick point and overlap tests."""

    def __init__(self, polygons) -> None:
        self.items = [(bbox(p), p) for p in polygons]

    def holding(self, point, strict: bool = False) -> bool:
        x, y = point
        return any(b[0] <= x <= b[2] and b[1] <= y <= b[3] and contains_point(p, point, strict)
                   for b, p in self.items)  # fmt: skip

    def circle_hits(self, x: int, y: int, r: int) -> bool:
        return any(b[0] - r < x < b[2] + r and b[1] - r < y < b[3] + r
                   and circle_overlaps_polygon(x, y, r, p) for b, p in self.items)  # fmt: skip


def strips(entry: dict[str, Any], profiles: dict[str, list]) -> list[tuple[str, Polygon]]:
    """The corridor's cross-section as (surface, polygon) strips, from its right edge."""
    points = _poly(entry["points"])
    result = []
    low = -STREET_MM // 2
    for surface, width in profiles[entry["kind"]]:
        result.append((surface, strip_polygon(points, low, low + width)))
        low += width
    return result


def tier_polygon(building: dict[str, Any], rect) -> Polygon:
    """A rectangle of the building's own frame as a polygon of the plan."""
    ox, oy = building["frame"]["origin"]
    heading = building["frame"]["heading"]
    return tuple(turn(ox, oy, heading, x, y) for x, y in rect_polygon(tuple(rect)))


def corner_squares(polygon: Polygon, side: int) -> list[Polygon]:
    """The walkway squares at the corners of an intersection, `side` mm along each edge."""
    squares = []
    for k, corner in enumerate(polygon):
        a = toward(corner, polygon[(k + 1) % len(polygon)], side)
        b = toward(corner, polygon[k - 1], side)
        squares.append((corner, a, (a[0] + b[0] - corner[0], a[1] + b[1] - corner[1]), b))
    return squares


def _river(plan: dict[str, Any]) -> River | None:
    r = plan["water"]["river"]
    if not r:
        return None
    return River(r["flow"], r["width"], r["bends"], tuple(tuple(p) for p in r["points"]))


def _connected(plan: dict[str, Any]) -> bool:
    """The driveable streets and the country roads form one network through the
    intersections they reach."""
    parent: dict[str, str] = {}

    def find(a: str) -> str:
        parent.setdefault(a, a)
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    for s in plan["streets"]:
        if s["kind"] in DRIVEABLE:
            parent[find(s["from"])] = find(s["to"])
    driven = {find(s["from"]) for s in plan["streets"] if s["kind"] in DRIVEABLE}
    for road in plan["countryside"]["roads"]:
        if road["from"] not in parent:
            return False
        driven.add(find(road["from"]))
    return len(driven) <= 1


def validate_plan(plan: dict[str, Any]) -> list[str]:
    problems: list[str] = []
    profiles = plan["grid"]["profiles"]
    streets = [_poly(s["polygon"]) for s in plan["streets"]]
    crossings = [_poly(x["polygon"]) for x in plan["intersections"]]
    blocks = [_poly(b["polygon"]) for b in plan["blocks"]]
    site = tuple(plan["site"]["rect"])
    site_polygon = rect_polygon(site)
    river = _river(plan)
    bank = plan["water"]["river"]["bank"] if river else 0

    # Streets, intersections, blocks, outside water, promenade and meadow tile the slab.
    tiles = streets + crossings + blocks
    tiles += [rect_polygon(r) for key in ("water", "promenade", "fill")
              for r in _rects(plan["site"][key])]  # fmt: skip
    if any(not polygon_within(site_polygon, tile) for tile in tiles):
        problems.append("a ground piece leaves the site")
    if sum(map(area2, tiles)) != area2(site_polygon) or any(
        polygons_overlap(a, b) for i, a in enumerate(tiles) for b in tiles[i + 1 :]
    ):
        problems.append("the ground pieces do not tile the site")

    if not _connected(plan):
        problems.append("the street network is not connected")

    landmark_blocks = {lm["block"] for lm in plan["landmarks"] if lm["block"] is not None}
    if not plan["landmarks"]:
        problems.append("the city has no landmark")
    solid: list[Polygon] = []
    for block, outline in zip(plan["blocks"], blocks, strict=True):
        if block["kind"] == "landmark" and block["index"] not in landmark_blocks:
            problems.append(f"block {block['index']} is a landmark block without a landmark")
        lots = [_poly(lot["polygon"]) for lot in block["lots"]]
        if block["kind"] == "buildings" and sum(map(area2, lots)) != area2(outline):
            problems.append(f"block {block['index']}: lots do not tile the block")
        for lot, lot_polygon in zip(block["lots"], lots, strict=True):
            if not polygon_within(outline, lot_polygon):
                problems.append(f"{lot['id']} leaves its block")
            if lot["use"] != "build":
                continue
            if not lot["building"]["fronts"]:
                problems.append(f"{lot['id']} faces no corridor")
            if river and polygon_near(river, lot_polygon, bank):
                problems.append(f"{lot['id']} is built on the river or its bank")
            building = lot["building"]
            for tier in building["tiers"]:
                tier_shape = tier_polygon(building, tier["rect"])
                solid.append(tier_shape)
                if not polygon_within(lot_polygon, tier_shape):
                    problems.append(f"{lot['id']} building leaves its lot")
            stack = [t for t in building["tiers"] if t["part"] in ("body", "setback")]
            top = tuple(stack[-1]["rect"])
            for tower in (t for t in building["tiers"] if t["part"] == "tower"):
                if not contains(top, tuple(tower["rect"])) or tower["z"][0] != stack[-1]["z"][1]:
                    problems.append(f"{lot['id']} corner tower does not stand on the roof")
            use = building["roof_use"]
            if use and not contains(top, tuple(use["rect"])):
                problems.append(f"{lot['id']} roof use leaves the roof")
    for landmark in plan["landmarks"]:
        rect = tuple(landmark["rect"])
        if landmark["block"] is None and landmark["kind"] != "lighthouse":
            if not any(contains(tuple(f), rect) for f in plan["site"]["fill"]):
                problems.append(f"{landmark['id']} is not on the countryside")
            if river and rect_near(river, rect, bank):
                problems.append(f"{landmark['id']} stands in the river")
            solid.append(rect_polygon(rect))  # a block landmark's plaza keeps its own trees

    cross_sections = [strips(s, profiles) for s in plan["streets"]]
    drive = [r for cs in cross_sections for surface, r in cs if surface == "road"]
    drive += [rect_polygon(country_carriageway(r)) for r in plan["countryside"]["roads"]]
    roads = Shapes(drive)
    traffic = Clearance()
    for vehicle in plan["vehicles"]["items"]:
        where = vehicle[:2]
        if not any(all(contains_point(p, c) for c in vehicle_corners(vehicle))
                   for b, p in roads.items):  # fmt: skip
            problems.append(f"vehicle at {where} is off the carriageway")
        elif river and point_near(river, (vehicle[0], vehicle[1])):
            problems.append(f"vehicle at {where} is in the river")
        footprint = vehicle_circles(vehicle)
        if not traffic.free(footprint):
            problems.append(f"vehicles overlap at {where}")
        traffic.add(footprint)

    corridors = Shapes(streets + crossings)
    for x, y, _ in plan["lamps"]:
        if not corridors.holding((x, y)) or roads.holding((x, y)):
            problems.append(f"lamp at {x}, {y} is not beside the carriageway")

    water = [rect_polygon(r) for r in _rects(plan["site"]["water"])]
    blocked = Shapes(solid + water + drive)
    for x, y, *_ in plan["plants"]["items"]:
        if not contains(site, (x, y, x, y)):
            problems.append(f"plant at {x}, {y} is off the site")
        elif blocked.holding((x, y)):
            problems.append(f"plant at {x}, {y} stands in a building, water or a carriageway")
        elif river and point_near(river, (x, y)):
            problems.append(f"plant at {x}, {y} stands in the river")
    problems += _street_life(plan, cross_sections, river)
    problems += _relief(plan, river)
    problems += _countryside(plan)
    return problems


def country_carriageway(road: dict[str, Any]) -> Rect:
    """The 6 m carriageway down the middle of an 8 m country road."""
    x0, y0, x1, y1 = road["rect"]
    if road["axis"] == "x":
        return (x0, y0 + 1_000, x1, y1 - 1_000)
    return (x0 + 1_000, y0, x1 - 1_000, y1)


def _countryside(plan: dict[str, Any]) -> list[str]:
    """The railway, farmland and the port stay off the city and the landmarks, inside the
    slab, and keep plants out of the tracks, fields and orchards."""
    problems: list[str] = []
    site = tuple(plan["site"]["rect"])
    country = plan["countryside"]
    city = [_poly(item["polygon"]) for key in ("streets", "intersections", "blocks")
            for item in plan[key]]  # fmt: skip
    city += [rect_polygon(tuple(lm["rect"])) for lm in plan["landmarks"] if lm["block"] is None]
    railway = country["railway"]
    rails = [tuple(railway[k]) for k in ("rect", "station", "platform")
             if railway and railway[k]]  # fmt: skip
    plots = [tuple(r[:4]) for r in country["fields"] + country["orchards"]]
    woods = [tuple(r) for r in country["woods"]]
    fill = _rects(plan["site"]["fill"])

    def on_city(rect: Rect) -> bool:
        return any(polygons_overlap(rect_polygon(rect), c) for c in city)

    for rect in rails + plots + woods:
        if not contains(site, rect):
            problems.append(f"countryside piece {list(rect)} leaves the site")
        if on_city(rect):
            problems.append(f"countryside piece {list(rect)} overlaps the city or a landmark")
    for rect in plots + woods:
        if not any(contains(f, rect) for f in fill):
            problems.append(f"farmland {list(rect)} is not on the countryside")
    pieces = plots + woods + ([tuple(railway["rect"])] if railway else [])
    roads = [tuple(r["rect"]) for r in country["roads"]]
    for road in roads:
        if not contains(site, road) or on_city(road):
            problems.append(f"country road {list(road)} leaves the site or crosses the city")
        if any(_overlap(road, piece) for piece in plots + woods + rails[1:]):
            problems.append(f"country road {list(road)} crosses farmland or the station")
    if any(_overlap(a, b) for i, a in enumerate(pieces) for b in pieces[i + 1 :]):
        problems.append("farmland, woods or the railway overlap")
    bare = rails + plots + roads
    for x, y, *_ in plan["plants"]["items"]:
        if any(contains(r, (x, y, x, y)) for r in bare):
            problems.append(f"plant at {x}, {y} stands on the railway or farmland")
    port = plan["water_life"]["port"]
    if port:
        quay = tuple(port["quay"])
        if not contains(site, quay) or not any(_overlap(quay, tuple(w))
                                               for w in plan["site"]["water"]):  # fmt: skip
            problems.append("the port's quay is not on the sea")
        for x, y, *_ in port["cranes"] + port["containers"]:
            if not contains(quay, (x, y, x, y)):
                problems.append(f"port item at {x}, {y} is off the quay")
    return problems


def _overlap(a: Rect, b: Rect) -> bool:
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def _relief(plan: dict[str, Any], river: River | None) -> list[str]:
    """The height grid covers the slab, and the city, the water and whatever stands in the
    countryside are flat."""
    relief = plan["site"]["relief"]
    x0, y0, x1, y1 = plan["site"]["rect"]
    step, heights = relief["step"], relief["heights"]
    size = ((x1 - x0) // step + 2, (y1 - y0) // step + 2)
    if step != STEP_MM or relief["origin"] != [x0, y0] or (len(heights[0]), len(heights)) != size:
        return ["the relief grid does not cover the site"]
    problems = []
    if any(not 0 <= h <= MAX_HEIGHT_MM for row in heights for h in row):
        problems.append("a relief height is out of range")
    flat = [bbox(item["polygon"]) for key in ("streets", "intersections", "blocks")
            for item in plan[key]]  # fmt: skip
    flat += _rects(plan["site"]["water"]) + _rects(plan["site"]["promenade"])
    flat += [tuple(lm["rect"]) for lm in plan["landmarks"]]
    flat += _rects(plan["water_life"]["jetties"])
    country = plan["countryside"]
    railway = country["railway"]
    flat += [tuple(r["rect"]) for r in country["roads"]]
    flat += [tuple(railway[k]) for k in ("rect", "station", "platform")
             if railway and railway[k]]  # fmt: skip
    flat += [tuple(r[:4]) for r in country["fields"] + country["orchards"]]
    if plan["water_life"]["port"]:
        flat.append(tuple(plan["water_life"]["port"]["quay"]))
    mask = flat_grid((x0, y0, x1, y1), flat, river, FLAT_MM)
    if any(m and h for mask_row, row in zip(mask, heights, strict=True)
           for m, h in zip(mask_row, row, strict=True)):  # fmt: skip
        problems.append("the relief is not flat under the city, the water or a landmark")
    return problems


FURNITURE = {"traffic_lights": "traffic_light", "bus_stops": "bus_stop", "hydrants": "hydrant",
             "dehors": "dehors", "kiosks": "kiosk", "planters": "planter",
             "bicycles": "bicycle"}  # fmt: skip
"""Plan list -> footprint shape."""


def _street_life(plan: dict[str, Any], cross_sections, river: River | None) -> list[str]:
    """Furniture on walkways and water life in the water, none of it overlapping the
    lamps, plants and benches already placed, or each other."""
    problems: list[str] = []
    clearance = obstacles(plan["lamps"], plan["plants"]["items"], plan["benches"])
    life = plan["water_life"]
    site = tuple(plan["site"]["rect"])
    piers = _rects(life["jetties"])
    piers += [tuple(lm["rect"]) for lm in plan["landmarks"] if lm["kind"] == "lighthouse"]
    blocks = [_poly(b["polygon"]) for b in plan["blocks"]]
    ground = [_poly(s["polygon"]) for s in plan["streets"]]
    ground += [_poly(x["polygon"]) for x in plan["intersections"]] + blocks
    for jetty in life["jetties"]:
        rect = tuple(jetty)
        if not contains(site, rect) or any(polygons_overlap(rect_polygon(rect), g)
                                           for g in ground):  # fmt: skip
            problems.append(f"jetty {jetty} leaves the site or stands on the city")

    m = BRIDGE_MARGIN_MM
    decks = [bbox(x["polygon"]) for x in plan["intersections"] if x["bridge"]]
    decks += [bbox(s["polygon"]) for s in plan["streets"] if s["bridges"]]
    decks = [(r[0] - m, r[1] - m, r[2] + m, r[3] + m) for r in decks] + piers
    railway = plan["countryside"]["railway"]
    decks += [tuple(r["rect"]) for r in plan["countryside"]["roads"] if r["bridges"]]
    if railway and railway["bridges"]:
        decks.append(tuple(railway["rect"]))
    if life["port"]:
        decks.append(tuple(life["port"]["quay"]))
    water = _rects(plan["water"]["rects"])
    ponds = [tuple(b["park"]["pond"]) for b in plan["blocks"]
             if b["kind"] == "park" and b["park"]["pond"]]  # fmt: skip
    for boat in life["boats"]:
        points = boat_corners(boat)
        if not all(in_water(p, river, water, WATER_MARGIN_MM) for p in points):
            problems.append(f"boat at {boat[:2]} is not in the water")
        if not all(contains(site, (x, y, x, y)) for x, y in points):
            problems.append(f"boat at {boat[:2]} leaves the site")
        footprint = boat_circles(boat)
        if any(circle_overlaps_rect(x, y, r, d) for x, y, r in footprint for d in decks):
            problems.append(f"boat at {boat[:2]} is under a bridge or a pier")
        if not clearance.free(footprint):
            problems.append(f"boat at {boat[:2]} overlaps something")
        clearance.add(footprint)
    for x, y, heading in life["ducks"]:
        if not in_water((x, y), river, water + ponds, 600):
            problems.append(f"duck at {x}, {y} is not in the water")
        footprint = circles(SHAPES["duck"], x, y, heading)
        if not clearance.free(footprint):
            problems.append(f"duck at {x}, {y} overlaps something")
        clearance.add(footprint)

    walks = [r for cs in cross_sections for surface, r in cs if surface in WALKS]
    walks += [rect_polygon(r) for r in _rects(plan["site"]["promenade"])]
    sidewalk = plan["grid"]["sidewalk"]
    for crossing in plan["intersections"]:
        if not crossing["bridge"]:
            walks += corner_squares(_poly(crossing["polygon"]), sidewalk)
    walkways = Shapes(walks)
    roads = [r for cs in cross_sections for surface, r in cs if surface == "road"]
    solid = Shapes(roads + [rect_polygon(r) for r in piers + _rects(plan["site"]["water"])]
                   + blocks)  # fmt: skip
    for key, kind in FURNITURE.items():
        for x, y, heading, *_ in plan["furniture"][key]:
            footprint = circles(SHAPES[kind], x, y, heading)
            if not walkways.holding((x, y)):
                problems.append(f"{kind} at {x}, {y} is not on a walkway")
            elif any(solid.circle_hits(cx, cy, r) for cx, cy, r in footprint):
                problems.append(f"{kind} at {x}, {y} reaches a road, water or a block")
            elif river and point_near(river, (x, y), BANK_MM):
                problems.append(f"{kind} at {x}, {y} stands in the river")
            if not clearance.free(footprint):
                problems.append(f"{kind} at {x}, {y} overlaps something")
            clearance.add(footprint)
    return problems
