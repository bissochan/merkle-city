"""Landmarks: at most one per city, chosen by the root, filling the centre block
(a fountain square, a ferris wheel, a chapel or a clock tower), plus a
lighthouse on a pier in some seafront cities.

They follow the root like the rest of the city's identity, so changing the data
can change them. The builder owns the shapes; the plan gives the kind, the
area and the height, and lists the plaza's trees and benches.
"""

from typing import Any

from merkle_city.core.greenery import tree
from merkle_city.core.layout import Block
from merkle_city.core.rng import Stream
from merkle_city.core.water import Water, pier

KINDS = (("fountain", 30), ("ferris_wheel", 20), ("chapel", 25), ("clock_tower", 25))
HEIGHT_MM = {
    "fountain": (5_000, 7_000),
    "ferris_wheel": (32_000, 42_000),
    "chapel": (22_000, 30_000),
    "clock_tower": (26_000, 36_000),
    "lighthouse": (16_000, 22_000),
}
CHANCE = (3, 4)
MIN_BLOCKS = 3
"""A block landmark needs at least this many blocks, so it never is the whole city."""
LIGHTHOUSE_CHANCE = (2, 5)
PLAZA_TREE_INSET_MM = 4_000


def plan_landmarks(root: bytes, blocks: list[Block], water: Water) -> tuple[list[dict], list, list]:
    """Landmarks, and the trees and benches around a block landmark."""
    stream = Stream(root, "landmarks")
    landmarks: list[dict[str, Any]] = []
    plants, benches = [], []
    if len(blocks) >= MIN_BLOCKS and stream.fork("present").chance(*CHANCE):
        kind = KINDS[stream.fork("kind").weighted_index([w for _, w in KINDS])][0]
        centre = blocks[0]
        landmarks.append({"id": "lm_0", "kind": kind, "block": 0, "rect": list(centre.rect),
                          "height": stream.fork("height").between(*HEIGHT_MM[kind])})  # fmt: skip
        x0, y0, x1, y1 = centre.rect
        i = PLAZA_TREE_INSET_MM
        for k, (x, y) in enumerate(((x0 + i, y0 + i), (x1 - i, y0 + i), (x0 + i, y1 - i),
                                    (x1 - i, y1 - i))):  # fmt: skip
            plants.append(tree(stream.fork(f"tree{k}"), x, y))
        cx, cy = (x0 + x1) // 2, (y0 + y1) // 2
        benches += [[cx, y0 + 9_000, 90], [cx, y1 - 9_000, 270], [x0 + 9_000, cy, 0],
                    [x1 - 9_000, cy, 180]]  # fmt: skip
    if water.kind == "sea" and stream.fork("lighthouse").chance(*LIGHTHOUSE_CHANCE):
        p = pier(water)
        landmarks.append({"id": f"lm_{len(landmarks)}", "kind": "lighthouse", "block": None,
                          "rect": list(p), "side": water.side,
                          "height": stream.fork("lighthouse-height").between(
                              *HEIGHT_MM["lighthouse"])})  # fmt: skip
    return landmarks, plants, benches
