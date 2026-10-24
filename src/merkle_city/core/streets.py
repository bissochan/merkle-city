"""Street corridors of several kinds, intersections, and their trees, lamps and traffic.

Every block is ringed by 16 m corridors, but not every corridor is a street:

- the outer ring (corridors beside one occupied block) is always driveable:
  a `street`, a narrower `lane` or a `boulevard`;
- corridors between two blocks can also be a `pedestrian` way or a linear
  `garden`, which joins the two blocks into a superblock;
- whole grid lines can be boulevards, with a tree-lined median;
- the canal line is a `canal` between two quays.

Kinds come from the terrain seed and the corridor id, so they are stable when
data is appended (a corridor between two blocks only appears once both exist).
Each kind has a cross-section `PROFILES[kind]`: strips of a surface and width
from the corridor's right edge to its left one, looking along its centre line.

Things along a corridor are placed by distance along its centre line and offset
across it (positive to the left). A lamp is `[x, y, heading]`, the arm pointing
across the corridor.
"""

from math import isqrt
from typing import Any

from merkle_city.core.clearance import heading_of, turn
from merkle_city.core.greenery import bush, scatter, tree
from merkle_city.core.layout import STREET_MM
from merkle_city.core.network import SIDEWALK_MM, Edge, Network
from merkle_city.core.poly import (
    contains_point,
    offset,
    point_along,
    polyline_length,
    strip_polygon,
)
from merkle_city.core.props import TYPE_WEIGHTS, plan_lane, vehicle_corners
from merkle_city.core.river import BANK_MM, crossings_along, point_near, polygon_near
from merkle_city.core.rng import Stream
from merkle_city.core.water import Water, intersection_on_canal, on_canal

PROFILES = {
    "street": [["sidewalk", 3_500], ["road", 9_000], ["sidewalk", 3_500]],
    "boulevard": [["sidewalk", 3_000], ["road", 3_500], ["median", 3_000], ["road", 3_500],
                  ["sidewalk", 3_000]],
    "lane": [["sidewalk", 3_000], ["verge", 2_000], ["road", 6_000], ["verge", 2_000],
             ["sidewalk", 3_000]],
    "pedestrian": [["paving", 16_000]],
    "garden": [["lawn", 6_500], ["paving", 3_000], ["lawn", 6_500]],
    "canal": [["quay", 3_000], ["water", 10_000], ["quay", 3_000]],
}  # fmt: skip
"""Cross-sections: [surface, width] strips from the corridor's low edge, 16 m in total."""
DRIVEABLE = ("street", "boulevard", "lane")
LANES_MM = {"street": (-2_250, 2_250), "boulevard": (-3_250, 3_250), "lane": (-1_500, 1_500)}
"""Lane centres from the corridor centre line; negative ones run towards +axis."""
LAMP_OFFSET_MM = {"street": 5_100, "boulevard": 5_400, "lane": 5_600, "pedestrian": 6_400,
                  "garden": 2_200, "canal": 5_600}  # fmt: skip
TREE_ROWS_MM = {"boulevard": (-6_500, 0, 6_500), "lane": (-4_000, 4_000),
                "pedestrian": (-5_000, 5_000), "canal": (-6_500, 6_500)}  # fmt: skip
TREE_STEP_MM = 8_000
TREE_START_MM = 4_000
LAMP_START_MM = 8_000
LAMP_STEP_MM = 16_000
"""Lamps stand between the trees every 16 m from 8 m along, on alternating sides."""
END_MM = 4_000
"""Nothing is placed by distance closer than this to a corridor's end."""
BOULEVARD_LINE = (1, 6)
AVENUE_BOULEVARD = (1, 2)
OUTER_KINDS = (("street", 80), ("lane", 20))
INNER_KINDS = (("street", 45), ("lane", 15), ("pedestrian", 25), ("garden", 15))
BRIDGE_MARGIN_MM = 2_000
CAR_CLEARANCE_MM = 8_000
"""Vehicles keep this far from the water's edge, clear of bridges and their ramps."""


def along(points):
    """place(distance, offset) -> (x, y), and heading(distance) -> degrees, along a
    centre line."""

    def place(d: int, o: int) -> tuple[int, int]:
        point, direction = point_along(points, d)
        return offset(point, direction, o)

    def heading(d: int) -> int:
        _, (dx, dy) = point_along(points, d)
        return heading_of(dx, dy)

    return place, heading


ISLAND_MM = 5_000
"""Radius of a roundabout's central island."""
ROUNDABOUT_FEATURES = (("fountain", 30), ("flowers", 30), ("tree", 20), ("statue", 20))
RING_CARS = (0, 3)
MIN_RING_MM = 4_500
RING_WIDTH_MM = 6_000
"""The ring is at least this wide, or the intersection is an ordinary one."""
RING_CAR_TYPES = 3
"""Cars, vans and taxis go round; buses are too long for the ring."""


