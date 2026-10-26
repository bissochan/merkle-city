"""Plan validator: the measurable part of "a sensible city" (project brief, U4).

Returns human-readable violations; an empty list means the plan is valid. Streets,
intersections, blocks, lots and buildings are polygons (`core/poly.py`); every test is
exact integer arithmetic.
"""

from typing import Any

from merkle_city.core.clearance import SHAPES, Clearance, circle_overlaps_rect, circles
from merkle_city.core.countryside import road_boxes
from merkle_city.core.furniture import WALKS, Shapes, obstacles, strips
from merkle_city.core.geometry import Rect, contains
from merkle_city.core.lots import from_frame
from merkle_city.core.poly import (
    Polygon,
    area2,
    bbox,
    contains_point,
    length,
    polygon_within,
    polygons_overlap,
    rect_polygon,
    strip_polygon,
)
from merkle_city.core.props import vehicle_circles, vehicle_corners
from merkle_city.core.relief import FLAT_MM, MAX_HEIGHT_MM, MOUNTAIN_MAX_MM, STEP_MM, flat_grid
from merkle_city.core.river import BANK_MM, River, point_near, polygon_near, rect_near
from merkle_city.core.waterlife import (
    BRIDGE_MARGIN_MM,
    WATER_MARGIN_MM,
    boat_circles,
    boat_corners,
    in_water,
)

DRIVEABLE = ("street", "boulevard", "lane")
RING_SLACK_MM = 300
"""Vehicles on a roundabout keep this far from its island and its walkways."""


def _rects(items) -> list[Rect]:
    return [tuple(item) for item in items]


def _poly(points) -> Polygon:
    return tuple(tuple(p) for p in points)


def tier_polygon(building: dict[str, Any], rect) -> Polygon:
    """A rectangle of the building's own frame as a polygon of the plan."""
    origin = tuple(building["frame"]["origin"])
    heading = building["frame"]["heading"]
    return tuple(from_frame(origin, heading, p) for p in rect_polygon(tuple(rect)))


def _perimeter(poly: Polygon) -> int:
    return sum(length(a, b) for a, b in zip(poly, poly[1:] + poly[:1], strict=True))


def _river(plan: dict[str, Any]) -> River | None:
    r = plan["water"]["river"]
    if not r:
        return None
    return River(
        r["flow"], r["width"], r["bends"], tuple(tuple(p) for p in r["points"]), r["closed"]
    )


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
    blocks = [_poly(p) for b in plan["blocks"] for p in b["polygons"]]
    site = tuple(plan["site"]["rect"])
    site_polygon = rect_polygon(site)
    river = _river(plan)
    bank = plan["water"]["river"]["bank"] if river else 0

    # Streets, intersections, blocks, outside water, promenade and meadow tile the slab.
    tiles = streets + crossings + blocks
    tiles += [rect_polygon(r) for key in ("water", "promenade", "fill")
              for r in _rects(plan["site"][key])]  # fmt: skip
    tiles += [_poly(a) for a in plan["site"]["apron"]]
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
    for block in plan["blocks"]:
        if block["kind"] == "landmark" and block["index"] not in landmark_blocks:
            problems.append(f"block {block['index']} is a landmark block without a landmark")
        parts = [_poly(p) for p in block["polygons"]]
        lots = [_poly(lot["polygon"]) for lot in block["lots"]]
        # Lots cut from a polygonal block may leave slivers under a millimetre wide.
        missing = sum(map(area2, parts)) - sum(map(area2, lots))
        slack = 2 * sum(map(_perimeter, parts)) if len(parts) > 1 or len(parts[0]) != 4 else 0
        if block["kind"] == "buildings" and not 0 <= missing <= slack:
            problems.append(f"block {block['index']}: lots do not tile the block")
        if any(polygons_overlap(a, b) for i, a in enumerate(lots) for b in lots[:i]):
            problems.append(f"block {block['index']}: lots overlap")
        for lot, lot_polygon in zip(block["lots"], lots, strict=True):
            if not any(polygon_within(part, lot_polygon) for part in parts):
                problems.append(f"{lot['id']} leaves its block")
            if lot["use"] != "build":
                continue
            if not lot["building"]["fronts"]:
                problems.append(f"{lot['id']} faces no corridor")
            if river and polygon_near(river, lot_polygon, bank):
                problems.append(f"{lot['id']} is built on the river or its bank")
            building = lot["building"]
            shapes = []
            for tier in building["tiers"]:
                tier_shape = (_poly(tier["polygon"]) if "polygon" in tier
                              else tier_polygon(building, tier["rect"]))  # fmt: skip
                shapes.append(tier_shape)
                solid.append(tier_shape)
                if not polygon_within(lot_polygon, tier_shape):
                    problems.append(f"{lot['id']} building leaves its lot")
            if building["plan"] == "polygon":
                # A setback stands on its body; there are no towers or roof uses.
                if any(not polygon_within(shapes[0], s) for s in shapes[1:]):
                    problems.append(f"{lot['id']} setback leaves its body")
                continue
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
    drive += [country_carriageway(r) for r in plan["countryside"]["roads"]]
    roads = Shapes(drive)
    rings = [(x["point"], x["roundabout"]) for x in plan["intersections"] if x["roundabout"]]

    def round_the_ring(corners) -> bool:
        """Every corner between a roundabout's island and the outside of its ring."""
        for (cx, cy), r in rings:
            inner, outer = r["island"] + RING_SLACK_MM, r["ring"] - RING_SLACK_MM
            if all(inner**2 <= (x - cx) ** 2 + (y - cy) ** 2 <= outer**2 for x, y in corners):
                return True
        return False

    traffic = Clearance()
    for vehicle in plan["vehicles"]["items"]:
        where = vehicle[:2]
        corners = vehicle_corners(vehicle)
        if not round_the_ring(corners) and not any(
            all(contains_point(p, c) for c in corners) for b, p in roads.items
        ):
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
    problems += _style_extras(plan, river)
    return problems


