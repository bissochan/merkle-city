"""Life on the water: jetties, boats and ducks.

- river: a wooden jetty from one bank with rowboats moored beside it, a few
  rowboats afloat along the course, and ducks;
- canal: rowboats moored along both quays, and ducks;
- sea: a ferry along the shore, sailboats under one wind, and a wooden jetty
  from the promenade with rowboats;
- park ponds: a few ducks.

Water life comes from the terrain seed (ponds: their block's seed), so it stays
put when data is appended. A boat is `[x, y, heading, type, paint]` with
headings in multiples of 15 degrees; its footprint lies in the water, clear of
bridges, piers and other boats. A duck is `[x, y, heading]`.
"""

from typing import Any

from merkle_city.core.clearance import (
    HEADING_STEP,
    SHAPES,
    Clearance,
    boat_shape,
    circle_overlaps_rect,
    circles,
    corners,
    turn,
)
from merkle_city.core.clearance import heading_of as heading_toward
from merkle_city.core.cliffs import plan_hamlet, plan_stacks
from merkle_city.core.geometry import Rect, contains, overlaps
from merkle_city.core.poly import bbox
from merkle_city.core.props import PAINTS
from merkle_city.core.river import River, point_near
from merkle_city.core.rng import Stream
from merkle_city.core.water import PROMENADE_MM, Water

# name -> (length, width) in mm
BOAT_TYPES = {
    "rowboat": (4_000, 1_600),
    "sailboat": (7_000, 2_400),
    "ferry": (30_000, 8_000),
    "cargo": (34_000, 8_000),
}
BOAT_NAMES = tuple(BOAT_TYPES)
WATER_MARGIN_MM = 400
"""Boat corners keep this far inside the water."""
BRIDGE_MARGIN_MM = 2_000
JETTY_WIDTH_MM = 2_000
JETTY_LAND_MM = 2_000
JETTY_WATER_MM = 3_500
SEA_JETTY = (3_000, 16_000)
"""Width and length (from the promenade's sea edge) of the jetty on a seafront."""
SEA_JETTY_OFFSETS_MM = (-36_000, 30_000, 58_000)
RIVER_BOATS = (1, 3)
CANAL_BOATS = (3, 6)
SAILBOATS = (2, 4)
DUCK_GROUPS = (1, 2)
DUCKS = (3, 5)
POND_DUCKS = (2, 4)
PORT_CHANCE = (2, 3)
QUAY = (32_000, 15_000)
"""Length along the shore and reach into the sea of the port's quay."""
PORT_OFFSETS_MM = (-84_000, 84_000, -64_000, 64_000)
CONTAINER = (6_000, 2_400)
CONTAINER_LEVELS = (1, 3)
CONTAINER_COLOURS = 6
CRANE_EDGE_MM = 2_500
"""Cranes stand this far from the quay's sea edge; containers keep behind them."""


def heading_of(dx: int, dy: int) -> int:
    """The water-life heading (a multiple of 15 degrees) closest to the direction (dx, dy)."""
    return heading_toward(dx, dy, HEADING_STEP)


def boat_corners(boat: list[int]) -> list[tuple[int, int]]:
    x, y, heading, kind, _ = boat
    length, width = BOAT_TYPES[BOAT_NAMES[kind]]
    return corners(x, y, heading, length, width)


def boat_circles(boat: list[int]) -> list[tuple[int, int, int]]:
    x, y, heading, kind, _ = boat
    return circles(boat_shape(*BOAT_TYPES[BOAT_NAMES[kind]]), x, y, heading)


def in_water(point, river: River | None, rects: list[Rect], margin: int) -> bool:
    """Inside the river (at least `margin` from its edge) or inside one of `rects` (idem)."""
    x, y = point
    if river and point_near(river, point, -margin):
        return True
    return any(contains((r[0] + margin, r[1] + margin, r[2] - margin, r[3] - margin),
                        (x, y, x, y)) for r in rects)  # fmt: skip