def plan_roundabout(node, stream: Stream):
    """A roundabout's island and ring (radii from its middle: the ring runs out to its
    walkways), what stands on the island, and a few cars going round anticlockwise."""
    cx, cy = node.point
    walk = SIDEWALK_MM if node.sidewalks else 0
    edges = zip(node.polygon, list(node.polygon[1:]) + [node.polygon[0]], strict=True)
    ring = min(_distance(a, b, node.point) for a, b in edges) - walk
    if ring < ISLAND_MM + MIN_RING_MM:
        return None, [], []
    # A wide intersection (where diagonals cross) gets a bigger island, not a wider ring.
    island = max(ISLAND_MM, ring - RING_WIDTH_MM)
    feature = _pick(stream.fork("feature"), ROUNDABOUT_FEATURES)
    plants = [tree(stream.fork("tree"), cx, cy)] if feature == "tree" else []
    cars = []
    middle = (island + ring) // 2
    spots = stream.fork("cars").shuffled(range(0, 360, 45))
    for angle in sorted(spots[: stream.fork("count").between(*RING_CARS)]):
        x, y = turn(cx, cy, angle, middle, 0)
        kind = stream.fork(f"car{angle}").weighted_index(TYPE_WEIGHTS[:RING_CAR_TYPES])
        cars.append([x, y, (angle + 90) % 360, kind, stream.fork(f"paint{angle}").below(7)])
    return {"island": island, "ring": ring, "feature": feature}, plants, cars


def _distance(a, b, p) -> int:
    """Distance (rounded down) from p to segment a-b."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    length2 = dx * dx + dy * dy
    dot = max(0, min(length2, (p[0] - a[0]) * dx + (p[1] - a[1]) * dy))
    ex, ey = (p[0] - a[0]) * length2 - dx * dot, (p[1] - a[1]) * length2 - dy * dot
    return isqrt((ex * ex + ey * ey) // (length2 * length2))


def road_strips(points, kind: str) -> list:
    """The carriageway strips of a corridor's cross-section, as polygons."""
    out, low = [], -STREET_MM // 2
    for surface, width in PROFILES[kind]:
        if surface == "road":
            out.append(strip_polygon(points, low, low + width))
        low += width
    return out


def _pick(stream: Stream, table) -> str:
    return table[stream.weighted_index([w for _, w in table])][0]


def corridor_kind(edge: Edge, inner: bool, water: Water, seed: bytes) -> str:
    """A grid line on the canal is a canal; a whole line may be a boulevard; otherwise the
    kind is drawn by the corridor's key, from those that suit its place. Diagonal avenues
    are always driveable, and boulevards more often."""
    if edge.grid and on_canal(edge.grid[0], edge.grid[1:], water):
        return "canal"
    avenue = edge.line.startswith("diag")
    line = Stream(seed, "boulevard-lines").fork(edge.line)
    if line.chance(*(AVENUE_BOULEVARD if avenue else BOULEVARD_LINE)):
        return "boulevard"
    choice = Stream(seed, "corridor-kind").fork(edge.key)
    return _pick(choice, INNER_KINDS if inner and not avenue else OUTER_KINDS)


def connect(kinds: dict[str, str], edges: list[Edge]) -> None:
    """Turn walkways into streets, in id order, until the driveable corridors form one
    network. Rarely needed: only when the canal takes an outer corridor."""
    ends = {e.id: [e.start, e.end] for e in edges}
    while True:
        component: dict[str, int] = {}
        for start in sorted(c for c in kinds if kinds[c] in DRIVEABLE):
            if start in component:
                continue
            label = len(set(component.values()))
            component[start], todo = label, [start]
            while todo:
                current = todo.pop()
                for other in kinds:
                    if (other not in component and kinds[other] in DRIVEABLE
                            and set(ends[current]) & set(ends[other])):  # fmt: skip
                        component[other] = label
                        todo.append(other)
        if len(set(component.values())) <= 1:
            return
        by_corner: dict[str, set[int]] = {}
        for cid, label in component.items():
            for corner in ends[cid]:
                by_corner.setdefault(corner, set()).add(label)
        walkways = sorted(c for c in kinds if kinds[c] in ("pedestrian", "garden"))
        reach = {c: set().union(*(by_corner.get(k, set()) for k in ends[c])) for c in walkways}
        bridging = [c for c in walkways if len(reach[c]) >= 2]
        main = max(set(component.values()), key=list(component.values()).count)
        extending = [c for c in walkways if reach[c] - {main}]
        choice = (bridging or extending or [None])[0]
        if choice is None:
            return
        kinds[choice] = "street"