DRIVEABLE = ("street", "boulevard", "lane")


def _style_extras(plan: dict[str, Any], river: River | None) -> list[str]:
    """Shacks, manholes, holograms and corporate rings of the styles that have them."""
    problems = []
    site = tuple(plan["site"]["rect"])
    corridors = [_poly(s["polygon"]) for s in plan["streets"]]
    corridors += [_poly(x["polygon"]) for x in plan["intersections"]]
    water = _rects(plan["site"]["water"])
    for shack in plan.get("favelas", []):
        r = tuple(shack[:4])
        if not contains(site, r):
            problems.append(f"shack at {r[0]}, {r[1]} is off the site")
        elif (any(_overlap(r, w) for w in water) or (river and rect_near(river, r))
              or any(polygons_overlap(rect_polygon(r), c) for c in corridors)):  # fmt: skip
            problems.append(f"shack at {r[0]}, {r[1]} stands on a street or in the water")
    for block in plan["blocks"]:
        parts = [_poly(p) for p in block["polygons"]]
        shacks = block.get("shacks", []) + [s for lot in block["lots"]
                                            for s in lot.get("shacks", [])]  # fmt: skip
        for shack in shacks:
            if not any(polygon_within(part, rect_polygon(tuple(shack[:4]))) for part in parts):
                problems.append(f"shack at {shack[0]}, {shack[1]} leaves block {block['index']}")
    drive = [_poly(s["polygon"]) for s in plan["streets"] if s["kind"] in DRIVEABLE]
    for x, y, _ in (plan.get("sewers") or {}).get("manholes", []):
        if not any(contains_point(p, (x, y)) for p in drive):
            problems.append(f"manhole at {x}, {y} is not on a carriageway's corridor")
    for block in plan["blocks"]:
        for lot in block["lots"]:
            for x, y, heading, _ in lot.get("cars", []):
                corners = vehicle_corners([x, y, heading, 0, 0])
                if not all(contains_point(_poly(lot["polygon"]), c) for c in corners):
                    problems.append(f"{lot['id']}: a parked car leaves its car park")
    # Walls, a moat, pastures, an aqueduct and tombs stand on the site, off the city and the water.
    pieces = [tuple(w) for w in plan.get("walls", []) + plan.get("moat", [])]
    pieces += [tuple(p["rect"]) for p in plan["countryside"].get("pastures", [])]
    if plan.get("aqueduct"):
        pieces.append(tuple(plan["aqueduct"]["rect"]))
    pieces += [(x - 1_600, y - 1_600, x + 1_600, y + 1_600) for x, y, _ in plan.get("tombs", [])]
    city = [_poly(b) for block in plan["blocks"] for b in block["polygons"]]
    for r in pieces:
        if not contains(site, r):
            problems.append(f"town work at {r[0]}, {r[1]} leaves the site")
        elif any(_overlap(r, w) for w in water) or any(
                polygons_overlap(rect_polygon(r), c) for c in city):  # fmt: skip
            problems.append(f"town work at {r[0]}, {r[1]} stands in the water or the city")
    peaks = plan.get("peaks") or {"pillars": [], "cliff_houses": []}
    for x, y, *_ in peaks["pillars"] + peaks["cliff_houses"]:
        if not contains(site, (x, y, x, y)) or any(contains(w, (x, y, x, y)) for w in water):
            problems.append(f"pillar or cliff house at {x}, {y} is off the site or in the water")
    for x, y, _ in plan.get("water_torii", []):
        if not contains(site, (x, y, x, y)):
            problems.append(f"gate in the water at {x}, {y} is off the site")
    built = {lot["id"] for b in plan["blocks"] for lot in b["lots"] if lot["use"] == "build"}
    for item in plan.get("holograms", []) + plan.get("corporate", []):
        if item["lot"] not in built:
            problems.append(f"{item['lot']}: a hologram or ring without its building")
    return problems


