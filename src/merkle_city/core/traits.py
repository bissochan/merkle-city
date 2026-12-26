"""City-wide traits with explicit rarities (docs/plan-format.md, "Traits").

The style comes from the dataset root and draws every other trait from its own
tables (core/styles.py). Atmosphere comes from the root too, so any change to the
data changes the mood. Terrain and layout come from the first leaf, so appending data
keeps the land as long as the style stays.
Colours are OKLCH in integers: lightness and chroma in thousandths, hue in degrees.
"""

from collections.abc import Sequence
from typing import Any

from merkle_city.core.elevation import SLOPES, view_of_crest
from merkle_city.core.rng import Stream
from merkle_city.core.styles import STYLE_WEIGHTS, STYLES
from merkle_city.core.water import sea_side

VIEW = (("southeast", 25), ("southwest", 25), ("northwest", 25), ("northeast", 25))
"""The corner of the slab the camera looks from."""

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
    "metro": {
        "walls": [(560, 130, 35), (640, 120, 45), (850, 55, 20), (880, 45, 85), (940, 20, 95),
                  (800, 15, 250), (620, 70, 240), (680, 80, 200), (960, 5, 250),
                  (480, 15, 260)],
        "accents": [(560, 150, 255), (650, 190, 30), (720, 110, 190), (860, 150, 95)],
        "roof": (520, 20, 260),
        "trim": [(960, 10, 90), (360, 20, 260)],
    },
    "roman": {
        "walls": [(930, 30, 85), (860, 60, 75), (800, 80, 60), (900, 40, 40), (960, 15, 90),
                  (760, 90, 55), (840, 50, 95), (880, 55, 30), (720, 60, 70),
                  (940, 25, 70)],
        "accents": [(520, 170, 28), (480, 120, 255), (700, 150, 55), (560, 90, 145)],
        "roof": (600, 150, 38),
        "trim": [(950, 20, 85), (420, 60, 40)],
    },
    "medieval": {
        "walls": [(930, 40, 90), (880, 60, 85), (900, 45, 70), (860, 70, 80), (950, 20, 95),
                  (820, 60, 75), (910, 35, 60), (870, 50, 95), (940, 30, 80),
                  (800, 50, 70)],
        "accents": [(560, 190, 28), (480, 150, 260), (820, 160, 90), (560, 130, 150)],
        "roof": (560, 130, 35),
        "trim": [(360, 50, 55), (280, 40, 50)],
    },
    "farm": {
        "walls": [(900, 120, 95), (780, 70, 240), (960, 15, 95), (560, 170, 30), (860, 90, 150),
                  (820, 110, 70), (700, 60, 230), (940, 50, 90), (600, 140, 35),
                  (880, 40, 200)],
        "accents": [(560, 180, 30), (500, 130, 255), (700, 160, 140), (850, 160, 85)],
        "roof": (520, 20, 250),
        "trim": [(970, 8, 95), (350, 30, 250)],
    },
    "solar": {
        "walls": [(960, 10, 100), (930, 30, 190), (900, 40, 90), (880, 50, 200), (950, 20, 150),
                  (860, 60, 180), (920, 35, 80), (940, 25, 220), (870, 45, 160),
                  (910, 30, 120)],
        "accents": [(860, 160, 95), (600, 150, 300), (700, 120, 190), (760, 150, 145)],
        "roof": (900, 20, 190),
        "trim": [(980, 5, 100), (520, 60, 200)],
    },
    "future": {
        "walls": [(970, 5, 250), (900, 50, 230), (820, 90, 225), (760, 110, 240), (950, 20, 210),
                  (700, 120, 300), (880, 60, 200), (940, 30, 250), (800, 80, 215),
                  (920, 40, 280)],
        "accents": [(640, 180, 230), (620, 220, 320), (860, 160, 195), (900, 180, 130)],
        "roof": (960, 10, 240),
        "trim": [(980, 5, 240), (420, 80, 300)],
    },
    "ruin": {
        "walls": [(870, 40, 80), (820, 50, 70), (780, 45, 60), (900, 30, 90), (750, 30, 75),
                  (840, 60, 65), (800, 20, 80), (880, 35, 95), (730, 40, 55),
                  (910, 25, 85)],
        "accents": [(640, 120, 45), (560, 90, 150), (700, 100, 75), (600, 60, 230)],
        "roof": (680, 80, 55),
        "trim": [(900, 25, 85), (520, 40, 60)],
    },
    "asian": {
        "walls": [(965, 10, 95), (930, 25, 85), (720, 120, 62), (620, 110, 52), (580, 200, 30),
                  (500, 175, 25), (900, 45, 80), (680, 105, 58), (540, 185, 28),
                  (950, 20, 90)],
        "accents": [(600, 210, 28), (820, 160, 85), (680, 130, 180), (750, 190, 55)],
        "roof": (300, 20, 260),
        "trim": [(940, 15, 90), (300, 40, 40)],
    },
    "neon": {
        "walls": [(300, 40, 270), (340, 50, 250), (280, 30, 300), (360, 60, 230),
                  (320, 20, 200), (400, 50, 280), (260, 30, 240), (380, 40, 320),
                  (300, 60, 215), (420, 30, 260)],
        "accents": [(650, 280, 345), (850, 160, 200), (900, 190, 100), (860, 240, 145)],
        "roof": (250, 20, 260),
        "trim": [(600, 40, 250), (200, 20, 260)],
    },
}  # fmt: skip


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
    name = _pick(Stream(root, "style"), STYLE_WEIGHTS)
    style = STYLES[name]
    atmosphere = Stream(root, "atmosphere")
    terrain = _pick(Stream(terrain_seed, "terrain"), style.terrain)
    slopes = _pick(Stream(terrain_seed, "slopes"), SLOPES)
    # A seafront on uneven ground ends in a cliff, seen from the sea.
    cliffs = slopes != "flat" and terrain == "seafront"
    if cliffs and slopes == "rocky":
        views = [v for v in VIEW if sea_side(terrain_seed) in v[0]]
    elif slopes != "flat":
        views = [v for v in VIEW if v[0] == view_of_crest(terrain_seed, terrain, slopes)]
    else:
        views = VIEW
    return {
        "style": name,
        "time_of_day": _pick(atmosphere.fork("time_of_day"), style.time_of_day),
        "season": _pick(atmosphere.fork("season"), style.season),
        "fog": atmosphere.fork("fog").chance(*style.fog),
        "rain": atmosphere.fork("rain").chance(*style.rain),
        "architecture": _pick(atmosphere.fork("architecture"), style.architecture),
        "palette": palette(_pick(atmosphere.fork("palette"), style.palettes)),
        "view": _pick(atmosphere.fork("view"), views),
        "terrain": terrain,
        "slopes": slopes,
        "cliffs": cliffs,
        "layout": _pick(Stream(terrain_seed, "layout"), style.layouts)
        if terrain in style.free_layout_terrains
        else "grid",
    }