def plan_streets(
    network: Network, rings: dict[tuple[int, int], int], water: Water, terrain_seed: bytes,
    scale: int = 0,
) -> dict[str, Any]:  # fmt: skip
    """Corridors, intersections and what stands along them, for a city's own network."""
    edges, nodes = network.edges, network.nodes
    occupied = set(rings)
    props = Stream(terrain_seed, "street-props")
    river = water.river
    entries, plants, lamps, vehicles, benches = [], [], [], [], []
    kinds = {}
    for edge in edges:
        inner = all(c in occupied for c in edge.cells)
        kinds[edge.id] = corridor_kind(edge, inner, water, terrain_seed)
    connect(kinds, edges)
    for edge in edges:
        corridor_id, kind = edge.id, kinds[edge.id]
        outline = edge.polygon
        spans = crossings_along(river, edge.points, outline, BRIDGE_MARGIN_MM) if river else []
        entries.append({"id": corridor_id, "kind": kind, "from": edge.start, "to": edge.end,
                        "points": [list(p) for p in edge.points],
                        "polygon": [list(p) for p in outline], "bridges": spans})  # fmt: skip
        on_bridge = [(a - 3_000, b + 3_000) for a, b in spans]

        def dry(d: int, point, margin: int = BANK_MM, bridged=tuple(on_bridge)) -> bool:
            if any(a <= d <= b for a, b in bridged):
                return False
            return not (river and point_near(river, point, margin))

        s = props.fork(corridor_id)
        place, heading_at = along(edge.points)
        length = polyline_length(edge.points)
        species = Stream(terrain_seed, "street-species").fork(edge.species).below(4)
        for row in TREE_ROWS_MM.get(kind, ()):
            for d in range(TREE_START_MM, length, TREE_STEP_MM):
                point = place(d, row)
                if dry(d, point):
                    plants.append(tree(s.fork(f"tree{row}/{d}"), *point, species))
        if kind == "garden":
            half = STREET_MM // 2
            for side in (-1, 1):
                lawn = (0, half - 6_500, length, half) if side > 0 else (0, -half, length, -1_500)
                for x, y, variant, size in scatter(lawn, 4_500, (1, 2), 1_200,
                                                    s.fork(f"lawn{side}"), [], (2, 3)):  # fmt: skip
                    point = place(x, y)
                    if dry(x, point):
                        plants.append([*point, variant, size])
            for d in (12_000, 36_000):
                if d < length - END_MM and dry(d, place(d, 0)):
                    benches.append([*place(d, 2_100), (heading_at(d) + 270) % 360])
        if kind == "pedestrian":
            for d in (16_000, 32_000):
                if d < length - END_MM and dry(d, place(d, 0)):
                    benches.append([*place(d, 2_500), (heading_at(d) + 270) % 360])
                    plants.append(bush(s.fork(f"bush{d}"), *place(d, -2_500)))
        for k, d in enumerate(range(LAMP_START_MM, length - END_MM, LAMP_STEP_MM)):
            side = 1 if k % 2 == 0 else -1
            point = place(d, side * LAMP_OFFSET_MM[kind])
            if dry(d, point, 0):
                # The arm reaches across the corridor, towards its centre line.
                lamps.append([*point, (heading_at(d) + (270 if side > 0 else 90)) % 360])
        if kind in DRIVEABLE:
            ring = min(rings.get(c, 9) for c in edge.cells if c is not None)
            roads = road_strips(edge.points, kind)

            def on_road(car, strips=tuple(roads)) -> bool:
                """Every corner on the carriageway: on a curve a long vehicle may not be."""
                return any(all(contains_point(r, c) for c in vehicle_corners(car))
                           for r in strips)  # fmt: skip

            for lane, across in enumerate(LANES_MM[kind]):
                forward = across < 0  # right-hand traffic

                def lane_point(d, o=across, p=place):
                    return p(d, o)

                def lane_heading(d, ahead=forward, h=heading_at):
                    return h(d) if ahead else (h(d) + 180) % 360

                cars = plan_lane(0, length, lane_point, lane_heading, ring, s.fork(f"lane{lane}"),
                                 scale)  # fmt: skip
                vehicles += [
                    v for v in cars
                    if (not river or not point_near(river, v[:2], CAR_CLEARANCE_MM)) and on_road(v)
                ]  # fmt: skip
    intersections = []
    for node in nodes:
        canal = node.grid is not None and intersection_on_canal(*node.grid, water)
        wet = canal or bool(river and polygon_near(river, node.polygon))
        roundabout = None
        if node.roundabout:
            roundabout, ring_plants, ring_cars = plan_roundabout(node, props.fork(node.id))
            plants += ring_plants
            vehicles += ring_cars
        intersections.append({"id": node.id, "point": list(node.point),
                              "polygon": [list(p) for p in node.polygon],
                              "sidewalks": [[list(p) for p in w] for w in node.sidewalks],
                              "bridge": wet, "roundabout": roundabout})  # fmt: skip
    return {"streets": entries, "intersections": intersections, "plants": plants, "lamps": lamps,
            "vehicles": vehicles, "benches": benches}  # fmt: skip
