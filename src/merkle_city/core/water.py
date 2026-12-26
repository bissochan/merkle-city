"""Water from the terrain seed: a winding river, a canal along one street line, a
seafront, or none.

Water depends only on the first leaf and uses absolute coordinates, so
appending data never moves it. A canal replaces the street corridors of one
grid line next to the centre block: their middle becomes water between two
quays, and the intersections on that line become bridges. A seafront puts the
sea beyond a promenade just outside the 3 × 3 city, on one side.
"""

from dataclasses import dataclass, replace

from merkle_city.core.geometry import Rect
from merkle_city.core.layout import HALF, PITCH_MM, STREET_MM
from merkle_city.core.river import River, plan_lake, plan_river
from merkle_city.core.rng import Stream

WORLD_HALF_MM = 1_000_000
QUAY_MM = 3_000
"""Each side of the canal; the water is the corridor minus both quays."""
PROMENADE_MM = 8_000
SEA_START_MM = PITCH_MM + HALF + STREET_MM + PROMENADE_MM
"""The sea begins beyond the outer corridors of a full 3 × 3 city and a promenade."""
PIER = (6_000, 36_000)
"""Width and length of the pier that carries a lighthouse."""
SIDES = ("north", "east", "south", "west")


@dataclass(frozen=True)
class Water:
    kind: str
    """`none`, `river`, `lake`, `canal` or `sea`."""
    line: tuple[str, int] | None = None
    """Canal only: the corridor line, `("h", j)` between rows j and j+1, or `("v", i)`."""
    side: str = ""
    """Sea only."""
    rects: tuple[Rect, ...] = ()
    """Water, in absolute coordinates, clipped to the world extent."""
    promenade: Rect | None = None
    river: River | None = None
    sea_start: int = SEA_START_MM
    """Sea only: how far from the centre the sea begins, beyond the promenade."""


def sea_side(terrain_seed: bytes) -> str:
    """The side a seafront's sea lies on."""
    return Stream(terrain_seed, "water").fork("side").choice(SIDES)


def plan_water(terrain: str, terrain_seed: bytes, reach: dict[str, int] | None = None,
               widen: int = 100) -> Water:  # fmt: skip
    """The water. `reach` gives how far the potential street network reaches on each side
    (mm from the centre): a seafront's promenade starts there. `widen` scales a river's
    or a lake's width, in percent."""
    stream = Stream(terrain_seed, "water")
    w = WORLD_HALF_MM
    if terrain == "river":
        river = plan_river(terrain_seed)
        return Water("river", river=replace(river, width=river.width * widen // 100))
    if terrain == "lake":
        lake = plan_lake(terrain_seed)
        return Water("lake", river=replace(lake, width=lake.width * widen // 100))
    if terrain == "canal":
        line = (stream.fork("axis").choice(("h", "v")), stream.fork("line").choice((-1, 0)))
        low = line[1] * PITCH_MM + HALF + QUAY_MM
        high = line[1] * PITCH_MM + HALF + STREET_MM - QUAY_MM
        rect = (-w, low, w, high) if line[0] == "h" else (low, -w, high, w)
        return Water("canal", line=line, rects=(rect,))
    if terrain == "seafront":
        side = sea_side(terrain_seed)
        p = reach[side] if reach else SEA_START_MM - PROMENADE_MM
        s = p + PROMENADE_MM
        sea = {"north": (-w, s, w, w), "east": (s, -w, w, w),
               "south": (-w, -w, w, -s), "west": (-w, -w, -s, w)}[side]  # fmt: skip
        promenade = {"north": (-w, p, w, s), "east": (p, -w, s, w),
                     "south": (-w, -s, w, -p), "west": (-s, -w, -p, w)}[side]  # fmt: skip
        return Water("sea", side=side, rects=(sea,), promenade=promenade, sea_start=s)
    return Water("none")


def on_canal(kind: str, index: tuple[int, int], water: Water) -> bool:
    """Whether a corridor (`kind` `v`/`h` at grid `(i, j)`) lies on the canal line."""
    if water.line is None:
        return False
    axis, position = water.line
    i, j = index
    return (axis == "h" and kind == "h" and j == position) or (
        axis == "v" and kind == "v" and i == position
    )


def intersection_on_canal(i: int, j: int, water: Water) -> bool:
    if water.line is None:
        return False
    axis, position = water.line
    return (axis == "h" and j == position) or (axis == "v" and i == position)


def pier(water: Water) -> Rect:
    """A pier from the promenade into the sea, on the city's centre line."""
    width, length = PIER
    s = water.sea_start
    return {
        "north": (-width // 2, s, width // 2, s + length),
        "south": (-width // 2, -s - length, width // 2, -s),
        "east": (s, -width // 2, s + length, width // 2),
        "west": (-s - length, -width // 2, -s, width // 2),
    }[water.side]
