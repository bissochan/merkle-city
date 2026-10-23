"""Street furniture: traffic lights, bus stops, hydrants, café tables, kiosks, planters
and bicycles.

Everything stands on a walkway (sidewalks, pedestrian paving, quays, the corner
squares of intersections, the promenade) and keeps clear of lamps, plants,
benches and each other (`core/clearance.py`). Items are placed kind by kind in a
fixed order, each kind from its own stream: corridor items from the terrain
seed and the corridor id, café tables from the block seed and the shop.

An item is `[x, y, heading, ...]` with the heading facing the carriageway (or,
for a kiosk, its customers). Headings are multiples of 90 degrees, except
traffic lights, which point diagonally at the middle of their intersection.
"""

from typing import Any

from merkle_city.core.clearance import SHAPES, Clearance, circle_overlaps_rect, circles
from merkle_city.core.geometry import Rect, touches
from merkle_city.core.greenery import TREE_VARIANTS
from merkle_city.core.props import PAINTS
from merkle_city.core.river import BANK_MM, point_near
from merkle_city.core.rng import Stream
from merkle_city.core.streets import DRIVEABLE, PROFILES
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
BRIDGE_CLEAR_MM = 5_000


def walk_strip(entry: dict[str, Any], high: bool) -> tuple[str, int]:
    """Surface and width of the strip along the corridor's low or high edge."""
    profile = PROFILES[entry["kind"]]
    surface, width = profile[-1] if high else profile[0]
    return surface, width


class Side:
    """One edge of a corridor: points by distance along it and depth from its edge."""

    def __init__(self, entry: dict[str, Any], high: bool) -> None:
        self.entry, self.high = entry, high
        x0, y0, x1, y1 = entry["rect"]
        self.along_y = entry["axis"] == "y"
        self.start = y0 if self.along_y else x0
        self.length = (y1 - y0) if self.along_y else (x1 - x0)
        self.edge = (x1 if high else x0) if self.along_y else (y1 if high else y0)
        self.surface, self.width = walk_strip(entry, high)
        # Facing the carriageway: away from this edge, across the corridor.
        self.heading = (180 if high else 0) if self.along_y else (270 if high else 90)

    def point(self, d: int, depth: int) -> tuple[int, int]:
        across = self.edge - depth if self.high else self.edge + depth
        return (across, self.start + d) if self.along_y else (self.start + d, across)


