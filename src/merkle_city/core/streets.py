"""Street corridors and intersections with their trees, lamps and traffic.

A corridor is sidewalk + carriageway + sidewalk, or quay + canal + quay on the
canal line. Whole grid lines are tree-lined (boulevards) with a chance drawn
from the terrain seed, and keep one species, so a street looks planted rather
than sprinkled; canal quays are always tree-lined. Everything here is seeded by
the terrain seed and the corridor id, so it is stable when data is appended.

A lamp is `[x, y, heading]`, the arm pointing across the corridor.
"""

from typing import Any

from merkle_city.core.greenery import tree
from merkle_city.core.layout import SIDEWALK_MM, STREET_MM, street_grid
from merkle_city.core.props import plan_lane
from merkle_city.core.rng import Stream
from merkle_city.core.water import QUAY_MM, Water, intersection_on_canal, on_canal

BOULEVARD_CHANCE = (2, 5)
STREET_TREE_STEP_MM = 8_000
STREET_TREE_START_MM = 4_000
LAMP_POSITIONS_MM = ((8_000, 1), (24_000, -1), (40_000, 1))
"""(distance along the corridor, side): lamps sit between the trees, alternating sides."""
LANE_OFFSET_MM = 2_250
CURB_INSET_MM = 600


def _along(rect, axis: str):
    """(start, centre line, place(distance, offset) -> (x, y)) for a corridor running along axis."""
    if axis == "y":
        centre = (rect[0] + rect[2]) // 2
        return rect[1], centre, lambda d, o: (centre + o, rect[1] + d)
    centre = (rect[1] + rect[3]) // 2
    return rect[0], centre, lambda d, o: (rect[0] + d, centre + o)


def plan_streets(
    cells: list[tuple[int, int]], rings: dict[tuple[int, int], int], water: Water,
    terrain_seed: bytes,
) -> dict[str, Any]:  # fmt: skip
    corridors, corners = street_grid(cells)
    lines = Stream(terrain_seed, "boulevards")
    props = Stream(terrain_seed, "street-props")
    entries, trees, lamps, vehicles = [], [], [], []
    for corridor_id, kind, i, j, rect in corridors:
        axis = "y" if kind == "v" else "x"
        canal = on_canal(kind, (i, j), water)
        line = lines.fork(f"{kind}{i if kind == 'v' else j}")
        planted = canal or line.chance(*BOULEVARD_CHANCE)
        species = line.below(4)  # one tree variant per line
        entries.append({"id": corridor_id, "rect": list(rect), "axis": axis,
                        "kind": "canal" if canal else "street", "trees": planted})  # fmt: skip
        s = props.fork(corridor_id)
        _, _, place = _along(rect, axis)
        half = STREET_MM // 2
        edge = QUAY_MM if canal else SIDEWALK_MM
        if planted:
            for side in (-1, 1):
                for d in range(STREET_TREE_START_MM, rect_length(rect), STREET_TREE_STEP_MM):
                    x, y = place(d, side * (half - edge // 2))
                    trees.append(tree(s.fork(f"tree{side}/{d}"), x, y, species))
        for d, side in LAMP_POSITIONS_MM:
            x, y = place(d, side * (half - edge + CURB_INSET_MM))
            heading = (180 if side > 0 else 0) if axis == "y" else (270 if side > 0 else 90)
            lamps.append([x, y, heading])
        if not canal:
            ring = min(rings.get(c, 9) for c in adjacent_cells(kind, i, j))
            for lane, offset in enumerate((-LANE_OFFSET_MM, LANE_OFFSET_MM)):
                forward = offset < 0  # right-hand traffic
                heading = (90 if forward else 270) if axis == "y" else (0 if forward else 180)

                def lane_point(d, o=offset, p=place):
                    return p(d, o)

                vehicles += plan_lane(0, rect_length(rect), lane_point, heading, ring,
                                      s.fork(f"lane{lane}"))  # fmt: skip
    intersections = [
        {"id": corner_id, "rect": list(rect), "bridge": intersection_on_canal(i, j, water)}
        for corner_id, i, j, rect in corners
    ]
    return {"streets": entries, "intersections": intersections, "trees": trees, "lamps": lamps,
            "vehicles": vehicles}  # fmt: skip


def rect_length(rect) -> int:
    return max(rect[2] - rect[0], rect[3] - rect[1])


def adjacent_cells(kind: str, i: int, j: int) -> list[tuple[int, int]]:
    return [(i, j), (i + 1, j)] if kind == "v" else [(i, j), (i, j + 1)]
