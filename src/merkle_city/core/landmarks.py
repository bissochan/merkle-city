"""Landmarks: recognisable buildings chosen by the root, at least one per city.

- One major landmark may fill a dry block (the centre block when it can):
  a fountain square, a ferris wheel, a chapel, a clock tower, a TV tower, a
  triumphal arch, an obelisk, a statue, a domed cathedral, a theatre, a glass
  dome museum or a small stadium.
- Minor landmarks stand in the countryside around the city: a radio mast, a
  windmill, a water tower or an observatory; a seafront may add a lighthouse
  at the end of a pier.

Every city gets at least one. They follow the root like the rest of the city's
identity, so changing the data can change them. The builder owns the shapes;
the plan gives the kind, the area and the height.
"""

from typing import Any

from merkle_city.core.geometry import Rect, overlaps
from merkle_city.core.greenery import tree
from merkle_city.core.layout import Block
from merkle_city.core.river import BANK_MM, polygon_near, rect_near
from merkle_city.core.rng import Stream
from merkle_city.core.water import Water, pier

MAJOR = (
    ("fountain", 12), ("ferris_wheel", 10), ("chapel", 10), ("clock_tower", 10),
    ("tv_tower", 12), ("triumphal_arch", 10), ("obelisk", 8), ("statue", 8),
    ("cathedral", 10), ("theatre", 8), ("museum", 8), ("stadium", 6),
)  # fmt: skip
MINOR = (("radio_mast", 30), ("windmill", 30), ("water_tower", 25), ("observatory", 15))
HEIGHT_MM = {
    "fountain": (5_000, 7_000), "ferris_wheel": (32_000, 42_000), "chapel": (22_000, 30_000),
    "clock_tower": (26_000, 36_000), "tv_tower": (70_000, 95_000),
    "triumphal_arch": (18_000, 24_000), "obelisk": (22_000, 30_000), "statue": (10_000, 14_000),
    "cathedral": (28_000, 36_000), "theatre": (14_000, 18_000), "museum": (14_000, 20_000),
    "stadium": (10_000, 14_000), "lighthouse": (16_000, 22_000),
    "radio_mast": (40_000, 60_000), "windmill": (14_000, 18_000),
    "water_tower": (18_000, 24_000), "observatory": (10_000, 13_000),
    "amphitheatre": (14_000, 18_000), "grand_temple": (16_000, 22_000),
    "colonnade": (8_000, 10_000), "column": (22_000, 28_000), "villa": (7_000, 9_000),
    "tholos": (9_000, 12_000), "forum": (12_000, 16_000), "roman_theatre": (12_000, 16_000),
    "circus": (8_000, 11_000), "castle": (22_000, 30_000),
    "gothic_cathedral": (26_000, 34_000),
    "grain_elevator": (22_000, 30_000), "wind_pump": (10_000, 13_000),
    "wind_turbine": (30_000, 40_000), "supertrees": (22_000, 32_000),
    "biodome": (16_000, 22_000), "geodesic": (14_000, 18_000), "wind_tower": (40_000, 55_000),
    "greenhouse_farm": (5_000, 6_000), "space_needle": (50_000, 70_000),
    "sphere": (22_000, 30_000), "sculpture_fountain": (14_000, 20_000),
    "sky_arch": (40_000, 55_000), "spaceport": (8_000, 10_000), "solar_field": (2_000, 3_000),
    "radar": (12_000, 16_000), "step_pyramid": (18_000, 26_000),
    "waterfall_temple": (14_000, 18_000), "ruined_arena": (10_000, 14_000),
    "great_gate": (16_000, 22_000), "broken_tower": (8_000, 14_000),
    "stone_circle": (3_000, 4_500), "broken_aqueduct": (8_000, 11_000),
    "market_square": (6_000, 8_000), "pagoda": (24_000, 32_000), "tenshu": (20_000, 28_000),
    "sect_hall": (14_000, 20_000), "lake_pavilion": (8_000, 12_000),
    "hanging_temple": (16_000, 22_000), "peak_pavilion": (20_000, 30_000),
    "waterfall_shrine": (12_000, 16_000), "paifang": (8_000, 11_000),
    "town_hall": (24_000, 32_000), "gallows": (4_000, 5_000), "farmstead": (6_000, 8_000),
}  # fmt: skip
MINOR_SIZE_MM = {"radio_mast": 10_000, "windmill": 10_000, "water_tower": 12_000,
                 "observatory": 14_000, "villa": 18_000, "tholos": 12_000,
                 "gallows": 10_000, "farmstead": 22_000, "wind_pump": 8_000,
                 "wind_turbine": 12_000, "greenhouse_farm": 20_000, "spaceport": 22_000,
                 "solar_field": 22_000, "radar": 12_000, "broken_tower": 12_000,
                 "stone_circle": 16_000, "broken_aqueduct": 22_000, "hanging_temple": 16_000,
                 "peak_pavilion": 12_000, "waterfall_shrine": 18_000,
                 "paifang": 10_000}  # fmt: skip
MAJOR_CHANCE = (3, 4)
BIG_CITY_SCALE = 2
"""From this scale on, a city always has a major landmark and more minor ones."""
MIN_BLOCKS = 3
"""A block landmark needs at least this many blocks, unless it is the only landmark."""
LIGHTHOUSE_CHANCE = (2, 5)
MINOR_COUNT = (0, 2)
MARGIN_MM = 4_000
PLAZA_TREE_INSET_MM = 4_000
WITH_PLAZA = ("fountain", "ferris_wheel", "clock_tower", "tv_tower", "triumphal_arch",
              "obelisk", "statue", "museum", "colonnade", "column")  # fmt: skip