def _dry(entry: dict[str, Any], d: int, point, water: Water) -> bool:
    start = entry["rect"][1] if entry["axis"] == "y" else entry["rect"][0]
    position = start + d
    if any(a - BRIDGE_CLEAR_MM <= position <= b + BRIDGE_CLEAR_MM for a, b in entry["bridges"]):
        return False
    return not (water.river and point_near(water.river, point, BANK_MM + 1_000))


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

    def place(kind: str, x: int, y: int, heading: int, *extra: int, key: str = "") -> bool:
        footprint = circles(SHAPES[kind], x, y, heading)
        if not clearance.free(footprint):
            return False
        if any(circle_overlaps_rect(cx, cy, r, b) for cx, cy, r in footprint for b in blocked):
            return False
        clearance.add(footprint)
        items[key or f"{kind}s"].append([x, y, heading, *extra])
        return True

    driveable = [s for s in streets if s["kind"] in DRIVEABLE]

    # Traffic lights at the four corners of crossings where three or more roads meet.
    for crossing in intersections:
        rect = tuple(crossing["rect"])
        arms = [s for s in driveable if touches(rect, tuple(s["rect"]))]
        if crossing["bridge"] or len(arms) < 3:
            continue
        x0, y0, x1, y1 = rect
        i = TRAFFIC_LIGHT_INSET_MM
        for x, y, heading in ((x0 + i, y0 + i, 45), (x1 - i, y0 + i, 135),
                              (x1 - i, y1 - i, 225), (x0 + i, y1 - i, 315)):  # fmt: skip
            place("traffic_light", x, y, heading)

    sides = [(s, high) for s in streets for high in (False, True)]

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
            place("bus_stop", x, y, side.heading)

    # One hydrant by the curb of most driveable corridors.
    for entry in driveable:
        s = stream.fork(f"hydrant/{entry['id']}")
        if not s.chance(*HYDRANT):
            continue
        side = Side(entry, s.chance(1, 2))
        d = 6_000 if s.chance(1, 2) else side.length - 6_000
        x, y = side.point(d, side.width - 500)
        if _dry(entry, d, (x, y), water):
            place("hydrant", x, y, side.heading)

    # Café tables in front of shops, in the shop's accent colour.
    for block in blocks:
        for lot in block["lots"]:
            building = lot.get("building")
            if not building or building["ground"] != "shop":
                continue
            fp = building["tiers"][0]["rect"]
            for front in building["fronts"]:
                s = Stream(bytes.fromhex(block["seed"]), "dehors").fork(f"{lot['id']}/{front}")
                if not s.chance(*DEHORS):
                    continue
                found = _front_side(streets, fp, front)
                if found is None or found.surface not in WALKS:
                    continue
                low, high = (fp[1], fp[3]) if found.along_y else (fp[0], fp[2])
                for t in range(low + 2_000, high - 1_999, DEHORS_STEP_MM):
                    d = t - found.start
                    x, y = found.point(d, DEHORS_DEPTH_MM)
                    if s.chance(*DEHORS_TABLE) and _dry(found.entry, d, (x, y), water):
                        place("dehors", x, y, found.heading, building["accent"], key="dehors")

    # Kiosks on pedestrian ways and on the promenade.
    for entry in streets:
        if entry["kind"] != "pedestrian":
            continue
        s = stream.fork(f"kiosk/{entry['id']}")
        if s.chance(*KIOSK):
            side = Side(entry, s.chance(1, 2))
            x, y = side.point(24_000, side.width // 2)
            if _dry(entry, 24_000, (x, y), water):
                place("kiosk", x, y, side.heading, s.below(accents))
    for rect in promenade:
        x0, y0, x1, y1 = rect
        along_x = x1 - x0 > y1 - y0
        sea_heading = _sea_heading(water.side)
        for k, offset in enumerate(PROMENADE_KIOSKS_MM):
            x, y = (offset, (y0 + y1) // 2) if along_x else ((x0 + x1) // 2, offset)
            if x0 + 3_000 <= x <= x1 - 3_000 and y0 + 3_000 <= y <= y1 - 3_000:
                place("kiosk", x, y, sea_heading, stream.fork(f"promenade/{k}").below(accents))

    # Planters against the buildings, between the lamps.
    for entry, high in sides:
        side = Side(entry, high)
        if side.surface not in WALKS or entry["kind"] == "canal":
            continue
        s = stream.fork(f"planter/{entry['id']}/{int(high)}")
        for d in PLANTER_SLOTS_MM:
            x, y = side.point(d, PLANTER_DEPTH_MM)
            if s.chance(*PLANTER) and _dry(entry, d, (x, y), water):
                place("planter", x, y, side.heading)

    # Bicycle racks: on pedestrian ways and some sidewalks, bikes side by side.
    for entry, high in sides:
        side = Side(entry, high)
        s = stream.fork(f"rack/{entry['id']}/{int(high)}")
        if side.surface not in WALKS or not s.chance(*RACK):
            continue
        d = s.choice(RACK_SLOTS_MM)
        depth = side.width // 2 if entry["kind"] == "pedestrian" else side.width - 1_600
        count = s.between(2, 4)
        bikes = []
        for k in range(count):
            offset = (2 * k - (count - 1)) * BIKE_SPACING_MM // 2
            bikes.append((*side.point(d + offset, depth), s.below(len(PAINTS))))
        footprint = [c for x, y, _ in bikes for c in circles(SHAPES["bicycle"], x, y, side.heading)]
        if _dry(entry, d, bikes[0][:2], water) and clearance.free(footprint):
            clearance.add(footprint)
            items["bicycles"] += [[x, y, side.heading, paint] for x, y, paint in bikes]
    return items


def _sea_heading(side: str) -> int:
    return {"north": 90, "east": 0, "south": 270, "west": 180}.get(side, 0)


def _front_side(streets: list[dict], fp: list[int], front: str) -> Side | None:
    """The corridor edge a building front stands on (shops have no setback)."""
    for entry in streets:
        x0, y0, x1, y1 = entry["rect"]
        if front == "s" and entry["axis"] == "x" and y1 == fp[1] and x0 <= fp[0] < x1:
            return Side(entry, True)
        if front == "n" and entry["axis"] == "x" and y0 == fp[3] and x0 <= fp[0] < x1:
            return Side(entry, False)
        if front == "e" and entry["axis"] == "y" and x0 == fp[2] and y0 <= fp[1] < y1:
            return Side(entry, False)
        if front == "w" and entry["axis"] == "y" and x1 == fp[0] and y0 <= fp[1] < y1:
            return Side(entry, True)
    return None
