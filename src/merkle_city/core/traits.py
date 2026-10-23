"""City-wide traits with explicit rarities (docs/plan-format.md, "Traits").

Atmosphere comes from the dataset root, so any change to the data changes the
mood. Terrain comes from the first leaf, so appending data keeps the land.
Colours are OKLCH in integers: lightness and chroma in thousandths, hue in degrees.
"""

from collections.abc import Sequence
from typing import Any

from merkle_city.core.rng import Stream

TIME_OF_DAY = (("day", 50), ("sunset", 20), ("dawn", 15), ("night", 15))
SEASON = (("spring", 30), ("summer", 30), ("autumn", 25), ("winter", 15))
ARCHITECTURE = (("modern", 40), ("classic", 35), ("mixed", 25))
PALETTE_SCHEME = (("analogous", 40), ("complementary", 30), ("triadic", 20), ("monochrome", 10))
TERRAIN = (("inland", 40), ("river", 35), ("coast", 25))
FOG_CHANCE = (1, 5)

SCHEME_HUE_OFFSETS = {
    "analogous": (0, 30, 330),
    "complementary": (0, 180, 0),
    "triadic": (0, 120, 240),
    "monochrome": (0, 0, 0),
}
# role -> (hue slot, lightness range, chroma range); thousandths of OKLCH L and C.
PALETTE_ROLES = (
    ("wall_a", 0, (780, 900), (30, 80)),
    ("wall_b", 1, (700, 860), (40, 110)),
    ("wall_c", 2, (620, 800), (40, 120)),
    ("roof", 1, (380, 560), (60, 140)),
    ("accent", 2, (550, 720), (120, 200)),
    ("ground", 0, (600, 720), (20, 60)),
)


def _pick(stream: Stream, table: Sequence[tuple[str, int]]) -> str:
    return table[stream.weighted_index([weight for _, weight in table])][0]


def _palette(stream: Stream) -> dict[str, Any]:
    scheme = _pick(stream.fork("scheme"), PALETTE_SCHEME)
    base_hue = stream.fork("hue").below(360)
    offsets = SCHEME_HUE_OFFSETS[scheme]
    colours = {}
    for role, slot, (l_min, l_max), (c_min, c_max) in PALETTE_ROLES:
        role_stream = stream.fork(role)
        colours[role] = [
            role_stream.between(l_min, l_max),
            role_stream.between(c_min, c_max),
            (base_hue + offsets[slot]) % 360,
        ]
    return {"scheme": scheme, "oklch": colours}


def city_traits(root: bytes, terrain_seed: bytes) -> dict[str, Any]:
    atmosphere = Stream(root, "atmosphere")
    return {
        "time_of_day": _pick(atmosphere.fork("time_of_day"), TIME_OF_DAY),
        "season": _pick(atmosphere.fork("season"), SEASON),
        "fog": atmosphere.fork("fog").chance(*FOG_CHANCE),
        "architecture": _pick(atmosphere.fork("architecture"), ARCHITECTURE),
        "palette": _palette(atmosphere.fork("palette")),
        "terrain": _pick(Stream(terrain_seed, "terrain"), TERRAIN),
    }