class Harbour:
    """Places boats and ducks in the water, clear of decks and of each other."""

    def __init__(self, water: Water, rects: list[Rect], decks: list[Rect], site: Rect,
                 clearance: Clearance) -> None:  # fmt: skip
        self.river, self.rects, self.decks, self.site = water.river, rects, decks, site
        self.clearance = clearance
        self.boats: list[list[int]] = []
        self.ducks: list[list[int]] = []

    def boat(self, x: int, y: int, heading: int, kind: str, paint: int) -> bool:
        boat = [x, y, heading, BOAT_NAMES.index(kind), paint]
        points = boat_corners(boat)
        if not all(in_water(p, self.river, self.rects, WATER_MARGIN_MM) for p in points):
            return False
        if not all(contains(self.site, (px, py, px, py)) for px, py in points):
            return False
        footprint = boat_circles(boat)
        if any(circle_overlaps_rect(cx, cy, r, d) for cx, cy, r in footprint for d in self.decks):
            return False
        if not self.clearance.free(footprint):
            return False
        self.clearance.add(footprint)
        self.boats.append(boat)
        return True

    def duck(self, x: int, y: int, heading: int) -> bool:
        footprint = circles(SHAPES["duck"], x, y, heading)
        if not in_water((x, y), self.river, self.rects, 600):
            return False
        if not contains(self.site, (x, y, x, y)):
            return False
        if any(circle_overlaps_rect(cx, cy, r, d) for cx, cy, r in footprint for d in self.decks):
            return False
        if not self.clearance.free(footprint):
            return False
        self.clearance.add(footprint)
        self.ducks.append([x, y, heading])
        return True

    def flock(self, x: int, y: int, heading: int, stream: Stream) -> None:
        for _ in range(stream.between(*DUCKS)):
            dx, dy = stream.between(-1_800, 1_800), stream.between(-1_800, 1_800)
            turned = heading + HEADING_STEP * stream.between(-2, 2)
            self.duck(x + dx, y + dy, turned % 360)


def _decks(streets, intersections, landmarks) -> list[Rect]:
    """Bridges and piers: boats keep out from under them."""
    m = BRIDGE_MARGIN_MM
    decks = [bbox(x["polygon"]) for x in intersections if x["bridge"]]
    decks += [bbox(s["polygon"]) for s in streets if s["bridges"]]
    decks = [(r[0] - m, r[1] - m, r[2] + m, r[3] + m) for r in decks]
    decks += [tuple(lm["rect"]) for lm in landmarks if lm["kind"] == "lighthouse"]
    return decks


def _river_jetty(river: River, site: Rect, ground: list[Rect], stream: Stream):
    """A jetty from one bank, where the course runs nearly along its flow axis, out in the
    countryside. Returns (rect, centre of its water end, heading out over the water)."""
    points = river.points
    half = river.half
    candidates = list(range(2, len(points) - 2))
    for k in stream.shuffled(candidates)[:40]:
        (ax, ay), (bx, by) = points[k - 1], points[k + 1]
        px, py = points[k]
        side = 1 if stream.chance(1, 2) else -1
        if river.flow == "x":
            if abs(by - ay) * 3 > abs(bx - ax):
                continue
            land, end = py + side * (half + JETTY_LAND_MM), py + side * (half - JETTY_WATER_MM)
            w = JETTY_WIDTH_MM // 2
            rect = (px - w, min(land, end), px + w, max(land, end))
            tip, heading = (px, end), (270 if side > 0 else 90)
        else:
            if abs(bx - ax) * 3 > abs(by - ay):
                continue
            land, end = px + side * (half + JETTY_LAND_MM), px + side * (half - JETTY_WATER_MM)
            w = JETTY_WIDTH_MM // 2
            rect = (min(land, end), py - w, max(land, end), py + w)
            tip, heading = (end, py), (180 if side > 0 else 0)
        grown = (rect[0] - 3_000, rect[1] - 3_000, rect[2] + 3_000, rect[3] + 3_000)
        if not contains(site, grown) or any(overlaps(grown, g) for g in ground):
            continue
        return rect, tip, heading
    return None


