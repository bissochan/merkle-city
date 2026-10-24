"""City-wide traits with explicit rarities (docs/plan-format.md, "Traits").

Atmosphere comes from the dataset root, so any change to the data changes the
mood. Terrain comes from the first leaf, so appending data keeps the land.
Colours are OKLCH in integers: lightness and chroma in thousandths, hue in degrees.
"""

from collections.abc import Sequence
from typing import Any

from merkle_city.core.rng import Stream

TIME_OF_DAY = (("day", 55), ("sunset", 18), ("dawn", 12), ("night", 15))
SEASON = (("spring", 30), ("summer", 30), ("autumn", 25), ("winter", 15))
ARCHITECTURE = (("modern", 35), ("classic", 40), ("mixed", 25))
TERRAIN = (("inland", 25), ("river", 30), ("canal", 10), ("seafront", 20), ("lake", 15))
FOG_CHANCE = (1, 6)
VIEW = (("southeast", 25), ("southwest", 25), ("northwest", 25), ("northeast", 25))
"""The corner of the slab the camera looks from."""
LAYOUTS = (("grid", 30), ("warped", 18), ("diagonal", 18), ("radial", 17), ("organic", 17))
"""Street layouts (core/layouts.py); a canal keeps to the grid, whose lines it follows."""
FREE_LAYOUT_TERRAINS = ("inland", "river", "seafront", "lake")

# name -> walls (one per building, distinct within a block), accents (awnings, signs,
# balconies), roof, trim (window frames, cornices: light then dark).
PALETTES: dict[str, dict[str, Any]] = {
    "mediterranean": {
        "walls": [(640, 150, 40), (800, 130, 80), (870, 60, 85), (730, 110, 232), (640, 110, 190),
                  (720, 160, 30), (680, 100, 125), (920, 35, 90), (760, 120, 10), (740, 90, 300)],
        "accents": [(480, 140, 255), (570, 200, 27), (580, 150, 150), (860, 160, 95)],
        "roof": (560, 130, 40),
        "trim": [(960, 12, 90), (320, 30, 250)],
    },
    "pastel": {
        "walls": [(880, 80, 165), (860, 90, 55), (830, 80, 305), (930, 100, 100), (860, 80, 235),
                  (840, 90, 355), (810, 70, 140), (850, 100, 70), (870, 80, 200), (940, 40, 95)],
        "accents": [(630, 170, 10), (600, 150, 250), (680, 160, 145), (790, 160, 80)],
        "roof": (580, 70, 250),
        "trim": [(970, 10, 100), (380, 40, 260)],
    },
    "pop": {
        "walls": [(620, 210, 27), (740, 190, 55), (890, 180, 100), (720, 190, 145),
                  (620, 180, 255), (580, 180, 300), (700, 200, 350), (800, 140, 210),
                  (950, 10, 100), (420, 40, 260)],
        "accents": [(460, 160, 265), (960, 5, 100), (320, 20, 260), (870, 180, 95)],
        "roof": (430, 40, 260),
        "trim": [(965, 8, 100), (300, 20, 260)],
    },
    "nordic": {
        "walls": [(540, 140, 30), (780, 140, 85), (500, 90, 150), (580, 80, 245), (940, 15, 95),
                  (720, 20, 250), (720, 120, 70), (580, 90, 200), (600, 130, 45), (910, 90, 100)],
        "accents": [(430, 110, 250), (610, 160, 30), (330, 20, 60), (860, 130, 90)],
        "roof": (400, 40, 30),
        "trim": [(955, 12, 95), (300, 20, 40)],
    },
    "candy": {
        "walls": [(700, 210, 355), (800, 150, 190), (910, 180, 105), (760, 190, 55),
                  (620, 200, 300), (840, 200, 130), (780, 140, 235), (740, 180, 25),
                  (870, 120, 165), (960, 10, 100)],
        "accents": [(440, 190, 300), (580, 210, 15), (960, 5, 100), (340, 50, 270)],
        "roof": (520, 80, 300),
        "trim": [(970, 8, 100), (330, 40, 280)],
    },
}  # fmt: skip
PALETTE_WEIGHTS = (("mediterranean", 25), ("pastel", 20), ("pop", 20), ("nordic", 15),
                   ("candy", 20))  # fmt: skip


def _pick(stream: Stream, table: Sequence[tuple[str, int]]) -> str:
    return table[stream.weighted_index([weight for _, weight in table])][0]


def palette(name: str) -> dict[str, Any]:
    source = PALETTES[name]
    return {
        "name": name,
        "walls": [list(c) for c in source["walls"]],
        "accents": [list(c) for c in source["accents"]],
        "roof": list(source["roof"]),
        "trim": [list(c) for c in source["trim"]],
    }


def city_traits(root: bytes, terrain_seed: bytes) -> dict[str, Any]:
    atmosphere = Stream(root, "atmosphere")
    terrain = _pick(Stream(terrain_seed, "terrain"), TERRAIN)
    return {
        "time_of_day": _pick(atmosphere.fork("time_of_day"), TIME_OF_DAY),
        "season": _pick(atmosphere.fork("season"), SEASON),
        "fog": atmosphere.fork("fog").chance(*FOG_CHANCE),
        "architecture": _pick(atmosphere.fork("architecture"), ARCHITECTURE),
        "palette": palette(_pick(atmosphere.fork("palette"), PALETTE_WEIGHTS)),
        "view": _pick(atmosphere.fork("view"), VIEW),
        "terrain": terrain,
        "layout": _pick(Stream(terrain_seed, "layout"), LAYOUTS)
        if terrain in FREE_LAYOUT_TERRAINS
        else "grid",
    }