def _pick(stream: Stream, table) -> str:
    return table[stream.weighted_index([w for _, w in table])][0]


def choose_major(
    root: bytes, blocks: list[Block], water: Water, scale: int = 0,
    sites: dict[int, tuple[Rect, list]] | None = None, kinds_table=MAJOR,
    always: bool = False,
) -> dict[str, Any] | None:  # fmt: skip
    """The major landmark and its block, decided before blocks are planned. `sites` gives
    each block's landmark rectangle and its polygons when it is not its cell's square."""
    stream = Stream(root, "landmarks")

    def wet(b: Block) -> bool:
        if not water.river:
            return False
        if sites is None:
            return rect_near(water.river, b.rect, BANK_MM)
        return any(polygon_near(water.river, part, BANK_MM) for part in sites[b.index][1])

    dry = [b for b in blocks if not wet(b)]
    chance = (1, 1) if scale >= BIG_CITY_SCALE or always else MAJOR_CHANCE
    few = len(blocks) < MIN_BLOCKS and not always
    if not dry or few or not stream.fork("major").chance(*chance):
        return None
    return _major(stream, dry[0], sites, kinds_table)


def _major(stream: Stream, block: Block, sites=None, kinds_table=MAJOR) -> dict[str, Any]:
    kind = _pick(stream.fork("major-kind"), kinds_table)
    rect = sites[block.index][0] if sites else block.rect
    return {"id": "lm_major", "kind": kind, "block": block.index, "rect": list(rect),
            "height": stream.fork("major-height").between(*HEIGHT_MM[kind])}  # fmt: skip


def plaza_dressing(landmark: dict[str, Any], stream: Stream) -> tuple[list, list]:
    """Trees at the plaza corners and benches facing the centre, for plaza landmarks."""
    if landmark["kind"] not in WITH_PLAZA:
        return [], []
    x0, y0, x1, y1 = landmark["rect"]
    i = PLAZA_TREE_INSET_MM
    corners = ((x0 + i, y0 + i), (x1 - i, y0 + i), (x0 + i, y1 - i), (x1 - i, y1 - i))
    plants = [tree(stream.fork(f"plaza-tree{k}"), x, y) for k, (x, y) in enumerate(corners)]
    cx, cy = (x0 + x1) // 2, (y0 + y1) // 2
    benches = [[cx, y0 + 9_000, 90], [cx, y1 - 9_000, 270], [x0 + 9_000, cy, 0],
               [x1 - 9_000, cy, 180]]  # fmt: skip
    return plants, benches


def _spot(fill: list[list[int]], size: int, taken: list[Rect], water: Water, stream: Stream):
    """A free square of `size` in the countryside, clear of water and other landmarks."""
    need = size + 2 * MARGIN_MM
    pieces = [p for p in fill if p[2] - p[0] >= need and p[3] - p[1] >= need]
    for attempt, piece in enumerate(stream.shuffled(pieces) * 3):
        s = stream.fork(f"spot{attempt}")
        x = s.between(piece[0] + MARGIN_MM, piece[2] - MARGIN_MM - size)
        y = s.between(piece[1] + MARGIN_MM, piece[3] - MARGIN_MM - size)
        rect = (x, y, x + size, y + size)
        grown = (x - MARGIN_MM, y - MARGIN_MM, x + size + MARGIN_MM, y + size + MARGIN_MM)
        if any(overlaps(grown, t) for t in taken):
            continue
        if water.river and rect_near(water.river, rect, BANK_MM + MARGIN_MM):
            continue
        if any(overlaps(rect, w) for w in water.rects):
            continue
        return rect
    return None


def choose_minor(root: bytes, fill: list[list[int]], water: Water, has_major: bool,
                 scale: int = 0, taken: list[Rect] | None = None,
                 kinds_table=MINOR, count_range=MINOR_COUNT) -> list[dict]:  # fmt: skip
    """Countryside landmarks and the lighthouse; at least one when there is no major one."""
    stream = Stream(root, "landmarks")
    landmarks: list[dict[str, Any]] = []
    taken = list(taken or [])
    if water.kind == "sea" and stream.fork("lighthouse").chance(*LIGHTHOUSE_CHANCE):
        p = pier(water)
        landmarks.append({"id": "lm_lighthouse", "kind": "lighthouse", "block": None,
                          "rect": list(p), "side": water.side,
                          "height": stream.fork("lighthouse-height").between(
                              *HEIGHT_MM["lighthouse"])})  # fmt: skip
    low, high = count_range
    count = stream.fork("minor-count").between(low, high + scale // 2)
    if not has_major and not landmarks:
        count = max(count, 1)
    kinds = stream.fork("minor-kinds")
    for k in range(count):
        kind = _pick(kinds, kinds_table)
        rect = _spot(fill, MINOR_SIZE_MM[kind], taken, water, stream.fork(f"minor{k}"))
        if rect is None:
            continue
        taken.append(rect)
        height = stream.fork(f"minor{k}-height").between(*HEIGHT_MM[kind])
        landmarks.append({"id": f"lm_minor{k}", "kind": kind, "block": None, "rect": list(rect),
                          "height": height})  # fmt: skip
    return landmarks


def fallback_major(root: bytes, blocks: list[Block], sites=None,
                   kinds_table=MAJOR) -> dict[str, Any]:  # fmt: skip
    """When nothing else could be placed, the first block carries a major landmark."""
    return _major(Stream(root, "landmarks-fallback"), blocks[0], sites, kinds_table)
