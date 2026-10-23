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
from the corridor's low edge.

A lamp is `[x, y, heading]`, the arm pointing across the corridor.
"""

from typing import Any

from merkle_city.core.geometry import touches
from merkle_city.core.greenery import bush, scatter, tree
from merkle_city.core.layout import STREET_MM, street_grid
from merkle_city.core.props import plan_lane
from merkle_city.core.river import BANK_MM, crossings, point_near, rect_near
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
LAMP_POSITIONS_MM = ((8_000, 1), (24_000, -1), (40_000, 1))
"""(distance along the corridor, side): lamps sit between the trees, alternating sides."""
BOULEVARD_LINE = (1, 6)
OUTER_KINDS = (("street", 80), ("lane", 20))
INNER_KINDS = (("street", 45), ("lane", 15), ("pedestrian", 25), ("garden", 15))
BRIDGE_MARGIN_MM = 2_000
CAR_CLEARANCE_MM = 8_000
"""Vehicles keep this far from the water's edge, clear of bridges and their ramps."""


def _along(rect, axis: str):
    """place(distance, offset) -> (x, y) for a corridor running along axis."""
    if axis == "y":
        centre = (rect[0] + rect[2]) // 2
        return lambda d, o: (centre + o, rect[1] + d)
    centre = (rect[1] + rect[3]) // 2
    return lambda d, o: (rect[0] + d, centre + o)


def _pick(stream: Stream, table) -> str:
    return table[stream.weighted_index([w for _, w in table])][0]


def rect_length(rect) -> int:
    return max(rect[2] - rect[0], rect[3] - rect[1])


def adjacent_cells(kind: str, i: int, j: int) -> list[tuple[int, int]]:
    return [(i, j), (i + 1, j)] if kind == "v" else [(i, j), (i, j + 1)]


def corridor_kind(grid: str, i: int, j: int, inner: bool, water: Water, seed: bytes) -> str:
    if on_canal(grid, (i, j), water):
        return "canal"
    line = Stream(seed, "boulevard-lines").fork(f"{grid}{i if grid == 'v' else j}")
    if line.chance(*BOULEVARD_LINE):
        return "boulevard"
    choice = Stream(seed, "corridor-kind").fork(f"{grid}/{i}/{j}")
    return _pick(choice, INNER_KINDS if inner else OUTER_KINDS)


def connect(kinds: dict[str, str], corridors, corners) -> None:
    """Turn walkways into streets, in id order, until the driveable corridors form one
    network. Rarely needed: only when the canal takes an outer corridor."""
    ends = {cid: [k for k, *_, r in corners if touches(rect, r)]
            for cid, _, _, _, rect in corridors}  # fmt: skip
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
    cells: list[tuple[int, int]], rings: dict[tuple[int, int], int], water: Water,
    terrain_seed: bytes, scale: int = 0,
) -> dict[str, Any]:  # fmt: skip
    corridors, corners = street_grid(cells)
    occupied = set(cells)
    props = Stream(terrain_seed, "street-props")
    river = water.river
    entries, plants, lamps, vehicles, benches = [], [], [], [], []
    kinds = {}
    for corridor_id, grid, i, j, _ in corridors:
        inner = all(c in occupied for c in adjacent_cells(grid, i, j))
        kinds[corridor_id] = corridor_kind(grid, i, j, inner, water, terrain_seed)
    connect(kinds, corridors, corners)
    for corridor_id, grid, i, j, rect in corridors:
        axis = "y" if grid == "v" else "x"
        neighbours = adjacent_cells(grid, i, j)
        kind = kinds[corridor_id]
        spans = crossings(river, rect, axis, BRIDGE_MARGIN_MM) if river else []
        entries.append({"id": corridor_id, "rect": list(rect), "axis": axis, "kind": kind,
                        "bridges": spans})  # fmt: skip
        start = rect[1] if axis == "y" else rect[0]
        on_bridge = [(a - start - 3_000, b - start + 3_000) for a, b in spans]

        def dry(d: int, point, margin: int = BANK_MM, bridged=tuple(on_bridge)) -> bool:
            if any(a <= d <= b for a, b in bridged):
                return False
            return not (river and point_near(river, point, margin))

        s = props.fork(corridor_id)
        place = _along(rect, axis)
        length = rect_length(rect)
        species = Stream(terrain_seed, "street-species").fork(f"{grid}{i}{j}").below(4)
        for row in TREE_ROWS_MM.get(kind, ()):
            for d in range(TREE_START_MM, length, TREE_STEP_MM):
                point = place(d, row)
                if dry(d, point):
                    plants.append(tree(s.fork(f"tree{row}/{d}"), *point, species))
        if kind == "garden":
            half = STREET_MM // 2
            for side in (-1, 1):
                lawn = (0, half - 6_500, length, half) if side > 0 else (0, -half, length, -1_500)
                for x, y, variant, scale in scatter(lawn, 4_500, (1, 2), 1_200,
                                                    s.fork(f"lawn{side}"), [], (2, 3)):  # fmt: skip
                    point = place(x, y)
                    if dry(x, point):
                        plants.append([*point, variant, scale])
            for d in (12_000, 36_000):
                if dry(d, place(d, 0)):
                    benches.append([*place(d, 2_100), 270 if axis == "x" else 180])
        if kind == "pedestrian":
            for d in (16_000, 32_000):
                if dry(d, place(d, 0)):
                    benches.append([*place(d, 2_500), 270 if axis == "x" else 180])
                    plants.append(bush(s.fork(f"bush{d}"), *place(d, -2_500)))
        for d, side in LAMP_POSITIONS_MM:
            point = place(d, side * LAMP_OFFSET_MM[kind])
            if dry(d, point, 0):
                heading = (180 if side > 0 else 0) if axis == "y" else (270 if side > 0 else 90)
                lamps.append([*point, heading])
        if kind in DRIVEABLE:
            ring = min(rings.get(c, 9) for c in neighbours)
            for lane, offset in enumerate(LANES_MM[kind]):
                forward = offset < 0  # right-hand traffic
                heading = (90 if forward else 270) if axis == "y" else (0 if forward else 180)

                def lane_point(d, o=offset, p=place):
                    return p(d, o)

                cars = plan_lane(0, length, lane_point, heading, ring, s.fork(f"lane{lane}"),
                                 scale)  # fmt: skip
                vehicles += [
                    v for v in cars if not river or not point_near(river, v[:2], CAR_CLEARANCE_MM)
                ]
    intersections = []
    for corner_id, i, j, rect in corners:
        wet = intersection_on_canal(i, j, water) or bool(river and rect_near(river, rect))
        intersections.append({"id": corner_id, "rect": list(rect), "bridge": wet})
    return {"streets": entries, "intersections": intersections, "plants": plants, "lamps": lamps,
            "vehicles": vehicles, "benches": benches}  # fmt: skip
