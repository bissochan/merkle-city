"""Plan validator: the measurable part of "a sensible city" (project brief, U4).

Returns human-readable violations; an empty list means the plan is valid. Streets,
intersections, blocks, lots and buildings are polygons (`core/poly.py`); every test is
exact integer arithmetic.
"""

from typing import Any

from merkle_city.core.alpine import (
    BRIDGE_SIDE_MM,
    BRIDGE_UNDER_MM,
    BRIDGES,
    CABLE_SIDE_MM,
    CABLE_UNDER_MM,
    FUNICULAR_SIDE_MM,
    building_shapes,
    cable_line,
    clear_line,
    sight_lots,
    straight_line,
    street_room,
)
from merkle_city.core.clearance import SHAPES, Clearance, circle_overlaps_rect, circles
from merkle_city.core.countryside import road_boxes
from merkle_city.core.elevation import MAX_MM, height_on
from merkle_city.core.furniture import WALKS, Shapes, obstacles, strips
from merkle_city.core.geometry import Rect, contains
from merkle_city.core.lots import from_frame
from merkle_city.core.massif import HEADROOM_MM, ledge_height, summit, tunnel_polygon
from merkle_city.core.massif import MAX_HEIGHT_MM as MAX_HEIGHT_MASSIF_MM
from merkle_city.core.massif import SHAPES as MASSIF_SHAPES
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
from merkle_city.core.relief import (
    CRAG_MAX_MM,
    FLAT_MM,
    MAX_HEIGHT_MM,
    MOUNTAIN_MAX_MM,
    STEP_MM,
    flat_grid,
)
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
        cut = len(parts) > 1 or len(parts[0]) != 4 or block["kind"] == "massif"
        slack = 2 * sum(map(_perimeter, parts)) if cut else 0
        if block["kind"] in ("buildings", "massif") and not 0 <= missing <= slack:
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
    problems += _elevation(plan, river)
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


MAX_CLIMB = 450
"""No street climbs more than this (thousandths) between two points 4 m apart or more."""
MAX_TERRACE_MM = 24_000
"""No retaining wall, a rocky city's highest included, is taller."""


