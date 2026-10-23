"""Trees and bushes: shared variants and scattering.

A plant is `[x, y, variant, scale_permille]`. Variants come from the terrain
seed, so a city keeps its species when data is appended; season colours are
left to the builder.
"""

from typing import Any

from merkle_city.core.geometry import Rect, contains
from merkle_city.core.rng import Stream

TREE_KINDS = (("round", 45), ("conifer", 25), ("poplar", 20), ("blossom", 10))
TREE_VARIANTS = 6
BUSH_VARIANTS = 2
TRUNK_MM = (1_500, 2_600)
CROWN_HEIGHT_MM = {
    "round": (3_200, 5_500),
    "conifer": (4_500, 8_000),
    "poplar": (5_000, 8_500),
    "blossom": (2_800, 4_200),
    "bush": (700, 1_300),
}
CROWN_RADIUS_MM = {
    "round": (1_800, 3_000),
    "conifer": (1_300, 2_200),
    "poplar": (800, 1_300),
    "blossom": (1_800, 2_600),
    "bush": (700, 1_200),
}
SCALE_PERMILLE = (850, 1_150)


def plan_variants(terrain_seed: bytes) -> list[dict[str, Any]]:
    """TREE_VARIANTS trees followed by BUSH_VARIANTS bushes."""
    stream = Stream(terrain_seed, "plant-variants")
    variants = []
    for index in range(TREE_VARIANTS + BUSH_VARIANTS):
        s = stream.fork(str(index))
        if index < TREE_VARIANTS:
            kind = TREE_KINDS[s.weighted_index([weight for _, weight in TREE_KINDS])][0]
            trunk = s.between(*TRUNK_MM)
        else:
            kind, trunk = "bush", 0
        variants.append(
            {
                "kind": kind,
                "trunk": trunk,
                "crown_height": s.between(*CROWN_HEIGHT_MM[kind]),
                "crown_radius": s.between(*CROWN_RADIUS_MM[kind]),
            }
        )
    return variants


def tree(stream: Stream, x: int, y: int, variant: int | None = None) -> list[int]:
    chosen = stream.below(TREE_VARIANTS) if variant is None else variant
    return [x, y, chosen, stream.between(*SCALE_PERMILLE)]


def bush(stream: Stream, x: int, y: int) -> list[int]:
    return [x, y, TREE_VARIANTS + stream.below(BUSH_VARIANTS), stream.between(*SCALE_PERMILLE)]


def scatter(
    rect: Rect,
    spacing: int,
    keep: tuple[int, int],
    inset: int,
    stream: Stream,
    avoid: list[Rect] = (),
    bushes: tuple[int, int] = (0, 1),
) -> list[list[int]]:
    """Jittered grid inside `rect` (inset): each point keeps a tree with probability
    `keep`, otherwise a bush with probability `bushes`. Points inside `avoid` are skipped."""
    x0, y0, x1, y1 = rect[0] + inset, rect[1] + inset, rect[2] - inset, rect[3] - inset
    if x1 <= x0 or y1 <= y0:
        return []
    jitter = spacing // 3
    plants = []
    for row in range((y1 - y0) // spacing + 1):
        for column in range((x1 - x0) // spacing + 1):
            point = stream.fork(f"{row}/{column}")
            x = min(x1, max(x0, x0 + column * spacing + point.between(-jitter, jitter)))
            y = min(y1, max(y0, y0 + row * spacing + point.between(-jitter, jitter)))
            if any(contains(r, (x, y, x, y)) for r in avoid):
                continue
            if point.chance(*keep):
                plants.append(tree(point, x, y))
            elif point.chance(*bushes):
                plants.append(bush(point, x, y))
    return plants