def plan_water_life(
    water: Water, site: dict[str, Any], streets: list[dict], intersections: list[dict],
    blocks: list[dict], landmarks: list[dict], ground: list[Rect], clearance: Clearance,
    terrain_seed: bytes, rail_decks: list[Rect] = (), port_rule: str = "maybe",
    cliff: int | None = None, walls: int = 1,
) -> dict[str, Any]:  # fmt: skip
    """Jetties, boats and ducks; their footprints go into `clearance`. Under a sea `cliff`
    (its height) a hamlet in `walls` colours and sea stacks take the port's place."""
    stream = Stream(terrain_seed, "water-life")
    site_rect = tuple(site["rect"])
    jetties: list[Rect] = []
    decks = _decks(streets, intersections, landmarks) + list(rail_decks)
    paints = len(PAINTS)
    if water.kind == "canal":
        rects = [r for w in water.rects if (r := _clip(w, site_rect))]
    elif water.kind == "sea":
        rects = [tuple(r) for r in site["water"]]
    else:
        rects = []
    harbour = Harbour(water, rects, decks, site_rect, clearance)
    port, hamlet, stacks = None, None, []
    if cliff:
        port_rule = "never"

    if water.kind == "lake":
        _lake(water.river, site_rect, ground, harbour, jetties, stream)
    elif water.kind == "river":
        river = water.river
        found = _river_jetty(river, site_rect, ground, stream.fork("jetty"))
        if found:
            rect, (tx, ty), out = found
            jetties.append(rect)
            harbour.decks.append(rect)
            # Two rowboats moored either side of the jetty's end, bows out over the water.
            for k, across in enumerate((-1, 1)):
                x, y = turn(tx, ty, out, -1_500, across * (JETTY_WIDTH_MM // 2 + 1_200))
                harbour.boat(x, y, out, "rowboat", stream.fork(f"moored{k}").below(paints))
        afloat = stream.fork("afloat")
        points = river.points
        for k in range(afloat.between(*RIVER_BOATS)):
            for attempt in range(12):
                s = afloat.fork(f"{k}/{attempt}")
                i = s.between(2, len(points) - 3)
                (ax, ay), (bx, by) = points[i - 1], points[i + 1]
                heading = heading_of(bx - ax, by - ay)
                if s.chance(1, 2):
                    heading = (heading + 180) % 360
                x, y = turn(*points[i], heading, 0, s.between(-river.half // 3, river.half // 3))
                if harbour.boat(x, y, heading, "rowboat", s.below(paints)):
                    break
        ducks = stream.fork("ducks")
        for k in range(ducks.between(*DUCK_GROUPS)):
            s = ducks.fork(str(k))
            i = s.between(2, len(points) - 3)
            (ax, ay), (bx, by) = points[i - 1], points[i + 1]
            harbour.flock(*points[i], heading_of(bx - ax, by - ay), s)
    elif water.kind == "canal":
        axis = water.line[0]
        boats = stream.fork("canal-boats")
        for rect in rects:
            for k in range(boats.between(*CANAL_BOATS) * 2):
                s = boats.fork(f"{rect[0]},{rect[1]}/{k}")
                low = s.chance(1, 2)
                length, width = BOAT_TYPES["rowboat"]
                inset = WATER_MARGIN_MM + width // 2 + 200
                if axis == "h":
                    x = s.between(rect[0] + length, rect[2] - length)
                    y = rect[1] + inset if low else rect[3] - inset
                    heading = 0 if s.chance(1, 2) else 180
                else:
                    y = s.between(rect[1] + length, rect[3] - length)
                    x = rect[0] + inset if low else rect[2] - inset
                    heading = 90 if s.chance(1, 2) else 270
                harbour.boat(x, y, heading, "rowboat", s.below(paints))
            ducks = stream.fork(f"canal-ducks/{rect[0]},{rect[1]}")
            for k in range(ducks.between(0, 1)):
                s = ducks.fork(str(k))
                x, y = s.between(rect[0], rect[2]), s.between(rect[1], rect[3])
                harbour.flock(x, y, 0 if axis == "h" else 90, s)
    elif water.kind == "sea":
        port, hamlet = _sea(water, site_rect, harbour, jetties, stream, port_rule, cliff, walls)
        if cliff:
            stacks = plan_stacks(water.side, water.sea_start, site_rect, harbour.decks,
                                 clearance, cliff, stream.fork("stacks"))  # fmt: skip

    # Ducks on park ponds.
    for block in blocks:
        pond = block.get("park", {}).get("pond") if block["kind"] == "park" else None
        if not pond:
            continue
        s = Stream(bytes.fromhex(block["seed"]), "ducks")
        pond_harbour = Harbour(Water("none"), [tuple(pond)], decks, site_rect, clearance)
        for _ in range(s.between(*POND_DUCKS)):
            x, y = s.between(pond[0] + 800, pond[2] - 800), s.between(pond[1] + 800, pond[3] - 800)
            pond_harbour.duck(x, y, HEADING_STEP * s.below(24))
        harbour.ducks += pond_harbour.ducks

    return {
        "boat_types": [[name, *BOAT_TYPES[name]] for name in BOAT_NAMES],
        "jetties": [list(r) for r in jetties],
        "port": port,
        "hamlet": hamlet,
        "stacks": stacks,
        "boats": harbour.boats,
        "ducks": harbour.ducks,
    }


LAKE_BOATS = (2, 4)
LAKE_DUCKS = (1, 3)


def _shore(lake: River, start, direction) -> tuple[int, int] | None:
    """The first point of the shore from `start` (in the water) along a unit direction,
    to the half metre."""
    for step in range(0, 200):
        p = (start[0] + direction[0] * 500 * step, start[1] + direction[1] * 500 * step)
        if not point_near(lake, p):
            return p
    return None


def _lake(lake: River, site: Rect, ground: list[Rect], harbour: Harbour, jetties: list,
          stream: Stream) -> None:  # fmt: skip
    """A jetty from the shore farthest from the city, rowboats moored at it and afloat on
    the lake, and ducks."""
    paints = len(PAINTS)
    n = len(lake.points)
    cx = sum(p[0] for p in lake.points) // n
    cy = sum(p[1] for p in lake.points) // n
    # Out along the axis that points away from the city's centre.
    out = (1 if cx >= 0 else -1, 0) if abs(cx) >= abs(cy) else (0, 1 if cy >= 0 else -1)
    bank = _shore(lake, (cx, cy), out)
    if bank:
        w = JETTY_WIDTH_MM // 2
        land = (bank[0] + out[0] * JETTY_LAND_MM, bank[1] + out[1] * JETTY_LAND_MM)
        tip = (bank[0] - out[0] * JETTY_WATER_MM, bank[1] - out[1] * JETTY_WATER_MM)
        x0, x1 = sorted((land[0], tip[0]))
        y0, y1 = sorted((land[1], tip[1]))
        rect = (x0 - w, y0, x1 + w, y1) if out[0] == 0 else (x0, y0 - w, x1, y1 + w)
        grown = (rect[0] - 3_000, rect[1] - 3_000, rect[2] + 3_000, rect[3] + 3_000)
        if contains(site, grown) and not any(overlaps(grown, g) for g in ground):
            jetties.append(rect)
            harbour.decks.append(rect)
            heading = heading_of(-out[0], -out[1])
            for k, across in enumerate((-1, 1)):
                x, y = turn(*tip, heading, -1_500, across * (w + 1_200))
                harbour.boat(x, y, heading, "rowboat", stream.fork(f"moored{k}").below(paints))
    afloat = stream.fork("afloat")
    for k in range(afloat.between(*LAKE_BOATS)):
        for attempt in range(12):
            s = afloat.fork(f"{k}/{attempt}")
            a = lake.points[s.below(n)]
            heading = HEADING_STEP * s.below(24)
            x, y = turn(*a, heading, s.between(-lake.half // 2, lake.half // 2), 0)
            if harbour.boat(x, y, heading, "rowboat", s.below(paints)):
                break
    ducks = stream.fork("ducks")
    for k in range(ducks.between(*LAKE_DUCKS)):
        s = ducks.fork(str(k))
        a = lake.points[s.below(n)]
        x, y = turn(*a, HEADING_STEP * s.below(24), s.between(0, lake.half // 2), 0)
        harbour.flock(x, y, HEADING_STEP * s.below(24), s)


def _clip(rect, site: Rect) -> Rect | None:
    x0, y0 = max(rect[0], site[0]), max(rect[1], site[1])
    x1, y1 = min(rect[2], site[2]), min(rect[3], site[3])
    return (x0, y0, x1, y1) if x0 < x1 and y0 < y1 else None


def _port(water: Water, site: Rect, harbour: Harbour, stream: Stream,
          rule: str = "maybe") -> dict[str, Any] | None:  # fmt: skip
    """A container quay out from the promenade, two cranes at its sea edge and a cargo ship
    moored along it."""
    if rule == "never" or (not stream.fork("exists").chance(*PORT_CHANCE) and rule != "always"):
        return None
    side = water.side
    s0 = water.sea_start
    out = {"north": 90, "south": 270, "east": 0, "west": 180}[side]
    along_x = side in ("north", "south")
    sign = 1 if side in ("north", "east") else -1
    length, reach = QUAY
    for offset in stream.fork("offset").shuffled(PORT_OFFSETS_MM):
        a, b = sign * s0, sign * (s0 + reach)
        span = (offset - length // 2, offset + length // 2)
        quay = (span[0], min(a, b), span[1], max(a, b)) if along_x else (
            min(a, b), span[0], max(a, b), span[1])  # fmt: skip
        if not contains(site, quay) or any(overlaps(quay, d) for d in harbour.decks):
            continue
        harbour.decks.append(quay)
        shore = (out + 90) % 360
        edge = sign * (s0 + reach)
        ship = (offset, edge + sign * 5_000) if along_x else (edge + sign * 5_000, offset)
        harbour.boat(*ship, shore, "cargo", stream.fork("ship").below(len(PAINTS)))
        cranes = []
        for along in (-length // 4, length // 4):
            depth = edge - sign * CRANE_EDGE_MM
            x, y = (offset + along, depth) if along_x else (depth, offset + along)
            cranes.append([x, y, out])
        boxes = stream.fork("containers")
        containers = []
        c_len, c_wide = CONTAINER
        rows = (reach - 2 * CRANE_EDGE_MM - 2_000) // (c_wide + 600)
        columns = (length - 4_000) // (c_len + 800)
        for row in range(rows):
            depth = sign * (s0 + 2_000 + row * (c_wide + 600) + c_wide // 2)
            for column in range(columns):
                if boxes.chance(1, 5):
                    continue
                along = span[0] + 2_000 + column * (c_len + 800) + c_len // 2
                x, y = (along, depth) if along_x else (depth, along)
                containers.append([x, y, shore if along_x else out, boxes.between(
                    *CONTAINER_LEVELS), boxes.below(CONTAINER_COLOURS)])  # fmt: skip
        return {"quay": list(quay), "cranes": cranes, "containers": containers}
    return None


def _sea(water: Water, site: Rect, harbour: Harbour, jetties: list[Rect],
         stream: Stream, rule: str = "maybe", cliff: int | None = None,
         walls: int = 1) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:  # fmt: skip
    """A port, a jetty from the promenade, a ferry along the shore and sailboats under one
    wind. Returns the port and, under a cliff, the hamlet by the jetty."""
    hamlet = None
    port = _port(water, site, harbour, stream.fork("port"), rule)
    side = water.side
    s0 = water.sea_start
    out = {"north": 90, "south": 270, "east": 0, "west": 180}[side]
    along_x = side in ("north", "south")
    width, length = SEA_JETTY
    offset = stream.fork("jetty").choice(SEA_JETTY_OFFSETS_MM)
    sign = 1 if side in ("north", "east") else -1
    near, far = sign * (s0 - PROMENADE_MM // 2), sign * (s0 + length)
    if along_x:
        rect = (offset - width // 2, min(near, far), offset + width // 2, max(near, far))
    else:
        rect = (min(near, far), offset - width // 2, max(near, far), offset + width // 2)
    if contains(site, rect) and not any(overlaps(rect, d) for d in harbour.decks):
        jetties.append(rect)
        harbour.decks.append(rect)
        if cliff:
            hamlet = plan_hamlet(side, s0, rect, site, harbour.decks, cliff, walls,
                                 stream.fork("hamlet"))  # fmt: skip
        for k, across in enumerate((-1, 1)):
            tip = (offset, sign * (s0 + length)) if along_x else (sign * (s0 + length), offset)
            x, y = turn(*tip, out, -2_600, across * (width // 2 + 1_200))
            harbour.boat(x, y, out, "rowboat", stream.fork(f"moored{k}").below(len(PAINTS)))
    ferry = stream.fork("ferry")
    shore = (out + 90) % 360 if ferry.chance(1, 2) else (out + 270) % 360
    for attempt in range(20):
        s = ferry.fork(str(attempt))
        position = s.between(-90_000, 90_000)
        depth = sign * (s0 + s.between(14_000, 18_000))
        x, y = (position, depth) if along_x else (depth, position)
        if harbour.boat(x, y, shore, "ferry", s.below(len(PAINTS))):
            break
    sails = stream.fork("sails")
    wind = HEADING_STEP * sails.below(24)
    for k in range(sails.between(*SAILBOATS)):
        for attempt in range(20):
            s = sails.fork(f"{k}/{attempt}")
            position = s.between(-110_000, 110_000)
            depth = sign * (s0 + s.between(5_000, 26_000))
            x, y = (position, depth) if along_x else (depth, position)
            if harbour.boat(x, y, wind, "sailboat", s.below(len(PAINTS))):
                break
    return port, hamlet