def _elevation(plan: dict[str, Any], river: River | None) -> list[str]:
    """Hills only where the traits say so, water and beaches at height 0, streets that can
    be climbed, buildings level at their door's height, and a cliff with its own fittings."""
    grid, traits = plan["site"]["elevation"], plan["traits"]
    lots = [lot for b in plan["blocks"] for lot in b["lots"]]
    life = plan["water_life"]
    if (grid is None) != (traits["slopes"] == "flat"):
        return ["the elevation does not match the city's slopes"]
    if traits["cliffs"] != (grid is not None and plan["water"]["kind"] == "sea"):
        return ["only a seafront on uneven ground has cliffs"]
    if grid is None:
        if any(item["base"] for item in lots + plan["landmarks"]) or plan["outcrops"]:
            return ["something is raised in a flat city"]
        return []
    problems = []
    relief = plan["site"]["relief"]
    size = [len(relief["heights"]), len(relief["heights"][0])]
    if (grid["step"], grid["origin"]) != (relief["step"], relief["origin"]) or size != [
        len(grid["heights"]), len(grid["heights"][0])]:  # fmt: skip
        return ["the elevation grid does not match the relief's"]
    if any(not 0 <= h <= MAX_MM for row in grid["heights"] for h in row):
        problems.append("an elevation is out of range")

    def ground(p) -> int:
        return height_on(grid, p[0], p[1])

    x0, y0, x1, y1 = plan["site"]["rect"]
    if river and any(ground(p) for p in river.points if x0 <= p[0] <= x1 and y0 <= p[1] <= y1):
        problems.append("the river does not run at height 0")
    shore = grid["cliff"] or 0
    for r in _rects(plan["site"]["promenade"]):
        if any(ground(p) != shore for p in rect_polygon(r)):
            problems.append("the promenade is not level")
    for s in plan["streets"]:
        points = _poly(s["points"])
        for a, b in zip(points, points[1:], strict=False):
            run = length(a, b)
            stops = max(1, run // 4_000)
            z = [ground((a[0] + (b[0] - a[0]) * k // stops, a[1] + (b[1] - a[1]) * k // stops))
                 for k in range(stops + 1)]  # fmt: skip
            if run >= 4_000 and any(abs(p - q) * 1_000 * stops > MAX_CLIMB * run
                                    for p, q in zip(z, z[1:], strict=False)):  # fmt: skip
                problems.append(f"{s['id']} is too steep")
                break
    problems += _massif(plan)
    problems += _alpine(plan)
    # A massif's lots stand on its rock, whatever the ground.
    lots = [lot for b in plan["blocks"] if b["kind"] != "massif" for lot in b["lots"]]
    for lot in lots:
        if not 0 <= lot["base"] <= MAX_MM:
            problems.append(f"{lot['id']}: the terrace is out of range")
        elif any(abs(lot["base"] - ground(p)) > MAX_TERRACE_MM for p in lot["polygon"]):
            problems.append(f"{lot['id']}: a retaining wall is too tall")
    for lot in (lot for lot in lots if lot["use"] == "hillside"):
        steps = [_poly(polygon) for _, polygon in lot["terraces"]]
        whole = _poly(lot["polygon"])
        missing = area2(whole) - sum(map(area2, steps))
        if any(not polygon_within(whole, p) for p in steps) or not (
                0 <= missing <= 2 * _perimeter(whole) * len(steps)):  # fmt: skip
            problems.append(f"{lot['id']}: the terraces do not cover the hillside")
        bases = [base for base, _ in lot["terraces"]]
        if bases != sorted(bases) or not 0 <= bases[0] <= bases[-1] <= MAX_MM:
            problems.append(f"{lot['id']}: the terraces do not climb")
    site = tuple(plan["site"]["rect"])
    sea = _rects(plan["site"]["water"])
    if life["port"] and traits["cliffs"]:
        problems.append("a port lies under a cliff")
    if (life["hamlet"] or life["stacks"]) and not traits["cliffs"]:
        problems.append("a hamlet or a sea stack without a cliff")
    for x, y, r, _ in life["stacks"]:
        if not any(contains(w, (x - r, y - r, x + r, y + r)) for w in sea):
            problems.append(f"sea stack at {x}, {y} is not in the sea")
    if life["hamlet"]:
        ledges = life["hamlet"]["ledges"]
        for ledge in ledges:
            if not any(contains(w, tuple(ledge[:4])) for w in sea):
                problems.append(f"ledge at {ledge[0]}, {ledge[1]} is not in the sea")
        for house in life["hamlet"]["houses"]:
            if not any(contains(tuple(e[:4]), tuple(house[:4])) and e[4] == house[4]
                       for e in ledges):  # fmt: skip
                problems.append(f"house at {house[0]}, {house[1]} does not stand on a ledge")
    for x, y, r, _ in plan["outcrops"]:
        if traits["slopes"] != "rocky" or not contains(site, (x - r, y - r, x + r, y + r)):
            problems.append(f"rock at {x}, {y} is out of place")
    return problems


def _massif(plan: dict[str, Any]) -> list[str]:
    """The ledges fill the blocks' rock, the road stays on them and can be climbed, houses
    stand against a cliff, streets have headroom and nothing stands in the rock over them."""
    m, name = plan["massif"], "massif"
    blocks = [b for b in plan["blocks"] if b["kind"] == "massif"]
    if m is None:
        return [f"block {b['index']} has no massif" for b in blocks]
    problems = []
    if plan["traits"]["slopes"] != "rocky" or not 0 < m["height"] <= MAX_HEIGHT_MASSIF_MM or (
            m["blocks"] != [b["index"] for b in blocks]):  # fmt: skip
        problems.append(f"{name} is out of place")
    rocks = [_poly(lot["polygon"]) for b in blocks for lot in b["lots"] if lot["use"] == "rock"]
    ledges = [_poly(p) for _, _, p in m["ledges"]]
    over = [_poly(p) for _, _, p in m["over"]]
    missing = sum(map(area2, rocks)) - sum(map(area2, ledges))
    pieces = ledges + over
    if abs(missing) > 2 * sum(map(_perimeter, ledges)) or any(
            polygons_overlap(a, b) for i, a in enumerate(pieces) for b in pieces[:i]):  # fmt: skip
        problems.append(f"{name}: the ledges do not fill the rock")
    if any(min(z0, z1) < HEADROOM_MM for z0, z1, _ in m["over"]):
        problems.append(f"{name}: a tunnel has no headroom")
    for (ax, ay, az), (bx, by, bz) in zip(m["road"], m["road"][1:], strict=False):
        if abs(az - bz) * 1_000 > MAX_CLIMB * length((ax, ay), (bx, by)):
            problems.append(f"{name}: the road is too steep")
        for k in range(5):
            x, y, z = (a + (b - a) * k // 4 for a, b in ((ax, bx), (ay, by), (az, bz)))
            here = ledge_height(m, x, y)
            if here is None or abs(here - z) > 700:
                problems.append(f"{name}: the road leaves its ledge")
                break
    if m["road"][0][2] or m["road"][-1][2] != m["height"]:
        problems.append(f"{name}: the road does not reach the top")
    for block in blocks:
        top = [lot["id"] for lot in summit(block["lots"])]
        for lot in block["lots"]:
            level = m["base"] + (m["height"] if lot["id"] in top else 0)
            if (lot["id"] in top or lot["use"] == "rock") and lot["base"] != level:
                problems.append(f"{lot['id']} does not stand on the massif")
    if any(not 0 <= z < m["height"] for _, _, z, *_ in m["houses"]):
        problems.append(f"{name}: a house hangs off the rock")
    # Needles stand on the flanks, peaks on the top; a sheer mountain has none.
    use = {name: [_poly(lot["polygon"]) for b in blocks for lot in b["lots"] if lot["use"] == name]
           for name in ("flank", "crag")}  # fmt: skip
    use["crag"] += [_poly(p) for z0, z1, p in m["over"] if z0 == z1 == m["height"]]
    if m["shape"] not in dict(MASSIF_SHAPES) or (
            m["shape"] == "mesa" and (use["flank"] or m["needles"] or m["peaks"])):  # fmt: skip
        problems.append(f"{name}: its shape is wrong")
    for key, where in (("needles", "flank"), ("peaks", "crag")):
        for x, y, r, h in m[key]:
            if min(r, h) <= 0 or not any(contains_point(p, (x, y)) for p in use[where]):
                problems.append(f"{name}: a rock at {x}, {y} is out of place")
    streets = {s["id"]: _poly(s["polygon"]) for s in plan["streets"]}
    for t in m["tunnels"]:
        if any(not contains_point(streets[t["street"]], tuple(p)) for p in t["points"]):
            problems.append(f"{name}: a tunnel leaves its street")
        grid = plan["site"]["elevation"]
        if grid and any(height_on(grid, *p) > m["base"] + 1_000 for p in t["points"]):
            problems.append(f"{name}: a tunnel has no headroom")
    if m["gallery"]:
        over = [*over, tunnel_polygon(m["gallery"])]
    items = [*plan["lamps"], *plan["benches"], *plan["plants"]["items"]]
    items += [i for group in plan["furniture"].values() for i in group]
    if any(contains_point(inside, (i[0], i[1])) for i in items for inside in over):
        problems.append(f"{name}: something stands in the rock over a street")
    return problems


def _alpine(plan: dict[str, Any]) -> list[str]:
    """What stands on the mountain has its lot, and its bridge and cables clear every roof
    and the traffic."""
    m, name = plan["massif"], "massif"
    lots = {use: sight_lots(plan, use) for use in ("sight", "stack", "station")}
    if m is None:
        return [f"{lot['id']} has no mountain" for found in lots.values() for lot in found]
    problems, f = [], m["features"]
    bridge, ascent = f["bridge"], f["ascent"]
    grid, top = plan["site"]["elevation"], m["base"] + m["height"]
    shapes = building_shapes(plan["blocks"], plan["landmarks"])
    streets = [_poly(s["polygon"]) for s in plan["streets"] + plan["intersections"]]
    streets = [(q, bbox(q)) for q in streets]

    def ground(p) -> int:
        return height_on(grid, *p)

    if len(lots["sight"]) + bool(f["rim"]) > 1:
        problems.append(f"{name}: it has more than one sight")
    for lot in lots["sight"]:
        what = lot["sight"]
        if not polygon_within(_poly(lot["polygon"]), tier_polygon(lot | {"frame": what["frame"]},
                                                                  what["rect"])):  # fmt: skip
            problems.append(f"{lot['id']}: its sight leaves the lot")
    if len(lots["stack"]) != bool(bridge):
        problems.append(f"{name}: a bridge and its pinnacle do not match")
    if bridge:
        line = straight_line(bridge["from"], bridge["to"])
        if bridge["kind"] != BRIDGES[plan["traits"]["style"]] or {z for _, _, z in line} != {top}:
            problems.append(f"{name}: its bridge is out of place")
        if not clear_line(shapes, line, BRIDGE_SIDE_MM, BRIDGE_UNDER_MM):
            problems.append(f"{name}: its bridge runs into a building")
        for lot in lots["stack"]:
            x, y = lot["stack"]["at"]
            if length((x, y), tuple(bridge["to"][:2])) > lot["stack"]["radius"] or not (
                    contains_point(_poly(lot["polygon"]), (x, y))):  # fmt: skip
                problems.append(f"{lot['id']}: no bridge ends on its pinnacle")
    if len(lots["station"]) != bool(ascent and ascent["kind"] in ("cableway", "funicular")):
        problems.append(f"{name}: a cableway and its station do not match")
    if ascent and ascent["kind"] == "cableway":
        line = cable_line(ascent["from"], ascent["to"])
        clear = clear_line(shapes, line, CABLE_SIDE_MM, CABLE_UNDER_MM)
        if not clear or not street_room(line, streets, ground):
            problems.append(f"{name}: its cableway is in the way")
    if ascent and ascent["kind"] == "funicular":
        line = straight_line(ascent["from"], ascent["to"], 1_500)
        clear = clear_line(shapes, line, FUNICULAR_SIDE_MM, 6_000)
        if not clear or not street_room(line, streets, ground):
            problems.append(f"{name}: its funicular is in the way")
    for way in (bridge, ascent):
        for x, y, _ in way["piers"] if way else ():
            if any(contains_point(q, (x, y)) for q, _ in streets):
                problems.append(f"{name}: a pier stands in a street")
    flanks = [_poly(lot["polygon"]) for b in plan["blocks"] for lot in b["lots"]
              if lot["use"] == "flank"]  # fmt: skip
    feet = [x["clear"] for x in f["mouths"]] + ([f["fall"]["pool"]] if f["fall"] else [])
    if any(not any(contains_point(q, (x, y)) for q in flanks) for x, y, _ in feet):
        problems.append(f"{name}: a pool or a cave is off its flank")
    for a, b in f["stairs"]:
        if any(ledge_height(m, *p[:2]) is None for p in (a, b)) or a[2] >= b[2]:
            problems.append(f"{name}: a stair leaves its ledge")
    return problems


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
    top = (MOUNTAIN_MAX_MM if plan["traits"]["style"] == "asian"
           else CRAG_MAX_MM if plan["traits"]["slopes"] == "rocky" else MAX_HEIGHT_MM)  # fmt: skip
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
