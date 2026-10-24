"""Street furniture: traffic lights, bus stops, hydrants, café tables, kiosks, planters
and bicycles.

Everything stands on a walkway (sidewalks, pedestrian paving, quays, the corner
squares of intersections, the promenade) and keeps clear of lamps, plants,
benches and each other (`core/clearance.py`). Items are placed kind by kind in a
fixed order, each kind from its own stream: corridor items from the terrain
seed and the corridor id, café tables from the block seed and the shop.

An item is `[x, y, heading, ...]` with the heading facing the carriageway (or,
for a kiosk, its customers); traffic lights point at the middle of their
intersection.
"""

from typing import Any

from merkle_city.core.clearance import SHAPES, Clearance, circles, heading_of
from merkle_city.core.geometry import Rect
from merkle_city.core.greenery import TREE_VARIANTS
from merkle_city.core.layout import STREET_MM
from merkle_city.core.lots import from_frame
from merkle_city.core.poly import (
    Polygon,
    bbox,
    circle_overlaps_polygon,
    contains_point,
    offset,
    orient,
    point_along,
    polyline_length,
    project,
    rect_polygon,
    strip_polygon,
    toward,
)
from merkle_city.core.props import PAINTS
from merkle_city.core.river import BANK_MM, point_near
from merkle_city.core.rng import Stream
from merkle_city.core.streets import DRIVEABLE, PROFILES, along
from merkle_city.core.water import Water

WALKS = ("sidewalk", "paving", "quay")
BUSES = ("street", "boulevard")
"""Corridor kinds whose sidewalks get bus stops."""
BUS_STOP = (1, 3)
BUS_STOP_SLOTS_MM = (16_000, 32_000)
HYDRANT = (2, 3)
DEHORS = (2, 3)
DEHORS_TABLE = (3, 4)
DEHORS_STEP_MM = 3_000
DEHORS_DEPTH_MM = 2_000
"""Café tables stand this far from the shop front, under their umbrellas."""
KIOSK = (1, 2)
PROMENADE_KIOSKS_MM = (-52_000, 44_000)
"""Kiosk spots along the promenade, from the city's centre line."""
PLANTER = (1, 2)
PLANTER_SLOTS_MM = (12_000, 36_000)
PLANTER_DEPTH_MM = 800
RACK = (1, 4)
RACK_SLOTS_MM = (20_000, 28_000)
BIKE_SPACING_MM = 800
TRAFFIC_LIGHT_INSET_MM = 2_800
"""From the outer corner of an intersection to its signal post (0.7 m from the roads)."""
SIDEWALK_MM = 3_500
"""The side of an intersection's walkway squares (core/network.py)."""
BRIDGE_CLEAR_MM = 5_000


def walk_strip(entry: dict[str, Any], left: bool) -> tuple[str, int]:
    """Surface and width of the strip along the corridor's left or right edge."""
    profile = PROFILES[entry["kind"]]
    surface, width = profile[-1] if left else profile[0]
    return surface, width


class Side:
    """One edge of a corridor: points by distance along it and depth from its edge."""

    def __init__(self, entry: dict[str, Any], left: bool) -> None:
        self.entry, self.left = entry, left
        self.points = [tuple(p) for p in entry["points"]]
        self.length = polyline_length(self.points)
        self.surface, self.width = walk_strip(entry, left)
        self._place, self._heading = along(self.points)

    def point(self, d: int, depth: int) -> tuple[int, int]:
        half = STREET_MM // 2
        return self._place(d, half - depth if self.left else depth - half)

    def heading(self, d: int) -> int:
        """Facing the carriageway: away from this edge, across the corridor."""
        return (self._heading(d) + (270 if self.left else 90)) % 360


def _dry(entry: dict[str, Any], d: int, point, water: Water) -> bool:
    if any(a - BRIDGE_CLEAR_MM <= d <= b + BRIDGE_CLEAR_MM for a, b in entry["bridges"]):
        return False
    return not (water.river and point_near(water.river, point, BANK_MM + 1_000))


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
    points = tuple(tuple(p) for p in entry["points"])
    result = []
    low = -STREET_MM // 2
    for surface, width in profiles[entry["kind"]]:
        result.append((surface, strip_polygon(points, low, low + width)))
        low += width
    return result


def ground_rules(streets, intersections, blocks, promenade, water_rects, blocked):
    """Where furniture may stand (walkways) and what it may not reach (roads, water,
    piers, blocks), as the validator checks them."""
    sections = [strips(s, PROFILES) for s in streets]
    walks = [r for cs in sections for surface, r in cs if surface in WALKS]
    walks += [rect_polygon(tuple(r)) for r in promenade]
    for crossing in intersections:
        if not crossing["bridge"]:
            walks += [tuple(tuple(p) for p in square) for square in crossing["sidewalks"]]
    solid = [r for cs in sections for surface, r in cs if surface == "road"]
    solid += [rect_polygon(tuple(r)) for r in list(blocked) + list(water_rects)]
    solid += [tuple(tuple(p) for p in part) for b in blocks for part in b["polygons"]]
    return Shapes(walks), Shapes(solid)