def country_carriageway(road: dict[str, Any]) -> Polygon:
    """The 6 m carriageway down the middle of an 8 m country road."""
    return strip_polygon(_poly(road["points"]), -3_000, 3_000)


def _countryside(plan: dict[str, Any]) -> list[str]:
    """The railway, farmland and the port stay off the city and the landmarks, inside the
    slab, and keep plants out of the tracks, fields and orchards."""
    problems: list[str] = []
    site = tuple(plan["site"]["rect"])
    country = plan["countryside"]
    city = [_poly(item["polygon"]) for key in ("streets", "intersections") for item in plan[key]]
    city += [_poly(p) for b in plan["blocks"] for p in b["polygons"]]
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
    roads = [_poly(r["polygon"]) for r in country["roads"]]
    for road in roads:
        if not polygon_within(rect_polygon(site), road) or any(
            polygons_overlap(road, c) for c in city
        ):
            problems.append(f"country road {list(road[0])} leaves the site or crosses the city")
        if any(polygons_overlap(road, rect_polygon(p)) for p in plots + woods + rails[1:]):
            problems.append(f"country road {list(road[0])} crosses farmland or the station")
    if any(_overlap(a, b) for i, a in enumerate(pieces) for b in pieces[i + 1 :]):
        problems.append("farmland, woods or the railway overlap")
    bare = Shapes([rect_polygon(r) for r in rails + plots] + roads)
    for x, y, *_ in plan["plants"]["items"]:
        if bare.holding((x, y)):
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
    top = MOUNTAIN_MAX_MM if plan["traits"]["style"] == "asian" else MAX_HEIGHT_MM
    if any(not 0 <= h <= top for row in heights for h in row):
        problems.append("a relief height is out of range")
    flat = [bbox(item["polygon"]) for key in ("streets", "intersections") for item in plan[key]]
    flat += [bbox(p) for b in plan["blocks"] for p in b["polygons"]]
    flat += [bbox(a) for a in plan["site"]["apron"]]
    flat += _rects(plan["site"]["water"]) + _rects(plan["site"]["promenade"])
    flat += [tuple(lm["rect"]) for lm in plan["landmarks"]]
    flat += _rects(plan["water_life"]["jetties"])
    country = plan["countryside"]
    railway = country["railway"]
    flat += [b for r in country["roads"] for b in road_boxes(r)]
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
    blocks = [_poly(p) for b in plan["blocks"] for p in b["polygons"]]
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
    decks += [b for r in plan["countryside"]["roads"] if r["bridges"] for b in road_boxes(r)]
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
    for crossing in plan["intersections"]:
        if not crossing["bridge"]:
            walks += [_poly(square) for square in crossing["sidewalks"]]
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
