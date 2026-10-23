"""Trees: a few shared variants placed in parks, gardens, avenue medians and the meadow.

Variants and avenue trees come from the terrain seed, park and garden trees from
their neighbourhood seed and lot id, so appending data keeps every existing
tree. Season colours are left to the builder (the `season` trait).
A tree is `[x, y, variant, scale_permille]`.
"""

from typing import Any

from merkle_city.core.geometry import Rect, contains, height, width
from merkle_city.core.rng import Stream

VARIANT_COUNT = 6
TREE_KINDS = (("round", 45), ("conifer", 35), ("poplar", 20))
TRUNK_MM = (1_500, 3_000)
CROWN_HEIGHT_MM = {"round": (3_500, 7_000), "conifer": (5_000, 10_000), "poplar": (6_000, 11_000)}
CROWN_RADIUS_MM = {"round": (2_000, 3_800), "conifer": (1_500, 2_800), "poplar": (900, 1_600)}
SCALE_PERMILLE = (800, 1_200)

PARK_SPACING_MM = 9_000
PARK_KEEP = (3, 4)
PARK_INSET_MM = 3_000
FILL_SPACING_MM = 14_000
FILL_KEEP = (1, 4)
FILL_INSET_MM = 4_000
GARDEN_MIN_DEPTH_MM = 4_000
GARDEN_CHANCE = (1, 2)
MEDIAN_SPACING_MM = 16_000
MEDIAN_END_CLEARANCE_MM = 18_000


def plan_variants(terrain_seed: bytes) -> list[dict[str, Any]]:
    stream = Stream(terrain_seed, "tree-variants")
    variants = []
    for index in range(VARIANT_COUNT):
        s = stream.fork(str(index))
        kind = TREE_KINDS[s.weighted_index([weight for _, weight in TREE_KINDS])][0]
        variants.append(
            {
                "kind": kind,
                "trunk": s.between(*TRUNK_MM),
                "crown_height": s.between(*CROWN_HEIGHT_MM[kind]),
                "crown_radius": s.between(*CROWN_RADIUS_MM[kind]),
            }
        )
    return variants


def _tree(stream: Stream, x: int, y: int) -> list[int]:
    return [x, y, stream.below(VARIANT_COUNT), stream.between(*SCALE_PERMILLE)]


def scatter(rect: Rect, spacing: int, keep: tuple[int, int], inset: int, stream: Stream,
            avoid: list[Rect] = ()) -> list[list[int]]:  # fmt: skip
    """Jittered grid inside `rect` (inset), keeping each point with probability keep."""
    x0, y0, x1, y1 = rect[0] + inset, rect[1] + inset, rect[2] - inset, rect[3] - inset
    if x1 <= x0 or y1 <= y0:
        return []
    jitter = spacing // 3
    trees = []
    for row in range((y1 - y0) // spacing + 1):
        for column in range((x1 - x0) // spacing + 1):
            point = stream.fork(f"{row}/{column}")
            if not point.chance(*keep):
                continue
            x = min(x1, x0 + column * spacing + point.between(-jitter, jitter))
            y = min(y1, y0 + row * spacing + point.between(-jitter, jitter))
            x, y = max(x0, x), max(y0, y)
            if not any(contains(r, (x, y, x, y)) for r in avoid):
                trees.append(_tree(point, x, y))
    return trees


def garden_trees(lot: Rect, footprint: Rect, stream: Stream) -> list[list[int]]:
    """At most one tree in each yard strip around a house that is deep enough."""
    strips = [
        (lot[0], lot[1], lot[2], footprint[1]),
        (lot[0], footprint[3], lot[2], lot[3]),
        (lot[0], footprint[1], footprint[0], footprint[3]),
        (footprint[2], footprint[1], lot[2], footprint[3]),
    ]
    trees = []
    for index, strip in enumerate(strips):
        if min(width(strip), height(strip)) < GARDEN_MIN_DEPTH_MM:
            continue
        s = stream.fork(str(index))
        if s.chance(*GARDEN_CHANCE):
            trees.append(_tree(s, (strip[0] + strip[2]) // 2, (strip[1] + strip[3]) // 2))
    return trees


def median_trees(avenue: Rect, stream: Stream) -> list[list[int]]:
    """A row along the centre line of a full-width avenue piece, clear of its ends."""
    along_y = height(avenue) > width(avenue)
    start, end = (avenue[1], avenue[3]) if along_y else (avenue[0], avenue[2])
    centre = (avenue[0] + avenue[2]) // 2 if along_y else (avenue[1] + avenue[3]) // 2
    trees = []
    position = start + MEDIAN_END_CLEARANCE_MM
    while position <= end - MEDIAN_END_CLEARANCE_MM:
        s = stream.fork(str(position))
        trees.append(_tree(s, centre, position) if along_y else _tree(s, position, centre))
        position += MEDIAN_SPACING_MM
    return trees