def obstacles(lamps, plants, benches) -> Clearance:
    """The clearance index seeded with what the city already holds on its walkways."""
    clearance = Clearance()
    for x, y, _ in lamps:
        clearance.add(circles(SHAPES["lamp"], x, y, 0))
    for x, y, variant, _ in plants:
        clearance.add(circles(SHAPES["bush" if variant >= TREE_VARIANTS else "tree"], x, y, 0))
    for x, y, _ in benches:
        clearance.add(circles(SHAPES["bench"], x, y, 0))
    return clearance


def plan_furniture(
    streets: list[dict], intersections: list[dict], blocks: list[dict], promenade: list[list[int]],
    water: Water, clearance: Clearance, blocked: list[Rect], terrain_seed: bytes,
    accents: int,
) -> dict[str, list]:  # fmt: skip
    """Street furniture, placed into `clearance`; `blocked` are rectangles (jetties, piers)
    nothing may overlap."""
    stream = Stream(terrain_seed, "furniture")
    items: dict[str, list] = {k: [] for k in ("traffic_lights", "bus_stops", "hydrants", "dehors",
                                              "kiosks", "planters", "bicycles")}  # fmt: skip

    walkways, solid = ground_rules(streets, intersections, blocks, promenade, water.rects,
                                   blocked)  # fmt: skip

    def fits(footprint, x: int, y: int) -> bool:
        if water.river and point_near(water.river, (x, y), BANK_MM):
            return False
        return (clearance.free(footprint) and walkways.holding((x, y))
                and not any(solid.circle_hits(cx, cy, r) for cx, cy, r in footprint))  # fmt: skip

    def place(kind: str, x: int, y: int, heading: int, *extra: int, key: str = "") -> bool:
        footprint = circles(SHAPES[kind], x, y, heading)
        if not fits(footprint, x, y):
            return False
        clearance.add(footprint)
        items[key or f"{kind}s"].append([x, y, heading, *extra])
        return True

    driveable = [s for s in streets if s["kind"] in DRIVEABLE]

    # Traffic lights where three or more roads meet: one in each walkway square at the
    # corridors' ends, 2.8 m in along both of its sides, facing the middle.
    for crossing in intersections:
        arms = [s for s in driveable if crossing["id"] in (s["from"], s["to"])]
        if crossing["bridge"] or crossing["roundabout"] or len(arms) < 3:
            continue
        cx, cy = crossing["point"]
        for square in crossing["sidewalks"]:
            (px, py), _, (qx, qy), _ = square
            x = px + (qx - px) * TRAFFIC_LIGHT_INSET_MM // SIDEWALK_MM
            y = py + (qy - py) * TRAFFIC_LIGHT_INSET_MM // SIDEWALK_MM
            place("traffic_light", x, y, heading_of(cx - x, cy - y))

    sides = [(s, left) for s in streets for left in (False, True)]

    # Bus stops on street and boulevard sidewalks, between the lamps.
    for entry in streets:
        if entry["kind"] not in BUSES:
            continue
        s = stream.fork(f"bus/{entry['id']}")
        if not s.chance(*BUS_STOP):
            continue
        side = Side(entry, s.chance(1, 2))
        d = s.choice(BUS_STOP_SLOTS_MM)
        x, y = side.point(d, side.width - 1_500)
        if _dry(entry, d, (x, y), water):
            place("bus_stop", x, y, side.heading(d))

    # One hydrant by the curb of most driveable corridors.
    for entry in driveable:
        s = stream.fork(f"hydrant/{entry['id']}")
        if not s.chance(*HYDRANT):
            continue
        side = Side(entry, s.chance(1, 2))
        d = 6_000 if s.chance(1, 2) else side.length - 6_000
        x, y = side.point(d, side.width - 500)
        if _dry(entry, d, (x, y), water):
            place("hydrant", x, y, side.heading(d))

    # Café tables in front of shops, in the shop's accent colour.
    for block in blocks:
        for lot in block["lots"]:
            building = lot.get("building")
            if not building or building["ground"] != "shop":
                continue
            for front in building["fronts"]:
                s = Stream(bytes.fromhex(block["seed"]), "dehors").fork(f"{lot['id']}/{front}")
                if not s.chance(*DEHORS):
                    continue
                a, b = front_edge(building, front)
                found = _front_side(streets, a, b)
                if found is None or found.surface not in WALKS:
                    continue
                for t in range(2_000, polyline_length([a, b]) - 1_999, DEHORS_STEP_MM):
                    d = project(found.points, toward(a, b, t))
                    x, y = found.point(d, DEHORS_DEPTH_MM)
                    if s.chance(*DEHORS_TABLE) and _dry(found.entry, d, (x, y), water):
                        place("dehors", x, y, found.heading(d), building["accent"], key="dehors")

    # Kiosks on pedestrian ways and on the promenade.
    for entry in streets:
        if entry["kind"] != "pedestrian":
            continue
        s = stream.fork(f"kiosk/{entry['id']}")
        if s.chance(*KIOSK):
            side = Side(entry, s.chance(1, 2))
            x, y = side.point(24_000, side.width // 2)
            if _dry(entry, 24_000, (x, y), water):
                place("kiosk", x, y, side.heading(24_000), s.below(accents))
    for rect in promenade:
        x0, y0, x1, y1 = rect
        along_x = x1 - x0 > y1 - y0
        sea_heading = _sea_heading(water.side)
        for k, spot in enumerate(PROMENADE_KIOSKS_MM):
            x, y = (spot, (y0 + y1) // 2) if along_x else ((x0 + x1) // 2, spot)
            if x0 + 3_000 <= x <= x1 - 3_000 and y0 + 3_000 <= y <= y1 - 3_000:
                place("kiosk", x, y, sea_heading, stream.fork(f"promenade/{k}").below(accents))

    # Planters against the buildings, between the lamps.
    for entry, left in sides:
        side = Side(entry, left)
        if side.surface not in WALKS or entry["kind"] == "canal":
            continue
        s = stream.fork(f"planter/{entry['id']}/{int(left)}")
        for d in PLANTER_SLOTS_MM:
            x, y = side.point(d, PLANTER_DEPTH_MM)
            if s.chance(*PLANTER) and _dry(entry, d, (x, y), water):
                place("planter", x, y, side.heading(d))

    # Bicycle racks: on pedestrian ways and some sidewalks, bikes side by side.
    for entry, left in sides:
        side = Side(entry, left)
        s = stream.fork(f"rack/{entry['id']}/{int(left)}")
        if side.surface not in WALKS or not s.chance(*RACK):
            continue
        d = s.choice(RACK_SLOTS_MM)
        depth = side.width // 2 if entry["kind"] == "pedestrian" else side.width - 1_600
        count = s.between(2, 4)
        bikes = []
        for k in range(count):
            offset = (2 * k - (count - 1)) * BIKE_SPACING_MM // 2
            bikes.append((*side.point(d + offset, depth), s.below(len(PAINTS))))
        heading = side.heading(d)
        racked = [circles(SHAPES["bicycle"], x, y, heading) for x, y, _ in bikes]
        footprint = [c for bike in racked for c in bike]
        # On a curve the bikes of a rack draw together: they must not touch.
        apart = Clearance()
        for bike in racked:
            apart = apart if apart.free(bike) else None
            if apart is None:
                break
            apart.add(bike)
        placed = zip(racked, bikes, strict=True)
        if (apart is not None and _dry(entry, d, bikes[0][:2], water)
                and all(fits(bike, x, y) for bike, (x, y, _) in placed)):  # fmt: skip
            clearance.add(footprint)
            items["bicycles"] += [[x, y, heading, paint] for x, y, paint in bikes]
    return items


def _sea_heading(side: str) -> int:
    return {"north": 90, "east": 0, "south": 270, "west": 180}.get(side, 0)


def front_edge(building: dict[str, Any], front) -> tuple[tuple[int, int], tuple[int, int]]:
    """The footprint's `front` side in plan coordinates, running counter-clockwise: a side
    name of a rectangular footprint, or an edge index of a polygonal one."""
    if building["plan"] == "polygon":
        outline = building["footprint"]
        return tuple(outline[front]), tuple(outline[(front + 1) % len(outline)])
    x0, y0, x1, y1 = building["footprint"]
    a, b = {"s": ((x0, y0), (x1, y0)), "e": ((x1, y0), (x1, y1)),
            "n": ((x1, y1), (x0, y1)), "w": ((x0, y1), (x0, y0))}[front]  # fmt: skip
    return frame_point(building["frame"], *a), frame_point(building["frame"], *b)


def frame_point(frame: dict[str, Any], x: int, y: int) -> tuple[int, int]:
    """A point of a building's own frame in plan coordinates."""
    return from_frame(tuple(frame["origin"]), frame["heading"], (x, y))


def _front_side(streets: list[dict], a, b) -> Side | None:
    """The corridor edge a building front a-b stands on (shops have no setback): the
    corridor 1 m beyond the middle of the front (on its right, out of a counter-clockwise
    footprint), on the side of its centre line facing it."""
    mid = ((a[0] + b[0]) // 2, (a[1] + b[1]) // 2)
    probe = offset(mid, (b[0] - a[0], b[1] - a[1]), -1_000)
    for entry in streets:
        if contains_point([tuple(p) for p in entry["polygon"]], probe, strict=True):
            points = [tuple(p) for p in entry["points"]]
            centre, direction = point_along(points, project(points, probe))
            ahead = (centre[0] + direction[0], centre[1] + direction[1])
            return Side(entry, orient(centre, ahead, probe) > 0)
    return None
