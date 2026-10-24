"""Plan validator: the measurable part of "a sensible city" (project brief, U4).

Returns human-readable violations; an empty list means the plan is valid.
"""

from typing import Any

from merkle_city.core.clearance import SHAPES, circle_overlaps_rect, circles
from merkle_city.core.furniture import WALKS, obstacles
from merkle_city.core.geometry import Rect, area, contains, overlaps, touches
from merkle_city.core.props import vehicle_footprint
from merkle_city.core.relief import FLAT_MM, MAX_HEIGHT_MM, STEP_MM, flat_grid
from merkle_city.core.river import BANK_MM, River, point_near, rect_near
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


def _connected(nodes: list[Rect]) -> bool:
    """All rectangles form one component under `touches`."""
    if not nodes:
        return True
    parent = list(range(len(nodes)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i, a in enumerate(nodes):
        for j in range(i):
            if touches(a, nodes[j]):
                parent[find(i)] = find(j)
    return len({find(i) for i in range(len(nodes))}) == 1


def strips(entry: dict[str, Any], profiles: dict[str, list]) -> list[tuple[str, Rect]]:
    """The corridor's cross-section as (surface, rect) strips."""
    x0, y0, x1, y1 = entry["rect"]
    result = []
    offset = 0
    for surface, width in profiles[entry["kind"]]:
        if entry["axis"] == "y":
            result.append((surface, (x0 + offset, y0, x0 + offset + width, y1)))
        else:
            result.append((surface, (x0, y0 + offset, x1, y0 + offset + width)))
        offset += width
    return result


def _river(plan: dict[str, Any]) -> River | None:
    r = plan["water"]["river"]
    if not r:
        return None
    return River(r["flow"], r["width"], r["bends"], tuple(tuple(p) for p in r["points"]))


def validate_plan(plan: dict[str, Any]) -> list[str]:
    problems: list[str] = []
    profiles = plan["grid"]["profiles"]
    streets = [tuple(s["rect"]) for s in plan["streets"]]
    crossings = [tuple(x["rect"]) for x in plan["intersections"]]
    blocks = [tuple(b["rect"]) for b in plan["blocks"]]
    site = tuple(plan["site"]["rect"])
    river = _river(plan)
    bank = plan["water"]["river"]["bank"] if river else 0

    # Streets, intersections, blocks, outside water, promenade and meadow tile the slab.
    tiles = streets + crossings + blocks
    tiles += _rects(plan["site"]["water"]) + _rects(plan["site"]["promenade"])
    tiles += _rects(plan["site"]["fill"])
    if any(not contains(site, tile) for tile in tiles):
        problems.append("a ground piece leaves the site")
    if sum(map(area, tiles)) != area(site) or any(
        overlaps(a, b) for i, a in enumerate(tiles) for b in tiles[i + 1 :]
    ):
        problems.append("the ground pieces do not tile the site")

    roads = [tuple(s["rect"]) for s in plan["streets"] if s["kind"] in DRIVEABLE]
    country_roads = [tuple(r["rect"]) for r in plan["countryside"]["roads"]]
    roads += country_roads
    junctions = [c for c in crossings if any(touches(c, r) for r in roads)]
    if not _connected(roads + junctions):
        problems.append("the street network is not connected")

    landmark_blocks = {lm["block"] for lm in plan["landmarks"] if lm["block"] is not None}
    if not plan["landmarks"]:
        problems.append("the city has no landmark")
    solid: list[Rect] = []
    for block in plan["blocks"]:
        rect = tuple(block["rect"])
        if block["kind"] == "landmark" and block["index"] not in landmark_blocks:
            problems.append(f"block {block['index']} is a landmark block without a landmark")
        lots = [tuple(lot["rect"]) for lot in block["lots"]]
        if block["kind"] == "buildings" and sum(map(area, lots)) != area(rect):
            problems.append(f"block {block['index']}: lots do not tile the block")
        for lot in block["lots"]:
            lot_rect = tuple(lot["rect"])
            if not contains(rect, lot_rect):
                problems.append(f"{lot['id']} leaves its block")
            if lot["use"] != "build":
                continue
            if not lot["building"]["fronts"]:
                problems.append(f"{lot['id']} faces no corridor")
            if river and rect_near(river, lot_rect, bank):
                problems.append(f"{lot['id']} is built on the river or its bank")
            building = lot["building"]
            for tier in building["tiers"]:
                tier_rect = tuple(tier["rect"])
                solid.append(tier_rect)
                if not contains(lot_rect, tier_rect):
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
            solid.append(rect)  # a block landmark's plaza keeps its own trees

    cross_sections = [strips(s, profiles) for s in plan["streets"]]
    drive = [r for cs in cross_sections for surface, r in cs if surface == "road"]
    drive += [country_carriageway(r) for r in plan["countryside"]["roads"]]
    for vehicle in plan["vehicles"]["items"]:
        footprint = vehicle_footprint(vehicle)
        if not any(contains(road, footprint) for road in drive):
            problems.append(f"vehicle at {footprint} is off the carriageway")
        elif river and point_near(river, (vehicle[0], vehicle[1])):
            problems.append(f"vehicle at {footprint} is in the river")
    footprints = sorted(vehicle_footprint(v) for v in plan["vehicles"]["items"])
    for i, a in enumerate(footprints):
        for b in footprints[i + 1 :]:
            if b[0] >= a[2]:
                break
            if overlaps(a, b):
                problems.append(f"vehicles overlap at {a}")

    corridors = streets + crossings
    for x, y, _ in plan["lamps"]:
        point = (x, y, x, y)
        if not any(contains(c, point) for c in corridors) or any(contains(d, point) for d in drive):
            problems.append(f"lamp at {x}, {y} is not beside the carriageway")

    water = _rects(plan["site"]["water"])
    blocked = solid + water + drive
    for x, y, *_ in plan["plants"]["items"]:
        point = (x, y, x, y)
        if not contains(site, point):
            problems.append(f"plant at {x}, {y} is off the site")
        elif any(overlaps(r, (x - 1, y - 1, x + 1, y + 1)) for r in blocked):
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
    city = [tuple(item["rect"]) for key in ("streets", "intersections", "blocks")
            for item in plan[key]]  # fmt: skip
    landmarks = [tuple(lm["rect"]) for lm in plan["landmarks"] if lm["block"] is None]
    railway = country["railway"]
    rails = [tuple(railway[k]) for k in ("rect", "station", "platform")
             if railway and railway[k]]  # fmt: skip
    plots = [tuple(r[:4]) for r in country["fields"] + country["orchards"]]
    woods = [tuple(r) for r in country["woods"]]
    fill = _rects(plan["site"]["fill"])
    for rect in rails + plots + woods:
        if not contains(site, rect):
            problems.append(f"countryside piece {list(rect)} leaves the site")
        if any(overlaps(rect, c) for c in city + landmarks):
            problems.append(f"countryside piece {list(rect)} overlaps the city or a landmark")
    for rect in plots + woods:
        if not any(contains(f, rect) for f in fill):
            problems.append(f"farmland {list(rect)} is not on the countryside")
    pieces = plots + woods + ([tuple(railway["rect"])] if railway else [])
    roads = [tuple(r["rect"]) for r in country["roads"]]
    for road in roads:
        if not contains(site, road) or any(overlaps(road, c) for c in city + landmarks):
            problems.append(f"country road {list(road)} leaves the site or crosses the city")
        if any(overlaps(road, piece) for piece in plots + woods + rails[1:]):
            problems.append(f"country road {list(road)} crosses farmland or the station")
    if any(overlaps(a, b) for i, a in enumerate(pieces) for b in pieces[i + 1 :]):
        problems.append("farmland, woods or the railway overlap")
    bare = rails + plots + roads
    for x, y, *_ in plan["plants"]["items"]:
        if any(contains(r, (x, y, x, y)) for r in bare):
            problems.append(f"plant at {x}, {y} stands on the railway or farmland")
    port = plan["water_life"]["port"]
    if port:
        quay = tuple(port["quay"])
        if not contains(site, quay) or not any(overlaps(quay, tuple(w))
                                               for w in plan["site"]["water"]):  # fmt: skip
            problems.append("the port's quay is not on the sea")
        for x, y, *_ in port["cranes"] + port["containers"]:
            if not contains(quay, (x, y, x, y)):
                problems.append(f"port item at {x}, {y} is off the quay")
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
    if any(not 0 <= h <= MAX_HEIGHT_MM for row in heights for h in row):
        problems.append("a relief height is out of range")
    flat = [tuple(r) for key in ("streets", "intersections", "blocks")
            for r in (item["rect"] for item in plan[key])]  # fmt: skip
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
    ground = [tuple(s["rect"]) for s in plan["streets"]]
    ground += [tuple(x["rect"]) for x in plan["intersections"]]
    blocks = [tuple(b["rect"]) for b in plan["blocks"]]
    ground += blocks
    for jetty in life["jetties"]:
        rect = tuple(jetty)
        if not contains(site, rect) or any(overlaps(rect, g) for g in ground):
            problems.append(f"jetty {jetty} leaves the site or stands on the city")

    m = BRIDGE_MARGIN_MM
    decks = [tuple(x["rect"]) for x in plan["intersections"] if x["bridge"]]
    decks += [tuple(s["rect"]) for s in plan["streets"] if s["bridges"]]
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
    walks += _rects(plan["site"]["promenade"])
    sidewalk = plan["grid"]["sidewalk"]
    for crossing in plan["intersections"]:
        if not crossing["bridge"]:
            x0, y0, x1, y1 = crossing["rect"]
            walks += [(x, y, x + sidewalk, y + sidewalk)
                      for x in (x0, x1 - sidewalk) for y in (y0, y1 - sidewalk)]  # fmt: skip
    roads = [r for cs in cross_sections for surface, r in cs if surface == "road"]
    solid = roads + piers + _rects(plan["site"]["water"]) + blocks
    for key, kind in FURNITURE.items():
        for x, y, heading, *_ in plan["furniture"][key]:
            footprint = circles(SHAPES[kind], x, y, heading)
            if not any(contains(w, (x, y, x, y)) for w in walks):
                problems.append(f"{kind} at {x}, {y} is not on a walkway")
            elif any(circle_overlaps_rect(cx, cy, r, s) for cx, cy, r in footprint for s in solid):
                problems.append(f"{kind} at {x}, {y} reaches a road, water or a block")
            elif river and point_near(river, (x, y), BANK_MM):
                problems.append(f"{kind} at {x}, {y} stands in the river")
            if not clearance.free(footprint):
                problems.append(f"{kind} at {x}, {y} overlaps something")
            clearance.add(footprint)
    return problems
