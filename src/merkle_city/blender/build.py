"""Blender-side builder: translate a city plan JSON into geometry, a render and a glb.

Runs inside Blender's own Python (`blender --background --python build.py -- ...`).
It must stay self-contained: stdlib, bpy, bmesh and mathutils only, never
`merkle_city`. It adds no randomness; everything comes from the plan, including
which windows are lit (see `window_is_lit`, specified in docs/plan-format.md).
The builder owns shapes and colours of materials the plan does not name
(asphalt, glass, foliage by season...).

Geometry uses the data API and bmesh only. bpy.ops is limited to file output
(save, render, glTF export).
"""

import argparse
import json
import math
import sys
import time
from pathlib import Path

import bmesh
import bpy
from mathutils import Euler, Matrix, Vector
from mathutils.bvhtree import BVHTree

MM = 1 / 1000
COLOUR_LAYER = "Col"
BASE, EMISSIVE, GLOSS = 0, 1, 2
"""Material slots: BASE for everything, EMISSIVE for lit windows, signs and lamp heads,
GLOSS for water, which reflects the city a little."""
LIT_STRENGTH = 2.2

# Heights (m). The carriageway is at 0; sidewalks, quays and blocks are raised.
GROUND_BOTTOM = -3.0
CURB = 0.18
GRASS = 0.24
WATER_LEVEL = -1.1
MARK = 0.02

STRATA = ((0.14, (0.80, 0.68, 0.46)), (0.46, (0.44, 0.28, 0.15)), (0.40, (0.30, 0.19, 0.11)))
"""Slab layers under the ground: share of the depth and colour, top to bottom."""
SLAB_DEPTH_SHARE = 0.07

ASPHALT = (0.10, 0.10, 0.11)
SIDEWALK = (0.60, 0.58, 0.55)
CURB_SIDE = (0.42, 0.41, 0.40)
LOT_PAVING = (0.66, 0.63, 0.58)
PLAZA = (0.78, 0.70, 0.56)
PAVING = (0.72, 0.66, 0.56)
PAVING_JOINT = (0.60, 0.54, 0.45)
CONCRETE = (0.72, 0.72, 0.70)
BEACON = (1.0, 0.12, 0.08)
BRIDGE_REACH = 4.0
"""How far (m) a deck runs past the span where the corridor's centre line is wet."""
BANK_SLOPE = 0.54
"""Rise over run of the river's banks, from the bed to the ground."""
MUD_LINE = 0.35
"""Height (m) above the water where the muddy bank turns to grass."""
CUTTER_TOP = 1.0
"""Above any ground near the river, so the channel cuts through all of it."""
WATER_REACH = 0.3
"""How far (m) the water surface runs past the river's width, into the banks."""
RIVER_BED = -2.2
REED_STEP = 4
REED_BY_SEASON = {"spring": (0.32, 0.55, 0.16), "summer": (0.30, 0.48, 0.14),
                  "autumn": (0.62, 0.50, 0.20), "winter": (0.60, 0.55, 0.42)}  # fmt: skip
PLAZA_RING = (0.62, 0.52, 0.40)
LINE_YELLOW = (0.95, 0.68, 0.05)
LINE_WHITE = (0.88, 0.88, 0.86)
QUAY = (0.62, 0.56, 0.46)
STONE = (0.70, 0.66, 0.58)
BANK = (0.46, 0.34, 0.22)
WATER = (0.04, 0.34, 0.46)
WATER_ROUGHNESS = 0.12
FOAM = (0.70, 0.84, 0.88)
DECK = (0.52, 0.36, 0.22)
GLASS = (0.10, 0.17, 0.24)
CURTAIN_GLASS = (0.18, 0.34, 0.48)
DOOR = (0.10, 0.07, 0.06)
FLAT_ROOF = (0.78, 0.76, 0.72)
STEEL = (0.30, 0.31, 0.33)
TANK = (0.50, 0.34, 0.20)
HEDGE = (0.10, 0.30, 0.08)
WOOD = (0.48, 0.30, 0.16)
LAMP_POST = (0.16, 0.18, 0.17)
LIT_WINDOW = (1.0, 0.76, 0.42)
LAMP_LIGHT = (1.0, 0.82, 0.52)
LAMP_WATTS = {"dawn": 500, "sunset": 700, "night": 1600}
"""Spot light power under each lamp head, by time of day."""
LAMP_CONE = 110
LAMP_REACH = 1.0
"""Distance (m) from the post to the lamp head along the arm."""
LAMP_HEAD = 4.25
TYRE = (0.06, 0.06, 0.06)
HEADLIGHT = (1.0, 0.95, 0.80)
FLOWERS = ((0.95, 0.25, 0.30), (0.98, 0.80, 0.15), (0.75, 0.35, 0.90), (1.0, 0.55, 0.20))
TRUNK = (0.30, 0.18, 0.09)
SNOW = (0.88, 0.90, 0.94)

GRASS_BY_SEASON = {
    "spring": (0.30, 0.58, 0.16),
    "summer": (0.22, 0.50, 0.12),
    "autumn": (0.48, 0.44, 0.13),
    "winter": SNOW,
}
FOLIAGE_BY_SEASON = {
    "spring": {"round": (0.36, 0.66, 0.16), "poplar": (0.42, 0.68, 0.18),
               "conifer": (0.08, 0.30, 0.12), "blossom": (0.98, 0.58, 0.74),
               "bush": (0.24, 0.52, 0.12)},
    "summer": {"round": (0.16, 0.44, 0.08), "poplar": (0.22, 0.50, 0.10),
               "conifer": (0.06, 0.26, 0.10), "blossom": (0.20, 0.48, 0.10),
               "bush": (0.14, 0.40, 0.08)},
    "autumn": {"round": (0.92, 0.42, 0.06), "poplar": (0.96, 0.72, 0.10),
               "conifer": (0.06, 0.24, 0.10), "blossom": (0.86, 0.22, 0.10),
               "bush": (0.70, 0.30, 0.08)},
    "winter": {"round": SNOW, "poplar": (0.42, 0.32, 0.22), "conifer": (0.10, 0.26, 0.14),
               "blossom": SNOW, "bush": (0.80, 0.84, 0.88)},
}  # fmt: skip
TREE_SEGMENTS = 7

SUN = {
    "day": ((1.0, 0.96, 0.90), 3.6, 52),
    "dawn": ((1.0, 0.80, 0.64), 2.6, 18),
    "sunset": ((1.0, 0.66, 0.44), 2.6, 15),
    "night": ((0.58, 0.66, 1.0), 0.5, 45),
}
AMBIENT = {
    "day": ((0.78, 0.84, 0.95), 1.0),
    "dawn": ((0.86, 0.72, 0.70), 0.9),
    "sunset": ((0.90, 0.62, 0.48), 0.9),
    "night": ((0.12, 0.15, 0.30), 0.9),
}
"""World light (colour, strength); the backdrop the camera sees is SKY."""
SKY = {
    "day": ((0.46, 0.62, 0.84), (0.90, 0.93, 0.96)),
    "dawn": ((0.86, 0.74, 0.72), (0.97, 0.90, 0.86)),
    "sunset": ((0.86, 0.60, 0.48), (0.98, 0.84, 0.70)),
    "night": ((0.006, 0.009, 0.03), (0.05, 0.06, 0.13)),
}
"""Backdrop gradient (top, bottom), painted by the compositor behind the transparent render."""
FOG = {
    "day": (0.84, 0.87, 0.91),
    "dawn": (0.90, 0.80, 0.78),
    "sunset": (0.92, 0.72, 0.60),
    "night": (0.10, 0.12, 0.22),
}
FOG_STRENGTH = (0.06, 0.30)
"""Haze over the whole slab and added towards its far end, when the city has the `fog` trait."""
DOF_FSTOP = 2.4
"""Tilt-shift: depth of field focused on the slab's centre, for a REFERENCE_SCALE frame."""
REFERENCE_SCALE = 380.0
GLARE = {"day": None, "dawn": 1.4, "sunset": 1.4, "night": 0.9}
"""Bloom threshold on lit windows, signs, lamps and beacons; no bloom by day."""
STARS = 0.035
"""Share of the night sky's Voronoi cells that hold a visible star."""
CLOUD = {"day": (0.97, 0.97, 0.98), "dawn": (0.98, 0.88, 0.86), "sunset": (0.99, 0.82, 0.74),
         "night": (0.42, 0.46, 0.62)}  # fmt: skip
BIRD = (0.16, 0.16, 0.18)
VIEW_TRANSFORM, VIEW_LOOK, EXPOSURE = "Standard", "Medium High Contrast", -0.2
"""A little more contrast than the plain sRGB transform, keeping the palette saturated."""
OVERLAY_INK = {"day": 0.10, "dawn": 0.10, "sunset": 0.10, "night": 0.75}
WET_ROUGHNESS = 0.3
ROMAN_ROADS = False
"""Earthen carriageways paved with stones down the middle, without markings."""
BASALT = ((0.46, 0.45, 0.43), (0.54, 0.52, 0.49), (0.40, 0.39, 0.38))
CARTS = False
NO_LAMPS = False
"""No street lights at all."""
BROKEN_BRIDGES = False
"""Bridges fallen in the middle, with stepping stones across."""
PALMS = False
"""Poplars and blossom trees drawn as palms."""
AIRSHIPS = False
SHUTTLES = False
"""Flying shuttles in the sky (render only)."""
"""White airships in the sky (render only)."""
TRACTORS = False
"""Vehicles drawn as tractors and pickups."""
POLES = False
"""Street lights drawn as wooden utility poles."""
DIRT_ROADS = False
TRACK = (0.40, 0.31, 0.20)
"""A worn earth footpath."""
WOODEN_BRIDGES = False
"""Bridges of planks on timber trestles."""
"""Beaten-earth carriageways without markings."""
LANTERNS = False
"""Street lights drawn as lanterns on wooden posts."""
CONIFERS = False
"""Round crowns and blossom drawn as deciduous trees and firs, for northern towns."""
WALL_STONE = (0.86, 0.80, 0.68)
MEDITERRANEAN = False
"""Stone pines, cypresses and olives; vineyards and olive groves; horti in the parks."""
STALLS = False
"""Market stalls instead of café tables."""
GALLEYS = False
ROMAN_BRIDGES = False
VINE = (0.30, 0.42, 0.16)
AMPHORA = (0.66, 0.36, 0.20)
"""Vehicles drawn as wooden carts (a style's look turns them on)."""
BRAZIERS = False
"""Street lights drawn as braziers."""
SUSPENSION = False
"""Suspension towers and cables on river bridges (a style's look turns them on)."""
TOWER_HEIGHT = 16.0
ASIAN_BRIDGES = False
"""Humped stone bridges with red railings."""
SAMPANS = False
"""Boats drawn as covered sampans."""
STONE_LANTERNS = False
"""Street lights drawn as stone lanterns."""
PADDIES = False
"""Fields drawn as flooded rice paddies and orchards as rows of tea bushes."""
ROCKY_SLOPES = False
"""Steep slopes drawn as bare rock and moss, gentler ones in terraced bands."""
GROVES = False
"""Poplars drawn as bamboo clumps and conifers as wind-shaped pines."""
ASIAN_ROOFS = False
"""Curved tiled roofs on the wall towers."""
SKYBRIDGE = (0.20, 0.21, 0.25)
"""Rain leaves every surface glossy enough to catch the neon."""

LOOKS = {
    "asian": {
        "ASIAN_BRIDGES": True,
        "SAMPANS": True,
        "STONE_LANTERNS": True,
        "PADDIES": True,
        "ROCKY_SLOPES": True,
        "GROVES": True,
        "ASIAN_ROOFS": True,
        "CARTS": True,
        "STALLS": True,
        "ASPHALT": (0.82, 0.66, 0.42),
        "LINE_WHITE": (0.82, 0.66, 0.42),
        "LINE_YELLOW": (0.82, 0.66, 0.42),
        "SIDEWALK": (0.84, 0.83, 0.80),
        "CURB_SIDE": (0.66, 0.65, 0.62),
        "PAVING": (0.86, 0.85, 0.82),
        "PAVING_JOINT": (0.70, 0.69, 0.66),
        "PLAZA": (0.88, 0.86, 0.80),
        "PLAZA_RING": (0.80, 0.22, 0.10),
        "LOT_PAVING": (0.84, 0.74, 0.54),
        "WATER": (0.08, 0.62, 0.70),
        "WALL_STONE": (0.92, 0.91, 0.87),
        "LAMP_LIGHT": (1.0, 0.66, 0.34),
        "BIRD": (0.94, 0.94, 0.92),
        "GRASS_BY_SEASON": {"spring": (0.42, 0.76, 0.20), "summer": (0.34, 0.70, 0.16),
                            "autumn": (0.62, 0.62, 0.20)},
        "SKY": {"day": ((0.42, 0.70, 0.94), (0.96, 0.92, 0.88))},
        "FOLIAGE_BY_SEASON": {
            "spring": {"round": (0.96, 0.62, 0.76), "poplar": (0.46, 0.66, 0.22),
                       "conifer": (0.12, 0.34, 0.16), "blossom": (0.99, 0.86, 0.90),
                       "bush": (0.30, 0.56, 0.16)},
            "summer": {"round": (0.32, 0.64, 0.18), "poplar": (0.44, 0.68, 0.20),
                       "conifer": (0.10, 0.30, 0.14), "blossom": (0.98, 0.80, 0.86),
                       "bush": (0.20, 0.46, 0.12)},
            "autumn": {"round": (0.84, 0.22, 0.10), "poplar": (0.62, 0.64, 0.20),
                       "conifer": (0.10, 0.30, 0.14), "blossom": (0.94, 0.52, 0.14),
                       "bush": (0.72, 0.30, 0.10)},
        },
    },
    "ruins": {
        "NO_LAMPS": True,
        "BROKEN_BRIDGES": True,
        "DIRT_ROADS": True,
        "PALMS": True,
        "ASPHALT": (0.82, 0.72, 0.52),
        "LINE_WHITE": (0.82, 0.72, 0.52),
        "LINE_YELLOW": (0.82, 0.72, 0.52),
        "SIDEWALK": (0.80, 0.70, 0.50),
        "CURB_SIDE": (0.70, 0.60, 0.42),
        "PAVING": (0.74, 0.70, 0.60),
        "PAVING_JOINT": (0.62, 0.58, 0.48),
        "PLAZA": (0.80, 0.72, 0.54),
        "PLAZA_RING": (0.70, 0.62, 0.46),
        "LOT_PAVING": (0.84, 0.74, 0.52),
        "WATER": (0.10, 0.56, 0.62),
        "GRASS_BY_SEASON": dict.fromkeys(("spring", "summer", "autumn", "winter"),
                                         (0.40, 0.62, 0.22)),
        "FOLIAGE_BY_SEASON": dict.fromkeys(
            ("spring", "summer", "autumn", "winter"),
            {"round": (0.24, 0.52, 0.16), "poplar": (0.30, 0.56, 0.18),
             "conifer": (0.12, 0.36, 0.16), "blossom": (0.30, 0.58, 0.20),
             "bush": (0.28, 0.50, 0.16)},
        ),
        "SKY": {"day": ((0.40, 0.66, 0.86), (0.92, 0.90, 0.82))},
    },
    "futuristic": {
        "SHUTTLES": True,
        "ASPHALT": (0.20, 0.21, 0.26),
        "LINE_WHITE": (0.40, 0.85, 0.95),
        "LINE_YELLOW": (0.85, 0.35, 0.90),
        "SIDEWALK": (0.94, 0.95, 0.96),
        "CURB_SIDE": (0.80, 0.84, 0.90),
        "PAVING": (0.94, 0.95, 0.96),
        "PAVING_JOINT": (0.70, 0.82, 0.92),
        "PLAZA": (0.94, 0.95, 0.96),
        "PLAZA_RING": (0.62, 0.82, 0.94),
        "LOT_PAVING": (0.92, 0.93, 0.95),
        "VIADUCT": (0.94, 0.95, 0.97),
        "TRAIN_BODY": (0.96, 0.96, 0.98),
        "TRAIN_GLOW": (0.90, 0.40, 0.85),
        "WATER": (0.10, 0.66, 0.78),
        "FOLIAGE_BY_SEASON": dict.fromkeys(
            ("spring", "summer", "autumn", "winter"),
            {"round": (0.56, 0.84, 0.26), "poplar": (0.50, 0.80, 0.24),
             "conifer": (0.20, 0.50, 0.30), "blossom": (0.56, 0.84, 0.26),
             "bush": (0.50, 0.78, 0.24)},
        ),
        "GRASS_BY_SEASON": dict.fromkeys(("spring", "summer", "autumn", "winter"),
                                         (0.40, 0.78, 0.30)),
        "SKY": {"day": ((0.30, 0.68, 0.96), (0.86, 0.95, 1.0))},
        "AMBIENT": {"day": ((0.86, 0.92, 1.0), 1.05)},
    },
    "solarpunk": {
        "AIRSHIPS": True,
        "PALMS": True,
        "ASPHALT": (0.62, 0.74, 0.72),
        "LINE_WHITE": (0.92, 0.94, 0.92),
        "LINE_YELLOW": (0.92, 0.94, 0.92),
        "SIDEWALK": (0.90, 0.90, 0.86),
        "CURB_SIDE": (0.80, 0.84, 0.82),
        "PAVING": (0.92, 0.90, 0.84),
        "PAVING_JOINT": (0.70, 0.84, 0.82),
        "PLAZA": (0.93, 0.91, 0.85),
        "PLAZA_RING": (0.72, 0.86, 0.84),
        "LOT_PAVING": (0.90, 0.89, 0.84),
        "VIADUCT": (0.92, 0.93, 0.92),
        "TRAIN_BODY": (0.95, 0.96, 0.95),
        "TRAIN_GLOW": (0.40, 0.75, 0.80),
        "SKYBRIDGE": (0.94, 0.95, 0.93),
        "CURTAIN_GLASS": (0.34, 0.62, 0.66),
        "GRASS_BY_SEASON": {"spring": (0.30, 0.66, 0.20), "summer": (0.26, 0.62, 0.18),
                            "autumn": (0.46, 0.58, 0.20)},
        "SKY": {"day": ((0.32, 0.66, 0.76), (0.86, 0.95, 0.94))},
        "AMBIENT": {"day": ((0.84, 0.92, 0.92), 1.05)},
    },
    "countryside": {
        "TRACTORS": True,
        "POLES": True,
        "DIRT_ROADS": True,
        "WOODEN_BRIDGES": True,
        "ASPHALT": (0.66, 0.44, 0.26),
        "LINE_WHITE": (0.66, 0.44, 0.26),
        "LINE_YELLOW": (0.66, 0.44, 0.26),
        "SIDEWALK": (0.66, 0.44, 0.26),
        "CURB_SIDE": (0.60, 0.40, 0.24),
        "PAVING": (0.70, 0.50, 0.32),
        "PAVING_JOINT": (0.62, 0.44, 0.28),
        "PLAZA": (0.70, 0.50, 0.32),
        "PLAZA_RING": (0.62, 0.44, 0.28),
        "LOT_PAVING": (0.40, 0.62, 0.20),
        "GRASS_BY_SEASON": {"spring": (0.40, 0.70, 0.18), "summer": (0.36, 0.66, 0.14),
                            "autumn": (0.56, 0.60, 0.18)},
        "SKY": {"day": ((0.36, 0.64, 0.92), (0.88, 0.94, 0.98))},
    },
    "medieval": {
        "CARTS": True,
        "LANTERNS": True,
        "DIRT_ROADS": True,
        "WOODEN_BRIDGES": True,
        "PAVING": (0.46, 0.38, 0.26),
        "PAVING_JOINT": (0.42, 0.34, 0.23),
        "PLAZA": (0.48, 0.40, 0.28),
        "PLAZA_RING": (0.42, 0.34, 0.23),
        "STALLS": True,
        "GALLEYS": True,
        "ROMAN_BRIDGES": True,
        "CONIFERS": True,
        "ASPHALT": (0.50, 0.40, 0.28),
        "LINE_WHITE": (0.50, 0.40, 0.28),
        "LINE_YELLOW": (0.50, 0.40, 0.28),
        "SIDEWALK": (0.50, 0.40, 0.28),
        "CURB_SIDE": (0.50, 0.40, 0.28),
        "LOT_PAVING": (0.46, 0.44, 0.28),
        "LAMP_LIGHT": (1.0, 0.68, 0.34),
        "WALL_STONE": (0.62, 0.61, 0.58),
        "CROPS_BY_SEASON": {"summer": ((0.86, 0.70, 0.30), (0.32, 0.52, 0.18),
                                       (0.48, 0.36, 0.22), (0.70, 0.62, 0.30))},
    },
    "rome": {
        "CARTS": True,
        "ROMAN_ROADS": True,
        "MEDITERRANEAN": True,
        "STALLS": True,
        "GALLEYS": True,
        "ROMAN_BRIDGES": True,
        "BRAZIERS": True,
        "ASPHALT": (0.58, 0.47, 0.33),
        "LINE_WHITE": (0.58, 0.47, 0.33),
        "LINE_YELLOW": (0.58, 0.47, 0.33),
        "GRASS_BY_SEASON": {"spring": (0.66, 0.62, 0.30), "summer": (0.80, 0.66, 0.34),
                            "autumn": (0.72, 0.56, 0.30), "winter": (0.70, 0.64, 0.46)},
        "SIDEWALK": (0.80, 0.75, 0.66),
        "CURB_SIDE": (0.66, 0.61, 0.52),
        "LOT_PAVING": (0.82, 0.77, 0.66),
        "LAMP_LIGHT": (1.0, 0.62, 0.30),
        "FLAT_ROOF": (0.80, 0.74, 0.62),
        "SKY": {"day": ((0.36, 0.62, 0.86), (0.90, 0.92, 0.88))},
    },
    "metropolis": {
        "GLASS_MATERIAL": GLOSS,
        "CURTAIN_GLASS": (0.20, 0.40, 0.62),
        "SKY": {"day": ((0.28, 0.52, 0.86), (0.84, 0.91, 0.98))},
        "AMBIENT": {"day": ((0.80, 0.86, 0.96), 1.05)},
    },
    "cyberpunk": {
        "ASPHALT": (0.05, 0.05, 0.07),
        "SIDEWALK": (0.30, 0.30, 0.34),
        "CURB_SIDE": (0.22, 0.22, 0.26),
        "FLAT_ROOF": (0.30, 0.30, 0.34),
        "LIT_WINDOW": (1.0, 0.72, 0.86),
        "LAMP_LIGHT": (0.50, 0.86, 1.0),
        "SUN": {"night": ((0.62, 0.50, 1.0), 0.4, 45), "sunset": ((1.0, 0.45, 0.60), 2.2, 15)},
        "AMBIENT": {"night": ((0.24, 0.12, 0.42), 1.0), "sunset": ((0.80, 0.42, 0.62), 0.9),
                    "day": ((0.66, 0.70, 0.80), 0.9)},
        "SKY": {"night": ((0.02, 0.01, 0.06), (0.24, 0.06, 0.30)),
                "sunset": ((0.30, 0.12, 0.40), (0.98, 0.46, 0.50)),
                "dawn": ((0.36, 0.30, 0.52), (0.92, 0.62, 0.66)),
                "day": ((0.50, 0.56, 0.66), (0.80, 0.80, 0.82))},
        "FOG": {"night": (0.22, 0.14, 0.30), "sunset": (0.62, 0.42, 0.48),
                "dawn": (0.58, 0.50, 0.56), "day": (0.62, 0.62, 0.60)},
        "CLOUD": {"night": (0.28, 0.16, 0.40), "day": (0.70, 0.72, 0.76)},
        "GRASS_BY_SEASON": {"spring": (0.26, 0.23, 0.19), "summer": (0.30, 0.26, 0.20),
                            "autumn": (0.27, 0.22, 0.17), "winter": (0.42, 0.42, 0.44)},
        "STARS": 0.0,
        "SUSPENSION": True,
        "DOF_FSTOP": 9.0,
        "FOG_STRENGTH": (0.12, 0.45),
    },
}  # fmt: skip
"""Per style, the colours and lights that replace the defaults above."""


def apply_look(style: str) -> None:
    """Swap the style's colours and lights into the module's defaults."""
    for name, value in LOOKS.get(style, {}).items():
        if isinstance(value, dict):
            globals()[name].update(value)
        else:
            globals()[name] = value
    # Tables built from those colours when the module loaded.
    SURFACES.update(
        {
            "sidewalk": (CURB, CURB_SIDE, SIDEWALK),
            "road": (0.0, ASPHALT, ASPHALT),
            "paving": (CURB, CURB_SIDE, PAVING),
            "water": (WATER_LEVEL, WATER, WATER),
        }
    )


ENGINES = {"EEVEE": "BLENDER_EEVEE", "WORKBENCH": "BLENDER_WORKBENCH", "CYCLES": "CYCLES"}
FALLBACK = {"EEVEE": "WORKBENCH", "WORKBENCH": "CYCLES"}
CYCLES_SAMPLES = 16
ASPECT = 3 / 4
"""Render height over width."""
CAMERA_TILT = 58
VIEW_YAW = {"southeast": 45, "northeast": 135, "northwest": 225, "southwest": 315}
"""Camera heading (degrees about z) for each `view` trait: the corner it looks from."""
FRAME_MARGIN = 1.04
ROOF_ALLOWANCE = 5.0
"""Height (m) above a volume's top that roofs, caps and props may reach."""


def timing(phase: str, started: float) -> float:
    now = time.perf_counter()
    print(f"MERKLE_CITY_TIMING {phase} {now - started:.3f}", flush=True)
    return now


def oklch(colour) -> tuple[float, float, float]:
    """Plan colours are OKLCH in thousandths (L, C) and degrees (H); returns linear sRGB."""
    lightness, chroma, hue = colour
    big_l, c, h = lightness / 1000, chroma / 1000, math.radians(hue)
    a, b = c * math.cos(h), c * math.sin(h)
    l_ = (big_l + 0.3963377774 * a + 0.2158037573 * b) ** 3
    m_ = (big_l - 0.1055613458 * a - 0.0638541728 * b) ** 3
    s_ = (big_l - 0.0894841775 * a - 1.2914855480 * b) ** 3
    rgb = (
        4.0767416621 * l_ - 3.3077115913 * m_ + 0.2309699292 * s_,
        -1.2684380046 * l_ + 2.6097574011 * m_ - 0.3413193965 * s_,
        -0.0041960863 * l_ - 0.7034186147 * m_ + 1.7076147010 * s_,
    )
    return tuple(min(1.0, max(0.0, channel)) for channel in rgb)


def mix32(seed: int, index: int) -> int:
    """murmur3 fmix32 of (seed + index * 0x9E3779B1) mod 2^32."""
    x = (seed + index * 0x9E3779B1) & 0xFFFFFFFF
    x ^= x >> 16
    x = (x * 0x85EBCA6B) & 0xFFFFFFFF
    x ^= x >> 13
    x = (x * 0xC2B2AE35) & 0xFFFFFFFF
    x ^= x >> 16
    return x


def window_is_lit(lit_seed: int, index: int, permille: int) -> bool:
    return mix32(lit_seed, index) % 1000 < permille


class Dice:
    """Deterministic numbers for render-only scenery (clouds, birds) from a plan seed:
    the n-th draw is mix32(seed, n) / 2^32. Not randomness: the same plan gives the same sky."""

    def __init__(self, seed: int) -> None:
        self.seed, self.index = seed, 0

    def unit(self) -> float:
        value = mix32(self.seed, self.index) / 2**32
        self.index += 1
        return value

    def between(self, low: float, high: float) -> float:
        return low + (high - low) * self.unit()


# ---------------------------------------------------------------------------- primitives


def new_bmesh():
    bm = bmesh.new()
    # 8-bit colours: a quarter of the size of float colours in the glb.
    return bm, bm.loops.layers.color.new(COLOUR_LAYER)


def add_face(bm, layer, corners, colour, material: int = BASE) -> None:
    face = bm.faces.new([bm.verts.new(corner) for corner in corners])
    face.material_index = material
    for loop in face.loops:
        loop[layer] = (*colour, 1.0)


def add_box(bm, layer, rect, z0, z1, side, top, material: int = BASE) -> None:
    """Box without a bottom face, coloured per face through corner colours. `rect` may also
    be an outline (a list of points), drawn as a prism."""
    if isinstance(rect[0], (tuple, list)):
        add_slab(bm, layer, rect, z0, z1, side, top, material)
        return
    x0, y0, x1, y1 = rect
    if x1 <= x0 or y1 <= y0 or z1 <= z0:
        return
    v = [bm.verts.new(co) for co in (
        (x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0),
        (x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1),
    )]  # fmt: skip
    faces = [
        ((v[4], v[5], v[6], v[7]), top),
        ((v[0], v[1], v[5], v[4]), side),
        ((v[1], v[2], v[6], v[5]), side),
        ((v[2], v[3], v[7], v[6]), side),
        ((v[3], v[0], v[4], v[7]), side),
    ]
    for verts, colour in faces:
        face = bm.faces.new(verts)
        face.material_index = material
        for loop in face.loops:
            loop[layer] = (*colour, 1.0)


def add_prism(bm, layer, centre, z0, z1, r0, r1, segments, colour, material=BASE, cap=True,
              rotation=0.0) -> None:  # fmt: skip
    """Regular `segments`-gon frustum from radius r0 at z0 to r1 at z1 (r1 = 0 is a cone)."""
    cx, cy = centre
    ring = [(math.cos(rotation + 2 * math.pi * k / segments),
             math.sin(rotation + 2 * math.pi * k / segments)) for k in range(segments)]  # fmt: skip
    low = [(cx + r0 * c, cy + r0 * s, z0) for c, s in ring]
    if r1 == 0:
        for k in range(segments):
            add_face(bm, layer, (low[k], low[(k + 1) % segments], (cx, cy, z1)), colour, material)
        return
    high = [(cx + r1 * c, cy + r1 * s, z1) for c, s in ring]
    for k in range(segments):
        j = (k + 1) % segments
        add_face(bm, layer, (low[k], low[j], high[j], high[k]), colour, material)
    if cap:
        add_face(bm, layer, high, colour, material)


def add_beam(bm, layer, start, end, thickness: float, colour, material: int = BASE) -> None:
    """Square prism between two 3D points; open at both ends."""
    a, b = Vector(start), Vector(end)
    axis = (b - a).normalized()
    side = axis.cross(Vector((0, 0, 1)))
    if side.length < 1e-6:
        side = Vector((1, 0, 0))
    side = side.normalized() * thickness / 2
    up = side.cross(axis).normalized() * thickness / 2
    ring = (side + up, -side + up, -side - up, side - up)
    near = [bm.verts.new(a + offset) for offset in ring]
    far = [bm.verts.new(b + offset) for offset in ring]
    for i in range(4):
        j = (i + 1) % 4
        face = bm.faces.new((near[i], near[j], far[j], far[i]))
        face.material_index = material
        for loop in face.loops:
            loop[layer] = (*colour, 1.0)


def add_gable(bm, layer, rect, z, height, roof, wall, overhang: float = 0.4) -> None:
    """Two slopes meeting at a ridge along the longer side, closed by two gables."""
    x0, y0, x1, y1 = rect
    top = z + height
    o = overhang
    if x1 - x0 >= y1 - y0:
        ym = (y0 + y1) / 2
        add_face(bm, layer, ((x0 - o, y0 - o, z), (x1 + o, y0 - o, z), (x1 + o, ym, top),
                             (x0 - o, ym, top)), roof)  # fmt: skip
        add_face(bm, layer, ((x1 + o, y1 + o, z), (x0 - o, y1 + o, z), (x0 - o, ym, top),
                             (x1 + o, ym, top)), roof)  # fmt: skip
        add_face(bm, layer, ((x0, y1, z), (x0, y0, z), (x0, ym, top)), wall)
        add_face(bm, layer, ((x1, y0, z), (x1, y1, z), (x1, ym, top)), wall)
    else:
        xm = (x0 + x1) / 2
        add_face(bm, layer, ((x1 + o, y0 - o, z), (x1 + o, y1 + o, z), (xm, y1 + o, top),
                             (xm, y0 - o, top)), roof)  # fmt: skip
        add_face(bm, layer, ((x0 - o, y1 + o, z), (x0 - o, y0 - o, z), (xm, y0 - o, top),
                             (xm, y1 + o, top)), roof)  # fmt: skip
        add_face(bm, layer, ((x0, y0, z), (x1, y0, z), (xm, y0, top)), wall)
        add_face(bm, layer, ((x1, y1, z), (x0, y1, z), (xm, y1, top)), wall)


def add_blob(bm, layer, centre, z0, z1, radius, segments, colour) -> None:
    """Low-poly crown: a ring bulging between two cones."""
    third = (z1 - z0) / 3
    add_prism(bm, layer, centre, z0, z0 + third, radius * 0.55, radius, segments, colour, cap=False)
    add_prism(bm, layer, centre, z0 + third, z0 + 2 * third, radius, radius * 0.85, segments,
              colour, cap=False)  # fmt: skip
    add_prism(bm, layer, centre, z0 + 2 * third, z1, radius * 0.85, 0, segments, colour)


def add_ring(bm, layer, rect, z0, z1, out, side, top) -> None:
    """A band of `out` metres around a rectangle, without overlapping corners (or around an
    outline, a list of points)."""
    if isinstance(rect[0], (tuple, list)):
        add_band(bm, layer, rect, z0, z1, out, side, top)
        return
    x0, y0, x1, y1 = rect
    add_box(bm, layer, (x0 - out, y0 - out, x1 + out, y0), z0, z1, side, top)
    add_box(bm, layer, (x0 - out, y1, x1 + out, y1 + out), z0, z1, side, top)
    add_box(bm, layer, (x0 - out, y0, x0, y1), z0, z1, side, top)
    add_box(bm, layer, (x1, y0, x1 + out, y1), z0, z1, side, top)


def rect_m(rect_mm, inset: float = 0.0) -> tuple[float, float, float, float]:
    x0, y0, x1, y1 = (value * MM for value in rect_mm)
    return (x0 + inset, y0 + inset, x1 - inset, y1 - inset)


def poly_m(polygon_mm, inset: float = 0.0) -> list[tuple[float, float]]:
    """A plan polygon in metres, optionally shrunk by `inset` metres on every side."""
    points = [(x * MM, y * MM) for x, y in polygon_mm]
    return inset_polygon(points, inset) if inset else points


def bbox(polygon_mm) -> tuple[int, int, int, int]:
    xs, ys = [p[0] for p in polygon_mm], [p[1] for p in polygon_mm]
    return (min(xs), min(ys), max(xs), max(ys))


def bbox_m(polygon_mm) -> tuple[float, float, float, float]:
    return rect_m(bbox(polygon_mm))


def _line_meet(p, d, q, e):
    """Where the line p + t·d meets the line q + s·e, or None when they are parallel."""
    cross = d[0] * e[1] - d[1] * e[0]
    if abs(cross) < 1e-12:
        return None
    t = ((q[0] - p[0]) * e[1] - (q[1] - p[1]) * e[0]) / cross
    return (p[0] + t * d[0], p[1] + t * d[1])


def _left(d, distance):
    length = math.hypot(*d)
    return (-d[1] / length * distance, d[0] / length * distance)


def inset_polygon(points, inset: float) -> list[tuple[float, float]]:
    """A counter-clockwise polygon with every edge moved `inset` metres inwards, mitred."""
    n = len(points)
    out = []
    for k in range(n):
        prev, here, nxt = points[k - 1], points[k], points[(k + 1) % n]
        d0 = (here[0] - prev[0], here[1] - prev[1])
        d1 = (nxt[0] - here[0], nxt[1] - here[1])
        n0, n1 = _left(d0, inset), _left(d1, inset)
        meet = _line_meet((here[0] + n0[0], here[1] + n0[1]), d0,
                          (here[0] + n1[0], here[1] + n1[1]), d1)  # fmt: skip
        out.append(meet or (here[0] + n1[0], here[1] + n1[1]))
    return out


def add_slab(bm, layer, polygon, z0, z1, side, top, material: int = BASE) -> None:
    """A prism over a counter-clockwise polygon, without a bottom face: `add_box` for any
    outline, with the same vertex order on a rectangle."""
    if z1 <= z0 or len(polygon) < 3:
        return
    ring = zip(polygon, [*polygon[1:], polygon[0]], strict=True)
    twice = sum(a[0] * b[1] - b[0] * a[1] for a, b in ring)
    if twice < 0:
        polygon = polygon[::-1]
    low = [bm.verts.new((x, y, z0)) for x, y in polygon]
    high = [bm.verts.new((x, y, z1)) for x, y in polygon]
    faces = [(high, top)]
    n = len(polygon)
    faces += [((low[k], low[(k + 1) % n], high[(k + 1) % n], high[k]), side) for k in range(n)]
    for verts, colour in faces:
        face = bm.faces.new(verts)
        face.material_index = material
        for loop in face.loops:
            loop[layer] = (*colour, 1.0)


def unit_micro(heading: int) -> tuple[int, int]:
    """(cos, sin) of a whole-degree heading in millionths: the planner's own table
    (core/clearance.py), so buildings turn exactly as the validator checked them."""
    quarter, k = divmod(heading % 360, 90)
    c = round(math.cos(math.radians(k)) * 1e6)
    s = round(math.cos(math.radians(90 - k)) * 1e6)
    return ((c, s), (-s, c), (-c, -s), (s, -c))[quarter]


class Frame:
    """A building's own frame: local metres to plan metres."""

    def __init__(self, frame) -> None:
        self.ox, self.oy = (v * MM for v in frame["origin"])
        self.heading = frame["heading"]
        c, s = unit_micro(self.heading)
        self.c, self.s = c / 1e6, s / 1e6

    @property
    def identity(self) -> bool:
        return self.heading == 0 and self.ox == 0 and self.oy == 0

    def world(self, x: float, y: float) -> tuple[float, float]:
        return (self.ox + x * self.c - y * self.s, self.oy + x * self.s + y * self.c)

    def local(self, x: float, y: float) -> tuple[float, float]:
        dx, dy = x - self.ox, y - self.oy
        return (dx * self.c + dy * self.s, -dx * self.s + dy * self.c)

    def matrix(self) -> Matrix:
        return Matrix(((self.c, -self.s, 0.0, self.ox), (self.s, self.c, 0.0, self.oy),
                       (0.0, 0.0, 1.0, 0.0), (0.0, 0.0, 0.0, 1.0)))  # fmt: skip


def framed(bm, frame: Frame, draw, *args) -> None:
    """Run `draw(*args)`, which adds geometry to `bm` in the frame's local metres, then move
    the new vertices into the plan."""
    if frame.identity:
        draw(*args)
        return
    bm.verts.ensure_lookup_table()
    start = len(bm.verts)
    draw(*args)
    bm.verts.ensure_lookup_table()
    bmesh.ops.transform(bm, matrix=frame.matrix(), verts=bm.verts[start:])


# ------------------------------------------------------------------------------- facades


class Wall:
    """One side of a footprint, from corner a to corner b with the outward normal on the right."""

    def __init__(self, name: str, rect, a, b) -> None:
        self.name, self.rect, self.a, self.b = name, rect, a, b
        self.length = math.dist(a, b)
        self.nx = (b[1] - a[1]) / self.length
        self.ny = (a[0] - b[0]) / self.length

    def point(self, t: float, z: float, out: float = 0.0) -> tuple[float, float, float]:
        a, b = self.a, self.b
        return (
            a[0] + (b[0] - a[0]) * t + self.nx * out,
            a[1] + (b[1] - a[1]) * t + self.ny * out,
            z,
        )

    def quad(self, bm, layer, t0, t1, z0, z1, out, colour, material=BASE) -> None:
        p = self.point
        add_face(bm, layer, (p(t0, z0, out), p(t1, z0, out), p(t1, z1, out), p(t0, z1, out)),
                 colour, material)  # fmt: skip

    def slab(self, t0, t1, out0, out1):
        """The outline in front of the wall between t0..t1 along it and out0..out1 metres
        out (for `add_box`)."""
        corners = (self.point(t0, 0.0, out0), self.point(t1, 0.0, out0),
                   self.point(t1, 0.0, out1), self.point(t0, 0.0, out1))  # fmt: skip
        return [(x, y) for x, y, _ in corners]


def walls(rect) -> list[Wall]:
    x0, y0, x1, y1 = rect
    return [Wall("s", rect, (x0, y0), (x1, y0)), Wall("e", rect, (x1, y0), (x1, y1)),
            Wall("n", rect, (x1, y1), (x0, y1)), Wall("w", rect, (x0, y1), (x0, y0))]  # fmt: skip


class Windows:
    """Numbers a building's windows in the canonical order of docs/plan-format.md."""

    def __init__(self, lit_seed: int, permille: int, colours=None) -> None:
        self.lit_seed, self.permille, self.index = lit_seed, permille, 0
        self.colours = colours

    def next_is_lit(self):
        """Whether the next window is lit: its light's colour when the building has its own
        (a megablock), else True or False."""
        lit = window_is_lit(self.lit_seed, self.index, self.permille)
        if lit and self.colours:
            lit = self.colours[mix32(self.lit_seed, self.index + 7) % len(self.colours)]
        self.index += 1
        return lit


def add_window(bm, layer, wall: Wall, t0, t1, z0, z1, trim, lit: bool) -> None:
    """A glass pane in a slightly larger frame, both floating just in front of the wall."""
    margin = 0.12 / wall.length
    wall.quad(bm, layer, t0 - margin, t1 + margin, z0 - 0.12, z1 + 0.12, 0.04, trim)
    light = lit if isinstance(lit, tuple) else LIT_WINDOW
    wall.quad(bm, layer, t0, t1, z0, z1, 0.07, light if lit else GLASS,
              EMISSIVE if lit else BASE)  # fmt: skip


def facade(bm, layer, b, wall: Wall, tier, colours, windows: Windows, base, front: bool) -> None:
    """Windows, balconies and the ground floor on one wall of one tier. `front`: the wall
    stands on a street side of the footprint."""
    floor_h = b["floor_height"] * MM
    floors = tier["floors"]
    z_tier = base + tier["z"][0] * MM
    bays = max(1, round(wall.length / (b["bay"] * MM)))
    on_ground = tier["z"][0] == 0
    special_ground = on_ground and front and b["ground"] in ("shop", "lobby", "door")
    style = b["windows"]
    for floor in range(floors):
        z = z_tier + floor * floor_h
        if floor == 0 and special_ground:
            ground_floor(bm, layer, b, wall, z, floor_h, colours)
            continue
        if wall.length < 2.5:
            continue
        if style == "curtain":
            for i in range(bays):
                t0, t1 = (i + 0.04) / bays, (i + 0.96) / bays
                lit = windows.next_is_lit()
                pane, material = (LIT_WINDOW, EMISSIVE) if lit else (CURTAIN_GLASS, BASE)
                wall.quad(bm, layer, t0, t1, z + 0.35, z + floor_h - 0.05, 0.05, pane, material)
            wall.quad(bm, layer, 0, 1, z, z + 0.35, 0.07, colours["trim"])
            continue
        if style == "band":
            lit = windows.next_is_lit()
            add_window(bm, layer, wall, 0.06, 0.94, z + floor_h * 0.32, z + floor_h * 0.78,
                       colours["trim"], lit)  # fmt: skip
            mullion = 0.1 / wall.length
            for i in range(1, bays):
                t = i / bays
                wall.quad(bm, layer, t - mullion, t + mullion, z + floor_h * 0.30,
                          z + floor_h * 0.80, 0.09, colours["trim"])  # fmt: skip
            continue
        for i in range(bays):
            centre = (i + 0.5) / bays
            if style == "pair":
                half = 0.21 / bays
                for t0 in (centre - half - 0.02 / bays, centre + 0.02 / bays):
                    lit = windows.next_is_lit()
                    add_window(bm, layer, wall, t0, t0 + half, z + floor_h * 0.30,
                               z + floor_h * 0.78, colours["trim"], lit)  # fmt: skip
                    if b.get("historic"):
                        arch(bm, layer, wall, t0, t0 + half, z + floor_h * 0.78 + 0.12,
                             colours["trim"])  # fmt: skip
            else:
                half = 0.22 / bays
                add_window(bm, layer, wall, centre - half, centre + half, z + floor_h * 0.28,
                           z + floor_h * 0.80, colours["trim"], windows.next_is_lit())  # fmt: skip
                if b.get("historic"):
                    arch(bm, layer, wall, centre - half, centre + half, z + floor_h * 0.80 + 0.12,
                         colours["trim"])  # fmt: skip
            if b["balconies"] and front and floor > 0:
                balcony(bm, layer, wall, centre - 0.36 / bays, centre + 0.36 / bays, z, colours)


def mural(bm, layer, wall: Wall, z0, z1, paints) -> None:
    """A painted panel at most MURAL_WIDTH wide in the middle of a blank wall: a light field,
    three diagonal bands and a big disc. It stands in front of string courses."""
    field, band, disc = paints
    half = min(0.46, MURAL_WIDTH / 2 / wall.length)
    a, b = 0.5 - half, 0.5 + half
    wall.quad(bm, layer, a, b, z0, z1, 0.14, field)
    p = wall.point
    height = z1 - z0
    lean = min(half, height / wall.length * 0.35)
    for k in range(3):
        t = a + (b - a - lean) * (0.1 + 0.3 * k)
        add_face(bm, layer, (p(t, z0, 0.16), p(t + 0.08 * (b - a), z0, 0.16),
                             p(t + 0.08 * (b - a) + lean, z1, 0.16), p(t + lean, z1, 0.16)),
                 band)  # fmt: skip
    radius = min(wall.length * (b - a) * 0.22, height * 0.22)
    cx, cz = a + (b - a) * 0.68, z0 + height * 0.62
    ring = [p(cx + radius * math.cos(2 * math.pi * k / 14) / wall.length,
              cz + radius * math.sin(2 * math.pi * k / 14), 0.18) for k in range(14)]  # fmt: skip
    add_face(bm, layer, ring, disc)


def balcony(bm, layer, wall: Wall, t0, t1, z, colours) -> None:
    add_box(bm, layer, wall.slab(t0, t1, 0.0, 1.2), z, z + 0.16, colours["trim"], colours["trim"])
    add_box(bm, layer, wall.slab(t0, t1, 1.12, 1.2), z + 0.16, z + 1.05, colours["accent"],
            colours["accent"])  # fmt: skip
    for t in (t0, t1 - 0.06 / wall.length):
        add_box(bm, layer, wall.slab(t, t + 0.06 / wall.length, 0.0, 1.2), z + 0.16, z + 1.05,
                colours["accent"], colours["accent"])  # fmt: skip


def ground_floor(bm, layer, b, wall: Wall, z, floor_h, colours) -> None:
    """Shop front with awning and sign, a lobby door with a canopy, or a house door."""
    trim, accent = colours["trim"], colours["accent"]
    lit = colours["lamps_on"]
    if b["ground"] == "shop":
        wall.quad(bm, layer, 0.05, 0.95, z + 0.15, z + floor_h * 0.74, 0.04, colours["trim_dark"])
        wall.quad(bm, layer, 0.07, 0.93, z + 0.3, z + floor_h * 0.70, 0.07,
                  LIT_WINDOW if lit else GLASS, EMISSIVE if lit else BASE)  # fmt: skip
        top = z + floor_h * 0.80
        stripes = max(2, round(wall.length * 0.9 / 0.9))
        for k in range(stripes):
            t0 = 0.05 + 0.9 * k / stripes
            t1 = 0.05 + 0.9 * (k + 1) / stripes
            colour = accent if (b["awning"] == "plain" or k % 2 == 0) else (0.95, 0.95, 0.92)
            p = wall.point
            add_face(bm, layer, (p(t1, top, 0.05), p(t0, top, 0.05), p(t0, top - 0.6, 1.5),
                                 p(t1, top - 0.6, 1.5)), colour)  # fmt: skip
            wall.quad(bm, layer, t0, t1, top - 0.85, top - 0.6, 1.5, colour)
        sign = wall.slab(0.25, 0.75, 0.0, 0.25)
        add_box(bm, layer, sign, top + 0.15, min(z + floor_h - 0.1, top + 0.75), accent,
                accent, EMISSIVE if lit else BASE)  # fmt: skip
        return
    width = 2.0 if b["ground"] == "lobby" else 1.1
    half = width / 2 / wall.length
    door_h = 2.7 if b["ground"] == "lobby" else 2.2
    wall.quad(bm, layer, 0.5 - half - 0.08 / wall.length, 0.5 + half + 0.08 / wall.length,
              z, z + door_h + 0.12, 0.04, trim)  # fmt: skip
    wall.quad(bm, layer, 0.5 - half, 0.5 + half, z, z + door_h, 0.07,
              DOOR if b["ground"] == "lobby" else accent)  # fmt: skip
    canopy = wall.slab(0.5 - half * 1.6, 0.5 + half * 1.6, 0.0, 1.2)
    add_box(bm, layer, canopy, z + door_h + 0.25, z + door_h + 0.45, trim, accent)
    # Ground-floor windows either side of the door.
    for t in (0.2, 0.8):
        if abs(t - 0.5) * wall.length > width:
            add_window(bm, layer, wall, t - 0.6 / wall.length, t + 0.6 / wall.length,
                       z + floor_h * 0.3, z + floor_h * 0.75, trim, False)  # fmt: skip


def roof_prop(bm, layer, kind: str, x: float, y: float, z: float) -> None:
    if kind == "ac":
        add_box(bm, layer, (x - 0.8, y - 0.55, x + 0.8, y + 0.55), z, z + 0.9, (0.70, 0.70, 0.72),
                (0.76, 0.76, 0.78))  # fmt: skip
        add_prism(bm, layer, (x + 0.25, y), z + 0.9, z + 0.95, 0.35, 0.35, 8, STEEL)
    elif kind == "tank":
        for dx, dy in ((-0.8, -0.8), (0.8, -0.8), (-0.8, 0.8), (0.8, 0.8)):
            add_box(bm, layer, (x + dx - 0.08, y + dy - 0.08, x + dx + 0.08, y + dy + 0.08), z,
                    z + 1.6, STEEL, STEEL)  # fmt: skip
        add_prism(bm, layer, (x, y), z + 1.6, z + 3.6, 1.15, 1.15, 10, TANK, cap=False)
        add_prism(bm, layer, (x, y), z + 3.6, z + 4.3, 1.25, 0, 10, STEEL)
    elif kind == "antenna":
        add_box(bm, layer, (x - 0.06, y - 0.06, x + 0.06, y + 0.06), z, z + 5.0, STEEL, STEEL)
        add_box(bm, layer, (x - 0.7, y - 0.03, x + 0.7, y + 0.03), z + 4.0, z + 4.08, STEEL, STEEL)
        add_box(bm, layer, (x - 0.5, y - 0.03, x + 0.5, y + 0.03), z + 4.6, z + 4.68, STEEL, STEEL)
    elif kind == "skylight":
        add_box(bm, layer, (x - 1.0, y - 0.7, x + 1.0, y + 0.7), z, z + 0.45, STEEL,
                CURTAIN_GLASS)  # fmt: skip


COPPER = (0.30, 0.56, 0.48)
SOLAR = (0.08, 0.14, 0.32)
GREENHOUSE = (0.74, 0.90, 0.86)
GREENS = ((0.20, 0.50, 0.12), (0.34, 0.60, 0.16), (0.85, 0.20, 0.12))
MURAL_WIDTH = 14.0
WING_ROOF = {"mansard": "mansard", "hip": "hip", "gable": "gable", "garden": "flat",
             "flat": "flat"}  # fmt: skip


def add_hip(bm, layer, rect, z, roof, overhang: float = 0.4) -> None:
    """Four slopes: two trapezoids along the longer sides and two triangles at the ends."""
    x0, y0, x1, y1 = (rect[0] - overhang, rect[1] - overhang, rect[2] + overhang,
                      rect[3] + overhang)  # fmt: skip
    span = min(x1 - x0, y1 - y0)
    top = z + span * 0.32
    if x1 - x0 >= y1 - y0:
        ym, r = (y0 + y1) / 2, span / 2
        a, b = (x0 + r, ym, top), (x1 - r, ym, top)
        add_face(bm, layer, ((x0, y0, z), (x1, y0, z), b, a), roof)
        add_face(bm, layer, ((x1, y1, z), (x0, y1, z), a, b), roof)
        add_face(bm, layer, ((x0, y1, z), (x0, y0, z), a), roof)
        add_face(bm, layer, ((x1, y0, z), (x1, y1, z), b), roof)
    else:
        xm, r = (x0 + x1) / 2, span / 2
        a, b = (xm, y0 + r, top), (xm, y1 - r, top)
        add_face(bm, layer, ((x1, y0, z), (x1, y1, z), b, a), roof)
        add_face(bm, layer, ((x0, y1, z), (x0, y0, z), a, b), roof)
        add_face(bm, layer, ((x0, y0, z), (x1, y0, z), a), roof)
        add_face(bm, layer, ((x1, y1, z), (x0, y1, z), b), roof)


def add_mansard(bm, layer, rect, z, roof, trim, bay: float) -> None:
    """A steep slate slope one storey high, dormers in it, and a flat top."""
    x0, y0, x1, y1 = rect
    inset, rise = 1.3, 2.8
    o = 0.15
    outer = ((x0 - o, y0 - o), (x1 + o, y0 - o), (x1 + o, y1 + o), (x0 - o, y1 + o))
    inner = ((x0 + inset, y0 + inset), (x1 - inset, y0 + inset), (x1 - inset, y1 - inset),
             (x0 + inset, y1 - inset))  # fmt: skip
    for k in range(4):
        j = (k + 1) % 4
        add_face(bm, layer, ((*outer[k], z), (*outer[j], z), (*inner[j], z + rise),
                             (*inner[k], z + rise)), roof)  # fmt: skip
    add_face(bm, layer, [(*p, z + rise) for p in inner], FLAT_ROOF)
    for wall in walls(rect):
        count = max(1, round((wall.length - 2 * inset) / max(bay, 2.6)))
        for i in range(count):
            t = (inset + (wall.length - 2 * inset) * (i + 0.5) / count) / wall.length
            half = 0.55 / wall.length
            slab = wall.slab(t - half, t + half, -0.9, 0.1)
            add_box(bm, layer, slab, z + 0.4, z + 1.9, trim, roof)
            wall.quad(bm, layer, t - half * 0.6, t + half * 0.6, z + 0.65, z + 1.7, 0.12, GLASS)
            p = wall.point
            add_face(bm, layer, (p(t - half * 1.2, z + 1.9, 0.15), p(t + half * 1.2, z + 1.9, 0.15),
                                 p(t, z + 2.4, 0.15)), roof)  # fmt: skip


def add_cap(bm, layer, kind: str, rect, z, roof, trim) -> None:
    """A corner tower's top: a copper dome on a drum, a pyramid, or a flat glass lid."""
    x0, y0, x1, y1 = rect
    centre, side = ((x0 + x1) / 2, (y0 + y1) / 2), x1 - x0
    if kind == "dome":
        add_prism(bm, layer, centre, z, z + 0.9, side * 0.42, side * 0.42, 12, trim)
        radius, rise, base = side * 0.44, side * 0.42, z + 0.9
        for k in range(5):
            a0, a1 = math.pi / 2 * k / 5, math.pi / 2 * (k + 1) / 5
            add_prism(bm, layer, centre, base + rise * math.sin(a0), base + rise * math.sin(a1),
                      radius * math.cos(a0), radius * math.cos(a1), 12, COPPER,
                      cap=k == 4)  # fmt: skip
        add_prism(bm, layer, centre, base + rise - 0.1, base + rise + 1.4, 0.18, 0, 6,
                  (0.95, 0.80, 0.30))  # fmt: skip
    elif kind == "pyramid":
        add_prism(bm, layer, centre, z, z + side * 0.7, side * 0.74, 0, 4, roof,
                  rotation=math.pi / 4)  # fmt: skip
    else:
        add_box(bm, layer, (x0 + 0.6, y0 + 0.6, x1 - 0.6, y1 - 0.6), z, z + 0.5, CURTAIN_GLASS,
                CURTAIN_GLASS)  # fmt: skip


def roof_use(bm, layer, use, z, accent) -> None:
    """Half a flat roof: a deck with umbrellas, solar panels, a greenhouse or vegetable beds."""
    x0, y0, x1, y1 = rect_m(use["rect"])
    kind = use["kind"]
    if kind == "terrace":
        add_box(bm, layer, (x0, y0, x1, y1), z, z + 0.12, DECK, WOOD)
        step = 3.2
        nx, ny = max(1, int((x1 - x0) / step)), max(1, int((y1 - y0) / step))
        for i in range(nx):
            for j in range(ny):
                if (i + j) % 2:
                    continue
                cx, cy = x0 + (i + 0.5) * (x1 - x0) / nx, y0 + (j + 0.5) * (y1 - y0) / ny
                add_prism(bm, layer, (cx, cy), z + 0.12, z + 0.8, 0.35, 0.35, 8, WHITE)
                add_prism(bm, layer, (cx, cy), z + 0.12, z + 2.2, 0.03, 0.03, 6, WHITE)
                add_prism(bm, layer, (cx, cy), z + 1.95, z + 2.3, 1.1, 0, 8, accent)
    elif kind == "solar":
        y = y0
        while y + 1.6 <= y1:
            add_face(bm, layer, ((x0, y, z + 0.3), (x1, y, z + 0.3), (x1, y + 1.6, z + 1.0),
                                 (x0, y + 1.6, z + 1.0)), SOLAR)  # fmt: skip
            add_box(bm, layer, (x0, y + 1.5, x1, y + 1.6), z, z + 1.0, STEEL, STEEL)
            y += 2.4
    elif kind == "greenhouse":
        add_box(bm, layer, (x0, y0, x1, y1), z, z + 2.0, GREENHOUSE, GREENHOUSE)
        add_gable(bm, layer, (x0, y0, x1, y1), z + 2.0, 1.2, GREENHOUSE, GREENHOUSE, 0.05)
        for wall in walls((x0, y0, x1, y1)):
            for k in range(1, max(2, round(wall.length / 1.5))):
                t = k / max(2, round(wall.length / 1.5))
                wall.quad(bm, layer, t - 0.03 / wall.length, t + 0.03 / wall.length, z, z + 2.0,
                          0.02, (0.95, 0.97, 0.96))  # fmt: skip
    else:
        rows = max(1, int((y1 - y0) / 1.6))
        for r in range(rows):
            ry = y0 + r * (y1 - y0) / rows
            bed = (x0, ry + 0.15, x1, ry + (y1 - y0) / rows - 0.15)
            add_box(bm, layer, bed, z, z + 0.4, WOOD, (0.36, 0.25, 0.14))
            x = x0 + 0.4
            k = 0
            while x < x1 - 0.3:
                add_blob(bm, layer, (x, (bed[1] + bed[3]) / 2), z + 0.4, z + 0.85, 0.28, 5,
                         GREENS[(r + k) % 3])  # fmt: skip
                x += 0.7
                k += 1


def local_lot(lot, frame: Frame) -> tuple[float, float, float, float]:
    """The lot as a rectangle of the building's frame, in metres."""
    points = [frame.local(x, y) for x, y in poly_m(lot["polygon"])]
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    return (min(xs), min(ys), max(xs), max(ys))


def add_band(bm, layer, outline, z0, z1, out, side, top) -> None:
    """A band of `out` metres around an outline, like `add_ring` for any shape."""
    outer = inset_polygon(outline, -out)
    n = len(outline)
    for k in range(n):
        j = (k + 1) % n
        add_slab(bm, layer, [outline[k], outline[j], outer[j], outer[k]], z0, z1, side, top)


def polygon_building(bm, layer, b, colours, palette, base: float, grass, windows) -> None:
    """A building whose footprint follows its lot: a prism per tier, with a facade on
    every edge (the street ones, `fronts`, carry the ground floor), bands, a cornice and a
    flat or planted roof."""
    floor_h = b["floor_height"] * MM
    tiers = b["tiers"]
    for n_tier, tier in enumerate(tiers):
        outline = poly_m(tier["polygon"])
        z0, z1 = (base + v * MM for v in tier["z"])
        covered = n_tier + 1 < len(tiers)
        add_slab(bm, layer, outline, z0, z1, colours["wall"], FLAT_ROOF)
        if b["facade"] == "two_tone" and tier["z"][0] == 0:
            band = oklch(palette["walls"][b["colour2"]])
            add_band(bm, layer, outline, z0, z0 + min(2, tier["floors"]) * floor_h, 0.02, band,
                     band)  # fmt: skip
        for k in range(len(outline)):
            wall = Wall(str(k), None, outline[k], outline[(k + 1) % len(outline)])
            front = tier["z"][0] == 0 and k in b["fronts"]
            facade(bm, layer, b, wall, tier, colours, windows, base, front)
        if b["string_course"]:
            for floor in range(1, tier["floors"]):
                z = z0 + floor * floor_h
                add_band(bm, layer, outline, z - 0.11, z + 0.11, 0.12, colours["trim"],
                         colours["trim"])  # fmt: skip
        if covered:
            add_band(bm, layer, outline, z1 - 0.3, z1, 0.25, colours["trim"], colours["trim"])
            continue
        if b["cornice"]:
            add_band(bm, layer, outline, z1 - 0.55, z1, 0.4, colours["trim"], colours["trim"])
        if b["parapet"] or b["roof"] == "garden":
            add_band(bm, layer, inset_polygon(outline, 0.3), z1, z1 + 0.9, 0.3, colours["wall"],
                     colours["trim"])  # fmt: skip
        if b["roof"] == "garden":
            bed = inset_polygon(outline, 1.0)
            add_slab(bm, layer, bed, z1, z1 + 0.35, (0.36, 0.25, 0.14), grass)
            cx = sum(p[0] for p in bed) / len(bed)
            cy = sum(p[1] for p in bed) / len(bed)
            for k, p in enumerate(bed):
                x, y = p[0] + (cx - p[0]) * 0.35, p[1] + (cy - p[1]) * 0.35
                size = 0.7 + 0.25 * (k % 3)
                add_blob(bm, layer, (x, y), z1 + 0.35, z1 + 0.35 + size * 1.6, size, 6,
                         (0.14, 0.42, 0.10) if k % 2 else (0.24, 0.52, 0.14))  # fmt: skip
        for kind_, x, y in b["roof_props"]:
            roof_prop(bm, layer, kind_, x * MM, y * MM, z1)


# ----------------------------------------------------------------------------------- neon

NEON_THICK = 0.26
"""Height of a neon band and width of a corner strip (m)."""
NEON_OUT = 0.1
SIGN_REACH = 1.2
"""How far a blade sign stands out of its wall (m)."""
SIGN_HEIGHT = 7.0
SIGN_DARK = (0.04, 0.04, 0.06)


def tier_outline(tier) -> list[tuple[float, float]]:
    if "polygon" in tier:
        return poly_m(tier["polygon"])
    x0, y0, x1, y1 = rect_m(tier["rect"])
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]


def glow_band(bm, layer, outline, z0, z1, out, colour) -> None:
    """A glowing band of `out` metres around an outline."""
    outer = inset_polygon(outline, -out)
    n = len(outline)
    for k in range(n):
        j = (k + 1) % n
        add_slab(bm, layer, [outline[k], outline[j], outer[j], outer[k]], z0, z1, colour, colour,
                 EMISSIVE)  # fmt: skip


def neon_dressing(bm, layer, b, palette, base: float) -> None:
    """Neon on a prism building (docs/plan-format.md, "Neon"): bands every few floors, strips
    up the corners, a blade sign on its street front and a billboard on its roof."""
    neon = b.get("neon")
    if not neon:
        return
    glow = oklch(palette["accents"][neon["colour"]])
    floor_h = b["floor_height"] * MM
    tiers = [t for t in b["tiers"] if t.get("part", "body") != "tower"]
    for tier in tiers:
        outline = tier_outline(tier)
        z0, z1 = (base + v * MM for v in tier["z"])
        if neon["bands"]:
            for floor in range(neon["bands"], tier["floors"], neon["bands"]):
                z = z0 + floor * floor_h
                glow_band(bm, layer, outline, z - NEON_THICK / 2, z + NEON_THICK / 2, NEON_OUT,
                          glow)  # fmt: skip
        if neon["edges"] and tier["floors"] > 2:
            for x, y in inset_polygon(outline, -NEON_OUT):
                add_prism(bm, layer, (x, y), z0 + floor_h, z1 - 0.7, NEON_THICK, NEON_THICK, 4,
                          glow, EMISSIVE)  # fmt: skip
    if neon["sign"]:
        neon_sign(bm, layer, b, neon["sign"], palette, base)
    if neon["billboard"]:
        top = max(tiers, key=lambda t: t["z"][1])
        outline = tier_outline(top)
        k = max(range(len(outline)),
                key=lambda i: math.dist(outline[i], outline[(i + 1) % len(outline)]))  # fmt: skip
        wall = Wall("roof", None, outline[k], outline[(k + 1) % len(outline)])
        if wall.length >= 4.0:
            billboard(bm, layer, wall, base + top["z"][1] * MM,
                      oklch(palette["accents"][neon["billboard"]["colour"]]))  # fmt: skip


def front_wall(b) -> Wall | None:
    """The wall of the building's first street front on its ground tier."""
    tier = next((t for t in b["tiers"] if t["z"][0] == 0 and t.get("part", "body") == "body"),
                None)  # fmt: skip
    if tier is None or not b["fronts"]:
        return None
    front = b["fronts"][0]
    if "polygon" in tier:
        outline = tier_outline(tier)
        return Wall(str(front), None, outline[front], outline[(front + 1) % len(outline)])
    return next(w for w in walls(rect_m(tier["rect"])) if w.name == front)


def neon_sign(bm, layer, b, sign, palette, base: float) -> None:
    """A vertical blade sign standing out of the front wall above the ground floor, glowing
    on both faces with dark bars like lines of text."""
    wall = front_wall(b)
    if wall is None or wall.length < 3.0:
        return
    floor_h = b["floor_height"] * MM
    top = base + max(t["z"][1] for t in b["tiers"]) * MM
    z0 = base + floor_h * 1.1
    z1 = min(top - 0.6, z0 + SIGN_HEIGHT)
    if z1 - z0 < 2.0:
        return
    t = sign["at"] / 1000

    def outline(half, near, far):
        h = half / wall.length
        return [wall.point(t - h, 0, near)[:2], wall.point(t + h, 0, near)[:2],
                wall.point(t + h, 0, far)[:2], wall.point(t - h, 0, far)[:2]]  # fmt: skip

    add_slab(bm, layer, outline(0.14, 0.05, SIGN_REACH), z0, z1, SIGN_DARK, SIGN_DARK)
    glow = oklch(palette["accents"][sign["colour"]])
    face = outline(0.18, 0.18, SIGN_REACH - 0.12)
    if sign.get("broken"):
        # A broken sign: about half of its letters have gone dark.
        z, k = z0 + 0.15, 0
        while z + 0.62 < z1 - 0.15:
            lit = mix32(b["lit_seed"], 500_000 + k) % 2 == 0
            add_slab(bm, layer, face, z, z + 0.62, glow if lit else SIGN_DARK,
                     glow if lit else SIGN_DARK, EMISSIVE if lit else BASE)  # fmt: skip
            z, k = z + 0.62, k + 1
    else:
        add_slab(bm, layer, face, z0 + 0.15, z1 - 0.15, glow, glow, EMISSIVE)
    bar = outline(0.2, 0.35, SIGN_REACH - 0.3)
    z = z0 + 0.5
    while z + 0.5 < z1:
        add_slab(bm, layer, bar, z, z + 0.12, SIGN_DARK, SIGN_DARK)
        z += 0.62


def billboard(bm, layer, wall: Wall, z: float, glow) -> None:
    """A billboard on two posts standing just inside a roof edge, its face to the street."""
    width = min(8.0, wall.length * 0.6)
    t0, t1 = 0.5 - width / 2 / wall.length, 0.5 + width / 2 / wall.length
    for t in (t0 + 0.4 / wall.length, t1 - 0.4 / wall.length):
        x, y, _ = wall.point(t, 0, -0.9)
        add_prism(bm, layer, (x, y), z, z + 1.2, 0.09, 0.09, 4, STEEL)
    add_box(bm, layer, wall.slab(t0, t1, -1.0, -0.8), z + 1.2, z + 4.0, SIGN_DARK, SIGN_DARK)
    wall.quad(bm, layer, t0 + 0.15 / wall.length, t1 - 0.15 / wall.length, z + 1.35, z + 3.85,
              -0.78, glow, EMISSIVE)  # fmt: skip


SHACK_WALLS = ((0.42, 0.22, 0.12), (0.20, 0.38, 0.36), (0.55, 0.36, 0.38),
               (0.55, 0.45, 0.25), (0.40, 0.40, 0.40), (0.18, 0.32, 0.55))  # fmt: skip
SHACK_ROOFS = ((0.32, 0.18, 0.10), (0.35, 0.36, 0.38))
DIRT = (0.24, 0.21, 0.17)
SHACK_WINDOW = (1.0, 0.70, 0.36)
WATER_TANK = (0.12, 0.30, 0.62)
CABLE = (0.04, 0.04, 0.05)
SICK_LIGHTS = ((0.80, 1.0, 0.45), (0.85, 0.95, 1.0), (1.0, 0.85, 0.40), (1.0, 0.35, 0.30))
"""Lit windows of a megablock: fluorescent green, cold white, yellow and a few red."""
MEGABLOCK_LIT = 140
"""Permille of a megablock's windows lit at night."""
AC_UNIT = (0.62, 0.62, 0.60)
GRIME = 0.62


def shacks(bm, layer, items, base: float, seed: int) -> None:
    """Favela shacks: painted boxes under overhanging tin roofs, a few lit windows, blue
    water tanks, and black cables slung between nearby rooftops."""
    tops = []
    for x0, y0, x1, y1, z0, z1, paint, lit, tank in items:
        rect = (x0 * MM, y0 * MM, x1 * MM, y1 * MM)
        za, zb = base + z0 * MM, base + z1 * MM
        wall = SHACK_WALLS[paint]
        add_box(bm, layer, rect, za, zb, wall, wall)
        roof = (rect[0] - 0.15, rect[1] - 0.15, rect[2] + 0.15, rect[3] + 0.15)
        add_box(bm, layer, roof, zb, zb + 0.12, SHACK_ROOFS[paint % 2], SHACK_ROOFS[paint % 2])
        if lit:
            side = walls(rect)[mix32(seed, x0 + y0 + z0) % 4]
            side.quad(bm, layer, 0.35, 0.65, za + 0.9, za + 1.7, 0.03, SHACK_WINDOW, EMISSIVE)
        if tank:
            cx, cy = (rect[0] + rect[2]) / 2, (rect[1] + rect[3]) / 2
            add_prism(bm, layer, (cx, cy), zb + 0.12, zb + 1.1, 0.45, 0.45, 8, WATER_TANK)
        tops.append(((rect[0] + rect[2]) / 2, (rect[1] + rect[3]) / 2, zb + 0.1))
    for k, a in enumerate(tops):
        if mix32(seed, k) % 5:
            continue
        b = tops[(k + 1 + mix32(seed, k + 7) % 6) % len(tops)]
        if 2.0 < math.dist(a[:2], b[:2]) < 9.0:
            add_beam(bm, layer, a, b, 0.05, CABLE)


def megablock_dressing(bm, layer, b, colours, base: float) -> None:
    """Air conditioners under many windows, dark streaks of grime down the walls and
    shacks built on the roof of a megablock."""
    floor_h = b["floor_height"] * MM
    seed = b["lit_seed"]
    grime = tuple(c * GRIME for c in colours["wall"])
    n = 0
    tiers = [t for t in b["tiers"] if t.get("part", "body") != "tower"]
    for tier in tiers:
        outline = tier_outline(tier)
        z0 = base + tier["z"][0] * MM
        for k in range(len(outline)):
            wall = Wall(str(k), None, outline[k], outline[(k + 1) % len(outline)])
            if wall.length < 3.0:
                continue
            bays = max(1, round(wall.length / (b["bay"] * MM)))
            for floor in range(1, tier["floors"]):
                for i in range(bays):
                    n += 1
                    if mix32(seed, 100_000 + n) % 4:
                        continue
                    t = (i + 0.5) / bays
                    h = 0.3 / wall.length
                    z = z0 + floor * floor_h + 0.1
                    add_box(bm, layer, wall.slab(t - h, t + h, 0.05, 0.5), z, z + 0.45,
                            AC_UNIT, AC_UNIT)  # fmt: skip
            for s in range(max(1, int(wall.length / 4))):
                if mix32(seed, 200_000 + n + s) % 3:
                    continue
                t = (s + 0.5) / max(1, int(wall.length / 4))
                top = z0 + (tier["floors"] - mix32(seed, 300_000 + s) % 3) * floor_h
                length = floor_h * (2 + mix32(seed, 400_000 + s) % 5)
                w = 0.35 / wall.length
                wall.quad(bm, layer, t - w, t + w, max(z0, top - length), top, 0.075, grime)
    top = max(tiers, key=lambda t: t["z"][1])
    roof = tier_outline(top)
    x0, x1 = min(p[0] for p in roof), max(p[0] for p in roof)
    y0, y1 = min(p[1] for p in roof), max(p[1] for p in roof)
    z = base + top["z"][1] * MM
    for k in range(2 + mix32(seed, 9) % 3):
        u = 0.15 + 0.7 * (mix32(seed, 10 + k) % 1000) / 1000
        v = 0.15 + 0.7 * (mix32(seed, 20 + k) % 1000) / 1000
        cx, cy = x0 + (x1 - x0) * u, y0 + (y1 - y0) * v
        paint = mix32(seed, 30 + k) % len(SHACK_WALLS)
        rect = (cx - 1.2, cy - 1.0, cx + 1.2, cy + 1.0)
        add_box(bm, layer, rect, z, z + 2.3, SHACK_WALLS[paint], SHACK_ROOFS[paint % 2])


def roof_extras(bm, layer, b, base: float) -> None:
    """A historic building's water tower, or a heliport, on the highest roof."""
    if b.get("rickety"):
        rickety(bm, layer, b, base, ROOF_TILE)
    if not b.get("historic") and not b.get("heliport"):
        return
    top = max((t for t in b["tiers"] if t.get("part", "body") != "tower"),
              key=lambda t: t["z"][1])  # fmt: skip
    outline = tier_outline(top)
    xs, ys = [p[0] for p in outline], [p[1] for p in outline]
    rect = (min(xs), min(ys), max(xs), max(ys))
    z = base + top["z"][1] * MM
    if b.get("historic"):
        if b["roof"] in ("flat", "garden"):
            water_tower(bm, layer, (rect[0] * 0.3 + rect[2] * 0.7, rect[1] * 0.3 + rect[3] * 0.7),
                        z)  # fmt: skip
        return
    heliport(bm, layer, rect, z, b["heliport"]["helicopter"])


def add_building(bm, layer, lot, b, palette, base: float, lighting, grass) -> None:
    """A building in its own frame; `lot` is its lot as a rectangle of that frame."""
    colours = {
        "wall": oklch(palette["walls"][b["colour"]]),
        "accent": oklch(palette["accents"][b["accent"]]),
        "trim": oklch(palette["trim"][b["trim"]]),
        "trim_dark": oklch(palette["trim"][1]),
        "roof": oklch(palette["roof"]),
        "lamps_on": lighting["lamps_on"],
    }
    wall_colour = colours["wall"]
    windows = Windows(b["lit_seed"], lighting["lit_permille"][b["type"]])
    if b.get("asian"):
        asian_building(bm, layer, b, rect_m(b["tiers"][0]["rect"]), base, colours, windows)
        return
    if b.get("ruin"):
        ruin_building(bm, layer, b, rect_m(b["tiers"][0]["rect"]), base, colours, windows)
        return
    if b.get("futur"):
        future_building(bm, layer, b, rect_m(b["tiers"][0]["rect"]), base, colours, windows)
        return
    if b.get("solar"):
        solar_building(bm, layer, b, rect_m(b["tiers"][0]["rect"]), base, colours, windows)
        return
    if b.get("farm") in FARM_SHAPES:
        FARM_SHAPES[b["farm"]](bm, layer, b, rect_m(b["tiers"][0]["rect"]), base, colours,
                               windows)  # fmt: skip
        return
    if b.get("medieval"):
        medieval_building(bm, layer, b, rect_m(b["tiers"][0]["rect"]), base, colours, windows)
        return
    if b.get("roman") in ROMAN_SHAPES:
        ROMAN_SHAPES[b["roman"]](bm, layer, b, rect_m(b["tiers"][0]["rect"]), base, colours,
                                 windows)  # fmt: skip
        return
    if b.get("megablock"):
        permille = min(lighting["lit_permille"][b["type"]], MEGABLOCK_LIT)
        windows = Windows(b["lit_seed"], permille, SICK_LIGHTS)
    if b["plan"] == "polygon":
        polygon_building(bm, layer, b, colours, palette, base, grass, windows)
        neon_dressing(bm, layer, b, palette, base)
        if b.get("megablock"):
            megablock_dressing(bm, layer, b, colours, base)
        roof_extras(bm, layer, b, base)
        return
    if b["type"] in SPECIAL_SHAPES:
        SPECIAL_SHAPES[b["type"]](bm, layer, b, rect_m(b["tiers"][0]["rect"]), base, colours,
                                  windows)  # fmt: skip
        return
    floor_h = b["floor_height"] * MM
    footprint = rect_m(b["footprint"])
    edges = {"s": (1, footprint[1]), "n": (3, footprint[3]), "e": (2, footprint[2]),
             "w": (0, footprint[0])}  # fmt: skip
    paints = []
    if b["mural"]:
        paints = [oklch(palette["trim"][0])]
        paints += [oklch(palette["accents"][k]) for k in b["mural"]["accents"]]

    if b["type"] == "rowhouse":
        front_garden(bm, layer, lot, b["fronts"], base, grass)

    tiers = b["tiers"]
    stack = [t for t in tiers if t["part"] in ("body", "setback")]
    for tier in tiers:
        rect = rect_m(tier["rect"])
        z0, z1 = (base + v * MM for v in tier["z"])
        covered = any(t is not tier and t["part"] == "setback" and t["z"][0] == tier["z"][1]
                      for t in stack)  # fmt: skip
        kind = b["roof"] if tier["part"] in ("body", "setback") else WING_ROOF[b["roof"]]
        top_colour = wall_colour if kind == "gable" and not covered else FLAT_ROOF
        add_box(bm, layer, rect, z0, z1, wall_colour, top_colour)
        if b["facade"] == "two_tone" and tier["z"][0] == 0:
            band = oklch(palette["walls"][b["colour2"]])
            add_ring(bm, layer, rect, z0, z0 + min(2, tier["floors"]) * floor_h, 0.02, band,
                     band)  # fmt: skip
        for wall in walls(rect):
            index, edge = edges[wall.name]
            on_edge = rect[index] == edge
            if b["mural"] and wall.name == b["mural"]["side"] and on_edge and (
                    tier["part"] == "body"):  # fmt: skip
                mural(bm, layer, wall, z0 + (floor_h if tier["z"][0] == 0 else 0), z1 - 0.4,
                      paints)  # fmt: skip
                continue
            facade(bm, layer, b, wall, tier, colours, windows, base,
                   wall.name in b["fronts"] and on_edge)  # fmt: skip
        if b["string_course"]:
            for floor in range(1, tier["floors"]):
                z = z0 + floor * floor_h
                add_ring(
                    bm, layer, rect, z - 0.11, z + 0.11, 0.12, colours["trim"], colours["trim"]
                )
        if covered:
            add_ring(bm, layer, rect, z1 - 0.3, z1, 0.25, colours["trim"], colours["trim"])
            continue
        if b["cornice"]:
            add_ring(bm, layer, rect, z1 - 0.55, z1, 0.4, colours["trim"], colours["trim"])
        if tier["part"] == "tower":
            add_cap(bm, layer, b["tower_cap"], rect, z1, colours["roof"], colours["trim"])
            continue
        roof(bm, layer, b, kind, rect, z1, colours, grass, tier is stack[-1])
    neon_dressing(bm, layer, b, palette, base)
    if b.get("megablock"):
        megablock_dressing(bm, layer, b, colours, base)
    roof_extras(bm, layer, b, base)


def roof(bm, layer, b, kind, rect, z, colours, grass, main: bool) -> None:
    """The roof of one exposed volume; the main one also carries props and its roof use."""
    wall_colour = colours["wall"]
    if kind == "gable":
        span = min(rect[2] - rect[0], rect[3] - rect[1])
        add_gable(bm, layer, rect, z, span * 0.42, colours["roof"], wall_colour)
        return
    if kind == "hip":
        add_hip(bm, layer, rect, z, colours["roof"])
        return
    if kind == "mansard":
        add_mansard(bm, layer, rect, z, colours["roof"], colours["trim"], b["bay"] * MM)
        return
    if b["parapet"] or kind == "garden":
        inner = (rect[0] + 0.3, rect[1] + 0.3, rect[2] - 0.3, rect[3] - 0.3)
        add_ring(bm, layer, inner, z, z + 0.9, 0.3, wall_colour, colours["trim"])
    if kind == "garden":
        bed = (rect[0] + 1.0, rect[1] + 1.0, rect[2] - 1.0, rect[3] - 1.0)
        add_box(bm, layer, bed, z, z + 0.35, (0.36, 0.25, 0.14), grass)
        cx = (rect[0] + rect[2]) / 2
        add_box(bm, layer, (cx - 0.7, bed[1], cx + 0.7, bed[3]), z + 0.35, z + 0.38, PLAZA, PLAZA)
        w, h = bed[2] - bed[0], bed[3] - bed[1]
        for k, (fx, fy) in enumerate(((0.15, 0.2), (0.3, 0.75), (0.2, 0.5), (0.7, 0.25),
                                      (0.85, 0.6), (0.75, 0.85), (0.65, 0.5))):  # fmt: skip
            size = 0.7 + 0.25 * (k % 3)
            add_blob(bm, layer, (bed[0] + fx * w, bed[1] + fy * h), z + 0.35, z + 0.35 + size * 1.6,
                     size, 6, (0.14, 0.42, 0.10) if k % 2 else (0.24, 0.52, 0.14))  # fmt: skip
    if not main:
        return
    if b["roof_use"]:
        roof_use(bm, layer, b["roof_use"], z, colours["accent"])
    for kind_, x, y in b["roof_props"]:
        roof_prop(bm, layer, kind_, x * MM, y * MM, z)


def front_garden(bm, layer, lot, fronts, base, grass) -> None:
    """Lawn between a rowhouse and the street, edged by a hedge with a gap for the path."""
    add_box(bm, layer, lot, base, base + 0.06, grass, grass)
    for wall in walls(lot):
        if wall.name not in fronts:
            continue
        gap = 0.7 / wall.length
        for t0, t1 in ((0.02, 0.5 - gap), (0.5 + gap, 0.98)):
            add_box(bm, layer, wall.slab(t0, t1, -0.75, -0.15), base, base + 0.9, HEDGE, HEDGE)


# ---------------------------------------------------------------------------------- city


def slab_depth(plan) -> float:
    x0, _, x1, _ = rect_m(plan["site"]["rect"])
    return (x1 - x0) * SLAB_DEPTH_SHARE


SURFACES = {
    "sidewalk": (CURB, CURB_SIDE, SIDEWALK),
    "road": (0.0, ASPHALT, ASPHALT),
    "paving": (CURB, CURB_SIDE, PAVING),
    "quay": (CURB, STONE, QUAY),
    "water": (WATER_LEVEL, WATER, WATER),
}
"""surface -> (top height, side colour, top colour); grass surfaces use the season."""
DRIVEABLE = ("street", "boulevard", "lane")


class Corridor:
    """A corridor in its own terms: u along its centre line (a polyline, metres) from its
    start, v across from its right edge to its left one, `width` metres apart."""

    def __init__(self, bm, layer, points_mm, width: float, outline_mm=None) -> None:
        self.bm, self.layer, self.width = bm, layer, width
        self.points = [(x * MM, y * MM) for x, y in points_mm]
        self.starts = [0.0]
        for a, b in zip(self.points, self.points[1:], strict=False):
            self.starts.append(self.starts[-1] + math.dist(a, b))
        self.length = self.starts[-1]
        self.cuts = None
        if outline_mm:
            ring = poly_m(outline_mm)
            end = self.points[-1]
            # The outline starts with the start cut's right end and closes on its left end;
            # the end cut is the pair of neighbours whose middle is nearest the line's end.
            k = min(range(len(ring) - 1),
                    key=lambda i: math.dist(((ring[i][0] + ring[i + 1][0]) / 2,
                                             (ring[i][1] + ring[i + 1][1]) / 2), end))  # fmt: skip
            self.cuts = ((ring[0], ring[-1]), (ring[k], ring[k + 1]))

    def _across(self, u: float, v: float) -> tuple[float, float]:
        """A point v metres from the right edge, on the cut when u is an end."""
        if self.cuts and (u <= 0.0 or u >= self.length):
            right, left = self.cuts[0] if u <= 0.0 else self.cuts[1]
            t = v / self.width
            return (right[0] + (left[0] - right[0]) * t, right[1] + (left[1] - right[1]) * t)
        return self.point(u, v)

    def _segment(self, u: float) -> int:
        for k in range(len(self.points) - 2):
            if u <= self.starts[k + 1]:
                return k
        return len(self.points) - 2

    def point(self, u: float, v: float) -> tuple[float, float]:
        k = self._segment(u)
        a, b = self.points[k], self.points[k + 1]
        d = (b[0] - a[0], b[1] - a[1])
        t = (u - self.starts[k]) / (self.starts[k + 1] - self.starts[k])
        n = _left(d, v - self.width / 2)
        return (a[0] + d[0] * t + n[0], a[1] + d[1] * t + n[1])

    def _joint(self, k: int, v: float) -> tuple[float, float]:
        """The mitred corner at the k-th inner vertex, v metres from the right edge."""
        prev, here, nxt = self.points[k - 1], self.points[k], self.points[k + 1]
        d0, d1 = (here[0] - prev[0], here[1] - prev[1]), (nxt[0] - here[0], nxt[1] - here[1])
        n0, n1 = _left(d0, v - self.width / 2), _left(d1, v - self.width / 2)
        meet = _line_meet((here[0] + n0[0], here[1] + n0[1]), d0,
                          (here[0] + n1[0], here[1] + n1[1]), d1)  # fmt: skip
        return meet or (here[0] + n1[0], here[1] + n1[1])

    def outline(self, u0, u1, v0, v1) -> list[tuple[float, float]]:
        """The patch u0..u1 along and v0..v1 across, counter-clockwise."""
        inner = [k for k in range(1, len(self.points) - 1) if u0 < self.starts[k] < u1]
        right = [self._across(u0, v0), *(self._joint(k, v0) for k in inner),
                 self._across(u1, v0)]  # fmt: skip
        left = [self._across(u0, v1), *(self._joint(k, v1) for k in inner), self._across(u1, v1)]
        return right + left[::-1]

    def box(self, u0, u1, v0, v1, z0, z1, side, top, material=BASE):
        if u1 <= u0 or v1 <= v0:
            return
        add_slab(self.bm, self.layer, self.outline(u0, u1, v0, v1), z0, z1, side, top, material)


def street(bm, layer, entry, profiles, grass) -> None:
    """Strips of the corridor's cross-section, then markings: zebra crossings at both ends
    of every carriageway, a dashed centre line on streets, paving joints on walkways."""
    width = sum(w for _, w in profiles[entry["kind"]]) * MM
    c = Corridor(bm, layer, entry["points"], width, entry["polygon"])
    if DIRT_ROADS and mix32(sum(map(ord, entry["id"])), 7) % 4 == 0:
        # A street gone back to grass: only two worn wheel ruts cross it.
        c.box(0, c.length, 0.0, c.width, GROUND_BOTTOM, GRASS, CURB_SIDE, grass)
        for v in (c.width / 2 - 1.0, c.width / 2 + 0.7):
            c.box(0, c.length, v, v + 0.3, GRASS, GRASS + 0.01, ASPHALT, ASPHALT)
        return
    v = 0.0
    roads = []
    for surface, width_mm in profiles[entry["kind"]]:
        w = width_mm * MM
        if surface in ("median", "verge", "lawn"):
            c.box(0, c.length, v, v + w, GROUND_BOTTOM, GRASS, CURB_SIDE, grass)
        else:
            top, side, colour = SURFACES[surface]
            c.box(0, c.length, v, v + w, GROUND_BOTTOM, top, side, colour,
                  GLOSS if surface == "water" else BASE)  # fmt: skip
        if surface == "road":
            roads.append((v, v + w))
        if surface == "paving":
            u = 2.0
            while u < c.length - 1.0:
                c.box(u, u + 0.12, v + 0.2, v + w - 0.2, CURB, CURB + 0.01, PAVING_JOINT,
                      PAVING_JOINT)  # fmt: skip
                u += 2.0
        v += w
    if DIRT_ROADS:
        return
    if ROMAN_ROADS:
        # An earthen carriageway with a band of grey paving stones down its middle.
        for r0, r1 in roads:
            band = (r1 - r0) * 0.6
            across = max(2, int(band / 1.1))
            u, k = 0.3, 0
            while u + 1.1 < c.length - 0.3:
                for i in range(across):
                    jitter = (mix32(len(entry["id"]) + k, i) % 100) / 400
                    v0 = r0 + (r1 - r0 - band) / 2 + band * i / across + jitter
                    colour = BASALT[(k + i) % len(BASALT)]
                    c.box(u + jitter, u + 1.0, v0, v0 + band / across - 0.12, 0.0, 0.03,
                          colour, colour)  # fmt: skip
                u, k = u + 1.2, k + 1
        return
    zebra = 3.2
    for r0, r1 in roads:
        for u0 in (0.4, c.length - 0.4 - zebra):
            s = r0 + 0.4
            while s + 0.5 <= r1 - 0.3:
                c.box(u0, u0 + zebra, s, s + 0.5, 0.0, MARK, LINE_WHITE, LINE_WHITE)
                s += 1.0
    if entry["kind"] in ("street", "lane") and roads:
        r0, r1 = roads[0]
        centre = (r0 + r1) / 2
        colour = LINE_YELLOW if entry["kind"] == "street" else LINE_WHITE
        u = zebra + 2.0
        while u + 2.0 <= c.length - zebra - 2.0:
            c.box(u, u + 2.0, centre - 0.08, centre + 0.08, 0.0, MARK, colour, colour)
            u += 4.0


def bridge_span(bm, layer, c: Corridor, u0, u1, roads) -> None:
    """A deck across the corridor between u0 and u1: a sidewalk-coloured slab with the
    carriageway strips (`roads`, v ranges) laid on it, parapets, and a stone vault."""
    u0, u1 = max(0.0, u0), min(c.length, u1)
    if BROKEN_BRIDGES:
        # A fallen bridge: its two ends still stand, stepping stones cross the gap.
        third = (u1 - u0) / 3
        for a, b in ((u0, u0 + third), (u1 - third, u1)):
            c.box(a, b, 1.0, c.width - 1.0, -0.7, CURB, RUIN_STONE, RUIN_DARK)
            c.box(a, b, 1.0, 1.6, CURB, CURB + 0.8, RUIN_STONE, MOSS)
        u = u0 + third + 1.0
        while u < u1 - third - 0.8:
            v = c.width / 2 + (0.6 if int(u) % 2 else -0.6)
            c.box(u, u + 0.9, v - 0.5, v + 0.5, WATER_LEVEL - 1.0, WATER_LEVEL + 0.25,
                  RUIN_DARK, RUIN_STONE)  # fmt: skip
            u += 1.6
        return
    if ASIAN_BRIDGES:
        # A humped stone deck with red railings on posts.
        n = max(4, int((u1 - u0) / 1.5))
        hump = min(2.2, (u1 - u0) * 0.1)
        for k in range(n):
            a, b = u0 + (u1 - u0) * k / n, u0 + (u1 - u0) * (k + 1) / n
            z = CURB + hump * math.sin(math.pi * (k + 0.5) / n)
            c.box(a, b, 0.3, c.width - 0.3, z - 0.7, z, STONE, PAVING)
            for v0, v1 in ((0.3, 0.5), (c.width - 0.5, c.width - 0.3)):
                c.box(a, b, v0, v1, z + 0.85, z + 1.0, LACQUER, LACQUER)
                if k % 2 == 0:
                    c.box(a, a + 0.2, v0, v1, z, z + 1.1, LACQUER, LACQUER)
        return
    if WOODEN_BRIDGES:
        # Planks across the corridor on timber trestles, with rails.
        u = u0
        k = 0
        while u < u1:
            plank = WOOD if k % 2 else (0.42, 0.28, 0.16)
            c.box(u, min(u1, u + 0.45), 0.4, c.width - 0.4, -0.2, CURB, plank, plank)
            u, k = u + 0.5, k + 1
        for v in (0.4, c.width - 0.6):
            c.box(u0, u1, v, v + 0.2, CURB, CURB + 1.0, WOOD, WOOD)
        p = u0 + 2.0
        while p < u1 - 1.0:
            for v in (0.8, c.width / 2 - 0.2, c.width - 1.2):
                c.box(p - 0.2, p + 0.2, v, v + 0.4, WATER_LEVEL - 1.5, -0.2, TIMBER, TIMBER)
            p += 4.0
        return
    c.box(u0, u1, 0.0, c.width, -0.7, CURB, STONE, SIDEWALK)
    for v0, v1 in roads:
        c.box(u0, u1, v0, v1, CURB, CURB + 0.02, ASPHALT, ASPHALT)
    for v0, v1 in ((0.0, 0.45), (c.width - 0.45, c.width)):
        c.box(u0, u1, v0, v1, CURB, CURB + 1.0, STONE, STONE)
    arches = max(1, round((u1 - u0) / 9.0)) if ROMAN_BRIDGES else 1
    for n in range(arches):
        a0 = u0 + (u1 - u0) * n / arches
        a1 = u0 + (u1 - u0) * (n + 1) / arches
        steps = 7
        for k in range(steps):
            t0, t1 = k / steps, (k + 1) / steps
            mid = (t0 + t1) / 2
            depth = 4 * mid * (1 - mid) * (2.6 if ROMAN_BRIDGES else 1.0)
            z_low = WATER_LEVEL - 0.2 + (-0.7 - WATER_LEVEL + 0.2) * min(1.0, depth)
            c.box(a0 + (a1 - a0) * t0, a0 + (a1 - a0) * t1, 0.6, c.width - 0.6, z_low, -0.7,
                  STONE, STONE)  # fmt: skip
        if ROMAN_BRIDGES and n:
            c.box(a0 - 0.9, a0 + 0.9, 0.3, c.width - 0.3, WATER_LEVEL - 1.5, -0.7, STONE, STONE)


def roundabout(bm, layer, entry, season) -> None:
    """A round island with a kerb and a white edge line, and on it a fountain, flower beds
    or a statue (a tree is a plant); the ring around it is the intersection's asphalt."""
    cx, cy = (v * MM for v in entry["point"])
    r = entry["roundabout"]["island"] * MM
    grass = GRASS_BY_SEASON[season]
    add_prism(bm, layer, (cx, cy), 0.0, MARK, r + 0.45, r + 0.45, 32, LINE_WHITE)
    add_prism(bm, layer, (cx, cy), 0.0, CURB, r, r, 32, CURB_SIDE, cap=False)
    add_prism(bm, layer, (cx, cy), CURB, CURB, r, r, 32, grass)
    add_prism(bm, layer, (cx, cy), CURB, CURB + 0.06, r, r * 0.97, 32, grass)
    kind = entry["roundabout"]["feature"]
    z = CURB + 0.06
    if kind == "fountain":
        add_prism(bm, layer, (cx, cy), z, z + 0.5, r * 0.6, r * 0.6, 20, STONE)
        add_prism(bm, layer, (cx, cy), z + 0.5, z + 0.45, r * 0.52, r * 0.52, 20, WATER, GLOSS)
        add_prism(bm, layer, (cx, cy), z, z + 1.8, 0.35, 0.25, 8, STONE)
        add_prism(bm, layer, (cx, cy), z + 1.8, z + 2.0, 1.0, 1.0, 12, STONE)
    elif kind == "flowers":
        colour = SNOW if season == "winter" else FLOWERS
        for k in range(8):
            a = 2 * math.pi * k / 8
            x, y = cx + math.cos(a) * r * 0.6, cy + math.sin(a) * r * 0.6
            paint = colour if season == "winter" else colour[k % len(colour)]
            add_blob(bm, layer, (x, y), z, z + 0.7, 0.75, 6, paint)
        add_blob(bm, layer, (cx, cy), z, z + 1.4, 1.2, 8, (0.18, 0.46, 0.12))
    elif kind == "statue":
        add_box(bm, layer, (cx - 1.0, cy - 1.0, cx + 1.0, cy + 1.0), z, z + 1.8, STONE, STONE)
        add_prism(bm, layer, (cx, cy), z + 1.8, z + 3.6, 0.38, 0.32, 8, COPPER)
        add_blob(bm, layer, (cx, cy), z + 3.5, z + 4.2, 0.38, 8, COPPER)


def crossing(bm, layer, entry, grid, water, season="summer") -> None:
    """Asphalt with sidewalk corners, or the ground under a canal bridge."""
    outline = poly_m(entry["polygon"])
    x0, y0, x1, y1 = bbox_m(entry["polygon"])
    if not entry["bridge"] or water["kind"] != "canal":
        add_slab(bm, layer, outline, GROUND_BOTTOM, 0.0, ASPHALT, ASPHALT)
        for square in entry["sidewalks"]:
            add_slab(bm, layer, poly_m(square), GROUND_BOTTOM, CURB, CURB_SIDE, SIDEWALK)
        if entry["roundabout"]:
            roundabout(bm, layer, entry, season)
        return
    q = grid["quay"] * MM
    if water["line"][0] == "h":
        add_box(bm, layer, (x0, y0, x1, y0 + q), GROUND_BOTTOM, CURB, STONE, QUAY)
        add_box(bm, layer, (x0, y1 - q, x1, y1), GROUND_BOTTOM, CURB, STONE, QUAY)
        add_box(bm, layer, (x0, y0 + q, x1, y1 - q), GROUND_BOTTOM, WATER_LEVEL, WATER, WATER,
                GLOSS)  # fmt: skip
    else:
        add_box(bm, layer, (x0, y0, x0 + q, y1), GROUND_BOTTOM, CURB, STONE, QUAY)
        add_box(bm, layer, (x1 - q, y0, x1, y1), GROUND_BOTTOM, CURB, STONE, QUAY)
        add_box(bm, layer, (x0 + q, y0, x1 - q, y1), GROUND_BOTTOM, WATER_LEVEL, WATER, WATER,
                GLOSS)  # fmt: skip


def suspension(bm, layer, c, u0: float, u1: float, glow) -> None:
    """Towers at both ends of a bridge, two glowing main cables sagging between them and
    hangers down to the deck."""
    if u1 - u0 < 12.0:
        return
    deck = CURB
    top = deck + TOWER_HEIGHT
    sides = (0.45, c.width - 0.45)
    for u in (u0 + 1.0, u1 - 1.0):
        for v in sides:
            add_prism(bm, layer, c.point(u, v), -1.0, top, 0.45, 0.35, 4, STEEL)
        a, b = (c.point(u, v) for v in sides)
        add_beam(bm, layer, (*a, top - 1.0), (*b, top - 1.0), 0.5, STEEL)
    mid, half = (u0 + u1) / 2, (u1 - u0) / 2 - 1.0
    steps = 12
    for v in sides:
        cable = []
        for k in range(steps + 1):
            u = u0 + 1.0 + (u1 - u0 - 2.0) * k / steps
            z = deck + 2.0 + (top - deck - 2.4) * ((u - mid) / half) ** 2
            cable.append((*c.point(u, v), z))
        for p, q in zip(cable, cable[1:], strict=False):
            add_beam(bm, layer, p, q, 0.14, glow, EMISSIVE)
        for p in cable[1:-1]:
            add_beam(bm, layer, (p[0], p[1], deck + 1.0), p, 0.05, STEEL)


def bridges(bm, layer, plan) -> None:
    """Decks where corridors cross the river, and over wet intersections."""
    water = plan["water"]
    profiles = plan["grid"]["profiles"]
    street_width = plan["grid"]["street"] * MM
    for entry in plan["streets"]:
        c = Corridor(bm, layer, entry["points"], street_width, entry["polygon"])
        roads, v = [], 0.0
        for surface, width_mm in profiles[entry["kind"]]:
            if surface == "road":
                roads.append((v, v + width_mm * MM))
            v += width_mm * MM
        for a, b in entry["bridges"]:
            reach = BRIDGE_REACH
            bridge_span(bm, layer, c, a * MM - reach, b * MM + reach, roads)
            if SUSPENSION and water["kind"] in ("river", "lake"):
                suspension(bm, layer, c, a * MM - reach, b * MM + reach,
                           oklch(plan["traits"]["palette"]["accents"][1]))  # fmt: skip
    sidewalk = plan["grid"]["sidewalk"] * MM
    # The cut ends of the streets: an intersection's sides that a street arrives across.
    ends = set()
    for entry in plan["streets"]:
        ring = [tuple(p) for p in entry["polygon"]]
        ends.update(zip(ring, ring[1:] + ring[:1], strict=True))
    for entry in plan["intersections"]:
        if not entry["bridge"]:
            continue
        x0, y0, x1, y1 = bbox(entry["polygon"])
        cx, cy = (x0 + x1) // 2, (y0 + y1) // 2
        if water["kind"] == "canal":
            # A deck across the canal: along y when the canal runs along x.
            if water["line"][0] == "h":
                c = Corridor(bm, layer, [(cx, y0), (cx, y1)], (x1 - x0) * MM)
            else:
                c = Corridor(bm, layer, [(x0, cy), (x1, cy)], (y1 - y0) * MM)
            bridge_span(bm, layer, c, 0.0, c.length, [(sidewalk, c.width - sidewalk)])
            continue
        node_deck(bm, layer, entry, sidewalk, ends)


def node_deck(bm, layer, entry, sidewalk: float, ends) -> None:
    """An intersection over the water: a deck of its own shape, asphalt out to the
    carriageways that meet it, and parapets only along the sides open to the water (not
    across the streets that arrive)."""
    outline = poly_m(entry["polygon"])
    add_slab(bm, layer, outline, -0.7, CURB, STONE, SIDEWALK)
    add_slab(bm, layer, inset_polygon(outline, sidewalk), CURB, CURB + 0.02, ASPHALT, ASPHALT)
    for a, b in zip(entry["polygon"], [*entry["polygon"][1:], entry["polygon"][0]], strict=True):
        if (tuple(a), tuple(b)) in ends or (tuple(b), tuple(a)) in ends:
            continue
        pa, pb = (a[0] * MM, a[1] * MM), (b[0] * MM, b[1] * MM)
        if math.dist(pa, pb) < 0.5:
            continue
        n = _left((pb[0] - pa[0], pb[1] - pa[1]), 0.45)
        add_slab(bm, layer, [pa, pb, (pb[0] + n[0], pb[1] + n[1]), (pa[0] + n[0], pa[1] + n[1])],
                 CURB, CURB + 1.0, STONE, STONE)  # fmt: skip
    cx, cy = (v * MM for v in entry["point"])
    add_prism(bm, layer, (cx, cy), WATER_LEVEL - 0.2, -0.7, 1.6, 1.4, 8, STONE)


LAKE_CAP_STEPS = 8
"""A lake's rounded ends are drawn as this many slices of a quarter circle each side."""


def river_outline(river, extra: float) -> tuple[list, list]:
    """Left and right edges (m) `extra` beyond the water, offset along averaged normals. A
    lake's edges run on round its two ends, closing to its tips."""
    points = [(x * MM, y * MM) for x, y in river["points"]]
    half = river["width"] * MM / 2 + extra
    if river.get("closed"):
        return _lake_outline(points, half)
    left, right = [], []
    for k, (x, y) in enumerate(points):
        a = points[max(0, k - 1)]
        b = points[min(len(points) - 1, k + 1)]
        dx, dy = b[0] - a[0], b[1] - a[1]
        length = math.hypot(dx, dy) or 1.0
        nx, ny = -dy / length, dx / length
        left.append((x + nx * half, y + ny * half))
        right.append((x - nx * half, y - ny * half))
    return left, right


def _lake_outline(points, half: float) -> tuple[list, list]:
    """A lake's two shores, `half` metres from its centre line, as one ribbon: from near its
    first tip round the first end, along the line, and round the last end to near its last
    tip (the ribbon's own ends are slices too thin to see)."""

    def edges(p, u, n, angle):
        s, c = math.sin(angle), math.cos(angle)
        return (
            (p[0] + half * (u[0] * s + n[0] * c), p[1] + half * (u[1] * s + n[1] * c)),
            (p[0] + half * (u[0] * s - n[0] * c), p[1] + half * (u[1] * s - n[1] * c)),
        )

    def frame(a, b):
        length = math.dist(a, b) or 1.0
        u = ((b[0] - a[0]) / length, (b[1] - a[1]) / length)
        return u, (-u[1], u[0])

    left, right = [], []
    u, n = frame(points[1], points[0])  # looking out of the first end
    for k in range(LAKE_CAP_STEPS, 0, -1):
        # Round the first end: seen from inside, its left shore is the line's right one.
        r, ll = edges(points[0], u, n, math.pi / 2 * k / (LAKE_CAP_STEPS + 0.5))
        left.append(ll)
        right.append(r)
    for k, (x, y) in enumerate(points):
        a = points[max(0, k - 1)]
        b = points[min(len(points) - 1, k + 1)]
        _, (nx, ny) = frame(a, b)
        left.append((x + nx * half, y + ny * half))
        right.append((x - nx * half, y - ny * half))
    u, n = frame(points[-2], points[-1])
    for k in range(1, LAKE_CAP_STEPS + 1):
        ll, r = edges(points[-1], u, n, math.pi / 2 * k / (LAKE_CAP_STEPS + 0.5))
        left.append(ll)
        right.append(r)
    return left, right


def river_cutter(river, season, materials, collection):
    """A ribbon solid with a trapezoid cross-section: carving it out of the ground leaves a
    channel whose banks slope from the bed up to the ground, muddy at the waterline and
    grassy above it."""
    levels = (CUTTER_TOP, WATER_LEVEL + MUD_LINE, RIVER_BED)
    rings = [river_outline(river, (z - WATER_LEVEL) / BANK_SLOPE) for z in levels]
    # The cross-section, walked so that each face between two points faces outwards.
    profile = [(rings[0][0], CUTTER_TOP), (rings[0][1], CUTTER_TOP),
               (rings[1][1], levels[1]), (rings[2][1], RIVER_BED),
               (rings[2][0], RIVER_BED), (rings[1][0], levels[1])]  # fmt: skip
    grass = tuple(c * 0.85 for c in GRASS_BY_SEASON[season])
    colours = (BANK, grass, BANK, BANK, BANK, grass)
    bm, layer = new_bmesh()
    count = len(profile)
    for k in range(len(rings[0][0]) - 1):
        for i in range(count):
            (a, za), (b, zb) = profile[i], profile[(i + 1) % count]
            add_face(bm, layer, ((*a[k], za), (*b[k], zb), (*b[k + 1], zb), (*a[k + 1], za)),
                     colours[i])  # fmt: skip
    for k, flip in ((0, True), (-1, False)):
        cap = [(*ring[k], z) for ring, z in profile]
        add_face(bm, layer, cap[::-1] if flip else cap, BANK)
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=0.0005)
    return new_object("river_cutter", bm, materials, collection)


def carve(objects, cutter) -> None:
    """Subtract the cutter from each object through a boolean modifier, then bake it."""
    depsgraph = bpy.context.evaluated_depsgraph_get()
    for obj in objects:
        modifier = obj.modifiers.new("river", "BOOLEAN")
        modifier.operation, modifier.solver, modifier.object = "DIFFERENCE", "EXACT", cutter
        # Ground meshes are stacks of touching and overlapping boxes, not one clean solid.
        modifier.use_self = True
        modifier.use_hole_tolerant = True
        depsgraph.update()
        baked = bpy.data.meshes.new_from_object(obj.evaluated_get(depsgraph))
        old = obj.data
        obj.modifiers.remove(modifier)
        obj.data = baked
        bpy.data.meshes.remove(old)
        baked.name = obj.name


def river_water(bm, layer, river, season, site) -> None:
    """The water surface along the channel, cut at the slab's edges, and reed clumps along
    both banks."""
    left, right = river_outline(river, WATER_REACH)
    x0, y0, x1, y1 = site

    def clamp(p):
        return (min(x1, max(x0, p[0])), min(y1, max(y0, p[1])))

    def inside(p):
        return x0 <= p[0] <= x1 and y0 <= p[1] <= y1

    for k in range(len(left) - 1):
        quad = (left[k], right[k], right[k + 1], left[k + 1])
        if not any(inside(p) for p in quad):
            continue
        add_face(bm, layer, [(*clamp(p), WATER_LEVEL) for p in quad], WATER, GLOSS)
    reed = REED_BY_SEASON[season]
    left, right = river_outline(river, -0.5)
    for k in range(2, len(left) - 2, REED_STEP):
        for x, y in (left[k], right[k]):
            if not (x0 + 1 <= x <= x1 - 1 and y0 + 1 <= y <= y1 - 1):
                continue
            for j, (ox, oy, h) in enumerate(((0, 0, 1.6), (0.35, 0.2, 1.2), (-0.3, 0.25, 1.4))):
                add_box(bm, layer, (x + ox - 0.06, y + oy - 0.06, x + ox + 0.06, y + oy + 0.06),
                        WATER_LEVEL, WATER_LEVEL + h + 0.1 * j, reed, reed)  # fmt: skip


def plaza(ground, ground_layer, bm, layer, lot, palette) -> None:
    """A small paved plaza with its centrepiece: a fountain, a statue or an obelisk (a big
    tree is a plant)."""
    add_slab(ground, ground_layer, poly_m(lot["polygon"], 0.3), CURB, CURB + 0.05, PLAZA_RING,
             PLAZA)  # fmt: skip
    x, y = (v * MM for v in lot["feature"]["point"])
    z = CURB + 0.05
    kind = lot["feature"]["kind"]
    if kind == "fountain":
        add_prism(bm, layer, (x, y), z, z + 0.5, 2.6, 2.6, 16, STONE)
        add_prism(bm, layer, (x, y), z + 0.5, z + 0.45, 2.3, 2.3, 16, WATER, GLOSS)
        add_prism(bm, layer, (x, y), z, z + 1.6, 0.35, 0.25, 8, STONE)
        add_prism(bm, layer, (x, y), z + 1.6, z + 1.8, 0.9, 0.9, 12, STONE)
    elif kind == "statue":
        add_box(bm, layer, (x - 1.0, y - 1.0, x + 1.0, y + 1.0), z, z + 1.6, STONE, STONE)
        add_prism(bm, layer, (x, y), z + 1.6, z + 3.2, 0.35, 0.3, 8, COPPER)
        add_blob(bm, layer, (x, y), z + 3.1, z + 3.8, 0.35, 8, COPPER)
    elif kind == "obelisk":
        add_box(bm, layer, (x - 1.1, y - 1.1, x + 1.1, y + 1.1), z, z + 0.8, STONE, STONE)
        add_prism(bm, layer, (x, y), z + 0.8, z + 8.0, 0.7, 0.45, 4, STONE, rotation=math.pi / 4)
        add_prism(bm, layer, (x, y), z + 8.0, z + 9.0, 0.45, 0.0, 4, STONE, rotation=math.pi / 4)


def walk(bm, layer, start_mm, end_mm, width: float, z0, z1, colour) -> None:
    """A straight path between two points."""
    a = (start_mm[0] * MM, start_mm[1] * MM)
    b = (end_mm[0] * MM, end_mm[1] * MM)
    n = _left((b[0] - a[0], b[1] - a[1]), width / 2)
    add_slab(bm, layer, [(a[0] - n[0], a[1] - n[1]), (b[0] - n[0], b[1] - n[1]),
                         (b[0] + n[0], b[1] + n[1]), (a[0] + n[0], a[1] + n[1])], z0, z1,
             colour, colour)  # fmt: skip


def park(bm, layer, entry, season) -> None:
    grass = GRASS_BY_SEASON[season]
    for part in entry["polygons"]:
        add_slab(bm, layer, poly_m(part), GROUND_BOTTOM, GRASS, CURB_SIDE, grass)
    for path in entry["park"]["paths"]:
        r = rect_m(path)
        if DIRT_ROADS:
            # A worn footpath: narrower, earth-coloured, barely above the grass.
            if r[2] - r[0] < r[3] - r[1]:
                c = (r[0] + r[2]) / 2
                r = (c - 0.6, r[1], c + 0.6, r[3])
            else:
                c = (r[1] + r[3]) / 2
                r = (r[0], c - 0.6, r[2], c + 0.6)
            add_box(bm, layer, r, GRASS, GRASS + 0.01, TRACK, TRACK)
        else:
            add_box(bm, layer, r, GRASS, GRASS + 0.03, PAVING, PAVING)
    for start, end in entry["park"].get("walks", []):
        if DIRT_ROADS:
            walk(bm, layer, start, end, 1.2, GRASS, GRASS + 0.01, TRACK)
        else:
            walk(bm, layer, start, end, 3.0, GRASS, GRASS + 0.03, PAVING)
    if entry["park"]["pond"]:
        pond = rect_m(entry["park"]["pond"])
        add_box(bm, layer, (pond[0] - 0.5, pond[1] - 0.5, pond[2] + 0.5, pond[3] + 0.5), GRASS,
                GRASS + 0.15, STONE, STONE)  # fmt: skip
        add_box(bm, layer, pond, GRASS, GRASS + 0.17, WATER, WATER, GLOSS)
    for k, bed in enumerate(entry["park"]["beds"]):
        if MEDITERRANEAN:
            # Horti: clipped box hedges instead of flower beds.
            add_box(bm, layer, rect_m(bed), GRASS, GRASS + 0.9, HEDGE, HEDGE)
        else:
            flower_bed(bm, layer, rect_m(bed), k, season)
    if MEDITERRANEAN:
        for part in entry["polygons"]:
            outline = inset_polygon(poly_m(part), 0.8)
            add_band(bm, layer, outline, GRASS, GRASS + 1.1, 0.5, HEDGE, HEDGE)


def flower_bed(bm, layer, r, k, season) -> None:
    add_box(bm, layer, r, GRASS, GRASS + 0.3, (0.40, 0.26, 0.14), (0.34, 0.22, 0.12))
    colour = FLOWERS[k % len(FLOWERS)] if season != "winter" else SNOW
    x = r[0] + 0.3
    while x < r[2] - 0.3:
        y = r[1] + 0.3
        while y < r[3] - 0.3:
            add_box(bm, layer, (x - 0.18, y - 0.18, x + 0.18, y + 0.18), GRASS + 0.3, GRASS + 0.5,
                    colour, colour)  # fmt: skip
            y += 0.6
        x += 0.6


# ---------------------------------------------------------------------------- landmarks


LAWN_LANDMARKS = ("chapel", "cathedral", "theatre", "stadium", "lake_pavilion")


def landmark_ground(bm, layer, lm, season, parts) -> None:
    """The landmark's block, a lawn or a plaza (`parts`: its polygons), with paths or rings
    around the landmark's own square."""
    x0, y0, x1, y1 = rect_m(lm["rect"])
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    if lm["kind"] in LAWN_LANDMARKS:
        for part in parts:
            add_slab(bm, layer, poly_m(part), GROUND_BOTTOM, GRASS, CURB_SIDE,
                     GRASS_BY_SEASON[season])  # fmt: skip
        add_box(bm, layer, (cx - 2.0, y0, cx + 2.0, y1), GRASS, GRASS + 0.03, PAVING, PAVING)
        add_box(bm, layer, (x0, cy - 2.0, x1, cy + 2.0), GRASS, GRASS + 0.03, PAVING, PAVING)
        return
    for part in parts:
        add_slab(bm, layer, poly_m(part), GROUND_BOTTOM, CURB, CURB_SIDE, PLAZA)
    add_prism(bm, layer, (cx, cy), CURB, CURB + 0.03, 15.0, 15.0, 24, PLAZA_RING)
    add_prism(bm, layer, (cx, cy), CURB + 0.03, CURB + 0.05, 13.5, 13.5, 24, PLAZA)


def stepped_vault(bm, layer, x0, x1, y0, y1, z_spring, z_crown, colour, steps=6) -> None:
    """An arch over [x0, x1] at depth [y0, y1], as stacked boxes, filling down from the crown."""
    for k in range(steps):
        t0, t1 = k / steps, (k + 1) / steps
        mid = (t0 + t1) / 2
        z_low = z_spring + (z_crown - z_spring) * math.sqrt(max(0.0, 1 - (2 * mid - 1) ** 2))
        add_box(bm, layer, (x0 + (x1 - x0) * t0, y0, x0 + (x1 - x0) * t1, y1), z_low, z_crown,
                colour, colour)  # fmt: skip


def lm_fountain(bm, layer, c, h, p, lit):
    cx, cy = c
    add_prism(bm, layer, c, CURB, CURB + 0.7, 7.0, 7.0, 20, STONE)
    add_prism(bm, layer, c, CURB + 0.7, CURB + 0.72, 6.5, 6.5, 20, WATER, GLOSS)
    add_prism(bm, layer, c, CURB, CURB + h * 0.55, 0.7, 0.5, 10, STONE)
    add_prism(bm, layer, c, CURB + h * 0.55, CURB + h * 0.62, 0.5, 2.2, 12, STONE)
    add_prism(bm, layer, c, CURB + h * 0.62, CURB + h, 0.35, 0, 8, (0.70, 0.88, 0.95))
    for k in range(8):
        a = 2 * math.pi * k / 8
        x, y = cx + 9.5 * math.cos(a), cy + 9.5 * math.sin(a)
        flower_bed(bm, layer, (x - 1.0, y - 1.0, x + 1.0, y + 1.0), k, p["season"])


def lm_clock_tower(bm, layer, c, h, p, lit):
    cx, cy = c
    side = 3.2
    r = (cx - side, cy - side, cx + side, cy + side)
    add_box(bm, layer, r, CURB, CURB + h * 0.8, p["wall"], p["wall"])
    add_ring(bm, layer, r, CURB + h * 0.62, CURB + h * 0.64, 0.25, p["trim"], p["trim"])
    for w in walls(r):
        z = CURB + h * 0.70
        w.quad(bm, layer, 0.25, 0.75, z - 1.6, z + 1.6, 0.06, (0.96, 0.95, 0.90),
               EMISSIVE if lit else BASE)  # fmt: skip
        w.quad(bm, layer, 0.48, 0.52, z - 0.1, z + 1.2, 0.09, DOOR)
        w.quad(bm, layer, 0.5, 0.68, z - 0.06, z + 0.06, 0.09, DOOR)
    add_ring(bm, layer, r, CURB + h * 0.8, CURB + h * 0.82, 0.4, p["trim"], p["trim"])
    add_prism(bm, layer, c, CURB + h * 0.82, CURB + h, side * 1.42, 0, 4, p["roof"],
              rotation=math.pi / 4)  # fmt: skip


def lm_chapel(bm, layer, c, h, p, lit):
    cx, cy = c
    white = (0.95, 0.92, 0.84)
    nave = (cx - 6.0, cy - 2.0, cx + 6.0, cy + 14.0)
    add_box(bm, layer, nave, GRASS, GRASS + 8.0, white, white)
    for w in walls(nave):
        if w.name in ("e", "w"):
            for t in (0.2, 0.4, 0.6, 0.8):
                w.quad(bm, layer, t - 0.03, t + 0.03, GRASS + 2.5, GRASS + 6.0, 0.05,
                       LIT_WINDOW if lit else p["accent"], EMISSIVE if lit else BASE)  # fmt: skip
    add_gable(bm, layer, nave, GRASS + 8.0, 5.0, p["roof"], white)
    tower = (cx - 2.5, cy - 7.0, cx + 2.5, cy - 2.0)
    add_box(bm, layer, tower, GRASS, GRASS + h * 0.72, white, white)
    for w in walls(tower):
        w.quad(bm, layer, 0.3, 0.7, GRASS + h * 0.58, GRASS + h * 0.68, 0.05, DOOR)
    add_prism(bm, layer, (cx, cy - 4.5), GRASS + h * 0.72, GRASS + h, 3.6, 0, 4, p["roof"],
              rotation=math.pi / 4)  # fmt: skip
    walls(nave)[0].quad(bm, layer, 0.4, 0.6, GRASS, GRASS + 3.2, 0.05, WOOD)


def lm_ferris_wheel(bm, layer, c, h, p, lit):
    cx, cy = c
    radius = h / 2 - 1.5
    hub = CURB + radius + 2.0
    ring_colour, material = (LAMP_LIGHT, EMISSIVE) if lit else (p["accent"], BASE)
    segments = 20
    points = [(cx + radius * math.cos(a), cy, hub + radius * math.sin(a))
              for a in (2 * math.pi * k / segments for k in range(segments))]  # fmt: skip
    for k in range(segments):
        add_beam(bm, layer, points[k], points[(k + 1) % segments], 0.5, ring_colour, material)
        if k % 2 == 0:
            add_beam(bm, layer, (cx, cy, hub), points[k], 0.2, (0.9, 0.9, 0.9))
            x, _, z = points[k]
            colour = p["walls"][(k // 2) % len(p["walls"])]
            add_box(bm, layer, (x - 0.9, cy - 0.9, x + 0.9, cy + 0.9), z - 2.0, z - 0.4, colour,
                    colour)  # fmt: skip
    for dy in (-4.0, 4.0):
        for dx in (-radius * 0.45, radius * 0.45):
            add_beam(bm, layer, (cx + dx, cy + dy, CURB), (cx, cy + dy * 0.2, hub), 0.6,
                     (0.9, 0.9, 0.9))  # fmt: skip
    add_box(bm, layer, (cx - 4.0, cy - 2.5, cx + 4.0, cy + 2.5), CURB, CURB + 0.4, p["wall"],
            p["wall"])  # fmt: skip


def lm_tv_tower(bm, layer, c, h, p, lit):
    add_prism(bm, layer, c, CURB, CURB + 4.0, 7.0, 3.0, 12, CONCRETE)
    add_prism(bm, layer, c, CURB + 4.0, CURB + h * 0.62, 2.2, 1.4, 12, CONCRETE)
    add_prism(bm, layer, c, CURB + h * 0.62, CURB + h * 0.66, 1.4, 6.0, 12, p["accent"])
    add_prism(bm, layer, c, CURB + h * 0.66, CURB + h * 0.71, 6.0, 6.0, 12,
              LIT_WINDOW if lit else CURTAIN_GLASS, EMISSIVE if lit else BASE)  # fmt: skip
    add_prism(bm, layer, c, CURB + h * 0.71, CURB + h * 0.74, 6.0, 2.0, 12, p["accent"])
    add_prism(bm, layer, c, CURB + h * 0.74, CURB + h * 0.98, 0.6, 0.2, 8, (0.92, 0.92, 0.92))
    add_prism(bm, layer, c, CURB + h * 0.98, CURB + h, 0.35, 0.35, 8, BEACON, EMISSIVE)


def lm_triumphal_arch(bm, layer, c, h, p, lit):
    cx, cy = c
    w, d, opening = 20.0, 8.0, 7.0
    spring = h * 0.42
    crown = h * 0.62
    pier = (w - opening) / 2
    for x0 in (cx - w / 2, cx + opening / 2):
        add_box(bm, layer, (x0, cy - d / 2, x0 + pier, cy + d / 2), CURB, CURB + crown, STONE,
                STONE)  # fmt: skip
    stepped_vault(bm, layer, cx - opening / 2, cx + opening / 2, cy - d / 2, cy + d / 2,
                  CURB + spring, CURB + crown, STONE)  # fmt: skip
    attic = (cx - w / 2, cy - d / 2, cx + w / 2, cy + d / 2)
    add_box(bm, layer, attic, CURB + crown, CURB + h, STONE, STONE)
    add_ring(bm, layer, attic, CURB + crown - 0.4, CURB + crown, 0.3, p["trim"], p["trim"])
    add_ring(bm, layer, attic, CURB + h - 0.5, CURB + h, 0.35, p["trim"], p["trim"])
    for side in (cy - d / 2, cy + d / 2):
        out = -0.05 if side < cy else 0.05
        y = side + out
        add_face(bm, layer, ((cx - 5.0, y, CURB + crown + 1.0), (cx + 5.0, y, CURB + crown + 1.0),
                             (cx + 5.0, y, CURB + h - 1.2), (cx - 5.0, y, CURB + h - 1.2))[::1 if
                 side > cy else -1], p["accent"])  # fmt: skip


def lm_obelisk(bm, layer, c, h, p, lit):
    add_prism(bm, layer, c, CURB, CURB + 0.6, 9.0, 9.0, 20, STONE)
    add_prism(bm, layer, c, CURB + 0.6, CURB + 0.62, 8.4, 8.4, 20, WATER, GLOSS)
    add_prism(bm, layer, c, CURB, CURB + 1.6, 2.6, 2.6, 4, STONE, rotation=math.pi / 4)
    add_prism(bm, layer, c, CURB + 1.6, CURB + h * 0.9, 1.6, 1.0, 4, (0.86, 0.80, 0.66),
              rotation=math.pi / 4)  # fmt: skip
    add_prism(bm, layer, c, CURB + h * 0.9, CURB + h, 1.0, 0, 4, (0.95, 0.78, 0.30),
              rotation=math.pi / 4)  # fmt: skip


def lm_statue(bm, layer, c, h, p, lit):
    cx, cy = c
    bronze = (0.26, 0.48, 0.40)
    add_box(bm, layer, (cx - 3.0, cy - 3.0, cx + 3.0, cy + 3.0), CURB, CURB + 1.0, STONE, STONE)
    add_box(bm, layer, (cx - 2.0, cy - 2.0, cx + 2.0, cy + 2.0), CURB + 1.0, CURB + h * 0.42,
            STONE, STONE)  # fmt: skip
    base = CURB + h * 0.42
    add_prism(bm, layer, c, base, base + h * 0.38, 1.1, 0.7, 8, bronze)
    add_prism(bm, layer, c, base + h * 0.38, base + h * 0.47, 0.55, 0.5, 8, bronze)
    add_beam(bm, layer, (cx + 0.5, cy, base + h * 0.33), (cx + 0.9, cy, base + h * 0.55), 0.35,
             bronze)  # fmt: skip
    add_prism(bm, layer, (cx + 0.9, cy), base + h * 0.55, base + h * 0.58, 0.25, 0.4, 6,
              LAMP_LIGHT if lit else (0.95, 0.78, 0.30), EMISSIVE if lit else BASE)  # fmt: skip


def lm_cathedral(bm, layer, c, h, p, lit):
    cx, cy = c
    cream = (0.92, 0.88, 0.78)
    copper = (0.30, 0.56, 0.48)
    nave = (cx - 7.0, cy - 15.0, cx + 7.0, cy + 15.0)
    add_box(bm, layer, nave, GRASS, GRASS + h * 0.38, cream, cream)
    add_gable(bm, layer, nave, GRASS + h * 0.38, 5.0, p["roof"], cream)
    transept = (cx - 14.0, cy - 4.0, cx + 14.0, cy + 4.0)
    add_box(bm, layer, transept, GRASS, GRASS + h * 0.38, cream, cream)
    add_gable(bm, layer, transept, GRASS + h * 0.38, 4.0, p["roof"], cream)
    for w in walls(nave):
        if w.name in ("e", "w"):
            for t in (0.12, 0.25, 0.75, 0.88):
                w.quad(bm, layer, t - 0.02, t + 0.02, GRASS + 3.0, GRASS + h * 0.3, 0.05,
                       LIT_WINDOW if lit else p["accent"], EMISSIVE if lit else BASE)  # fmt: skip
    drum = GRASS + h * 0.45
    add_prism(bm, layer, c, GRASS + h * 0.38, drum, 5.5, 5.5, 12, cream)
    radius, rise = 5.8, h * 0.4
    for k in range(5):
        a0, a1 = math.pi / 2 * k / 5, math.pi / 2 * (k + 1) / 5
        add_prism(bm, layer, c, drum + rise * math.sin(a0), drum + rise * math.sin(a1),
                  radius * math.cos(a0), radius * math.cos(a1), 12, copper, cap=k == 4)  # fmt: skip
    add_prism(bm, layer, c, drum + rise - 0.3, GRASS + h, 0.9, 0, 8, (0.95, 0.80, 0.30))
    for tx in (cx - 5.0, cx + 5.0):
        tower = (tx - 2.0, cy - 17.0, tx + 2.0, cy - 13.0)
        add_box(bm, layer, tower, GRASS, GRASS + h * 0.6, cream, cream)
        add_prism(bm, layer, (tx, cy - 15.0), GRASS + h * 0.6, GRASS + h * 0.78, 2.9, 0, 4,
                  copper, rotation=math.pi / 4)  # fmt: skip
    front = walls(nave)[0]
    front.quad(bm, layer, 0.4, 0.6, GRASS, GRASS + 4.0, 0.05, WOOD)
    front.quad(bm, layer, 0.38, 0.62, GRASS + h * 0.22, GRASS + h * 0.33, 0.05,
               LIT_WINDOW if lit else p["accent"], EMISSIVE if lit else BASE)  # fmt: skip


def lm_theatre(bm, layer, c, h, p, lit):
    cx, cy = c
    cream = (0.94, 0.90, 0.80)
    hall = (cx - 14.0, cy - 6.0, cx + 14.0, cy + 12.0)
    add_box(bm, layer, hall, GRASS, GRASS + h * 0.8, p["wall"], p["roof"])
    add_ring(bm, layer, hall, GRASS + h * 0.8 - 0.6, GRASS + h * 0.8, 0.4, cream, cream)
    portico = (cx - 10.0, cy - 12.0, cx + 10.0, cy - 6.0)
    add_box(bm, layer, (portico[0] - 1, portico[1] - 2.0, portico[2] + 1, portico[3]), GRASS,
            GRASS + 0.8, STONE, STONE)  # fmt: skip
    for k in range(6):
        x = portico[0] + 1.6 + k * (portico[2] - portico[0] - 3.2) / 5
        add_prism(bm, layer, (x, portico[1] + 1.0), GRASS + 0.8, GRASS + h * 0.68, 0.6, 0.55, 10,
                  cream)  # fmt: skip
    add_box(bm, layer, portico, GRASS + h * 0.68, GRASS + h * 0.76, cream, cream)
    y = portico[1] - 0.05
    add_face(bm, layer, ((portico[0], y, GRASS + h * 0.76), (portico[2], y, GRASS + h * 0.76),
                         (cx, y, GRASS + h)), cream)  # fmt: skip
    add_face(bm, layer, ((portico[0], y, GRASS + h * 0.76), (cx, y, GRASS + h),
                         (cx, portico[3], GRASS + h), (portico[0], portico[3], GRASS + h * 0.76)),
             p["roof"])  # fmt: skip
    right = (portico[2], portico[3], GRASS + h * 0.76)
    add_face(bm, layer, (right, (cx, portico[3], GRASS + h), (cx, y, GRASS + h),
                         (portico[2], y, GRASS + h * 0.76)), p["roof"])  # fmt: skip
    front = walls(hall)[0]
    for t in (0.3, 0.5, 0.7):
        front.quad(bm, layer, t - 0.04, t + 0.04, GRASS + 0.8, GRASS + 4.0, 0.05,
                   LIT_WINDOW if lit else DOOR, EMISSIVE if lit else BASE)  # fmt: skip


def lm_museum(bm, layer, c, h, p, lit):
    cx, cy = c
    hall = (cx - 17.0, cy - 11.0, cx + 17.0, cy + 11.0)
    add_box(bm, layer, hall, CURB, CURB + h * 0.42, STONE, (0.82, 0.80, 0.76))
    add_ring(bm, layer, hall, CURB + h * 0.42 - 0.5, CURB + h * 0.42, 0.35, p["trim"], p["trim"])
    for w in walls(hall):
        w.quad(bm, layer, 0.08, 0.92, CURB + 1.0, CURB + h * 0.32, 0.05,
               LIT_WINDOW if lit else CURTAIN_GLASS, EMISSIVE if lit else BASE)  # fmt: skip
    base, radius, rise = CURB + h * 0.42, 8.0, h * 0.58
    for k in range(6):
        a0, a1 = math.pi / 2 * k / 6, math.pi / 2 * (k + 1) / 6
        add_prism(bm, layer, c, base + rise * math.sin(a0), base + rise * math.sin(a1),
                  radius * math.cos(a0), radius * math.cos(a1), 16,
                  LIT_WINDOW if lit else CURTAIN_GLASS, EMISSIVE if lit else BASE,
                  cap=k == 5)  # fmt: skip
    add_box(bm, layer, (cx - 4.0, cy - 14.0, cx + 4.0, cy - 11.0), CURB + 3.2, CURB + 3.5,
            p["accent"], p["accent"])  # fmt: skip


def lm_stadium(bm, layer, c, h, p, lit):
    cx, cy = c
    rx, ry, inner, segments = 21.0, 16.0, 0.62, 24

    def at(angle, share, z):
        return (cx + rx * share * math.cos(angle), cy + ry * share * math.sin(angle), z)

    for k in range(segments):
        a0, a1 = 2 * math.pi * k / segments, 2 * math.pi * (k + 1) / segments
        seats = p["walls"][k % 3]
        add_face(bm, layer, (at(a0, 1, GRASS), at(a1, 1, GRASS), at(a1, 1, GRASS + h),
                             at(a0, 1, GRASS + h)), CONCRETE)  # fmt: skip
        add_face(bm, layer, (at(a0, inner, GRASS + 1.5), at(a1, inner, GRASS + 1.5),
                             at(a1, 1, GRASS + h), at(a0, 1, GRASS + h)), seats)  # fmt: skip
    pitch = [at(2 * math.pi * k / segments, inner, GRASS + 0.05) for k in range(segments)]
    add_face(bm, layer, pitch, (0.18, 0.52, 0.16))
    add_box(bm, layer, (cx - 0.1, cy - ry * inner, cx + 0.1, cy + ry * inner), GRASS + 0.05,
            GRASS + 0.07, LINE_WHITE, LINE_WHITE)  # fmt: skip
    for a in (math.pi / 4, 3 * math.pi / 4, 5 * math.pi / 4, 7 * math.pi / 4):
        x, y, _ = at(a, 1.05, 0)
        add_box(bm, layer, (x - 0.2, y - 0.2, x + 0.2, y + 0.2), GRASS, GRASS + h + 6.0, STEEL,
                STEEL)  # fmt: skip
        add_box(bm, layer, (x - 1.2, y - 0.3, x + 1.2, y + 0.3), GRASS + h + 6.0, GRASS + h + 7.2,
                LAMP_LIGHT if lit else STEEL, LAMP_LIGHT if lit else STEEL,
                EMISSIVE if lit else BASE)  # fmt: skip


def lm_radio_mast(bm, layer, c, h, p, lit):
    """A red-and-white lattice mast on guy wires, with aircraft warning lights."""
    cx, cy = c
    add_box(bm, layer, (cx - 3.0, cy - 3.0, cx + 3.0, cy + 3.0), 0.1, 0.3, CONCRETE, CONCRETE)
    base_half, top_half = 1.6, 0.35
    sections = 10
    corners = ((-1, -1), (1, -1), (1, 1), (-1, 1))
    for k in range(sections):
        z0, z1 = 0.3 + h * k / sections, 0.3 + h * (k + 1) / sections
        r0 = base_half + (top_half - base_half) * k / sections
        r1 = base_half + (top_half - base_half) * (k + 1) / sections
        colour = BEACON if k % 2 == 0 else (0.95, 0.95, 0.95)
        for (ax, ay), (bx, by) in zip(corners, corners[1:] + corners[:1], strict=True):
            add_beam(bm, layer, (cx + ax * r0, cy + ay * r0, z0), (cx + ax * r1, cy + ay * r1, z1),
                     0.18, colour)  # fmt: skip
            add_beam(bm, layer, (cx + ax * r0, cy + ay * r0, z0), (cx + bx * r1, cy + by * r1, z1),
                     0.08, colour)  # fmt: skip
    for z in (0.3 + h * 0.5, 0.3 + h):
        add_prism(bm, layer, c, z, z + 0.6, 0.45, 0.45, 8, BEACON, EMISSIVE)
    for ax, ay in corners:
        add_beam(bm, layer, (cx, cy, 0.3 + h * 0.7), (cx + ax * 8.0, cy + ay * 8.0, 0.1), 0.05,
                 (0.55, 0.55, 0.55))  # fmt: skip


def lm_windmill(bm, layer, c, h, p, lit):
    cx, cy = c
    white = (0.95, 0.93, 0.88)
    tower = h * 0.66
    add_prism(bm, layer, c, 0.1, tower, 3.4, 2.3, 8, white)
    add_prism(bm, layer, c, tower, tower + 2.4, 2.6, 0.4, 8, p["roof"])
    walls((cx - 1.0, cy - 3.3, cx + 1.0, cy - 3.0))[0].quad(bm, layer, 0.0, 1.0, 0.1, 2.3, 0.02,
                                                             WOOD)  # fmt: skip
    hub = (cx, cy - 2.9, tower + 0.6)
    for k in range(4):
        a = math.pi / 4 + k * math.pi / 2
        tip = (cx + 7.5 * math.cos(a), cy - 3.0, tower + 0.6 + 7.5 * math.sin(a))
        add_beam(bm, layer, hub, tip, 0.25, WOOD)
        mid = (hub[0] + (tip[0] - hub[0]) * 0.25, hub[2] + (tip[2] - hub[2]) * 0.25)
        nx, nz = -math.sin(a) * 0.9, math.cos(a) * 0.9
        y = cy - 3.05
        sail = (
            (mid[0], y, mid[1]),
            (tip[0], y, tip[2]),
            (tip[0] + nx, y, tip[2] + nz),
            (mid[0] + nx, y, mid[1] + nz),
        )
        add_face(bm, layer, sail, (0.90, 0.86, 0.76))


def lm_water_tower(bm, layer, c, h, p, lit):
    cx, cy = c
    tank_z = h * 0.62
    radius = 4.2
    legs = [(cx + 3.0 * math.cos(a), cy + 3.0 * math.sin(a))
            for a in (2 * math.pi * k / 6 for k in range(6))]  # fmt: skip
    for k, (x, y) in enumerate(legs):
        add_beam(bm, layer, (x * 1.0 + (x - cx) * 0.3, y + (y - cy) * 0.3, 0.1), (x, y, tank_z),
                 0.35, STEEL)  # fmt: skip
        nx, ny = legs[(k + 1) % 6]
        add_beam(bm, layer, (x, y, tank_z * 0.5), (nx, ny, tank_z * 0.5), 0.18, STEEL)
    centre_z = tank_z + radius
    for k in range(8):
        a0, a1 = -math.pi / 2 + math.pi * k / 8, -math.pi / 2 + math.pi * (k + 1) / 8
        colour = (0.95, 0.95, 0.95) if k in (3, 4) else p["accent"]
        add_prism(bm, layer, c, centre_z + radius * math.sin(a0), centre_z + radius * math.sin(a1),
                  max(0.05, radius * math.cos(a0)), max(0.05, radius * math.cos(a1)), 14, colour,
                  cap=k == 7)  # fmt: skip
    add_prism(bm, layer, c, centre_z + radius - 0.1, h, 0.25, 0.25, 6, BEACON, EMISSIVE)


def lm_observatory(bm, layer, c, h, p, lit):
    cx, cy = c
    white = (0.94, 0.94, 0.92)
    wall_h = h * 0.5
    add_prism(bm, layer, c, 0.1, wall_h, 6.0, 6.0, 16, white)
    radius, rise = 6.2, h * 0.5
    for k in range(5):
        a0, a1 = math.pi / 2 * k / 5, math.pi / 2 * (k + 1) / 5
        add_prism(bm, layer, c, wall_h + rise * math.sin(a0), wall_h + rise * math.sin(a1),
                  radius * math.cos(a0), radius * math.cos(a1), 16, (0.80, 0.82, 0.86),
                  cap=k == 4)  # fmt: skip
    add_box(bm, layer, (cx - 0.7, cy - radius - 0.05, cx + 0.7, cy - radius + 0.6), wall_h,
            wall_h + rise * 0.9, DOOR, DOOR)  # fmt: skip
    annex = (cx - 9.0, cy - 3.0, cx - 5.5, cy + 3.0)
    add_box(bm, layer, annex, 0.1, 3.5, p["wall"], p["roof"])
    add_box(bm, layer, (cx - 7.5, cy - 7.5, cx + 7.5, cy + 7.5), 0.1, 0.2, PAVING, PAVING)


LANDMARK_SHAPES = {
    "fountain": lm_fountain, "clock_tower": lm_clock_tower, "chapel": lm_chapel,
    "ferris_wheel": lm_ferris_wheel, "tv_tower": lm_tv_tower,
    "triumphal_arch": lm_triumphal_arch, "obelisk": lm_obelisk, "statue": lm_statue,
    "cathedral": lm_cathedral, "theatre": lm_theatre, "museum": lm_museum,
    "stadium": lm_stadium, "radio_mast": lm_radio_mast, "windmill": lm_windmill,
    "water_tower": lm_water_tower, "observatory": lm_observatory,
    "amphitheatre": lambda *a: lm_amphitheatre(*a), "grand_temple": lambda *a: lm_grand_temple(*a),
    "colonnade": lambda *a: lm_colonnade(*a), "column": lambda *a: lm_column(*a),
    "villa": lambda *a: lm_villa(*a), "tholos": lambda *a: lm_tholos(*a),
    "forum": lambda *a: lm_forum(*a), "roman_theatre": lambda *a: lm_roman_theatre(*a),
    "circus": lambda *a: lm_circus(*a),
    "castle": lambda *a: lm_castle(*a),
    "gothic_cathedral": lambda *a: lm_cathedral_gothic(*a),
    "market_square": lambda *a: lm_market_square(*a),
    "town_hall": lambda *a: lm_town_hall(*a), "gallows": lambda *a: lm_gallows(*a),
    "farmstead": lambda *a: lm_farmstead(*a),
    "grain_elevator": lambda *a: lm_grain_elevator(*a), "wind_pump": lambda *a: lm_wind_pump(*a),
    "wind_turbine": lambda *a: lm_wind_turbine(*a),
    "supertrees": lambda *a: lm_supertrees(*a), "biodome": lambda *a: lm_biodome(*a),
    "geodesic": lambda *a: lm_geodesic(*a), "wind_tower": lambda *a: lm_wind_tower(*a),
    "greenhouse_farm": lambda *a: lm_greenhouse_farm(*a),
    "step_pyramid": lambda *a: lm_step_pyramid(*a),
    "waterfall_temple": lambda *a: lm_waterfall_temple(*a),
    "ruined_arena": lambda *a: lm_ruined_arena(*a), "great_gate": lambda *a: lm_great_gate(*a),
    "broken_tower": lambda *a: lm_broken_tower(*a), "stone_circle": lambda *a: lm_stone_circle(*a),
    "broken_aqueduct": lambda *a: lm_broken_aqueduct(*a),
    "space_needle": lambda *a: lm_space_needle(*a), "sphere": lambda *a: lm_sphere(*a),
    "sculpture_fountain": lambda *a: lm_sculpture_fountain(*a),
    "sky_arch": lambda *a: lm_sky_arch(*a), "spaceport": lambda *a: lm_spaceport(*a),
    "solar_field": lambda *a: lm_solar_field(*a), "radar": lambda *a: lm_radar(*a),
    "pagoda": lambda *a: lm_pagoda(*a), "tenshu": lambda *a: lm_tenshu(*a),
    "sect_hall": lambda *a: lm_sect_hall(*a), "lake_pavilion": lambda *a: lm_lake_pavilion(*a),
    "hanging_temple": lambda *a: lm_hanging_temple(*a),
    "peak_pavilion": lambda *a: lm_peak_pavilion(*a),
    "waterfall_shrine": lambda *a: lm_waterfall_shrine(*a), "paifang": lambda *a: lm_paifang(*a),
}  # fmt: skip


def landmark(bm, layer, lm, palette, season, lit) -> None:
    x0, y0, x1, y1 = rect_m(lm["rect"])
    paint = {
        "wall": oklch(palette["walls"][0]),
        "walls": [oklch(w) for w in palette["walls"]],
        "accent": oklch(palette["accents"][0]),
        "roof": oklch(palette["roof"]),
        "trim": oklch(palette["trim"][0]),
        "season": season,
    }
    LANDMARK_SHAPES[lm["kind"]](bm, layer, ((x0 + x1) / 2, (y0 + y1) / 2), lm["height"] * MM,
                                paint, lit)  # fmt: skip


def lighthouse(bm, layer, lm, lit) -> None:
    x0, y0, x1, y1 = rect_m(lm["rect"])
    add_box(bm, layer, (x0, y0, x1, y1), WATER_LEVEL - 0.2, CURB, DECK, DECK)
    mx, my = (x0 + x1) / 2, (y0 + y1) / 2
    end = {"north": (mx, y1 - 3.0), "south": (mx, y0 + 3.0), "east": (x1 - 3.0, my),
           "west": (x0 + 3.0, my)}[lm["side"]]  # fmt: skip
    height = lm["height"] * MM
    shaft = height * 0.78
    bands = 5
    for k in range(bands):
        z0, z1 = CURB + shaft * k / bands, CURB + shaft * (k + 1) / bands
        r0, r1 = 2.6 * (1 - 0.35 * k / bands), 2.6 * (1 - 0.35 * (k + 1) / bands)
        colour = (0.95, 0.95, 0.93) if k % 2 == 0 else (0.80, 0.10, 0.08)
        add_prism(bm, layer, end, z0, z1, r0, r1, 10, colour, cap=k == bands - 1)
    top = CURB + shaft
    add_prism(bm, layer, end, top, top + 0.4, 2.3, 2.3, 10, STEEL)
    add_prism(bm, layer, end, top + 0.4, CURB + height * 0.92, 1.3, 1.3, 10,
              LAMP_LIGHT if lit else CURTAIN_GLASS, EMISSIVE if lit else BASE)  # fmt: skip
    add_prism(bm, layer, end, CURB + height * 0.92, CURB + height, 1.7, 0, 10, (0.80, 0.10, 0.08))


# ------------------------------------------------------------------------------- ground


class Relief:
    """The plan's height grid (`site.relief`), interpolated bilinearly, in metres."""

    def __init__(self, plan) -> None:
        relief = plan["site"]["relief"]
        self.step = relief["step"]
        self.ox, self.oy = relief["origin"]
        self.heights = relief["heights"]

    def lines(self, low: int, high: int, origin: int, extra) -> list[int]:
        """Grid lines (mm) from low to high, plus `extra` coordinates inside that range."""
        first = origin + -(-(low - origin) // self.step) * self.step
        found = set(range(first, high + 1, self.step)) | {low, high}
        return sorted(found | {v for v in extra if low <= v <= high})

    def at(self, x_mm: float, y_mm: float) -> float:
        fx, fy = (x_mm - self.ox) / self.step, (y_mm - self.oy) / self.step
        i = min(max(int(math.floor(fx)), 0), len(self.heights[0]) - 2)
        j = min(max(int(math.floor(fy)), 0), len(self.heights) - 2)
        tx, ty = min(max(fx - i, 0.0), 1.0), min(max(fy - j, 0.0), 1.0)
        h = self.heights
        low = h[j][i] * (1 - tx) + h[j][i + 1] * tx
        high = h[j + 1][i] * (1 - tx) + h[j + 1][i + 1] * tx
        return (low * (1 - ty) + high * ty) * MM


class Ground:
    """The city's elevation (`site.elevation`) in metres, 0 in a flat city. Everything is
    built on flat ground, then raised by it: streets and meadows are draped over it,
    buildings stand level on their lots' terraces."""

    def __init__(self, plan, over: bool = False) -> None:
        """`over`: with the rock over the streets that run through a massif, for the walls
        that end at it; everything else on those streets stands on their roadway."""
        self.grid = plan["site"]["elevation"]
        self.lots = []
        self.sea = []
        if not self.grid:
            return
        self.step = self.grid["step"] * MM
        self.ox, self.oy = (v * MM for v in self.grid["origin"])
        self.heights = self.grid["heights"]
        if self.grid["cliff"]:
            # Out to beyond the slab, whose cut runs through the sea.
            site, far = rect_m(plan["site"]["rect"]), 10.0
            for r in plan["site"]["water"]:
                w = rect_m(r)
                self.sea.append([v + (far if k > 1 else -far) if abs(v - site[k]) < 1e-3 else v
                                 for k, v in enumerate(w)])  # fmt: skip
        massif = plan["massif"]
        for z0, z1, polygon in massif["ledges"] + massif["over"] * over if massif else ():
            self.lots.append((bbox_m(polygon), poly_m(polygon), ledge_top(massif, z0, z1)))
        for entry in plan["blocks"]:
            for lot in entry["lots"]:
                if lot["use"] == "rock":
                    continue
                for base, polygon in lot.get("terraces", ()):
                    self.lots.append((bbox_m(polygon), poly_m(polygon), base * MM))
                if lot["use"] == "hillside":
                    continue
                self.lots.append((bbox_m(lot["polygon"]), poly_m(lot["polygon"]),
                                  lot["base"] * MM))  # fmt: skip

    def cut(self, x: float, y: float) -> float:
        """The height of the slab's cut: `at`, but 0 in the sea under a cliff."""
        e = 1e-3  # the shoreline itself is land
        if any(r[0] + e < x < r[2] - e and r[1] + e < y < r[3] - e for r in self.sea):
            return 0.0
        return self.at(x, y)

    def at(self, x: float, y: float) -> float:
        """The ground's height; a cliff's edge carries on level over the sea."""
        if not self.grid:
            return 0.0
        fx, fy = (x - self.ox) / self.step, (y - self.oy) / self.step
        h = self.heights
        i = min(max(int(math.floor(fx + 1e-6)), 0), len(h[0]) - 2)
        j = min(max(int(math.floor(fy + 1e-6)), 0), len(h) - 2)
        fx, fy = min(max(fx - i, 0.0), 1.0), min(max(fy - j, 0.0), 1.0)
        a, c = h[j][i], h[j + 1][i + 1]
        if fx >= fy:
            return (a * (1 - fx) + h[j][i + 1] * (fx - fy) + c * fy) * MM
        return (a * (1 - fy) + h[j + 1][i] * (fy - fx) + c * fx) * MM

    def under(self, x: float, y: float) -> float:
        """The ground something small stands on: its lot's terrace, or the slope."""
        for box, polygon, base in self.lots:
            if box[0] <= x <= box[2] and box[1] <= y <= box[3] and inside(polygon, x, y):
                return base(x, y) if callable(base) else base
        return self.at(x, y)

    def raise_new(self, bm, start: int, base: float) -> None:
        """Raise the vertices added since `start` to a terrace; the solids' feet stay."""
        if not base:
            return
        bm.verts.ensure_lookup_table()
        for v in bm.verts[start:]:
            if v.co.z > GROUND_BOTTOM + FOOT:
                v.co.z += base

    def drape(self, obj, split: float | None = 0.0, skip_gloss: bool = False) -> None:
        """Raise a mesh by the ground under each vertex. Faces longer than `split` metres are
        first cut along the grid's triangles, so they follow it (None: no cuts)."""
        if not self.grid or not obj.data.vertices:
            return
        bm = bmesh.new()
        bm.from_mesh(obj.data)
        if split is not None:
            self._cut(bm, split)
        still = {v for f in bm.faces if f.material_index == GLOSS for v in f.verts
                 } if skip_gloss else ()  # fmt: skip
        for v in bm.verts:
            if v.co.z > GROUND_BOTTOM + FOOT and v not in still:
                v.co.z += self.at(v.co.x, v.co.y)
        bm.to_mesh(obj.data)
        bm.free()

    def _cut(self, bm, split: float) -> None:
        def long(face) -> bool:
            xs, ys = [v.co.x for v in face.verts], [v.co.y for v in face.verts]
            return max(max(xs) - min(xs), max(ys) - min(ys)) > split

        faces = [f for f in bm.faces if long(f)]
        geometry = faces + list({e: None for f in faces for e in f.edges}) + list(
            {v: None for f in faces for v in f.verts})  # fmt: skip
        if not faces:
            return
        points = [v.co for f in faces for v in f.verts]
        lines = ((Vector((1.0, 0.0, 0.0)), self.ox), (Vector((0.0, 1.0, 0.0)), self.oy),
                 (Vector((1.0, -1.0, 0.0)), self.ox - self.oy))  # fmt: skip
        for normal, origin in lines:
            along = [p.dot(normal) for p in points]
            k = math.ceil((min(along) - origin) / self.step + 1e-6)
            while origin + k * self.step < max(along) - 1e-6:
                where = normal * ((origin + k * self.step) / normal.length_squared)
                cut = bmesh.ops.bisect_plane(bm, geom=geometry, dist=1e-5, plane_co=where,
                                             plane_no=normal)  # fmt: skip
                geometry = cut["geom"]
                k += 1


FOOT = 5e-4
"""Vertices this close to GROUND_BOTTOM are the feet of the ground's solids: they stay put,
so a raised street or terrace becomes a wall down to them."""


def soil_bottom(h: float) -> float:
    """Where the brown soil under the meadow meets the slab's strata, under a hill of h m."""
    return GROUND_BOTTOM + 0.6 * h


def meadow_piece(bm, layer, rect, xs, ys, relief: Relief, ground: Ground, grass,
                 rocky: bool, bare: bool) -> None:  # fmt: skip
    """A countryside rectangle as a faceted height field on the shared grid lines, with
    soil walls down to the strata. Neighbouring pieces share every edge vertex."""
    x0, y0, x1, y1 = rect
    px = [x for x in xs if x0 <= x <= x1]
    py = [y for y in ys if y0 <= y <= y1]
    top = [[bm.verts.new((x * MM, y * MM, 0.1 + relief.at(x, y))) for x in px] for y in py]
    for j in range(len(py) - 1):
        for i in range(len(px) - 1):
            a, b, c, d = top[j][i], top[j][i + 1], top[j + 1][i + 1], top[j + 1][i]
            for tri in ((a, b, c), (a, c, d)):
                face = bm.faces.new(tri)
                colour = slope_colour(tri, ground, grass, mix32(j, i), bare) if rocky else grass
                for loop in face.loops:
                    loop[layer] = (*colour, 1.0)
    rim = ([top[0][i] for i in range(len(px))] + [top[j][-1] for j in range(1, len(py))]
           + [top[-1][i] for i in range(len(px) - 2, -1, -1)]
           + [top[j][0] for j in range(len(py) - 2, 0, -1)])  # fmt: skip
    for k, a in enumerate(rim):
        b = rim[(k + 1) % len(rim)]
        ha, hb = a.co.z - 0.1, b.co.z - 0.1
        lift = 2 * FOOT if ground.grid else 0.0  # the soil rises with the meadow
        za, zb = soil_bottom(ha) + lift, soil_bottom(hb) + lift
        add_face(bm, layer, ((*b.co.xy, b.co.z), (*a.co.xy, a.co.z), (*a.co.xy, za),
                             (*b.co.xy, zb)), BANK)  # fmt: skip


def slope_colour(tri, ground: Ground, grass, shade: int, bare: bool):
    """Bare rock on cliffs, moss on steep slopes, and terraced bands of two greens on the
    gentler slopes of the mountains. `shade` varies the rock from cell to cell."""
    zs = [v.co.z + ground.at(v.co.x, v.co.y) for v in tri]
    run = max(math.dist(p.co.xy, q.co.xy) for p in tri for q in tri)
    slope = (max(zs) - min(zs)) / max(run, 0.01)
    if slope > (0.62 if bare else 0.85):
        k = shade % 5 / 4  # irregular greys: two alternating ones look like a chessboard
        return tuple(a + (b - a) * k for a, b in zip(ROCK_DARK, ROCK, strict=True))
    if slope > (0.42 if bare else 0.5):
        return tuple((m * 2 + r) / 3 for m, r in zip(ROCK_MOSS, ROCK_DARK, strict=True))
    if min(v.co.z for v in tri) > 1.0 and int(sum(zs) / 3 / 1.4) % 2:
        return tuple(c * 0.84 for c in grass)
    return grass


def strata(bm, layer, plan, relief: Relief, ground: Ground, xs, ys) -> None:
    """The slab's cut around the site: layers of earth that follow the hills above them,
    flatter the deeper they lie, down to a flat bottom."""
    x0, y0, x1, y1 = plan["site"]["rect"]
    depth = slab_depth(plan)
    rim = ([(x, y0) for x in xs] + [(x1, y) for y in ys[1:]] + [(x, y1) for x in xs[-2::-1]]
           + [(x0, y) for y in ys[-2:0:-1]])  # fmt: skip

    def bands(point, middle):
        """The layers at `point`; at a shoreline, on the side `middle` lies on."""
        h = relief.at(*point)
        e = ground.cut(point[0] * MM * 0.999 + middle[0] * MM * 0.001,
                      point[1] * MM * 0.999 + middle[1] * MM * 0.001)  # fmt: skip
        return (
            soil_bottom(h) + e,
            GROUND_BOTTOM - depth * STRATA[0][0] + 0.35 * h + 0.6 * e,
            GROUND_BOTTOM - depth * (STRATA[0][0] + STRATA[1][0]) + 0.12 * h + 0.25 * e,
            GROUND_BOTTOM - depth,
        )

    for k, a in enumerate(rim):
        b = rim[(k + 1) % len(rim)]
        middle = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
        za, zb = bands(a, middle), bands(b, middle)
        pa, pb = (a[0] * MM, a[1] * MM), (b[0] * MM, b[1] * MM)
        for n, (_, colour) in enumerate(STRATA):
            add_face(bm, layer, ((*pb, zb[n]), (*pa, za[n]), (*pa, za[n + 1]), (*pb, zb[n + 1])),
                     colour)  # fmt: skip


def build_ground(plan, materials, collection) -> list:
    """Slab strata, countryside, water, promenade, streets and intersections; returns the
    objects the river must carve."""
    season = plan["traits"]["season"]
    grass = GRASS_BY_SEASON[season]
    relief, ground = Relief(plan), Ground(plan)
    bare = plan["traits"]["slopes"] == "rocky"
    rocky = ROCKY_SLOPES or bare
    x0, y0, x1, y1 = plan["site"]["rect"]
    fill = plan["site"]["fill"]
    # The slab's cut steps down at a cliff's shoreline.
    edges = fill + (plan["site"]["promenade"] if plan["traits"]["cliffs"] else [])
    xs = relief.lines(x0, x1, relief.ox, [v for r in edges for v in (r[0], r[2])])
    ys = relief.lines(y0, y1, relief.oy, [v for r in edges for v in (r[1], r[3])])
    bm, layer = new_bmesh()
    strata(bm, layer, plan, relief, ground, xs, ys)
    new_object("site_strata", bm, materials, collection)
    bm, layer = new_bmesh()
    for piece in fill:
        meadow_piece(bm, layer, piece, xs, ys, relief, ground, grass, rocky, bare)
    for piece in plan["site"]["water"]:
        add_box(bm, layer, rect_m(piece), GROUND_BOTTOM, WATER_LEVEL, WATER, WATER, GLOSS)
    for piece in plan["site"]["promenade"]:
        # On a cliff the whole promenade rises, down to its feet.
        foot = GROUND_BOTTOM + (2 * FOOT if plan["traits"]["cliffs"] else 0.0)
        add_box(bm, layer, rect_m(piece), foot, CURB, STONE, PLAZA)
    for piece in plan["site"]["apron"]:
        add_slab(bm, layer, poly_m(piece), GROUND_BOTTOM, 0.1, BANK, grass)
    land = new_object("site", bm, materials, collection)

    bm, layer = new_bmesh()
    for entry in plan["streets"]:
        street(bm, layer, entry, plan["grid"]["profiles"], grass)
    for entry in plan["intersections"]:
        crossing(bm, layer, entry, plan["grid"], plan["water"], season)
    streets = new_object("streets", bm, materials, collection)
    return [land, streets]


def build_blocks(plan, materials, collection) -> list:
    """Blocks as a ground object (carved by a river) and a buildings object each."""
    palette = plan["traits"]["palette"]
    season = plan["traits"]["season"]
    grass = GRASS_BY_SEASON[season]
    lit = plan["lighting"]["lamps_on"]
    by_block = {lm["block"]: lm for lm in plan["landmarks"] if lm["block"] is not None}
    grounds = []
    slope = Ground(plan, over=True)
    terrace = {"flat": CURB_SIDE, "smooth": TERRACE_WALL, "rocky": ROCK}[plan["traits"]["slopes"]]
    for entry in plan["blocks"]:
        ground, ground_layer = new_bmesh()
        bm, layer = new_bmesh()
        if entry["kind"] == "park":
            park(ground, ground_layer, entry, season)
            if entry["park"].get("houses"):
                park_houses(bm, layer, entry, palette, plan["lighting"])
        elif entry["kind"] == "favela" and entry.get("shacks"):
            for part in entry["polygons"]:
                add_slab(ground, ground_layer, poly_m(part), GROUND_BOTTOM, CURB, CURB_SIDE, DIRT)
            shacks(bm, layer, entry["shacks"], CURB, entry["index"])
        elif entry["kind"] == "mountain":
            mountain_block(ground, ground_layer, bm, layer, entry, season, lit)
        elif entry["kind"] == "landmark":
            lm = by_block[entry["index"]]
            landmark_ground(ground, ground_layer, lm, season, entry["polygons"])
            landmark(bm, layer, lm, palette, season, lit)
        else:
            if not slope.grid:
                for part in entry["polygons"]:
                    add_slab(ground, ground_layer, poly_m(part), GROUND_BOTTOM, CURB, CURB_SIDE,
                             LOT_PAVING)  # fmt: skip
            for lot in entry["lots"]:
                if lot["use"] in ("hillside", "rock"):
                    continue  # by build_hillsides and build_massifs
                feet = (len(ground.verts), len(bm.verts))
                if slope.grid:
                    # On a hill every lot is a terrace of its own, between retaining walls.
                    add_slab(ground, ground_layer, poly_m(lot["polygon"]), GROUND_BOTTOM, CURB,
                             terrace, LOT_PAVING)  # fmt: skip
                if lot["use"] == "plaza" and "pools" in lot:
                    water_plaza(ground, ground_layer, bm, layer, lot)
                elif lot["use"] == "plaza":
                    plaza(ground, ground_layer, bm, layer, lot, palette)
                elif lot["use"] in ("garden", "flank", "crag", "sight", "stack", "station"):
                    add_slab(ground, ground_layer, poly_m(lot["polygon"], 0.3), CURB, GRASS,
                             CURB_SIDE, grass)  # fmt: skip
                elif lot["use"] in ("field", "pen", "orchard", "hives"):
                    farm_lot(ground, ground_layer, bm, layer, lot, season, grass)
                elif lot["use"] == "parking":
                    outline = poly_m(lot["polygon"], 0.3)
                    add_slab(ground, ground_layer, outline, CURB, CURB + 0.03, ASPHALT, ASPHALT)
                    add_band(ground, ground_layer, inset_polygon(outline, 0.3), CURB + 0.03,
                             CURB + 0.04, 0.12, LINE_WHITE, LINE_WHITE)  # fmt: skip
                elif lot["use"] == "favela":
                    add_slab(ground, ground_layer, poly_m(lot["polygon"], 0.3), CURB,
                             CURB + 0.03, DIRT, DIRT)  # fmt: skip
                    shacks(bm, layer, lot["shacks"], CURB + 0.03, entry["index"])
                else:
                    b = lot["building"]
                    frame = Frame(b["frame"])
                    framed(bm, frame, add_building, bm, layer, local_lot(lot, frame), b,
                           palette, CURB, plan["lighting"], grass)  # fmt: skip
                slope.raise_new(ground, feet[0], lot["base"] * MM)
                summit = entry["kind"] == "massif" and lot["use"] != "flank" and (
                    lot["base"] == plan["massif"]["base"] + plan["massif"]["height"])  # fmt: skip
                if slope.grid and not summit:
                    retaining_walls(ground, ground_layer, lot, slope, plan["traits"]["slopes"])
                slope.raise_new(bm, feet[1], lot["base"] * MM)
        name = f"block_{entry['index']}_{entry['kind']}"
        if entry["kind"] == "landmark":
            slope.raise_new(bm, 0, by_block[entry["index"]]["base"] * MM)
        grounds.append(new_object(f"{name}_ground", ground, materials, collection))
        building = new_object(name, bm, materials, collection)
        if not entry["lots"]:
            # Parks and blocks drawn in one piece follow the ground, level where they need it.
            slope.drape(grounds[-1])
            if entry["kind"] != "landmark":
                slope.drape(building, None)
    for lm in plan["landmarks"]:
        if lm["block"] is not None:
            continue
        bm, layer = new_bmesh()
        if lm["kind"] == "lighthouse":
            lighthouse(bm, layer, lm, lit)
        else:
            landmark(bm, layer, lm, palette, season, lit)
        slope.raise_new(bm, 0, lm["base"] * MM)
        new_object(f"{lm['id']}_{lm['kind']}", bm, materials, collection)
    return grounds


def build_water(plan, materials, collection, carved) -> None:
    """Carve the river's channel, then add its water and reeds, and every bridge deck."""
    river = plan["water"]["river"]
    if river:
        cutter = river_cutter(river, plan["traits"]["season"], materials, collection)
        carve(carved, cutter)
        bpy.data.objects.remove(cutter)
        bm, layer = new_bmesh()
        river_water(bm, layer, river, plan["traits"]["season"], rect_m(plan["site"]["rect"]))
        new_object("river", bm, materials, collection)
    bm, layer = new_bmesh()
    bridges(bm, layer, plan)
    new_object("bridges", bm, materials, collection)


# --------------------------------------------------------------------------------- props


def finish_mesh(name: str, bm, materials):
    mesh = bpy.data.meshes.new(name)
    bm.to_mesh(mesh)
    bm.free()
    for material in materials:
        mesh.materials.append(material)
    mesh.color_attributes.active_color_name = COLOUR_LAYER
    return mesh


def new_object(name: str, bm, materials, collection):
    obj = bpy.data.objects.new(name, finish_mesh(name, bm, materials))
    collection.objects.link(obj)
    return obj


def plant_mesh(name: str, variant, season: str, materials):
    bm, layer = new_bmesh()
    trunk = variant["trunk"] * MM
    crown = variant["crown_height"] * MM
    radius = variant["crown_radius"] * MM
    kind = variant["kind"]
    foliage = FOLIAGE_BY_SEASON[season][kind]
    if MEDITERRANEAN and kind != "bush":
        mediterranean_tree(bm, layer, kind, trunk, crown, radius)
        return finish_mesh(name, bm, materials)
    if PALMS and kind in ("poplar", "blossom"):
        palm(bm, layer, trunk + crown, radius)
        return finish_mesh(name, bm, materials)
    if GROVES and kind == "poplar":
        bamboo(bm, layer, trunk + crown, radius)
        return finish_mesh(name, bm, materials)
    if GROVES and kind == "conifer" and season != "winter":
        pine(bm, layer, (0.0, 0.0), 0.0, trunk + crown, radius * 1.2)
        return finish_mesh(name, bm, materials)
    if CONIFERS and kind in ("poplar", "blossom"):
        kind = "conifer" if kind == "poplar" else "round"
        foliage = FOLIAGE_BY_SEASON[season][kind]
    if kind == "bush":
        add_blob(bm, layer, (0, 0), 0.0, crown, radius, 6, foliage)
        return finish_mesh(name, bm, materials)
    add_box(bm, layer, (-0.2, -0.2, 0.2, 0.2), 0.0, trunk + crown * 0.3, TRUNK, TRUNK)
    if kind == "conifer":
        add_prism(bm, layer, (0, 0), trunk, trunk + crown * 0.6, radius, 0, TREE_SEGMENTS, foliage)
        add_prism(bm, layer, (0, 0), trunk + crown * 0.35, trunk + crown, radius * 0.7, 0,
                  TREE_SEGMENTS, foliage)  # fmt: skip
    else:
        add_blob(bm, layer, (0, 0), trunk, trunk + crown, radius, TREE_SEGMENTS, foliage)
    return finish_mesh(name, bm, materials)


PINE = (0.20, 0.36, 0.14)
OLIVE = (0.50, 0.56, 0.40)


def mediterranean_tree(bm, layer, kind: str, trunk: float, crown: float, radius: float) -> None:
    """A stone pine's flat crown on a tall trunk, a cypress's narrow spire or an olive's
    low grey crown, in place of the usual trees."""
    if kind == "round":
        stem = trunk + crown * 0.7
        add_prism(bm, layer, (0, 0), 0.0, stem, 0.22, 0.16, 6, TRUNK)
        add_prism(bm, layer, (0, 0), stem - 0.4, stem + 0.6, radius * 1.1, radius * 1.4, 9, PINE,
                  cap=False)  # fmt: skip
        add_prism(bm, layer, (0, 0), stem + 0.6, stem + 1.4, radius * 1.4, radius * 0.6, 9, PINE)
    elif kind == "blossom":
        add_prism(bm, layer, (0, 0), 0.0, trunk * 0.7, 0.25, 0.18, 6, TRUNK)
        add_blob(bm, layer, (0.2, 0.0), trunk * 0.6, trunk * 0.6 + crown * 0.8, radius * 1.1, 7,
                 OLIVE)  # fmt: skip
    else:
        add_prism(bm, layer, (0, 0), 0.0, 0.8, 0.18, 0.18, 6, TRUNK)
        add_prism(bm, layer, (0, 0), 0.6, trunk + crown * 1.5, radius * 0.5, 0.0, 7, CYPRESS)


PALM_FROND = (0.24, 0.56, 0.18)
PALM_TRUNK = (0.52, 0.40, 0.26)


def palm(bm, layer, height: float, radius: float) -> None:
    """A palm: a slim, slightly leaning trunk of rings and a crown of drooping fronds."""
    lean = height * 0.12
    segments = 6
    for k in range(segments):
        t0, t1 = k / segments, (k + 1) / segments
        a = (lean * t0 * t0, 0.0, height * t0)
        b = (lean * t1 * t1, 0.0, height * t1)
        add_prism(bm, layer, (a[0], a[1]), a[2], b[2], 0.22 - 0.06 * t0, 0.22 - 0.06 * t1, 6,
                  PALM_TRUNK if k % 2 else (0.46, 0.34, 0.22), cap=False)  # fmt: skip
    top = (lean, 0.0, height)
    reach = max(2.4, radius * 1.4)
    for k in range(8):
        ang = 2 * math.pi * k / 8
        mid = (top[0] + math.cos(ang) * reach * 0.55, math.sin(ang) * reach * 0.55, height + 0.5)
        tip = (top[0] + math.cos(ang) * reach, math.sin(ang) * reach, height - 0.9)
        side = (-math.sin(ang) * 0.45, math.cos(ang) * 0.45)
        for p0, p1 in ((top, mid), (mid, tip)):
            sx, sy = side
            quad = (
                (p0[0] - sx, p0[1] - sy, p0[2]),
                (p1[0] - sx, p1[1] - sy, p1[2]),
                (p1[0] + sx, p1[1] + sy, p1[2]),
                (p0[0] + sx, p0[1] + sy, p0[2]),
            )
            add_face(bm, layer, quad, PALM_FROND)
            add_face(bm, layer, quad[::-1], PALM_FROND)


def lamp_mesh(name: str, lit: bool, materials):
    """Post at the origin with its arm and head along +x."""
    bm, layer = new_bmesh()
    add_box(bm, layer, (-0.08, -0.08, 0.08, 0.08), 0.0, 4.6, LAMP_POST, LAMP_POST)
    add_box(bm, layer, (0.0, -0.04, 1.1, 0.04), 4.5, 4.6, LAMP_POST, LAMP_POST)
    head = LAMP_LIGHT if lit else (0.85, 0.85, 0.80)
    add_box(bm, layer, (0.75, -0.18, 1.25, 0.18), 4.3, 4.5, head, head, EMISSIVE if lit else BASE)
    return finish_mesh(name, bm, materials)


def street_lights(plan, collection) -> None:
    """A real spot light under every lamp head, sharing one light datablock. Lights are not
    exported to the glb; they only light the render."""
    watts = LAMP_WATTS.get(plan["traits"]["time_of_day"], 0)
    if not plan["lighting"]["lamps_on"] or not watts:
        return
    light = bpy.data.lights.new("street_light", "SPOT")
    light.color, light.energy = LAMP_LIGHT, watts
    light.spot_size, light.spot_blend = math.radians(LAMP_CONE), 0.8
    light.shadow_soft_size = 0.4
    light.use_shadow = False
    for k, (x, y, heading) in enumerate(plan["lamps"]):
        h = math.radians(heading)
        obj = bpy.data.objects.new(f"street_light_{k:04d}", light)
        obj.location = (x * MM + LAMP_REACH * math.cos(h), y * MM + LAMP_REACH * math.sin(h),
                        CURB + LAMP_HEAD)  # fmt: skip
        collection.objects.link(obj)


def bench_mesh(name: str, materials):
    bm, layer = new_bmesh()
    add_box(bm, layer, (-0.8, -0.22, 0.8, 0.22), 0.42, 0.5, WOOD, WOOD)
    add_box(bm, layer, (-0.8, -0.26, 0.8, -0.2), 0.5, 0.9, WOOD, WOOD)
    for x in (-0.65, 0.65):
        add_box(bm, layer, (x - 0.05, -0.22, x + 0.05, 0.22), 0.0, 0.42, LAMP_POST, LAMP_POST)
    return finish_mesh(name, bm, materials)


def vehicle_mesh(name: str, kind: str, length, width, height, paint, lit: bool, materials):
    """Body along +x centred on the origin, on four wheels, with headlights."""
    bm, layer = new_bmesh()
    hl, hw = length / 2, width / 2
    clearance = 0.35
    wheel = 0.33
    for x in (-hl + 0.8, hl - 0.9):
        for y in (-hw, hw - 0.25):
            add_box(bm, layer, (x - wheel, y, x + wheel, y + 0.25), 0.0, 2 * wheel, TYRE, TYRE)
    if kind == "bus":
        add_box(bm, layer, (-hl, -hw, hl, hw), clearance, height, paint, (0.92, 0.92, 0.92))
        add_box(bm, layer, (-hl - 0.03, -hw - 0.03, hl + 0.03, hw + 0.03), height * 0.55,
                height * 0.86, GLASS, paint)  # fmt: skip
    elif kind == "van":
        add_box(bm, layer, (-hl, -hw, hl * 0.4, hw), clearance, height, paint, paint)
        add_box(bm, layer, (hl * 0.4, -hw, hl, hw), clearance, height * 0.62, paint, paint)
        add_box(bm, layer, (hl * 0.4, -hw * 0.95, hl * 0.85, hw * 0.95), height * 0.62,
                height * 0.92, GLASS, paint)  # fmt: skip
    else:
        add_box(bm, layer, (-hl, -hw, hl, hw), clearance, height * 0.6, paint, paint)
        add_box(bm, layer, (-hl * 0.5, -hw * 0.9, hl * 0.3, hw * 0.9), height * 0.6, height,
                GLASS, paint)  # fmt: skip
        if kind == "taxi":
            add_box(bm, layer, (-0.3, -0.25, 0.3, 0.25), height, height + 0.22, (0.98, 0.98, 0.9),
                    (0.98, 0.98, 0.9))  # fmt: skip
    light = HEADLIGHT if lit else (0.9, 0.9, 0.85)
    for y in (-hw + 0.2, hw - 0.5):
        add_box(bm, layer, (hl, y, hl + 0.05, y + 0.3), clearance + 0.3, clearance + 0.5, light,
                light, EMISSIVE if lit else BASE)  # fmt: skip
    return finish_mesh(name, bm, materials)


def place(name: str, mesh, collection, x_mm: int, y_mm: int, z: float = 0.0, heading: int = 0,
          scale: float = 1.0) -> None:  # fmt: skip
    obj = bpy.data.objects.new(name, mesh)
    obj.location = (x_mm * MM, y_mm * MM, z)
    obj.rotation_euler = (0.0, 0.0, math.radians(heading))
    obj.scale = (scale, scale, scale)
    collection.objects.link(obj)


# -------------------------------------------------------------------------- medieval

FIELDSTONE = ((0.58, 0.57, 0.54), (0.52, 0.51, 0.49), (0.64, 0.62, 0.58))
TIMBER = (0.24, 0.15, 0.09)
THATCH = (0.78, 0.64, 0.32)
SHINGLE = (0.46, 0.30, 0.22)
SPIRE_BLUE = (0.20, 0.28, 0.62)
BANNERS = ((0.80, 0.12, 0.10), (0.95, 0.75, 0.10), (0.18, 0.32, 0.70), (0.20, 0.55, 0.25))


def stone_of(seed: int, k: int):
    return FIELDSTONE[mix32(seed, k) % len(FIELDSTONE)]


def timber_frame(bm, layer, wall: Wall, z0: float, z1: float, floor_h: float, seed: int) -> None:
    """Dark beams on a plastered wall: posts at the corners and every 1.6 m, a beam at
    every floor, and diagonal braces in some panels."""
    panels = max(1, round(wall.length / 1.6))
    for i in range(panels + 1):
        t = i / panels
        h = 0.09 / wall.length
        wall.quad(bm, layer, t - h, t + h, z0, z1, 0.04, TIMBER)
    z = z0
    while z <= z1 + 0.01:
        wall.quad(bm, layer, 0, 1, z - 0.09, z + 0.09, 0.05, TIMBER)
        z += floor_h
    for i in range(panels):
        if mix32(seed, i) % 3:
            continue
        a, b = i / panels, (i + 1) / panels
        f0 = z0 + floor_h * (mix32(seed, i + 50) % max(1, round((z1 - z0) / floor_h)))
        p0, p1 = wall.point(a, f0 + 0.1, 0.05), wall.point(b, f0 + floor_h - 0.1, 0.05)
        add_beam(bm, layer, p0, p1, 0.14, TIMBER)


def small_windows(bm, layer, b, wall: Wall, z0: float, floors: int, floor_h: float, windows,
                  frame) -> None:  # fmt: skip
    count = max(1, int(wall.length / 2.6))
    for f in range(floors):
        z = z0 + f * floor_h
        for i in range(count):
            t = (i + 0.5) / count
            h = 0.38 / wall.length
            lit = windows.next_is_lit()
            m = 0.08 / wall.length
            wall.quad(bm, layer, t - h - m, t + h + m, z + floor_h * 0.35 - 0.08,
                      z + floor_h * 0.75 + 0.08, 0.06, frame)  # fmt: skip
            glass = LIT_WINDOW if lit else GLASS
            wall.quad(bm, layer, t - h, t + h, z + floor_h * 0.35, z + floor_h * 0.75, 0.08,
                      glass, EMISSIVE if lit else BASE)  # fmt: skip


def front_door(bm, layer, b, rect, base: float, arched: bool) -> None:
    for wall in walls(rect):
        if wall.name in b["fronts"]:
            wall.quad(bm, layer, 0.42, 0.58, base, base + 2.2, 0.06, DOOR)
            if arched:
                arch(bm, layer, wall, 0.42, 0.58, base + 2.2, DOOR)
            return


def steep_roof(bm, layer, rect, z: float, b, colours) -> float:
    """A steep gable roof of tiles, shingles or thatch; returns the ridge height."""
    span = min(rect[2] - rect[0], rect[3] - rect[1])
    rise = span * 0.75
    covering = THATCH if b.get("thatch") else colours["roof"]
    add_gable(bm, layer, rect, z, rise, covering, colours["wall"], 0.7 if b.get("thatch") else 0.4)
    return z + rise


def chimney(bm, layer, rect, z: float, ridge: float, seed: int) -> None:
    x0, y0, x1, y1 = rect
    along_x = x1 - x0 >= y1 - y0
    share = 0.2 + 0.6 * (mix32(seed, 9) % 100) / 100
    cx = x0 + (x1 - x0) * share if along_x else (x0 + x1) / 2 + (x1 - x0) * 0.15
    cy = (y0 + y1) / 2 + (y1 - y0) * 0.15 if along_x else y0 + (y1 - y0) * share
    add_box(bm, layer, (cx - 0.45, cy - 0.45, cx + 0.45, cy + 0.45), z, ridge + 1.0,
            FIELDSTONE[0], FIELDSTONE[1])  # fmt: skip


HOUSE_WIDTH = (4.5, 6.5)
"""Small, poor houses, scattered a little apart along the lot."""
HOUSE_GAP = (0.8, 2.0)
HOUSE_DEPTH = (5.5, 8.0)
ROW_DEPTH = 11.0


def medieval_building(bm, layer, b, rect, base, colours, windows) -> None:
    """A medieval building of the kind its plan names (docs/plan-format.md, "Styles"); a
    house lot becomes rows of small houses of different sizes, heights and colours, set
    a little apart and a little back from one another, each under its own steep roof."""
    if b["medieval"] == "cathedral":
        gothic_cathedral(bm, layer, rect, base, b["floor_height"] * MM, colours["roof"],
                         windows.next_is_lit())  # fmt: skip
        return
    if b["medieval"] in ("church", "tower"):
        one_medieval(bm, layer, b, rect, base, colours, windows)
        return
    x0, y0, x1, y1 = rect
    along_x = x1 - x0 >= y1 - y0
    length = (x1 - x0) if along_x else (y1 - y0)
    depth = (y1 - y0) if along_x else (x1 - x0)
    rows = max(1, int(depth / ROW_DEPTH))
    seed = b["lit_seed"]

    def share(n):
        return (mix32(seed, n) % 1000) / 1000

    k = 0
    for row in range(rows):
        band0, band1 = depth * row / rows, depth * (row + 1) / rows
        u = share(k + 7) * 1.5
        while u < length - HOUSE_WIDTH[0]:
            width = min(length - u, HOUSE_WIDTH[0] + (HOUSE_WIDTH[1] - HOUSE_WIDTH[0]) * share(k))
            lo, hi = HOUSE_DEPTH
            deep = min(band1 - band0 - 0.4, lo + (hi - lo) * share(k + 1000))
            # Rows face their own side of the lot: the first one the front, the last the back.
            back = band1 - band0 - deep - 0.2
            setback = 0.2 + max(0.0, back) * share(k + 2000) * 0.5
            d0 = band0 + setback if row < rows - 1 or rows == 1 else band1 - deep - setback
            d1 = d0 + deep
            part = ((x0 + u, y0 + d0, x0 + u + width, y0 + d1) if along_x
                    else (x0 + d0, y0 + u, x0 + d1, y0 + u + width))  # fmt: skip
            floors = max(1, min(2, b["floors"] + mix32(seed, k + 100) % 3 - 1))
            shade = 0.82 + 0.16 * share(k + 200)
            tint = {**colours, "wall": tuple(c * shade for c in colours["wall"])}
            house = {**b, "floors": floors, "lit_seed": seed + k,
                     "thatch": b.get("thatch") or mix32(seed, k + 300) % 3 == 0}  # fmt: skip
            one_medieval(bm, layer, house, part, base, tint, windows)
            u += width + HOUSE_GAP[0] + (HOUSE_GAP[1] - HOUSE_GAP[0]) * share(k + 400)
            k += 1


def one_medieval(bm, layer, b, rect, base, colours, windows) -> None:
    kind = b["medieval"]
    seed = b["lit_seed"]
    floor_h = b["floor_height"] * MM
    floors = b["floors"]
    if kind in ("church", "tower"):
        {"church": parish_church, "tower": civic_tower}[kind](bm, layer, b, rect, base, colours,
                                                              windows)  # fmt: skip
        return
    stone = stone_of(seed, 1)
    if kind in ("stone", "smithy") or (kind == "thatch" and floors == 1):
        wall = stone if kind != "thatch" else colours["wall"]
        top = base + floors * floor_h
        add_box(bm, layer, rect, base, top, wall, wall)
        for w in walls(rect):
            small_windows(bm, layer, b, w, base, floors, floor_h, windows, TIMBER)
        front_door(bm, layer, b, rect, base, True)
        ridge = steep_roof(bm, layer, rect, top, b, colours)
        if kind == "smithy":
            chimney(bm, layer, rect, top, ridge, seed)
            x0, y0, x1, y1 = rect
            add_box(bm, layer, (x0 - 2.0, y0, x0, y0 + (y1 - y0) * 0.6), base, base + 0.9,
                    STEEL, STEEL)  # fmt: skip
        elif kind == "stone":
            chimney(bm, layer, rect, top, ridge, seed)
        return
    # Half-timbered: a stone ground floor, plastered upper floors jettied out over it.
    top0 = base + floor_h
    add_box(bm, layer, rect, base, top0, stone, stone)
    front_door(bm, layer, b, rect, base, True)
    for w in walls(rect):
        small_windows(bm, layer, b, w, base, 1, floor_h, windows, TIMBER)
    x0, y0, x1, y1 = rect
    jetty = 0.5
    upper = (x0 - jetty, y0 - jetty, x1 + jetty, y1 + jetty)
    top = top0 + (floors - 1) * floor_h
    if floors > 1:
        add_box(bm, layer, upper, top0, top, colours["wall"], colours["wall"])
        add_ring(bm, layer, upper, top0 - 0.25, top0, 0.05, TIMBER, TIMBER)
        for w in walls(upper):
            timber_frame(bm, layer, w, top0, top, floor_h, seed + len(w.name))
            small_windows(bm, layer, b, w, top0, floors - 1, floor_h, windows, TIMBER)
    else:
        upper, top = rect, top0
    ridge = steep_roof(bm, layer, upper, top, b, colours)
    chimney(bm, layer, upper, top, ridge, seed)
    if kind == "shop" or kind == "tavern":
        for w in walls(rect):
            if w.name not in b["fronts"]:
                continue
            if kind == "shop":
                for k in range(6):
                    t0, t1 = 0.15 + 0.7 * k / 6, 0.15 + 0.7 * (k + 1) / 6
                    stripe = colours["accent"] if k % 2 == 0 else (0.95, 0.92, 0.84)
                    corners = (
                        w.point(t0, base + 2.6, 0.0),
                        w.point(t1, base + 2.6, 0.0),
                        w.point(t1, base + 2.1, 1.6),
                        w.point(t0, base + 2.1, 1.6),
                    )
                    add_face(bm, layer, corners, stripe)
                for t in (0.2, 0.8):
                    x, y, _ = w.point(t, 0, 0.7)
                    add_prism(bm, layer, (x, y), base, base + 0.9, 0.32, 0.36, 8, WOOD)
            else:
                x, y, _ = w.point(0.5, 0, 0.0)
                bx, by, _ = w.point(0.5, 0, 1.4)
                add_beam(bm, layer, (x, y, top0 + 0.6), (bx, by, top0 + 0.6), 0.1, TIMBER)
                sign = w.slab(0.5 - 0.35 / w.length, 0.5 + 0.35 / w.length, 0.9, 1.0)
                add_box(bm, layer, sign, top0 - 0.5, top0 + 0.5, colours["accent"],
                        colours["accent"])  # fmt: skip
            break


def parish_church(bm, layer, b, rect, base, colours, windows) -> None:
    """A stone church with a steep roof, a square bell tower with a spire at one end, and
    a churchyard of headstones in what is left of the lot."""
    x0, y0, x1, y1 = rect
    along_x = x1 - x0 >= y1 - y0
    h = b["floor_height"] * MM
    if along_x:
        nave = (x0 + 3.5, y0 + (y1 - y0) * 0.2, x1, y1 - (y1 - y0) * 0.2)
        tower = (x0, (y0 + y1) / 2 - 2.5, x0 + 5.0, (y0 + y1) / 2 + 2.5)
        yard = (x0 + 6.0, y0 + 0.6, x1 - 1.0, nave[1] - 0.5)
    else:
        nave = (x0 + (x1 - x0) * 0.2, y0 + 3.5, x1 - (x1 - x0) * 0.2, y1)
        tower = ((x0 + x1) / 2 - 2.5, y0, (x0 + x1) / 2 + 2.5, y0 + 5.0)
        yard = (x0 + 0.6, y0 + 6.0, nave[0] - 0.5, y1 - 1.0)
    wall = FIELDSTONE[2]
    add_box(bm, layer, nave, base, base + h * 0.6, wall, wall)
    add_gable(bm, layer, nave, base + h * 0.6, min(nave[2] - nave[0], nave[3] - nave[1]) * 0.7,
              colours["roof"], wall, 0.3)  # fmt: skip
    for w in walls(nave):
        count = max(1, int(w.length / 4.0))
        for i in range(count):
            t = (i + 0.5) / count
            hw = 0.4 / w.length
            w.quad(bm, layer, t - hw, t + hw, base + 2.0, base + h * 0.45, 0.05, STAINED[i % 4],
                   EMISSIVE if windows.next_is_lit() else BASE)  # fmt: skip
            arch(bm, layer, w, t - hw, t + hw, base + h * 0.45, STAINED[i % 4])
    add_box(bm, layer, tower, base, base + h * 1.3, wall, wall)
    tc = ((tower[0] + tower[2]) / 2, (tower[1] + tower[3]) / 2)
    add_prism(bm, layer, tc, base + h * 1.3, base + h * 2.2, 3.4, 0.0, 4, colours["roof"],
              rotation=math.pi / 4)  # fmt: skip
    for w in walls(tower):
        w.quad(bm, layer, 0.35, 0.65, base + h * 1.05, base + h * 1.25, 0.05, ARCH_SHADOW)
    if yard[2] - yard[0] > 2.0 and yard[3] - yard[1] > 2.0:
        add_box(bm, layer, yard, base, base + 0.04, GRASS_BY_SEASON["summer"],
                GRASS_BY_SEASON["summer"])  # fmt: skip
        gx = yard[0] + 0.8
        k = 0
        while gx < yard[2] - 0.5:
            gy = yard[1] + 0.8
            while gy < yard[3] - 0.5:
                if mix32(b["lit_seed"], k) % 3:
                    add_box(bm, layer, (gx - 0.25, gy - 0.08, gx + 0.25, gy + 0.08), base,
                            base + 0.8, FIELDSTONE[1], FIELDSTONE[1])  # fmt: skip
                gy += 1.6
                k += 1
            gx += 1.4


def civic_tower(bm, layer, b, rect, base, colours, windows) -> None:
    """A tall square stone tower with slit windows and merlons, like San Gimignano's."""
    x0, y0, x1, y1 = rect
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    s = min(3.5, (x1 - x0) / 2 - 0.5, (y1 - y0) / 2 - 0.5)
    tower = (cx - s, cy - s, cx + s, cy + s)
    h = b["floor_height"] * MM
    stone = stone_of(b["lit_seed"], 2)
    add_box(bm, layer, tower, base, base + h, stone, stone)
    for w in walls(tower):
        z = base + 4.0
        while z < base + h - 3.0:
            w.quad(bm, layer, 0.45, 0.55, z, z + 1.4, 0.05, ARCH_SHADOW)
            z += 4.5
    battlements(bm, layer, tower, base + h, stone)
    front_door(bm, layer, b, tower, base, True)


def battlements(bm, layer, rect, z: float, colour) -> None:
    """A parapet with merlons round a flat top."""
    x0, y0, x1, y1 = rect
    add_ring(bm, layer, rect, z, z + 0.6, 0.35, colour, colour)
    for w in walls((x0 - 0.35, y0 - 0.35, x1 + 0.35, y1 + 0.35)):
        count = max(2, int(w.length / 1.4))
        for i in range(count):
            if i % 2:
                continue
            t0, t1 = i / count, (i + 1) / count
            add_box(bm, layer, w.slab(t0, t1, -0.35, 0.0), z + 0.6, z + 1.4, colour, colour)


def round_tower(bm, layer, centre, z0: float, z1: float, r: float, stone, roof, banner) -> None:
    """A round tower under a conical roof with a pennant on top."""
    add_prism(bm, layer, centre, z0, z1, r, r, 12, stone)
    add_prism(bm, layer, centre, z1, z1 + 0.5, r + 0.4, r + 0.4, 12, stone)
    add_prism(bm, layer, centre, z1 + 0.5, z1 + r * 2.6, r + 0.5, 0.0, 12, roof)
    top = z1 + r * 2.6
    add_prism(bm, layer, centre, top - 0.3, top + 2.4, 0.06, 0.06, 4, STEEL)
    x, y = centre
    add_face(bm, layer, ((x, y, top + 2.3), (x + 1.6, y, top + 2.0), (x, y, top + 1.7)), banner)
    add_face(bm, layer, ((x, y, top + 1.7), (x + 1.6, y, top + 2.0), (x, y, top + 2.3)), banner)


def lm_castle(bm, layer, c, h, p, lit):
    """A castle: a square curtain wall with round corner towers and a gatehouse round a
    keep with four turrets, all under conical blue roofs with pennants."""
    cx, cy = c
    half, wall_h = 21.0, h * 0.45
    stone = FIELDSTONE[0]
    for x0, y0, x1, y1 in ((cx - half, cy - half, cx + half, cy - half + 2.0),
                           (cx - half, cy + half - 2.0, cx + half, cy + half),
                           (cx - half, cy - half, cx - half + 2.0, cy + half),
                           (cx + half - 2.0, cy - half, cx + half, cy + half)):  # fmt: skip
        add_box(bm, layer, (x0, y0, x1, y1), GRASS, GRASS + wall_h, stone, stone)
        battlements(bm, layer, (x0, y0, x1, y1), GRASS + wall_h, stone)
    add_box(bm, layer, (cx - half + 2.0, cy - half + 2.0, cx + half - 2.0, cy + half - 2.0), GRASS,
            GRASS + 0.05, (0.62, 0.55, 0.42), (0.62, 0.55, 0.42))  # fmt: skip
    for k, (dx, dy) in enumerate(((-1, -1), (1, -1), (1, 1), (-1, 1))):
        round_tower(bm, layer, (cx + dx * half, cy + dy * half), GRASS, GRASS + wall_h + 3.0, 3.4,
                    stone, SPIRE_BLUE, BANNERS[k % 4])  # fmt: skip
    gate = (cx - 3.5, cy - half - 1.5, cx + 3.5, cy - half + 3.5)
    add_box(bm, layer, gate, GRASS, GRASS + wall_h + 2.5, stone, stone)
    battlements(bm, layer, gate, GRASS + wall_h + 2.5, stone)
    wall = Wall("gate", None, (gate[0], gate[1]), (gate[2], gate[1]))
    wall.quad(bm, layer, 0.3, 0.7, GRASS, GRASS + 3.6, 0.05, DOOR)
    arch(bm, layer, wall, 0.3, 0.7, GRASS + 3.6, DOOR)
    keep = (cx - 8.0, cy - 6.0, cx + 8.0, cy + 8.0)
    add_box(bm, layer, keep, GRASS, GRASS + h * 0.8, stone, stone)
    battlements(bm, layer, keep, GRASS + h * 0.8, stone)
    for w in walls(keep):
        for t in (0.3, 0.7):
            w.quad(bm, layer, t - 0.04, t + 0.04, GRASS + h * 0.5, GRASS + h * 0.62, 0.05,
                   LIT_WINDOW if lit else ARCH_SHADOW, EMISSIVE if lit else BASE)  # fmt: skip
    for k, (x, y) in enumerate(((keep[0], keep[1]), (keep[2], keep[1]), (keep[2], keep[3]),
                                (keep[0], keep[3]))):  # fmt: skip
        round_tower(bm, layer, (x, y), GRASS, GRASS + h * 0.9, 2.2, stone, SPIRE_BLUE,
                    BANNERS[(k + 1) % 4])  # fmt: skip
    round_tower(bm, layer, (cx, cy + 1.0), GRASS + h * 0.8, GRASS + h, 3.0, stone, SPIRE_BLUE,
                BANNERS[0])  # fmt: skip


def gothic_cathedral(bm, layer, rect, base: float, h: float, roof, lit: bool) -> None:
    """A Gothic cathedral fitted to a rectangle: a tall nave between lower aisles with
    buttresses, an apse, two west towers with spires, a rose window and a spire over the
    crossing. Laid out along the rectangle's longer side, west end at its low end."""
    x0, y0, x1, y1 = rect
    along_x = x1 - x0 >= y1 - y0
    length, width = ((x1 - x0), (y1 - y0)) if along_x else ((y1 - y0), (x1 - x0))
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    s = min(1.0, length / 46.0, width / 22.0)

    def at(u, v):
        return (cx + u * s, cy + v * s) if along_x else (cx - v * s, cy + u * s)

    def box(u0, v0, u1, v1, z0, z1, side, top):
        (ax, ay), (bx, by) = at(u0, v0), at(u1, v1)
        add_box(bm, layer, (min(ax, bx), min(ay, by), max(ax, bx), max(ay, by)), z0, z1, side,
                top)  # fmt: skip

    stone = FIELDSTONE[2]
    for v0, v1 in ((-11.0, -6.0), (6.0, 11.0)):
        box(-12.0, v0, 16.0, v1, base, base + h * 0.35, stone, roof)
    box(-18.0, -6.0, 16.0, 6.0, base, base + h * 0.6, stone, stone)
    (ax, ay), (bx, by) = at(-18.0, -6.0), at(16.0, 6.0)
    nave = (min(ax, bx), min(ay, by), max(ax, bx), max(ay, by))
    add_gable(bm, layer, nave, base + h * 0.6, 8.0 * s, roof, stone, 0.3)
    add_prism(bm, layer, at(16.0, 0.0), base, base + h * 0.55, 6.0 * s, 6.0 * s, 12, stone)
    add_prism(bm, layer, at(16.0, 0.0), base + h * 0.55, base + h * 0.75, 6.2 * s, 0.0, 12, roof)
    for u in range(-10, 16, 5):
        for v in (-11.0, 11.0):
            box(u - 0.5, v - 0.8, u + 0.5, v + 0.8, base, base + h * 0.45, stone, stone)
    for v in (-7.0, 7.0):
        box(-24.0, v - 3.5, -17.0, v + 3.5, base, base + h * 1.1, stone, stone)
        add_prism(bm, layer, at(-20.5, v), base + h * 1.1, base + h * 1.7, 4.6 * s, 0.0, 8, roof,
                  rotation=math.pi / 8)  # fmt: skip
    box(-24.0, -3.5, -18.0, 3.5, base, base + h * 0.7, stone, stone)
    a, b = at(-24.0, 3.5), at(-24.0, -3.5)
    front = Wall("west", None, a, b)
    angles = [2 * math.pi * k / 12 for k in range(12)]
    z = base + h * 0.5
    rose = [(*front.point(0.5 + 0.28 * math.cos(t), 0, 0.06)[:2], z + 2.0 * s * math.sin(t))
            for t in angles]  # fmt: skip
    add_face(bm, layer, rose, STAINED[1], EMISSIVE if lit else BASE)
    front.quad(bm, layer, 0.35, 0.65, base, base + 5.0 * s, 0.05, DOOR)
    arch(bm, layer, front, 0.35, 0.65, base + 5.0 * s, DOOR)
    add_prism(bm, layer, at(4.0, 0.0), base + h * 0.6 + 6.0 * s, base + h * 1.5, 1.8 * s, 0.0, 8,
              roof)  # fmt: skip


def lm_cathedral_gothic(bm, layer, c, h, p, lit):
    cx, cy = c
    gothic_cathedral(bm, layer, (cx - 24.0, cy - 11.0, cx + 22.0, cy + 11.0), GRASS, h, p["roof"],
                     lit)  # fmt: skip


def lm_market_square(bm, layer, c, h, p, lit):
    """A market square: cobbles, a stone well under a little roof, the pillory and the
    headsman's block on a wooden scaffold, and stalls round the edge."""
    cx, cy = c
    add_box(bm, layer, (cx - 22.0, cy - 16.0, cx + 22.0, cy + 16.0), GRASS - 0.2, GRASS + 0.05,
            PAVING, PAVING)  # fmt: skip
    # The well.
    add_prism(bm, layer, (cx, cy), GRASS, GRASS + 1.0, 1.6, 1.6, 12, FIELDSTONE[0])
    add_prism(bm, layer, (cx, cy), GRASS + 0.95, GRASS + 1.0, 1.3, 1.3, 12, WATER)
    for dx in (-1.3, 1.3):
        add_box(bm, layer, (cx + dx - 0.1, cy - 0.1, cx + dx + 0.1, cy + 0.1), GRASS + 1.0,
                GRASS + 3.2, TIMBER, TIMBER)  # fmt: skip
    add_gable(bm, layer, (cx - 1.8, cy - 1.2, cx + 1.8, cy + 1.2), GRASS + 3.2, 1.0, p["roof"],
              TIMBER, 0.2)  # fmt: skip
    # The scaffold with the pillory and the block.
    sx, sy = cx + 12.0, cy - 8.0
    add_box(bm, layer, (sx - 3.0, sy - 2.5, sx + 3.0, sy + 2.5), GRASS, GRASS + 1.2, WOOD, WOOD)
    add_box(bm, layer, (sx - 1.6, sy - 0.15, sx - 1.4, sy + 0.15), GRASS + 1.2, GRASS + 2.9,
            TIMBER, TIMBER)  # fmt: skip
    add_box(bm, layer, (sx - 2.3, sy - 0.12, sx - 0.7, sy + 0.12), GRASS + 2.3, GRASS + 2.7,
            TIMBER, TIMBER)  # fmt: skip
    add_box(bm, layer, (sx + 1.0, sy - 0.5, sx + 2.0, sy + 0.5), GRASS + 1.2, GRASS + 1.8,
            WOOD, WOOD)  # fmt: skip
    for k in range(4):
        add_box(bm, layer, (sx - 3.0 - 0.6 * (k + 1), sy - 0.8, sx - 3.0 - 0.6 * k, sy + 0.8),
                GRASS, GRASS + 1.2 * (3 - k) / 4, WOOD, WOOD)  # fmt: skip
    # Stalls along the far side.
    for k in range(4):
        x = cx - 15.0 + k * 7.5
        y = cy + 12.0
        for px, py in (
            (x - 1.4, y - 1.0),
            (x + 1.4, y - 1.0),
            (x - 1.4, y + 1.0),
            (x + 1.4, y + 1.0),
        ):
            add_box(bm, layer, (px - 0.06, py - 0.06, px + 0.06, py + 0.06), GRASS, GRASS + 2.3,
                    WOOD, WOOD)  # fmt: skip
        add_box(bm, layer, (x - 1.4, y - 1.0, x + 1.4, y + 1.0), GRASS + 0.8, GRASS + 0.95, WOOD,
                WOOD)  # fmt: skip
        cloth = BANNERS[k % 4]
        add_box(bm, layer, (x - 1.6, y - 1.2, x + 1.6, y + 1.2), GRASS + 2.3, GRASS + 2.4, cloth,
                cloth)  # fmt: skip


def lm_town_hall(bm, layer, c, h, p, lit):
    """A town hall: an arcaded loggia under a battlemented hall and a tall clock tower."""
    cx, cy = c
    stone = FIELDSTONE[2]
    hall = (cx - 13.0, cy - 7.0, cx + 13.0, cy + 7.0)
    add_box(bm, layer, (hall[0], hall[1] + 3.5, hall[2], hall[3]), GRASS, GRASS + 5.0, stone,
            stone)  # fmt: skip
    for k in range(7):
        x = hall[0] + 1.0 + (hall[2] - hall[0] - 2.0) * k / 6
        add_box(bm, layer, (x - 0.5, hall[1], x + 0.5, hall[1] + 1.0), GRASS, GRASS + 5.0, stone,
                stone)  # fmt: skip
    add_box(bm, layer, hall, GRASS + 5.0, GRASS + 11.0, stone, stone)
    battlements(bm, layer, hall, GRASS + 11.0, stone)
    front = Wall("hall", None, (hall[0], hall[1]), (hall[2], hall[1]))
    for k in range(5):
        t = (k + 0.5) / 5
        front.quad(bm, layer, t - 0.03, t + 0.03, GRASS + 7.0, GRASS + 9.5, 0.05,
                   LIT_WINDOW if lit else GLASS, EMISSIVE if lit else BASE)  # fmt: skip
        arch(bm, layer, front, t - 0.03, t + 0.03, GRASS + 9.5, TIMBER)
    tower = (hall[2] - 6.0, hall[3] - 6.0, hall[2], hall[3])
    add_box(bm, layer, tower, GRASS, GRASS + h, stone, stone)
    battlements(bm, layer, tower, GRASS + h, stone)
    for w in walls(tower):
        angles = [2 * math.pi * k / 12 for k in range(12)]
        z = GRASS + h - 4.0
        ring = [(*w.point(0.5 + 0.22 * math.cos(a), 0, 0.07)[:2], z + 1.3 * math.sin(a))
                for a in angles]  # fmt: skip
        add_face(bm, layer, ring, (0.95, 0.93, 0.86), EMISSIVE if lit else BASE)


def lm_gallows(bm, layer, c, h, p, lit):
    """The gallows on a low mound outside the town: two posts, a beam, a noose, a ladder."""
    cx, cy = c
    add_prism(bm, layer, c, GRASS - 0.2, GRASS + 0.8, 4.5, 3.2, 10, (0.42, 0.34, 0.22))
    z = GRASS + 0.8
    add_box(bm, layer, (cx - 2.2, cy - 1.6, cx + 2.2, cy + 1.6), z, z + 0.8, WOOD, WOOD)
    z += 0.8
    for dx in (-1.6, 1.6):
        add_box(bm, layer, (cx + dx - 0.14, cy - 0.14, cx + dx + 0.14, cy + 0.14), z, z + h,
                TIMBER, TIMBER)  # fmt: skip
    add_box(bm, layer, (cx - 1.9, cy - 0.14, cx + 1.9, cy + 0.14), z + h - 0.3, z + h, TIMBER,
            TIMBER)  # fmt: skip
    add_beam(bm, layer, (cx, cy, z + h - 0.3), (cx, cy, z + h - 1.6), 0.04, (0.62, 0.52, 0.34))
    add_prism(bm, layer, (cx, cy), z + h - 2.0, z + h - 1.6, 0.25, 0.25, 8, (0.62, 0.52, 0.34),
              cap=False)  # fmt: skip
    add_beam(bm, layer, (cx + 0.6, cy - 1.4, z), (cx + 0.2, cy - 0.3, z + h - 0.6), 0.1, WOOD)


def lm_farmstead(bm, layer, c, h, p, lit):
    """A farm: a thatched house, a barn, a haystack and a fenced paddock."""
    cx, cy = c
    house = (cx - 7.0, cy - 2.0, cx - 1.0, cy + 3.0)
    add_box(bm, layer, house, GRASS, GRASS + 3.0, p["wall"], p["wall"])
    add_gable(bm, layer, house, GRASS + 3.0, 4.0, THATCH, p["wall"], 0.7)
    barn = (cx + 1.0, cy - 3.0, cx + 8.0, cy + 3.0)
    add_box(bm, layer, barn, GRASS, GRASS + 4.0, WOOD, WOOD)
    add_gable(bm, layer, barn, GRASS + 4.0, 3.5, SHINGLE, WOOD, 0.4)
    add_prism(bm, layer, (cx - 3.0, cy - 7.0), GRASS, GRASS + 2.2, 1.6, 0.4, 8, THATCH)
    paddock = (cx - 10.0, cy - 10.0, cx + 10.0, cy + 10.0)
    fence(bm, layer, paddock)


def fence(bm, layer, rect) -> None:
    """A rail fence round a rectangle."""
    for w in walls(rect):
        count = max(1, int(w.length / 2.5))
        for i in range(count + 1):
            x, y, _ = w.point(i / count, 0, 0)
            add_box(bm, layer, (x - 0.07, y - 0.07, x + 0.07, y + 0.07), GRASS, GRASS + 1.1, WOOD,
                    WOOD)  # fmt: skip
        for z in (0.5, 0.95):
            add_box(bm, layer, w.slab(0, 1, -0.04, 0.04), GRASS + z, GRASS + z + 0.08, WOOD, WOOD)


def lantern_mesh(name: str, lit: bool, materials):
    """A lantern hung from a wooden post's arm, glowing when the lamps are on."""
    bm, layer = new_bmesh()
    add_box(bm, layer, (-0.1, -0.1, 0.1, 0.1), 0.0, 3.6, TIMBER, TIMBER)
    add_box(bm, layer, (0.0, -0.05, 1.0, 0.05), 3.45, 3.55, TIMBER, TIMBER)
    glow = (1.0, 0.70, 0.35) if lit else (0.55, 0.50, 0.40)
    add_box(bm, layer, (0.75, -0.15, 1.05, 0.15), 2.9, 3.35, glow, STEEL, EMISSIVE if lit else BASE)
    return finish_mesh(name, bm, materials)


def town_field(bm, layer, lot, season: str) -> None:
    """A field inside the town: soil in stripes of one crop along the lot's longer side."""
    outline = poly_m(lot["polygon"], 0.4)
    add_slab(bm, layer, outline, CURB, CURB + 0.05, SOIL, SOIL)
    xs, ys = [p[0] for p in outline], [p[1] for p in outline]
    x0, y0, x1, y1 = min(xs), min(ys), max(xs), max(ys)
    along_x = x1 - x0 >= y1 - y0
    crop = CROPS_BY_SEASON[season][lot["crop"] % 4]
    v = (y0 if along_x else x0) + 0.8
    while v + 0.9 <= (y1 if along_x else x1) - 0.6:
        row = (x0 + 0.8, v, x1 - 0.8, v + 0.9) if along_x else (v, y0 + 0.8, v + 0.9, y1 - 0.8)
        corners = [(row[0], row[1]), (row[2], row[1]), (row[2], row[3]), (row[0], row[3])]
        if all(inside(outline, *p) for p in corners):
            add_box(bm, layer, row, CURB + 0.05, CURB + 0.35, crop, crop)
        v += 1.6


def build_moat(plan, materials, collection) -> None:
    """The moat outside the walls: dark water between low stone edges."""
    if not plan.get("moat"):
        return
    bm, layer = new_bmesh()
    for rect in plan["moat"]:
        x0, y0, x1, y1 = rect_m(rect)
        add_box(bm, layer, (x0, y0, x1, y1), GRASS - 0.5, GRASS + 0.02, STONE, WATER, GLOSS)
    new_object("moat", bm, materials, collection)


# ----------------------------------------------------------------------------- asian

TILES = {"black": (0.13, 0.14, 0.17), "teal": (0.06, 0.52, 0.50),
         "orange": (0.92, 0.42, 0.10), "slate": (0.20, 0.34, 0.60),
         "jade": (0.24, 0.62, 0.26), "red": (0.78, 0.12, 0.08)}  # fmt: skip
LACQUER = (0.82, 0.10, 0.05)
PLASTER = (0.97, 0.96, 0.92)
DARK_WOOD = (0.30, 0.18, 0.10)
PAPER = (0.96, 0.90, 0.74)
GOLD = (0.86, 0.66, 0.20)
LANTERN_RED = (0.92, 0.22, 0.10)
GRAVEL = (0.86, 0.85, 0.80)
RAKE = (0.76, 0.75, 0.70)
ROCK = (0.58, 0.57, 0.52)
ROCK_DARK = (0.44, 0.43, 0.40)
ROCK_MOSS = (0.40, 0.56, 0.22)
STONE_DARK = (0.52, 0.50, 0.46)
MAPLE = (0.82, 0.22, 0.10)
BAMBOO = (0.46, 0.66, 0.22)
PADDY_WATER = (0.36, 0.52, 0.46)
RICE_BY_SEASON = {"spring": (0.46, 0.74, 0.24), "summer": (0.30, 0.62, 0.16),
                  "autumn": (0.88, 0.72, 0.30), "winter": (0.56, 0.46, 0.30)}  # fmt: skip
TEA = (0.18, 0.42, 0.14)
AWNING_MAT = (0.62, 0.48, 0.28)


def curved_roof(bm, layer, rect, z: float, rise: float, colour, overhang: float = 0.8,
                flare: float = 0.6) -> float:  # fmt: skip
    """A hipped roof of tiles whose eaves sweep up at the corners and sag between them,
    with a dark ridge; a pyramid on a square. Returns the ridge height."""
    x0, y0 = rect[0] - overhang, rect[1] - overhang
    x1, y1 = rect[2] + overhang, rect[3] + overhang
    xm, ym = (x0 + x1) / 2, (y0 + y1) / 2
    top = z + rise
    sw, se, ne, nw = ((x0, y0, z + flare), (x1, y0, z + flare), (x1, y1, z + flare),
                      (x0, y1, z + flare))  # fmt: skip
    s, e, n, w = (xm, y0, z), (x1, ym, z), (xm, y1, z), (x0, ym, z)
    if x1 - x0 >= y1 - y0:
        h = (y1 - y0) / 2
        r0, r1 = (min(xm, x0 + h), ym, top), (max(xm, x1 - h), ym, top)
        faces = ((sw, s, r0), (s, se, r1), (s, r1, r0), (se, e, r1), (e, ne, r1), (ne, n, r1),
                 (n, nw, r0), (n, r0, r1), (nw, w, r0), (w, sw, r0))  # fmt: skip
    else:
        h = (x1 - x0) / 2
        r0, r1 = (xm, min(ym, y0 + h), top), (xm, max(ym, y1 - h), top)
        faces = ((sw, s, r0), (s, se, r0), (se, e, r0), (e, ne, r1), (e, r1, r0), (ne, n, r1),
                 (n, nw, r1), (nw, w, r1), (w, sw, r0), (w, r0, r1))  # fmt: skip
    for face in faces:
        if len({f for f in face}) == 3:
            add_face(bm, layer, face, colour)
    if math.dist(r0, r1) > 0.3:
        add_beam(bm, layer, (r0[0], r0[1], top + 0.08), (r1[0], r1[1], top + 0.08), 0.3,
                 (0.16, 0.16, 0.18))  # fmt: skip
    return top


def skirt(bm, layer, rect, z: float, out: float, colour, flare: float = 0.3) -> None:
    """A pent roof of tiles round a wall between floors, its corners turned up."""
    x0, y0, x1, y1 = rect
    drop = out * 0.5
    inner = ((x0, y0), (x1, y0), (x1, y1), (x0, y1))
    outer = ((x0 - out, y0 - out), (x1 + out, y0 - out), (x1 + out, y1 + out),
             (x0 - out, y1 + out))  # fmt: skip
    for k in range(4):
        j = (k + 1) % 4
        im = ((inner[k][0] + inner[j][0]) / 2, (inner[k][1] + inner[j][1]) / 2, z)
        om = ((outer[k][0] + outer[j][0]) / 2, (outer[k][1] + outer[j][1]) / 2, z - drop)
        ia, ib = (*inner[k], z), (*inner[j], z)
        oa, ob = (*outer[k], z - drop + flare), (*outer[j], z - drop + flare)
        add_face(bm, layer, (ia, im, om, oa), colour)
        add_face(bm, layer, (im, ib, ob, om), colour)


def paper_windows(bm, layer, wall: Wall, z0: float, floors: int, floor_h: float,
                  windows) -> None:  # fmt: skip
    """Wide paper screens in dark frames, glowing warm when lit."""
    count = max(1, int(wall.length / 3.0))
    for f in range(floors):
        z = z0 + f * floor_h
        for i in range(count):
            t = (i + 0.5) / count
            h = min(0.7, wall.length / count * 0.35) / wall.length
            m = 0.07 / wall.length
            lit = windows.next_is_lit()
            wall.quad(bm, layer, t - h - m, t + h + m, z + floor_h * 0.3 - 0.07,
                      z + floor_h * 0.78 + 0.07, 0.05, DARK_WOOD)  # fmt: skip
            wall.quad(bm, layer, t - h, t + h, z + floor_h * 0.3, z + floor_h * 0.78, 0.07,
                      LIT_WINDOW if lit else PAPER, EMISSIVE if lit else BASE)  # fmt: skip
            wall.quad(bm, layer, t - 0.03 / wall.length, t + 0.03 / wall.length,
                      z + floor_h * 0.3, z + floor_h * 0.78, 0.08, DARK_WOOD)  # fmt: skip


def hanging_lantern(bm, layer, x: float, y: float, z: float, lit: bool,
                    colour=LANTERN_RED) -> None:  # fmt: skip
    """A round paper lantern hanging with its top at z."""
    glow = (1.0, 0.42, 0.18) if lit else colour
    add_prism(bm, layer, (x, y), z - 0.55, z - 0.3, 0.18, 0.24, 6, glow, EMISSIVE if lit else BASE,
              cap=False)  # fmt: skip
    add_prism(bm, layer, (x, y), z - 0.3, z - 0.08, 0.24, 0.16, 6, glow,
              EMISSIVE if lit else BASE)  # fmt: skip


def torii(bm, layer, x: float, y: float, z: float, along_x: bool, width: float,
          height: float) -> None:  # fmt: skip
    """A red shrine gate: two posts, a tie beam and a black lintel curving up at its ends."""
    half = width / 2
    for s in (-1, 1):
        px, py = (x + s * half, y) if along_x else (x, y + s * half)
        add_prism(bm, layer, (px, py), z, z + height, 0.22, 0.18, 8, LACQUER)
    a = (x - half - 0.6, y) if along_x else (x, y - half - 0.6)
    b = (x + half + 0.6, y) if along_x else (x, y + half + 0.6)
    add_beam(bm, layer, (*a, z + height * 0.78), (*b, z + height * 0.78), 0.22, LACQUER)
    lift = height * 0.06
    m = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
    add_beam(bm, layer, (*a, z + height + lift), (*m, z + height), 0.32, (0.14, 0.12, 0.12))
    add_beam(bm, layer, (*m, z + height), (*b, z + height + lift), 0.32, (0.14, 0.12, 0.12))


def red_posts(bm, layer, rect, z0: float, z1: float, spacing: float = 3.0) -> None:
    """Lacquered columns round a rectangle."""
    for w in walls(rect):
        count = max(1, round(w.length / spacing))
        for i in range(count):
            x, y, _ = w.point(i / count, 0.0)
            add_prism(bm, layer, (x, y), z0, z1, 0.22, 0.22, 6, LACQUER)


def railing(bm, layer, rect, z: float, colour=LACQUER) -> None:
    """A low railing round a rectangle, on posts."""
    add_ring(bm, layer, rect, z + 0.85, z + 0.95, 0.06, colour, colour)
    for w in walls(rect):
        count = max(1, round(w.length / 1.5))
        for i in range(count):
            x, y, _ = w.point(i / count, 0.0, 0.03)
            add_box(bm, layer, (x - 0.05, y - 0.05, x + 0.05, y + 0.05), z, z + 0.9, colour,
                    colour)  # fmt: skip


def front_of(b) -> str:
    return b["fronts"][0] if b.get("fronts") else "s"


def side_strip(rect, side: str, depth: float):
    """The strip `depth` metres deep along one side of a rectangle."""
    x0, y0, x1, y1 = rect
    return {"s": (x0, y0, x1, y0 + depth), "n": (x0, y1 - depth, x1, y1),
            "w": (x0, y0, x0 + depth, y1), "e": (x1 - depth, y0, x1, y1)}[side]  # fmt: skip


OPPOSITE = {"s": "n", "n": "s", "e": "w", "w": "e"}
ASIAN_WIDTH = (4.5, 7.0)
ASIAN_GAP = (0.4, 1.4)
ASIAN_DEPTH = (6.0, 9.0)


def asian_building(bm, layer, b, rect, base, colours, windows) -> None:
    """An Asian building of the kind its plan names (docs/plan-format.md, "Styles")."""
    roof = TILES[b["tiles"]]
    kind = b["asian"]
    if kind in ("machiya", "hut"):
        asian_rows(bm, layer, b, rect, base, colours, windows, roof)
        return
    ASIAN_SHAPES[kind](bm, layer, b, rect, base, colours, windows, roof)


def park_houses(bm, layer, entry, palette, lighting) -> None:
    """The little wooden houses of a hamlet among a park's trees."""
    seed = entry["index"] * 7919
    for k, (x0, y0, x1, y1, floors, tiles) in enumerate(entry["park"]["houses"]):
        colours = {"wall": oklch(palette["walls"][mix32(seed, k) % len(palette["walls"])]),
                   "accent": oklch(palette["accents"][mix32(seed, k + 50) % 4]),
                   "lamps_on": lighting["lamps_on"]}  # fmt: skip
        windows = Windows(seed + k, lighting["lit_permille"]["walkup"])
        rect = rect_m((x0, y0, x1, y1))
        if floors == 1 and mix32(seed, k + 99) % 3 == 0:
            one_hut(bm, layer, rect, CURB, colours, windows, seed + k)
            continue
        b = {"floor_height": 3_200, "fronts": [("s", "e", "n", "w")[mix32(seed, k + 7) % 4]]}
        one_machiya(bm, layer, b, rect, CURB, colours, windows, TILES[tiles], floors)


def asian_rows(bm, layer, b, rect, base, colours, windows, roof) -> None:
    """Rows of small wooden houses of different widths and heights along the lot."""
    x0, y0, x1, y1 = rect
    along_x = x1 - x0 >= y1 - y0
    length = (x1 - x0) if along_x else (y1 - y0)
    depth = (y1 - y0) if along_x else (x1 - x0)
    dense = b.get("dense")
    rows = max(1, int(depth / (8.5 if dense else 10.0)))
    gap = (0.2, 0.6) if dense else ASIAN_GAP
    seed = b["lit_seed"]

    def share(n):
        return (mix32(seed, n) % 1000) / 1000

    k = 0
    for row in range(rows):
        band0, band1 = depth * row / rows, depth * (row + 1) / rows
        u = share(k + 7)
        while u < length - ASIAN_WIDTH[0]:
            width = min(length - u, ASIAN_WIDTH[0] + (ASIAN_WIDTH[1] - ASIAN_WIDTH[0]) * share(k))
            lo, hi = ASIAN_DEPTH
            deep = min(band1 - band0 - 0.4, lo + (hi - lo) * share(k + 1000))
            d0 = band0 + 0.2 if row < rows - 1 or rows == 1 else band1 - deep - 0.2
            part = ((x0 + u, y0 + d0, x0 + u + width, y0 + d0 + deep) if along_x
                    else (x0 + d0, y0 + u, x0 + d0 + deep, y0 + u + width))  # fmt: skip
            floors = max(1, min(3 if dense else 2, b["floors"] + mix32(seed, k + 100) % 3 - 1))
            tiles = roof if mix32(seed, k + 500) % 4 else TILES["black"]
            hut = b["asian"] == "hut" or mix32(seed, k + 300) % 6 == 0
            if hut:
                one_hut(bm, layer, part, base, colours, windows, seed + k)
            else:
                one_machiya(bm, layer, b, part, base, colours, windows, tiles, floors)
            u += width + gap[0] + (gap[1] - gap[0]) * share(k + 400)
            k += 1


def one_machiya(bm, layer, b, rect, base, colours, windows, roof, floors: int) -> None:
    """A wooden town house: a dark slatted ground floor, plaster or wood above, a pent roof
    between the floors and a curved roof on top."""
    floor_h = b["floor_height"] * MM
    top = base + floors * floor_h
    wall = colours["wall"]
    add_box(bm, layer, rect, base, top, wall, wall)
    add_ring(bm, layer, rect, base, base + floor_h, 0.04, DARK_WOOD, DARK_WOOD)
    front = front_of(b)
    for w in walls(rect):
        if w.name == front:
            count = max(2, int(w.length / 0.45))
            for i in range(count):
                t = (i + 0.5) / count
                w.quad(bm, layer, t - 0.035 / w.length, t + 0.035 / w.length, base + 0.2,
                       base + floor_h - 0.3, 0.08, (0.20, 0.12, 0.07))  # fmt: skip
            w.quad(bm, layer, 0.4, 0.6, base, base + 2.1, 0.09, DOOR)
            w.quad(bm, layer, 0.38, 0.62, base + 1.6, base + 2.3, 0.11, colours["accent"])
            if floors > 1:
                paper_windows(bm, layer, w, base + floor_h, floors - 1, floor_h, windows)
        else:
            paper_windows(bm, layer, w, base, floors, floor_h, windows)
    if floors > 1:
        skirt(bm, layer, rect, base + floor_h, 0.7, roof)
    span = min(rect[2] - rect[0], rect[3] - rect[1])
    curved_roof(bm, layer, rect, top, span * 0.32, roof, 0.7, 0.45)


def one_hut(bm, layer, rect, base, colours, windows, seed: int) -> None:
    """A poor wooden hut on short stilts under a steep thatched roof."""
    x0, y0, x1, y1 = rect
    lift = 0.7
    for x, y in ((x0 + 0.3, y0 + 0.3), (x1 - 0.3, y0 + 0.3), (x1 - 0.3, y1 - 0.3),
                 (x0 + 0.3, y1 - 0.3)):  # fmt: skip
        add_box(bm, layer, (x - 0.12, y - 0.12, x + 0.12, y + 0.12), base, base + lift, TIMBER,
                TIMBER)  # fmt: skip
    top = base + lift + 2.6
    add_box(bm, layer, rect, base + lift, top, WOOD, WOOD)
    for w in walls(rect):
        paper_windows(bm, layer, w, base + lift, 1, 2.6, windows)
    span = min(x1 - x0, y1 - y0)
    add_gable(bm, layer, rect, top, span * 0.7, THATCH, WOOD, 0.7)


def layered_house(bm, layer, b, rect, base, colours, windows, roof) -> None:
    """A teahouse or an inn: two or three floors, each a little smaller, with balconies,
    red posts, pent roofs and red lanterns under the eaves; an inn has a banner."""
    floor_h = b["floor_height"] * MM
    floors = b["floors"]
    wall = colours["wall"]
    lit = colours["lamps_on"]
    front = front_of(b)
    r = rect
    for f in range(floors):
        inset = 0.7 * f
        r = (rect[0] + inset, rect[1] + inset, rect[2] - inset, rect[3] - inset)
        z0 = base + f * floor_h
        add_box(bm, layer, r, z0, z0 + floor_h, wall, wall)
        for w in walls(r):
            paper_windows(bm, layer, w, z0, 1, floor_h, windows)
        if f == 0:
            red_posts(bm, layer, r, base, base + floor_h)
            for w in walls(r):
                if w.name == front:
                    w.quad(bm, layer, 0.42, 0.58, base, base + 2.2, 0.09, DOOR)
                    for t in (0.2, 0.4, 0.6, 0.8):
                        x, y, _ = w.point(t, 0.0, 0.5)
                        hanging_lantern(bm, layer, x, y, base + floor_h - 0.1, lit)
        else:
            add_ring(bm, layer, r, z0 - 0.12, z0 + 0.04, 0.9, DARK_WOOD, DARK_WOOD)
            railing(bm, layer, (r[0] - 0.85, r[1] - 0.85, r[2] + 0.85, r[3] + 0.85), z0)
        if f < floors - 1:
            skirt(bm, layer, r, z0 + floor_h, 1.1, roof)
    span = min(r[2] - r[0], r[3] - r[1])
    curved_roof(bm, layer, r, base + floors * floor_h, span * 0.36, roof, 1.0, 0.7)
    if b["asian"] == "inn":
        for w in walls(rect):
            if w.name == front:
                x, y, _ = w.point(0.05, 0.0, 1.2)
                add_prism(bm, layer, (x, y), base, base + floor_h * 1.6, 0.08, 0.08, 6, DARK_WOOD)
                add_box(bm, layer, w.slab(0.0, 0.0001, 1.15, 1.25), base + floor_h * 0.6,
                        base + floor_h * 1.5, colours["accent"], colours["accent"])  # fmt: skip
                hood = w.slab(0.02, 0.08, 1.0, 1.4)
                add_box(bm, layer, hood, base + floor_h * 1.5, base + floor_h * 1.6, DARK_WOOD,
                        DARK_WOOD)  # fmt: skip
                break


def courtyard_house(bm, layer, b, rect, base, colours, windows, roof) -> None:
    """A courtyard house: a white wall with a tiled cap round a gravel court, a main hall
    at the back, two wings and a roofed gate at the front."""
    front = front_of(b)
    back = OPPOSITE[front]
    x0, y0, x1, y1 = rect
    for w in walls(rect):
        add_box(bm, layer, w.slab(0, 1, -0.4, 0.0), base, base + 2.6, PLASTER, PLASTER)
        add_box(bm, layer, w.slab(0, 1, -0.55, 0.15), base + 2.6, base + 2.85, roof, roof)
    add_box(bm, layer, (x0 + 0.4, y0 + 0.4, x1 - 0.4, y1 - 0.4), base, base + 0.05, GRAVEL,
            GRAVEL)  # fmt: skip
    deep = min(x1 - x0, y1 - y0)
    floor_h = 3.4
    main = side_strip((x0 + 0.6, y0 + 0.6, x1 - 0.6, y1 - 0.6), back, deep * 0.38)
    halls = [main]
    wings = ("e", "w") if front in ("s", "n") else ("s", "n")
    inner = (x0 + 0.6, y0 + 0.6, x1 - 0.6, y1 - 0.6)
    for side in wings:
        wing = side_strip(inner, side, deep * 0.24)
        # A wing stops short of the main hall.
        cut = side_strip(wing, back, deep * 0.4)
        wx0, wy0, wx1, wy1 = wing
        cx0, cy0, cx1, cy1 = cut
        wing = {"s": (wx0, wy0, wx1, wy1), "n": (wx0, wy0, wx1, wy1)}.get(back, wing)
        if back == "n":
            wing = (wx0, wy0 + 1.5, wx1, cy0 - 0.6)
        elif back == "s":
            wing = (wx0, cy1 + 0.6, wx1, wy1 - 1.5)
        elif back == "e":
            wing = (wx0 + 1.5, wy0, cx0 - 0.6, wy1)
        else:
            wing = (cx1 + 0.6, wy0, wx1 - 1.5, wy1)
        if wing[2] - wing[0] > 2.5 and wing[3] - wing[1] > 2.5:
            halls.append(wing)
    for k, hall in enumerate(halls):
        add_box(bm, layer, hall, base, base + floor_h, colours["wall"], colours["wall"])
        red_posts(bm, layer, hall, base, base + floor_h, 2.6)
        for w in walls(hall):
            paper_windows(bm, layer, w, base, 1, floor_h, windows)
        span = min(hall[2] - hall[0], hall[3] - hall[1])
        curved_roof(bm, layer, hall, base + floor_h, span * (0.42 if k == 0 else 0.36), roof,
                    0.8, 0.5)  # fmt: skip
    gate = side_strip(rect, front, 0.4)
    gx0, gy0, gx1, gy1 = gate
    gc = ((gx0 + gx1) / 2, (gy0 + gy1) / 2)
    g = (gc[0] - 1.6, gc[1] - 1.0, gc[0] + 1.6, gc[1] + 1.0)
    add_box(bm, layer, g, base, base + 3.0, LACQUER, LACQUER)
    curved_roof(bm, layer, g, base + 3.0, 1.0, roof, 0.5, 0.35)
    cx, cy = (inner[0] + inner[2]) / 2, (inner[1] + inner[3]) / 2
    add_prism(bm, layer, (cx, cy), base, base + 1.2, 0.12, 0.1, 5, TRUNK)
    add_blob(bm, layer, (cx, cy), base + 1.0, base + 2.4, 1.0, 6, MAPLE)


def temple_hall(bm, layer, b, rect, base, colours, windows, roof) -> None:
    """A temple: a stone podium with steps, a hall of red columns, two curved roofs and a
    golden finial, and an incense burner before it."""
    h = b["floor_height"] * MM
    x0, y0, x1, y1 = rect
    add_box(bm, layer, (x0 + 0.3, y0 + 0.3, x1 - 0.3, y1 - 0.3), base, base + 1.0, STONE, STONE)
    front = front_of(b)
    steps = side_strip((x0 + 0.3, y0 + 0.3, x1 - 0.3, y1 - 0.3), front, 1.2)
    sx0, sy0, sx1, sy1 = steps
    if front in ("s", "n"):
        steps = ((sx0 + sx1) / 2 - 2.0, sy0, (sx0 + sx1) / 2 + 2.0, sy1)
    else:
        steps = (sx0, (sy0 + sy1) / 2 - 2.0, sx1, (sy0 + sy1) / 2 + 2.0)
    add_box(bm, layer, steps, base + 1.0, base + 1.05, STONE_DARK, STONE_DARK)
    top = base + 1.0
    hall = (x0 + 1.8, y0 + 1.8, x1 - 1.8, y1 - 1.8)
    body = (hall[0] + 1.2, hall[1] + 1.2, hall[2] - 1.2, hall[3] - 1.2)
    z1 = top + h * 0.42
    add_box(bm, layer, body, top, z1, colours["wall"], colours["wall"])
    for w in walls(body):
        paper_windows(bm, layer, w, top, 1, z1 - top, windows)
    red_posts(bm, layer, hall, top, z1, 2.8)
    span = min(hall[2] - hall[0], hall[3] - hall[1])
    curved_roof(bm, layer, hall, z1, span * 0.18, roof, 1.6, 0.9)
    upper = (body[0] + span * 0.18, body[1] + span * 0.18, body[2] - span * 0.18,
             body[3] - span * 0.18)  # fmt: skip
    z2 = z1 + h * 0.18
    add_box(bm, layer, upper, z1 + span * 0.1, z2 + span * 0.05, LACQUER, LACQUER)
    ridge = curved_roof(bm, layer, upper, z2 + span * 0.05, h * 0.3, roof, 1.4, 0.9)
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    add_prism(bm, layer, (cx, cy), ridge, ridge + 1.2, 0.3, 0.0, 6, GOLD)
    sx, sy = ((steps[0] + steps[2]) / 2, (steps[1] + steps[3]) / 2)
    out = {"s": (0, -2.4), "n": (0, 2.4), "e": (2.4, 0), "w": (-2.4, 0)}[front]
    add_prism(bm, layer, (sx + out[0], sy + out[1]), base, base + 1.1, 0.45, 0.6, 8,
              (0.40, 0.30, 0.18))  # fmt: skip


def tiered_pagoda(bm, layer, centre, base: float, side: float, height: float, roof, wall,
                  tiers: int, lit_windows=None) -> None:  # fmt: skip
    """Square tiers getting smaller, each under its own wide roof, and a spire of rings."""
    cx, cy = centre
    tier_h = height * 0.82 / tiers
    z = base
    for k in range(tiers):
        s = side / 2 * (1 - 0.1 * k)
        r = (cx - s, cy - s, cx + s, cy + s)
        add_box(bm, layer, r, z, z + tier_h * 0.75, wall, wall)
        red_posts(bm, layer, r, z, z + tier_h * 0.75, max(2.0, s))
        if lit_windows:
            for w in walls(r):
                paper_windows(bm, layer, w, z, 1, tier_h * 0.75, lit_windows)
        curved_roof(bm, layer, r, z + tier_h * 0.75, tier_h * 0.35, roof, s * 0.45, s * 0.12)
        z += tier_h
    add_prism(bm, layer, (cx, cy), z, base + height, 0.18, 0.06, 6, GOLD)
    for k in range(5):
        rz = z + (base + height - z) * (0.2 + 0.12 * k)
        add_prism(bm, layer, (cx, cy), rz, rz + 0.25, 0.6 - 0.07 * k, 0.6 - 0.07 * k, 8, GOLD)


def pagoda_building(bm, layer, b, rect, base, colours, windows, roof) -> None:
    x0, y0, x1, y1 = rect
    side = min(x1 - x0, y1 - y0) * 0.7
    h = b["floor_height"] * MM
    add_box(bm, layer, (x0 + 0.5, y0 + 0.5, x1 - 0.5, y1 - 0.5), base, base + 0.6, STONE, STONE)
    tiered_pagoda(bm, layer, ((x0 + x1) / 2, (y0 + y1) / 2), base + 0.6, side, h, roof,
                  colours["wall"], 3 if h < 20 else 5, windows)  # fmt: skip


def bell_tower(bm, layer, b, rect, base, colours, windows, roof) -> None:
    """A bell or drum tower: a stone base with an arched passage under a red pavilion."""
    h = b["floor_height"] * MM
    x0, y0, x1, y1 = rect
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    s = min(x1 - x0, y1 - y0) / 2 - 0.4
    r = (cx - s, cy - s, cx + s, cy + s)
    z1 = base + h * 0.45
    add_box(bm, layer, r, base, z1, STONE, STONE)
    for w in walls(r):
        w.quad(bm, layer, 0.38, 0.62, base, base + h * 0.28, 0.05, DOOR)
        arch(bm, layer, w, 0.38, 0.62, base + h * 0.28, DOOR)
    p = (cx - s * 0.7, cy - s * 0.7, cx + s * 0.7, cy + s * 0.7)
    railing(bm, layer, (cx - s + 0.2, cy - s + 0.2, cx + s - 0.2, cy + s - 0.2), z1)
    red_posts(bm, layer, p, z1, z1 + h * 0.3, s * 0.7)
    add_prism(bm, layer, (cx, cy), z1 + h * 0.08, z1 + h * 0.24, 0.5, 0.8, 10, GOLD)
    curved_roof(bm, layer, p, z1 + h * 0.3, h * 0.22, roof, 1.0, 0.6)


def watchtower(bm, layer, b, rect, base, colours, windows, roof) -> None:
    """A tapering wooden watchtower with a roofed lookout on top."""
    h = b["floor_height"] * MM
    x0, y0, x1, y1 = rect
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    s = min(x1 - x0, y1 - y0) / 2 - 0.4
    r0, r1 = s * 1.41, s * 0.8
    add_prism(bm, layer, (cx, cy), base, base + h * 0.72, r0 * 0.9, r1 * 0.9, 4, WOOD,
              rotation=math.pi / 4)  # fmt: skip
    for k in range(1, 4):
        z = base + h * 0.72 * k / 4
        r = r0 + (r1 - r0) * k / 4
        add_prism(bm, layer, (cx, cy), z - 0.15, z + 0.15, r * 0.93, r * 0.93, 4, DARK_WOOD,
                  rotation=math.pi / 4)  # fmt: skip
    z1 = base + h * 0.72
    look = (cx - s, cy - s, cx + s, cy + s)
    add_box(bm, layer, look, z1, z1 + 0.3, DARK_WOOD, DARK_WOOD)
    railing(bm, layer, look, z1 + 0.3, DARK_WOOD)
    red_posts(bm, layer, (cx - s * 0.8, cy - s * 0.8, cx + s * 0.8, cy + s * 0.8), z1 + 0.3,
              z1 + h * 0.16, s)  # fmt: skip
    curved_roof(bm, layer, (cx - s * 0.8, cy - s * 0.8, cx + s * 0.8, cy + s * 0.8),
                z1 + h * 0.16, h * 0.12, roof, 0.9, 0.5)  # fmt: skip
    hanging_lantern(bm, layer, cx + s, cy + s, z1 + h * 0.15, colours["lamps_on"])


def shrine(bm, layer, b, rect, base, colours, windows, roof) -> None:
    """A small shrine at the back of its lot behind a red gate and two stone lanterns."""
    front = front_of(b)
    back = side_strip(rect, OPPOSITE[front], min(5.0, (rect[3] - rect[1]) * 0.5))
    x0, y0, x1, y1 = back
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    r = (cx - 1.6, cy - 1.6, cx + 1.6, cy + 1.6)
    add_box(bm, layer, (r[0] - 0.4, r[1] - 0.4, r[2] + 0.4, r[3] + 0.4), base, base + 0.5, STONE,
            STONE)  # fmt: skip
    h = b["floor_height"] * MM
    add_box(bm, layer, r, base + 0.5, base + h * 0.5, WOOD, WOOD)
    curved_roof(bm, layer, r, base + h * 0.5, h * 0.3, roof, 0.8, 0.5)
    rx0, ry0, rx1, ry1 = rect
    mx, my = (rx0 + rx1) / 2, (ry0 + ry1) / 2
    gx, gy = {"s": (mx, ry0 + 1.5), "n": (mx, ry1 - 1.5), "w": (rx0 + 1.5, my),
              "e": (rx1 - 1.5, my)}[front]  # fmt: skip
    torii(bm, layer, gx, gy, base, front in ("s", "n"), 3.0, 3.8)
    for s in (-1, 1):
        lx, ly = (gx + s * 2.6, gy) if front in ("s", "n") else (gx, gy + s * 2.6)
        stone_lantern(bm, layer, lx, ly, base, colours["lamps_on"])


def stone_lantern(bm, layer, x: float, y: float, z: float, lit: bool) -> None:
    """A stone lantern: a pedestal, a light box glowing when lit, and a pointed cap."""
    add_prism(bm, layer, (x, y), z, z + 0.25, 0.32, 0.28, 6, STONE)
    add_prism(bm, layer, (x, y), z + 0.25, z + 1.0, 0.12, 0.12, 6, STONE)
    glow = (1.0, 0.70, 0.36) if lit else STONE_DARK
    add_box(bm, layer, (x - 0.22, y - 0.22, x + 0.22, y + 0.22), z + 1.0, z + 1.4, glow, glow,
            EMISSIVE if lit else BASE)  # fmt: skip
    add_prism(bm, layer, (x, y), z + 1.4, z + 1.75, 0.42, 0.0, 6, STONE)


def training_yard(bm, layer, b, rect, base, colours, windows, roof) -> None:
    """A walled training yard: flagstones, wooden dummies and a rack of spears."""
    x0, y0, x1, y1 = rect
    add_box(bm, layer, rect, base, base + 0.06, STONE, (0.74, 0.70, 0.62))
    for w in walls(rect):
        add_box(bm, layer, w.slab(0.1, 0.9, -0.3, 0.0), base, base + 1.4, PLASTER, PLASTER)
        add_box(bm, layer, w.slab(0.1, 0.9, -0.4, 0.1), base + 1.4, base + 1.6, roof, roof)
    seed = b["lit_seed"]
    n = 3 + mix32(seed, 1) % 3
    for k in range(n):
        x = x0 + (x1 - x0) * (k + 1) / (n + 1)
        y = y0 + (y1 - y0) * (0.35 + 0.3 * (k % 2))
        add_prism(bm, layer, (x, y), base, base + 1.9, 0.18, 0.16, 6, DARK_WOOD)
        for dz, a in ((1.4, 0.0), (1.0, 1.6)):
            dx, dy = 0.55 * math.cos(a + k), 0.55 * math.sin(a + k)
            add_beam(bm, layer, (x - dx, y - dy, base + dz), (x + dx, y + dy, base + dz), 0.08,
                     WOOD)  # fmt: skip
    rack = (x0 + 1.0, y1 - 1.6, x0 + 4.0, y1 - 1.3)
    add_box(bm, layer, rack, base, base + 1.4, WOOD, WOOD)
    for k in range(6):
        x = rack[0] + 0.2 + k * 0.5
        add_beam(bm, layer, (x, rack[1] - 0.2, base), (x, rack[1] - 0.1, base + 2.6), 0.05,
                 DARK_WOOD)  # fmt: skip
        add_prism(bm, layer, (x, rack[1] - 0.1), base + 2.6, base + 2.9, 0.06, 0.0, 4, STEEL)


def duel_stage(bm, layer, b, rect, base, colours, windows, roof) -> None:
    """A raised stone stage for duels, with steps, red corner posts and banners."""
    x0, y0, x1, y1 = rect
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    s = min(x1 - x0, y1 - y0) / 2 - 1.5
    r = (cx - s, cy - s, cx + s, cy + s)
    h = b["floor_height"] * MM
    add_box(bm, layer, r, base, base + h, STONE_DARK, (0.80, 0.76, 0.66))
    add_ring(bm, layer, r, base + h - 0.1, base + h + 0.05, 0.15, STONE, STONE)
    front = front_of(b)
    steps = (
        side_strip((cx - 2.0, cy - s - 1.5, cx + 2.0, cy + s + 1.5), front, 1.5)
        if front in ("s", "n")
        else side_strip((cx - s - 1.5, cy - 2.0, cx + s + 1.5, cy + 2.0), front, 1.5)
    )
    add_box(bm, layer, steps, base, base + h * 0.5, STONE, STONE)
    for k, (x, y) in enumerate(((r[0], r[1]), (r[2], r[1]), (r[2], r[3]), (r[0], r[3]))):
        add_prism(bm, layer, (x, y), base + h, base + h + 4.5, 0.18, 0.16, 6, LACQUER)
        banner = colours["accent"] if k % 2 else LANTERN_RED
        add_box(bm, layer, (x - 0.02, y - 0.5, x + 0.02, y + 0.5) if k % 2 else
                (x - 0.5, y - 0.02, x + 0.5, y + 0.02), base + h + 2.0, base + h + 4.2, banner,
                banner)  # fmt: skip


def zen_garden(bm, layer, b, rect, base, colours, windows, roof) -> None:
    """Raked gravel round a few mossy rocks, a red maple and a low wall."""
    x0, y0, x1, y1 = rect
    add_box(bm, layer, rect, base, base + 0.08, STONE, GRAVEL)
    along_x = x1 - x0 >= y1 - y0
    v = (y0 if along_x else x0) + 0.5
    end = (y1 if along_x else x1) - 0.5
    while v < end:
        line = (x0 + 0.4, v, x1 - 0.4, v + 0.08) if along_x else (v, y0 + 0.4, v + 0.08, y1 - 0.4)
        add_box(bm, layer, line, base + 0.08, base + 0.1, RAKE, RAKE)
        v += 0.6
    seed = b["lit_seed"]
    for k in range(3 + mix32(seed, 2) % 3):
        x = x0 + 1.5 + (x1 - x0 - 3.0) * (mix32(seed, 10 + k) % 1000) / 1000
        y = y0 + 1.5 + (y1 - y0 - 3.0) * (mix32(seed, 20 + k) % 1000) / 1000
        size = 0.6 + (mix32(seed, 30 + k) % 100) / 100
        add_prism(bm, layer, (x, y), base, base + size * 0.6, size, size * 0.5, 5, ROCK_DARK,
                  rotation=k)  # fmt: skip
        add_prism(bm, layer, (x, y), base + size * 0.6, base + size * 0.9, size * 0.5, 0.0, 5,
                  ROCK_MOSS, rotation=k)  # fmt: skip
    add_prism(bm, layer, (x1 - 1.6, y1 - 1.6), base, base + 1.6, 0.14, 0.1, 5, TRUNK)
    add_blob(bm, layer, (x1 - 1.6, y1 - 1.6), base + 1.2, base + 3.0, 1.3, 6, MAPLE)
    for w in walls(rect):
        add_box(bm, layer, w.slab(0, 1, -0.25, 0.0), base, base + 0.9, PLASTER, roof)


ASIAN_SHAPES = {
    "teahouse": layered_house, "inn": layered_house, "courtyard": courtyard_house,
    "temple": temple_hall, "pagoda": pagoda_building, "bell_tower": bell_tower,
    "watchtower": watchtower, "shrine": shrine, "yard": training_yard, "arena": duel_stage,
    "zen": zen_garden,
}  # fmt: skip


def lm_pagoda(bm, layer, c, h, p, lit):
    """A five-tiered pagoda on a stone terrace, with a red gate and stone lanterns."""
    cx, cy = c
    add_box(bm, layer, (cx - 11.0, cy - 11.0, cx + 11.0, cy + 11.0), CURB, CURB + 1.2, STONE,
            STONE)  # fmt: skip
    railing(bm, layer, (cx - 10.6, cy - 10.6, cx + 10.6, cy + 10.6), CURB + 1.2)
    tiered_pagoda(bm, layer, c, CURB + 1.2, 12.0, h, TILES["black"], LACQUER, 5)
    torii(bm, layer, cx, cy - 15.0, CURB, True, 5.0, 6.0)
    for dx in (-4.0, 4.0):
        stone_lantern(bm, layer, cx + dx, cy - 12.5, CURB, lit)


def lm_tenshu(bm, layer, c, h, p, lit):
    """A castle keep: a sloping stone base under white tiers with dark tiled roofs and
    golden fish on the top ridge."""
    cx, cy = c
    base_h = h * 0.28
    add_prism(bm, layer, (cx, cy), CURB, CURB + base_h, 15.0 * 1.41, 11.5 * 1.41, 4, STONE,
              rotation=math.pi / 4)  # fmt: skip
    z = CURB + base_h
    tiers = 4
    tier_h = (h - base_h) * 0.8 / tiers
    for k in range(tiers):
        s = 10.0 * (1 - 0.17 * k)
        r = (cx - s, cy - s * 0.8, cx + s, cy + s * 0.8)
        add_box(bm, layer, r, z, z + tier_h * 0.8, PLASTER, PLASTER)
        add_ring(bm, layer, r, z + tier_h * 0.4, z + tier_h * 0.48, 0.03, DARK_WOOD, DARK_WOOD)
        for w in walls(r):
            count = max(2, int(w.length / 3.0))
            for i in range(count):
                t = (i + 0.5) / count
                w.quad(bm, layer, t - 0.3 / w.length, t + 0.3 / w.length, z + tier_h * 0.5,
                       z + tier_h * 0.72, 0.05, LIT_WINDOW if lit else DARK_WOOD,
                       EMISSIVE if lit else BASE)  # fmt: skip
        ridge = curved_roof(bm, layer, r, z + tier_h * 0.8, tier_h * 0.45, TILES["slate"],
                            1.5, 0.9)  # fmt: skip
        z += tier_h
    for dx in (-3.0, 3.0):
        add_prism(bm, layer, (cx + dx, cy), ridge, ridge + 1.0, 0.3, 0.1, 5, GOLD)


def lm_sect_hall(bm, layer, c, h, p, lit):
    """A martial sect's great hall on stepped terraces, a long stair up its middle, banners
    on poles, and a training ground with dummies before it."""
    cx, cy = c
    z = CURB
    for k in range(3):
        s = 16.0 - k * 2.5
        back = cy + 16.0
        front = cy - 6.0 + k * 5.0
        add_box(bm, layer, (cx - s, front, cx + s, back), z, z + 1.4, STONE, (0.80, 0.76, 0.68))
        railing(bm, layer, (cx - s + 0.3, front + 0.3, cx + s - 0.3, back - 0.3), z + 1.4,
                STONE_DARK)  # fmt: skip
        add_box(bm, layer, (cx - 2.5, front - 2.0, cx + 2.5, front), z, z + 1.4, STONE_DARK,
                STONE)  # fmt: skip
        z += 1.4
    hall = (cx - 10.0, cy + 5.0, cx + 10.0, cy + 14.0)
    body_h = h * 0.4
    add_box(bm, layer, (hall[0] + 1.2, hall[1] + 1.2, hall[2] - 1.2, hall[3] - 1.2), z,
            z + body_h, LACQUER, LACQUER)  # fmt: skip
    red_posts(bm, layer, hall, z, z + body_h, 2.5)
    door = Wall("hall", None, (hall[0] + 1.2, hall[1] + 1.2), (hall[2] - 1.2, hall[1] + 1.2))
    for t in (0.3, 0.5, 0.7):
        door.quad(bm, layer, t - 0.06, t + 0.06, z, z + body_h * 0.7, 0.05,
                  LIT_WINDOW if lit else PAPER, EMISSIVE if lit else BASE)  # fmt: skip
    curved_roof(bm, layer, hall, z + body_h, 2.0, TILES["black"], 1.8, 1.0)
    upper = (hall[0] + 3.0, hall[1] + 2.0, hall[2] - 3.0, hall[3] - 2.0)
    add_box(bm, layer, upper, z + body_h + 1.0, z + body_h + 3.4, LACQUER, LACQUER)
    ridge = curved_roof(bm, layer, upper, z + body_h + 3.4, h * 0.3, TILES["black"], 1.6, 1.0)
    add_prism(bm, layer, (cx, (hall[1] + hall[3]) / 2), ridge, ridge + 1.0, 0.4, 0.0, 6, GOLD)
    for k, dx in enumerate((-14.0, -8.0, 8.0, 14.0)):
        x, y = cx + dx, cy - 13.0
        add_prism(bm, layer, (x, y), CURB, CURB + 8.0, 0.12, 0.1, 6, DARK_WOOD)
        banner = p["accent"] if k % 2 else LANTERN_RED
        add_box(bm, layer, (x + 0.1, y - 0.03, x + 1.3, y + 0.03), CURB + 4.0, CURB + 7.8,
                banner, banner)  # fmt: skip
    for k in range(5):
        x, y = cx - 8.0 + k * 4.0, cy - 17.0
        add_prism(bm, layer, (x, y), CURB, CURB + 1.9, 0.18, 0.16, 6, DARK_WOOD)
        add_beam(bm, layer, (x - 0.55, y, CURB + 1.4), (x + 0.55, y, CURB + 1.4), 0.08, WOOD)


def lm_lake_pavilion(bm, layer, c, h, p, lit):
    """A round pond with lotus leaves, an island pavilion and a zig-zag bridge to it."""
    cx, cy = c
    add_prism(bm, layer, (cx, cy), GRASS - 0.4, GRASS + 0.04, 19.0, 19.0, 20, STONE)
    add_prism(bm, layer, (cx, cy), GRASS - 0.4, GRASS + 0.1, 18.2, 18.2, 20, WATER, GLOSS)
    add_prism(bm, layer, (cx, cy), GRASS - 0.4, GRASS + 0.6, 5.0, 5.0, 12, STONE)
    for k in range(6):
        a = 2 * math.pi * k / 6
        x, y = cx + 3.4 * math.cos(a), cy + 3.4 * math.sin(a)
        add_prism(bm, layer, (x, y), GRASS + 0.6, GRASS + 0.6 + h * 0.4, 0.2, 0.2, 6, LACQUER)
    railing(bm, layer, (cx - 3.6, cy - 3.6, cx + 3.6, cy + 3.6), GRASS + 0.6)
    top = GRASS + 0.6 + h * 0.4
    add_prism(bm, layer, (cx, cy), top, top + 0.5, 4.2, 5.4, 6, TILES["teal"], cap=False)
    add_prism(bm, layer, (cx, cy), top + 0.5, top + h * 0.45, 5.4, 0.0, 6, TILES["teal"])
    add_prism(bm, layer, (cx, cy), top + h * 0.45, top + h * 0.45 + 1.2, 0.25, 0.0, 6, GOLD)
    path = ((cx, cy - 4.8), (cx + 3.5, cy - 8.5), (cx - 2.0, cy - 12.5), (cx + 1.0, cy - 18.6))
    for a, b in zip(path, path[1:], strict=False):
        add_beam(bm, layer, (*a, GRASS + 0.35), (*b, GRASS + 0.35), 1.6, (0.62, 0.58, 0.52))
        for side in (-0.75, 0.75):
            d = (b[0] - a[0], b[1] - a[1])
            n = math.hypot(*d)
            ox, oy = -d[1] / n * side, d[0] / n * side
            add_beam(bm, layer, (a[0] + ox, a[1] + oy, GRASS + 1.2),
                     (b[0] + ox, b[1] + oy, GRASS + 1.2), 0.1, LACQUER)  # fmt: skip
    for k in range(14):
        a = k * 2.4
        rr = 9.0 + (k % 4) * 2.0
        add_prism(bm, layer, (cx + rr * math.cos(a), cy + rr * math.sin(a)), GRASS + 0.1,
                  GRASS + 0.14, 0.7, 0.7, 7, (0.30, 0.56, 0.20))  # fmt: skip
        if k % 3 == 0:
            add_prism(bm, layer, (cx + rr * math.cos(a), cy + rr * math.sin(a)), GRASS + 0.14,
                      GRASS + 0.4, 0.15, 0.25, 5, (0.98, 0.66, 0.78))  # fmt: skip


def rock_mass(bm, layer, rect, z0: float, z1: float, seed: int) -> None:
    """A craggy cliff of stacked, jittered blocks, mossy on its ledges."""
    x0, y0, x1, y1 = rect
    layers = max(3, int((z1 - z0) / 3.0))
    for k in range(layers):
        j = (mix32(seed, k) % 100) / 100 - 0.5
        shrink = 0.6 * k / layers
        r = (x0 + shrink + j, y0 + shrink - j * 0.5, x1 - shrink + j * 0.5, y1 - shrink - j)
        za, zb = z0 + (z1 - z0) * k / layers, z0 + (z1 - z0) * (k + 1) / layers
        add_box(bm, layer, r, za, zb, ROCK if k % 2 else ROCK_DARK, ROCK_MOSS)


def cliff_pavilion(bm, layer, x: float, y: float, z: float, along_x: bool, roof) -> None:
    """A small pavilion on beams jutting from a cliff."""
    r = (x - 2.2, y - 1.6, x + 2.2, y + 1.6) if along_x else (x - 1.6, y - 2.2, x + 1.6, y + 2.2)
    add_box(bm, layer, r, z - 0.3, z, DARK_WOOD, DARK_WOOD)
    for dx in (-1.6, 1.6):
        px, py = (x + dx, y - 1.4) if along_x else (x - 1.4, y + dx)
        add_beam(bm, layer, (px, py, z - 0.3), (px, py + (1.8 if along_x else 0),
                                                 z - 3.0), 0.18, DARK_WOOD)  # fmt: skip
    add_box(bm, layer, (r[0] + 0.3, r[1] + 0.3, r[2] - 0.3, r[3] - 0.3), z, z + 2.6, WOOD, WOOD)
    railing(bm, layer, r, z)
    curved_roof(bm, layer, (r[0] + 0.3, r[1] + 0.3, r[2] - 0.3, r[3] - 0.3), z + 2.6, 1.4, roof,
                0.6, 0.4)  # fmt: skip


def lm_hanging_temple(bm, layer, c, h, p, lit):
    """A temple hung on a cliff face: pavilions at three heights on jutting beams, joined
    by plank walkways."""
    cx, cy = c
    rock_mass(bm, layer, (cx - 7.0, cy, cx + 7.0, cy + 6.0), GRASS, GRASS + h, int(h * 100))
    spots = ((cx - 3.5, cy - 1.6, GRASS + h * 0.3), (cx + 3.0, cy - 1.6, GRASS + h * 0.5),
             (cx - 1.0, cy - 1.6, GRASS + h * 0.72))  # fmt: skip
    for x, y, z in spots:
        cliff_pavilion(bm, layer, x, y, z, True, TILES["black"])
    for (ax, ay, az), (bx, by, bz) in zip(spots, spots[1:], strict=False):
        add_beam(bm, layer, (ax, ay - 1.0, az), (bx, by - 1.0, bz), 0.9, WOOD)
    add_beam(bm, layer, (cx - 5.0, cy - 1.0, GRASS), (spots[0][0], cy - 1.0, spots[0][2]), 0.9,
             WOOD)  # fmt: skip


def lm_peak_pavilion(bm, layer, c, h, p, lit):
    """A pavilion and a twisted pine on top of a stone pillar."""
    cx, cy = c
    layers = 6
    for k in range(layers):
        r0 = 5.0 - 2.0 * k / layers
        r1 = 5.0 - 2.0 * (k + 1) / layers
        za, zb = GRASS + h * 0.8 * k / layers, GRASS + h * 0.8 * (k + 1) / layers
        add_prism(bm, layer, (cx, cy), za, zb, r0, r1, 7, ROCK if k % 2 else ROCK_DARK,
                  rotation=k * 0.6)  # fmt: skip
    top = GRASS + h * 0.8
    add_prism(bm, layer, (cx, cy), top, top + 0.4, 3.0, 2.6, 7, ROCK_MOSS)
    r = (cx - 1.6, cy - 1.6, cx + 1.6, cy + 1.6)
    red_posts(bm, layer, r, top + 0.4, top + 2.8, 3.2)
    curved_roof(bm, layer, r, top + 2.8, 1.6, TILES["teal"], 0.7, 0.5)
    pine(bm, layer, (cx + 2.2, cy + 1.0), top + 0.3, 3.0, 2.0)


def pine(bm, layer, at, z: float, height: float, radius: float) -> None:
    """A wind-shaped pine: a leaning trunk and flat layers of needles."""
    x, y = at
    add_beam(bm, layer, (x, y, z), (x + height * 0.25, y, z + height), 0.22, TRUNK)
    for k in range(3):
        t = 0.45 + 0.25 * k
        px, pz = x + height * 0.25 * t + radius * 0.3 * (k - 1), z + height * t
        add_prism(bm, layer, (px, y), pz, pz + 0.45, radius * (1 - 0.2 * k),
                  radius * (0.7 - 0.15 * k), 7, (0.14, 0.34, 0.16))  # fmt: skip


def lm_waterfall_shrine(bm, layer, c, h, p, lit):
    """A waterfall down a cliff into a pool, a shrine on the bank and a red gate."""
    cx, cy = c
    rock_mass(bm, layer, (cx - 8.0, cy + 2.0, cx + 8.0, cy + 8.0), GRASS, GRASS + h, int(h * 77))
    add_box(bm, layer, (cx - 1.5, cy + 1.7, cx + 1.5, cy + 2.0), GRASS, GRASS + h, WATER, FOAM,
            GLOSS)  # fmt: skip
    add_prism(bm, layer, (cx, cy - 2.0), GRASS - 0.3, GRASS + 0.1, 5.0, 5.0, 12, WATER, GLOSS)
    add_prism(bm, layer, (cx, cy - 2.0), GRASS + 0.1, GRASS + 0.2, 1.6, 1.0, 8, FOAM)
    r = (cx + 5.0, cy - 6.0, cx + 8.0, cy - 3.0)
    add_box(bm, layer, r, GRASS, GRASS + 3.0, WOOD, WOOD)
    curved_roof(bm, layer, r, GRASS + 3.0, 1.6, TILES["red"], 0.6, 0.4)
    torii(bm, layer, cx + 6.5, cy - 8.0, GRASS, True, 2.6, 3.4)


def lm_paifang(bm, layer, c, h, p, lit):
    """A three-bay memorial gate of red columns under tiled roofs, the middle one higher."""
    cx, cy = c
    xs = (-4.5, -1.6, 1.6, 4.5)
    for dx in xs:
        add_box(bm, layer, (cx + dx - 0.5, cy - 0.5, cx + dx + 0.5, cy + 0.5), GRASS, GRASS + 0.8,
                STONE, STONE)  # fmt: skip
        add_prism(bm, layer, (cx + dx, cy), GRASS + 0.8, GRASS + h * (0.8 if abs(dx) < 2 else 0.62),
                  0.3, 0.3, 8, LACQUER)  # fmt: skip
    for a, b2, z, big in ((-4.5, -1.6, h * 0.62, False), (1.6, 4.5, h * 0.62, False),
                          (-1.6, 1.6, h * 0.8, True)):  # fmt: skip
        r = (cx + a - 0.4, cy - 0.6, cx + b2 + 0.4, cy + 0.6)
        add_box(bm, layer, r, GRASS + z - 1.2, GRASS + z, LACQUER, GOLD)
        curved_roof(bm, layer, r, GRASS + z, h * (0.14 if big else 0.1), TILES["teal"],
                    0.7, 0.45)  # fmt: skip


def build_peaks(plan, materials, collection) -> None:
    """Karst pillars on the mountains, crowned with pines, and wooden houses on stilts
    clinging to the slopes with stairs down."""
    peaks = plan.get("peaks")
    if not peaks or not (peaks["pillars"] or peaks["cliff_houses"]):
        return
    relief = Relief(plan)
    lit = plan["lighting"]["lamps_on"]
    bm, layer = new_bmesh()
    for x_mm, y_mm, r_mm, h_mm in peaks["pillars"]:
        rock_pillar(bm, layer, x_mm * MM, y_mm * MM, relief.at(x_mm, y_mm) - 3.0, r_mm * MM,
                    h_mm * MM + 3.0, x_mm * 7 + y_mm)  # fmt: skip
    for x_mm, y_mm, heading, floors in peaks["cliff_houses"]:
        x, y = x_mm * MM, y_mm * MM
        z = relief.at(x_mm, y_mm)
        dx, dy = round(math.cos(math.radians(heading))), round(math.sin(math.radians(heading)))
        floor = z + 1.2
        windows = Windows(seed_of(x_mm, y_mm), 600 if lit else 0)
        stilt_house(bm, layer, x, y, floor, z - 4.0, floors, windows, (x_mm + y_mm) % 2 == 1, lit,
                    (dx, dy))  # fmt: skip
        # Stairs down the slope towards the valley.
        step_z = floor - 0.2
        for k in range(40):
            sx, sy = x + dx * (3.0 + 0.8 * k), y + dy * (3.0 + 0.8 * k)
            ground = relief.at(sx / MM, sy / MM)
            if step_z < ground + 0.1:
                break
            add_box(bm, layer, (sx - 0.6, sy - 0.6, sx + 0.6, sy + 0.6) if not dx else
                    (sx - 0.4, sy - 0.6, sx + 0.4, sy + 0.6), step_z - 0.15, step_z, WOOD,
                    WOOD)  # fmt: skip
            if k % 3 == 0:
                add_box(bm, layer, (sx - 0.08, sy - 0.08, sx + 0.08, sy + 0.08), ground - 0.5,
                        step_z, TIMBER, TIMBER)  # fmt: skip
            step_z -= 0.5
    new_object("peaks", bm, materials, collection)


def rock_pillar(bm, layer, x: float, y: float, z0: float, r: float, h: float, seed: int,
                layers: int = 6, taper: float = 0.35, pavilion=None) -> float:  # fmt: skip
    """A karst pillar of jittered rock drums with mossy ledges, a pine on its top and, one
    time in three (or when `pavilion` says so), a little pavilion. Returns its top."""
    for k in range(layers):
        ra = r * (1.0 - taper * k / layers) * (0.9 + 0.2 * (mix32(seed, k) % 100) / 100)
        rb = r * (1.0 - taper * (k + 1) / layers)
        za, zb = z0 + h * k / layers, z0 + h * (k + 1) / layers
        add_prism(bm, layer, (x, y), za, zb, ra, rb, 7, ROCK if k % 2 else ROCK_DARK,
                  rotation=mix32(seed, k + 9) % 7)  # fmt: skip
        if k and mix32(seed, k + 30) % 3 == 0:
            a = (mix32(seed, k + 40) % 628) / 100
            add_blob(bm, layer, (x + ra * 0.85 * math.cos(a), y + ra * 0.85 * math.sin(a)), za,
                     za + 1.4, 0.9 + r * 0.08, 6, ROCK_MOSS)  # fmt: skip
    top = z0 + h
    add_prism(bm, layer, (x, y), top, top + 0.6, r * (1 - taper) * 0.95, r * 0.4, 7, ROCK_MOSS)
    pine(bm, layer, (x - r * 0.2, y), top + 0.4, 3.0 + r * 0.4, 1.4 + r * 0.25)
    if pavilion if pavilion is not None else mix32(seed, 50) % 3 == 0:
        p = (x + r * 0.15 - 1.2, y - 1.2, x + r * 0.15 + 1.2, y + 1.2)
        red_posts(bm, layer, p, top + 0.6, top + 2.6, 2.4)
        curved_roof(bm, layer, p, top + 2.6, 1.2, TILES["teal"], 0.5, 0.35)
    return top


def stilt_house(bm, layer, x: float, y: float, floor: float, ground: float, floors: int,
                windows, thatch: bool, lit: bool, toward=(0, -1)) -> None:  # fmt: skip
    """A wooden house on tall stilts, with a balcony, a lantern and a thatched or tiled
    roof."""
    r = (x - 2.4, y - 2.4, x + 2.4, y + 2.4)
    for px, py in ((r[0] + 0.3, r[1] + 0.3), (r[2] - 0.3, r[1] + 0.3), (r[2] - 0.3, r[3] - 0.3),
                   (r[0] + 0.3, r[3] - 0.3)):  # fmt: skip
        add_box(bm, layer, (px - 0.15, py - 0.15, px + 0.15, py + 0.15), ground, floor, TIMBER,
                TIMBER)  # fmt: skip
    top = floor + floors * 2.8
    body = (r[0] + 0.2, r[1] + 0.2, r[2] - 0.2, r[3] - 0.2)
    add_box(bm, layer, body, floor, top, WOOD, WOOD)
    add_box(bm, layer, r, floor - 0.25, floor, DARK_WOOD, DARK_WOOD)
    railing(bm, layer, r, floor, DARK_WOOD)
    for w in walls(body):
        paper_windows(bm, layer, w, floor, floors, 2.8, windows)
    if thatch:
        add_gable(bm, layer, body, top, 2.6, THATCH, WOOD, 0.8)
    else:
        curved_roof(bm, layer, body, top, 1.8, TILES["black"], 0.8, 0.5)
    hanging_lantern(bm, layer, x + toward[0] * 2.6, y + toward[1] * 2.6, floor + 2.4, lit)


def mountain_block(ground, ground_layer, bm, layer, entry, season, lit) -> None:
    """A rocky mountain filling a town block: a main peak with ledges and a pavilion on
    top, pillars round it, and houses on stilts against its flanks, each with a wooden
    stair zig-zagging down to the street."""
    grass = GRASS_BY_SEASON[season]
    for part in entry["polygons"]:
        add_slab(ground, ground_layer, poly_m(part), GROUND_BOTTOM, GRASS, CURB_SIDE, grass)
    m = entry["mountain"]
    x0, y0, x1, y1 = (min(p[0] for part in entry["polygons"] for p in part) * MM,
                      min(p[1] for part in entry["polygons"] for p in part) * MM,
                      max(p[0] for part in entry["polygons"] for p in part) * MM,
                      max(p[1] for part in entry["polygons"] for p in part) * MM)  # fmt: skip
    cx, cy, r, h = (v * MM for v in m["peak"])
    seed = m["peak"][0] * 3 + m["peak"][1]
    rock_pillar(bm, layer, cx, cy, GRASS - 0.5, r * 1.15, h, seed, 9, 0.7, True)
    for x, y, rr, hh in m["spires"]:
        rock_pillar(bm, layer, x * MM, y * MM, GRASS - 0.5, rr * MM, hh * MM, x * 5 + y)
    windows = Windows(seed, 600 if lit else 0)
    for k, (x_mm, y_mm, heading, z_mm) in enumerate(m["houses"]):
        x, y, floor = x_mm * MM, y_mm * MM, GRASS + z_mm * MM
        dx, dy = round(math.cos(math.radians(heading))), round(math.sin(math.radians(heading)))
        stilt_house(bm, layer, x + dx * 1.2, y + dy * 1.2, floor, GRASS, 1, windows, k % 2 == 1,
                    lit, (dx, dy))  # fmt: skip
        # A stair along the flank, turning back at the block's edge.
        tx, ty = -dy, dx
        sx, sy = x + dx * 3.2, y + dy * 3.2
        z = floor - 0.2
        while z > GRASS + 0.2:
            nx, ny = sx + tx * 0.6, sy + ty * 0.6
            if not (x0 + 1.0 <= nx <= x1 - 1.0 and y0 + 1.0 <= ny <= y1 - 1.0):
                tx, ty = -tx, -ty
                sx, sy = sx + dx * 1.2, sy + dy * 1.2
                continue
            sx, sy = nx, ny
            add_box(bm, layer, (sx - 0.5, sy - 0.5, sx + 0.5, sy + 0.5), z - 0.15, z, WOOD, WOOD)
            if int(z * 2) % 4 == 0:
                add_box(bm, layer, (sx - 0.07, sy - 0.07, sx + 0.07, sy + 0.07), GRASS, z,
                        TIMBER, TIMBER)  # fmt: skip
            z -= 0.45


def water_gates(plan, materials, collection) -> None:
    """Red gates standing in the water, their feet below its surface."""
    gates = plan.get("water_torii")
    if not gates:
        return
    bm, layer = new_bmesh()
    for x_mm, y_mm, heading in gates:
        torii(bm, layer, x_mm * MM, y_mm * MM, WATER_LEVEL - 1.2, heading == 90, 6.0, 8.5)
    new_object("water_torii", bm, materials, collection)


def seed_of(x_mm: int, y_mm: int) -> int:
    return (x_mm * 73856093 ^ y_mm * 19349663) & 0xFFFFFFFF


def bamboo(bm, layer, height: float, radius: float) -> None:
    """A clump of bamboo: slim green culms with tufts of leaves at their tops."""
    for k in range(5):
        a = 2 * math.pi * k / 5
        x, y = radius * 0.35 * math.cos(a), radius * 0.35 * math.sin(a)
        h = height * (0.75 + 0.06 * k)
        add_prism(bm, layer, (x, y), 0.0, h, 0.07, 0.05, 4, BAMBOO)
        add_blob(bm, layer, (x * 1.6, y * 1.6), h - 1.6, h + 0.3, radius * 0.45, 5,
                 (0.36, 0.60, 0.18))  # fmt: skip


def sampan(bm, layer, length: float, paint) -> None:
    """A covered river boat: a long low hull under an arched mat awning, with a pole."""
    hull(bm, layer, length, 2.4, 0.4, 0.5, HULL_WOOD, WOOD, 0.22)
    segs = 6
    for k in range(segs):
        a0, a1 = math.pi * k / segs, math.pi * (k + 1) / segs
        p0 = (0.95 * math.cos(a0), 0.5 + 0.95 * math.sin(a0))
        p1 = (0.95 * math.cos(a1), 0.5 + 0.95 * math.sin(a1))
        add_face(bm, layer, ((-length * 0.25, p0[0], p0[1]), (length * 0.15, p0[0], p0[1]),
                             (length * 0.15, p1[0], p1[1]), (-length * 0.25, p1[0], p1[1])),
                 AWNING_MAT)  # fmt: skip
    add_beam(bm, layer, (-length * 0.45, 0.0, 0.5), (-length * 0.6, 0.6, 3.5), 0.06, WOOD)
    add_box(bm, layer, (length * 0.2, -0.3, length * 0.3, 0.3), 0.5, 0.9, paint, paint)


def toro_mesh(name: str, lit: bool, materials):
    """A red paper lantern hanging from a dark wooden post's arm, over a stone foot,
    glowing when the lamps are on."""
    bm, layer = new_bmesh()
    add_prism(bm, layer, (0.0, 0.0), 0.0, 0.4, 0.3, 0.24, 6, STONE)
    add_box(bm, layer, (-0.09, -0.09, 0.09, 0.09), 0.4, 3.8, DARK_WOOD, DARK_WOOD)
    add_box(bm, layer, (0.0, -0.05, 1.0, 0.05), 3.65, 3.75, DARK_WOOD, DARK_WOOD)
    add_prism(bm, layer, (0.95, 0.0), 3.75, 3.95, 0.25, 0.0, 6, DARK_WOOD)
    hanging_lantern(bm, layer, 0.95, 0.0, 3.6, lit)
    return finish_mesh(name, bm, materials)


# ----------------------------------------------------------------------------- ruins

RUIN_STONE = (0.84, 0.78, 0.64)
RUIN_DARK = (0.64, 0.58, 0.48)
MOSS = (0.34, 0.52, 0.18)
IVY = (0.22, 0.44, 0.14)


class Decay:
    """Deterministic draws for a ruin, from its plan's `decay` seed."""

    def __init__(self, seed: int) -> None:
        self.seed, self.n = seed, 0

    def unit(self) -> float:
        self.n += 1
        return (mix32(self.seed, self.n) % 10_000) / 10_000

    def between(self, low: float, high: float) -> float:
        return low + (high - low) * self.unit()

    def chance(self, p: float) -> bool:
        return self.unit() < p


def stone_block(bm, layer, x: float, y: float, z: float, size: float, d: Decay) -> None:
    """A fallen block, a little turned, sometimes mossy on top."""
    s = size * d.between(0.6, 1.0)
    top = MOSS if d.chance(0.3) else RUIN_STONE
    add_prism(bm, layer, (x, y), z, z + s * 0.7, s * 0.7, s * 0.65, 4, RUIN_DARK if d.chance(0.4)
              else RUIN_STONE, rotation=d.between(0, math.pi))  # fmt: skip
    add_prism(bm, layer, (x, y), z + s * 0.7, z + s * 0.75, s * 0.65, s * 0.6, 4, top,
              rotation=d.between(0, math.pi))  # fmt: skip


def ruin_column(
    bm, layer, x: float, y: float, z: float, height: float, r: float, d: Decay
) -> float:
    """A column broken at some height, with ivy on it now and then; returns its top."""
    add_box(bm, layer, (x - r * 1.3, y - r * 1.3, x + r * 1.3, y + r * 1.3), z, z + 0.4,
            RUIN_DARK, RUIN_STONE)  # fmt: skip
    top = z + 0.4 + height
    add_prism(bm, layer, (x, y), z + 0.4, top, r, r * 0.92, 8, RUIN_STONE)
    if d.chance(0.4):
        add_prism(bm, layer, (x + r * 0.5, y), z + 0.4, z + 0.4 + height * d.between(0.3, 0.9),
                  r * 0.55, r * 0.4, 5, IVY, cap=False)  # fmt: skip
    return top


def jagged_wall(bm, layer, a, b, z: float, height: float, thick: float, d: Decay) -> None:
    """A wall from a to b broken into pieces of uneven height, with gaps and rubble."""
    length = math.dist(a, b)
    if length < 0.5:
        return
    wall = Wall("ruin", None, a, b)
    pieces = max(1, int(length / 1.6))
    for i in range(pieces):
        if d.chance(0.15):
            x, y, _ = wall.point((i + 0.5) / pieces, 0, -thick / 2)
            stone_block(bm, layer, x, y, z, 1.1, d)
            continue
        h = height * d.between(0.25, 1.0)
        t0, t1 = i / pieces, (i + 1) / pieces
        add_box(bm, layer, wall.slab(t0, t1, -thick, 0.0), z, z + h, RUIN_STONE,
                MOSS if d.chance(0.35) else RUIN_DARK)  # fmt: skip
        if d.chance(0.25):
            wall.quad(bm, layer, t0 + 0.1 / pieces, t1 - 0.1 / pieces, z + h * 0.2, z + h,
                      0.03, IVY)  # fmt: skip


def ruin_arch(bm, layer, a, b, z: float, height: float, width: float, d: Decay) -> None:
    """An arch between two piers at a and b, of stepped voussoirs, sometimes broken."""
    for p in (a, b):
        w = width / 2
        pier = (p[0] - w, p[1] - w, p[0] + w, p[1] + w)
        add_box(bm, layer, pier, z, z + height * 0.6, RUIN_STONE, RUIN_STONE)
    span = math.dist(a, b) / 2
    cx, cy = (a[0] + b[0]) / 2, (a[1] + b[1]) / 2
    ux, uy = (b[0] - a[0]) / (2 * span), (b[1] - a[1]) / (2 * span)
    missing = int(d.between(0, 9)) if d.chance(0.5) else -1
    for k in range(9):
        if k in (missing, missing + 1):
            continue
        t0, t1 = math.pi * k / 9, math.pi * (k + 1) / 9
        p0 = (cx - ux * span * math.cos(t0), cy - uy * span * math.cos(t0),
              z + height * 0.6 + span * 0.9 * math.sin(t0))  # fmt: skip
        p1 = (cx - ux * span * math.cos(t1), cy - uy * span * math.cos(t1),
              z + height * 0.6 + span * 0.9 * math.sin(t1))  # fmt: skip
        add_beam(bm, layer, p0, p1, width * 0.9, RUIN_STONE)


def ruin_building(bm, layer, b, rect, base, colours, windows) -> None:
    """A ruin of the kind its plan names (docs/plan-format.md, "Styles"), overgrown."""
    kind = b["ruin"]
    d = Decay(b["decay"])
    x0, y0, x1, y1 = rect
    h = b["floor_height"] * MM
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    along_x = x1 - x0 >= y1 - y0
    if kind == "colonnade":
        add_box(bm, layer, rect, base, base + 0.5, RUIN_DARK, RUIN_STONE)
        n = max(3, int(((x1 - x0) if along_x else (y1 - y0)) / 3.2))
        tops = []
        for row in (0.2, 0.8):
            for i in range(n):
                t = (i + 0.5) / n
                x = x0 + (x1 - x0) * (t if along_x else row)
                y = y0 + (y1 - y0) * (row if along_x else t)
                if d.chance(0.2):
                    stone_block(bm, layer, x + d.between(-1.5, 1.5), y + d.between(-1.5, 1.5),
                                base + 0.5, 0.9, d)  # fmt: skip
                    tops.append(None)
                    continue
                full = d.chance(0.5)
                tall = h if full else h * d.between(0.2, 0.7)
                tops.append((x, y, ruin_column(bm, layer, x, y, base + 0.5, tall, 0.45, d)))
        for i in range(len(tops) - 1):
            p, q = tops[i], tops[i + 1]
            if p and q and abs(p[2] - q[2]) < 0.01 and d.chance(0.7):
                add_box(bm, layer, (min(p[0], q[0]) - 0.6, min(p[1], q[1]) - 0.6,
                                    max(p[0], q[0]) + 0.6, max(p[1], q[1]) + 0.6), p[2],
                        p[2] + 0.9, RUIN_STONE, MOSS if d.chance(0.4) else RUIN_STONE)  # fmt: skip
        return
    if kind in ("walls", "house"):
        corners = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
        if kind == "house":
            add_box(bm, layer, (x0 + 0.5, y0 + 0.5, x1 - 0.5, y1 - 0.5), base, base + 0.05,
                    MOSS, MOSS)  # fmt: skip
        for k in range(4):
            jagged_wall(bm, layer, corners[k], corners[(k + 1) % 4], base, h, 0.6, d)
        if kind == "house":
            add_prism(bm, layer, (cx, cy), base, base + h * 1.3, 0.25, 0.18, 6, TRUNK)
            add_blob(bm, layer, (cx, cy), base + h * 1.1, base + h * 1.1 + 4.0, 2.6, 7, LEAF[0])
        for _ in range(3):
            stone_block(bm, layer, d.between(x0, x1), d.between(y0, y1), base, 1.0, d)
        return
    if kind == "arch":
        a = (x0 + (x1 - x0) * 0.2, cy) if along_x else (cx, y0 + (y1 - y0) * 0.2)
        b2 = (x0 + (x1 - x0) * 0.8, cy) if along_x else (cx, y0 + (y1 - y0) * 0.8)
        ruin_arch(bm, layer, a, b2, base, h, 1.6, d)
        for _ in range(4):
            stone_block(bm, layer, d.between(x0, x1), d.between(y0, y1), base, 1.1, d)
        return
    if kind == "tower":
        r = min(x1 - x0, y1 - y0) / 2 - 0.6
        segments = 10
        for k in range(segments):
            a0, a1 = 2 * math.pi * k / segments, 2 * math.pi * (k + 1) / segments
            top = base + h * d.between(0.4, 1.0)
            p0 = (cx + r * math.cos(a0), cy + r * math.sin(a0))
            p1 = (cx + r * math.cos(a1), cy + r * math.sin(a1))
            q0 = (cx + (r - 0.8) * math.cos(a0), cy + (r - 0.8) * math.sin(a0))
            q1 = (cx + (r - 0.8) * math.cos(a1), cy + (r - 0.8) * math.sin(a1))
            if k == 0:
                continue  # the doorway
            add_slab(bm, layer, [q0, q1, p1, p0], base, top, RUIN_STONE,
                     MOSS if d.chance(0.3) else RUIN_DARK)  # fmt: skip
        for _ in range(3):
            a = d.between(0, 2 * math.pi)
            stone_block(bm, layer, cx + (r + 1.5) * math.cos(a), cy + (r + 1.5) * math.sin(a),
                        base, 1.0, d)  # fmt: skip
        return
    if kind == "terrace":
        steps = 3
        for k in range(steps):
            inset = k * min(x1 - x0, y1 - y0) * 0.12
            add_box(bm, layer, (x0 + inset, y0 + inset, x1 - inset, y1 - inset),
                    base + h * k / steps, base + h * (k + 1) / steps, RUIN_STONE,
                    MOSS if k == steps - 1 else RUIN_STONE)  # fmt: skip
        top = base + h
        inset = (steps - 1) * min(x1 - x0, y1 - y0) * 0.12
        for t in (0.3, 0.7):
            x = x0 + inset + (x1 - x0 - 2 * inset) * t
            ruin_column(bm, layer, x, cy, top, d.between(1.0, 4.0), 0.4, d)
        stair = (
            (cx - 1.4, y0 - 2.5, cx + 1.4, y0) if along_x else (x0 - 2.5, cy - 1.4, x0, cy + 1.4)
        )
        for k in range(4):
            z = base + h * (k + 1) / 4
            grow = 2.5 * (1 - k / 4)
            box = ((stair[0], stair[1] + 2.5 - grow, stair[2], stair[3]) if along_x
                   else (stair[0] + 2.5 - grow, stair[1], stair[2], stair[3]))  # fmt: skip
            add_box(bm, layer, box, base, z, RUIN_DARK, RUIN_STONE)
        return
    # pool: a broken basin with water.
    inner = (x0 + 1.0, y0 + 1.0, x1 - 1.0, y1 - 1.0)
    add_box(bm, layer, inner, base - 0.3, base + 0.1, WATER, WATER, GLOSS)
    corners = [
        (x0 + 0.4, y0 + 0.4),
        (x1 - 0.4, y0 + 0.4),
        (x1 - 0.4, y1 - 0.4),
        (x0 + 0.4, y1 - 0.4),
    ]
    for k in range(4):
        jagged_wall(bm, layer, corners[k], corners[(k + 1) % 4], base, 0.8, 0.6, d)


def lm_step_pyramid(bm, layer, c, h, p, lit):
    """A stepped pyramid with a central stair and a shrine on top, overgrown."""
    cx, cy = c
    d = Decay(int(h * 1000))
    tiers = 5
    base = 24.0
    for k in range(tiers):
        s = base / 2 * (1 - 0.16 * k)
        z0, z1 = GRASS + h * 0.8 * k / tiers, GRASS + h * 0.8 * (k + 1) / tiers
        add_box(bm, layer, (cx - s, cy - s, cx + s, cy + s), z0, z1, RUIN_STONE,
                MOSS if k % 2 else RUIN_STONE)  # fmt: skip
        for _ in range(2):
            a = d.between(0, 2 * math.pi)
            add_blob(bm, layer, (cx + s * math.cos(a) * 0.95, cy + s * math.sin(a) * 0.95), z1,
                     z1 + 1.6, 1.0, 6, LEAF[k % 4])  # fmt: skip
    for k in range(10):
        z = GRASS + h * 0.8 * (k + 1) / 10
        y = cy - base / 2 - 1.0 + (base / 2) * (1 - 0.16 * tiers) * 0 + k * 1.0
        add_box(bm, layer, (cx - 2.2, cy - base / 2 - 1.5, cx + 2.2, y), GRASS, z, RUIN_DARK,
                RUIN_STONE)  # fmt: skip
    top = GRASS + h * 0.8
    s = base / 2 * (1 - 0.16 * tiers) * 0.8
    add_box(bm, layer, (cx - s, cy - s, cx + s, cy + s), top, top + h * 0.2, RUIN_STONE,
            RUIN_DARK)  # fmt: skip
    Wall("shrine", None, (cx - s, cy - s), (cx + s, cy - s)).quad(
        bm, layer, 0.35, 0.65, top, top + h * 0.15, 0.05, DOOR
    )


def lm_waterfall_temple(bm, layer, c, h, p, lit):
    """A temple on a high platform with water pouring from its front into stepped pools."""
    cx, cy = c
    d = Decay(int(h * 997))
    plat = (cx - 14.0, cy - 2.0, cx + 14.0, cy + 14.0)
    add_box(bm, layer, plat, GRASS, GRASS + h * 0.45, RUIN_STONE, MOSS)
    top = GRASS + h * 0.45
    for i in range(6):
        x = cx - 11.0 + i * 4.4
        ruin_column(bm, layer, x, cy + 0.5, top, h * 0.5 * (1 if d.chance(0.7) else 0.5), 0.6, d)
    add_box(bm, layer, (cx - 13.0, cy + 2.0, cx + 13.0, cy + 12.0), top, top + h * 0.45,
            RUIN_STONE, RUIN_DARK)  # fmt: skip
    # The waterfall down the platform's front into three stepped pools.
    add_box(bm, layer, (cx - 2.0, cy - 2.4, cx + 2.0, cy - 2.0), GRASS + 0.6, top, WATER, WATER,
            GLOSS)  # fmt: skip
    for k, (w, depth, z) in enumerate(((5.0, 4.0, 1.2), (7.0, 4.0, 0.7), (9.0, 5.0, 0.3))):
        y0 = cy - 2.4 - sum((4.0, 4.0, 5.0)[: k + 1])
        y1 = y0 + depth
        add_box(bm, layer, (cx - w, y0, cx + w, y1), GRASS, GRASS + z, RUIN_STONE, RUIN_STONE)
        add_box(bm, layer, (cx - w + 0.5, y0 + 0.5, cx + w - 0.5, y1 - 0.5), GRASS + z - 0.2,
                GRASS + z - 0.05, WATER, WATER, GLOSS)  # fmt: skip
    for dx in (-17.0, 17.0):
        palm_at(bm, layer, (cx + dx, cy - 6.0), GRASS, 10.0)


def palm_at(bm, layer, at, z: float, height: float) -> None:
    """A palm standing at a point, for landmarks."""
    tmp = bmesh.new()
    tmp_layer = tmp.loops.layers.color.new(COLOUR_LAYER)
    palm(tmp, tmp_layer, height, 2.4)
    bmesh.ops.translate(tmp, verts=tmp.verts, vec=(at[0], at[1], z))
    mesh = bpy.data.meshes.new("palm_tmp")
    tmp.to_mesh(mesh)
    tmp.free()
    bm.from_mesh(mesh)
    bpy.data.meshes.remove(mesh)


def lm_ruined_arena(bm, layer, c, h, p, lit):
    """An amphitheatre more than half fallen: arcades of uneven height round an arena
    grown over with trees."""
    cx, cy = c
    d = Decay(int(h * 991))
    rx, ry, segments = 24.0, 18.0, 28
    add_prism(bm, layer, c, GRASS, GRASS + 0.1, 15.0, 15.0, 24, SAND)
    for k in range(segments):
        if d.chance(0.35):
            continue
        a0, a1 = 2 * math.pi * k / segments, 2 * math.pi * (k + 1) / segments
        top = GRASS + h * d.between(0.3, 1.0)
        p0 = (cx + rx * math.cos(a0), cy + ry * math.sin(a0))
        p1 = (cx + rx * math.cos(a1), cy + ry * math.sin(a1))
        q0 = (cx + rx * 0.82 * math.cos(a0), cy + ry * 0.82 * math.sin(a0))
        q1 = (cx + rx * 0.82 * math.cos(a1), cy + ry * 0.82 * math.sin(a1))
        add_slab(bm, layer, [q0, q1, p1, p0], GRASS, top, RUIN_STONE,
                 MOSS if d.chance(0.4) else RUIN_DARK)  # fmt: skip
    for k in range(5):
        a = 2 * math.pi * k / 5
        add_prism(bm, layer, (cx + 7 * math.cos(a), cy + 5 * math.sin(a)), GRASS, GRASS + 3.0,
                  0.25, 0.2, 6, TRUNK)  # fmt: skip
        add_blob(bm, layer, (cx + 7 * math.cos(a), cy + 5 * math.sin(a)), GRASS + 2.5,
                 GRASS + 6.5, 2.4, 7, LEAF[k % 4])  # fmt: skip


def lm_great_gate(bm, layer, c, h, p, lit):
    """A monumental gate standing alone: two massive pylons and a broad arch."""
    cx, cy = c
    d = Decay(int(h * 983))
    for dx in (-8.0, 8.0):
        add_box(bm, layer, (cx + dx - 3.0, cy - 3.0, cx + dx + 3.0, cy + 3.0), GRASS,
                GRASS + h * 0.7, RUIN_STONE, MOSS)  # fmt: skip
        Wall("pylon", None, (cx + dx - 3.0, cy - 3.0), (cx + dx + 3.0, cy - 3.0)).quad(
            bm, layer, 0.2, 0.5, GRASS + 2.0, GRASS + h * 0.6, 0.03, IVY
        )
    ruin_arch(bm, layer, (cx - 5.0, cy), (cx + 5.0, cy), GRASS, h, 3.0, d)
    for _ in range(5):
        stone_block(bm, layer, cx + d.between(-12, 12), cy + d.between(-8, -3), GRASS, 1.6, d)


def lm_broken_tower(bm, layer, c, h, p, lit):
    fake = {"ruin": "tower", "floor_height": h * 1000, "decay": int(h * 977)}
    ruin_building(bm, layer, fake, (c[0] - 4.0, c[1] - 4.0, c[0] + 4.0, c[1] + 4.0), GRASS,
                  None, None)  # fmt: skip


def lm_stone_circle(bm, layer, c, h, p, lit):
    """A ring of standing stones, some fallen, some joined by lintels."""
    d = Decay(int(h * 971))
    n = 10
    r = 6.0
    for k in range(n):
        a = 2 * math.pi * k / n
        x, y = c[0] + r * math.cos(a), c[1] + r * math.sin(a)
        if d.chance(0.2):
            stone_block(bm, layer, x, y, GRASS, 1.4, d)
            continue
        add_prism(bm, layer, (x, y), GRASS, GRASS + h * d.between(0.7, 1.0), 0.8, 0.6, 4,
                  RUIN_DARK, rotation=a)  # fmt: skip


def lm_broken_aqueduct(bm, layer, c, h, p, lit):
    """A few arches of an aqueduct still standing, the rest fallen."""
    cx, cy = c
    d = Decay(int(h * 967))
    for k in range(4):
        x = cx - 9.0 + k * 6.0
        if d.chance(0.25):
            stone_block(bm, layer, x, cy + d.between(-2, 2), GRASS, 1.5, d)
            continue
        add_box(bm, layer, (x - 0.8, cy - 1.0, x + 0.8, cy + 1.0), GRASS, GRASS + h, RUIN_STONE,
                RUIN_STONE)  # fmt: skip
        if k < 3 and d.chance(0.6):
            add_box(bm, layer, (x, cy - 1.0, x + 6.0, cy + 1.0), GRASS + h - 1.6, GRASS + h,
                    RUIN_STONE, MOSS)  # fmt: skip


# ------------------------------------------------------------------------ futuristic

FUT_WHITE = (0.96, 0.97, 0.98)
FUT_GLASS = (0.30, 0.62, 0.88)
FUT_DEEP = (0.16, 0.36, 0.70)
LIME = (0.56, 0.84, 0.26)
MAGENTA = (0.86, 0.22, 0.78)
VIOLET = (0.56, 0.36, 0.86)
DEEP_VIOLET = (0.40, 0.20, 0.70)


def glass_band(bm, layer, centre, z0, z1, r0, r1, segments=16, glass=FUT_GLASS) -> None:
    """A glass drum with a thin white rim on top."""
    add_prism(bm, layer, centre, z0, z1, r0, r1, segments, glass, cap=False)
    add_prism(bm, layer, centre, z1 - 0.15, z1, r1 + 0.1, r1 + 0.1, segments, FUT_WHITE)


def ribs(bm, layer, centre, z0, z1, r0, r1, count: int = 8) -> None:
    """White ribs up a drum or cone, like a glass shell's frame."""
    for k in range(count):
        a = 2 * math.pi * k / count
        add_beam(bm, layer, (centre[0] + r0 * math.cos(a), centre[1] + r0 * math.sin(a), z0),
                 (centre[0] + r1 * math.cos(a), centre[1] + r1 * math.sin(a), z1), 0.18,
                 FUT_WHITE)  # fmt: skip


def future_tower(bm, layer, b, rect, base, colours, windows) -> None:
    """A tower of the shape its plan names (docs/plan-format.md, "Styles")."""
    kind = b["futur"]
    x0, y0, x1, y1 = rect
    c, half = ((x0 + x1) / 2, (y0 + y1) / 2), (x1 - x0) / 2
    h = b["floors"] * b["floor_height"] * MM
    top = base + h
    accent = MAGENTA
    # One tower in three is clad in violet glass; every tower stands on a magenta plinth.
    violet = b["colour"] % 3 == 0
    glass, deep = (VIOLET, DEEP_VIOLET) if violet else (FUT_GLASS, FUT_DEEP)
    add_prism(bm, layer, c, base, base + 0.3, half + 1.0, half + 1.0, 20, FUT_WHITE)
    add_prism(bm, layer, c, base + 0.3, base + 1.2, half + 0.6, half + 0.5, 20, MAGENTA)
    if kind == "needle":
        add_prism(bm, layer, c, base, top, half * 0.3, half * 0.18, 12, FUT_WHITE)
        for share, r, colour in ((0.45, 0.9, LIME), (0.7, 0.75, glass), (0.88, 0.55, LIME)):
            z = base + h * share
            add_prism(bm, layer, c, z, z + 1.6, half * r * 0.7, half * r, 12, colour)
            add_prism(bm, layer, c, z + 1.6, z + 2.6, half * r, half * r * 0.6, 12, colour)
        spire(bm, layer, c, top, h * 0.18, 0.4, FUT_WHITE)
    elif kind == "cone":
        foot = base + h * 0.35
        add_prism(bm, layer, c, base, foot, half, half * 0.32, 20, FUT_WHITE)
        for k in range(8):
            z0 = foot + (top - foot) * k / 8
            glass_band(bm, layer, c, z0, z0 + (top - foot) / 8, half * 0.3, half * 0.28)
        add_prism(bm, layer, c, top, top + 3.0, half * 0.3, half * 0.1, 12, FUT_WHITE)
        spire(bm, layer, c, top + 3.0, h * 0.12, 0.3, FUT_WHITE)
    elif kind == "drop":
        stem = base + h * 0.15
        add_prism(bm, layer, c, base, stem, half * 0.45, half * 0.35, 12, FUT_WHITE)
        steps = 10
        for k in range(steps):
            t0, t1 = k / steps, (k + 1) / steps
            r0 = half * (0.4 + 0.6 * math.sin(math.pi * min(0.6, t0) / 1.2))
            r1 = half * (0.4 + 0.6 * math.sin(math.pi * min(0.6, t1) / 1.2))
            if t0 > 0.5:
                r0 = half * math.cos(math.pi * (t0 - 0.5))
                r1 = half * math.cos(math.pi * (t1 - 0.5)) if t1 < 1 else half * 0.05
            z0, z1 = stem + (top - stem) * t0, stem + (top - stem) * t1
            add_prism(bm, layer, c, z0, z1, r0, r1, 16, glass, cap=k == steps - 1)
        ribs(bm, layer, c, stem, top - 1.0, half * 0.4, half * 0.2, 10)
    elif kind == "pyramid":

        def taper(t):
            return square(half * (1 - 0.85 * t))

        z = shaft(bm, layer, b, c, base, b["floors"], taper, colours, windows)
        spire(bm, layer, c, z, h * 0.1, 0.3, FUT_WHITE)
    elif kind == "pagoda":
        tiers = 9
        for k in range(tiers):
            r = half * (1.0 - 0.75 * k / tiers)
            z0 = base + h * k / tiers
            z1 = base + h * (k + 1) / tiers
            add_prism(bm, layer, c, z0, z1 - 0.8, r * 0.7, r * 0.7, 8, glass, cap=False)
            add_prism(bm, layer, c, z1 - 0.8, z1, r, r * 0.8, 8, FUT_WHITE,
                      rotation=math.pi / 8 * (k % 2))  # fmt: skip
        spire(bm, layer, c, top, h * 0.1, 0.3, FUT_WHITE)
    elif kind == "organ":
        r = half * 0.32
        pipes = ((0.0, 0.0, 1.0), (r * 1.6, 0.0, 0.8), (-r * 1.4, r * 0.9, 0.7),
                 (-r * 0.6, -r * 1.5, 0.85), (r * 1.0, r * 1.5, 0.6))  # fmt: skip
        for k_pipe, (dx, dy, share) in enumerate(pipes):
            p = (c[0] + dx, c[1] + dy)
            z1 = base + h * share
            glass_band(bm, layer, p, base, z1, r, r, 12, deep if k_pipe % 2 else glass)
            for k in range(1, 6):
                z = base + (z1 - base) * k / 6
                add_prism(bm, layer, p, z, z + 0.25, r + 0.05, r + 0.05, 12, FUT_WHITE, cap=False)
            add_prism(bm, layer, p, z1, z1 + r * 2.4, r, 0.0, 12, FUT_WHITE)
    elif kind == "twist":
        steps = b["floors"] // 2
        for k in range(steps):
            z0 = base + h * k / steps
            z1 = base + h * (k + 1) / steps
            add_prism(bm, layer, c, z0, z1 - 0.3, half * 0.85, half * 0.85, 4, glass,
                      rotation=k * 0.12, cap=False)  # fmt: skip
            add_prism(bm, layer, c, z1 - 0.3, z1, half * 0.9, half * 0.9, 4,
                      MAGENTA if k % 4 == 0 else FUT_WHITE, rotation=k * 0.12)  # fmt: skip
    elif kind == "blade":
        w = half * 0.35
        add_box(bm, layer, (c[0] - half, c[1] - w, c[0] + half, c[1] + w), base, top, glass,
                FUT_WHITE)  # fmt: skip
        for x in (c[0] - half, c[0] + half):
            add_box(bm, layer, (x - 0.5, c[1] - w - 0.3, x + 0.5, c[1] + w + 0.3), base,
                    top + 4.0, FUT_WHITE, FUT_WHITE)  # fmt: skip
        ring_band(bm, layer, c, half * 1.1, base + h * 0.72, base + h * 0.72 + 0.8, accent)
        ring_band(bm, layer, c, half * 1.1, base + h * 0.72 + 0.8, base + h * 0.72 + 0.81,
                  FUT_WHITE)  # fmt: skip
    elif kind == "helix":
        add_prism(bm, layer, c, base, top, half, half * 0.12, 16, glass)
        turns, steps = 2.5, 40
        for k in range(steps):
            t0, t1 = k / steps, (k + 1) / steps
            a0, a1 = 2 * math.pi * turns * t0, 2 * math.pi * turns * t1
            r0, r1 = half * (1.05 - 0.9 * t0), half * (1.05 - 0.9 * t1)
            add_beam(bm, layer, (c[0] + r0 * math.cos(a0), c[1] + r0 * math.sin(a0), base + h * t0),
                     (c[0] + r1 * math.cos(a1), c[1] + r1 * math.sin(a1), base + h * t1), 0.5,
                     FUT_WHITE)  # fmt: skip
        for share in (0.4, 0.75):
            r = half * (1.05 - 0.9 * share) + 1.0
            ring_band(bm, layer, c, r, base + h * share, base + h * share + 0.6, accent)
    else:  # mushroom
        stem = base + h * 0.72
        add_prism(bm, layer, c, base, stem, half * 0.35, half * 0.28, 8, FUT_WHITE)
        for k in range(6):
            z = base + (stem - base) * k / 6
            add_prism(bm, layer, c, z, z + 1.0, half * 0.36, half * 0.36, 8, glass, cap=False)
        add_prism(bm, layer, c, stem, stem + h * 0.08, half * 0.3, half, 8, FUT_WHITE)
        add_prism(bm, layer, c, stem + h * 0.08, top - h * 0.04, half, half, 8, glass,
                  cap=False)  # fmt: skip
        add_prism(bm, layer, c, top - h * 0.04, top, half, half * 0.7, 8, FUT_WHITE)


def future_low(bm, layer, b, rect, base, colours, windows) -> None:
    """A glass cube with white triangle ribs, a dome, or a low white block with dark bands
    and solar panels."""
    kind = b["futur"]
    x0, y0, x1, y1 = rect
    h = b["floors"] * b["floor_height"] * MM
    top = base + h
    if kind == "cube":
        add_box(bm, layer, rect, base, top, FUT_GLASS, FUT_GLASS)
        for w in walls(rect):
            n = max(1, round(w.length / 5.0))
            for i in range(n):
                t0, t1 = i / n, (i + 1) / n
                for (ta, za), (tb, zb) in (((t0, base), (t1, top)), ((t1, base), (t0, top))):
                    add_beam(bm, layer, w.point(ta, za, 0.05), w.point(tb, zb, 0.05), 0.2,
                             FUT_WHITE)  # fmt: skip
        add_ring(bm, layer, rect, top - 0.4, top, 0.25, MAGENTA, MAGENTA)
        add_box(bm, layer, (x0 + 0.4, y0 + 0.4, x1 - 0.4, y1 - 0.4), top, top + 0.1, FUT_WHITE,
                FUT_WHITE)  # fmt: skip
        return
    if kind == "dome":
        c = ((x0 + x1) / 2, (y0 + y1) / 2)
        r = (x1 - x0) / 2 - 0.5
        add_prism(bm, layer, c, base, base + 1.2, r, r, 20, FUT_WHITE)
        steps = 6
        for k in range(steps):
            a0, a1 = math.pi / 2 * k / steps, math.pi / 2 * (k + 1) / steps
            add_prism(bm, layer, c, base + 1.2 + r * 0.8 * math.sin(a0),
                      base + 1.2 + r * 0.8 * math.sin(a1), r * math.cos(a0), r * math.cos(a1),
                      20, (VIOLET if b["colour"] % 2 else FUT_GLASS) if k % 2 else FUT_DEEP,
                      cap=k == steps - 1)  # fmt: skip
        ribs(bm, layer, c, base + 1.2, base + 1.2 + r * 0.8, r, 0.3, 8)
        return
    add_box(bm, layer, rect, base, top, FUT_WHITE, FUT_WHITE)
    floor_h = b["floor_height"] * MM
    for f in range(b["floors"]):
        z = base + f * floor_h
        add_ring(bm, layer, rect, z + 1.0, z + floor_h - 0.6, 0.03, (0.18, 0.20, 0.26),
                 (0.18, 0.20, 0.26))  # fmt: skip
    yy = y0 + 1.2
    while yy < y1 - 2.0:
        add_face(bm, layer, ((x0 + 1.0, yy, top + 0.4), (x1 - 1.0, yy, top + 0.4),
                             (x1 - 1.0, yy + 1.6, top + 1.4), (x0 + 1.0, yy + 1.6, top + 1.4)),
                 PANEL)  # fmt: skip
        yy += 2.4


def future_building(bm, layer, b, rect, base, colours, windows) -> None:
    if b["futur"] in ("cube", "dome", "block"):
        future_low(bm, layer, b, rect, base, colours, windows)
    else:
        future_tower(bm, layer, b, rect, base, colours, windows)


def lm_space_needle(bm, layer, c, h, p, lit):
    """A space needle: three curved legs up to a saucer, and a spire."""
    cx, cy = c
    disc = GRASS + h * 0.75
    for k in range(3):
        a = 2 * math.pi * k / 3
        foot = (cx + 7.0 * math.cos(a), cy + 7.0 * math.sin(a), GRASS)
        waist = (cx + 1.6 * math.cos(a), cy + 1.6 * math.sin(a), GRASS + h * 0.45)
        head = (cx + 3.0 * math.cos(a), cy + 3.0 * math.sin(a), disc)
        add_beam(bm, layer, foot, waist, 1.0, FUT_WHITE)
        add_beam(bm, layer, waist, head, 0.9, FUT_WHITE)
    add_prism(bm, layer, c, disc, disc + 2.0, 4.0, 9.0, 20, FUT_WHITE)
    add_prism(bm, layer, c, disc + 2.0, disc + 4.0, 9.0, 8.0, 20, FUT_GLASS, cap=False)
    add_prism(bm, layer, c, disc + 4.0, disc + 5.0, 8.0, 3.0, 20, FUT_WHITE)
    spire(bm, layer, c, disc + 5.0, h * 0.2, 0.4, FUT_WHITE)
    if lit:
        add_prism(bm, layer, c, disc + 3.9, disc + 4.0, 8.1, 8.1, 20, (0.6, 0.9, 1.0), EMISSIVE)


def lm_sphere(bm, layer, c, h, p, lit):
    """A glass sphere on a white cradle."""
    r = h * 0.45
    z = GRASS + h * 0.5
    add_prism(bm, layer, c, GRASS, GRASS + h * 0.12, r * 0.6, r * 0.4, 12, FUT_WHITE)
    steps = 10
    for k in range(steps):
        a0 = -math.pi / 2 + math.pi * k / steps
        a1 = -math.pi / 2 + math.pi * (k + 1) / steps
        add_prism(bm, layer, c, z + r * math.sin(a0), z + r * math.sin(a1), r * math.cos(a0),
                  r * math.cos(a1), 20, FUT_GLASS if k % 2 else FUT_DEEP,
                  cap=k == steps - 1)  # fmt: skip
    for share in (-0.3, 0.0, 0.3):
        rr = r * math.cos(math.asin(share)) + 0.2
        ring_band(bm, layer, c, rr, z + r * share - 0.2, z + r * share + 0.2, FUT_WHITE)


def lm_sculpture_fountain(bm, layer, c, h, p, lit):
    """A sculpture fountain: rings of water round a cluster of white spires."""
    for r, z in ((14.0, 0.4), (10.0, 0.7), (6.0, 1.0)):
        add_prism(bm, layer, c, GRASS, GRASS + z, r, r, 24, FUT_WHITE)
        add_prism(bm, layer, c, GRASS + z - 0.05, GRASS + z, r - 0.8, r - 0.8, 24, WATER, GLOSS)
    for k in range(7):
        a = 2 * math.pi * k / 7
        d = 0.0 if k == 0 else 3.0
        spot = (c[0] + d * math.cos(a), c[1] + d * math.sin(a))
        tall = h * (1.0 if k == 0 else 0.45 + 0.08 * (k % 3))
        add_prism(bm, layer, spot, GRASS + 1.0, GRASS + 1.0 + tall, 0.9, 0.05, 6, FUT_WHITE)
    for k in range(10):
        a = 2 * math.pi * k / 10
        add_beam(bm, layer, (c[0] + 7.0 * math.cos(a), c[1] + 7.0 * math.sin(a), GRASS + 0.7),
                 (c[0] + 9.5 * math.cos(a), c[1] + 9.5 * math.sin(a), GRASS + 3.0), 0.3,
                 FUT_WHITE)  # fmt: skip


def lm_sky_arch(bm, layer, c, h, p, lit):
    """A sky arch: a white parabola springing from two feet, with a glass gallery on top."""
    cx, cy = c
    span = 22.0
    steps = 16
    pts = []
    for k in range(steps + 1):
        t = k / steps
        x = cx - span + 2 * span * t
        pts.append((x, cy, GRASS + h * (1 - (2 * t - 1) ** 2)))
    for a, b in zip(pts, pts[1:], strict=False):
        add_beam(bm, layer, a, b, 2.2, FUT_WHITE)
    add_box(bm, layer, (cx - 3.0, cy - 2.0, cx + 3.0, cy + 2.0), GRASS + h - 1.0, GRASS + h + 1.5,
            FUT_GLASS, FUT_WHITE)  # fmt: skip


def lm_spaceport(bm, layer, c, h, p, lit):
    """A spaceport pad with a parked shuttle."""
    add_prism(bm, layer, c, GRASS, GRASS + 0.6, 10.0, 10.0, 24, FUT_WHITE)
    add_prism(bm, layer, c, GRASS + 0.6, GRASS + 0.65, 8.5, 8.5, 24, (0.30, 0.32, 0.36))
    shuttle(bm, layer, (c[0], c[1], GRASS + 1.6), 9.0)


def lm_solar_field(bm, layer, c, h, p, lit):
    """Rows of tilted solar panels."""
    cx, cy = c
    for k in range(6):
        y = cy - 9.0 + k * 3.4
        add_face(bm, layer, ((cx - 9.0, y, GRASS + 0.6), (cx + 9.0, y, GRASS + 0.6),
                             (cx + 9.0, y + 2.0, GRASS + 1.8), (cx - 9.0, y + 2.0, GRASS + 1.8)),
                 PANEL)  # fmt: skip


def lm_radar(bm, layer, c, h, p, lit):
    """A radar: a white dish tilted on a lattice mast."""
    add_prism(bm, layer, c, GRASS, GRASS + h * 0.7, 1.2, 0.6, 8, FUT_WHITE)
    z = GRASS + h * 0.7
    add_prism(bm, layer, (c[0] + 1.0, c[1]), z, z + h * 0.3, 0.5, 5.0, 16, FUT_WHITE, cap=False)
    spire(bm, layer, (c[0] + 1.0, c[1]), z, h * 0.35, 0.15, STEEL)


def shuttle(bm, layer, at, length: float) -> None:
    """A delta-winged shuttle along +x."""
    x, y, z = at
    add_tube(bm, layer, (x - length / 2, y, z), (x + length / 2, y, z), length * 0.09,
             FUT_WHITE, 8)  # fmt: skip
    add_prism(bm, layer, (x + length / 2, y), z - length * 0.09, z + length * 0.09,
              length * 0.09, 0.0, 8, FUT_WHITE)  # fmt: skip
    for side in (-1, 1):
        wing = ((x - length / 2, y, z), (x + length * 0.1, y, z),
                (x - length / 2, y + side * length * 0.45, z - 0.1))  # fmt: skip
        add_face(bm, layer, wing, FUT_WHITE)
        add_face(bm, layer, wing[::-1], FUT_WHITE)
    add_box(bm, layer, (x + length * 0.15, y - length * 0.06, x + length * 0.35, y + length * 0.06),
            z + length * 0.05, z + length * 0.11, FUT_GLASS, FUT_GLASS)  # fmt: skip


def shuttles(plan, framing) -> None:
    """A few flying shuttles over the city. Render only, from the root through Dice."""
    dice = Dice(int(plan["root"][40:48], 16))
    camera = bpy.context.scene.camera.matrix_world
    scale = framing.scale
    bm, layer = new_bmesh()
    for _ in range(3 + int(dice.unit() * 3)):
        u, v = dice.between(0.15, 0.85), dice.between(0.55, 0.85)
        p = camera @ Vector(((u - 0.5) * scale, (v - 0.5) * scale * ASPECT,
                             -(framing.focus - 0.05 * scale)))  # fmt: skip
        shuttle(bm, layer, (p.x, p.y, p.z), scale * 0.025)
    sky = bpy.data.collections.new("shuttles")
    bpy.context.scene.collection.children.link(sky)
    new_object("shuttles", bm, (vertex_colour_material("city_shuttles"),), sky)


# ------------------------------------------------------------------------- solarpunk

LEAF = ((0.24, 0.58, 0.18), (0.32, 0.66, 0.22), (0.18, 0.48, 0.16), (0.40, 0.70, 0.26))
SOLAR_WHITE = (0.94, 0.95, 0.93)
SOLAR_GLASS = (0.34, 0.62, 0.66)
PANEL = (0.14, 0.20, 0.34)
JACARANDA = (0.62, 0.46, 0.86)


def leaf(seed: int, k: int):
    return LEAF[mix32(seed, k) % len(LEAF)]


def shrub(bm, layer, x: float, y: float, z: float, size: float, colour) -> None:
    add_blob(bm, layer, (x, y), z, z + size * 1.3, size, 6, colour)


def vine(bm, layer, wall: Wall, t: float, z0: float, z1: float, colour) -> None:
    """A strip of climbers hanging down a wall."""
    h = 0.6 / wall.length
    wall.quad(bm, layer, t - h, t + h, z0, z1, 0.09, colour)


def roof_garden(bm, layer, b, rect, z: float) -> None:
    """The roof of a green building: a garden with trees, a glass greenhouse, tilted solar
    panels or small vertical-axis wind turbines, as its plan names."""
    x0, y0, x1, y1 = rect
    seed = b["lit_seed"]
    kind = b.get("green_roof", "garden")
    add_ring(bm, layer, (x0 + 0.3, y0 + 0.3, x1 - 0.3, y1 - 0.3), z, z + 0.9, 0.3, SOLAR_WHITE,
             SOLAR_WHITE)  # fmt: skip
    if kind == "garden" or kind == "turbines":
        add_box(bm, layer, (x0 + 0.8, y0 + 0.8, x1 - 0.8, y1 - 0.8), z, z + 0.3, SOIL,
                GRASS_BY_SEASON["summer"])  # fmt: skip
        count = max(2, int((x1 - x0) * (y1 - y0) / 30))
        for k in range(min(count, 10)):
            x = x0 + 1.5 + (x1 - x0 - 3.0) * (mix32(seed, 10 + k) % 1000) / 1000
            y = y0 + 1.5 + (y1 - y0 - 3.0) * (mix32(seed, 20 + k) % 1000) / 1000
            shrub(bm, layer, x, y, z + 0.3, 0.8 + 0.4 * (k % 3), leaf(seed, k))
    if kind == "greenhouse":
        g = (x0 + 1.2, y0 + 1.2, x1 - 1.2, (y0 + y1) / 2)
        add_box(bm, layer, g, z, z + 2.6, SOLAR_GLASS, SOLAR_GLASS)
        add_gable(bm, layer, g, z + 2.6, 1.2, SOLAR_GLASS, SOLAR_GLASS, 0.1)
        add_box(bm, layer, (x0 + 1.2, (y0 + y1) / 2 + 0.6, x1 - 1.2, y1 - 1.2), z, z + 0.4, SOIL,
                LEAF[0])  # fmt: skip
    if kind == "solar":
        y = y0 + 1.2
        while y < y1 - 2.0:
            add_face(bm, layer, ((x0 + 1.0, y, z + 0.4), (x1 - 1.0, y, z + 0.4),
                                 (x1 - 1.0, y + 1.6, z + 1.4), (x0 + 1.0, y + 1.6, z + 1.4)),
                     PANEL)  # fmt: skip
            y += 2.4
    if kind == "turbines":
        for k in range(2):
            x = x0 + (x1 - x0) * (0.3 + 0.4 * k)
            y = (y0 + y1) / 2
            add_prism(bm, layer, (x, y), z + 0.3, z + 4.0, 0.08, 0.08, 6, STEEL)
            add_prism(bm, layer, (x, y), z + 2.5, z + 4.5, 0.7, 0.7, 6, SOLAR_WHITE, cap=False)


def green_tower(bm, layer, b, rect, base, colours, windows) -> None:
    """A solarpunk tower of the shape its plan names: a vertical forest of staggered
    planted balconies, glass rings wrapped in hedges, stacked glass pebbles, waving
    terraces, or white modules with trees growing out of them."""
    kind = b["solar"]
    x0, y0, x1, y1 = rect
    centre, half = ((x0 + x1) / 2, (y0 + y1) / 2), (x1 - x0) / 2
    floors, floor_h = b["floors"], b["floor_height"] * MM
    seed = b["lit_seed"]
    top = base + floors * floor_h
    glass = SOLAR_GLASS
    if kind == "forest":
        core = (x0 + 1.5, y0 + 1.5, x1 - 1.5, y1 - 1.5)
        add_box(bm, layer, core, base, top, (0.66, 0.68, 0.68), SOLAR_WHITE)
        for f in range(1, floors):
            z = base + f * floor_h
            for k, w in enumerate(walls(core)):
                t0 = 0.05 + 0.45 * ((f + k) % 2)
                add_box(bm, layer, w.slab(t0, t0 + 0.5, 0.0, 2.4), z - 0.35, z, SOLAR_WHITE,
                        SOLAR_WHITE)  # fmt: skip
                for j, t in enumerate((t0 + 0.12, t0 + 0.38)):
                    x, y, _ = w.point(t, 0, 1.4)
                    shrub(
                        bm, layer, x, y, z, 0.8 + 0.3 * ((f + j) % 3), leaf(seed, f * 8 + k * 2 + j)
                    )
        roof_garden(bm, layer, b, core, top)
        return
    if kind == "rings":
        z = base
        f = 0
        while f < floors:
            z0, z1 = base + f * floor_h, base + (f + 1) * floor_h
            add_prism(bm, layer, centre, z0, z1, half * 0.8, half * 0.8, 16, glass, cap=False)
            add_prism(bm, layer, centre, z1 - 0.2, z1, half * 0.92, half * 0.92, 20, SOLAR_WHITE)
            add_prism(bm, layer, centre, z1, z1 + 0.6, half * 0.9, half * 0.88, 20,
                      leaf(seed, f), cap=False)  # fmt: skip
            f += 1
        add_prism(bm, layer, centre, top, top + 0.3, half * 0.85, half * 0.85, 20, SOLAR_WHITE)
        shrub(bm, layer, centre[0], centre[1], top + 0.3, half * 0.45, leaf(seed, 99))
        return
    if kind == "pebbles":
        z = base
        k = 0
        while z < top:
            r = half * (0.75 + 0.2 * ((mix32(seed, k) % 100) / 100))
            dx = half * 0.15 * ((mix32(seed, k + 50) % 3) - 1)
            dy = half * 0.15 * ((mix32(seed, k + 70) % 3) - 1)
            c = (centre[0] + dx, centre[1] + dy)
            h = floor_h * 2
            add_prism(bm, layer, c, z, z + h * 0.45, r * 0.8, r, 14, glass, cap=False)
            add_prism(bm, layer, c, z + h * 0.45, z + h * 0.55, r + 0.15, r + 0.15, 14, SOLAR_WHITE)
            add_prism(bm, layer, c, z + h * 0.55, z + h, r, r * 0.8, 14, glass)
            add_prism(bm, layer, c, z + h, z + h + 0.3, r * 0.78, r * 0.7, 14, leaf(seed, k))
            for j in range(3):
                a = 2 * math.pi * j / 3 + k
                shrub(bm, layer, c[0] + r * 0.5 * math.cos(a), c[1] + r * 0.5 * math.sin(a),
                      z + h + 0.3, 0.9, leaf(seed, k * 3 + j))  # fmt: skip
            z += h
            k += 1
        return
    if kind == "waves":
        for f in range(floors):
            z0 = base + f * floor_h
            r = half * (0.78 + 0.12 * math.sin(f * 0.6 + seed % 7))
            add_prism(bm, layer, centre, z0, z0 + floor_h, r * 0.85, r * 0.85, 18, glass, cap=False)
            add_prism(bm, layer, centre, z0 + floor_h - 0.25, z0 + floor_h, r, r, 18, SOLAR_WHITE)
            if f % 2 == 1:
                add_prism(bm, layer, centre, z0 + floor_h, z0 + floor_h + 0.7, r * 0.98, r * 0.9,
                          18, leaf(seed, f), cap=False)  # fmt: skip
        crown = half * 0.6
        roof_rect = (centre[0] - crown, centre[1] - crown, centre[0] + crown, centre[1] + crown)
        roof_garden(bm, layer, b, roof_rect, top)
        return
    # modules: white panels with dark bands, trees growing out of cut-outs.
    add_box(bm, layer, rect, base, top, SOLAR_WHITE, SOLAR_WHITE)
    for f in range(1, floors, 3):
        add_ring(bm, layer, rect, base + f * floor_h, base + f * floor_h + 0.4, 0.05,
                 (0.30, 0.32, 0.34), (0.30, 0.32, 0.34))  # fmt: skip
    for w in walls(rect):
        for f in range(0, floors, 2):
            z = base + f * floor_h + 1.0
            w.quad(bm, layer, 0.15, 0.85, z, z + floor_h * 0.5, 0.04, glass)
        for k in range(3):
            if mix32(seed, k + len(w.name)) % 2:
                continue
            z = base + (floors * (k + 1) // 4) * floor_h
            x, y, _ = w.point(0.3 + 0.2 * k, 0, 1.2)
            add_box(bm, layer, w.slab(0.2 + 0.2 * k, 0.4 + 0.2 * k, 0.0, 2.4), z - 0.3, z,
                    SOLAR_WHITE, SOLAR_WHITE)  # fmt: skip
            shrub(bm, layer, x, y, z, 1.4, leaf(seed, k + 30))
    roof_garden(bm, layer, b, rect, top)


def condo(bm, layer, b, rect, base, colours, windows) -> None:
    """A low condominium: bands of windows between white slabs with planters along them,
    climbers down some walls, and its roof garden, greenhouse or solar panels."""
    floors, floor_h = b["floors"], b["floor_height"] * MM
    top = base + floors * floor_h
    seed = b["lit_seed"]
    add_box(bm, layer, rect, base, top, colours["wall"], SOLAR_WHITE)
    for f in range(floors):
        z = base + f * floor_h
        for w in walls(rect):
            lit = windows.next_is_lit()
            w.quad(bm, layer, 0.06, 0.94, z + 0.9, z + floor_h - 0.5, 0.04,
                   LIT_WINDOW if lit else SOLAR_GLASS, EMISSIVE if lit else BASE)  # fmt: skip
        if f:
            add_ring(bm, layer, rect, z - 0.2, z + 0.1, 0.6, SOLAR_WHITE, SOLAR_WHITE)
            add_ring(bm, layer, (rect[0] - 0.3, rect[1] - 0.3, rect[2] + 0.3, rect[3] + 0.3),
                     z + 0.1, z + 0.5, 0.25, leaf(seed, f), leaf(seed, f))  # fmt: skip
    if b.get("vines"):
        for k, w in enumerate(walls(rect)):
            for i in range(max(1, int(w.length / 6))):
                if mix32(seed, 40 + k * 10 + i) % 2:
                    continue
                t = (i + 0.5) / max(1, int(w.length / 6))
                drop = floor_h * (1 + mix32(seed, 60 + i) % max(1, floors - 1))
                vine(bm, layer, w, t, top - drop, top, leaf(seed, i))
    roof_garden(bm, layer, b, rect, top)


def solar_building(bm, layer, b, rect, base, colours, windows) -> None:
    if b["solar"] == "condo":
        condo(bm, layer, b, rect, base, colours, windows)
    else:
        green_tower(bm, layer, b, rect, base, colours, windows)
    building_water(bm, layer, b, rect, base)


FALL = (0.55, 0.80, 0.92)
FOAM_WHITE = (0.90, 0.96, 0.98)


def building_water(bm, layer, b, rect, base: float) -> None:
    """A waterfall down a building's longest street wall into a basin at its foot, or a
    pool set into its roof, as its plan names."""
    kind = b.get("water", "none")
    if kind == "none":
        return
    top = base + b["tiers"][0]["z"][1] * MM
    x0, y0, x1, y1 = rect
    if kind == "pool":
        if b["solar"] in ("rings", "waves", "pebbles"):
            return
        w, d = x1 - x0, y1 - y0
        pool = (x0 + w * 0.25, y0 + d * 0.55, x1 - w * 0.25, y1 - d * 0.12)
        add_box(bm, layer, (pool[0] - 0.4, pool[1] - 0.4, pool[2] + 0.4, pool[3] + 0.4), top,
                top + 0.55, SOLAR_WHITE, SOLAR_WHITE)  # fmt: skip
        add_box(bm, layer, pool, top + 0.5, top + 0.58, WATER, WATER, GLOSS)
        return
    front = b["fronts"][0] if b["fronts"] else "s"
    wall = next(w for w in walls(rect) if w.name == front)
    t0, t1 = 0.4, 0.4 + min(0.25, 3.0 / wall.length)
    wall.quad(bm, layer, t0, t1, base + 1.0, top - 0.3, 0.25, FALL, GLOSS)
    z = base + 1.0
    while z < top - 1.0:
        wall.quad(bm, layer, t0, t1, z, z + 0.15, 0.28, FOAM_WHITE)
        z += 3.7
    basin = wall.slab(t0 - 0.05, t1 + 0.05, 0.2, 2.6)
    add_box(bm, layer, basin, base, base + 0.6, SOLAR_WHITE, SOLAR_WHITE)
    inner = wall.slab(t0, t1, 0.4, 2.4)
    add_box(bm, layer, inner, base + 0.55, base + 0.62, WATER, WATER, GLOSS)


def water_plaza(ground, ground_layer, bm, layer, lot) -> None:
    """A paved plaza with round pools set in white rims, a raised round bed of jacaranda
    at each pool's side and curved benches."""
    add_slab(ground, ground_layer, poly_m(lot["polygon"], 0.3), CURB, CURB + 0.05, PLAZA_RING,
             PLAZA)  # fmt: skip
    z = CURB + 0.05
    for k, (x, y, r) in enumerate(lot["pools"]):
        c = (x * MM, y * MM)
        rr = r * MM
        add_prism(bm, layer, c, z, z + 0.45, rr + 0.4, rr + 0.4, 24, SOLAR_WHITE)
        add_prism(bm, layer, c, z, z + 0.4, rr, rr, 24, WATER, GLOSS)
        bed = (c[0] + rr * 0.8, c[1] - rr * 0.8)
        add_prism(bm, layer, bed, z, z + 0.6, 1.6, 1.6, 12, SOLAR_WHITE)
        add_prism(bm, layer, bed, z + 0.6, z + 2.6, 0.18, 0.14, 6, TRUNK)
        add_blob(bm, layer, bed, z + 2.2, z + 4.4, 2.0, 7, JACARANDA if k % 2 == 0 else LEAF[1])
    if not lot["pools"]:
        x, y = (v * MM for v in lot["feature"]["point"])
        add_prism(bm, layer, (x, y), z, z + 0.45, 3.0, 3.0, 24, SOLAR_WHITE)
        add_prism(bm, layer, (x, y), z, z + 0.4, 2.6, 2.6, 24, WATER, GLOSS)


def lm_supertrees(bm, layer, c, h, p, lit):
    """A grove of supertrees: steel trunks wrapped in climbers, each crowned by an open
    lattice canopy, two of them joined by a yellow skywalk."""
    cx, cy = c
    spots = ((0.0, 0.0, 1.0), (-11.0, 6.0, 0.75), (10.0, 7.0, 0.8), (-6.0, -10.0, 0.65),
             (8.0, -9.0, 0.7))  # fmt: skip
    trunk = (0.55, 0.18, 0.32)
    for dx, dy, s in spots:
        x, y = cx + dx, cy + dy
        top = GRASS + h * s
        add_prism(bm, layer, (x, y), GRASS, GRASS + 0.4, 3.2 * s, 3.2 * s, 16, SOLAR_WHITE)
        add_prism(bm, layer, (x, y), GRASS + 0.4, top * 0.98, 1.4 * s, 1.0 * s, 10, LEAF[2])
        add_prism(bm, layer, (x, y), top * 0.7, top, 1.0 * s, 5.5 * s, 12, trunk, cap=False)
        for j in range(16):
            a = 2 * math.pi * j / 16
            add_beam(bm, layer, (x, y, top - 1.5), (x + 6.5 * s * math.cos(a),
                                                     y + 6.5 * s * math.sin(a), top + 0.6),
                     0.12, trunk)  # fmt: skip
        if lit:
            add_prism(bm, layer, (x, y), top - 0.3, top, 5.0 * s, 5.0 * s, 16, (0.95, 0.55, 0.85),
                      EMISSIVE)  # fmt: skip
    a, b = spots[0], spots[1]
    za = GRASS + h * 0.55
    add_beam(bm, layer, (cx + a[0], cy + a[1], za), (cx + b[0], cy + b[1], za), 1.2,
             (0.95, 0.75, 0.10))  # fmt: skip


def lm_biodome(bm, layer, c, h, p, lit):
    """A glass biodome: a long shell of white ribs over glass, a garden inside."""
    cx, cy = c
    ribs = 9
    length, width = 30.0, 18.0
    prev = None
    for k in range(ribs + 1):
        x = cx - length / 2 + length * k / ribs
        s = math.sin(math.pi * (0.15 + 0.7 * k / ribs))
        angles = [math.pi * j / 10 for j in range(11)]
        arc = [(x, cy + width / 2 * math.cos(a), GRASS + h * s * math.sin(a)) for a in angles]
        for a, b in zip(arc, arc[1:], strict=False):
            add_beam(bm, layer, a, b, 0.35, SOLAR_WHITE)
        if prev:
            for j in range(10):
                add_face(bm, layer, (prev[j], arc[j], arc[j + 1], prev[j + 1]), SOLAR_GLASS)
        prev = arc
    for k in range(6):
        x = cx - 10.0 + 4.0 * k
        add_blob(bm, layer, (x, cy + (k % 2) * 3 - 1.5), GRASS, GRASS + 5.0, 2.2, 7, LEAF[k % 4])


def lm_geodesic(bm, layer, c, h, p, lit):
    """A geodesic glass dome on a planted base."""
    r = 12.0
    add_prism(bm, layer, c, GRASS, GRASS + 1.0, r + 1.5, r + 1.5, 20, SOLAR_WHITE)
    steps = 5
    for k in range(steps):
        a0, a1 = math.pi / 2 * k / steps, math.pi / 2 * (k + 1) / steps
        add_prism(bm, layer, c, GRASS + 1.0 + h * math.sin(a0), GRASS + 1.0 + h * math.sin(a1),
                  r * math.cos(a0), r * math.cos(a1), 12, SOLAR_GLASS,
                  cap=k == steps - 1)  # fmt: skip
        z = GRASS + 1.0 + h * math.sin(a1)
        add_prism(bm, layer, c, z - 0.1, z + 0.1, r * math.cos(a1) + 0.1, r * math.cos(a1) + 0.1,
                  12, SOLAR_WHITE, cap=False)  # fmt: skip
    for k in range(5):
        a = 2 * math.pi * k / 5
        add_blob(bm, layer, (c[0] + 6 * math.cos(a), c[1] + 6 * math.sin(a)), GRASS + 1.0,
                 GRASS + 6.0, 2.0, 7, LEAF[k % 4])  # fmt: skip


def lm_wind_tower(bm, layer, c, h, p, lit):
    """A tall white wind tower: a vertical-axis turbine of twisted blades on a slim mast,
    over a planted base."""
    add_prism(bm, layer, c, GRASS, GRASS + 2.0, 5.0, 4.0, 12, SOLAR_WHITE)
    add_prism(bm, layer, c, GRASS + 2.0, GRASS + h, 1.0, 0.6, 10, SOLAR_WHITE)
    r = 3.5
    for k in range(3):
        for j in range(8):
            a0 = 2 * math.pi * k / 3 + j * 0.12
            a1 = a0 + 0.12
            z0 = GRASS + h * 0.45 + j * h * 0.06
            add_beam(bm, layer, (c[0] + r * math.cos(a0), c[1] + r * math.sin(a0), z0),
                     (c[0] + r * math.cos(a1), c[1] + r * math.sin(a1), z0 + h * 0.06), 0.4,
                     SOLAR_WHITE)  # fmt: skip
    add_blob(bm, layer, c, GRASS + 2.0, GRASS + 4.5, 4.5, 8, LEAF[1])


def lm_greenhouse_farm(bm, layer, c, h, p, lit):
    """Rows of glass greenhouses among vegetable beds."""
    cx, cy = c
    for k in range(3):
        g = (cx - 8.0, cy - 7.0 + k * 5.0, cx + 8.0, cy - 4.0 + k * 5.0)
        add_box(bm, layer, g, GRASS, GRASS + h * 0.55, SOLAR_GLASS, SOLAR_GLASS)
        add_gable(bm, layer, g, GRASS + h * 0.55, h * 0.45, SOLAR_GLASS, SOLAR_GLASS, 0.1)


def airships(plan, framing) -> None:
    """One or two white airships over the city. Render only, from the root through Dice."""
    dice = Dice(int(plan["root"][32:40], 16))
    camera = bpy.context.scene.camera.matrix_world
    scale = framing.scale
    bm, layer = new_bmesh()
    for _ in range(1 + int(dice.unit() * 2)):
        u, v = dice.between(0.15, 0.85), dice.between(0.72, 0.88)
        centre = camera @ Vector(((u - 0.5) * scale, (v - 0.5) * scale * ASPECT,
                                  -(framing.focus - 0.1 * scale)))  # fmt: skip
        length = scale * 0.06
        x, y, z = centre
        for s in range(8):
            t0, t1 = s / 8, (s + 1) / 8
            r0 = length * 0.16 * math.sin(math.pi * max(0.08, t0))
            r1 = length * 0.16 * math.sin(math.pi * min(0.92, t1))
            a, b = x - length / 2 + length * t0, x - length / 2 + length * t1
            add_tube(bm, layer, (a, y, z), (b, y, z), max(r0, r1), SOLAR_WHITE, 10)
        add_box(bm, layer, (x - length * 0.1, y - length * 0.04, x + length * 0.1,
                            y + length * 0.04), z - length * 0.2, z - length * 0.13, SOLAR_GLASS,
                SOLAR_WHITE)  # fmt: skip
    sky = bpy.data.collections.new("airships")
    bpy.context.scene.collection.children.link(sky)
    new_object("airships", bm, (vertex_colour_material("city_airships"),), sky)


# ------------------------------------------------------------------------------ farm

BARN_RED = (0.66, 0.14, 0.10)
BARN_ROOF = (0.30, 0.30, 0.32)
SILO_GREY = (0.70, 0.72, 0.74)
WHITE_TRIM = (0.95, 0.94, 0.90)
ANIMALS = (((0.95, 0.94, 0.90), (0.15, 0.14, 0.14)), ((0.96, 0.66, 0.68), (0.90, 0.56, 0.58)),
           ((0.40, 0.26, 0.16), (0.95, 0.94, 0.90)))  # fmt: skip
"""Sheep, pigs and cows: body and head colours."""
APPLE = (0.85, 0.15, 0.10)
HIVE = ((0.35, 0.62, 0.86), (0.96, 0.85, 0.40), (0.95, 0.95, 0.92), (0.90, 0.55, 0.25))


def gambrel(bm, layer, rect, z: float, rise: float, roof, wall) -> None:
    """A barn's gambrel roof along the rectangle's longer side: steep lower slopes, flat
    upper ones, closed by the gable walls."""
    x0, y0, x1, y1 = rect
    along_x = x1 - x0 >= y1 - y0
    span = (y1 - y0) if along_x else (x1 - x0)
    o = 0.3
    # Profile across the span: (offset from the low side, height).
    prof = [(-o, 0.0), (span * 0.18, rise * 0.62), (span * 0.5, rise), (span * 0.82, rise * 0.62),
            (span + o, 0.0)]  # fmt: skip

    def p(u, v, h):
        return (u, y0 + v, z + h) if along_x else (x0 + v, u, z + h)

    a0, a1 = (x0 - o, x1 + o) if along_x else (y0 - o, y1 + o)
    for (v0, h0), (v1, h1) in zip(prof, prof[1:], strict=False):
        add_face(bm, layer, (p(a0, v0, h0), p(a1, v0, h0), p(a1, v1, h1), p(a0, v1, h1)), roof)
        add_face(bm, layer, (p(a0, v1, h1), p(a1, v1, h1), p(a1, v0, h0), p(a0, v0, h0)), roof)
    for a in (a0 + o, a1 - o):
        gable = [p(a, v, h) for v, h in prof[1:-1]]
        gable = [p(a, 0.0, 0.0)] + gable + [p(a, span, 0.0)]
        add_face(bm, layer, gable, wall)
        add_face(bm, layer, gable[::-1], wall)


def barn(bm, layer, b, rect, base, colours, windows) -> None:
    """A red barn with white trim, crossed doors on its gable ends, a hay loft door, a gable
    or gambrel roof with a cupola, and often a silo with a dome beside it."""
    x0, y0, x1, y1 = rect
    along_x = x1 - x0 >= y1 - y0
    if b.get("silo"):
        r = min(2.4, min(x1 - x0, y1 - y0) * 0.22)
        if along_x:
            silo_c = (x1 - r - 0.3, y0 + r + 0.3)
            rect = (x0, y0, x1 - 2 * r - 1.0, y1)
        else:
            silo_c = (x0 + r + 0.3, y1 - r - 0.3)
            rect = (x0, y0, x1, y1 - 2 * r - 1.0)
        top = base + b["floor_height"] * MM * 1.6
        add_prism(
            bm, layer, silo_c, base, top, r, r, 12, SILO_GREY if b["colour"] % 2 else BARN_RED
        )
        for k in range(3):
            z = base + 2.0 + k * (top - base - 2.0) / 3
            add_prism(bm, layer, silo_c, z, z + 0.15, r + 0.04, r + 0.04, 12, WHITE_TRIM, cap=False)
        add_prism(bm, layer, silo_c, top, top + r * 0.8, r, 0.3, 12, SILO_GREY)
    x0, y0, x1, y1 = rect
    h = b["floor_height"] * MM * 0.55
    add_box(bm, layer, rect, base, base + h, BARN_RED, BARN_RED)
    add_ring(bm, layer, rect, base + h - 0.25, base + h, 0.05, WHITE_TRIM, WHITE_TRIM)
    span = min(x1 - x0, y1 - y0)
    if b.get("gambrel"):
        gambrel(bm, layer, rect, base + h, span * 0.55, BARN_ROOF, BARN_RED)
    else:
        add_gable(bm, layer, rect, base + h, span * 0.45, BARN_ROOF, BARN_RED, 0.4)
    for wall in walls(rect):
        if (wall.name in ("e", "w")) != along_x:
            continue
        a, c = 0.3, 0.7
        wall.quad(bm, layer, a, c, base, base + h * 0.7, 0.05, BARN_RED)
        wall.quad(bm, layer, a - 0.02, c + 0.02, base, base + 0.18, 0.06, WHITE_TRIM)
        for t in (a - 0.02, 0.5, c):
            wall.quad(bm, layer, t, t + 0.02, base, base + h * 0.7, 0.07, WHITE_TRIM)
        wall.quad(bm, layer, a - 0.02, c + 0.02, base + h * 0.7, base + h * 0.7 + 0.18, 0.07,
                  WHITE_TRIM)  # fmt: skip
        for (t0, z0), (t1, z1) in (
            ((a, base), (c, base + h * 0.7)),
            ((a, base + h * 0.7), (c, base)),
        ):
            add_beam(bm, layer, wall.point(t0, z0 + 0.1, 0.08), wall.point(t1, z1 - 0.1, 0.08),
                     0.12, WHITE_TRIM)  # fmt: skip
        wall.quad(bm, layer, 0.42, 0.58, base + h + 0.6, base + h + 1.8, 0.05, WHITE_TRIM)
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    ridge = base + h + span * (0.55 if b.get("gambrel") else 0.45)
    add_box(bm, layer, (cx - 0.6, cy - 0.6, cx + 0.6, cy + 0.6), ridge - 0.4, ridge + 0.9,
            WHITE_TRIM, WHITE_TRIM)  # fmt: skip
    add_prism(bm, layer, (cx, cy), ridge + 0.9, ridge + 1.8, 1.0, 0.0, 4, BARN_ROOF,
              rotation=math.pi / 4)  # fmt: skip


def farmhouse(bm, layer, b, rect, base, colours, windows) -> None:
    """A wooden house: clapboard walls in its colour, white-framed windows, a porch with
    posts on its street front, a grey gable roof and a brick chimney."""
    floor_h = b["floor_height"] * MM
    floors = b["floors"]
    x0, y0, x1, y1 = rect
    front = b["fronts"][0] if b["fronts"] else "s"
    porch = 2.4
    body = {
        "s": (x0, y0 + porch, x1, y1),
        "n": (x0, y0, x1, y1 - porch),
        "w": (x0 + porch, y0, x1, y1),
        "e": (x0, y0, x1 - porch, y1),
    }[front]
    top = base + floors * floor_h
    add_box(bm, layer, body, base, top, colours["wall"], colours["wall"])
    for wall in walls(body):
        z = base + 0.6
        while z < top - 0.4:
            wall.quad(bm, layer, 0, 1, z, z + 0.05, 0.02, tuple(c * 0.85 for c in colours["wall"]))
            z += 0.5
        small_windows(bm, layer, b, wall, base, floors, floor_h, windows, WHITE_TRIM)
        if wall.name == front:
            wall.quad(bm, layer, 0.45, 0.55, base, base + 2.2, 0.06, DOOR)
    span = min(body[2] - body[0], body[3] - body[1])
    add_gable(bm, layer, body, top, span * 0.4, colours["roof"], colours["wall"], 0.4)
    lean = {
        "s": (x0, y0, x1, y0 + porch),
        "n": (x0, y1 - porch, x1, y1),
        "w": (x0, y0, x0 + porch, y1),
        "e": (x1 - porch, y0, x1, y1),
    }[front]
    add_box(bm, layer, lean, base, base + 0.3, WOOD, WOOD)
    add_box(bm, layer, lean, base + floor_h - 0.1, base + floor_h + 0.15, colours["roof"],
            colours["roof"])  # fmt: skip
    for wall in walls(lean):
        if wall.name != front:
            continue
        for t in (0.03, 0.35, 0.65, 0.97):
            x, y, _ = wall.point(t, 0, -0.2)
            add_box(bm, layer, (x - 0.1, y - 0.1, x + 0.1, y + 0.1), base + 0.3, base + floor_h,
                    WHITE_TRIM, WHITE_TRIM)  # fmt: skip
    cx = body[0] + (body[2] - body[0]) * 0.75
    cy = body[1] + (body[3] - body[1]) * 0.5
    add_box(bm, layer, (cx - 0.4, cy - 0.4, cx + 0.4, cy + 0.4), top, top + span * 0.4 + 0.8,
            (0.55, 0.25, 0.18), (0.40, 0.18, 0.12))  # fmt: skip


def general_store(bm, layer, b, rect, base, colours, windows) -> None:
    """A general store: a false front taller than its roof, a sign and a shop window
    under a porch roof."""
    farmhouse(bm, layer, {**b, "floors": 1}, rect, base, colours, windows)
    front = b["fronts"][0] if b["fronts"] else "s"
    wall = next(w for w in walls(rect) if w.name == front)
    h = b["floor_height"] * MM
    add_box(bm, layer, wall.slab(0, 1, -0.2, 0.0), base, base + h * 1.9, colours["wall"],
            WHITE_TRIM)  # fmt: skip
    wall.quad(bm, layer, 0.15, 0.85, base + h * 1.25, base + h * 1.7, 0.03, colours["accent"])
    wall.quad(bm, layer, 0.2, 0.8, base + 0.6, base + h * 0.85, 0.03, LIT_WINDOW
              if windows.next_is_lit() else GLASS)  # fmt: skip


def farm_chapel(bm, layer, b, rect, base, colours, windows) -> None:
    """A white wooden chapel with a steeple over its door."""
    x0, y0, x1, y1 = rect
    h = b["floor_height"] * MM * 0.6
    add_box(bm, layer, rect, base, base + h, WHITE_TRIM, WHITE_TRIM)
    span = min(x1 - x0, y1 - y0)
    add_gable(bm, layer, rect, base + h, span * 0.55, BARN_ROOF, WHITE_TRIM, 0.3)
    front = b["fronts"][0] if b["fronts"] else "s"
    wall = next(w for w in walls(rect) if w.name == front)
    x, y, _ = wall.point(0.5, 0, -1.6)
    tower = (x - 1.3, y - 1.3, x + 1.3, y + 1.3)
    add_box(bm, layer, tower, base, base + h + span * 0.55 + 2.0, WHITE_TRIM, WHITE_TRIM)
    z = base + h + span * 0.55 + 2.0
    add_prism(bm, layer, (x, y), z, z + 6.0, 1.6, 0.0, 4, BARN_ROOF, rotation=math.pi / 4)
    wall.quad(bm, layer, 0.42, 0.58, base, base + 2.4, 0.06, DOOR)
    for w in walls(rect):
        if w.name == front:
            continue
        for t in (0.25, 0.5, 0.75):
            w.quad(bm, layer, t - 0.04, t + 0.04, base + 1.2, base + h - 0.6, 0.05, GLASS)


FARM_SHAPES = {"barn": barn, "house": farmhouse, "store": general_store, "chapel": farm_chapel}


def animal(bm, layer, x: float, y: float, heading: float, kind: int, z: float) -> None:
    """A sheep, a pig or a cow standing on the ground, facing `heading` degrees."""
    body, head = ANIMALS[kind]
    length, width, height = ((1.1, 0.7, 0.75), (1.1, 0.6, 0.6), (1.9, 0.8, 1.3))[kind]
    a = math.radians(heading)
    dx, dy = math.cos(a), math.sin(a)

    def box(u0, u1, w, z0, z1, colour):
        c = (x + dx * (u0 + u1) / 2, y + dy * (u0 + u1) / 2)
        half_l, half_w = (u1 - u0) / 2, w / 2
        corners = []
        for su, sw in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
            u, v = su * half_l, sw * half_w
            corners.append((c[0] + dx * u - dy * v, c[1] + dy * u + dx * v))
        add_slab(bm, layer, corners, z + z0, z + z1, colour, colour)

    legs = height * 0.4
    box(-length / 2, length / 2, width, legs, height, body)
    box(length / 2 - 0.05, length / 2 + length * 0.28, width * 0.6, height * 0.6, height * 1.05,
        head)  # fmt: skip
    for su in (-0.35, 0.35):
        for sw in (-0.3, 0.3):
            cx = x + dx * su * length - dy * sw * width
            cy = y + dy * su * length + dx * sw * width
            add_box(
                bm, layer, (cx - 0.06, cy - 0.06, cx + 0.06, cy + 0.06), z, z + legs, head, head
            )


def farm_lot(ground, ground_layer, bm, layer, lot, season, grass) -> None:
    """A lot without a building: a field, an orchard of apple trees, beehives in rows, or a
    fenced pen with its animals."""
    use = lot["use"]
    if use == "field":
        town_field(ground, ground_layer, lot, season)
        return
    outline = poly_m(lot["polygon"], 0.4)
    add_slab(ground, ground_layer, outline, CURB, CURB + 0.03, grass, grass)
    xs, ys = [p[0] for p in outline], [p[1] for p in outline]
    x0, y0, x1, y1 = min(xs), min(ys), max(xs), max(ys)
    if use == "pen":
        fence(bm, layer, (x0 + 0.6, y0 + 0.6, x1 - 0.6, y1 - 0.6))
        for x, y, heading, kind in lot.get("animals", []):
            animal(bm, layer, x * MM, y * MM, heading, kind, CURB + 0.03)
        return
    if use == "orchard":
        x = x0 + 2.5
        while x < x1 - 2.0:
            y = y0 + 2.5
            while y < y1 - 2.0:
                if inside(outline, x, y):
                    add_box(bm, layer, (x - 0.15, y - 0.15, x + 0.15, y + 0.15), CURB, CURB + 1.4,
                            TRUNK, TRUNK)  # fmt: skip
                    leaves = FOLIAGE_BY_SEASON[season]["round"]
                    add_blob(bm, layer, (x, y), CURB + 1.1, CURB + 3.4, 1.5, 7, leaves)
                    if season in ("summer", "autumn"):
                        for k in range(4):
                            t = 2 * math.pi * k / 4 + x
                            fx, fy = x + 1.3 * math.cos(t), y + 1.3 * math.sin(t)
                            add_box(bm, layer, (fx - 0.14, fy - 0.14, fx + 0.14, fy + 0.14),
                                    CURB + 2.0, CURB + 2.28, APPLE, APPLE)  # fmt: skip
                y += 4.5
            x += 4.5
        return
    # Beehives on short stands in rows.
    k = 0
    x = x0 + 1.5
    while x < x1 - 1.0:
        y = y0 + 1.5
        while y < y1 - 1.0:
            if inside(outline, x, y):
                paint = HIVE[mix32(k, 3) % len(HIVE)]
                add_box(bm, layer, (x - 0.35, y - 0.3, x + 0.35, y + 0.3), CURB, CURB + 0.9,
                        paint, WHITE_TRIM)  # fmt: skip
            y += 2.0
            k += 1
        x += 2.4


def build_pastures(plan, materials, collection) -> None:
    """Fenced pastures in the countryside with their grazing animals."""
    pastures = plan["countryside"].get("pastures") or []
    if not pastures:
        return
    bm, layer = new_bmesh()
    for p in pastures:
        x0, y0, x1, y1 = rect_m(p["rect"])
        fence(bm, layer, (x0, y0, x1, y1))
        for x, y, heading, kind in p["animals"]:
            animal(bm, layer, x * MM, y * MM, heading, kind, GRASS)
    new_object("pastures", bm, materials, collection)


def lm_grain_elevator(bm, layer, c, h, p, lit):
    """A grain elevator: a row of tall concrete silos and a taller headhouse beside them."""
    cx, cy = c
    for k in range(4):
        x = cx - 9.0 + k * 4.6
        add_prism(bm, layer, (x, cy), GRASS, GRASS + h * 0.75, 2.2, 2.2, 12, CONCRETE)
        add_prism(bm, layer, (x, cy), GRASS + h * 0.75, GRASS + h * 0.8, 2.2, 1.0, 12, SILO_GREY)
    head = (cx + 9.5, cy - 3.0, cx + 14.0, cy + 3.0)
    add_box(bm, layer, head, GRASS, GRASS + h, CONCRETE, CONCRETE)
    add_gable(bm, layer, head, GRASS + h, 1.6, BARN_ROOF, CONCRETE, 0.2)
    add_beam(bm, layer, (cx + 9.5, cy, GRASS + h * 0.9), (cx - 9.0, cy, GRASS + h * 0.8), 0.6,
             STEEL)  # fmt: skip
    add_box(bm, layer, (cx - 12.0, cy + 4.0, cx + 14.0, cy + 6.5), GRASS, GRASS + 0.2, SOIL, SOIL)


def lm_wind_pump(bm, layer, c, h, p, lit):
    """An American wind pump: a lattice tower, a many-bladed wheel and a tail vane."""
    cx, cy = c
    top = GRASS + h * 0.85
    for dx, dy in ((-1.5, -1.5), (1.5, -1.5), (1.5, 1.5), (-1.5, 1.5)):
        add_beam(bm, layer, (cx + dx, cy + dy, GRASS), (cx + dx * 0.15, cy + dy * 0.15, top), 0.12,
                 STEEL)  # fmt: skip
    for k in range(4):
        z = GRASS + 1.0 + k * (top - GRASS - 1.0) / 4
        s = 1.5 * (1 - 0.85 * (z - GRASS) / (top - GRASS))
        add_ring(bm, layer, (cx - s, cy - s, cx + s, cy + s), z, z + 0.08, 0.05, STEEL, STEEL)
    hub = (cx + 0.6, cy, top + 0.3)
    for k in range(16):
        a = 2 * math.pi * k / 16
        tip = (cx + 0.6, cy + 1.8 * math.cos(a), top + 0.3 + 1.8 * math.sin(a))
        add_beam(bm, layer, hub, tip, 0.18, WHITE_TRIM if k % 2 else (0.75, 0.75, 0.72))
    add_beam(bm, layer, (cx, cy, top + 0.3), (cx - 2.6, cy, top + 0.4), 0.08, STEEL)
    add_box(bm, layer, (cx - 3.4, cy - 0.04, cx - 2.4, cy + 0.04), top - 0.1, top + 0.9,
            (0.75, 0.15, 0.10), (0.75, 0.15, 0.10))  # fmt: skip
    add_prism(bm, layer, (cx + 2.5, cy + 2.0), GRASS, GRASS + 0.9, 1.4, 1.4, 12, STEEL)
    add_prism(bm, layer, (cx + 2.5, cy + 2.0), GRASS + 0.8, GRASS + 0.85, 1.3, 1.3, 12, WATER)


def lm_wind_turbine(bm, layer, c, h, p, lit):
    """A modern wind turbine: a white tapering tower, a nacelle and three long blades."""
    cx, cy = c
    add_prism(bm, layer, c, GRASS, GRASS + h, 1.1, 0.55, 10, WHITE_TRIM)
    top = GRASS + h
    add_box(bm, layer, (cx - 1.0, cy - 0.7, cx + 2.4, cy + 0.7), top - 0.4, top + 1.2, WHITE_TRIM,
            WHITE_TRIM)  # fmt: skip
    hub = (cx + 2.7, cy, top + 0.4)
    for k in range(3):
        a = 2 * math.pi * k / 3 + 0.4
        tip = (cx + 2.7, cy + h * 0.42 * math.cos(a), top + 0.4 + h * 0.42 * math.sin(a))
        add_beam(bm, layer, hub, tip, 0.5, WHITE_TRIM)


def tractor_mesh(name: str, paint, materials, pickup: bool = False):
    """A tractor with big back wheels and a cab, or a pickup truck, along +x."""
    bm, layer = new_bmesh()
    if pickup:
        add_box(bm, layer, (-2.2, -0.9, 2.2, 0.9), 0.4, 1.1, paint, paint)
        add_box(bm, layer, (-0.2, -0.85, 1.4, 0.85), 1.1, 1.8, GLASS, paint)
        for x in (-1.4, 1.4):
            for y in (-0.95, 0.7):
                add_box(bm, layer, (x - 0.38, y, x + 0.38, y + 0.25), 0.0, 0.76, TYRE, TYRE)
        return finish_mesh(name, bm, materials)
    add_box(bm, layer, (-0.4, -0.5, 1.8, 0.5), 0.7, 1.5, paint, paint)
    add_box(bm, layer, (-1.4, -0.75, -0.2, 0.75), 0.9, 2.6, GLASS, paint)
    add_box(bm, layer, (1.3, -0.1, 1.5, 0.1), 1.5, 2.3, STEEL, STEEL)
    for x, r, y in ((-0.9, 0.85, 0.85), (1.3, 0.5, 0.75)):
        for side in (-1, 1):
            add_tube(bm, layer, (x, side * y, r), (x, side * (y + 0.35), r), r, TYRE, 10)
    return finish_mesh(name, bm, materials)


def pole_mesh(name: str, lit: bool, materials):
    """A wooden utility pole with a crossarm and a small lamp."""
    bm, layer = new_bmesh()
    add_prism(bm, layer, (0.0, 0.0), 0.0, 7.0, 0.13, 0.11, 6, (0.38, 0.26, 0.16))
    add_box(bm, layer, (-0.08, -0.9, 0.08, 0.9), 6.4, 6.55, (0.38, 0.26, 0.16), (0.38, 0.26, 0.16))
    for y in (-0.75, 0.0, 0.75):
        add_prism(bm, layer, (0.0, y), 6.55, 6.75, 0.05, 0.05, 6, WHITE_TRIM)
    glow = LAMP_LIGHT if lit else (0.80, 0.80, 0.76)
    add_box(bm, layer, (0.1, -0.15, 0.6, 0.15), 4.4, 4.6, glow, STEEL, EMISSIVE if lit else BASE)
    return finish_mesh(name, bm, materials)


# ------------------------------------------------------------------------------ rome

MARBLE = (0.93, 0.91, 0.86)
TRAVERTINE = (0.86, 0.80, 0.68)
POMPEIAN = (0.66, 0.14, 0.10)
ARCH_SHADOW = (0.22, 0.18, 0.14)
SAND = (0.86, 0.76, 0.54)
CYPRESS = (0.10, 0.28, 0.12)
IMPLUVIUM = (0.25, 0.52, 0.66)


def column(bm, layer, centre, z0: float, z1: float, r: float, paint=None) -> None:
    """A column with a square base and capital; `paint` colours its lower quarter."""
    x, y = centre
    add_box(bm, layer, (x - r * 1.3, y - r * 1.3, x + r * 1.3, y + r * 1.3), z0, z0 + 0.3,
            MARBLE, MARBLE)  # fmt: skip
    split = z0 + 0.3 + (z1 - z0) * 0.25 if paint else z0 + 0.3
    if paint:
        add_prism(bm, layer, centre, z0 + 0.3, split, r, r * 0.97, 10, paint, cap=False)
    add_prism(bm, layer, centre, split, z1 - 0.35, r * 0.97, r * 0.88, 10, MARBLE, cap=False)
    add_box(bm, layer, (x - r * 1.35, y - r * 1.35, x + r * 1.35, y + r * 1.35), z1 - 0.35, z1,
            MARBLE, MARBLE)  # fmt: skip


def statue(bm, layer, centre, z: float, scale: float = 1.0) -> None:
    """A stylised figure on a pedestal."""
    x, y = centre
    add_box(bm, layer, (x - 0.7, y - 0.7, x + 0.7, y + 0.7), z, z + 1.6 * scale, MARBLE, MARBLE)
    top = z + 1.6 * scale
    add_prism(bm, layer, centre, top, top + 1.6 * scale, 0.32 * scale, 0.22 * scale, 6, MARBLE)
    add_prism(bm, layer, centre, top + 1.6 * scale, top + 2.0 * scale, 0.2 * scale, 0.0, 6,
              MARBLE)  # fmt: skip


def cypress(bm, layer, centre, z: float, height: float) -> None:
    add_prism(bm, layer, centre, z, z + height * 0.25, 0.9, 1.0, 7, CYPRESS, cap=False)
    add_prism(bm, layer, centre, z + height * 0.25, z + height, 1.0, 0.0, 7, CYPRESS)


def temple(bm, layer, rect, base: float, height: float, roof, front: str, accent) -> None:
    """A temple on a podium: steps on its front short side, a ring of columns round its
    cella, an entablature, a red tiled roof and pediments, and statues by the steps."""
    x0, y0, x1, y1 = rect
    along_x = x1 - x0 >= y1 - y0
    podium = 1.4
    add_box(bm, layer, rect, base, base + podium, TRAVERTINE, MARBLE)
    long_len = (x1 - x0) if along_x else (y1 - y0)
    short = (y1 - y0) if along_x else (x1 - x0)
    # The front: the short side the plan names, else the low end.
    at_high = front in (("e",) if along_x else ("n",))
    steps = min(4.0, long_len * 0.18)
    for k in range(5):
        depth = steps * (k + 1) / 5
        z = base + podium * (5 - k) / 6
        if along_x:
            step = (x1 - depth, y0 + short * 0.2, x1, y1 - short * 0.2) if at_high else (
                x0, y0 + short * 0.2, x0 + depth, y1 - short * 0.2)  # fmt: skip
        else:
            step = (x0 + short * 0.2, y1 - depth, x1 - short * 0.2, y1) if at_high else (
                x0 + short * 0.2, y0, x1 - short * 0.2, y0 + depth)  # fmt: skip
        add_box(bm, layer, step, base, z, MARBLE, MARBLE)
    top = base + podium
    inset = 1.0
    deck = (x0 + inset, y0 + inset, x1 - inset, y1 - inset)
    if along_x:
        deck = (deck[0] + (0 if at_high else steps), deck[1], deck[2] - (steps if at_high else 0),
                deck[3])  # fmt: skip
    else:
        deck = (deck[0], deck[1] + (0 if at_high else steps), deck[2],
                deck[3] - (steps if at_high else 0))  # fmt: skip
    col_h = height * 0.62
    r = max(0.35, min(0.7, short * 0.035))
    dx, dy = deck[2] - deck[0], deck[3] - deck[1]
    nx = max(2, round(dx / 3.2))
    ny = max(2, round(dy / 3.2))
    spots = set()
    for i in range(nx + 1):
        spots.add((deck[0] + dx * i / nx, deck[1]))
        spots.add((deck[0] + dx * i / nx, deck[3]))
    for j in range(ny + 1):
        spots.add((deck[0], deck[1] + dy * j / ny))
        spots.add((deck[2], deck[1] + dy * j / ny))
    for spot in sorted(spots):
        column(bm, layer, spot, top, top + col_h, r, accent)
    # The cella, behind the front columns.
    c = (deck[0] + dx * 0.15, deck[1] + dy * 0.15, deck[2] - dx * 0.15, deck[3] - dy * 0.15)
    if along_x:
        c = (c[0] + (0 if at_high else dx * 0.15), c[1], c[2] - (dx * 0.15 if at_high else 0), c[3])
    else:
        c = (c[0], c[1] + (0 if at_high else dy * 0.15), c[2], c[3] - (dy * 0.15 if at_high else 0))
    add_box(bm, layer, c, top, top + col_h, TRAVERTINE, TRAVERTINE)
    entab = (deck[0] - 0.6, deck[1] - 0.6, deck[2] + 0.6, deck[3] + 0.6)
    add_box(bm, layer, entab, top + col_h, top + col_h + 0.9, MARBLE, MARBLE)
    add_ring(bm, layer, entab, top + col_h + 0.55, top + col_h + 0.75, 0.05, accent, accent)
    add_gable(bm, layer, entab, top + col_h + 0.9, short * 0.22, roof, MARBLE, 0.3)
    for side in (-1, 1):
        if along_x:
            x = x1 - 0.8 if at_high else x0 + 0.8
            y = (y0 + y1) / 2 + side * short * 0.33
        else:
            y = y1 - 0.8 if at_high else y0 + 0.8
            x = (x0 + x1) / 2 + side * short * 0.33
        statue(bm, layer, (x, y), base)


def roman_temple(bm, layer, b, rect, base, colours, windows) -> None:
    front = b["fronts"][0] if b["fronts"] else "s"
    temple(bm, layer, rect, base, b["floor_height"] * MM, colours["roof"], front, POMPEIAN)


DOMUS_LENGTH = 13.0
"""A long lot holds a row of houses about this long, side by side."""


def domus(bm, layer, b, rect, base, colours, windows) -> None:
    """Houses round an open atrium, a row of them on a long lot: white walls over a red
    base, a tiled roof sloping in to a square opening, and under it, on the ground floor,
    the shallow basin that gathers the rain."""
    x0, y0, x1, y1 = rect
    along_x = x1 - x0 >= y1 - y0
    length = (x1 - x0) if along_x else (y1 - y0)
    count = max(1, round(length / DOMUS_LENGTH))
    for k in range(count):
        a, z = k / count, (k + 1) / count
        gap = 0.5 if count > 1 else 0.0
        lo, hi = a + (gap / length if k else 0.0), z - gap / length
        part = ((x0 + (x1 - x0) * lo, y0, x0 + (x1 - x0) * hi, y1) if along_x
                else (x0, y0 + (y1 - y0) * lo, x1, y0 + (y1 - y0) * hi))  # fmt: skip
        one_domus(bm, layer, b, part, base, colours)


def one_domus(bm, layer, b, rect, base, colours) -> None:
    x0, y0, x1, y1 = rect
    h = b["floors"] * b["floor_height"] * MM
    w, d = x1 - x0, y1 - y0
    a = (x0 + w * 0.34, y0 + d * 0.34, x1 - w * 0.34, y1 - d * 0.34)
    # Rooms on the four sides of the atrium, which stays open to the sky.
    rooms = ((x0, y0, x1, a[1]), (x0, a[3], x1, y1), (x0, a[1], a[0], a[3]),
             (a[2], a[1], x1, a[3]))  # fmt: skip
    for room in rooms:
        add_box(bm, layer, room, base, base + h, colours["wall"], colours["wall"])
    add_ring(bm, layer, rect, base, base + 1.0, 0.03, POMPEIAN, POMPEIAN)
    add_box(bm, layer, a, base, base + 0.05, LOT_PAVING, LOT_PAVING)
    cx, cy = (a[0] + a[2]) / 2, (a[1] + a[3]) / 2
    bw, bd = (a[2] - a[0]) * 0.3, (a[3] - a[1]) * 0.3
    basin = (cx - bw, cy - bd, cx + bw, cy + bd)
    add_box(bm, layer, (basin[0] - 0.2, basin[1] - 0.2, basin[2] + 0.2, basin[3] + 0.2), base,
            base + 0.25, MARBLE, MARBLE)  # fmt: skip
    add_box(bm, layer, basin, base, base + 0.22, IMPLUVIUM, IMPLUVIUM, GLOSS)
    # The roof slopes down towards the opening over the basin (the compluvium).
    outer = [(x0 - 0.4, y0 - 0.4), (x1 + 0.4, y0 - 0.4), (x1 + 0.4, y1 + 0.4), (x0 - 0.4, y1 + 0.4)]
    inner = [(a[0], a[1]), (a[2], a[1]), (a[2], a[3]), (a[0], a[3])]
    top = base + h
    for k in range(4):
        j = (k + 1) % 4
        add_face(bm, layer, ((*outer[k], top + 1.2), (*outer[j], top + 1.2),
                             (*inner[j], top + 0.3), (*inner[k], top + 0.3)),
                 colours["roof"])  # fmt: skip
        add_face(bm, layer, ((*inner[k], top + 0.3), (*inner[j], top + 0.3),
                             (*outer[j], top + 1.2), (*outer[k], top + 1.2)),
                 colours["roof"])  # fmt: skip
    for wall in walls(rect):
        if wall.name in b["fronts"]:
            wall.quad(bm, layer, 0.45, 0.55, base, base + 2.4, 0.05, DOOR)
            for t in (0.2, 0.8):
                wall.quad(bm, layer, t - 0.04, t + 0.04, base + 1.6, base + 2.4, 0.05, GLASS)
            break


ROOF_TILE = (0.70, 0.30, 0.18)
RICKETY_WOOD = ((0.46, 0.32, 0.20), (0.56, 0.42, 0.28), (0.40, 0.30, 0.22))


def rickety(bm, layer, b, base: float, roof) -> None:
    """The ramshackle top of an insula: one or two wooden storeys piled on its roof, each
    a few boxes of different sizes overhanging the walls a little, under patched roofs."""
    top = max(b["tiers"], key=lambda t: t["z"][1])
    x0, y0, x1, y1 = rect_m(top["rect"])
    z = base + top["z"][1] * MM
    seed = b["lit_seed"]
    for level in range(b["rickety"]):
        pieces = 2 + mix32(seed, level) % 2
        for k in range(pieces):

            def share(n, level=level, k=k):
                return (mix32(seed, 100 * level + 10 * k + n) % 1000) / 1000

            w = (x1 - x0) * (0.45 + 0.4 * share(1))
            d = (y1 - y0) * (0.45 + 0.4 * share(2))
            px = x0 - 0.5 + (x1 - x0 + 1.0 - w) * share(3)
            py = y0 - 0.5 + (y1 - y0 + 1.0 - d) * share(4)
            box = (px, py, px + w, py + d)
            h = 2.6 + 0.4 * share(5)
            wood = RICKETY_WOOD[(level + k) % len(RICKETY_WOOD)]
            add_box(bm, layer, box, z, z + h, wood, wood)
            for wall in walls(box):
                if wall.length > 2.5 and share(6 + len(wall.name)) > 0.4:
                    wall.quad(bm, layer, 0.4, 0.6, z + 0.9, z + 1.8, 0.03, GLASS)
            if level == b["rickety"] - 1 or k == pieces - 1:
                add_hip(bm, layer, (box[0] - 0.3, box[1] - 0.3, box[2] + 0.3, box[3] + 0.3),
                        z + h, roof)  # fmt: skip
        z += 2.8


def tholos(bm, layer, centre, base: float, r: float, height: float, roof) -> None:
    """A round temple: a stepped podium, a ring of columns, a cylinder and a dome."""
    add_prism(bm, layer, centre, base, base + 0.5, r + 0.8, r + 0.8, 16, TRAVERTINE)
    add_prism(bm, layer, centre, base + 0.5, base + 1.0, r + 0.3, r + 0.3, 16, MARBLE)
    top = base + 1.0
    col_h = height * 0.55
    for k in range(10):
        a = 2 * math.pi * k / 10
        column(bm, layer, (centre[0] + r * math.cos(a), centre[1] + r * math.sin(a)), top,
               top + col_h, max(0.3, r * 0.08))  # fmt: skip
    add_prism(bm, layer, centre, top, top + col_h, r * 0.62, r * 0.62, 16, TRAVERTINE)
    add_prism(bm, layer, centre, top + col_h, top + col_h + 0.7, r + 0.4, r + 0.4, 16, MARBLE)
    z = top + col_h + 0.7
    steps = 4
    for k in range(steps):
        a0, a1 = math.pi / 2 * k / steps, math.pi / 2 * (k + 1) / steps
        add_prism(bm, layer, centre, z + r * 0.7 * math.sin(a0), z + r * 0.7 * math.sin(a1),
                  (r + 0.4) * math.cos(a0), (r + 0.4) * math.cos(a1), 16, roof,
                  cap=k == steps - 1)  # fmt: skip


def roman_tholos(bm, layer, b, rect, base, colours, windows) -> None:
    x0, y0, x1, y1 = rect
    r = min(x1 - x0, y1 - y0) / 2 - 1.2
    tholos(bm, layer, ((x0 + x1) / 2, (y0 + y1) / 2), base, r, b["floor_height"] * MM,
           colours["roof"])  # fmt: skip


def baths(bm, layer, b, rect, base, colours, windows) -> None:
    """Baths: a long hall with rows of arched windows and three domes on its roof."""
    x0, y0, x1, y1 = rect
    h = min(10.0, b["floor_height"] * MM)
    add_box(bm, layer, rect, base, base + h, colours["wall"], TRAVERTINE)
    for wall in walls(rect):
        count = max(1, int(wall.length / 4.5))
        for i in range(count):
            t = (i + 0.5) / count
            half = 0.9 / wall.length
            wall.quad(bm, layer, t - half, t + half, base + 2.0, base + h * 0.6, 0.05, ARCH_SHADOW)
            arch(bm, layer, wall, t - half, t + half, base + h * 0.6, ARCH_SHADOW)
    add_ring(bm, layer, rect, base + h - 0.5, base + h, 0.25, MARBLE, MARBLE)
    along_x = x1 - x0 >= y1 - y0
    span = min(x1 - x0, y1 - y0)
    for k, share in enumerate((0.25, 0.5, 0.75)):
        r = span * (0.3 if k == 1 else 0.2)
        c = ((x0 + (x1 - x0) * share, (y0 + y1) / 2) if along_x
             else ((x0 + x1) / 2, y0 + (y1 - y0) * share))  # fmt: skip
        z = base + h
        add_prism(bm, layer, c, z, z + 1.0, r, r, 16, TRAVERTINE, cap=False)
        for s in range(4):
            a0, a1 = math.pi / 2 * s / 4, math.pi / 2 * (s + 1) / 4
            lift = z + 1.0
            add_prism(bm, layer, c, lift + r * 0.8 * math.sin(a0), lift + r * 0.8 * math.sin(a1),
                      r * math.cos(a0), r * math.cos(a1), 16, (0.62, 0.62, 0.60),
                      cap=s == 3)  # fmt: skip


def basilica(bm, layer, b, rect, base, colours, windows) -> None:
    """A basilica: a high nave between lower aisles under tiled roofs, a colonnade along
    its front."""
    x0, y0, x1, y1 = rect
    along_x = x1 - x0 >= y1 - y0
    h = min(12.0, b["floor_height"] * MM)
    if along_x:
        q = (y1 - y0) / 4
        nave = (x0, y0 + q, x1, y1 - q)
        aisles = ((x0, y0, x1, y0 + q), (x0, y1 - q, x1, y1))
    else:
        q = (x1 - x0) / 4
        nave = (x0 + q, y0, x1 - q, y1)
        aisles = ((x0, y0, x0 + q, y1), (x1 - q, y0, x1, y1))
    for aisle in aisles:
        add_box(bm, layer, aisle, base, base + h * 0.6, colours["wall"], colours["roof"])
    add_box(bm, layer, nave, base, base + h, colours["wall"], colours["wall"])
    add_gable(bm, layer, nave, base + h, 2 * q * 0.3, colours["roof"], colours["wall"], 0.3)
    for wall in walls(nave):
        count = max(1, int(wall.length / 4.0))
        for i in range(count):
            t = (i + 0.5) / count
            half = 0.6 / wall.length
            wall.quad(bm, layer, t - half, t + half, base + h * 0.68, base + h * 0.9, 0.05,
                      ARCH_SHADOW)  # fmt: skip
    for wall in walls(rect):
        if wall.name in b["fronts"]:
            count = max(2, int(wall.length / 3.5))
            for i in range(count + 1):
                x, y, _ = wall.point(i / count, 0, 1.4)
                column(bm, layer, (x, y), base, base + h * 0.55, 0.45, POMPEIAN)
            add_box(bm, layer, wall.slab(0, 1, 0.6, 2.2), base + h * 0.55, base + h * 0.62,
                    MARBLE, MARBLE)  # fmt: skip
            break


ROMAN_SHAPES = {"temple": roman_temple, "domus": domus, "tholos": roman_tholos,
                "baths": baths, "basilica": basilica}  # fmt: skip


def portico(bm, layer, a, b, z: float, height: float, depth: float, roof) -> None:
    """A row of columns from a to b carrying a lean-to tiled roof `depth` deep behind them."""
    length = math.dist(a, b)
    count = max(2, int(length / 3.2))
    for k in range(count + 1):
        t = k / count
        column(bm, layer, (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t), z, z + height,
               0.4, POMPEIAN)  # fmt: skip
    wall = Wall("portico", None, a, b)
    add_box(bm, layer, wall.slab(0, 1, -0.5, depth), z + height, z + height + 0.6, MARBLE,
            roof)  # fmt: skip
    add_box(bm, layer, wall.slab(0, 1, depth - 0.6, depth), z, z + height, TRAVERTINE,
            TRAVERTINE)  # fmt: skip


def lm_forum(bm, layer, c, h, p, lit):
    """A forum: a paved square closed by porticoes on three sides and a temple on the
    fourth, with the rostra and statues in the middle."""
    cx, cy = c
    w, d = 23.0, 17.0
    add_box(bm, layer, (cx - w, cy - d, cx + w, cy + d), GRASS - 0.2, GRASS + 0.05, PAVING,
            PAVING)  # fmt: skip
    col = h * 0.45
    portico(bm, layer, (cx - w + 1, cy - d + 1), (cx + w - 1, cy - d + 1), GRASS, col, -4.5,
            p["roof"])  # fmt: skip
    portico(bm, layer, (cx + w - 1, cy + d - 1), (cx - w + 1, cy + d - 1), GRASS, col, -4.5,
            p["roof"])  # fmt: skip
    portico(bm, layer, (cx - w + 1, cy + d - 6), (cx - w + 1, cy - d + 6), GRASS, col, -4.5,
            p["roof"])  # fmt: skip
    temple(bm, layer, (cx + w - 16, cy - 6.5, cx + w - 1, cy + 6.5), GRASS, h, p["roof"], "w",
           POMPEIAN)  # fmt: skip
    add_box(bm, layer, (cx - 8, cy - 3, cx - 2, cy + 3), GRASS, GRASS + 2.2, TRAVERTINE, MARBLE)
    for dy in (-7.0, 7.0):
        statue(bm, layer, (cx + 2.0, cy + dy), GRASS, 1.2)


def lm_roman_theatre(bm, layer, c, h, p, lit):
    """A theatre: a half ring of seats stepping up from the orchestra, closed by the high
    stage wall with its columns."""
    cx, cy = c
    r, segments = 22.0, 18
    rows = 6
    for row in range(rows):
        r0 = r * (0.3 + 0.7 * row / rows)
        r1 = r * (0.3 + 0.7 * (row + 1) / rows)
        z = GRASS + h * 0.8 * (row + 1) / rows
        for k in range(segments):
            a0, a1 = math.pi * k / segments, math.pi * (k + 1) / segments
            ring = [(cx + r0 * math.cos(a0), cy + r0 * math.sin(a0)),
                    (cx + r1 * math.cos(a0), cy + r1 * math.sin(a0)),
                    (cx + r1 * math.cos(a1), cy + r1 * math.sin(a1)),
                    (cx + r0 * math.cos(a1), cy + r0 * math.sin(a1))]  # fmt: skip
            add_slab(bm, layer, ring, GRASS, z, TRAVERTINE, MARBLE if row % 2 else TRAVERTINE)
    add_prism(bm, layer, (cx, cy), GRASS, GRASS + 0.1, r * 0.3, r * 0.3, 18, SAND)
    add_box(bm, layer, (cx - r, cy - 6.0, cx + r, cy - 1.0), GRASS, GRASS + 1.2, MARBLE, MARBLE)
    add_box(bm, layer, (cx - r, cy - 9.0, cx + r, cy - 6.0), GRASS, GRASS + h, TRAVERTINE,
            TRAVERTINE)  # fmt: skip
    for k in range(9):
        x = cx - r + 2.0 + (2 * r - 4.0) * k / 8
        column(bm, layer, (x, cy - 5.6), GRASS + 1.2, GRASS + h * 0.6, 0.4)


def lm_circus(bm, layer, c, h, p, lit):
    """A circus: a long sandy track round a central spina with an obelisk, between tiers
    of seats, one end rounded."""
    cx, cy = c
    lx, ly = 27.0, 11.0
    add_box(bm, layer, (cx - lx, cy - ly, cx + lx, cy + ly), GRASS - 0.2, GRASS + 0.05, SAND,
            SAND)  # fmt: skip
    for side in (-1, 1):
        y0, y1 = (cy - ly - 5.0, cy - ly) if side < 0 else (cy + ly, cy + ly + 5.0)
        for k in range(4):
            share = (k + 1) / 4
            band = (y0 + (y1 - y0) * k / 4, y0 + (y1 - y0) * (k + 1) / 4)
            if side < 0:
                band = (y1 - (y1 - y0) * (k + 1) / 4, y1 - (y1 - y0) * k / 4)
            add_box(bm, layer, (cx - lx, band[0], cx + lx, band[1]), GRASS, GRASS + h * share,
                    TRAVERTINE, MARBLE if k % 2 else TRAVERTINE)  # fmt: skip
    add_box(bm, layer, (cx - lx - 4.0, cy - ly - 5.0, cx - lx, cy + ly + 5.0), GRASS, GRASS + h,
            TRAVERTINE, TRAVERTINE)  # fmt: skip
    add_box(bm, layer, (cx - lx * 0.7, cy - 1.0, cx + lx * 0.7, cy + 1.0), GRASS, GRASS + 1.0,
            MARBLE, MARBLE)  # fmt: skip
    add_prism(bm, layer, c, GRASS + 1.0, GRASS + 1.0 + h * 1.6, 0.9, 0.35, 4, MARBLE,
              rotation=math.pi / 4)  # fmt: skip
    for x in (cx - lx * 0.7, cx + lx * 0.7):
        add_prism(bm, layer, (x, cy), GRASS + 1.0, GRASS + 3.5, 0.7, 0.0, 6, BRONZE)


BRONZE = (0.60, 0.42, 0.20)


def lm_amphitheatre(bm, layer, c, h, p, lit):
    """An oval amphitheatre: three tiers of arches round a stepped cavea and a sandy arena."""
    cx, cy = c
    rx, ry, segments = 26.0, 20.0, 32

    def at(angle, share, z):
        return (cx + rx * share * math.cos(angle), cy + ry * share * math.sin(angle), z)

    tiers = 3
    for k in range(segments):
        a0, a1 = 2 * math.pi * k / segments, 2 * math.pi * (k + 1) / segments
        for t in range(tiers + 1):
            z0 = GRASS + h * t / (tiers + 0.6)
            z1 = GRASS + h * (t + 1) / (tiers + 0.6) if t < tiers else GRASS + h
            add_face(bm, layer, (at(a0, 1, z0), at(a1, 1, z0), at(a1, 1, z1), at(a0, 1, z1)),
                     TRAVERTINE)  # fmt: skip
            if t < tiers:
                m0, m1 = a0 + (a1 - a0) * 0.2, a1 - (a1 - a0) * 0.2
                zt = z0 + (z1 - z0) * 0.75
                add_face(bm, layer, (at(m0, 1.005, z0 + 0.4), at(m1, 1.005, z0 + 0.4),
                                     at(m1, 1.005, zt), at(m0, 1.005, zt)),
                         ARCH_SHADOW)  # fmt: skip
        # The cavea: rings of seats stepping down to the arena.
        for s in range(4):
            share0, share1 = 0.97 - 0.1 * s, 0.97 - 0.1 * (s + 1)
            z = GRASS + h * 0.9 * (1 - s / 4)
            add_face(bm, layer, (at(a0, share0, z), at(a1, share0, z), at(a1, share1, z),
                                 at(a0, share1, z)), MARBLE if s % 2 else TRAVERTINE)  # fmt: skip
            zl = GRASS + h * 0.9 * (1 - (s + 1) / 4)
            add_face(bm, layer, (at(a0, share1, z), at(a1, share1, z), at(a1, share1, zl),
                                 at(a0, share1, zl)), TRAVERTINE)  # fmt: skip
    arena = [at(2 * math.pi * k / segments, 0.57, GRASS + 0.15) for k in range(segments)]
    add_face(bm, layer, arena, SAND)
    top = [at(2 * math.pi * k / segments, 1, GRASS + h) for k in range(segments)]
    inner = [at(2 * math.pi * k / segments, 0.97, GRASS + h) for k in range(segments)]
    for k in range(segments):
        j = (k + 1) % segments
        add_face(bm, layer, (top[k], top[j], inner[j], inner[k]), TRAVERTINE)


def lm_grand_temple(bm, layer, c, h, p, lit):
    cx, cy = c
    temple(bm, layer, (cx - 20.0, cy - 12.0, cx + 20.0, cy + 12.0), GRASS, h, p["roof"], "w",
           POMPEIAN)  # fmt: skip
    for dx in (-24.0, 24.0):
        for dy in (-9.0, 9.0):
            cypress(bm, layer, (cx + dx, cy + dy), GRASS, 11.0)


def lm_colonnade(bm, layer, c, h, p, lit):
    """A ring of columns carrying a band of arches, round a fountain."""
    r, n = 12.0, 14
    add_prism(bm, layer, c, GRASS, GRASS + 0.4, r + 2.0, r + 2.0, 24, TRAVERTINE)
    for k in range(n):
        a = 2 * math.pi * k / n
        column(bm, layer, (c[0] + r * math.cos(a), c[1] + r * math.sin(a)), GRASS + 0.4,
               GRASS + h * 0.7, 0.5)  # fmt: skip
    add_prism(bm, layer, c, GRASS + h * 0.7, GRASS + h, r + 0.8, r + 0.8, 28, TRAVERTINE,
              cap=False)  # fmt: skip
    add_prism(bm, layer, c, GRASS + h * 0.7, GRASS + h, r - 0.8, r - 0.8, 28, TRAVERTINE,
              cap=False)  # fmt: skip
    ring_band(bm, layer, c, r, GRASS + h - 0.01, GRASS + h, TRAVERTINE)
    add_prism(bm, layer, c, GRASS + 0.4, GRASS + 1.2, 2.6, 2.6, 12, MARBLE)
    add_prism(bm, layer, c, GRASS + 1.15, GRASS + 1.2, 2.3, 2.3, 12, IMPLUVIUM)


def lm_column(bm, layer, c, h, p, lit):
    """An honorary column: a square base, a shaft wound with a spiral frieze, a statue."""
    cx, cy = c
    add_box(bm, layer, (cx - 3.0, cy - 3.0, cx + 3.0, cy + 3.0), GRASS, GRASS + 4.5, MARBLE,
            MARBLE)  # fmt: skip
    shaft = h * 0.8
    r = 1.6
    bands = 9
    for k in range(bands):
        z0 = GRASS + 4.5 + shaft * k / bands
        z1 = GRASS + 4.5 + shaft * (k + 1) / bands
        add_prism(bm, layer, c, z0, z1, r * 1.04 if k % 2 else r, r, 12,
                  TRAVERTINE if k % 2 else MARBLE, cap=False)  # fmt: skip
    top = GRASS + 4.5 + shaft
    add_box(bm, layer, (cx - 2.0, cy - 2.0, cx + 2.0, cy + 2.0), top, top + 0.8, MARBLE, MARBLE)
    statue(bm, layer, c, top + 0.8, 1.6)


def lm_villa(bm, layer, c, h, p, lit):
    """A country villa round its atrium among cypresses."""
    cx, cy = c
    rect = (cx - 7.0, cy - 5.5, cx + 7.0, cy + 5.5)
    fake = {"floors": 1, "floor_height": 4000, "fronts": ["s"]}
    domus(bm, layer, fake, rect, GRASS, {"wall": p["wall"], "roof": p["roof"]}, None)
    for dx, dy in ((-8.5, -7.5), (8.5, -7.5), (-8.5, 7.5), (8.5, 7.5)):
        cypress(bm, layer, (cx + dx, cy + dy), GRASS, 9.0)


def lm_tholos(bm, layer, c, h, p, lit):
    tholos(bm, layer, c, GRASS, 4.5, h, p["roof"])


def build_tombs(plan, materials, collection) -> None:
    """Tombs, mausolea and cypresses along the roads outside the walls."""
    if not plan.get("tombs"):
        return
    bm, layer = new_bmesh()
    for x, y, kind in plan["tombs"]:
        c = (x * MM, y * MM)
        if kind == 0:
            add_box(bm, layer, (c[0] - 1.6, c[1] - 1.6, c[0] + 1.6, c[1] + 1.6), GRASS - 0.3,
                    GRASS + 2.6, TRAVERTINE, TRAVERTINE)  # fmt: skip
            add_prism(bm, layer, c, GRASS + 2.6, GRASS + 5.4, 2.2, 0.0, 4, MARBLE,
                      rotation=math.pi / 4)  # fmt: skip
        elif kind == 1:
            add_prism(bm, layer, c, GRASS - 0.3, GRASS + 3.0, 2.4, 2.4, 14, TRAVERTINE)
            add_prism(bm, layer, c, GRASS + 3.0, GRASS + 3.6, 2.5, 1.6, 14, CYPRESS)
        else:
            cypress(bm, layer, c, GRASS, 8.0)
    new_object("tombs", bm, materials, collection)


def build_walls(plan, materials, collection) -> None:
    """City walls with merlons, and a tower at each end of every stretch."""
    if not plan.get("walls"):
        return
    bm, layer = new_bmesh()
    for rect in plan["walls"]:
        x0, y0, x1, y1 = rect_m(rect)
        add_box(bm, layer, (x0, y0, x1, y1), GRASS - 1.0, GRASS + 6.0, WALL_STONE, WALL_STONE)
        along_x = x1 - x0 >= y1 - y0
        length = (x1 - x0) if along_x else (y1 - y0)
        for k in range(int(length / 2.0)):
            u = (x0 if along_x else y0) + k * 2.0 + 0.5
            merlon = (u, y0, u + 1.0, y1) if along_x else (x0, u, x1, u + 1.0)
            add_box(bm, layer, merlon, GRASS + 6.0, GRASS + 7.0, WALL_STONE, WALL_STONE)
        ends = ((x0, (y0 + y1) / 2), (x1, (y0 + y1) / 2)) if along_x else (
            ((x0 + x1) / 2, y0), ((x0 + x1) / 2, y1))  # fmt: skip
        for ex, ey in ends:
            tower = (ex - 2.6, ey - 2.6, ex + 2.6, ey + 2.6)
            add_box(bm, layer, tower, GRASS - 1.0, GRASS + 9.0, WALL_STONE, WALL_STONE)
            if ASIAN_ROOFS:
                curved_roof(bm, layer, tower, GRASS + 9.0, 2.2, TILES["black"], 0.9, 0.6)
            else:
                add_hip(bm, layer, tower, GRASS + 9.0, oklch(plan["traits"]["palette"]["roof"]))
    new_object("walls", bm, materials, collection)


def build_aqueduct(plan, materials, collection) -> None:
    """An aqueduct: piers every 7 m carrying arches and a channel on top."""
    a = plan.get("aqueduct")
    if not a:
        return
    bm, layer = new_bmesh()
    x0, y0, x1, y1 = rect_m(a["rect"])
    h = a["height"] * MM
    along_x = a["axis"] == "x"
    length = (x1 - x0) if along_x else (y1 - y0)
    step = 7.0
    count = max(1, int(length / step))
    for k in range(count + 1):
        u = (x0 if along_x else y0) + length * k / count
        pier = (u - 0.8, y0, u + 0.8, y1) if along_x else (x0, u - 0.8, x1, u + 0.8)
        add_box(bm, layer, pier, GRASS - 1.0, GRASS + h - 2.4, TRAVERTINE, TRAVERTINE)
    add_box(bm, layer, (x0, y0, x1, y1), GRASS + h - 2.4, GRASS + h, TRAVERTINE, TRAVERTINE)
    wall = Wall("aqueduct", None, (x0, y0), (x1, y0)) if along_x else Wall(
        "aqueduct", None, (x1, y0), (x1, y1))  # fmt: skip
    for k in range(count):
        t0, t1 = (k + 0.12) / count, (k + 0.88) / count
        arch(bm, layer, wall, t0, t1, GRASS + h - 2.4 - (t1 - t0) * wall.length * 0.4,
             TRAVERTINE)  # fmt: skip
    rim = (x0, y0, x1, y1)
    if along_x:
        add_box(bm, layer, (x0, y0, x1, y0 + 0.4), GRASS + h, GRASS + h + 0.6, MARBLE, MARBLE)
        add_box(bm, layer, (x0, y1 - 0.4, x1, y1), GRASS + h, GRASS + h + 0.6, MARBLE, MARBLE)
    else:
        add_box(bm, layer, (x0, y0, x0 + 0.4, y1), GRASS + h, GRASS + h + 0.6, MARBLE, MARBLE)
        add_box(bm, layer, (x1 - 0.4, y0, x1, y1), GRASS + h, GRASS + h + 0.6, MARBLE, MARBLE)
    del rim
    # The castellum aquae where it meets the walls: a square cistern under a dome.
    end = {"x": ((x0, (y0 + y1) / 2), (x1, (y0 + y1) / 2)),
           "y": (((x0 + x1) / 2, y0), ((x0 + x1) / 2, y1))}[a["axis"]]  # fmt: skip
    centre = rect_m(plan["site"]["rect"])
    mid = ((centre[0] + centre[2]) / 2, (centre[1] + centre[3]) / 2)
    near = min(end, key=lambda e: math.dist(e, mid))
    add_box(bm, layer, (near[0] - 3.0, near[1] - 3.0, near[0] + 3.0, near[1] + 3.0), GRASS - 1.0,
            GRASS + h + 0.6, TRAVERTINE, TRAVERTINE)  # fmt: skip
    for s in range(4):
        a0, a1 = math.pi / 2 * s / 4, math.pi / 2 * (s + 1) / 4
        top = GRASS + h + 0.6
        add_prism(bm, layer, near, top + 2.6 * math.sin(a0), top + 2.6 * math.sin(a1),
                  3.0 * math.cos(a0), 3.0 * math.cos(a1), 12, MARBLE, cap=s == 3)  # fmt: skip
    new_object("aqueduct", bm, materials, collection)


def cart_mesh(name: str, paint, materials):
    """A two-wheeled wooden cart along +x."""
    bm, layer = new_bmesh()
    add_box(bm, layer, (-1.4, -0.75, 1.0, 0.75), 0.55, 1.35, WOOD, WOOD)
    add_box(bm, layer, (-1.2, -0.6, 0.8, 0.6), 1.35, 1.6, paint, paint)
    add_box(bm, layer, (1.0, -0.05, 2.4, 0.05), 0.6, 0.7, WOOD, WOOD)
    for side in (-0.85, 0.85):
        add_tube(bm, layer, (-0.2, side - 0.06, 0.55), (-0.2, side + 0.06, 0.55), 0.55, WOOD, 10)
    return finish_mesh(name, bm, materials)


def brazier_mesh(name: str, lit: bool, materials):
    """A bronze brazier on three legs, burning when the lamps are on."""
    bm, layer = new_bmesh()
    for k in range(3):
        a = 2 * math.pi * k / 3
        add_beam(bm, layer, (0.35 * math.cos(a), 0.35 * math.sin(a), 0.0), (0.0, 0.0, 1.1), 0.06,
                 STEEL)  # fmt: skip
    add_prism(bm, layer, (0.0, 0.0), 1.05, 1.35, 0.25, 0.45, 8, (0.45, 0.30, 0.15))
    fire = (1.0, 0.55, 0.15) if lit else (0.25, 0.20, 0.18)
    add_prism(bm, layer, (0.0, 0.0), 1.3, 1.9 if lit else 1.4, 0.35, 0.0, 6, fire,
              EMISSIVE if lit else BASE)  # fmt: skip
    return finish_mesh(name, bm, materials)


def build_props(plan, materials, scene_collection) -> None:
    """Plants, benches, street lights and vehicles as instances of a few shared meshes."""
    season = plan["traits"]["season"]
    lit = plan["lighting"]["lamps_on"]

    def collection(name: str):
        new = bpy.data.collections.new(name)
        scene_collection.children.link(new)
        return new

    plants = collection("plants")
    relief = Relief(plan)
    variants = [plant_mesh(f"plant_variant_{k}", v, season, materials)
                for k, v in enumerate(plan["plants"]["variants"])]  # fmt: skip
    for k, (x, y, variant, scale) in enumerate(plan["plants"]["items"]):
        place(f"plant_{k:05d}", variants[variant], plants, x, y, CURB + relief.at(x, y), 0,
              scale / 1000)  # fmt: skip

    benches = collection("benches")
    bench = bench_mesh("bench", materials)
    for k, (x, y, heading) in enumerate(plan["benches"]):
        place(f"bench_{k:04d}", bench, benches, x, y, GRASS, heading)

    lamps = collection("lamps")
    if POLES:
        lamp = pole_mesh("lamp", lit, materials)
    elif LANTERNS:
        lamp = lantern_mesh("lamp", lit, materials)
    elif BRAZIERS:
        lamp = brazier_mesh("lamp", lit, materials)
    elif STONE_LANTERNS:
        lamp = toro_mesh("lamp", lit, materials)
    else:
        lamp = lamp_mesh("lamp", lit, materials)
    if not NO_LAMPS:
        for k, (x, y, heading) in enumerate(plan["lamps"]):
            place(f"lamp_{k:04d}", lamp, lamps, x, y, CURB, heading)
        street_lights(plan, lamps)

    vehicles = collection("vehicles")
    catalogue = plan["vehicles"]
    country = [poly_m(r["polygon"]) for r in plan["countryside"]["roads"]]
    meshes = {}
    for k, (x, y, heading, kind, paint) in enumerate(catalogue["items"]):
        name, length, width, height = catalogue["types"][kind]
        colour = catalogue["taxi"] if name == "taxi" else catalogue["paints"][paint]
        key = (kind, -1 if name == "taxi" else paint)
        if key not in meshes and TRACTORS:
            meshes[key] = tractor_mesh(f"tractor_{key[1]}", oklch(colour), materials,
                                       name != "car")  # fmt: skip
        if key not in meshes and CARTS:
            meshes[key] = cart_mesh(f"cart_{key[1]}", oklch(colour), materials)
        if key not in meshes:
            meshes[key] = vehicle_mesh(f"vehicle_{name}_{key[1]}", name, length * MM, width * MM,
                                       height * MM, oklch(colour), lit, materials)  # fmt: skip
        z = COUNTRY_ROAD_TOP if any(inside(r, x * MM, y * MM) for r in country) else 0.0
        place(f"vehicle_{k:04d}", meshes[key], vehicles, x, y, z, heading)
    # Cars parked in a metropolis's car parks, their lights off.
    name, length, width, height = catalogue["types"][0]
    for entry in plan["blocks"]:
        for lot in entry["lots"]:
            for k, (x, y, heading, paint) in enumerate(lot.get("cars", [])):
                key = ("parked", paint)
                if key not in meshes:
                    meshes[key] = vehicle_mesh(f"parked_{name}_{paint}", name, length * MM,
                                               width * MM, height * MM,
                                               oklch(catalogue["paints"][paint]), False,
                                               materials)  # fmt: skip
                place(f"parked_{lot['id']}_{k:02d}", meshes[key], vehicles, x, y, CURB + 0.03,
                      heading)  # fmt: skip


# ------------------------------------------------------------------ furniture and water


SIGNAL_RED, SIGNAL_AMBER, SIGNAL_GREEN = (1.0, 0.10, 0.06), (1.0, 0.62, 0.05), (0.15, 1.0, 0.35)
SIGNAL_OFF = (0.12, 0.12, 0.12)
MAST_HEIGHT = 5.4
MAST_REACH = 3.2
"""Traffic lights: a post this tall and an arm this long over the road."""
SHELTER_ROOF = (0.20, 0.42, 0.72)
HYDRANT = (0.80, 0.10, 0.08)
DUCK_BODY, DUCK_HEAD, BEAK = (0.52, 0.40, 0.26), (0.10, 0.36, 0.16), (0.98, 0.62, 0.10)
HULL_WOOD = (0.55, 0.36, 0.20)
WHITE = (0.94, 0.94, 0.92)
SAIL = (0.97, 0.96, 0.92)
PLANTER = (0.62, 0.50, 0.38)


def traffic_light_mesh(name: str, lit: tuple, materials):
    """A tall post at the origin with a mast arm reaching over the road towards the middle
    of the intersection (+x +y, once placed turned by its heading minus 45 degrees), a big
    signal head at its end and a small one on the post; the heads face -x and -y, the
    roads a corner post sees."""
    bm, layer = new_bmesh()
    add_box(bm, layer, (-0.09, -0.09, 0.09, 0.09), 0.0, MAST_HEIGHT, LAMP_POST, LAMP_POST)
    reach = MAST_REACH / math.sqrt(2)
    add_beam(bm, layer, (0.0, 0.0, MAST_HEIGHT - 0.1), (reach, reach, MAST_HEIGHT - 0.1), 0.14,
             LAMP_POST)  # fmt: skip
    for (cx, cy), z_top, size in (((reach, reach), MAST_HEIGHT - 0.25, 0.42),
                                  ((0.0, 0.0), 3.3, 0.2)):  # fmt: skip
        add_box(bm, layer, (cx - size / 2, cy - size / 2, cx + size / 2, cy + size / 2),
                z_top - size * 3.2, z_top, LAMP_POST, LAMP_POST)  # fmt: skip
        for k, colour in enumerate((SIGNAL_RED, SIGNAL_AMBER, SIGNAL_GREEN)):
            on = colour == lit
            paint, material = (colour, EMISSIVE) if on else (SIGNAL_OFF, BASE)
            z = z_top - size * (0.55 + k * 1.0)
            r = size * 0.32
            out = size / 2 + 0.04
            add_box(bm, layer, (cx - out, cy - r, cx - size / 2, cy + r), z - r, z + r, paint,
                    paint, material)  # fmt: skip
            add_box(bm, layer, (cx - r, cy - out, cx + r, cy - size / 2), z - r, z + r, paint,
                    paint, material)  # fmt: skip
    return finish_mesh(name, bm, materials)


def bus_stop_mesh(name: str, lit: bool, materials):
    """A glass shelter 4 m long along y, open towards +x (the road), with a bench and a sign."""
    bm, layer = new_bmesh()
    add_box(bm, layer, (-0.75, -2.0, -0.65, 2.0), 0.0, 2.4, CURTAIN_GLASS, CURTAIN_GLASS)
    for y in (-2.0, 1.92):
        add_box(bm, layer, (-0.75, y, 0.55, y + 0.08), 0.0, 2.4, CURTAIN_GLASS, CURTAIN_GLASS)
    for x, y in ((-0.75, -2.0), (-0.75, 1.92), (0.47, -2.0), (0.47, 1.92)):
        add_box(bm, layer, (x, y, x + 0.08, y + 0.08), 0.0, 2.4, STEEL, STEEL)
    add_box(bm, layer, (-0.85, -2.15, 0.75, 2.15), 2.4, 2.55, SHELTER_ROOF, SHELTER_ROOF)
    add_box(bm, layer, (-0.6, -1.6, -0.2, 1.6), 0.42, 0.5, WOOD, WOOD)
    ad = LIT_WINDOW if lit else (0.95, 0.85, 0.40)
    add_box(bm, layer, (-0.64, -1.4, -0.6, 0.2), 0.8, 2.0, ad, ad, EMISSIVE if lit else BASE)
    add_box(bm, layer, (0.6, 2.3, 0.68, 2.38), 0.0, 2.6, STEEL, STEEL)
    add_prism(bm, layer, (0.64, 2.34), 2.6, 3.0, 0.28, 0.28, 10, SHELTER_ROOF)
    return finish_mesh(name, bm, materials)


def hydrant_mesh(name: str, materials):
    bm, layer = new_bmesh()
    add_prism(bm, layer, (0, 0), 0.0, 0.55, 0.16, 0.16, 8, HYDRANT)
    add_prism(bm, layer, (0, 0), 0.55, 0.72, 0.18, 0.05, 8, HYDRANT)
    add_box(bm, layer, (-0.26, -0.06, 0.26, 0.06), 0.32, 0.44, HYDRANT, HYDRANT)
    return finish_mesh(name, bm, materials)


def dehors_mesh(name: str, colour, materials):
    """A café table with two chairs under an umbrella in the shop's accent colour; in a
    Roman town, a market stall under a striped awning, with amphorae."""
    bm, layer = new_bmesh()
    if STALLS:
        for x, y in ((-1.0, -0.7), (1.0, -0.7), (-1.0, 0.7), (1.0, 0.7)):
            add_box(bm, layer, (x - 0.05, y - 0.05, x + 0.05, y + 0.05), 0.0, 2.2, WOOD, WOOD)
        add_box(bm, layer, (-1.0, -0.6, 1.0, 0.6), 0.75, 0.9, WOOD, WOOD)
        for k in range(6):
            stripe = (0.95, 0.94, 0.90) if k % 2 == 0 else (0.20, 0.36, 0.66)
            x = -1.15 + 2.3 * k / 6
            add_box(bm, layer, (x, -0.85, x + 2.3 / 6, 0.85), 2.2, 2.28, stripe, stripe)
        for x in (-0.6, 0.0, 0.6):
            add_prism(bm, layer, (x, 0.0), 0.9, 1.25, 0.14, 0.2, 7, AMPHORA)
            add_prism(bm, layer, (x, 0.0), 1.25, 1.45, 0.2, 0.06, 7, AMPHORA)
        return finish_mesh(name, bm, materials)
    add_prism(bm, layer, (0, 0), 0.0, 0.72, 0.05, 0.05, 6, LAMP_POST)
    add_prism(bm, layer, (0, 0), 0.72, 0.76, 0.42, 0.42, 10, WHITE)
    for y in (-0.62, 0.62):
        add_box(bm, layer, (-0.2, y - 0.2, 0.2, y + 0.2), 0.42, 0.47, colour, colour)
        back = y + (0.2 if y > 0 else -0.2)
        add_box(bm, layer, (-0.2, min(y, back), 0.2, max(y, back) + 0.0), 0.0, 0.42, LAMP_POST,
                LAMP_POST)  # fmt: skip
        add_box(bm, layer, (-0.2, back - 0.03, 0.2, back + 0.03), 0.47, 0.9, colour, colour)
    add_prism(bm, layer, (0, 0), 0.76, 2.2, 0.03, 0.03, 6, WHITE)
    for k in range(8):
        a0, a1 = 2 * math.pi * k / 8, 2 * math.pi * (k + 1) / 8
        paint = colour if k % 2 == 0 else WHITE
        add_face(bm, layer, ((math.cos(a0), math.sin(a0), 1.95), (math.cos(a1), math.sin(a1), 1.95),
                             (0, 0, 2.3)), paint)  # fmt: skip
    return finish_mesh(name, bm, materials)


def kiosk_mesh(name: str, colour, lit: bool, materials):
    """A small newsstand or ice-cream kiosk serving towards +x."""
    bm, layer = new_bmesh()
    add_box(bm, layer, (-1.2, -1.2, 1.2, 1.2), 0.0, 2.6, colour, colour)
    walls((-1.2, -1.2, 1.2, 1.2))[1].quad(bm, layer, 0.15, 0.85, 0.95, 2.0, 0.03,
                                          LIT_WINDOW if lit else GLASS,
                                          EMISSIVE if lit else BASE)  # fmt: skip
    add_box(bm, layer, (1.2, -1.1, 1.55, 1.1), 0.9, 0.98, WHITE, WHITE)
    for k in range(6):
        y0, y1 = -1.2 + 2.4 * k / 6, -1.2 + 2.4 * (k + 1) / 6
        paint = WHITE if k % 2 else colour
        add_face(bm, layer, ((1.2, y0, 2.35), (1.2, y1, 2.35), (1.9, y1, 2.0), (1.9, y0, 2.0)),
                 paint)  # fmt: skip
    add_box(bm, layer, (-1.4, -1.4, 1.4, 1.4), 2.6, 2.75, WHITE, WHITE)
    sign = EMISSIVE if lit else BASE
    add_box(bm, layer, (-0.8, -0.1, 0.8, 0.1), 2.75, 3.25, colour, colour, sign)
    return finish_mesh(name, bm, materials)


def planter_mesh(name: str, season: str, materials):
    bm, layer = new_bmesh()
    add_box(bm, layer, (-0.45, -0.45, 0.45, 0.45), 0.0, 0.5, PLANTER, (0.36, 0.25, 0.14))
    if season == "winter":
        add_blob(bm, layer, (0, 0), 0.5, 1.2, 0.42, 6, (0.10, 0.26, 0.14))
        return finish_mesh(name, bm, materials)
    add_blob(bm, layer, (0, 0), 0.45, 1.05, 0.4, 6, (0.18, 0.46, 0.12))
    for k, (x, y) in enumerate(((-0.2, -0.15), (0.18, -0.2), (0.0, 0.2), (0.22, 0.15))):
        flower = FLOWERS[k % len(FLOWERS)]
        add_box(bm, layer, (x - 0.09, y - 0.09, x + 0.09, y + 0.09), 0.9, 1.08, flower, flower)
    return finish_mesh(name, bm, materials)


def bicycle_mesh(name: str, paint, materials):
    """A bicycle 1.8 m long along x, wheels as octagons in the xz plane."""
    bm, layer = new_bmesh()
    radius, hub_z = 0.34, 0.34
    for cx in (-0.55, 0.55):
        ring = [(cx + radius * math.cos(2 * math.pi * k / 8), 0.0,
                 hub_z + radius * math.sin(2 * math.pi * k / 8)) for k in range(8)]  # fmt: skip
        for k in range(8):
            add_beam(bm, layer, ring[k], ring[(k + 1) % 8], 0.06, TYRE)
    rear, front = (-0.55, 0.0, hub_z), (0.55, 0.0, hub_z)
    seat, head, crank = (-0.2, 0.0, 0.9), (0.38, 0.0, 0.95), (-0.05, 0.0, hub_z)
    for a, b in ((rear, seat), (seat, crank), (crank, rear), (crank, head), (seat, head),
                 (head, front)):  # fmt: skip
        add_beam(bm, layer, a, b, 0.05, paint)
    add_box(bm, layer, (-0.32, -0.08, -0.08, 0.08), 0.92, 0.98, TYRE, TYRE)
    add_beam(bm, layer, (0.4, -0.28, 1.05), (0.4, 0.28, 1.05), 0.04, LAMP_POST)
    return finish_mesh(name, bm, materials)


def hull(bm, layer, length, width, depth, freeboard, colour, deck_colour, bow: float = 0.3):
    """A boat hull along x: a pointed bow at +x, a square stern, flat deck at `freeboard`."""
    hl, hw = length / 2, width / 2
    top = [(-hl, -hw), (hl - length * bow, -hw), (hl, 0.0), (hl - length * bow, hw), (-hl, hw)]
    low = [(x * 0.85, y * 0.6) for x, y in top]
    for k in range(len(top)):
        j = (k + 1) % len(top)
        add_face(bm, layer, ((*low[k], -depth), (*low[j], -depth), (*top[j], freeboard),
                             (*top[k], freeboard)), colour)  # fmt: skip
    add_face(bm, layer, [(*p, freeboard) for p in top], deck_colour)


def galley(bm, layer, length: float, width: float, paint) -> None:
    """A Roman galley: a long low hull with a curled stern, a row of oars on each side and
    a square sail striped in the boat's paint."""
    hull(bm, layer, length, width, 0.5, 1.0, HULL_WOOD, WOOD, 0.2)
    add_box(bm, layer, (-length / 2 - 0.6, -0.3, -length / 2 + 0.6, 0.3), 1.0, 2.6, HULL_WOOD,
            HULL_WOOD)  # fmt: skip
    for side in (-1, 1):
        for k in range(9):
            x = -length / 2 + length * (k + 1.5) / 11
            oar = (x - 0.6, side * (width / 2 + 2.4), -0.1)
            add_beam(bm, layer, (x, side * width / 2, 0.9), oar, 0.08, WOOD)
    add_prism(bm, layer, (0.0, 0.0), 1.0, 9.0, 0.15, 0.12, 6, WOOD)
    for k in range(4):
        stripe = paint if k % 2 == 0 else (0.95, 0.92, 0.84)
        add_box(bm, layer, (-0.08, -2.4, 0.08, 2.4), 3.6 + 1.25 * k, 3.6 + 1.25 * (k + 1), stripe,
                stripe)  # fmt: skip


def boat_mesh(name: str, kind: str, length, width, paint, lit: bool, materials):
    """Boats along +x centred on the origin, floating at z = 0."""
    bm, layer = new_bmesh()
    if SAMPANS and kind != "rowboat":
        sampan(bm, layer, min(12.0, max(8.0, length * 0.5)), paint)
        return finish_mesh(name, bm, materials)
    if GALLEYS and kind != "rowboat":
        galley(bm, layer, max(14.0, length * 0.6), max(3.6, width * 0.6), paint)
        return finish_mesh(name, bm, materials)
    if kind == "rowboat":
        hull(bm, layer, length, width, 0.2, 0.35, paint, HULL_WOOD, 0.28)
        for x in (-0.6, 0.5):
            add_box(bm, layer, (x - 0.15, -width / 2 + 0.1, x + 0.15, width / 2 - 0.1), 0.35, 0.42,
                    WOOD, WOOD)  # fmt: skip
        add_beam(bm, layer, (-0.1, -width / 2 - 0.1, 0.45), (-0.9, -width / 2 - 0.7, 0.0), 0.06,
                 WOOD)  # fmt: skip
        add_beam(bm, layer, (-0.1, width / 2 + 0.1, 0.45), (-0.9, width / 2 + 0.7, 0.0), 0.06, WOOD)
    elif kind == "sailboat":
        hull(bm, layer, length, width, 0.5, 0.6, WHITE, HULL_WOOD, 0.32)
        add_ring(bm, layer, (-length / 2, -width / 2, length / 2 - length * 0.32, width / 2),
                 0.45, 0.6, 0.02, paint, paint)  # fmt: skip
        add_box(bm, layer, (-1.6, -0.8, 0.6, 0.8), 0.6, 1.2, WHITE, WHITE)
        mast = (0.9, 0.0)
        add_prism(bm, layer, mast, 0.6, 9.5, 0.08, 0.06, 6, WHITE)
        add_face(bm, layer, ((0.85, 0.0, 1.6), (-2.9, 0.0, 1.6), (0.85, 0.0, 9.2)), SAIL)
        add_face(bm, layer, ((0.95, 0.0, 1.4), (3.2, 0.0, 0.9), (0.95, 0.0, 8.6)), SAIL)
    elif kind == "cargo":
        hull(bm, layer, length, width, 1.4, 1.6, paint, (0.50, 0.20, 0.16), 0.14)
        hw = width / 2 - 0.5
        add_box(bm, layer, (-length / 2 + 1.0, -hw, -length / 2 + 6.0, hw), 1.6, 8.0, WHITE,
                WHITE)  # fmt: skip
        add_box(bm, layer, (-length / 2 + 1.2, -hw - 0.05, -length / 2 + 5.8, hw + 0.05), 6.6,
                7.4, LIT_WINDOW if lit else GLASS, WHITE, EMISSIVE if lit else BASE)  # fmt: skip
        x = -length / 2 + 7.0
        k = 0
        while x + 6.0 <= length / 2 - length * 0.14:
            for row, y in enumerate((-hw + 1.2, 0.0, hw - 1.2)):
                colour = CONTAINER_PAINT[(k + row) % len(CONTAINER_PAINT)]
                for level in range(1 + (k + row) % 2):
                    z = 1.6 + level * 2.5
                    add_box(bm, layer, (x, y - 1.2, x + 6.0, y + 1.2), z, z + 2.4, colour, colour)
            x += 6.3
            k += 1
    else:
        hull(bm, layer, length, width, 1.2, 1.4, paint, (0.66, 0.66, 0.64), 0.12)
        hw = width / 2 - 0.6
        add_box(bm, layer, (-length / 2 + 2.0, -hw, length * 0.18, hw), 1.4, 4.2, WHITE, WHITE)
        add_box(bm, layer, (-length / 2 + 4.0, -hw + 0.6, length * 0.05, hw - 0.6), 4.2, 6.6,
                WHITE, WHITE)  # fmt: skip
        add_box(bm, layer, (-length * 0.02, -hw + 1.2, length * 0.08, hw - 1.2), 6.6, 7.8,
                CURTAIN_GLASS, WHITE)  # fmt: skip
        for z0, z1 in ((2.4, 3.4), (4.9, 5.8)):
            for y in (-hw - 0.03, hw + 0.03):
                add_box(bm, layer, (-length / 2 + 4.5, y - 0.02, length * 0.04, y + 0.02), z0, z1,
                        LIT_WINDOW if lit else GLASS, LIT_WINDOW if lit else GLASS,
                        EMISSIVE if lit else BASE)  # fmt: skip
        add_prism(bm, layer, (-length * 0.22, 0.0), 6.6, 9.4, 1.0, 0.9, 10, paint)
        add_prism(bm, layer, (-length * 0.22, 0.0), 9.4, 9.9, 0.9, 0.9, 10, TYRE)
    return finish_mesh(name, bm, materials)


def duck_mesh(name: str, materials):
    bm, layer = new_bmesh()
    add_blob(bm, layer, (0, 0), -0.04, 0.2, 0.17, 6, DUCK_BODY)
    add_prism(bm, layer, (0.12, 0), 0.14, 0.24, 0.05, 0.05, 6, DUCK_HEAD)
    add_blob(bm, layer, (0.15, 0), 0.22, 0.36, 0.08, 6, DUCK_HEAD)
    add_box(bm, layer, (0.2, -0.03, 0.29, 0.03), 0.27, 0.3, BEAK, BEAK)
    return finish_mesh(name, bm, materials)


def jetty(bm, layer, rect, top: float) -> None:
    """A plank deck on posts down to the river bed."""
    x0, y0, x1, y1 = rect
    along_x = x1 - x0 > y1 - y0
    length = (x1 - x0) if along_x else (y1 - y0)
    step = 0.5
    k = 0
    while k * step < length - 0.01:
        a, b = k * step, min(length, (k + 1) * step - 0.06)
        plank = (x0 + a, y0, x0 + b, y1) if along_x else (x0, y0 + a, x1, y0 + b)
        add_box(bm, layer, plank, top - 0.12, top, DECK, WOOD if k % 2 else DECK)
        k += 1
    posts = max(2, round(length / 2.5) + 1)
    for k in range(posts):
        t = length * k / (posts - 1)
        for side in (0, 1):
            if along_x:
                px, py = min(x1 - 0.12, x0 + t), (y0 if side == 0 else y1 - 0.24)
            else:
                px, py = (x0 if side == 0 else x1 - 0.24), min(y1 - 0.12, y0 + t)
            add_box(bm, layer, (px, py, px + 0.24, py + 0.24), RIVER_BED, top + 0.5, DECK, DECK)


def foam(bm, layer, plan) -> None:
    """A light ribbon of foam where the water meets the river banks, the canal quays and
    the promenade."""
    water = plan["water"]
    site = rect_m(plan["site"]["rect"])
    z = WATER_LEVEL + 0.012
    if water["river"]:
        outer = river_outline(water["river"], WATER_REACH)
        inner = river_outline(water["river"], -0.3)
        x0, y0, x1, y1 = site

        def clamp(p):
            return (min(x1, max(x0, p[0])), min(y1, max(y0, p[1])))

        for edge in (0, 1):
            a, b = outer[edge], inner[edge]
            for k in range(len(a) - 1):
                quad = (a[k], b[k], b[k + 1], a[k + 1])
                if not edge:
                    quad = quad[1::-1] + quad[:1:-1]
                if any(x0 <= p[0] <= x1 and y0 <= p[1] <= y1 for p in quad):
                    add_face(bm, layer, [(*clamp(p), z) for p in quad], FOAM, GLOSS)
    if water["kind"] == "canal":
        for rect in water["rects"]:
            x0, y0, x1, y1 = rect_m(rect)
            sx0, sy0, sx1, sy1 = site
            x0, y0, x1, y1 = max(x0, sx0), max(y0, sy0), min(x1, sx1), min(y1, sy1)
            if water["line"][0] == "h":
                strips = ((x0, y0, x1, y0 + 0.5), (x0, y1 - 0.5, x1, y1))
            else:
                strips = ((x0, y0, x0 + 0.5, y1), (x1 - 0.5, y0, x1, y1))
            for strip in strips:
                add_box(bm, layer, strip, z - 0.01, z, FOAM, FOAM, GLOSS)
    for piece in plan["site"]["promenade"]:
        x0, y0, x1, y1 = rect_m(piece)
        strip = {
            "north": (x0, y1, x1, y1 + 0.8),
            "south": (x0, y0 - 0.8, x1, y0),
            "east": (x1, y0, x1 + 0.8, y1),
            "west": (x0 - 0.8, y0, x0, y1),
        }[water["side"]]
        add_box(bm, layer, strip, z - 0.01, z, FOAM, FOAM, GLOSS)


def build_street_life(plan, materials, scene_collection) -> None:
    """Street furniture, jetties, boats, ducks and foam: shared meshes, instanced."""
    season = plan["traits"]["season"]
    lit = plan["lighting"]["lamps_on"]
    accents = [oklch(c) for c in plan["traits"]["palette"]["accents"]]
    paints = [oklch(c) for c in plan["vehicles"]["paints"]]
    furniture = plan["furniture"]
    collection = bpy.data.collections.new("street_life")
    scene_collection.children.link(collection)
    cache: dict = {}

    def mesh(key, make):
        if key not in cache:
            cache[key] = make()
        return cache[key]

    for k, (x, y, heading) in enumerate(furniture["traffic_lights"]):
        # Alternate corners show red and green, so crossing roads take turns.
        signal = SIGNAL_RED if (heading + 45) // 90 % 2 == 1 else SIGNAL_GREEN
        name = "traffic_light_red" if signal == SIGNAL_RED else "traffic_light_green"
        shape = mesh(name, lambda n=name, s=signal: traffic_light_mesh(n, s, materials))
        place(f"traffic_light_{k:03d}", shape, collection, x, y, CURB, heading - 45)
    for k, (x, y, heading) in enumerate(furniture["bus_stops"]):
        shape = mesh("bus_stop", lambda: bus_stop_mesh("bus_stop", lit, materials))
        place(f"bus_stop_{k:03d}", shape, collection, x, y, CURB, heading)
    for k, (x, y, heading) in enumerate(furniture["hydrants"]):
        shape = mesh("hydrant", lambda: hydrant_mesh("hydrant", materials))
        place(f"hydrant_{k:03d}", shape, collection, x, y, CURB, heading)
    for k, (x, y, heading, accent) in enumerate(furniture["dehors"]):
        name = f"dehors_{accent}"
        shape = mesh(name, lambda n=name, a=accent: dehors_mesh(n, accents[a], materials))
        place(f"dehors_{k:03d}", shape, collection, x, y, CURB, heading)
    for k, (x, y, heading, accent) in enumerate(furniture["kiosks"]):
        name = f"kiosk_{accent}"
        shape = mesh(name, lambda n=name, a=accent: kiosk_mesh(n, accents[a], lit, materials))
        place(f"kiosk_{k:03d}", shape, collection, x, y, CURB, heading)
    for k, (x, y, heading) in enumerate(furniture["planters"]):
        shape = mesh("planter", lambda: planter_mesh("planter", season, materials))
        place(f"planter_{k:03d}", shape, collection, x, y, CURB, heading)
    for k, (x, y, heading, paint) in enumerate(furniture["bicycles"]):
        name = f"bicycle_{paint}"
        shape = mesh(name, lambda n=name, p=paint: bicycle_mesh(n, paints[p], materials))
        place(f"bicycle_{k:03d}", shape, collection, x, y, CURB, heading)

    life = plan["water_life"]
    for k, (x, y, heading, kind, paint) in enumerate(life["boats"]):
        name, length, width = life["boat_types"][kind]
        key = f"boat_{name}_{paint}"
        shape = mesh(key, lambda n=key, t=name, a=length, b=width, p=paint: boat_mesh(
            n, t, a * MM, b * MM, paints[p], lit, materials))  # fmt: skip
        place(f"boat_{k:03d}", shape, collection, x, y, WATER_LEVEL, heading)
    for k, (x, y, heading) in enumerate(life["ducks"]):
        shape = mesh("duck", lambda: duck_mesh("duck", materials))
        ponds = [rect_m(b["park"]["pond"]) for b in plan["blocks"]
                 if b["kind"] == "park" and b["park"]["pond"]]  # fmt: skip
        on_pond = any(p[0] <= x * MM <= p[2] and p[1] <= y * MM <= p[3] for p in ponds)
        place(f"duck_{k:03d}", shape, collection, x, y, GRASS + 0.17 if on_pond else WATER_LEVEL,
              heading)  # fmt: skip
    bm, layer = new_bmesh()
    for rect in life["jetties"]:
        top = CURB if plan["water"]["kind"] == "sea" else 0.15
        if plan["traits"]["cliffs"]:
            rect = cliff_jetty(plan, rect)
        jetty(bm, layer, rect_m(rect), top)
    foam(bm, layer, plan)
    new_object("jetties_and_foam", bm, materials, collection)


# ------------------------------------------------------------------- special buildings


BULLET = ((0.0, 0.80), (0.12, 0.93), (0.30, 1.0), (0.48, 0.97), (0.62, 0.88), (0.74, 0.74),
          (0.84, 0.56), (0.92, 0.36), (0.97, 0.18), (1.0, 0.0))  # fmt: skip
"""Radius over half the base side, by share of the height: a bullet's ogive."""
FACETS = 16
STAINED = ((0.85, 0.25, 0.25), (0.25, 0.45, 0.85), (0.95, 0.75, 0.20), (0.35, 0.70, 0.35))
CINEMA_BULBS = (1.0, 0.86, 0.45)


def _profile(points, t: float) -> float:
    for (t0, r0), (t1, r1) in zip(points, points[1:], strict=False):
        if t <= t1:
            return r0 + (r1 - r0) * (t - t0) / (t1 - t0)
    return points[-1][1]


def pane(bm, layer, corners, frame, glass, material) -> None:
    """A facet in the frame colour with a slightly smaller pane of glass just in front."""
    add_face(bm, layer, corners, frame)
    a, b, c = (Vector(p) for p in corners[:3])
    normal = (b - a).cross(c - b).normalized()
    centre = sum((Vector(p) for p in corners), Vector()) / len(corners)
    inner = [tuple(centre + (Vector(p) - centre) * 0.8 + normal * 0.05) for p in corners]
    add_face(bm, layer, inner, glass, material)


def ring_tower(
    bm,
    layer,
    centre,
    base,
    floor_h,
    floors,
    radius_at,
    colours,
    windows,
    segments: int = FACETS,
    spiral: bool = True,
) -> float:
    """Floors as bands of glass facets between radii `radius_at(floor share)`; lit facets
    glow, and a spiral of facets in the wall colour winds up the tower. Returns its top."""
    cx, cy = centre
    for floor in range(floors):
        z0, z1 = base + floor * floor_h, base + (floor + 1) * floor_h
        r0, r1 = radius_at(floor / floors), radius_at((floor + 1) / floors)
        for k in range(segments):
            a0, a1 = 2 * math.pi * k / segments, 2 * math.pi * (k + 1) / segments
            lit = windows.next_is_lit()
            corners = ((cx + r0 * math.cos(a0), cy + r0 * math.sin(a0), z0),
                       (cx + r0 * math.cos(a1), cy + r0 * math.sin(a1), z0),
                       (cx + r1 * math.cos(a1), cy + r1 * math.sin(a1), z1),
                       (cx + r1 * math.cos(a0), cy + r1 * math.sin(a0), z1))  # fmt: skip
            if spiral and (k + floor // 2) % 8 == 0:
                add_face(bm, layer, corners, colours["wall"])
                continue
            glass, material = (LIT_WINDOW, EMISSIVE) if lit else (CURTAIN_GLASS, BASE)
            pane(bm, layer, corners, colours["trim"], glass, material)
        if floor % 3 == 2:
            add_prism(bm, layer, centre, z1 - 0.12, z1, r1 + 0.08, r1 + 0.08, segments,
                      colours["trim"], cap=False)  # fmt: skip
    return base + floors * floor_h


GLASS_MATERIAL = BASE
"""Material of unlit curtain glass: a style's look may make it glossy."""
TOWER_BAND = (0.16, 0.17, 0.20)
FIN = (0.90, 0.92, 0.94)
PODIUM_FLOORS = 2


def square(s: float) -> list[tuple[float, float]]:
    return [(-s, -s), (s, -s), (s, s), (-s, s)]


def octagon(s: float, cut: float) -> list[tuple[float, float]]:
    """A square of half side s with its corners cut by `cut` of s (0 < cut < 1)."""
    c = s * cut
    return [(-s + c, -s), (s - c, -s), (s, -s + c), (s, s - c), (s - c, s), (-s + c, s),
            (-s, s - c), (-s, -s + c)]  # fmt: skip


def shaft(bm, layer, b, centre, base, floors, outline_at, colours, windows) -> float:
    """Floors of curtain wall round an outline that may change with height:
    `outline_at(share)` gives the corners (offsets from `centre`, counter-clockwise, as
    many at every height). A pane per bay, lit or glass; a flat cap. Returns the top."""
    floor_h = b["floor_height"] * MM
    cx, cy = centre
    for floor in range(floors):
        z0, z1 = base + floor * floor_h, base + (floor + 1) * floor_h
        o0, o1 = outline_at(floor / floors), outline_at((floor + 1) / floors)
        n = len(o0)
        for k in range(n):
            j = (k + 1) % n
            bays = max(1, round(math.dist(o0[k], o0[j]) / (b["bay"] * MM)))
            for i in range(bays):
                t0, t1 = i / bays, (i + 1) / bays

                def at(o, t, k=k, j=j):
                    return cx + o[k][0] + (o[j][0] - o[k][0]) * t, cy + o[k][1] + (
                        o[j][1] - o[k][1]
                    ) * t

                lit = windows.next_is_lit()
                corners = ((*at(o0, t0), z0), (*at(o0, t1), z0), (*at(o1, t1), z1),
                           (*at(o1, t0), z1))  # fmt: skip
                if lit:
                    glass, material = (lit if isinstance(lit, tuple) else LIT_WINDOW), EMISSIVE
                else:
                    glass, material = CURTAIN_GLASS, GLASS_MATERIAL
                pane(bm, layer, corners, colours["trim"], glass, material)
    top = base + floors * floor_h
    cap = outline_at(1.0)
    add_face(bm, layer, [(cx + x, cy + y, top) for x, y in cap], colours["roof"])
    return top


def band(bm, layer, centre, outline, z0, z1, colour) -> None:
    """A band just proud of a tower's outline."""
    cx, cy = centre
    ring = [(cx + x, cy + y) for x, y in outline]
    add_band(bm, layer, ring, z0, z1, 0.25, colour, colour)


def spire(bm, layer, centre, z: float, height: float, radius: float, colour) -> None:
    add_prism(bm, layer, centre, z, z + height, radius, 0.06, 6, colour)


def iconic_tower(bm, layer, b, rect, base, colours, windows) -> bool:
    """The metropolis's towers (docs/plan-format.md, "Styles"); False for other shapes."""
    shape = b["shape"]
    if shape not in ("tubes", "rings", "sail", "taipei", "deco", "oneworld", "dome", "fins"):
        return False
    x0, y0, x1, y1 = rect
    centre, half = ((x0 + x1) / 2, (y0 + y1) / 2), (x1 - x0) / 2
    floors, floor_h = b["floors"], b["floor_height"] * MM
    if b.get("podium"):
        lot = rect_m(b["footprint"])
        top = base + PODIUM_FLOORS * 4.2
        add_box(bm, layer, lot, base, top, colours["wall"], FLAT_ROOF)
        add_ring(bm, layer, lot, base + 0.6, top - 1.2, 0.04, CURTAIN_GLASS, CURTAIN_GLASS)
        add_ring(bm, layer, lot, top - 0.4, top, 0.15, colours["trim"], colours["trim"])
    if shape == "tubes":
        # Stacked tubes: the full square, then two thirds of it, then one corner third.
        third = 2 * half / 3
        sections = ((0.0, 0.45, [(-half, -half), (half, -half), (half, half), (-half, half)]),
                    (0.45, 0.75, [(-half, -half), (half - third, -half), (half - third, half),
                                  (-half, half)]),
                    (0.75, 1.0, [(-half, -half), (-half + third, -half),
                                 (-half + third, half - third),
                                 (-half, half - third)]))  # fmt: skip
        z = base
        for t0, t1, outline in sections:
            count = max(1, round(floors * (t1 - t0)))
            z = shaft(bm, layer, b, centre, z, count, lambda t, o=outline: o, colours, windows)
            band(bm, layer, centre, outline, z - 0.9, z, TOWER_BAND)
        tip = (centre[0] - half + third / 2, centre[1] - half + third / 2)
        for dx in (-third / 4, third / 4):
            spire(bm, layer, (tip[0] + dx, tip[1]), z, 14.0, 0.25, STEEL)
    elif shape == "rings":
        z = base
        for t0, t1, share in ((0.0, 0.45, 1.0), (0.45, 0.78, 0.84), (0.78, 1.0, 0.68)):
            count = max(1, round(floors * (t1 - t0)))
            z = ring_tower(bm, layer, centre, z, floor_h, count, lambda t, s=share: half * s,
                           colours, windows, 24, spiral=False)  # fmt: skip
            add_prism(bm, layer, centre, z, z + 0.5, half * share + 0.3, half * share + 0.3, 24,
                      TOWER_BAND)  # fmt: skip
        spire(bm, layer, centre, z + 0.5, 22.0, 0.35, STEEL)
    elif shape == "sail":

        def sail(t):
            w = half * (1 - 0.5 * t)
            return [(-half, -half), (w, -half), (w, half * (1 - 0.25 * t)), (-half, half)]

        z = shaft(bm, layer, b, centre, base, floors, sail, colours, windows)
        # A slanting crown: a fin rising from the back edge.
        cx, cy = centre
        w = half * 0.5
        add_face(bm, layer, ((cx - half, cy - half, z), (cx + w, cy - half, z),
                             (cx - half, cy - half, z + floors * floor_h * 0.12)), FIN)  # fmt: skip
        add_face(bm, layer, ((cx - half, cy - half, z + floors * floor_h * 0.12),
                             (cx + w, cy - half, z), (cx - half, cy - half, z)), FIN)  # fmt: skip
    elif shape == "taipei":
        base_floors = max(2, floors // 5)
        z = shaft(bm, layer, b, centre, base, base_floors,
                  lambda t: square(half * (1 - 0.25 * t)), colours, windows)  # fmt: skip
        segments = 8
        per = max(1, (floors - base_floors) // segments)
        for _ in range(segments):
            z = shaft(bm, layer, b, centre, z, per,
                      lambda t: square(half * (0.6 + 0.16 * t)), colours, windows)  # fmt: skip
            band(bm, layer, centre, square(half * 0.76), z - 0.4, z, colours["accent"])
        add_prism(bm, layer, centre, z, z + 6.0, half * 0.4, half * 0.25, 8, colours["trim"])
        spire(bm, layer, centre, z + 6.0, 24.0, 0.5, STEEL)
    elif shape == "deco":
        z = base
        for t0, t1, share in ((0.0, 0.5, 1.0), (0.5, 0.72, 0.78), (0.72, 0.88, 0.58),
                              (0.88, 1.0, 0.4)):  # fmt: skip
            count = max(1, round(floors * (t1 - t0)))
            z = shaft(bm, layer, b, centre, z, count, lambda t, s=share: square(half * s),
                      colours, windows)  # fmt: skip
            band(bm, layer, centre, square(half * share), z - 0.7, z, FIN)
        add_prism(bm, layer, centre, z, z + 8.0, half * 0.3, half * 0.12, 8, FIN)
        spire(bm, layer, centre, z + 8.0, 18.0, 0.3, STEEL)
    elif shape == "oneworld":
        z = shaft(bm, layer, b, centre, base, floors,
                  lambda t: octagon(half * (1 - 0.38 * t), 0.04 + 0.46 * t), colours,
                  windows)  # fmt: skip
        band(bm, layer, centre, octagon(half * 0.62, 0.5), z - 0.8, z, TOWER_BAND)
        add_prism(bm, layer, centre, z, z + 3.0, half * 0.35, half * 0.3, 8, colours["trim"])
        spire(bm, layer, centre, z + 3.0, floors * floor_h * 0.3, 0.45, FIN)
    elif shape == "dome":
        z = shaft(bm, layer, b, centre, base, floors, lambda t: octagon(half, 0.3), colours,
                  windows)  # fmt: skip
        band(bm, layer, centre, octagon(half, 0.3), z - 0.8, z, FIN)
        r = half * 0.7
        steps = 5
        for k in range(steps):
            a0, a1 = math.pi / 2 * k / steps, math.pi / 2 * (k + 1) / steps
            add_prism(bm, layer, centre, z + r * math.sin(a0), z + r * math.sin(a1),
                      r * math.cos(a0), r * math.cos(a1), 12, FIN, cap=k == steps - 1)  # fmt: skip
        spire(bm, layer, centre, z + r * 0.95, 8.0, 0.3, STEEL)
    else:  # fins
        z = shaft(bm, layer, b, centre, base, floors, lambda t: square(half), colours, windows)
        cx, cy = centre
        for wall in walls((cx - half, cy - half, cx + half, cy + half)):
            for i in range(1, 5):
                t = i / 5
                add_box(bm, layer, wall.slab(t - 0.18 / wall.length, t + 0.18 / wall.length, 0.0,
                                             0.7), base + 4.0, z + 1.5, FIN, FIN)  # fmt: skip
        add_ring(bm, layer, (cx - half + 0.3, cy - half + 0.3, cx + half - 0.3, cy + half - 0.3),
                 z, z + 1.2, 0.3, FIN, FIN)  # fmt: skip
    return True


WATER_TOWER = (0.46, 0.30, 0.18)
WATER_TOWER_ROOF = (0.30, 0.20, 0.14)
HELIPAD = (0.26, 0.27, 0.29)
HELIPAD_MARK = (0.95, 0.95, 0.92)
HELIPAD_RING = (0.98, 0.78, 0.10)
HELICOPTER = (0.95, 0.70, 0.10)


def water_tower(bm, layer, centre, z: float) -> None:
    """A wooden water tank on four legs under a conical roof, New York style."""
    cx, cy = centre
    for dx, dy in ((-0.9, -0.9), (0.9, -0.9), (0.9, 0.9), (-0.9, 0.9)):
        add_prism(bm, layer, (cx + dx, cy + dy), z, z + 2.0, 0.08, 0.08, 4, STEEL)
    add_prism(bm, layer, centre, z + 2.0, z + 4.4, 1.35, 1.3, 10, WATER_TOWER)
    add_prism(bm, layer, centre, z + 4.4, z + 5.5, 1.5, 0.0, 10, WATER_TOWER_ROOF)


def heliport(bm, layer, rect, z: float, helicopter: bool) -> None:
    """A round pad with a yellow ring and a white H on a roof, sometimes with a helicopter."""
    x0, y0, x1, y1 = rect
    centre = ((x0 + x1) / 2, (y0 + y1) / 2)
    r = min(9.0, min(x1 - x0, y1 - y0) * 0.42)
    pad = z + 1.0
    add_prism(bm, layer, centre, z, pad, r, r, 16, HELIPAD)
    add_prism(bm, layer, centre, pad, pad + 0.02, r * 0.86, r * 0.86, 24, HELIPAD_RING)
    add_prism(bm, layer, centre, pad, pad + 0.03, r * 0.78, r * 0.78, 24, HELIPAD)
    cx, cy = centre
    s = r * 0.32
    for box in ((cx - s, cy - s, cx - s * 0.6, cy + s), (cx + s * 0.6, cy - s, cx + s, cy + s),
                (cx - s * 0.6, cy - s * 0.15, cx + s * 0.6, cy + s * 0.15)):  # fmt: skip
        add_box(bm, layer, box, pad + 0.03, pad + 0.05, HELIPAD_MARK, HELIPAD_MARK)
    if helicopter:
        hx, hy = cx + r * 0.2, cy
        add_prism(bm, layer, (hx, hy), pad + 0.3, pad + 1.9, 1.0, 0.8, 8, HELICOPTER)
        add_beam(bm, layer, (hx - 0.6, hy, pad + 1.3), (hx - 5.0, hy, pad + 1.6), 0.35, HELICOPTER)
        add_box(bm, layer, (hx - 0.1, hy - 4.5, hx + 0.1, hy + 4.5), pad + 2.1, pad + 2.18,
                STEEL, STEEL)  # fmt: skip
        add_box(bm, layer, (hx - 4.5, hy - 0.1, hx + 4.5, hy + 0.1), pad + 2.1, pad + 2.18,
                STEEL, STEEL)  # fmt: skip


def arch(bm, layer, wall: Wall, t0: float, t1: float, z: float, colour) -> None:
    """A round arch over a window, as a fan of five facets in front of the wall."""
    half = (t1 - t0) / 2
    rise = half * wall.length * 0.8
    angles = [math.pi * k / 6 for k in range(7)]
    points = [(*wall.point(t0 + half - half * math.cos(a), 0, 0.06)[:2], z + rise * math.sin(a))
              for a in angles]  # fmt: skip
    add_face(bm, layer, points, colour)


def skyscraper(bm, layer, b, rect, base, colours, windows) -> None:
    x0, y0, x1, y1 = rect
    centre, half = ((x0 + x1) / 2, (y0 + y1) / 2), (x1 - x0) / 2
    floor_h, floors = b["floor_height"] * MM, b["floors"]
    height = floors * floor_h
    add_prism(bm, layer, centre, base, base + 0.3, half + 2.0, half + 2.0, FACETS, PLAZA)
    if iconic_tower(bm, layer, b, rect, base, colours, windows):
        return
    if b["shape"] == "bullet":
        ring_tower(bm, layer, centre, base, floor_h, floors - 3,
                   lambda t: half * _profile(BULLET, t * (floors - 3) / floors), colours,
                   windows)  # fmt: skip
        top = base + (floors - 3) * floor_h
        r = half * _profile(BULLET, (floors - 3) / floors)
        add_prism(bm, layer, centre, top, base + height, r, 0, FACETS, colours["accent"])
        add_prism(bm, layer, centre, base + height - 1.0, base + height + 6.0, 0.25, 0.05, 6,
                  STEEL)  # fmt: skip
    elif b["shape"] == "pyramid":
        # An extended pyramid: square floors tapering to a spire, with windows on each face.
        for floor in range(floors):
            z0 = base + floor * floor_h
            s0 = half * (1 - 0.82 * floor / floors)
            s1 = half * (1 - 0.82 * (floor + 1) / floors)
            corners0 = ((-s0, -s0), (s0, -s0), (s0, s0), (-s0, s0))
            corners1 = ((-s1, -s1), (s1, -s1), (s1, s1), (-s1, s1))
            for k in range(4):
                j = (k + 1) % 4
                bays = max(1, round(2 * s0 / (b["bay"] * MM)))
                for i in range(bays):
                    t0, t1 = i / bays, (i + 1) / bays

                    def at(corners, t, k=k, j=j):
                        (ax, ay), (bx, by) = corners[k], corners[j]
                        return centre[0] + ax + (bx - ax) * t, centre[1] + ay + (by - ay) * t

                    lit = windows.next_is_lit()
                    corners = (
                        (*at(corners0, t0), z0),
                        (*at(corners0, t1), z0),
                        (*at(corners1, t1), z0 + floor_h),
                        (*at(corners1, t0), z0 + floor_h),
                    )
                    if i in (0, bays - 1) and bays > 2:
                        add_face(bm, layer, corners, colours["wall"])
                        continue
                    glass, material = (LIT_WINDOW, EMISSIVE) if lit else (CURTAIN_GLASS, BASE)
                    pane(bm, layer, corners, colours["trim"], glass, material)
        top = base + height
        tip = half * 0.18
        add_prism(bm, layer, centre, top, top + height * 0.22, tip * 1.414, 0, 4,
                  colours["wall"], rotation=math.pi / 4)  # fmt: skip
    else:
        steps = ((0.0, 0.5, 1.0), (0.5, 0.78, 0.78), (0.78, 1.0, 0.56))
        z = base
        for t0, t1, share in steps:
            count = max(1, round(floors * (t1 - t0)))
            z = ring_tower(bm, layer, centre, z, floor_h, count, lambda t, s=share: half * s,
                           colours, windows, 20, spiral=False)  # fmt: skip
            add_prism(bm, layer, centre, z, z + 0.6, half * share + 0.4, half * share + 0.4, 20,
                      colours["trim"])  # fmt: skip
        crown = half * 0.56
        for k in range(10):
            a = 2 * math.pi * k / 10
            add_beam(bm, layer, (centre[0] + crown * math.cos(a), centre[1] + crown * math.sin(a),
                                 z + 0.6), (centre[0], centre[1], z + 12.0), 0.35,
                     colours["accent"])  # fmt: skip
        add_prism(bm, layer, centre, z + 11.0, z + 22.0, 0.3, 0.05, 6, BEACON, EMISSIVE)


def church(bm, layer, b, rect, base, colours, windows) -> None:
    """A nave under a steep roof, a bell tower with a spire on the street front, a rose
    window and stained glass."""
    stone = (0.90, 0.86, 0.78)
    x0, y0, x1, y1 = rect
    along_x = x1 - x0 >= y1 - y0
    height = b["floor_height"] * MM
    add_box(bm, layer, rect, base, base + height, stone, stone)
    span = min(x1 - x0, y1 - y0)
    add_gable(bm, layer, rect, base + height, span * 0.6, colours["roof"], stone)
    for wall in walls(rect):
        long_wall = (wall.name in "sn") == along_x
        if not long_wall:
            continue
        count = max(2, round(wall.length / 5.0))
        for k in range(count):
            t = (k + 0.5) / count
            lit = windows.next_is_lit()
            paint = LIT_WINDOW if lit else STAINED[k % len(STAINED)]
            wall.quad(bm, layer, t - 0.9 / wall.length, t + 0.9 / wall.length, base + 2.5,
                      base + height - 1.5, 0.05, paint, EMISSIVE if lit else BASE)  # fmt: skip
    front = next(w for w in walls(rect) if w.name in b["fronts"]) if b["fronts"] else walls(rect)[0]
    tower_side = min(6.0, span * 0.4)
    tx, ty, _ = front.point(0.14, 0.0, tower_side / 2 - 0.5)
    tower = (tx - tower_side / 2, ty - tower_side / 2, tx + tower_side / 2, ty + tower_side / 2)
    top = base + height * 2.1
    add_box(bm, layer, tower, base, top, stone, stone)
    for wall in walls(tower):
        wall.quad(bm, layer, 0.3, 0.7, top - 4.0, top - 1.2, 0.05, DOOR)
    add_prism(bm, layer, (tx, ty), top, top + height * 1.3, tower_side * 0.72, 0, 4,
              colours["roof"], rotation=math.pi / 4)  # fmt: skip
    add_prism(bm, layer, (tx, ty), top + height * 1.3, top + height * 1.3 + 2.0, 0.1, 0.1, 4,
              (0.95, 0.80, 0.30))  # fmt: skip
    rose = [front.point(0.55 + 1.6 * math.cos(2 * math.pi * k / 12) / front.length,
                        base + height * 0.7 + 1.6 * math.sin(2 * math.pi * k / 12), 0.08)
            for k in range(12)]  # fmt: skip
    add_face(bm, layer, rose, LIT_WINDOW if colours["lamps_on"] else STAINED[1],
             EMISSIVE if colours["lamps_on"] else BASE)  # fmt: skip
    front.quad(bm, layer, 0.5, 0.6, base, base + 3.6, 0.06, WOOD)


def cinema(bm, layer, b, rect, base, colours, windows) -> None:
    """A box with poster panels, a marquee of bulbs over the doors and a tall lit blade
    sign on the street corner."""
    height = b["floors"] * b["floor_height"] * MM
    add_box(bm, layer, rect, base, base + height, colours["wall"], FLAT_ROOF)
    add_ring(bm, layer, rect, base + height - 0.6, base + height, 0.3, colours["trim"],
             colours["trim"])  # fmt: skip
    lit = colours["lamps_on"]
    glow = EMISSIVE if lit else BASE
    for wall in walls(rect):
        if wall.name not in b["fronts"]:
            continue
        wall.quad(bm, layer, 0.3, 0.7, base, base + 3.0, 0.05, LIT_WINDOW if lit else GLASS, glow)
        canopy = wall.slab(0.22, 0.78, 0.0, 2.2)
        add_box(bm, layer, canopy, base + 3.4, base + 4.2, CINEMA_BULBS, colours["accent"], glow)
        for k, t in enumerate((0.08, 0.84)):
            paint = STAINED[(k + b["accent"]) % len(STAINED)]
            wall.quad(bm, layer, t, t + 0.08, base + 1.0, base + 4.4, 0.05, paint)
            if windows.next_is_lit():
                wall.quad(bm, layer, t + 0.01, t + 0.07, base + 1.2, base + 4.2, 0.07,
                          LIT_WINDOW, EMISSIVE)  # fmt: skip
    corner = walls(rect)[0].point(0.04, 0.0, 0.0) if b["fronts"] else None
    if corner:
        x, y, _ = corner
        add_box(bm, layer, (x - 0.3, y - 1.6, x + 0.3, y), base + 4.5, base + height + 4.0,
                colours["accent"], colours["accent"])  # fmt: skip
        for k in range(int(height + 3)):
            z = base + 4.8 + k
            add_box(bm, layer, (x - 0.36, y - 1.4, x + 0.36, y - 1.2), z, z + 0.25, CINEMA_BULBS,
                    CINEMA_BULBS, glow)  # fmt: skip


def theatre(bm, layer, b, rect, base, colours, windows) -> None:
    """A hall behind a portico of columns under a pediment, facing the street."""
    cream = (0.94, 0.90, 0.80)
    height = b["floors"] * b["floor_height"] * MM
    front = next(w for w in walls(rect) if w.name in b["fronts"]) if b["fronts"] else walls(rect)[0]
    hall = front.slab(0.0, 1.0, -(min(rect[2] - rect[0], rect[3] - rect[1]) - 4.0), -4.0)
    add_box(bm, layer, hall, base, base + height, colours["wall"], colours["roof"])
    add_ring(bm, layer, hall, base + height - 0.7, base + height, 0.4, cream, cream)
    porch = front.slab(0.12, 0.88, -4.0, 0.0)
    add_box(bm, layer, porch, base, base + 0.8, STONE, STONE)
    columns = 6
    for k in range(columns):
        t = 0.16 + 0.68 * k / (columns - 1)
        x, y, _ = front.point(t, 0.0, -0.9)
        add_prism(bm, layer, (x, y), base + 0.8, base + height * 0.78, 0.5, 0.45, 10, cream)
    add_box(bm, layer, porch, base + height * 0.78, base + height * 0.86, cream, cream)
    p = front.point
    add_face(bm, layer, (p(0.12, base + height * 0.86, 0.02), p(0.88, base + height * 0.86, 0.02),
                         p(0.5, base + height * 1.12, 0.02)), cream)  # fmt: skip
    for t in (0.35, 0.5, 0.65):
        lit = windows.next_is_lit()
        door = front.slab(t - 0.03, t + 0.03, -4.05, -3.98)
        add_box(bm, layer, door, base + 0.8, base + 4.5, LIT_WINDOW if lit else DOOR,
                LIT_WINDOW if lit else DOOR, EMISSIVE if lit else BASE)  # fmt: skip


SPECIAL_SHAPES = {"skyscraper": skyscraper, "church": church, "cinema": cinema,
                  "theatre": theatre}  # fmt: skip


# --------------------------------------------------------------- countryside and port


BALLAST = (0.48, 0.45, 0.42)
SLEEPER = (0.36, 0.26, 0.18)
RAIL = (0.62, 0.62, 0.64)
TRAIN_PAINT = ((0.85, 0.15, 0.12), (0.95, 0.95, 0.93))
STATION_ROOF = (0.55, 0.20, 0.16)
SOIL = (0.42, 0.28, 0.16)
CROPS_BY_SEASON = {
    "spring": ((0.40, 0.66, 0.20), (0.62, 0.78, 0.28), (0.56, 0.48, 0.80), (0.95, 0.85, 0.30)),
    "summer": ((0.92, 0.76, 0.30), (0.30, 0.58, 0.16), (0.58, 0.42, 0.78), (0.98, 0.80, 0.10)),
    "autumn": ((0.62, 0.46, 0.22), (0.86, 0.52, 0.12), (0.50, 0.36, 0.22), (0.76, 0.62, 0.30)),
    "winter": (SNOW, (0.80, 0.82, 0.86), SNOW, (0.70, 0.66, 0.60)),
}  # fmt: skip
"""Four crops by season: wheat, greens, lavender and sunflowers, more or less."""
FRUIT = {"spring": (0.98, 0.80, 0.86), "summer": (0.90, 0.15, 0.12),
         "autumn": (0.96, 0.55, 0.10), "winter": None}  # fmt: skip
CONTAINER_PAINT = ((0.80, 0.20, 0.15), (0.15, 0.40, 0.75), (0.95, 0.70, 0.15),
                   (0.20, 0.55, 0.35), (0.90, 0.45, 0.15), (0.55, 0.55, 0.60))  # fmt: skip
CRANE = (0.95, 0.65, 0.10)
QUAY_TOP = (0.62, 0.62, 0.60)


class Strip:
    """A strip along an axis: points by distance along it and depth across it."""

    def __init__(self, rect, axis: str, low_edge: bool) -> None:
        self.rect, self.along_x, self.low = rect, axis == "x", low_edge

    def box(self, bm, layer, a0, a1, d0, d1, z0, z1, side, top, material=BASE) -> None:
        x0, y0, x1, y1 = self.rect
        if self.along_x:
            c0, c1 = (y0 + d0, y0 + d1) if self.low else (y1 - d1, y1 - d0)
            add_box(bm, layer, (a0, c0, a1, c1), z0, z1, side, top, material)
        else:
            c0, c1 = (x0 + d0, x0 + d1) if self.low else (x1 - d1, x1 - d0)
            add_box(bm, layer, (c0, a0, c1, a1), z0, z1, side, top, material)


def railway(bm, layer, plan, lit: bool) -> None:
    """Ballast, sleepers and two tracks, girder bridges over water, the station with its
    platform canopy, and a train."""
    rail = plan["countryside"]["railway"]
    if not rail:
        return
    rect = rect_m(rail["rect"])
    strip = Strip(rect, rail["axis"], rail["city_edge"] == "low")
    lo, hi = (rect[0], rect[2]) if strip.along_x else (rect[1], rect[3])
    width = (rect[3] - rect[1]) if strip.along_x else (rect[2] - rect[0])
    spans = [(a * MM, b * MM) for a, b in rail["bridges"]]
    top = 0.45
    for a0, a1 in _runs(lo, hi, spans):
        strip.box(bm, layer, a0, a1, 0.3, width - 0.3, 0.0, top, BALLAST, BALLAST)
    for a0, a1 in spans:
        a0, a1 = max(lo, a0), min(hi, a1)
        strip.box(bm, layer, a0, a1, 0.2, width - 0.2, top - 0.6, top, STEEL, BALLAST)
        for d in (0.2, width - 0.5):
            strip.box(bm, layer, a0, a1, d, d + 0.3, top, top + 1.4, STEEL, STEEL)
        for pier in (a0, a1 - 0.8):
            strip.box(bm, layer, pier, pier + 0.8, 0.8, width - 0.8, RIVER_BED, top - 0.6, STONE,
                      STONE)  # fmt: skip
    for centre in (t * MM for t in rail["tracks"]):
        a = lo + 0.3
        while a < hi - 0.3:
            strip.box(bm, layer, a, a + 0.25, centre - 1.3, centre + 1.3, top, top + 0.12, SLEEPER,
                      SLEEPER)  # fmt: skip
            a += 0.7
        for d in (centre - 0.75, centre + 0.7):
            strip.box(bm, layer, lo, hi, d, d + 0.08, top + 0.12, top + 0.28, RAIL, RAIL)
    if rail["station"]:
        station = rect_m(rail["station"])
        add_box(bm, layer, station, 0.1, 5.2, (0.92, 0.86, 0.72), FLAT_ROOF)
        add_hip(bm, layer, station, 5.2, STATION_ROOF, 0.6)
        for wall in walls(station):
            count = max(1, round(wall.length / 3.0))
            for k in range(count):
                t = (k + 0.5) / count
                wall.quad(bm, layer, t - 0.6 / wall.length, t + 0.6 / wall.length, 1.0, 3.4, 0.05,
                          LIT_WINDOW if lit else GLASS, EMISSIVE if lit else BASE)  # fmt: skip
        sx, sy = (station[0] + station[2]) / 2, (station[1] + station[3]) / 2
        add_box(bm, layer, (sx - 0.6, sy - 0.6, sx + 0.6, sy + 0.6), 5.2, 8.5,
                (0.92, 0.86, 0.72), STATION_ROOF)  # fmt: skip
        add_prism(bm, layer, (sx, sy), 7.0, 7.6, 0.55, 0.55, 12, WHITE, EMISSIVE if lit else BASE)
    if rail["platform"]:
        deck = rect_m(rail["platform"])
        add_box(bm, layer, deck, 0.1, 0.9, CURB_SIDE, PAVING)
        canopy = (deck[0] + 0.3, deck[1] + 0.3, deck[2] - 0.3, deck[3] - 0.3)
        add_box(bm, layer, canopy, 3.8, 4.0, STATION_ROOF, STATION_ROOF)
        long_x = deck[2] - deck[0] > deck[3] - deck[1]
        length = (deck[2] - deck[0]) if long_x else (deck[3] - deck[1])
        for k in range(int(length // 6) + 1):
            if long_x:
                x, y = deck[0] + 1.0 + k * (length - 2.0) / max(1, int(length // 6)), (
                    deck[1] + deck[3]) / 2  # fmt: skip
            else:
                x, y = (deck[0] + deck[2]) / 2, deck[1] + 1.0 + k * (length - 2.0) / max(
                    1, int(length // 6))  # fmt: skip
            add_box(bm, layer, (x - 0.1, y - 0.1, x + 0.1, y + 0.1), 0.9, 3.8, STEEL, STEEL)
    train = rail["train"]
    if train:
        centre = rail["tracks"][train["track"]] * MM
        start = train["start"] * MM
        for car in range(train["cars"]):
            a0 = start + car * 14.0 + 0.3
            a1 = a0 + 13.4
            paint = TRAIN_PAINT[0]
            strip.box(bm, layer, a0, a1, centre - 1.4, centre + 1.4, top + 0.6, top + 3.6, paint,
                      (0.80, 0.80, 0.82))  # fmt: skip
            strip.box(bm, layer, a0 - 0.02, a1 + 0.02, centre - 1.43, centre + 1.43, top + 2.1,
                      top + 2.9, LIT_WINDOW if lit else GLASS, TRAIN_PAINT[1],
                      EMISSIVE if lit else BASE)  # fmt: skip
            strip.box(bm, layer, a0 + 1.0, a1 - 1.0, centre - 1.1, centre + 1.1, top + 0.28,
                      top + 0.6, TYRE, TYRE)  # fmt: skip


def _runs(lo: float, hi: float, gaps) -> list[tuple[float, float]]:
    """The parts of [lo, hi] outside the `gaps` intervals."""
    runs, start = [], lo
    for a, b in sorted(gaps):
        if a > start:
            runs.append((start, min(a, hi)))
        start = max(start, b)
    if start < hi:
        runs.append((start, hi))
    return [(a, b) for a, b in runs if b > a]


def farmland(bm, layer, plan, season: str) -> None:
    """Fields in stripes of crop and soil along their longer side, and orchards in rows."""
    crops = CROPS_BY_SEASON[season]
    for x0, y0, x1, y1, crop in plan["countryside"]["fields"]:
        rect = rect_m((x0, y0, x1, y1))
        if PADDIES:
            # A flooded paddy behind low earth dikes.
            add_ring(bm, layer, rect, 0.1, 0.45, 0.35, BANK, (0.44, 0.58, 0.24))
            add_box(bm, layer, rect, 0.1, 0.2, BANK, PADDY_WATER, GLOSS)
        else:
            add_box(bm, layer, rect, 0.1, 0.16, SOIL, SOIL)
        along_x = rect[2] - rect[0] >= rect[3] - rect[1]
        across = (rect[1], rect[3]) if along_x else (rect[0], rect[2])
        v = across[0] + 0.4
        while v + 1.0 <= across[1] - 0.3:
            row = (rect[0] + 0.4, v, rect[2] - 0.4, v + 1.0) if along_x else (
                v, rect[1] + 0.4, v + 1.0, rect[3] - 0.4)  # fmt: skip
            if MEDITERRANEAN:
                # A vineyard: low rows of vines on posts.
                add_box(bm, layer, row, 0.16, 1.1, VINE, VINE)
            elif PADDIES:
                add_box(bm, layer, row, 0.16, 0.5, RICE_BY_SEASON[season], RICE_BY_SEASON[season])
            else:
                add_box(bm, layer, row, 0.16, 0.42, crops[crop], crops[crop])
            v += 1.8
    fruit = FRUIT[season]
    leaves = FOLIAGE_BY_SEASON[season]["round"]
    for x0, y0, x1, y1 in plan["countryside"]["orchards"]:
        rect = rect_m((x0, y0, x1, y1))
        add_box(bm, layer, rect, 0.1, 0.13, GRASS_BY_SEASON[season], GRASS_BY_SEASON[season])
        x = rect[0] + 2.0
        while x <= rect[2] - 2.0:
            y = rect[1] + 2.0
            while y <= rect[3] - 2.0:
                trunk = (x - 0.12, y - 0.12, x + 0.12, y + 0.12)
                add_box(bm, layer, trunk, 0.13, 1.3, TRUNK, TRUNK)
                if PADDIES:
                    # Tea: round-topped bushes in rows.
                    add_blob(bm, layer, (x, y), 0.13, 1.2, 1.5, 7, TEA)
                elif MEDITERRANEAN:
                    add_blob(bm, layer, (x, y), 0.9, 2.6, 1.3, 7, OLIVE)
                elif season == "winter":
                    add_blob(bm, layer, (x, y), 1.1, 2.5, 0.9, 6, (0.45, 0.36, 0.28))
                else:
                    add_blob(bm, layer, (x, y), 1.0, 3.0, 1.35, 7, leaves)
                    for k in range(5):
                        a = 2 * math.pi * k / 5 + x
                        fx, fy = x + 1.15 * math.cos(a), y + 1.15 * math.sin(a)
                        z = 1.8 + 0.25 * (k % 3)
                        add_box(bm, layer, (fx - 0.13, fy - 0.13, fx + 0.13, fy + 0.13), z,
                                z + 0.26, fruit, fruit)  # fmt: skip
                y += 4.0
            x += 4.0


def port(bm, layer, plan) -> None:
    """A concrete quay, stacks of containers and two gantry cranes over the water."""
    harbour = plan["water_life"]["port"]
    if not harbour:
        return
    quay = rect_m(harbour["quay"])
    add_box(bm, layer, quay, WATER_LEVEL - 0.8, CURB, STONE, QUAY_TOP)
    for x, y, heading, levels, paint in harbour["containers"]:
        cx, cy = x * MM, y * MM
        along = heading % 180 == 0
        hl, hw = (3.0, 1.2) if along else (1.2, 3.0)
        for level in range(levels):
            z = CURB + level * 2.6
            colour = CONTAINER_PAINT[(paint + level) % len(CONTAINER_PAINT)]
            add_box(bm, layer, (cx - hl, cy - hw, cx + hl, cy + hw), z, z + 2.5, colour, colour)
    for x, y, heading in harbour["cranes"]:
        cx, cy = x * MM, y * MM
        h = math.radians(heading)
        ox, oy = math.cos(h), math.sin(h)
        sx, sy = -oy, ox
        legs = [(cx + ox * a + sx * b, cy + oy * a + sy * b) for a in (-6.0, 1.5)
                for b in (-4.0, 4.0)]  # fmt: skip
        for lx, ly in legs:
            add_beam(bm, layer, (lx, ly, CURB), (lx, ly, CURB + 18.0), 0.6, CRANE)
        add_beam(bm, layer, (cx - ox * 14.0, cy - oy * 14.0, CURB + 18.5),
                 (cx + ox * 22.0, cy + oy * 22.0, CURB + 18.5), 1.2, CRANE)  # fmt: skip
        add_box(bm, layer, (cx - 1.5, cy - 1.5, cx + 1.5, cy + 1.5), CURB + 17.0, CURB + 19.5,
                CRANE, CRANE)  # fmt: skip
        add_beam(bm, layer, (cx + ox * 10.0, cy + oy * 10.0, CURB + 18.0),
                 (cx + ox * 10.0, cy + oy * 10.0, CURB + 9.0), 0.08, TYRE)  # fmt: skip
        add_prism(bm, layer, (cx, cy), CURB + 19.5, CURB + 20.0, 0.3, 0.3, 6, BEACON,
                  EMISSIVE)  # fmt: skip


COUNTRY_ROAD_TOP = 0.14
"""Country roads sit just above the meadow (0.1)."""
GRAVEL = (0.66, 0.62, 0.55)
CROSSING_TOP = 0.58
"""A level crossing raises the road to the railway's sleepers, between short ramps."""


def country_roads(bm, layer, plan) -> None:
    """Asphalt with a dashed centre line between gravel shoulders, out to the slab's edge
    along each road's centre line; stone bridges over water and level crossings over the
    railway."""
    rail = plan["countryside"]["railway"]
    rail_rect = rect_m(rail["rect"]) if rail else None
    width = 8.0
    for road in plan["countryside"]["roads"]:
        c = Corridor(bm, layer, road["points"], width)
        lo, hi = 0.0, c.length
        spans = [(a * MM, b * MM) for a, b in road["bridges"]]
        crossing = []
        if rail_rect and road["axis"]:
            rect = bbox_m(road["polygon"])
            cut = (max(rect[0], rail_rect[0]), max(rect[1], rail_rect[1]),
                   min(rect[2], rail_rect[2]), min(rect[3], rail_rect[3]))  # fmt: skip
            if cut[0] < cut[2] and cut[1] < cut[3]:
                k = 0 if road["axis"] == "x" else 1
                ends = sorted(abs(v - c.points[0][k]) for v in (cut[k], cut[k + 2]))
                crossing = [tuple(ends)]
        top = COUNTRY_ROAD_TOP
        for a0, a1 in _runs(lo, hi, spans + [(a - 4.0, b + 4.0) for a, b in crossing]):
            c.box(a0, a1, 0.0, 1.0, 0.0, top - 0.02, GRAVEL, GRAVEL)
            c.box(a0, a1, 7.0, 8.0, 0.0, top - 0.02, GRAVEL, GRAVEL)
            c.box(a0, a1, 1.0, 7.0, 0.0, top, ASPHALT, ASPHALT)
            a = a0 + 1.0
            while a + 2.0 <= a1 - 1.0:
                c.box(a, a + 2.0, 3.9, 4.1, top, top + MARK, LINE_WHITE, LINE_WHITE)
                a += 4.5
        for a0, a1 in spans:
            a0, a1 = max(lo, a0), min(hi, a1)
            c.box(a0, a1, 0.0, 8.0, -0.7, CURB, STONE, SIDEWALK)
            c.box(a0, a1, 1.0, 7.0, CURB, CURB + 0.02, ASPHALT, ASPHALT)
            for d in (0.0, 7.6):
                c.box(a0, a1, d, d + 0.4, CURB, CURB + 1.0, STONE, STONE)
            for pier in (a0, a1 - 1.0):
                c.box(pier, pier + 1.0, 0.5, 7.5, RIVER_BED, -0.7, STONE, STONE)
        for a0, a1 in crossing:
            c.box(a0, a1, 0.0, 8.0, 0.0, CROSSING_TOP, CURB_SIDE, ASPHALT)
            for start, end, rising in ((a0 - 4.0, a0, True), (a1, a1 + 4.0, False)):
                ramp(bm, layer, c, start, end, rising)
            for d, a in ((0.3, a0 - 2.0), (7.4, a1 + 1.7)):
                c.box(a, a + 0.3, d, d + 0.3, 0.0, 2.2, (0.95, 0.95, 0.95), BEACON,
                      EMISSIVE if plan["lighting"]["lamps_on"] else BASE)  # fmt: skip


def ramp(bm, layer, c: Corridor, a0, a1, rising: bool) -> None:
    """A sloping asphalt quad from the road up to a level crossing (or back down)."""
    z0, z1 = (COUNTRY_ROAD_TOP, CROSSING_TOP) if rising else (CROSSING_TOP, COUNTRY_ROAD_TOP)
    corners = [(*c.point(a0, 1.0), z0), (*c.point(a1, 1.0), z1), (*c.point(a1, 7.0), z1),
               (*c.point(a0, 7.0), z0)]  # fmt: skip
    add_face(bm, layer, corners, ASPHALT)


def inside(polygon, x: float, y: float) -> bool:
    """Is (x, y) inside the polygon (metres)? Ray casting."""
    found = False
    for (x0, y0), (x1, y1) in zip(polygon, [*polygon[1:], polygon[0]], strict=True):
        if (y0 > y) != (y1 > y) and x < x0 + (y - y0) * (x1 - x0) / (y1 - y0):
            found = not found
    return found


TRACK_WIDTH = 4.6
TRACK_DEPTH = 0.9
VIADUCT = (0.26, 0.26, 0.29)
TRAIN_BODY = (0.16, 0.17, 0.20)
TRAIN_GLOW = (0.55, 0.88, 1.0)


def along_polyline(points, s: float):
    """The point `s` metres along a polyline (clamped) and the unit direction there."""
    for a, b in zip(points, points[1:], strict=False):
        seg = math.dist(a, b)
        if seg == 0:
            continue
        if s <= seg or b == points[-1]:
            t = max(0.0, min(s, seg)) / seg
            d = ((b[0] - a[0]) / seg, (b[1] - a[1]) / seg)
            return (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t), d
        s -= seg
    return points[-1], (1.0, 0.0)


def strip(a, b, half: float, reach: float = 0.0):
    """The rectangle `half` metres either side of segment a-b, `reach` past both ends."""
    seg = math.dist(a, b) or 1.0
    dx, dy = (b[0] - a[0]) / seg, (b[1] - a[1]) / seg
    nx, ny = -dy * half, dx * half
    a = (a[0] - dx * reach, a[1] - dy * reach)
    b = (b[0] + dx * reach, b[1] + dy * reach)
    return [(a[0] - nx, a[1] - ny), (b[0] - nx, b[1] - ny), (b[0] + nx, b[1] + ny),
            (a[0] + nx, a[1] + ny)]  # fmt: skip


def build_elevated(plan, materials, collection) -> None:
    """A viaduct over the streets on portals or columns, glowing strips along its parapets
    and a train on it (docs/plan-format.md, "Elevated railway")."""
    e = plan.get("elevated")
    if not e:
        return
    bm, layer = new_bmesh()
    z = e["height"] * MM
    points = [(x * MM, y * MM) for x, y in e["points"]]
    glow = oklch(plan["traits"]["palette"]["accents"][1])
    half = TRACK_WIDTH / 2
    for a, b in zip(points, points[1:], strict=False):
        if math.dist(a, b) < 0.01:
            continue
        add_slab(bm, layer, strip(a, b, half, half), z - TRACK_DEPTH, z, VIADUCT, VIADUCT)
        for side in (-1, 1):
            edge = [(p[0], p[1]) for p in strip(a, b, half - 0.15, half)]
            inner = edge[0:2] if side < 0 else edge[2:4]
            outer = strip(a, b, half, half)
            outer = outer[0:2] if side < 0 else outer[2:4]
            wall = [inner[0], inner[1], outer[1], outer[0]] if side < 0 else [
                outer[0], outer[1], inner[1], inner[0]]  # fmt: skip
            add_slab(bm, layer, wall, z, z + 0.7, VIADUCT, glow, EMISSIVE)
        for rail in (-0.75, 0.75):
            seg = math.dist(a, b)
            nx, ny = -(b[1] - a[1]) / seg * rail, (b[0] - a[0]) / seg * rail
            add_slab(bm, layer, strip((a[0] + nx, a[1] + ny), (b[0] + nx, b[1] + ny), 0.06, 0.06),
                     z, z + 0.15, STEEL, STEEL)  # fmt: skip
    for x, y, dx, dy, legs in e["pillars"]:
        c = (x * MM, y * MM)
        d = (dx / 1000, dy / 1000)
        n = (-d[1], d[0])
        top = z - TRACK_DEPTH
        if legs == 0:
            add_prism(bm, layer, c, 0.0, top, 0.7, 0.7, 6, VIADUCT)
            continue
        reach = legs * MM
        for side in (-1, 1):
            leg = (c[0] + n[0] * reach * side, c[1] + n[1] * reach * side)
            add_prism(bm, layer, leg, CURB, top, 0.42, 0.42, 6, VIADUCT)
        a = (c[0] - n[0] * (reach + 0.4), c[1] - n[1] * (reach + 0.4))
        b = (c[0] + n[0] * (reach + 0.4), c[1] + n[1] * (reach + 0.4))
        add_slab(bm, layer, strip(a, b, 0.5), top - 0.8, top, VIADUCT, VIADUCT)
    train = e["train"]
    for k in range(train["cars"]):
        s0 = (train["at"] + k * train["car"]) * MM
        p0, _ = along_polyline(points, s0)
        p1, _ = along_polyline(points, s0 + train["car"] * MM - 1.0)
        if math.dist(p0, p1) < 1.0:
            continue
        add_slab(bm, layer, strip(p0, p1, 1.5), z + 0.3, z + 3.5, TRAIN_BODY, TRAIN_BODY)
        add_slab(bm, layer, strip(p0, p1, 1.53, -0.6), z + 1.9, z + 2.6, TRAIN_GLOW, TRAIN_GLOW,
                 EMISSIVE)  # fmt: skip
    new_object("elevated", bm, materials, collection)


def build_skybridges(plan, materials, collection) -> None:
    """Covered walkways between towers: a dark tube with a glowing band of windows."""
    if not plan.get("skybridges"):
        return
    bm, layer = new_bmesh()
    glow = LIT_WINDOW
    for x0, y0, x1, y1, z in plan["skybridges"]:
        a, b = (x0 * MM, y0 * MM), (x1 * MM, y1 * MM)
        base = CURB + z * MM
        add_slab(bm, layer, strip(a, b, 1.6), base, base + 3.4, SKYBRIDGE, SKYBRIDGE)
        add_slab(bm, layer, strip(a, b, 1.63), base + 1.3, base + 2.4, glow, glow, EMISSIVE)
    new_object("skybridges", bm, materials, collection)


def build_favelas(plan, materials, collection) -> None:
    """The favelas on the countryside ring, on flattened ground."""
    if not plan.get("favelas"):
        return
    bm, layer = new_bmesh()
    shacks(bm, layer, plan["favelas"], GRASS, int(plan["root"][24:32], 16))
    new_object("favelas", bm, materials, collection)


def build_sewers(plan, materials, collection) -> None:
    """Manhole covers on the carriageways and outfall pipes pouring a dark slick into the
    water (docs/plan-format.md, "Sewers")."""
    sewers = plan.get("sewers") or {}
    if not sewers.get("manholes") and not sewers.get("outfalls"):
        return
    bm, layer = new_bmesh()
    for x, y, _ in sewers["manholes"]:
        centre = (x * MM, y * MM)
        add_prism(bm, layer, centre, 0.0, MARK, 0.48, 0.48, 10, MANHOLE_RIM)
        add_prism(bm, layer, centre, 0.0, MARK + 0.005, 0.38, 0.38, 10, MANHOLE)
    for outfall in sewers["outfalls"]:
        shore = Vector((*(v * MM for v in outfall["point"]), 0.0))
        back = Vector((*(v * MM for v in outfall["back"]), 0.0))
        tip = Vector((*(v * MM for v in outfall["tip"]), 0.0))
        z = WATER_LEVEL + 0.65
        add_tube(bm, layer, back + Vector((0, 0, z)), tip + Vector((0, 0, z)), 0.55, CONCRETE)
        add_tube(
            bm,
            layer,
            tip + Vector((0, 0, z)) - (tip - shore).normalized() * 0.05,
            tip + Vector((0, 0, z)) + (tip - shore).normalized() * 0.02,
            0.42,
            SIGN_DARK,
        )
        # A dark slick fanning out from the mouth.
        out = (tip - shore).normalized()
        side = Vector((-out.y, out.x, 0.0))
        w = WATER_LEVEL + 0.03
        a, b = tip + side * 0.5, tip - side * 0.5
        c, d = tip + out * 9.0 - side * 3.0, tip + out * 9.0 + side * 3.0
        add_face(bm, layer, [(p.x, p.y, w) for p in (a, d, c, b)], SLICK)
        add_face(bm, layer, [(p.x, p.y, w) for p in (b, c, d, a)], SLICK)
    new_object("sewers", bm, materials, collection)


def add_steam(plan) -> None:
    """Steam rising from the manholes marked so, a few soft puffs each. Render only."""
    sewers = plan.get("sewers") or {}
    puffs = [m for m in sewers.get("manholes", []) if m[2]]
    if not puffs:
        return
    dice = Dice(int(plan["root"][16:24], 16))
    bm, layer = new_bmesh()
    for x, y, _ in puffs:
        cx, cy = x * MM, y * MM
        z = 0.0
        for k in range(4):
            r = 0.5 + 0.35 * k
            h = 0.9 + 0.4 * k
            dx, dy = dice.between(-0.4, 0.4) * k, dice.between(-0.4, 0.4) * k
            add_blob(bm, layer, (cx + dx, cy + dy), z, z + h, r, 7, STEAM)
            z += h * 0.7
    sky = bpy.data.collections.new("steam")
    bpy.context.scene.collection.children.link(sky)
    obj = new_object("steam", bm, (glow_material("city_steam", 0.22, 0.25),), sky)
    Ground(plan).drape(obj, None)
    obj.visible_shadow = False


def add_tube(bm, layer, start, end, radius: float, colour, segments: int = 10) -> None:
    """A round pipe between two 3D points, open at both ends."""
    a, b = Vector(start), Vector(end)
    axis = (b - a).normalized()
    side = axis.cross(Vector((0, 0, 1)))
    if side.length < 1e-6:
        side = Vector((1, 0, 0))
    side = side.normalized()
    up = side.cross(axis).normalized()
    angles = [2 * math.pi * k / segments for k in range(segments)]
    ring = [(side * math.cos(t) + up * math.sin(t)) * radius for t in angles]
    for k in range(segments):
        j = (k + 1) % segments
        add_face(bm, layer, (a + ring[k], b + ring[k], b + ring[j], a + ring[j]), colour)


def build_countryside(plan, materials, collection) -> None:
    lit = plan["lighting"]["lamps_on"]
    bm, layer = new_bmesh()
    country_roads(bm, layer, plan)
    new_object("country_roads", bm, materials, collection)
    bm, layer = new_bmesh()
    railway(bm, layer, plan, lit)
    new_object("railway", bm, materials, collection)
    bm, layer = new_bmesh()
    farmland(bm, layer, plan, plan["traits"]["season"])
    new_object("farmland", bm, materials, collection)
    bm, layer = new_bmesh()
    port(bm, layer, plan)
    new_object("port", bm, materials, collection)


# ------------------------------------------------------------------- hills and cliffs


TERRACE_WALL = (0.70, 0.62, 0.50)
"""The dry-stone walls between the terraces of a hill town."""
DRY_STONE = ((0.70, 0.62, 0.50), (0.64, 0.56, 0.45), (0.74, 0.67, 0.55), (0.60, 0.53, 0.43))
ROCK_PALE = (0.66, 0.64, 0.58)
CLIFF_ROCK = ((0.60, 0.52, 0.42), (0.50, 0.43, 0.35), (0.68, 0.60, 0.48), (0.42, 0.37, 0.32))
CLIFF_ROWS = (0.0, 0.16, 0.34, 0.55, 0.78, 1.0)
CLIFF_STEP = 3.2
"""Heights of a cliff's facets, as shares of it, and their length along the shore (m)."""
SHUTTERS = ((0.16, 0.42, 0.26), (0.22, 0.36, 0.52), (0.45, 0.26, 0.16))
DRAPED = {"site": 0.0, "streets": 0.0, "country_roads": 0.0, "railway": 3.0, "farmland": 3.0,
          "pastures": 3.0, "walls": 3.0, "elevated": 3.0, "sewers": None, "favelas": None,
          "tombs": None, "aqueduct": 3.0, "moat": 3.0, "peaks": None, "bridges": None,
          "outcrops": None}  # fmt: skip
"""Objects raised with the ground under them, and the longest face left uncut (m). Whatever
is not here is level already (blocks, landmarks) or lies on the water."""


def retaining_walls(bm, layer, lot, ground: Ground, kind: str) -> None:
    """The sides of a lot's terrace where they stand clear of the ground outside: courses
    of dry stone in a smooth hill town, jagged living rock in a rocky one."""
    outline = poly_m(lot["polygon"])
    if sum(a[0] * b[1] - b[0] * a[1] for a, b in
           zip(outline, [*outline[1:], outline[0]], strict=True)) < 0:  # fmt: skip
        outline.reverse()
    height = lot["base"] if callable(lot["base"]) else (lambda x, y: lot["base"] * MM)
    seed = seed_of(*lot["polygon"][0])
    rocky = kind == "rocky"
    for e, (a, b) in enumerate(zip(outline, [*outline[1:], outline[0]], strict=True)):
        length = math.dist(a, b)
        if length < 0.3:
            continue
        n = ((b[1] - a[1]) / length, (a[0] - b[0]) / length)
        wide, high = (2.6, 1.7) if rocky else (1.5, 0.55)
        columns = max(1, round(length / wide))

        def at(t: float, out: float, a=a, b=b, n=n):
            return (a[0] + (b[0] - a[0]) * t + n[0] * out, a[1] + (b[1] - a[1]) * t + n[1] * out)

        for i in range(columns):
            t0, t1 = i / columns, (i + 1) / columns
            low = min(ground.under(*at(t, 0.4)) for t in (t0 + 0.02, t1 - 0.02))
            tops = [height(*at(t, 0.0)) + CURB for t in (t0, t1)]
            if max(tops) - low < 0.7:
                continue
            rows = max(1, math.ceil((max(tops) - low + 0.4) / high))
            tall = max(tops) - low > 8.0

            def corner(k: int, row: int, e=e, columns=columns, at=at, tops=tops, i=i,
                       tall=tall, high=high):  # fmt: skip
                """Rock juts out further down; its top and its ends keep to the outline."""
                top = tops[k - i]
                if row == 0 or k in (0, columns):
                    return (*at(k / columns, 0.03), top - row * high)
                m = mix32(seed + e, k * 31 + row)
                out = 0.1 + (m % 100) / 140
                if tall:
                    # A tall cliff has ribs and gullies from its rim down.
                    rib = mix32(seed + e, 7_000 + k // 2) % 100 / 100
                    out = 0.05 + min(row / 3, 1.0) * (0.3 + 1.3 * rib * (0.6 + 0.4 * (k % 2)))
                    out += (m % 100) / 400
                return (*at(k / columns, out), top - row * high
                        + ((m // 100) % 100 / 100 - 0.5) * 0.6)  # fmt: skip

            for row in range(rows):
                m = mix32(seed + e, i * 131 + row)
                if rocky:
                    p, q = corner(i, row + 1), corner(i + 1, row + 1)
                    r, s = corner(i + 1, row), corner(i, row)
                    for k, tri in enumerate(((p, q, r), (p, r, s))):
                        colour = (ROCK, ROCK_DARK, ROCK_PALE, ROCK_DARK, ROCK)[
                            (m // 7 + k * 2) % 5]  # fmt: skip
                        if m % 23 == 0:
                            colour = ROCK_MOSS
                        add_face(bm, layer, tri, colour)
                    continue
                # Courses are staggered by half a stone.
                shift = 0.5 / columns if row % 2 else 0.0
                u0, u1 = min(1.0, t0 + shift), min(1.0, t1 + shift)
                if u1 - u0 < 1e-4:
                    continue
                z1, z0 = tops[0] - row * high, tops[0] - (row + 1) * high
                add_face(bm, layer, ((*at(u0, 0.03), z0), (*at(u1, 0.03), z0),
                                     (*at(u1, 0.03), z1), (*at(u0, 0.03), z1)),
                         DRY_STONE[m % len(DRY_STONE)])  # fmt: skip


def raise_city(plan) -> None:
    """Raise what was built on flat ground: long things are draped over the hills, small
    ones stand on them, and vehicles tilt with the street."""
    ground = Ground(plan)
    if not ground.grid:
        return
    for name, split in DRAPED.items():
        obj = bpy.data.objects.get(name)
        if obj:
            ground.drape(obj, split, skip_gloss=name == "site")
    for name in ("plants", "benches", "lamps", "vehicles", "street_life"):
        collection = bpy.data.collections.get(name)
        for obj in collection.objects if collection else ():
            x, y = obj.location.x, obj.location.y
            if obj.name.startswith(("boat_", "jetties")):
                continue
            obj.location.z += ground.under(x, y)
            if obj.name.startswith("vehicle_"):
                c, s = math.cos(obj.rotation_euler.z), math.sin(obj.rotation_euler.z)
                climb = (ground.at(x + 2 * c, y + 2 * s) - ground.at(x - 2 * c, y - 2 * s)) / 4
                lean = (ground.at(x - s, y + c) - ground.at(x + s, y - c)) / 2
                obj.rotation_euler = (math.atan(lean), -math.atan(climb), obj.rotation_euler.z)


def build_hillsides(plan, materials, collection) -> None:
    """The steep lots left open inside the city: gardens on dry-stone terraces, or bare
    cliffs, with a flight of stairs up every wall."""
    ground = Ground(plan)
    kind = plan["traits"]["slopes"]
    side = {"flat": CURB_SIDE, "smooth": TERRACE_WALL, "rocky": ROCK}[kind]
    grass = GRASS_BY_SEASON[plan["traits"]["season"]]
    for entry in plan["blocks"]:
        stairs = False
        for lot in entry["lots"]:
            if lot["use"] != "hillside":
                continue
            bm, layer = new_bmesh()
            for k, (base, polygon) in enumerate(lot["terraces"]):
                feet = len(bm.verts)
                green = tuple(c * (0.9 if k % 2 else 1.0) for c in grass)
                add_slab(bm, layer, poly_m(polygon), GROUND_BOTTOM, CURB, side, green)
                ground.raise_new(bm, feet, base * MM)
                retaining_walls(bm, layer, {"polygon": polygon, "base": base}, ground, kind)
            if len(lot["terraces"]) > 1 and not stairs:
                stairs = True  # one flight a block is enough
                hillside_stairs(bm, layer, lot, *poly_m(lot["stairs"]))
            name = f"block_{entry['index']}_hillside_{lot['id']}"
            new_object(name, bm, materials, collection)


def ledge_top(massif, z0: int, z1: int):
    """The height (m) of a massif's ledge, as a function of the place: level, or climbing
    between the ramp's ends from z0 to z1."""
    ox, oy = (v * MM for v in massif["origin"])
    a, b = (v * MM for v in massif["ramp"])
    c, s = math.cos(math.radians(massif["heading"])), math.sin(math.radians(massif["heading"]))
    base = massif["base"]

    def height(x: float, y: float) -> float:
        t = ((x - ox) * c + (y - oy) * s - a) / (b - a)
        return (base + z0 + (z1 - z0) * min(max(t, 0.0), 1.0)) * MM

    return height


ROCK_SHAPES = {"mesa": (0.6, 1.0, 0.0), "crags": (0.95, 0.7, 0.5), "slopes": (0.7, 0.3, 0.15),
               "needles": (1.2, 0.6, 0.6)}  # fmt: skip
"""How a massif's rock spreads over its flanks: the power of its profile from the rim down
(1: a straight slope), how deep its ribs and gullies cut, and how broken up it is."""
ROCK_ROW = 3.4
ROCK_COLUMN = 3.6
"""Size of its facets (m)."""
ROCK_REACH = 11.0
ROCK_TIGHT = 0.85
"""How far rock may bulge where a road, houses or a street run along it."""
ROCK_OVERHANG = 2.6
"""And well above a street."""


def rock_nodes(shape: str, seed: int):
    """The Geometry Nodes that turn a massif's plain walls into rock. Every point moves along
    its `push` by up to its `room`: more towards the foot (`fall`, 0 at the rim), in ribs and
    gullies of a noise stretched down the cliff, broken up by a finer one and by Voronoi
    cells. The shift depends on the place alone, so walls that meet stay joined."""
    power, ribs, rough = ROCK_SHAPES[shape]
    tree = bpy.data.node_groups.new("massif_rock", "GeometryNodeTree")
    tree.interface.new_socket("Geometry", in_out="INPUT", socket_type="NodeSocketGeometry")
    tree.interface.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")

    def node(kind: str, values=(), **settings):
        made = tree.nodes.new(kind)
        for name, value in settings.items():
            setattr(made, name, value)
        for socket, value in zip([s for s in made.inputs if s.enabled], values, strict=False):
            if hasattr(value, "is_output"):
                tree.links.new(value, socket)
            elif value is not None:
                socket.default_value = value
        return next(s for s in made.outputs if s.enabled) if made.outputs else made

    def math_node(operation: str, *values, clamp: bool = False):
        return node("ShaderNodeMath", values, operation=operation, use_clamp=clamp)

    def vector(operation: str, *values):
        made = tree.nodes.new("ShaderNodeVectorMath")
        made.operation = operation
        for socket, value in zip([s for s in made.inputs if s.enabled], values, strict=True):
            if hasattr(value, "is_output"):
                tree.links.new(value, socket)
            else:
                socket.default_value = value
        return made.outputs["Vector"]

    def attribute(name: str, kind: str = "FLOAT"):
        return node("GeometryNodeInputNamedAttribute", (name,), data_type=kind)

    def noise(where, scale: float, output: str):
        made = tree.nodes.new("ShaderNodeTexNoise")
        tree.links.new(where, made.inputs["Vector"])
        made.inputs["Scale"].default_value = scale
        made.inputs["Detail"].default_value = 1.0
        return made.outputs[output]

    place = vector("ADD", node("GeometryNodeInputPosition"),
                   (float(seed % 997), float(seed // 997 % 991), 0.0))  # fmt: skip
    # Stretched down the cliff: ribs and gullies.
    rib = noise(vector("MULTIPLY", place, (1.0, 1.0, 0.22)), 0.13, "Factor")
    rib = math_node("MULTIPLY_ADD", rib, 2.6, -0.8, clamp=True)
    cells = tree.nodes.new("ShaderNodeTexVoronoi")
    tree.links.new(place, cells.inputs["Vector"])
    cells.inputs["Scale"].default_value = 0.16
    fine = math_node("MULTIPLY_ADD", cells.outputs["Distance"], 1.0, -0.45)

    slope = math_node("POWER", attribute("fall"), power)
    cut = math_node("MULTIPLY_ADD", rib, ribs, 1.0 - ribs)
    spread = math_node("MULTIPLY", slope, cut)
    spread = math_node("MULTIPLY_ADD", fine, rough, spread)
    # Its rim is ragged too.
    spread = math_node("MULTIPLY_ADD", rib, 0.16, spread, clamp=True)
    spread = math_node("MULTIPLY", spread, attribute("room"))
    push = node("ShaderNodeVectorMath", operation="SCALE")
    push = push.node
    tree.links.new(attribute("push", "FLOAT_VECTOR"), push.inputs["Vector"])
    tree.links.new(spread, push.inputs["Scale"])

    # Loose blocks: every corner off its row and column.
    shake = vector("SUBTRACT", noise(place, 0.37, "Color"), (0.5, 0.5, 0.5))
    loose = node("ShaderNodeVectorMath", operation="SCALE").node
    tree.links.new(vector("MULTIPLY", shake, (3.0, 3.0, 6.5)), loose.inputs["Vector"])
    tree.links.new(attribute("loose"), loose.inputs["Scale"])

    start = tree.nodes.new("NodeGroupInput")
    end = tree.nodes.new("NodeGroupOutput")
    move = tree.nodes.new("GeometryNodeSetPosition")
    tree.links.new(start.outputs[0], move.inputs["Geometry"])
    tree.links.new(vector("ADD", push.outputs["Vector"], loose.outputs["Vector"]),
                   move.inputs["Offset"])  # fmt: skip
    tree.links.new(move.outputs[0], end.inputs[0])
    return tree


class RockSkin:
    """The walls of a massif as one joined mesh, given to `rock_nodes`."""

    def __init__(self) -> None:
        self.points: dict = {}
        self.places: list = []
        self.values: list = []
        self.faces: list = []

    def point(self, place, push, room: float, fall: float, loose: float) -> int:
        key = tuple(round(v * 100) for v in place)
        if key not in self.points:
            self.points[key] = len(self.places)
            self.places.append(place)
            self.values.append((push, room, fall, loose))
        return self.points[key]

    def strip(self, left: list[int], right: list[int]) -> None:
        """Triangles between two columns of points, each from the bottom up; the outside is
        seen with `left` on the left."""
        i = j = 0
        while i < len(left) - 1 or j < len(right) - 1:
            up = [self.places[left[i + 1]][2]] if i < len(left) - 1 else []
            other = [self.places[right[j + 1]][2]] if j < len(right) - 1 else []
            # A quad's diagonal turns now one way, now the other.
            if up and other and abs(up[0] - other[0]) < 1e-3:
                first = mix32(left[i], right[j]) % 2 == 0
            else:
                first = bool(up) and (not other or up[0] < other[0])
            if first:
                self.faces.append((left[i], right[j], left[i + 1]))
                i += 1
            else:
                self.faces.append((left[i], right[j], right[j + 1]))
                j += 1

    def carve(self, shape: str, seed: int, collection) -> list:
        """The rock's points once the nodes have moved them."""
        mesh = bpy.data.meshes.new("massif_rock")
        mesh.from_pydata(self.places, [], [f for f in self.faces if len(set(f)) == 3])
        push = mesh.attributes.new("push", "FLOAT_VECTOR", "POINT")
        push.data.foreach_set("vector", [v for value in self.values for v in (*value[0], 0.0)])
        for k, name in enumerate(("room", "fall", "loose")):
            layer = mesh.attributes.new(name, "FLOAT", "POINT")
            layer.data.foreach_set("value", [value[k + 1] for value in self.values])
        obj = bpy.data.objects.new("massif_rock", mesh)
        collection.objects.link(obj)
        tree = rock_nodes(shape, seed)
        obj.modifiers.new("rock", "NODES").node_group = tree
        bpy.context.view_layer.update()
        moved = obj.evaluated_get(bpy.context.evaluated_depsgraph_get())
        found = [tuple(v.co) for v in moved.data.vertices]
        bpy.data.objects.remove(obj)
        bpy.data.meshes.remove(mesh)
        bpy.data.node_groups.remove(tree)
        return found


class Cliffs:
    """The finished rock, to lay water and ladders on its face."""

    def __init__(self, places, faces) -> None:
        self.tree = BVHTree.FromPolygons([Vector(p) for p in places],
                                         [f for f in faces if len(set(f)) == 3])  # fmt: skip

    def out(self, x: float, y: float, z: float, d, reach: float = 13.0) -> float:
        """How far the rock stands out of a wall at a height (0: not at all)."""
        start = Vector((x + d[0] * reach, y + d[1] * reach, z))
        hit = self.tree.ray_cast(start, Vector((-d[0], -d[1], 0.0)), reach + 1.0)
        return max(reach - hit[3], 0.0) if hit[0] else 0.0


def rock_spire(skin: RockSkin, centre, base: float, r: float, h: float, profile, lean: float,
               seed: int) -> None:  # fmt: skip
    """A needle or a peak in rings of corners. `profile` is what its foot adds to its tip's
    radius, the tip's (shares of r), and the power between them."""
    x, y = centre
    turn = mix32(seed, int(x * 1000)) % 628 / 100
    rows, sides = max(4, round(h / 3.0)), max(7, round(r * 1.5))
    rings = []
    for k in range(rows + 1):
        t = k / rows
        wide = r * (profile[1] + profile[0] * (1.0 - t) ** profile[2])
        bend, ring = r * lean * t * t, []
        for i in range(sides):
            angle = turn + 2 * math.pi * (i + 0.5 * (k % 2)) / sides
            c, s = math.cos(angle), math.sin(angle)
            place = (x + wide * c + bend * math.cos(turn), y + wide * s + bend * math.sin(turn),
                     base - 1.0 if k == 0 else base + h * t)  # fmt: skip
            room = r * 0.4 * (1.0 - 0.6 * t)
            ring.append(skin.point(place, (c, s), room, 1.0, min(r / 20, 0.45) if k else 0.0))
        rings.append(ring)
    for k, (below, above) in enumerate(zip(rings, rings[1:], strict=False)):
        for i in range(sides):
            j = (i + 1) % sides
            if k % 2:
                skin.faces += [(below[i], below[j], above[j]), (below[i], above[j], above[i])]
            else:
                skin.faces += [(below[i], below[j], above[i]), (below[j], above[j], above[i])]
    skin.faces += [(rings[-1][0], rings[-1][i], rings[-1][i + 1]) for i in range(1, sides - 1)]


def massif_rock(bm, layer, plan, ground: Ground, mouths, grass, collection) -> Cliffs:
    """The cliffs of a massif: its walls, cut into facets, spread over its flanks by
    `rock_nodes`, with moss, grass or snow where the rock lies flat enough."""
    m = plan["massif"]
    seed = seed_of(*m["origin"])
    top = (m["base"] + m["height"]) * MM + CURB
    entries = [b for b in plan["blocks"] if b["kind"] == "massif"]
    flanks = [poly_m(lot["polygon"]) for b in entries for lot in b["lots"]
              if lot["use"] == "flank"]  # fmt: skip
    solid = []
    for z0, z1, polygon in m["ledges"] + m["over"]:
        if z0 or z1:
            solid.append((poly_m(polygon), ledge_top(m, z0, z1)))
    for lot in (lot for b in entries for lot in b["lots"]):
        if lot["use"] not in ("rock", "flank") and lot["base"] == m["base"] + m["height"]:
            solid.append((poly_m(lot["polygon"]), lambda x, y: top - CURB))
    solid = [(bounds(p), p, height) for p, height in solid]
    corners = [p for _, polygon, _ in solid for p in polygon]

    def in_rock(x: float, y: float) -> bool:
        return any(b[0] <= x <= b[2] and b[1] <= y <= b[3] and inside(p, x, y)
                   for b, p, _ in solid)  # fmt: skip

    # Every wall, cut at the corners of the pieces beside it.
    edges = []
    for _, polygon, height in solid:
        if sum(a[0] * b[1] - b[0] * a[1] for a, b in
               zip(polygon, [*polygon[1:], polygon[0]], strict=True)) < 0:  # fmt: skip
            polygon = polygon[::-1]
        for a, b in zip(polygon, [*polygon[1:], polygon[0]], strict=True):
            size = math.dist(a, b)
            if size < 0.02:
                continue
            d = ((b[0] - a[0]) / size, (b[1] - a[1]) / size)
            stops = {0.0: a, size: b}
            for p in corners:
                along = (p[0] - a[0]) * d[0] + (p[1] - a[1]) * d[1]
                aside = abs((p[0] - a[0]) * d[1] - (p[1] - a[1]) * d[0])
                if aside < 0.02 and all(abs(along - s) > 0.05 for s in stops) and 0 < along < size:
                    stops[along] = p
            marks = [stops[s] for s in sorted(stops)]
            n = (d[1], -d[0])
            for p, q in zip(marks, marks[1:], strict=False):
                x, y = (p[0] + q[0]) / 2 + n[0] * 0.3, (p[1] + q[1]) / 2 + n[1] * 0.3
                edges.append((p, q, n, height, not in_rock(x, y), frozenset((a, b)) in mouths))

    # Which way the outline's corners move: between the walls that meet there.
    turns: dict = {}

    def spot(p):
        found = next((k for k in turns if math.dist(k, p) < 0.06), None)
        if found is None:
            found = p
            turns[p] = [0.0, 0.0, False, [], []]
        return turns[found]

    for p, q, n, _, outer, mouth in edges:
        if outer:
            for end in (p, q):
                turn = spot(end)
                turn[0] += n[0]
                turn[1] += n[1]
                turn[2] |= mouth
                turn[3].append(n)
    # The tops of all the walls that end at a corner, where each of them has a point.
    for p, q, _, height, _, _ in edges:
        for end in (p, q):
            found = next((k for k in turns if math.dist(k, end) < 0.06), None)
            if found:
                turns[found][4].append(height(*end) + CURB)

    def direction(p):
        turn = spot(p)
        size = math.hypot(turn[0], turn[1])
        if size < 0.2:
            return (0.0, 0.0)
        x, y = turn[0] / size, turn[1] / size
        far = 1.0 / max(min(x * n[0] + y * n[1] for n in turn[3]), 0.75)
        return (x * far, y * far)

    clear = [[v * MM for v in c] for c in m["features"]["clear"]]
    snow = m["features"]["snow"]
    snow = math.inf if snow is None else snow * MM
    way = None
    if m["approach"]:
        way = [tuple(v * MM for v in m["approach"]), tuple(v * MM for v in m["road"][0][:2])]

    def off_road(x: float, y: float) -> bool:
        if not way:
            return True
        (ax, ay), (bx, by) = way
        size = max(math.dist(*way), 1e-6)
        t = min(max(((x - ax) * (bx - ax) + (y - ay) * (by - ay)) / size**2, 0.0), 1.0)
        return math.hypot(x - ax - (bx - ax) * t, y - ay - (by - ay) * t) > 3.2

    def room(p, push) -> float:
        """How far the rock may spread from its outline before a street or the road."""
        size = math.hypot(*push)
        far = 0.3
        while size and far < ROCK_REACH:
            x, y = p[0] + push[0] * far, p[1] + push[1] * far
            if not any(inside(f, x, y) for f in flanks) or not off_road(x, y):
                break
            if any((x - a) ** 2 + (y - b) ** 2 < r * r for a, b, r in clear):
                break
            far += 0.4
        return max(far - 0.3, ROCK_TIGHT)

    steps = sorted({(m["base"] + z) * MM + CURB for z0, z1, _ in m["ledges"] + m["over"]
                    for z in (z0, z1)} | {top})  # fmt: skip
    low = min(ground.at(*p) for p in corners) - 3.0
    levels = [low + ROCK_ROW * k for k in range(int((top - low) / ROCK_ROW) + 1)]
    levels = sorted([z for z in levels if all(abs(z - s) > 1.3 for s in steps)] + steps)
    skin = RockSkin()
    rims = []
    for a, b, n, height, outer, mouth in edges:
        size = math.dist(a, b)
        count = max(1, round(size / ROCK_COLUMN))
        ends = [direction(a), direction(b)] if outer else [n, n]
        columns, caps = [], []
        for i in range(count + 1):
            t = i / count
            p = a if i == 0 else b if i == count else (a[0] + (b[0] - a[0]) * t,
                                                       a[1] + (b[1] - a[1]) * t)  # fmt: skip
            rim = height(*p) + CURB
            inner = min(max(t, 0.02), 0.98)
            foot = ground.under(a[0] + (b[0] - a[0]) * inner + n[0] * 0.4,
                                a[1] + (b[1] - a[1]) * inner + n[1] * 0.4)  # fmt: skip
            foot += PORTAL if mouth else 0.0
            # The end of a ledge's wall belongs to the outline.
            edge = outer or (i in (0, count) and any(math.dist(k, p) < 0.06 for k in turns))
            if edge:
                push = [ends[0][k] * (1 - t) + ends[1][k] * t for k in (0, 1)]
                push = push if outer else direction(p)
                space = room(p, push)
                if mouth or (i in (0, count) and spot(p)[2]):
                    space = 0.3
            else:
                push, space = n, ROCK_TIGHT
            if rim - foot < 0.7:
                columns.append(None)
                continue
            street = ground.at(*p)
            bottom = foot - (0.0 if mouth else 1.2)
            column = []
            tops = spot(p)[4] if edge and i in (0, count) else [rim]
            marks = [z for z in levels if all(abs(z - top) > 0.8 for top in tops)]
            marks = sorted({z for z in marks + tops if bottom + 0.4 < z < rim - 0.01})
            for z in [bottom, *marks, rim]:
                if edge:
                    # The same for every wall that ends here.
                    fall = min(max((top - z) / (top - low), 0.0), 1.0)
                    # Clear of the pavement below, and of a tunnel's face.
                    over = ROCK_OVERHANG * min(max((z - street - 5.0) / 5.0, 0.0), 1.0)
                    wide = max(space, over)
                else:
                    fall = 0.7
                    wide = space * min((rim - z) / 3.0, 1.0)
                free = all(abs(z - s) > 0.05 for s in steps + tops) and z != bottom
                loose = min(space / 3.0, 1.0) if edge else 0.25
                column.append(skin.point((*p, z), tuple(push), wide, fall, loose * free))
            columns.append(column)
            caps.append(column[-1])
        for left, right in zip(columns, columns[1:], strict=False):
            if left and right:
                skin.strip(left, right)
                if outer:
                    rims.append((left[-1], right[-1]))

    needles = len(skin.faces)
    for x, y, r, h in m["needles"]:
        # Broad at the foot, then a shaft that narrows to a blunt tip.
        rock_spire(skin, (x * MM, y * MM), ground.under(x * MM, y * MM), r * MM, h * MM,
                   (0.42, 0.34, 2.2), 0.5, seed)  # fmt: skip
    for x, y, r, h in m["peaks"]:
        rock_spire(skin, (x * MM, y * MM), top, r * MM, h * MM, (0.7, 0.06, 1.25), 0.25, seed)

    places = skin.carve(m["shape"], seed, collection)
    strata = (ROCK, ROCK_DARK, ROCK, ROCK_PALE)
    for k, face in enumerate(skin.faces):
        if len(set(face)) < 3:
            continue
        tri = [Vector(places[i]) for i in face]
        up = (tri[1] - tri[0]).cross(tri[2] - tri[0])
        if up.length < 1e-4:
            continue
        up = up.normalized().z
        middle = sum(tri, Vector()) / 3
        # Tilted beds of rock, a shade apart, with odd stones in them.
        bed = middle.z / 6.5 + (middle.x + middle.y * 0.6) / 60 + seed % 13
        colour = strata[int(bed) % 4]
        if mix32(seed, k) % 6 == 0:
            colour = strata[mix32(seed, k + 7) % 4]
        shade = 0.95 + (mix32(seed, k + 3) % 100) / 1000
        colour = tuple(c * shade for c in colour)
        if up > (0.62 if k < needles else 0.5):
            colour = grass if mix32(seed, k + 5) % 3 else ROCK_MOSS
        elif up > 0.45 and mix32(seed, k + 5) % 3 == 0:
            colour = ROCK_MOSS
        if middle.z > snow and up > 0.22 + 0.2 * (mix32(seed, k + 9) % 100) / 100:
            colour = SNOW
        add_face(bm, layer, tri, colour)
    for i, j in rims:
        # The top between the outline and the rock's own ragged rim.
        p, q = skin.places[i], skin.places[j]
        r, s = places[j], places[i]
        for tri in ((p, s, r), (p, r, q)):
            up = (Vector(tri[1]) - Vector(tri[0])).cross(Vector(tri[2]) - Vector(tri[0]))
            if up.length > 1e-3:
                add_face(bm, layer, tri if up.z > 0 else tri[::-1], grass)
    if way:
        # The road's way in from the street.
        (ax, ay), (bx, by) = way
        size = math.dist(*way)
        w = m["road_width"] * MM / 2 / size
        nx, ny = (by - ay) * w, (ax - bx) * w
        z0, z1 = ground.under(ax, ay) + CURB + 0.2, m["base"] * MM + CURB + 0.06
        add_face(bm, layer, ((ax + nx, ay + ny, z0), (bx + nx, by + ny, z1),
                             (bx - nx, by - ny, z1), (ax - nx, ay - ny, z0)), ASPHALT)  # fmt: skip
    return Cliffs(places, skin.faces)


def bounds(polygon) -> tuple[float, float, float, float]:
    xs, ys = [p[0] for p in polygon], [p[1] for p in polygon]
    return min(xs), min(ys), max(xs), max(ys)


def build_massifs(plan, materials, collection) -> None:
    """The mountain in the middle of a rocky city: ledges between jagged cliffs, the road
    that climbs them in hairpins, houses set into the rock and a gallery over a street."""
    m = plan["massif"]
    if m:
        ground = Ground(plan, over=True)
        grass = GRASS_BY_SEASON[plan["traits"]["season"]]
        mouths = {frozenset(poly_m(edge)) for t in m["tunnels"] for edge in t["mouths"]}
        first = m["blocks"][0]
        bm, layer = new_bmesh()
        for z0, z1, polygon in m["ledges"] + m["over"]:
            height = ledge_top(m, z0, z1)
            outline = poly_m(polygon)
            top = [(x, y, height(x, y) + CURB) for x, y in outline]
            if sum(a[0] * b[1] - b[0] * a[1] for a, b in
                   zip(outline, [*outline[1:], outline[0]], strict=True)) < 0:  # fmt: skip
                top.reverse()
            snowy = m["features"]["snow"] is not None and m["base"] + z1 > m["features"]["snow"]
            add_face(bm, layer, top, SNOW if snowy else grass if z0 == z1 else ROCK_MOSS)
        cliffs = massif_rock(bm, layer, plan, ground, mouths, grass, collection)
        base = m["base"] * MM + CURB
        massif_road(bm, layer, m, base, plan["lighting"]["lamps_on"])
        for k, house in enumerate(m["houses"]):
            rock_house(bm, layer, house, m["heading"], base, plan, first * 97 + k)
        for tunnel in m["tunnels"]:
            rock_tunnel(bm, layer, tunnel, ground, plan["lighting"]["lamps_on"])
        summit_rocks(bm, layer, m, grass)
        if m["gallery"]:
            rock_gallery(bm, layer, m, ground, seed_of(*m["origin"]))
        build_sights(plan, materials, collection, cliffs, ground)
        new_object(f"block_{first}_rock", bm, materials, collection)


def massif_road(bm, layer, m, base: float, lit: bool) -> None:
    """Asphalt along the ledges with a dashed line, a stone parapet on the drop's side and
    lamps at the bends."""
    points = [(x * MM, y * MM, z * MM + base + 0.06) for x, y, z in m["road"]]
    half = m["road_width"] * MM / 2
    across = []
    for k, p in enumerate(points):
        before, after = points[max(k - 1, 0)], points[min(k + 1, len(points) - 1)]
        u, v = Vector(p[:2]) - Vector(before[:2]), Vector(after[:2]) - Vector(p[:2])
        u = u.normalized() if u.length > 1e-6 else v.normalized()
        v = v.normalized() if v.length > 1e-6 else u
        n = Vector((-(u + v).y, (u + v).x))
        n.normalize()
        # A mitre at the corners, no longer than the road is wide.
        across.append(n * min(half / max(abs(n.dot(Vector((-u.y, u.x)))), 0.5), half * 1.45))
    posts = list(zip(points, across, strict=True))
    for (a, na), (b, nb) in zip(posts, posts[1:], strict=False):
        add_face(bm, layer, ((a[0] - na.x, a[1] - na.y, a[2]), (b[0] - nb.x, b[1] - nb.y, b[2]),
                             (b[0] + nb.x, b[1] + nb.y, b[2]),
                             (a[0] + na.x, a[1] + na.y, a[2])), ASPHALT)  # fmt: skip
        run = math.dist(a[:2], b[:2])
        if run < 9.0:
            continue
        d = ((b[0] - a[0]) / run, (b[1] - a[1]) / run)

        def at(s: float, w: float, a=a, b=b, d=d, run=run):
            t = s / run
            return (a[0] + d[0] * s - d[1] * w, a[1] + d[1] * s + d[0] * w,
                    a[2] + (b[2] - a[2]) * t)  # fmt: skip

        for i in range(int(run // 3.0)):
            s = 1.0 + i * 3.0
            quad = (at(s, -0.08), at(s + 1.4, -0.08), at(s + 1.4, 0.08), at(s, 0.08))
            add_face(bm, layer, [(x, y, z + 0.02) for x, y, z in quad], LINE_WHITE)
        # The mountain is on the left when the road runs along the frame's x.
        c, sn = (math.cos(math.radians(m["heading"])), math.sin(math.radians(m["heading"])))
        side = -1 if d[0] * c + d[1] * sn > 0 else 1
        w0, w1 = side * (half + 0.05), side * (half + 0.3)
        count = int(run // 2.4)
        for i in range(count):
            s0, s1 = run * i / count + 0.15, run * (i + 1) / count - 0.15
            low = [at(s0, w0), at(s1, w0), at(s1, w1), at(s0, w1)]
            parapet(bm, layer, low if side > 0 else low[::-1], 0.75)
        if lit or run > 14.0:
            for s in (run * 0.25, run * 0.75):
                x, y, z = at(s, w1)
                add_prism(bm, layer, (x, y), z, z + 2.6, 0.07, 0.05, 5, ROCK_DARK)
                add_prism(bm, layer, (x, y), z + 2.55, z + 2.95, 0.2, 0.26, 6,
                          LIT_WINDOW if lit else PLASTER, EMISSIVE if lit else BASE)  # fmt: skip


def parapet(bm, layer, low, height: float) -> None:
    """A low wall on a sloping base (its four corners, counter-clockwise)."""
    top = [(x, y, z + height) for x, y, z in low]
    add_face(bm, layer, top, ROCK_PALE)
    for i in range(4):
        j = (i + 1) % 4
        add_face(bm, layer, (low[i], low[j], top[j], top[i]), STONE)


def rock_house(bm, layer, house, heading: int, base: float, plan, seed: int) -> None:
    """A narrow painted house half inside the cliff, its front over the road's ledge."""
    x, y, z, width, floors, paint = house
    palette, lit = plan["traits"]["palette"], plan["lighting"]["lamps_on"]
    wall = oklch(palette["walls"][paint])
    shutter = SHUTTERS[mix32(seed, 1) % len(SHUTTERS)]
    half, z0 = width * MM / 2, z * MM + base

    def draw() -> None:
        rect = (-half, -1.5, half, 1.0)
        top = z0 + floors * 2.9 + 0.2
        add_box(bm, layer, rect, z0 - 0.3, top, wall, wall)
        roof = (-half - 0.2, -1.8, half + 0.2, 1.2)
        if mix32(seed, 2) % 3:
            add_box(bm, layer, roof, top, top + 0.3, oklch(palette["roof"]), oklch(palette["roof"]))
        else:
            add_ring(bm, layer, rect, top, top + 0.6, 0.25, wall, wall)
        front = next(s for s in walls(rect) if round(s.ny) == -1)
        n = 3 if width > 5_600 else 2
        for floor in range(floors):
            for i in range(n):
                t, w = (i + 0.5) / n, 0.45 / front.length
                zz = z0 + floor * 2.9 + 0.9
                if floor == 0 and i == mix32(seed, 3) % n:
                    front.quad(bm, layer, t - w, t + w, z0, z0 + 2.1, 0.04, shutter)
                    continue
                glow = lit and mix32(seed, floor * 7 + i) % 3 > 0
                glass, material = (LIT_WINDOW, EMISSIVE) if glow else (CURTAIN_GLASS, BASE)
                front.quad(bm, layer, t - w, t + w, zz, zz + 1.3, 0.04, glass, material)
                for s in (-1, 1):
                    k = t + s * w * 1.45
                    front.quad(bm, layer, k - w * 0.4, k + w * 0.4, zz, zz + 1.3, 0.06, shutter)

    framed(bm, Frame({"origin": [x, y], "heading": heading}), draw)


GALLERY_OPEN = 5.0
"""Half the width of a rock gallery's opening: the roadway and its verges."""
GALLERY_HALF = 8.0
GALLERY_SPRING, GALLERY_CROWN = 3.6, 6.2


PORTAL = 8.7
"""Height of the dressed face round a tunnel's mouth; the living rock starts above it."""
TUNNEL_OPEN = 5.3


def tunnel_arch() -> list[tuple[float, float]]:
    """A tunnel's section, from its right foot over the crown to its left one."""
    arch = 8
    ring = [(TUNNEL_OPEN, 0.0)]
    ring += [(TUNNEL_OPEN * math.cos(math.pi * i / arch),
              GALLERY_SPRING + (GALLERY_CROWN - GALLERY_SPRING) * math.sin(math.pi * i / arch))
             for i in range(arch + 1)]  # fmt: skip
    return [*ring, (-TUNNEL_OPEN, 0.0)]


def rock_tunnel(bm, layer, tunnel, ground: Ground, lit: bool) -> None:
    """A street's way through the massif: its vault, and a dressed stone face with a ring of
    voussoirs where it comes out of the rock."""
    points = [(x * MM, y * MM) for x, y in tunnel["points"]]
    ring = tunnel_arch()
    mouths = [poly_m(edge) for edge in tunnel["mouths"]]
    ends = {0: None, len(points) - 1: None}
    for mouth in mouths:
        middle = ((mouth[0][0] + mouth[1][0]) / 2, (mouth[0][1] + mouth[1][1]) / 2)
        ends[min(ends, key=lambda k, m=middle: math.dist(points[k], m))] = mouth
    sections = []
    for k, p in enumerate(points):
        q, r = Vector(points[max(k - 1, 0)]), Vector(points[min(k + 1, len(points) - 1)])
        t = (r - q).normalized()
        z = ground.at(*p) + CURB
        section = [(p[0] - t.y * w, p[1] + t.x * w, z + h) for w, h in ring]
        if ends.get(k):
            # Cut along the rock's face, however askew it stands to the street.
            a, b = ends[k]
            nx, ny = b[1] - a[1], a[0] - b[0]
            lean = t.x * nx + t.y * ny
            section = [(x + t.x * s, y + t.y * s, h) for x, y, h in section
                       for s in [((a[0] - x) * nx + (a[1] - y) * ny) / lean]]  # fmt: skip
        sections.append(section)
    for s0, s1 in zip(sections, sections[1:], strict=False):
        for i in range(len(ring) - 1):
            add_face(bm, layer, (s1[i], s1[i + 1], s0[i + 1], s0[i]), ROCK_DARK)
        if lit:
            x, y, z = ((u + v) / 2 for u, v in zip(s0[5], s1[5], strict=True))
            add_box(bm, layer, (x - 0.5, y - 0.5, x + 0.5, y + 0.5), z - 0.25, z - 0.1,
                    LIT_WINDOW, LIT_WINDOW, material=EMISSIVE)  # fmt: skip
    for k, mouth in ends.items():
        if mouth is None:
            continue
        a, b = mouth
        size = math.dist(a, b)
        u = ((b[0] - a[0]) / size, (b[1] - a[1]) / size)
        n = (u[1], -u[0])
        section = sections[k]
        z = min(p[2] for p in section)

        def face(s: float, h: float, out: float, a=a, u=u, n=n, z=z):
            return (a[0] + u[0] * s + n[0] * out, a[1] + u[1] * s + n[1] * out, z + h)

        # The opening in the face's own plane, from its left foot to its right one.
        hole = [((x - a[0]) * u[0] + (y - a[1]) * u[1], h - z) for x, y, h in section]
        if hole[0][0] > hole[-1][0]:
            hole.reverse()
        last = len(hole) - 1
        frame = [(0.0, 0.0), (0.0, PORTAL * 0.6), (0.0, PORTAL)]
        frame += [(size * i / 6, PORTAL) for i in range(1, 6)]
        frame += [(size, PORTAL), (size, PORTAL * 0.6), (size, 0.0)]
        out = 0.35
        for i in range(last):
            p, q, r, s = hole[i], hole[i + 1], frame[i + 1], frame[i]
            add_face(bm, layer, [face(*c, out) for c in (p, q, r, s)][::-1],
                     (ROCK_PALE, STONE)[i % 2])  # fmt: skip
            # The soffit, from the face back into the vault, and the voussoirs before it.
            add_face(bm, layer, (face(*p, out), face(*q, out), face(*q, -0.1), face(*p, -0.1)),
                     ROCK_DARK)  # fmt: skip
            cx, cy = (hole[0][0] + hole[last][0]) / 2, 2.0
            grow = [(cx + (c[0] - cx) * 1.13, cy + (c[1] - cy) * 1.16 if c[1] > 0 else 0.0)
                    for c in (p, q)]  # fmt: skip
            rim = [face(*c, out + 0.25) for c in (p, q, grow[1], grow[0])]
            back = [face(*c, out) for c in (p, q, grow[1], grow[0])]
            add_face(bm, layer, rim[::-1], (STONE, ROCK_PALE)[i % 2])
            add_face(bm, layer, (rim[3], rim[2], back[2], back[3]), STONE)
            add_face(bm, layer, (rim[1], rim[0], back[0], back[1]), STONE)
        # Piers at its sides close the joint with the living rock.
        for s0, s1 in ((-0.7, 0.02), (size - 0.02, size + 0.7)):
            low = [face(s0, 0.0, -1.4), face(s0, 0.0, 0.5), face(s1, 0.0, 0.5),
                   face(s1, 0.0, -1.4)]  # fmt: skip
            parapet(bm, layer, low, PORTAL + 0.75)
        # A cornice along the top, back to the rock.
        low = [face(0.0, PORTAL, -0.2), face(0.0, PORTAL, out + 0.3),
               face(size, PORTAL, out + 0.3), face(size, PORTAL, -0.2)]  # fmt: skip
        parapet(bm, layer, low, 0.6)


def summit_rocks(bm, layer, m, grass) -> None:
    """Boulders and bushes on the open top over the streets."""
    top = m["height"]
    for z0, _, polygon in m["over"]:
        if z0 != top:
            continue
        outline = poly_m(polygon)
        x0, y0, x1, y1 = bbox_m(polygon)
        z = (m["base"] + top) * MM + CURB
        for i in range(int((x1 - x0) * (y1 - y0) / 45)):
            n = mix32(seed_of(*polygon[0]), i)
            x = x0 + (x1 - x0) * (n % 1000) / 1000
            y = y0 + (y1 - y0) * (n // 1000 % 1000) / 1000
            r = 0.7 + (n // 1_000_000 % 100) / 60
            if any(math.dist((x, y), (a * MM, b * MM)) < r + 3.0
                   for a, b, _ in m["features"]["tents"]):  # fmt: skip
                continue
            if all(inside(outline, x + dx * r * 1.3, y + dy * r * 1.3)
                   for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1))):  # fmt: skip
                colours = (ROCK, ROCK_PALE, ROCK_MOSS) if n % 3 else (grass, ROCK_MOSS, grass)
                boulder(bm, layer, (x, y), z - 0.3, r, r * 1.1, n % 9973, colours)


def rock_gallery(bm, layer, m, ground: Ground, seed: int) -> None:
    """A shoulder of the mountain over a street: a vault of rock, highest against the
    massif, on the pavements either side."""
    points = [(x * MM, y * MM) for x, y in m["gallery"]]
    middle = points[len(points) // 2]
    centre = Vector((0.0, 0.0))
    ledge = [p for _, _, polygon in m["ledges"] for p in poly_m(polygon)]
    for p in ledge:
        centre += Vector(p) / len(ledge)
    first, last = Vector(points[0]), Vector(points[-1])
    d = (last - first).normalized()
    n = Vector((-d.y, d.x))
    towards = 1.0 if (centre - Vector(middle)).dot(n) > 0 else -1.0
    arch = 8
    sections = []
    for k, p in enumerate(points):
        q, r = Vector(points[max(k - 1, 0)]), Vector(points[min(k + 1, len(points) - 1)])
        t = (r - q).normalized()
        across = Vector((-t.y, t.x))
        z = ground.at(*p) + CURB
        inner = [(GALLERY_OPEN, 0.0)]
        inner += [(GALLERY_OPEN * math.cos(math.pi * i / arch),
                   GALLERY_SPRING + (GALLERY_CROWN - GALLERY_SPRING) * math.sin(math.pi * i / arch))
                  for i in range(arch + 1)]  # fmt: skip
        inner.append((-GALLERY_OPEN, 0.0))
        # The outside, from the side of w > 0 over the top: it slopes up to the massif.
        near, far = m["height"] * MM * 0.42 + 6.0, 9.0
        outer = []
        shares = (1.0, 1.0, 1.0, 0.8, 0.5, 0.15, -0.2, -0.55, -0.85, -1.0, -1.0, -1.0)
        for i, w in enumerate(shares):
            rim = far + (near - far) * (0.5 + 0.5 * w * towards) ** 1.4
            share = {0: 0.0, 1: 0.45, 2: 0.85, 9: 0.85, 10: 0.45, 11: 0.0}.get(i, 1.0)
            wobble = (mix32(seed + k, i) % 100 / 100 - 0.5) * (1.8 if share else 0.0)
            # Lower towards both mouths, and never off the pavement.
            dip = 1.0 - 0.18 * abs(2 * k / (len(points) - 1) - 1) ** 2
            outer.append((w * GALLERY_HALF - (0.0 if abs(w) < 1 else math.copysign(
                (mix32(seed + k, i + 50) % 100) / 160, w)), max(rim * share * dip + wobble, 0.0)
                if share else 0.0))  # fmt: skip
        sections.append(
            (
                [(p[0] + across.x * w, p[1] + across.y * w, z + h) for w, h in inner],
                [(p[0] + across.x * w, p[1] + across.y * w, z + h) for w, h in outer],
            )
        )
    greys = (ROCK, ROCK_DARK, ROCK_PALE, ROCK_DARK, ROCK)
    for k, ((in0, out0), (in1, out1)) in enumerate(zip(sections, sections[1:], strict=False)):
        for i in range(len(out0) - 1):
            for j, tri in enumerate(((out0[i], out0[i + 1], out1[i + 1]),
                                     (out0[i], out1[i + 1], out1[i]))):  # fmt: skip
                crown = 3 <= i <= 7 and mix32(seed, k * 31 + i) % 3
                add_face(bm, layer, tri, ROCK_MOSS if crown else greys[mix32(
                    seed, k * 53 + i * 3 + j) % len(greys)])  # fmt: skip
        for i in range(len(in0) - 1):
            add_face(bm, layer, (in1[i], in1[i + 1], in0[i + 1], in0[i]), ROCK_DARK)
    # Both mouths: a face of rock round a ring of dressed stone.
    for (ring, outside), flip in ((sections[0], False), (sections[-1], True)):
        steps = len(outside) - 1
        for i in range(steps):
            j0 = round(i * (len(ring) - 1) / steps)
            j1 = round((i + 1) * (len(ring) - 1) / steps)
            corners = [ring[j0], outside[i], outside[i + 1], ring[j1]]
            corners = corners[:3] if j0 == j1 else corners
            add_face(bm, layer, corners[::-1] if not flip else corners,
                     greys[mix32(seed, 900 + i) % len(greys)])  # fmt: skip


# ------------------------------------------------------------- the mountain's sights

CONCRETE_PALE = (0.80, 0.79, 0.76)
RAIL_STEEL = (0.36, 0.38, 0.42)
BRIDGE_GREEN = (0.16, 0.36, 0.32)
CABLE_RED = (0.86, 0.14, 0.10)
CABIN_COLOURS = {"contemporary": (0.86, 0.14, 0.10), "metropolis": (0.95, 0.72, 0.12),
                 "cyberpunk": (0.20, 0.21, 0.26), "futuristic": (0.96, 0.97, 0.98),
                 "solarpunk": (0.30, 0.66, 0.36)}  # fmt: skip
NEON_PINK, NEON_CYAN, NEON_AMBER = (1.0, 0.10, 0.55), (0.08, 0.85, 1.0), (1.0, 0.62, 0.10)
SKY_GLASS = (0.56, 0.80, 0.88)
ROPE = (0.62, 0.50, 0.32)
TENTS = ((0.95, 0.45, 0.10), (0.12, 0.50, 0.72), (0.85, 0.75, 0.15), (0.55, 0.20, 0.50))
CANVAS = ((0.90, 0.84, 0.70), (0.78, 0.18, 0.14), (0.24, 0.34, 0.62))
FIRE = (1.0, 0.45, 0.10)
FALL_WATER = ((0.80, 0.91, 0.95), (0.55, 0.78, 0.86), (0.90, 0.96, 0.98))
MODERN_STYLES = ("contemporary", "metropolis", "cyberpunk", "futuristic", "solarpunk")


class Way:
    """A straight way between two points in space: places `s` metres along it, `w` to its
    left and `h` above it."""

    def __init__(self, a, b) -> None:
        self.a, self.b = Vector(a), Vector(b)
        flat = (self.b - self.a).to_2d()
        self.length = flat.length
        self.d = flat.normalized()
        self.climb = (self.b.z - self.a.z) / max(self.length, 1e-6)

    def at(self, s: float, w: float = 0.0, h: float = 0.0) -> tuple[float, float, float]:
        return (self.a.x + self.d.x * s - self.d.y * w, self.a.y + self.d.y * s + self.d.x * w,
                self.a.z + self.climb * s + h)  # fmt: skip

    def slab(self, bm, layer, s0, s1, w0, w1, h0, h1, side, top, material=BASE, rise=None) -> None:
        """A block of the way between two places along and across it; `rise(s)` bends it."""
        lift = rise or (lambda s: 0.0)
        low = [self.at(s, w, h0 + lift(s)) for s, w in ((s0, w0), (s1, w0), (s1, w1), (s0, w1))]
        high = [self.at(s, w, h1 + lift(s)) for s, w in ((s0, w0), (s1, w0), (s1, w1), (s0, w1))]
        add_face(bm, layer, high, top, material)
        add_face(bm, layer, low[::-1], side, material)
        for i in range(4):
            j = (i + 1) % 4
            add_face(bm, layer, (low[i], low[j], high[j], high[i]), side, material)

    def beam(self, bm, layer, p, q, thick, colour, material=BASE) -> None:
        add_beam(bm, layer, self.at(*p), self.at(*q), thick, colour, material)

    def steps(self, size: float) -> list[float]:
        n = max(1, round(self.length / size))
        return [self.length * k / n for k in range(n + 1)]


def handrail(bm, layer, way: Way, w: float, colour, height=1.1, step=2.0, rise=None) -> None:
    lift = rise or (lambda s: 0.0)
    marks = way.steps(step)
    for s in marks:
        way.beam(bm, layer, (s, w, lift(s)), (s, w, lift(s) + height), 0.1, colour)
    for s, t in zip(marks, marks[1:], strict=False):
        for h in (height, height * 0.55):
            way.beam(bm, layer, (s, w, lift(s) + h), (t, w, lift(t) + h), 0.08, colour)


def bridge_suspension(bm, layer, way: Way, half, lit) -> None:
    """Two portals, two draped cables with their hangers and a thin deck."""
    size = way.length
    way.slab(bm, layer, 0, size, -half, half, -0.45, 0.0, RAIL_STEEL, ASPHALT)
    ends, high = (size * 0.12, size * 0.88), 3.0 + size * 0.15
    for s in ends:
        for w in (-half - 0.3, half + 0.3):
            way.slab(bm, layer, s - 0.45, s + 0.45, w - 0.35, w + 0.35, -1.6, high, CABLE_RED,
                     CABLE_RED)  # fmt: skip
        for h in (high - 0.8, high * 0.55):
            way.slab(bm, layer, s - 0.3, s + 0.3, -half, half, h, h + 0.6, CABLE_RED, CABLE_RED)
        way.slab(bm, layer, s - 0.6, s + 0.6, -half - 0.7, half + 0.7, -1.6, -0.45, CABLE_RED,
                 CABLE_RED)  # fmt: skip

    def drape(s: float) -> float:
        if s < ends[0]:
            return 0.4 + (high - 0.4) * s / ends[0]
        if s > ends[1]:
            return 0.4 + (high - 0.4) * (size - s) / (size - ends[1])
        t = (s - ends[0]) / (ends[1] - ends[0])
        return 1.3 + (high - 1.3) * (2 * t - 1) ** 2

    marks = way.steps(2.0)
    for w in (-half - 0.3, half + 0.3):
        for s, t in zip(marks, marks[1:], strict=False):
            way.beam(bm, layer, (s, w, drape(s)), (t, w, drape(t)), 0.2, CABLE_RED)
            way.beam(bm, layer, (s, w, -0.1), (s, w, drape(s)), 0.07, STEEL)
        handrail(bm, layer, way, w * 0.96, WHITE)


def bridge_arch(bm, layer, way: Way, half, lit) -> None:
    """A trussed steel arch that carries the deck from below."""
    size, drop = way.length, min(way.length * 0.24, 11.0)
    way.slab(bm, layer, 0, size, -half, half, -0.5, 0.0, BRIDGE_GREEN, ASPHALT)
    marks = way.steps(3.0)

    def under(s: float) -> float:
        return -0.9 - drop * (2 * s / size - 1) ** 2

    for w in (-half + 0.3, half - 0.3):
        for k, (s, t) in enumerate(zip(marks, marks[1:], strict=False)):
            way.beam(bm, layer, (s, w, under(s)), (t, w, under(t)), 0.5, BRIDGE_GREEN)
            way.beam(bm, layer, (s, w, under(s)), (s, w, -0.4), 0.22, BRIDGE_GREEN)
            if k % 2:
                way.beam(bm, layer, (s, w, under(s)), (t, w, -0.4), 0.14, BRIDGE_GREEN)
            else:
                way.beam(bm, layer, (s, w, -0.4), (t, w, under(t)), 0.14, BRIDGE_GREEN)
        handrail(bm, layer, way, w, BRIDGE_GREEN)
    for s in marks[1:-1]:
        way.beam(bm, layer, (s, -half + 0.3, under(s)), (s, half - 0.3, under(s)), 0.2,
                 BRIDGE_GREEN)  # fmt: skip
    for s in marks[1::3]:
        for w in (-half + 0.3, half - 0.3):
            way.beam(bm, layer, (s, w, 0), (s, w, 3.0), 0.1, ROCK_DARK)
            way.slab(bm, layer, s - 0.2, s + 0.2, w - 0.2, w + 0.2, 3.0, 3.4,
                     LIT_WINDOW if lit else WHITE, WHITE, EMISSIVE if lit else BASE)  # fmt: skip


def bridge_truss(bm, layer, way: Way, half, lit) -> None:
    """A box of dark steel lattice with pipes along it and strips of neon."""
    dark, high = (0.15, 0.16, 0.20), 3.6
    way.slab(bm, layer, 0, way.length, -half, half, -0.4, 0.0, dark, (0.24, 0.24, 0.28))
    marks = way.steps(3.6)
    for w in (-half, half):
        for h in (0.0, high):
            way.beam(bm, layer, (0, w, h), (way.length, w, h), 0.34, dark)
        for k, s in enumerate(marks):
            way.beam(bm, layer, (s, w, 0), (s, w, high), 0.24, dark)
            if k:
                p, q = ((marks[k - 1], w, 0), (s, w, high)) if k % 2 else (
                    (marks[k - 1], w, high), (s, w, 0))  # fmt: skip
                way.beam(bm, layer, p, q, 0.18, dark)
        glow = NEON_PINK if w < 0 else NEON_CYAN
        for h in (high + 0.28, -0.55):
            way.beam(bm, layer, (0, w, h), (way.length, w, h), 0.2, glow, EMISSIVE)
    for s in marks:
        way.beam(bm, layer, (s, -half, high), (s, half, high), 0.2, dark)
    for w, colour in (
        (-0.7, (0.55, 0.30, 0.12)),
        (0.1, (0.42, 0.44, 0.46)),
        (0.8, (0.6, 0.5, 0.1)),
    ):
        add_tube(bm, layer, way.at(0, w, -0.75), way.at(way.length, w, -0.75), 0.28, colour, 8)


def bridge_tube(bm, layer, way: Way, half, lit) -> None:
    """A slim tube of glass in white rings, with a thread of light under it."""
    marks, r = way.steps(2.4), half * 1.05
    sides = 10
    ring = [(r * math.cos(2 * math.pi * k / sides), 1.3 + r * math.sin(2 * math.pi * k / sides))
            for k in range(sides)]  # fmt: skip
    for s, t in zip(marks, marks[1:], strict=False):
        for k in range(sides):
            (w0, h0), (w1, h1) = ring[k], ring[(k + 1) % sides]
            glass = h0 + h1 > 1.6
            add_face(bm, layer, (way.at(s, w0, h0), way.at(s, w1, h1), way.at(t, w1, h1),
                                 way.at(t, w0, h0)), SKY_GLASS if glass else FUT_WHITE)  # fmt: skip
    for s in marks:
        for k in range(sides):
            (w0, h0), (w1, h1) = ring[k], ring[(k + 1) % sides]
            way.beam(bm, layer, (s, w0 * 1.04, h0), (s, w1 * 1.04, h1), 0.26, FUT_WHITE)
    way.beam(bm, layer, (0, 0, 1.3 - r - 0.1), (way.length, 0, 1.3 - r - 0.1), 0.24, NEON_CYAN,
             EMISSIVE)  # fmt: skip


def bridge_garden(bm, layer, way: Way, half, lit) -> None:
    """A garden on a deck of timber, hung by stays from two white masts that lean out."""
    size = way.length
    way.slab(bm, layer, 0, size, -half, half, -0.6, 0.0, WHITE, (0.66, 0.50, 0.32))
    high = 4.0 + size * 0.2
    for end, lean in ((0.6, -1), (size - 0.6, 1)):
        for w in (-half - 0.1, half + 0.1):
            way.beam(bm, layer, (end, w, -1.4), (end + lean * 1.6, w * 0.25, high), 0.55, WHITE)
            for k in range(1, 7):
                s = end - lean * size * 0.075 * k
                h = high * (1 - 0.07 * (6 - k))
                way.beam(bm, layer, (end + lean * 1.6 * h / high, w * (1 - 0.75 * h / high), h),
                         (s, w, 0.0), 0.09, WHITE)  # fmt: skip
    for i, s in enumerate(way.steps(1.7)[1:-1]):
        for w in (-half + 0.45, half - 0.45):
            way.slab(bm, layer, s - 0.75, s + 0.75, w - 0.4, w + 0.4, 0.0, 0.5, WHITE, DIRT)
            x, y, z = way.at(s, w, 0.45)
            n = mix32(i * 2 + (w > 0), 77)
            shrub(bm, layer, x, y, z, 0.7 + (n % 50) / 100, leaf(n, i))
            if n % 3 == 0:
                x, y, z = way.at(s, w * 1.35, -1.2)
                shrub(bm, layer, x, y, z, 0.7, IVY)
    for w in (-half, half):
        way.beam(bm, layer, (0, w, 1.0), (size, w, 1.0), 0.09, WHITE)


def bridge_masonry(bm, layer, way: Way, half, piers, kind: str, seed: int) -> None:
    """Arches of stone on tall piers: a Roman viaduct, a walled medieval bridge with a gate
    tower, or a ruin fallen in between with vines on it."""
    stone, pale = {"viaduct": (TRAVERTINE, MARBLE), "stone": (FIELDSTONE[1], FIELDSTONE[2]),
                   "broken": (STONE, ROCK_PALE)}[kind]  # fmt: skip
    size = way.length
    stops = [(0.0, None)]
    for x, y, z in piers:
        s = (Vector((x * MM, y * MM)) - way.a.to_2d()).dot(way.d)
        stops.append((s, z * MM + CURB))
    stops.append((size, None))
    gap = None
    if kind == "broken":
        spans = [(b[0] - a[0], k) for k, (a, b) in enumerate(zip(stops, stops[1:], strict=False))]
        long = max(spans)[1]
        middle = (stops[long][0] + stops[long + 1][0]) / 2
        hole = min(4.0, max(spans)[0] * 0.17)
        gap = (middle - hole, middle + hole)
    thick, wide = 1.15, half + 0.15

    def whole(s0: float, s1: float) -> bool:
        return gap is None or s1 <= gap[0] or s0 >= gap[1]

    for (s0, _), (s1, _) in zip(stops, stops[1:], strict=False):
        a, b = s0 + (0.9 if s0 else 0.0), s1 - (0.9 if s1 < size else 0.0)
        rise = min((b - a) * 0.42, 9.0)
        n = max(6, round((b - a) / 1.5))
        marks = [a + (b - a) * k / n for k in range(n + 1)]

        def under(s: float, a=a, b=b, rise=rise) -> float:
            t = 2 * (s - a) / (b - a) - 1
            return -thick - rise + rise * math.sqrt(max(0.0, 1 - t * t))

        for s, t in zip(marks, marks[1:], strict=False):
            if not whole(s, t):
                continue
            hs, ht = under(s), under(t)
            for w, turn in ((-wide, 1), (wide, -1)):
                face = (way.at(s, w, hs), way.at(t, w, ht), way.at(t, w, 0.0), way.at(s, w, 0.0))
                add_face(bm, layer, face[::turn], stone)
                # The ring of voussoirs, just proud of the wall.
                out = w * 1.03
                ring = (way.at(s, out, hs), way.at(t, out, ht), way.at(t, out, ht + 0.55),
                        way.at(s, out, hs + 0.55))  # fmt: skip
                add_face(bm, layer, ring[::turn], pale)
            add_face(bm, layer, (way.at(s, wide, hs), way.at(t, wide, ht), way.at(t, -wide, ht),
                                 way.at(s, -wide, hs)), stone)  # fmt: skip
        for s, t in zip(marks, marks[1:], strict=False):
            if not whole(s, t):
                continue
            way.slab(bm, layer, s, t, -wide - 0.15, wide + 0.15, 0.0, 0.14, pale, stone)
            for w in (-wide, wide):
                if kind == "broken" and mix32(seed, int(s * 10) + (w > 0)) % 3 == 0:
                    continue
                high = 1.0 if kind != "stone" or int(s / 1.5) % 2 else 1.7
                way.slab(bm, layer, s, t, w - 0.2, w + 0.2, 0.14, high, pale, pale)
    for s, foot in stops[1:-1]:
        top = -thick - 0.2
        low = foot - way.at(s)[2] - 1.0
        n = max(1, round((top - low) / 7.0))
        for k in range(n):
            h0, h1 = low + (top - low) * k / n, low + (top - low) * (k + 1) / n
            grow = 0.35 * (n - k - 1)
            way.slab(bm, layer, s - 0.9 - grow * 0.6, s + 0.9 + grow * 0.6, -wide - grow,
                     wide + grow, h0, h1, stone if k % 2 else pale, pale)  # fmt: skip
        # The spandrels over the pier.
        way.slab(bm, layer, s - 0.9, s + 0.9, -wide, wide, top - 0.2, 0.14, stone, stone)
    if kind == "stone":
        s = min(4.0, size * 0.2)
        for w in (-wide + 0.1, wide - 0.1):
            way.slab(bm, layer, s - 1.6, s + 1.6, w - 0.6, w + 0.6, -1.0, 4.2, stone, stone)
        way.slab(bm, layer, s - 1.8, s + 1.8, -wide - 0.7, wide + 0.7, 4.2, 8.0, stone, pale)
        for k in range(4):
            for w in (-wide - 0.5, wide + 0.5):
                t = s - 1.8 + k * 1.03
                way.slab(bm, layer, t, t + 0.55, w - 0.25, w + 0.25, 8.0, 8.9, pale, pale)
        x, y, z = way.at(s, 0.0, 8.0)
        add_prism(bm, layer, (x, y), z, z + 4.2, 2.1, 0.0, 4, SPIRE_BLUE,
                  rotation=math.atan2(way.d.y, way.d.x) + math.pi / 4)  # fmt: skip
    if kind == "broken":
        for k, s in enumerate(way.steps(2.2)):
            if whole(s - 1.0, s + 1.0) and mix32(seed, k + 90) % 3:
                for w in (-wide - 0.12, wide + 0.12):
                    drop = 1.5 + mix32(seed, k * 2 + (w > 0)) % 40 / 10
                    way.slab(bm, layer, s - 0.35, s + 0.35, w - 0.08, w + 0.08, -drop, 0.9, IVY,
                             MOSS)  # fmt: skip


def bridge_rope(bm, layer, way: Way, half, lit) -> None:
    """Planks on sagging ropes between two pairs of posts."""
    size, half = way.length, 1.1
    dip = size * 0.06

    def sag(s: float) -> float:
        return -dip * (1 - (2 * s / size - 1) ** 2)

    for k in range(int(size / 0.62)):
        s = 0.1 + k * 0.62
        tone = (WOOD, DARK_WOOD, TANK)[mix32(k, 11) % 3]
        way.slab(bm, layer, s, min(s + 0.48, size), -half, half, -0.12, 0.0, tone, tone, rise=sag)
    marks = way.steps(1.6)
    for w in (-half - 0.05, half + 0.05):
        for s, t in zip(marks, marks[1:], strict=False):
            way.beam(bm, layer, (s, w, sag(s) + 1.25), (t, w, sag(t) + 1.25), 0.15, ROPE)
            way.beam(bm, layer, (s, w, sag(s) - 0.15), (t, w, sag(t) - 0.15), 0.18, ROPE)
            way.beam(bm, layer, (s, w, sag(s) - 0.1), (s, w, sag(s) + 1.25), 0.07, ROPE)
        for s, out in ((0.0, -1), (size, 1)):
            way.beam(bm, layer, (s, w, -0.8), (s, w, 2.3), 0.4, DARK_WOOD)
            way.beam(bm, layer, (s, w, 2.1), (s + out * 1.8, w, 0.0), 0.12, ROPE)
    for s in (0.0, size):
        way.beam(bm, layer, (s, -half - 0.6, 2.2), (s, half + 0.6, 2.2), 0.3, DARK_WOOD)


def bridge_red(bm, layer, way: Way, half, lit) -> None:
    """A humped bridge of lacquered timber with lanterns, a little gate at each end."""
    size = way.length
    hump = min(size * 0.09, 4.0)

    def rise(s: float) -> float:
        return hump * (1 - (2 * s / size - 1) ** 2)

    marks = way.steps(2.0)
    for s, t in zip(marks, marks[1:], strict=False):
        for w0, w1, h0, h1, colour, top in (
            (-half, half, -0.35, 0.0, DARK_WOOD, WOOD),
            (-half - 0.15, -half + 0.15, -0.8, -0.1, LACQUER, LACQUER),
            (half - 0.15, half + 0.15, -0.8, -0.1, LACQUER, LACQUER),
        ):
            low = [way.at(u, w, h + rise(u)) for h in (h0, h1)
                   for u, w in ((s, w0), (t, w0), (t, w1), (s, w1))]  # fmt: skip
            add_face(bm, layer, low[4:], top)
            add_face(bm, layer, low[:4][::-1], colour)
            add_face(bm, layer, (low[0], low[1], low[5], low[4]), colour)
            add_face(bm, layer, (low[2], low[3], low[7], low[6]), colour)
    # A bow of timber under it, down against the rock at both ends.
    for w in (-half + 0.4, half - 0.4):
        for s, t in zip(marks, marks[1:], strict=False):
            u, v = (rise(q) * 1.9 - hump * 0.9 - 1.8 for q in (s, t))
            way.beam(bm, layer, (s, w, u), (t, w, v), 0.42, LACQUER)
            way.beam(bm, layer, (s, w, u), (s, w, rise(s) - 0.3), 0.2, DARK_WOOD)
    for w in (-half, half):
        handrail(bm, layer, way, w, LACQUER, 1.15, 2.0, rise)
    for k, s in enumerate(marks[1:-1]):
        if k % 2 == 0:
            for w in (-half - 0.35, half + 0.35):
                x, y, z = way.at(s, w, rise(s) + 0.9)
                hanging_lantern(bm, layer, x, y, z, lit)
    for s in (0.6, size - 0.6):
        for w in (-half, half):
            way.beam(bm, layer, (s, w, -0.3), (s, w, 3.6), 0.34, LACQUER)
        way.beam(bm, layer, (s, -half - 0.7, 2.9), (s, half + 0.7, 2.9), 0.26, LACQUER)
        for w0, w1 in ((-half - 1.0, 0.0), (0.0, half + 1.0)):
            way.beam(bm, layer, (s, w0, 3.95 if w0 else 3.65), (s, w1, 3.95 if w1 else 3.65), 0.36,
                     (0.14, 0.12, 0.12))  # fmt: skip


def mountain_bridge(bm, layer, bridge, style: str, lit: bool) -> None:
    a, b = ([v * MM for v in bridge[k]] for k in ("from", "to"))
    a[2], b[2] = a[2] + CURB, b[2] + CURB
    way = Way(a, b)
    # Both ends lie on the rock.
    way = Way(way.at(-1.2, 0, 0.12), way.at(way.length + 0.8, 0, 0.12))
    half, kind = bridge["width"] * MM / 2, bridge["kind"]
    if kind in ("viaduct", "stone", "broken"):
        bridge_masonry(bm, layer, way, half, bridge["piers"], kind, seed_of(*bridge["from"][:2]))
        return
    draw = {"suspension": bridge_suspension, "arch": bridge_arch, "truss": bridge_truss,
            "tube": bridge_tube, "garden": bridge_garden, "rope": bridge_rope,
            "red": bridge_red}[kind]  # fmt: skip
    draw(bm, layer, way, half, lit)


def pinnacle(bm, layer, lot, style: str, grass, snow, lit: bool) -> None:
    """The needle of rock a bridge ends on, flat on top, with a small building of the style."""
    x, y = (v * MM for v in lot["stack"]["at"])
    r, h = lot["stack"]["radius"] * MM, lot["stack"]["height"] * MM
    z0 = lot["base"] * MM + CURB
    seed, sides = seed_of(*lot["stack"]["at"]), 11
    rows = max(5, round(h / 3.4))
    rings = []
    for k in range(rows + 1):
        t = k / rows
        waist = 1.0 - 0.34 * math.sin(math.pi * min(t * 1.15, 1.0)) * (0.8 + 0.4 * t)
        ring = []
        for i in range(sides):
            n = mix32(seed, i * 7 + 1)
            m = mix32(seed, k * 53 + i)
            rib = 0.84 + (n % 100) / 100 * 0.16
            q = r * waist * rib * (0.93 + (m % 100) / 1000)
            if k == rows:
                q = r * 0.86
            a = 2 * math.pi * (i + 0.35 * ((m // 100 % 100) / 100 - 0.5)) / sides
            up = 0.0 if k in (0, rows) else ((m // 10_000 % 100) / 100 - 0.5) * 1.6
            ring.append((x + q * math.cos(a), y + q * math.sin(a), z0 + h * t + up))
        rings.append(ring)
    strata = (ROCK, ROCK_DARK, ROCK, ROCK_PALE)
    for k, (low, high) in enumerate(zip(rings, rings[1:], strict=False)):
        for i in range(sides):
            j = (i + 1) % sides
            for n, tri in enumerate(((low[i], low[j], high[j]), (low[i], high[j], high[i]))):
                m = mix32(seed, k * 97 + i * 2 + n)
                # Tilted beds, as in the mountain beside it.
                bed = sum(p[2] for p in tri) / 19.5 + (tri[0][0] + tri[0][1] * 0.6) / 17
                colour = strata[int(bed + seed % 13 + (m % 5 == 0)) % 4]
                shade = 0.93 + (m // 7 % 100) / 800
                colour = tuple(c * shade for c in colour)
                if snow is not None and m % 9 == 0 and sum(p[2] for p in tri) / 3 > snow:
                    colour = SNOW
                elif m % 11 == 0:
                    colour = ROCK_MOSS
                add_face(bm, layer, tri, colour)
    top, z = SNOW if snow is not None else grass, z0 + h
    add_face(bm, layer, rings[-1], top)
    for k in range(5):
        m = mix32(seed, 400 + k)
        a = m % 628 / 100
        boulder(bm, layer, (x + r * 0.72 * math.cos(a), y + r * 0.72 * math.sin(a)), z - 0.3, 0.8,
                0.9 + m % 7 / 10, m % 9973, (ROCK, ROCK_PALE, ROCK_MOSS))  # fmt: skip
    s = r * 0.42
    rect = (x - s, y - s, x + s, y + s)
    glow, material = (LIT_WINDOW, EMISSIVE) if lit else (CURTAIN_GLASS, BASE)
    if style == "asian":
        red_posts(bm, layer, rect, z, z + 2.8, 2.6)
        railing(bm, layer, (x - s - 0.7, y - s - 0.7, x + s + 0.7, y + s + 0.7), z)
        curved_roof(bm, layer, rect, z + 2.8, 1.9, TILES["teal"], 0.9, 0.6)
    elif style == "rome":
        tholos(bm, layer, (x, y), z, s * 1.25, 5.5, (0.62, 0.30, 0.16))
    elif style == "medieval":
        round_tower(bm, layer, (x, y), z - 0.5, z + 7.0, s, FIELDSTONE[0], SPIRE_BLUE, BANNERS[0])
    elif style == "countryside":
        add_box(bm, layer, rect, z, z + 2.6, WOOD, WOOD)
        add_gable(bm, layer, rect, z + 2.6, 1.8, (0.42, 0.24, 0.14), WOOD, 0.7)
    elif style == "ruins":
        for k in range(6):
            a = math.pi * k / 3
            n = mix32(seed, 600 + k) % 100 / 100
            add_prism(bm, layer, (x + s * 1.2 * math.cos(a), y + s * 1.2 * math.sin(a)), z,
                      z + 1.2 + 3.4 * n, 0.42, 0.36, 8, STONE)  # fmt: skip
        shrub(bm, layer, x, y, z, 1.4, IVY)
    elif style == "cyberpunk":
        add_box(bm, layer, rect, z, z + 3.0, (0.16, 0.17, 0.21), (0.16, 0.17, 0.21))
        add_ring(bm, layer, rect, z + 1.6, z + 2.1, 0.08, NEON_PINK, NEON_PINK)
        for w in walls(rect):
            w.quad(bm, layer, 0.05, 0.95, z + 1.6, z + 2.1, 0.12, NEON_PINK, EMISSIVE)
        add_prism(bm, layer, (x, y), z + 3.0, z + 13.0, 0.22, 0.06, 5, STEEL)
        add_prism(bm, layer, (x, y), z + 13.0, z + 13.4, 0.25, 0.25, 6, BEACON, EMISSIVE)
    elif style == "futuristic":
        add_prism(bm, layer, (x, y), z, z + 1.0, s * 0.7, s * 0.7, 12, FUT_WHITE)
        add_prism(bm, layer, (x, y), z + 1.0, z + 3.2, s * 1.35, s * 1.5, 14, SKY_GLASS)
        add_prism(bm, layer, (x, y), z + 3.2, z + 4.6, s * 1.6, s * 0.3, 14, FUT_WHITE)
    elif style == "solarpunk":
        add_prism(bm, layer, (x, y), z, z + 3.0, s, s, 10, SKY_GLASS)
        add_prism(bm, layer, (x, y), z + 3.0, z + 3.4, s * 1.4, s * 1.4, 10, WHITE)
        add_blob(bm, layer, (x, y), z + 3.3, z + 6.6, s * 1.25, 8, (0.30, 0.60, 0.20))
    else:
        # A round lookout of glass under a flat roof.
        add_prism(bm, layer, (x, y), z, z + 0.4, s * 1.4, s * 1.4, 12, CONCRETE_PALE)
        add_prism(bm, layer, (x, y), z + 0.4, z + 3.2, s, s, 12, glow, material)
        add_prism(bm, layer, (x, y), z + 3.2, z + 3.7, s * 1.45, s * 1.45, 12, WHITE)


# --------------------------------------------------------------------------- ways up


def cable(way: Way, s: float, sag: float) -> float:
    t = s / way.length
    return -4 * sag * t * (1 - t)


def shed(bm, layer, frame, rect, z: float, style: str, height: float, lit: bool) -> None:
    """A station of the cableway or of the funicular, open towards its low x."""
    paint, roof = CABIN_COLOURS.get(style, WHITE), (0.30, 0.32, 0.36)
    x0, y0, x1, y1 = rect

    def draw() -> None:
        wall = {"cyberpunk": (0.18, 0.19, 0.23), "futuristic": FUT_WHITE}.get(style, CONCRETE_PALE)
        add_box(bm, layer, (x0, y0, x1, y1), z - 0.4, z + 0.3, wall, wall)
        for y in (y0, y1 - 0.4):
            add_box(bm, layer, (x0, y, x1, y + 0.4), z + 0.3, z + height, wall, wall)
        add_box(bm, layer, (x1 - 0.4, y0, x1, y1), z + 0.3, z + height, wall, wall)
        for w in walls((x0, y0, x1, y1))[:3]:
            w.quad(bm, layer, 0.15, 0.85, z + height * 0.35, z + height * 0.75, 0.05,
                   LIT_WINDOW if lit else CURTAIN_GLASS, EMISSIVE if lit else BASE)  # fmt: skip
        if style == "solarpunk":
            add_box(bm, layer, (x0 - 1, y0 - 0.6, x1 + 0.6, y1 + 0.6), z + height, z + height + 0.5,
                    WHITE, (0.30, 0.60, 0.20))  # fmt: skip
        else:
            # A roof that sweeps up over the mouth.
            low, high = z + height, z + height + 2.0
            top = [(x0 - 1.4, y0 - 0.6, high), (x1 + 0.6, y0 - 0.6, low), (x1 + 0.6, y1 + 0.6, low),
                   (x0 - 1.4, y1 + 0.6, high)]  # fmt: skip
            up = [(x, y, h + 0.4) for x, y, h in top]
            add_face(bm, layer, up, FUT_WHITE if style == "futuristic" else roof)
            add_face(bm, layer, top[::-1], roof)
            for i in range(4):
                j = (i + 1) % 4
                add_face(bm, layer, (top[i], top[j], up[j], up[i]), paint)

    framed(bm, frame, draw)


def way_frame(way: Way, s: float, back: bool) -> Frame:
    """A frame at a place on a way, its x away from the way's middle."""
    x, y, _ = way.at(s)
    frame = Frame({"origin": [0, 0], "heading": 0})
    frame.ox, frame.oy, frame.heading = x, y, 1
    k = -1 if back else 1
    frame.c, frame.s = way.d.x * k, way.d.y * k
    return frame


def cableway(bm, layer, ascent, station, style: str, lit: bool) -> None:
    a, b = ([v * MM for v in ascent[k]] for k in ("from", "to"))
    a[2], b[2] = a[2] + CURB, b[2] + CURB
    way = Way(a, b)
    sag, size = way.length * 0.045, way.length
    marks = way.steps(4.0)
    for w in (-1.35, 1.35):
        for s, t in zip(marks, marks[1:], strict=False):
            way.beam(bm, layer, (s, w, cable(way, s, sag)), (t, w, cable(way, t, sag)), 0.17,
                     (0.12, 0.12, 0.13))  # fmt: skip
    paint = CABIN_COLOURS[style]
    for s, w in ((size * 0.3, -1.35), (size * 0.66, 1.35)):
        hang = cable(way, s, sag)
        x, y, z = way.at(s, w, hang)
        add_beam(bm, layer, (x, y, z), (x, y, z - 1.7), 0.16, STEEL)
        add_box(bm, layer, (x - 0.5, y - 0.12, x + 0.5, y + 0.12), z - 0.1, z + 0.2, STEEL, STEEL)
        frame = way_frame(way, s, False)
        frame.ox, frame.oy = x, y

        def cabin(z=z) -> None:
            add_slab(bm, layer, [(-1.9, -0.9), (-1.4, -1.3), (1.4, -1.3), (1.9, -0.9), (1.9, 0.9),
                                 (1.4, 1.3), (-1.4, 1.3), (-1.9, 0.9)], z - 4.3, z - 3.3, paint,
                     paint)  # fmt: skip
            glass = (LIT_WINDOW, EMISSIVE) if lit else (CURTAIN_GLASS, BASE)
            add_slab(bm, layer, [(-1.8, -0.85), (-1.35, -1.2), (1.35, -1.2), (1.8, -0.85),
                                 (1.8, 0.85), (1.35, 1.2), (-1.35, 1.2), (-1.8, 0.85)], z - 3.3,
                     z - 2.2, *[glass[0]] * 2, glass[1])  # fmt: skip
            add_box(bm, layer, (-1.95, -1.35, 1.95, 1.35), z - 2.2, z - 1.7, paint, WHITE)

        framed(bm, frame, cabin)
    # The upper station on the rim, the lower one on its lot under a pylon.
    steel = NEON_CYAN if style == "cyberpunk" else paint
    ground = station["base"] * MM + CURB
    for s, foot in ((0.2, a[2] - 7.0), (size - 0.5, ground)):
        head = way.at(s)[2]
        for w in (-2.3, 2.3):
            x, y, _ = way.at(s, w)
            add_beam(bm, layer, (x, y, foot), (x, y, head + 0.9), 0.5, STEEL)
        way.slab(bm, layer, s - 0.4, s + 0.4, -2.8, 2.8, 0.3, 0.9, steel, steel,
                 EMISSIVE if style == "cyberpunk" else BASE)  # fmt: skip
        for w in (-1.35, 1.35):
            x, y, z = way.at(s, w)
            add_prism(bm, layer, (x, y), z - 0.15, z + 0.2, 0.6, 0.6, 8, STEEL)
    room = min(station["station"]["radius"] * MM * 0.8, 6.0)
    shed(bm, layer, way_frame(way, 0.4, True), (0.0, -2.6, 3.6, 2.6), a[2] - 7.0, style, 4.6, lit)
    shed(bm, layer, way_frame(way, size, False), (-room * 0.5, -room * 0.7, room, room * 0.7),
         ground, style, 4.8, lit)  # fmt: skip


def funicular(bm, layer, ascent, station, style: str, lit: bool) -> None:
    """A car on rails down a sloping viaduct."""
    a, b = ([v * MM for v in ascent[k]] for k in ("from", "to"))
    way = Way((a[0], a[1], a[2] + CURB), (b[0], b[1], b[2] + CURB))
    size, half = way.length, ascent["width"] * MM / 2
    paint = CABIN_COLOURS[style]
    way.slab(bm, layer, -0.5, size, -half, half, -0.9, 0.0, CONCRETE_PALE, CONCRETE)
    for s in way.steps(1.0):
        way.slab(bm, layer, s - 0.12, s + 0.12, -0.95, 0.95, 0.0, 0.1, DARK_WOOD, DARK_WOOD)
    for w in (-0.6, 0.6):
        way.beam(bm, layer, (0, w, 0.18), (size, w, 0.18), 0.13, STEEL)
    for w in (-half + 0.1, half - 0.1):
        handrail(bm, layer, way, w, RAIL_STEEL, 0.9, 2.4)
    for x, y, z in ascent["piers"]:
        s = (Vector((x * MM, y * MM)) - way.a.to_2d()).dot(way.d)
        foot = z * MM - way.at(s)[2]
        for w in (-half + 0.35, half - 0.35):
            way.slab(bm, layer, s - 0.4, s + 0.4, w - 0.35, w + 0.35, foot - 0.5, -0.8,
                     CONCRETE_PALE, CONCRETE)  # fmt: skip
        way.slab(bm, layer, s - 0.6, s + 0.6, -half - 0.1, half + 0.1, -1.5, -0.85, CONCRETE,
                 CONCRETE)  # fmt: skip
    # A stepped car: three level compartments.
    s0 = size * 0.42
    for k in range(3):
        s = s0 + k * 2.0
        x, y, z = way.at(s + 1.0)
        frame = way_frame(way, s + 1.0, False)

        def draw(z=z) -> None:
            up = abs(way.climb) + 0.35
            add_box(bm, layer, (-1.0, -1.25, 1.0, 1.25), z - 0.1, z + up + 0.9, paint, paint)
            glass = (LIT_WINDOW, EMISSIVE) if lit else (CURTAIN_GLASS, BASE)
            add_box(bm, layer, (-0.97, -1.2, 0.97, 1.2), z + up + 0.9, z + up + 2.0,
                    glass[0], glass[0], glass[1])  # fmt: skip
            add_box(bm, layer, (-1.0, -1.3, 1.0, 1.3), z + up + 2.0, z + up + 2.3, WHITE, WHITE)

        framed(bm, frame, draw)
    ground = station["base"] * MM + CURB
    room = min(station["station"]["radius"] * MM * 0.8, 6.5)
    shed(bm, layer, way_frame(way, size, False), (-room * 0.4, -room * 0.62, room, room * 0.62),
         ground, style, b[2] - ground + 4.4, lit)  # fmt: skip
    for w in (-half - 0.3, half + 0.3):
        way.slab(bm, layer, -0.8, -0.4, w - 0.2, w + 0.2, -0.2, 4.0, WHITE, WHITE)
    way.slab(bm, layer, -2.4, 1.2, -half - 0.8, half + 0.8, 4.0, 4.4, paint, WHITE)


def glass_lift(bm, layer, ascent, style: str, lit: bool) -> None:
    """A shaft of glass before the cliff, with a gangway to the top."""
    a, b = ([v * MM for v in ascent[k]] for k in ("from", "to"))
    x, y, foot, top = b[0], b[1], b[2] + CURB, a[2] + CURB
    frame_colour = {"cyberpunk": (0.17, 0.18, 0.22)}.get(style, FUT_WHITE)
    glow = {"cyberpunk": NEON_PINK, "futuristic": NEON_CYAN}.get(style)
    way = Way((x, y, top), (a[0], a[1], top))
    frame = way_frame(way, 0.0, False)
    head, r = top + 4.2, 1.6

    def draw() -> None:
        add_box(bm, layer, (-r - 0.8, -r - 0.8, r + 0.8, r + 0.8), foot - 1.0, foot + 3.4,
                frame_colour, frame_colour)  # fmt: skip
        add_box(bm, layer, (-r + 0.15, -r + 0.15, r - 0.15, r - 0.15), foot, head, SKY_GLASS, WHITE)
        rows = max(2, round((head - foot) / 4.0))
        for k in range(rows + 1):
            z = foot + (head - foot) * k / rows
            add_ring(bm, layer, (-r + 0.15, -r + 0.15, r - 0.15, r - 0.15), z - 0.18, z + 0.18, 0.2,
                     frame_colour, frame_colour)  # fmt: skip
        for dx in (-r, r):
            for dy in (-r, r):
                add_beam(bm, layer, (dx, dy, foot), (dx, dy, head + 0.3), 0.34, frame_colour)
                if glow:
                    add_beam(bm, layer, (dx * 1.12, dy * 1.12, foot + 3.4),
                             (dx * 1.12, dy * 1.12, head), 0.12, glow, EMISSIVE)  # fmt: skip
        z = foot + (top - foot) * 0.62
        add_box(
            bm,
            layer,
            (-r + 0.05, -r + 0.05, r - 0.05, r - 0.05),
            z,
            z + 2.6,
            LIT_WINDOW if lit else CABIN_COLOURS[style],
            WHITE,
            EMISSIVE if lit else BASE,
        )
        add_box(bm, layer, (-r - 0.4, -r - 0.4, r + 0.4, r + 0.4), head, head + 0.6, frame_colour,
                (0.30, 0.60, 0.20) if style == "solarpunk" else frame_colour)  # fmt: skip
        add_box(bm, layer, (r - 0.2, -1.2, way.length + 0.8, 1.2), top - 0.4, top + 0.05,
                frame_colour, frame_colour)  # fmt: skip
        for dy in (-1.2, 1.2):
            add_beam(bm, layer, (r, dy, top + 1.1), (way.length + 0.5, dy, top + 1.1), 0.1,
                     frame_colour)  # fmt: skip

    framed(bm, frame, draw)


def hoist(bm, layer, ascent, heading: int, style: str) -> None:
    """A treadwheel crane on the rim, letting a platform of goods down the cliff."""
    x, y, z = ascent["from"]
    top, low = z * MM + CURB, ascent["to"][2] * MM + CURB
    timber = (WOOD, DARK_WOOD)

    def draw() -> None:
        for dx in (-1.5, 1.5):
            add_beam(bm, layer, (dx, 2.4, top), (dx, 0.4, top + 5.4), 0.34, timber[1])
            add_beam(bm, layer, (dx, 0.4, top - 0.5), (dx, 0.4, top + 5.4), 0.38, timber[1])
            add_beam(bm, layer, (dx, 0.4, top + 2.6), (dx, -2.6, top + 5.0), 0.28, timber[0])
            add_beam(bm, layer, (dx, 2.6, top + 5.2), (dx, -3.4, top + 5.2), 0.36, timber[1])
        for dy, h in ((-3.0, 5.2), (0.4, 5.2), (0.4, 2.6)):
            add_beam(bm, layer, (-1.7, dy, top + h), (1.7, dy, top + h), 0.3, timber[0])
        roof = {"asian": TILES["black"], "medieval": (0.45, 0.24, 0.14)}.get(style, timber[0])
        add_gable(bm, layer, (-1.9, -3.4, 1.9, 2.4), top + 5.4, 1.5, roof, timber[0], 0.4)
        # The treadwheel.
        for k in range(12):
            t, u = 2 * math.pi * k / 12, 2 * math.pi * (k + 1) / 12
            for dx in (-0.7, 0.7):
                add_beam(bm, layer, (dx, 1.0 + 1.5 * math.cos(t), top + 1.7 + 1.5 * math.sin(t)),
                         (dx, 1.0 + 1.5 * math.cos(u), top + 1.7 + 1.5 * math.sin(u)), 0.2,
                         timber[0])  # fmt: skip
        z = low + (top - low) * 0.55
        for dx in (-1.2, 1.2):
            add_beam(bm, layer, (dx, -3.0, top + 5.1), (dx, -3.0, z), 0.12, ROPE)
        add_box(bm, layer, (-1.5, -4.0, 1.5, -2.0), z - 0.25, z, timber[1], timber[0])
        add_box(bm, layer, (-1.1, -3.6, -0.1, -2.6), z, z + 0.9, TANK, WOOD)
        add_prism(bm, layer, (0.8, -3.0), z, z + 1.0, 0.45, 0.4, 8, TANK)

    framed(bm, Frame({"origin": [x, y], "heading": heading}), draw)


# ------------------------------------------------------------ sights of every style


def window_grid(bm, layer, wall: Wall, z0: float, floors: int, floor_h: float, seed: int,
                lit: bool, step: float = 2.4, high: float = 0.55) -> None:  # fmt: skip
    count = max(1, int(wall.length / step))
    for f in range(floors):
        for i in range(count):
            t, w = (i + 0.5) / count, min(0.55, wall.length / count * 0.3) / wall.length
            glow = lit and mix32(seed, f * 41 + i) % 3 > 0
            z = z0 + f * floor_h + floor_h * 0.25
            glass, material = (LIT_WINDOW, EMISSIVE) if glow else (CURTAIN_GLASS, BASE)
            wall.quad(bm, layer, t - w, t + w, z, z + floor_h * high, 0.05, glass, material)


def sight_observatory(bm, layer, rect, z, h, look) -> None:
    """White domes for telescopes over a round building."""
    x0, y0, x1, y1 = rect
    cx, cy, r = (x0 + x1) / 2, (y0 + y1) / 2, min(x1 - x0, y1 - y0) * 0.36
    add_box(bm, layer, (x0, cy - r * 0.6, x1, cy + r * 0.6), z, z + h * 0.24, CONCRETE_PALE, WHITE)
    for w in walls((x0, cy - r * 0.6, x1, cy + r * 0.6)):
        window_grid(bm, layer, w, z, 1, h * 0.24, 5, look["lit"])
    for x, y, q, high in ((cx, cy, r, h * 0.42), (x0 + r * 0.55, cy, r * 0.5, h * 0.36)):
        add_prism(bm, layer, (x, y), z, z + high, q, q, 16, WHITE)
        add_prism(bm, layer, (x, y), z + high, z + high + 0.5, q * 1.08, q * 1.08, 16, STEEL)
        base = z + high + 0.5
        for k in range(5):
            a0, a1 = math.pi / 2 * k / 5, math.pi / 2 * (k + 1) / 5
            add_prism(bm, layer, (x, y), base + q * math.sin(a0), base + q * math.sin(a1),
                      q * math.cos(a0), q * math.cos(a1) if k < 4 else 0, 16, WHITE,
                      cap=False)  # fmt: skip
        # The open slit, towards the front.
        for k in range(1, 4):
            a0, a1 = math.pi / 2 * k / 5, math.pi / 2 * (k + 1) / 5
            p = [(x + dx * q * 0.16, y - q * 1.02 * math.cos(a), base + q * 1.02 * math.sin(a))
                 for a, dx in ((a0, -1), (a0, 1), (a1, 1), (a1, -1))]  # fmt: skip
            add_face(bm, layer, p, ARCH_SHADOW)
        add_beam(bm, layer, (x, y - q * 0.4, base + q * 0.5), (x, y - q * 1.15, base + q * 1.0),
                 q * 0.2, STEEL)  # fmt: skip


def sight_grand_hotel(bm, layer, rect, z, h, look) -> None:
    """A castle of a hotel: steep green roofs, turrets and hundreds of windows."""
    x0, y0, x1, y1 = rect
    wall, trim, roof = (0.80, 0.70, 0.54), (0.92, 0.88, 0.78), (0.22, 0.46, 0.40)
    w, d = x1 - x0, y1 - y0
    floors = max(3, int(h * 0.55 / 3.0))
    top, lit = z + floors * 3.0, look["lit"]
    wings = [((x0 + w * 0.08, y0 + d * 0.3, x1 - w * 0.08, y1 - d * 0.1), top),
             ((x0 + w * 0.34, y0 + d * 0.1, x1 - w * 0.34, y1), top + 3.0)]  # fmt: skip
    for k, (r, high) in enumerate(wings):
        add_box(bm, layer, r, z, high, wall, wall)
        add_ring(bm, layer, r, high - 0.4, high, 0.3, trim, trim)
        for i, side in enumerate(walls(r)):
            window_grid(bm, layer, side, z, round((high - z) / 3.0), 3.0, k * 9 + i, lit, 2.2)
        add_mansard(bm, layer, r, high, roof, trim, 3.0)
        rise = min(r[2] - r[0], r[3] - r[1]) * 0.55
        add_hip(bm, layer, (r[0] + 1.4, r[1] + 1.4, r[2] - 1.4, r[3] - 1.4), high + 2.6, roof)
        add_box(bm, layer, (r[0] + 2, r[3] - 2.4, r[0] + 3, r[3] - 1.4), high, high + rise + 3.0,
                trim, trim)  # fmt: skip
    q = min(w, d) * 0.12
    for x, y, high in ((x0 + w * 0.1, y0 + d * 0.32, top + 2),
                       (x1 - w * 0.1, y0 + d * 0.32, top + 2),
                       (x0 + w * 0.36, y0 + d * 0.12, top + 6)):  # fmt: skip
        add_prism(bm, layer, (x, y), z, high, q, q, 10, trim)
        add_prism(bm, layer, (x, y), high, high + q * 3.2, q * 1.25, 0, 10, roof)
    front = walls(wings[1][0])[0]
    front.quad(bm, layer, 0.35, 0.65, z, z + 3.0, 0.08, DOOR)
    add_box(bm, layer, front.slab(0.25, 0.75, 0.0, 1.6), z + 3.0, z + 3.3, look["accent"],
            look["accent"])  # fmt: skip


def lattice_mast(bm, layer, x: float, y: float, z: float, h: float, r: float, colours) -> None:
    rows = max(4, round(h / 3.0))
    corners = ((-1, -1), (1, -1), (1, 1), (-1, 1))
    for k in range(rows):
        q0, q1 = r * (1 - 0.85 * k / rows), r * (1 - 0.85 * (k + 1) / rows)
        z0, z1 = z + h * k / rows, z + h * (k + 1) / rows
        colour = colours[k % len(colours)]
        for i, (dx, dy) in enumerate(corners):
            ex, ey = corners[(i + 1) % 4]
            add_beam(bm, layer, (x + dx * q0, y + dy * q0, z0), (x + dx * q1, y + dy * q1, z1), 0.2,
                     colour)  # fmt: skip
            add_beam(bm, layer, (x + dx * q0, y + dy * q0, z0), (x + ex * q1, y + ey * q1, z1),
                     0.12, colour)  # fmt: skip


def dish(bm, layer, x: float, y: float, z: float, r: float, turn: float, colour) -> None:
    """A parabolic aerial that looks up and out."""
    d = Vector((math.cos(turn), math.sin(turn), 0.55)).normalized()
    side = d.cross(Vector((0, 0, 1))).normalized()
    up = side.cross(d)
    centre, n = Vector((x, y, z)), 10
    ring = [centre + d * r * 0.45 + (side * math.cos(2 * math.pi * k / n)
            + up * math.sin(2 * math.pi * k / n)) * r for k in range(n)]  # fmt: skip
    for k in range(n):
        p, q = ring[k], ring[(k + 1) % n]
        add_face(bm, layer, (centre, p, q), colour)
        add_face(bm, layer, (centre, q, p), colour)
    add_beam(bm, layer, centre, centre + d * r * 0.9, 0.12, STEEL)


def sight_relay(bm, layer, rect, z, h, look) -> None:
    """A bunker bristling with masts and dishes, all red beacons."""
    x0, y0, x1, y1 = rect
    w, d, dark = x1 - x0, y1 - y0, (0.17, 0.18, 0.22)
    body = (x0 + w * 0.12, y0 + d * 0.12, x1 - w * 0.12, y1 - d * 0.12)
    add_box(bm, layer, body, z, z + 5.0, dark, (0.24, 0.25, 0.30))
    for k, side in enumerate(walls(body)):
        side.quad(bm, layer, 0.03, 0.97, z + 3.6, z + 4.0, 0.06, NEON_CYAN if k % 2 else NEON_PINK,
                  EMISSIVE)  # fmt: skip
        window_grid(bm, layer, side, z, 1, 3.4, k, True, 3.0, 0.35)
    r = min(w, d)
    for x, y, high in (
        (x0 + w * 0.32, y0 + d * 0.62, h * 1.25),
        (x0 + w * 0.7, y0 + d * 0.7, h * 0.95),
    ):
        lattice_mast(bm, layer, x, y, z + 5.0, high, r * 0.1, (dark, (0.70, 0.10, 0.12)))
        for t in (0.5, 0.75, 1.0):
            add_prism(bm, layer, (x, y), z + 5.0 + high * t, z + 5.6 + high * t, 0.4, 0.3, 6,
                      BEACON, EMISSIVE)  # fmt: skip
        dish(bm, layer, x, y - r * 0.08, z + 5.0 + high * 0.38, r * 0.1, -1.2, WHITE)
    for k in range(3):
        x = x0 + w * (0.26 + 0.24 * k)
        add_prism(bm, layer, (x, y0 + d * 0.3), z + 5.0, z + 6.4, 0.3, 0.3, 6, STEEL)
        dish(bm, layer, x, y0 + d * 0.3, z + 6.4, r * 0.13, -1.9 + 0.35 * k, (0.80, 0.82, 0.85))


def annulus(bm, layer, centre, r0, r1, z0, z1, n, side, top, material=BASE, tilt=0.0) -> None:
    """A flat ring, tilted about its x axis."""

    def at(r: float, a: float, z: float):
        x, y = r * math.cos(a), r * math.sin(a)
        return (centre[0] + x, centre[1] + y, z + y * tilt)

    for k in range(n):
        a, b = 2 * math.pi * k / n, 2 * math.pi * (k + 1) / n
        add_face(bm, layer, (at(r0, a, z1), at(r1, a, z1), at(r1, b, z1), at(r0, b, z1)), top,
                 material)  # fmt: skip
        add_face(bm, layer, (at(r0, b, z0), at(r1, b, z0), at(r1, a, z0), at(r0, a, z0)), side,
                 material)  # fmt: skip
        add_face(bm, layer, (at(r1, a, z0), at(r1, b, z0), at(r1, b, z1), at(r1, a, z1)), side,
                 material)  # fmt: skip
        add_face(bm, layer, (at(r0, b, z0), at(r0, a, z0), at(r0, a, z1), at(r0, b, z1)), side,
                 material)  # fmt: skip


def sight_halo(bm, layer, rect, z, h, look) -> None:
    """Rings of glass that float round a slender mast."""
    x0, y0, x1, y1 = rect
    c, r = ((x0 + x1) / 2, (y0 + y1) / 2), min(x1 - x0, y1 - y0) / 2
    h = h * 1.2
    add_prism(bm, layer, c, z, z + 1.0, r * 0.7, r * 0.6, 18, FUT_WHITE)
    add_prism(bm, layer, c, z + 1.0, z + h * 0.5, r * 0.22, r * 0.1, 12, FUT_WHITE)
    add_prism(bm, layer, c, z + h * 0.5, z + h, r * 0.1, r * 0.02, 12, FUT_WHITE)
    for t, q, tilt in ((0.42, 1.0, 0.0), (0.66, 0.74, 0.14)):
        zz = z + h * t
        annulus(
            bm, layer, c, r * q * 0.78, r * q, zz, zz + 0.4, 28, FUT_WHITE, FUT_WHITE, tilt=tilt
        )
        annulus(bm, layer, c, r * q * 0.8, r * q * 0.98, zz + 0.4, zz + 2.4, 28, SKY_GLASS,
                SKY_GLASS, tilt=tilt)  # fmt: skip
        annulus(bm, layer, c, r * q * 0.77, r * q * 1.01, zz + 2.4, zz + 2.8, 28, FUT_WHITE,
                FUT_WHITE, tilt=tilt)  # fmt: skip
        annulus(bm, layer, c, r * q * 1.01, r * q * 1.04, zz + 0.1, zz + 0.35, 28, NEON_CYAN,
                NEON_CYAN, EMISSIVE, tilt)  # fmt: skip
        for k in range(3):
            a = 2 * math.pi * k / 3 + t
            x, y = r * q * 0.8 * math.cos(a), r * q * 0.8 * math.sin(a)
            add_beam(bm, layer, (c[0], c[1], zz + 1.0), (c[0] + x, c[1] + y, zz + 1.0 + y * tilt),
                     0.4, FUT_WHITE)  # fmt: skip
    add_prism(bm, layer, c, z + h, z + h + 0.6, 0.4, 0.4, 8, NEON_CYAN, EMISSIVE)


def sight_terraces(bm, layer, rect, z, h, look) -> None:
    """Round gardens one above the other with water running down, and wind turbines."""
    x0, y0, x1, y1 = rect
    c, r = ((x0 + x1) / 2, (y0 + y1) / 2 + (y1 - y0) * 0.06), min(x1 - x0, y1 - y0) / 2
    levels = 4
    for k in range(levels):
        q, zz = r * (0.94 - 0.2 * k), z + 1.9 * k
        add_prism(bm, layer, c, zz, zz + 1.7, q, q * 0.98, 18, WHITE)
        add_prism(bm, layer, c, zz + 1.7, zz + 1.9, q * 0.96, q * 0.96, 18, look["grass"])
        for i in range(round(q * 3.2)):
            a = 2 * math.pi * i / round(q * 3.2)
            if abs(math.sin(a) + 1) < 0.12:
                continue  # the water's way down
            s = 0.55 + mix32(k * 50 + i, 3) % 60 / 100
            shrub(bm, layer, c[0] + q * 0.86 * math.cos(a), c[1] + q * 0.86 * math.sin(a),
                  zz + 1.8, s, leaf(k * 50 + i, 9))  # fmt: skip
        out, up = c[1] - q - 0.12, c[1] - q * 0.8
        add_box(bm, layer, (c[0] - 1.1, out, c[0] + 1.1, up), zz, zz + 2.0, FALL_WATER[0],
                FALL_WATER[1], GLOSS)  # fmt: skip
    top = z + 1.9 * levels
    add_prism(bm, layer, c, top, top + 3.2, r * 0.24, r * 0.24, 10, SKY_GLASS)
    add_prism(bm, layer, c, top + 3.2, top + 3.6, r * 0.32, r * 0.32, 10, WHITE)
    for side, high in ((-1, h * 1.15), (1, h * 0.9)):
        x, y = c[0] + side * r * 0.72, c[1] + r * 0.62
        add_prism(bm, layer, (x, y), z, z + high, 0.36, 0.2, 8, WHITE)
        hub = z + high
        for k in range(3):
            a = math.pi / 2 + 2 * math.pi * k / 3 + side * 0.4
            tip = (x + high * 0.36 * math.cos(a), y - 0.5, hub + high * 0.36 * math.sin(a))
            add_beam(bm, layer, (x, y - 0.5, hub), tip, 0.34, WHITE)
        add_box(bm, layer, (x - 0.4, y - 0.7, x + 0.4, y + 0.9), hub - 0.4, hub + 0.4, WHITE, WHITE)


def sight_temple(bm, layer, rect, z, h, look) -> None:
    """A temple on the crag, on a terrace with a flight of steps up to it."""
    x0, y0, x1, y1 = rect
    rise, d = h * 0.2, (y1 - y0) * 0.24
    add_box(bm, layer, (x0, y0 + d, x1, y1), z, z + rise, TRAVERTINE, (0.80, 0.74, 0.62))
    xm, w = (x0 + x1) / 2, (x1 - x0) * 0.26
    n = max(4, round(rise / 0.45))
    for k in range(n):
        add_box(bm, layer, (xm - w, y0 + d * k / n, xm + w, y0 + d + 0.01), z + rise * k / n,
                z + rise * (k + 1) / n, MARBLE, MARBLE)  # fmt: skip
    m = 0.7
    temple(bm, layer, (x0 + m, y0 + d + m, x1 - m, y1 - m), z + rise, h * 0.75, look["roof"], "s",
           look["accent"])  # fmt: skip
    for x in (x0 + 0.8, x1 - 0.8):
        fire(bm, layer, (x, y0 + d + 0.9), z + rise, 1.3)


def fire(bm, layer, at, z: float, height: float) -> None:
    add_prism(bm, layer, at, z, z + height * 0.6, 0.22, 0.45, 7, DARK_WOOD)
    add_prism(bm, layer, at, z + height * 0.6, z + height * 1.25, 0.34, 0.0, 6, FIRE, EMISSIVE)


def sight_castle(bm, layer, rect, z, h, look) -> None:
    """A castle at the edge of the cliff: a keep and four towers in a curtain wall."""
    x0, y0, x1, y1 = rect
    stone, m = FIELDSTONE[0], min(x1 - x0, y1 - y0)
    q = max(1.3, m * 0.12)
    r = (x0 + q, y0 + q, x1 - q, y1 - q)
    wall_h, t = h * 0.36, 1.0
    for x, y, u, v in ((r[0], r[1], r[2], r[1] + t), (r[0], r[3] - t, r[2], r[3]),
                       (r[0], r[1], r[0] + t, r[3]), (r[2] - t, r[1], r[2], r[3])):  # fmt: skip
        add_box(bm, layer, (x, y, u, v), z, z + wall_h, stone, stone)
        battlements(bm, layer, (x, y, u, v), z + wall_h, stone)
    for k, (x, y) in enumerate(((r[0], r[1]), (r[2], r[1]), (r[2], r[3]), (r[0], r[3]))):
        round_tower(bm, layer, (x, y), z, z + wall_h + (2.5 if k < 2 else 5.0), q, stone,
                    SPIRE_BLUE, BANNERS[k % 4])  # fmt: skip
    cx, cy, s = (x0 + x1) / 2, (y0 + y1) / 2 + m * 0.08, m * 0.2
    keep = (cx - s, cy - s, cx + s, cy + s)
    add_box(bm, layer, keep, z, z + h * 0.72, stone, stone)
    battlements(bm, layer, keep, z + h * 0.72, stone)
    for k, w in enumerate(walls(keep)):
        window_grid(bm, layer, w, z + h * 0.36, 2, h * 0.16, k, look["lit"], 2.2, 0.4)
    round_tower(bm, layer, (keep[2], keep[3]), z, z + h * 0.88, s * 0.5, stone, SPIRE_BLUE,
                BANNERS[1])  # fmt: skip
    gate = Wall("gate", None, (cx - 1.8, r[1]), (cx + 1.8, r[1]))
    gate.quad(bm, layer, 0.1, 0.9, z, z + 2.6, 0.06, DOOR)
    arch(bm, layer, gate, 0.1, 0.9, z + 2.6, DOOR)


def sight_monastery(bm, layer, rect, z, h, look) -> None:
    """Monks' houses round a church, on buttresses; in the mountains of Asia, a pagoda over
    halls with curved roofs behind a red gate."""
    x0, y0, x1, y1 = rect
    w, d, lit = x1 - x0, y1 - y0, look["lit"]
    if look["style"] == "asian":
        tiles = TILES["black"]
        add_box(bm, layer, rect, z, z + 1.0, ROCK_PALE, STONE)
        for r, high in (
            ((x0 + 1.4, y0 + d * 0.42, x0 + w * 0.5, y1 - 1.4), h * 0.24),
            ((x0 + 1.4, y0 + d * 0.12, x0 + w * 0.36, y0 + d * 0.34), h * 0.16),
        ):
            add_box(bm, layer, r, z + 1.0, z + 1.0 + high, PLASTER, PLASTER)
            red_posts(bm, layer, r, z + 1.0, z + 1.0 + high, 2.4)
            curved_roof(bm, layer, r, z + 1.0 + high, high * 0.8, tiles, 1.0, 0.7)
        side = min(w, d) * 0.34
        tiered_pagoda(bm, layer, (x1 - side * 0.95, y1 - side * 0.95), z + 1.0, side, h * 1.05,
                      tiles, PLASTER, 5)  # fmt: skip
        torii(bm, layer, x0 + w * 0.62, y0 + 0.8, z + 1.0, True, min(4.0, w * 0.3), 4.2)
        for x in (x0 + w * 0.45, x0 + w * 0.8):
            stone_lantern(bm, layer, x, y0 + d * 0.22, z + 1.0, lit)
        pine(bm, layer, (x1 - 1.6, y0 + d * 0.3), z + 1.0, 4.0, 1.8)
        return
    stone, roof = FIELDSTONE[2], (0.52, 0.26, 0.16)
    church = (x0 + w * 0.3, y0 + d * 0.38, x1, y0 + d * 0.72)
    cells = (x0, y0 + d * 0.1, x0 + w * 0.3, y1)
    north = (x0 + w * 0.3, y1 - d * 0.18, x1, y1)
    for k, (r, high) in enumerate(((church, h * 0.42), (cells, h * 0.34), (north, h * 0.3))):
        add_box(bm, layer, r, z, z + high, stone, stone)
        for i, side in enumerate(walls(r)):
            window_grid(bm, layer, side, z, max(1, int(high / 3.0)), 3.0, k * 5 + i, lit, 2.4, 0.45)
        add_gable(bm, layer, r, z + high, min(r[2] - r[0], r[3] - r[1]) * 0.6, roof, stone, 0.5)
    s = min(w, d) * 0.12
    tower = (x1 - 2 * s, church[1] - 0.6, x1 + 0.0, church[1] - 0.6 + 2 * s)
    add_box(bm, layer, tower, z, z + h * 0.78, stone, stone)
    for side in walls(tower):
        side.quad(bm, layer, 0.3, 0.7, z + h * 0.6, z + h * 0.72, 0.06, ARCH_SHADOW)
    tip = ((tower[0] + tower[2]) / 2, (tower[1] + tower[3]) / 2)
    add_prism(bm, layer, tip, z + h * 0.78, z + h * 1.15, s * 1.55, 0.0, 4, SPIRE_BLUE,
              rotation=math.pi / 4)  # fmt: skip
    # The cloister's garden before the church.
    yard = (x0 + w * 0.34, y0 + d * 0.06, x1 - 0.4, y0 + d * 0.34)
    add_box(bm, layer, yard, z, z + 0.1, look["grass"], look["grass"])
    add_ring(bm, layer, yard, z, z + 1.0, 0.35, stone, FIELDSTONE[0])
    for t in (0.25, 0.5, 0.75):
        cypress(bm, layer, (yard[0] + (yard[2] - yard[0]) * t, (yard[1] + yard[3]) / 2), z, 4.5)


def sight_refuge(bm, layer, rect, z, h, look) -> None:
    """A mountain hut of stone and timber with its cow shed, and the cross of the summit."""
    x0, y0, x1, y1 = rect
    w, d = x1 - x0, y1 - y0
    k = min(1.0, 11.0 / max(w * 0.62, 1.0))
    hut = (x0 + w * 0.05, y0 + d * 0.3, x0 + w * (0.05 + 0.62 * k), y0 + d * (0.3 + 0.55 * k))
    add_box(bm, layer, hut, z, z + 2.6, FIELDSTONE[2], FIELDSTONE[2])
    add_box(bm, layer, hut, z + 2.6, z + 5.4, WOOD, WOOD)
    for i, side in enumerate(walls(hut)):
        window_grid(bm, layer, side, z, 2, 2.7, i, look["lit"], 2.2, 0.42)
        for t in (0.2, 0.5, 0.8):
            side.quad(bm, layer, t - 0.05, t + 0.05, z + 2.75, z + 3.1, 0.35, CABLE_RED)
    front = walls(hut)[0]
    add_box(bm, layer, front.slab(0.0, 1.0, 0.0, 1.2), z + 2.5, z + 2.7, DARK_WOOD, WOOD)
    front.quad(bm, layer, 0.0, 1.0, z + 3.2, z + 3.4, 1.2, DARK_WOOD)
    front.quad(bm, layer, 0.42, 0.58, z, z + 2.1, 0.06, DARK_WOOD)
    add_gable(bm, layer, hut, z + 5.4, min(hut[2] - hut[0], hut[3] - hut[1]) * 0.42,
              (0.40, 0.20, 0.12), WOOD, 1.2)  # fmt: skip
    add_box(bm, layer, (hut[0] + 1, hut[3] - 2.2, hut[0] + 1.9, hut[3] - 1.3), z + 5, z + 9.5,
            FIELDSTONE[1], FIELDSTONE[1])  # fmt: skip
    barn = (x1 - w * 0.3, y1 - d * 0.32, x1, y1)
    add_box(bm, layer, barn, z, z + 2.4, DARK_WOOD, DARK_WOOD)
    add_gable(bm, layer, barn, z + 2.4, 1.6, (0.46, 0.44, 0.40), DARK_WOOD, 0.6)
    # The cross on its cairn.
    x, y = x1 - w * 0.14, y0 + d * 0.16
    boulder(bm, layer, (x, y), z - 0.2, 1.7, 1.5, 77, (ROCK, ROCK_PALE, ROCK_DARK))
    add_beam(bm, layer, (x, y, z + 1.0), (x, y, z + 8.5), 0.42, DARK_WOOD)
    add_beam(bm, layer, (x - 1.9, y, z + 6.6), (x + 1.9, y, z + 6.6), 0.38, DARK_WOOD)
    for t in range(4):
        zz = z + 0.3 * t
        add_box(bm, layer, (hut[2] + 0.2, hut[1] + 0.5, hut[2] + 1.1, hut[1] + 3.5), zz, zz + 0.26,
                TANK if t % 2 else WOOD, WOOD)  # fmt: skip


def sight_colossus(bm, layer, rect, z, h, look) -> None:
    """A giant's face carved in the living rock, half overgrown."""
    x0, y0, x1, y1 = rect
    r = min(x1 - x0, y1 - y0) / 2
    h = min(h, r * 3.0)
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2 + r * 0.05
    seed, sides = int(r * 1000), 14
    # Rings of a head from its neck to its crown: height, half width, half depth, forward.
    rows = ((0.0, 0.94, 0.86, 0.0), (0.09, 0.80, 0.72, 0.0), (0.16, 0.62, 0.62, 0.08),
            (0.24, 0.66, 0.72, 0.10), (0.36, 0.78, 0.78, 0.05), (0.52, 0.82, 0.80, 0.02),
            (0.66, 0.82, 0.80, 0.0), (0.76, 0.84, 0.82, 0.0), (0.80, 0.92, 0.90, 0.0),
            (0.88, 0.86, 0.84, 0.0), (0.95, 0.58, 0.58, 0.0), (1.0, 0.24, 0.24, 0.0))  # fmt: skip
    rings = []
    for t, wide, deep, ahead in rows:
        ring = []
        for i in range(sides):
            a = 2 * math.pi * (i + 0.5) / sides
            c, s = math.cos(a), math.sin(a)
            # Flatter in front, where the face is.
            flat = 0.86 if s < -0.6 else 1.0
            ring.append((cx + r * wide * c, cy + r * (deep * s * flat - ahead), z + h * t))
        rings.append(ring)
    tones = (STONE, ROCK_PALE, ROCK)
    for k, (low, high) in enumerate(zip(rings, rings[1:], strict=False)):
        for i in range(sides):
            j = (i + 1) % sides
            n = mix32(seed, k * 31 + i)
            colour = MOSS if n % 9 == 0 or (k > 8 and n % 2) else tones[(n // 9) % 3]
            add_face(bm, layer, (low[i], low[j], high[j], high[i]), colour)
    add_face(bm, layer, rings[-1], MOSS)

    def y_front(t: float) -> float:
        for (t0, _, d0, a0), (t1, _, d1, a1) in zip(rows, rows[1:], strict=False):
            if t <= t1:
                u = (t - t0) / (t1 - t0)
                return cy - r * ((d0 + (d1 - d0) * u) * 0.84 + a0 + (a1 - a0) * u)
        return cy

    def bump(x, half, t0, t1, out, colour, back=0.35) -> None:
        y = min(y_front(t0), y_front(t1))
        add_box(bm, layer, (cx + r * (x - half), y - r * out, cx + r * (x + half), y + r * back),
                z + h * t0, z + h * t1, colour, colour)  # fmt: skip

    bump(0.0, 0.52, 0.63, 0.69, 0.10, ROCK_PALE)
    nose = y_front(0.5)
    tip = (cx, nose - r * 0.34, z + h * 0.44)
    low = [(cx - r * 0.17, nose + 0.1, z + h * 0.42), (cx + r * 0.17, nose + 0.1, z + h * 0.42)]
    top = (cx, nose - r * 0.06, z + h * 0.65)
    add_face(bm, layer, (low[0], tip, top), STONE)
    add_face(bm, layer, (tip, low[1], top), ROCK_PALE)
    add_face(bm, layer, (low[0], low[1], tip), ROCK_DARK)
    for side in (-1, 1):
        bump(side * 0.32, 0.15, 0.555, 0.61, 0.03, ARCH_SHADOW)
        bump(side * 0.32, 0.17, 0.535, 0.56, 0.08, ROCK_PALE)
        x = cx + side * r * 0.84
        add_box(bm, layer, (x - r * 0.1, cy - r * 0.18, x + r * 0.1, cy + r * 0.2), z + h * 0.40,
                z + h * 0.66, ROCK_PALE, ROCK_PALE)  # fmt: skip
    bump(0.0, 0.30, 0.335, 0.365, 0.07, ROCK_PALE)
    bump(0.0, 0.32, 0.318, 0.335, 0.02, ARCH_SHADOW)
    bump(0.0, 0.25, 0.285, 0.318, 0.08, ROCK_PALE)
    for k in range(9):
        a = 2 * math.pi * k / 9 + 0.3
        drop = h * (0.1 + mix32(seed, 500 + k) % 30 / 100)
        x, y = cx + r * 0.9 * math.cos(a), cy + r * 0.88 * math.sin(a)
        if math.sin(a) < -0.75:
            drop *= 0.4
        add_box(bm, layer, (x - 0.35, y - 0.3, x + 0.35, y + 0.3), z + h * 0.84 - drop,
                z + h * 0.88, IVY, MOSS)  # fmt: skip
    for k in range(6):
        n = mix32(seed, 700 + k)
        shrub(bm, layer, cx + r * 0.5 * math.cos(k), cy + r * 0.5 * math.sin(k), z + h * 0.93,
              1.0 + n % 60 / 100, (MOSS, IVY)[k % 2])  # fmt: skip


# ----------------------------------------------------------------- on the cliff's rim


def rim_skywalk(bm, layer, z: float, width: float, reach: float, look) -> None:
    """A horseshoe of glass out over the drop."""
    r1, n = width * 0.42, 14
    r0 = r1 - 2.6
    straight = reach - r1
    line = [(r1, 1.6), (r1, -straight)]
    line += [(r1 * math.cos(math.pi * k / n), -straight - r1 * math.sin(math.pi * k / n))
             for k in range(1, n)]  # fmt: skip
    line += [(-r1, -straight), (-r1, 1.6)]
    inner = [(x * r0 / r1, y if y > -straight else -straight + (y + straight) * r0 / r1)
             for x, y in line]  # fmt: skip
    for k in range(len(line) - 1):
        a, b, c, d = line[k], line[k + 1], inner[k + 1], inner[k]
        for h0, h1, colour in ((-0.1, 0.1, SKY_GLASS),):
            add_face(bm, layer, [(*p, z + h1) for p in (d, c, b, a)][::1], colour)
            add_face(bm, layer, [(*p, z + h0) for p in (a, b, c, d)], colour)
        for p, q in ((a, b), (d, c)):
            add_beam(bm, layer, (*p, z - 0.25), (*q, z - 0.25), 0.55, WHITE)
            add_beam(bm, layer, (*p, z + 1.25), (*q, z + 1.25), 0.12, WHITE)
            add_beam(bm, layer, (*p, z), (*p, z + 1.25), 0.1, WHITE)
        if k % 2 == 0:
            add_beam(bm, layer, (*a, z + 0.12), (*d, z + 0.12), 0.12, WHITE)
    for x in (-r1, r1):
        add_beam(bm, layer, (x, -straight - r1 * 0.3, z - 0.4), (x * 0.9, 0.4, z - 5.0), 0.5, WHITE)


def rim_neon_sign(bm, layer, z: float, width: float, reach: float, look) -> None:
    """A great sign on a scaffold: four glyphs of neon in a glowing frame."""
    half, low, high = width / 2 - 0.4, z + 2.4, z + 10.4
    dark = (0.14, 0.15, 0.19)
    for k in range(6):
        x = -half + 2 * half * k / 5
        add_beam(bm, layer, (x, 0.9, z - 0.5), (x, 0.9, high), 0.3, dark)
        add_beam(bm, layer, (x, 3.4, z), (x, 0.9, high - 2.0), 0.2, dark)
    add_box(bm, layer, (-half, 0.5, half, 0.8), low, high, dark, dark)
    for a, b in (((-half, low), (half, low)), ((-half, high), (half, high)),
                 ((-half, low), (-half, high)), ((half, low), (half, high))):  # fmt: skip
        add_beam(bm, layer, (a[0], 0.4, a[1]), (b[0], 0.4, b[1]), 0.26, NEON_CYAN, EMISSIVE)
    size = (2 * half - 1.6) / 4
    for g in range(4):
        x0 = -half + 0.8 + g * size
        colour = (NEON_PINK, NEON_AMBER)[mix32(look["seed"], g) % 2]
        spots = [(x0 + size * (0.16 + 0.34 * i), low + 0.9 + (high - low - 1.8) * j / 3)
                 for j in range(4) for i in range(3)]  # fmt: skip
        strokes = [(0, 2), (9, 11), (1, 10), (3, 5), (6, 8), (0, 9), (2, 11), (4, 6), (4, 8),
                   (7, 9), (1, 3), (7, 11)]  # fmt: skip
        for k, (i, j) in enumerate(strokes):
            if k in (g, g + 4) or mix32(look["seed"], g * 40 + k) % 2:
                a, b = spots[i], spots[j]
                add_beam(bm, layer, (a[0], 0.34, a[1]), (b[0], 0.34, b[1]), 0.32, colour, EMISSIVE)


def rim_cliff_temple(bm, layer, z: float, width: float, reach: float, look) -> None:
    """Pavilions hung before the cliff on beams, at two heights, joined by galleries."""
    tiles, out = TILES["teal"], reach - 0.6
    for x, w, drop, high, floors in ((-width * 0.33, 4.6, 2.6, 2.6, 1), (0.0, 6.0, 0.0, 2.8, 2),
                                     (width * 0.33, 4.6, 1.3, 2.6, 1)):  # fmt: skip
        base = z - drop
        deck = (x - w / 2 - 0.7, -out, x + w / 2 + 0.7, 0.8)
        add_box(bm, layer, deck, base - 0.35, base, DARK_WOOD, WOOD)
        railing(bm, layer, (deck[0], deck[1], deck[2], 0.2), base)
        for dx in (-w / 2, 0.0, w / 2):
            add_beam(bm, layer, (x + dx, -out + 0.4, base - 0.3), (x + dx, 0.3, base - 4.2), 0.3,
                     LACQUER)  # fmt: skip
        r = (x - w / 2, -out + 0.9, x + w / 2, 0.4)
        for f in range(floors):
            zz = base + f * (high + 0.9)
            s = 0.5 * f
            q = (r[0] + s, r[1] + s, r[2] - s, r[3])
            add_box(bm, layer, q, zz, zz + high, PLASTER, PLASTER)
            red_posts(bm, layer, q, zz, zz + high, 2.0)
            walls(q)[0].quad(bm, layer, 0.36, 0.64, zz, zz + high * 0.75, 0.05,
                             LIT_WINDOW if look["lit"] else DARK_WOOD,
                             EMISSIVE if look["lit"] else BASE)  # fmt: skip
            if f == floors - 1:
                curved_roof(bm, layer, q, zz + high, 1.9, tiles, 1.0, 0.7)
            else:
                skirt(bm, layer, q, zz + high + 0.5, 1.1, tiles, 0.4)
        for dx in (-w / 2, w / 2):
            hanging_lantern(bm, layer, x + dx, -out + 0.5, base + high - 0.1, look["lit"])
    for a, b in ((-width * 0.33 + 2.6, -3.4), (3.4, width * 0.33 - 2.6)):
        lo, hi = (z - 2.6, z) if a < 0 else (z, z - 1.3)
        add_beam(bm, layer, (a, -1.4, lo - 0.1), (b, -1.4, hi - 0.1), 0.9, WOOD)


# --------------------------------------------------------------- nature and small things


def waterfall(bm, layer, fall, cliffs: Cliffs, ground: Ground) -> None:
    """Water over the rim and down the rock into a pool."""
    x, y, z = (v * MM for v in fall["at"])
    px, py, r = (v * MM for v in fall["pool"])
    a = math.radians(fall["heading"])
    d = (math.cos(a), math.sin(a))
    n = (-d[1], d[0])
    low, top = ground.under(px, py) + CURB + 0.35, z + CURB + 0.1
    half, strands = fall["width"] * MM / 2, 6
    far = math.dist((x, y), (px, py)) - 0.4
    rows = max(6, round((top - low) / 1.5))
    lines = []
    for i in range(strands + 1):
        w = half * (2 * i / strands - 1)
        # From a spring on the top.
        line = [(x - d[0] * 2.4 + n[0] * w * 0.5, y - d[1] * 2.4 + n[1] * w * 0.5, top)]
        out = 0.35
        for k in range(rows + 1):
            zz = top + (low - top) * k / rows
            here = max(cliffs.out(x + n[0] * u, y + n[1] * u, zz, d) for u in (w - 0.7, w, w + 0.7))
            spread = 1.0 + 0.45 * k / rows
            out = min(max(out + 0.03, here + 0.3), far)
            jag = (mix32(seed_of(*fall["at"][:2]), k * 11 + i) % 100) / 400
            line.append((x + d[0] * (out + jag) + n[0] * w * spread,
                         y + d[1] * (out + jag) + n[1] * w * spread, zz))  # fmt: skip
        lines.append(line)
    for i, (left, right) in enumerate(zip(lines, lines[1:], strict=False)):
        for k in range(len(left) - 1):
            colour = FALL_WATER[mix32(i, k // 3) % 3]
            face = (left[k], left[k + 1], right[k + 1], right[k])
            add_face(bm, layer, face, colour)
    seed = seed_of(*fall["at"][:2])
    add_prism(bm, layer, (px, py), low - 1.2, low, r, r, 16, WATER, GLOSS)
    for k in range(13):
        t = 2 * math.pi * k / 13
        m = mix32(seed, k)
        boulder(bm, layer, (px + r * 1.02 * math.cos(t), py + r * 1.02 * math.sin(t)), low - 0.8,
                0.75 + m % 40 / 100, 1.2 + m % 50 / 100, m % 9973,
                (ROCK, ROCK_PALE, ROCK_MOSS))  # fmt: skip
    foot = lines[strands // 2][-1]
    for k in range(6):
        w = half * 1.5 * (k / 2.5 - 1)
        add_blob(bm, layer, (foot[0] + n[0] * w + d[0] * 0.4, foot[1] + n[1] * w + d[1] * 0.4),
                 low - 0.1, low + 0.7 + mix32(seed, 50 + k) % 60 / 100, 0.75, 6, FOAM)  # fmt: skip


def cave_mouth(bm, layer, mouth, ground: Ground, style: str, lit: bool) -> None:
    """A dark hole between boulders, glowing at night, or a mine's timbered entrance with a
    cart on its rails."""
    x, y = (v * MM for v in mouth["at"])
    a = math.radians(mouth["heading"])
    front = (x + 3.4 * math.cos(a), y + 3.4 * math.sin(a))
    z = ground.under(*front) + CURB + 0.05
    seed, mine = seed_of(*mouth["at"]), mouth["kind"] == "mine"

    def draw() -> None:
        # Its x runs along the wall and its -y out of it.
        half, high = (1.7, 3.3) if mine else (2.3, 4.6)
        glow = lit or mine
        inside_colour = (0.95, 0.45, 0.14) if glow else (0.05, 0.05, 0.06)
        n = 8
        ring = [(half, 0.0)] + [(half * math.cos(math.pi * k / n),
                                 high * 0.45 + high * 0.55 * math.sin(math.pi * k / n))
                                for k in range(n + 1)] + [(-half, 0.0)]  # fmt: skip
        back, face = -1.0, -2.7
        add_face(bm, layer, [(u, back - 0.05, z + h) for u, h in ring[::-1]],
                 tuple(c * 0.35 for c in inside_colour) if glow else inside_colour,
                 EMISSIVE if glow else BASE)  # fmt: skip
        for (u, h), (v, k) in zip(ring, ring[1:], strict=False):
            add_face(bm, layer, ((u, face, z + h), (v, face, z + k), (v, back, z + k),
                                 (u, back, z + h)), ROCK_DARK)  # fmt: skip
        # Rock heaped round it.
        for k in range(15):
            t = math.pi * k / 14
            m = mix32(seed, k)
            r = 1.15 + m % 60 / 100
            u, h = (half + 0.8) * math.cos(t), (high + 0.5) * math.sin(t)
            boulder(bm, layer, (u, -1.55), z + max(h - r * 0.8, -0.4), r, r * 1.7, m % 9973,
                    (ROCK, ROCK_DARK, ROCK_MOSS if k % 3 == 0 else ROCK))  # fmt: skip
        if mine:
            for dy in (-2.9, -4.1):
                for u in (-half, half):
                    add_beam(bm, layer, (u, dy, z), (u, dy, z + 3.4), 0.38, DARK_WOOD)
                add_beam(bm, layer, (-half - 0.5, dy, z + 3.5), (half + 0.5, dy, z + 3.5), 0.42,
                         DARK_WOOD)  # fmt: skip
            for u in (-0.55, 0.55):
                add_beam(bm, layer, (u, -1.0, z + 0.12), (u, -6.2, z + 0.12), 0.12, STEEL)
            for k in range(7):
                yy = -1.5 - k * 0.75
                add_box(bm, layer, (-0.85, yy - 0.12, 0.85, yy + 0.12), z, z + 0.07, WOOD, WOOD)
            add_box(bm, layer, (-0.65, -5.6, 0.65, -4.3), z + 0.4, z + 1.3, STEEL, DARK_WOOD)
            for k in range(4):
                boulder(bm, layer, (-0.3 + 0.6 * (k % 2), -5.3 + 0.6 * (k // 2)), z + 1.1, 0.35,
                        0.55, k, ((0.85, 0.62, 0.15), ROCK, ROCK_DARK))  # fmt: skip
            add_box(bm, layer, (half + 0.1, -4.3, half + 0.4, -4.0), z + 2.3, z + 2.8, LIT_WINDOW,
                    LIT_WINDOW, EMISSIVE)  # fmt: skip
        else:
            for k in range(5):
                u = -1.4 + 0.7 * k
                drop = 0.5 + mix32(seed, 60 + k) % 80 / 100
                roof = z + high * 0.45 + high * 0.5 * math.sqrt(max(0.0, 1 - (u / half) ** 2))
                add_prism(bm, layer, (u, -2.4), roof - drop, roof, 0.03, 0.22, 5, ROCK_PALE)

    framed(bm, Frame({"origin": [round(x * 1000), round(y * 1000)],
                      "heading": (mouth["heading"] + 90) % 360}), draw)  # fmt: skip


def rock_arch(bm, layer, arch_mm, ground: Ground, snow) -> None:
    """A natural arch: a bow of rough rock, thick at its feet."""
    x, y, heading, half, high = arch_mm
    x, y, half, high = x * MM, y * MM, half * MM, high * MM
    a = math.radians(heading)
    c, s = math.cos(a), math.sin(a)
    seed, n, sides = seed_of(*arch_mm[:2]), 14, 7
    feet = [ground.under(x + side * half * c, y + side * half * s) for side in (1, -1)]
    rings = []
    for k in range(n + 1):
        t = math.pi * k / n
        u, h = half * math.cos(t), high * math.sin(t) ** 0.8
        z = feet[0] + (feet[1] - feet[0]) * k / n + CURB
        wide = 1.75 - 0.65 * math.sin(t) + (mix32(seed, k) % 100) / 220
        tx, tz = -half * math.sin(t), high * math.cos(t)
        size = math.hypot(tx, tz) or 1.0
        nx, nz = tz / size, -tx / size  # across the bow, in its plane
        ring = []
        for i in range(sides):
            b = 2 * math.pi * i / sides
            q = wide * (0.82 + (mix32(seed, k * 19 + i + 100) % 100) / 280)
            along, side = u + nx * q * math.cos(b), q * 0.85 * math.sin(b)
            up = max(h + nz * q * math.cos(b), -0.8) if 0 < k < n else -0.8
            ring.append((x + along * c - side * s, y + along * s + side * c, z + up))
        rings.append(ring)
    strata = (ROCK, ROCK_PALE, ROCK, ROCK_DARK)
    for k, (low, top) in enumerate(zip(rings, rings[1:], strict=False)):
        for i in range(sides):
            j = (i + 1) % sides
            for m, tri in enumerate(((low[i], low[j], top[j]), (low[i], top[j], top[i]))):
                p, q, r = (Vector(v) for v in tri)
                up = (q - p).cross(r - p)
                middle = (p + q + r) / 3
                centre = sum((Vector(v) for v in low + top), Vector()) / (2 * sides)
                if up.dot(middle - centre) < 0:
                    tri, up = tri[::-1], -up
                if up.length < 1e-6:
                    continue
                flat = up.normalized().z > 0.55
                colour = strata[int(middle.z / 1.7 + mix32(seed, k + i + m) % 2) % 4]
                if flat:
                    colour = SNOW if snow is not None else ROCK_MOSS
                add_face(bm, layer, tri, colour)


def cliff_ladder(bm, layer, ferrata, cliffs: Cliffs, ground: Ground) -> None:
    """A climbing route: a steel rope and rungs up the rock, with a small flag on top."""
    x, y, z = (v * MM for v in ferrata["at"])
    a = math.radians(ferrata["heading"])
    d, top = (math.cos(a), math.sin(a)), z + CURB
    n, spots = (-d[1], d[0]), []
    low = ground.at(x, y) + 1.0
    rows = max(4, round((top - low) / 0.75))
    for k in range(rows + 1):
        zz = low + (top - low) * k / rows
        w = 1.1 * math.sin(k * 0.33)
        out = max(cliffs.out(x + n[0] * (w + e), y + n[1] * (w + e), zz, d) for e in (-0.5, 0, 0.5))
        spots.append((x + n[0] * w + d[0] * (out + 0.18), y + n[1] * w + d[1] * (out + 0.18), zz))
    for k, p in enumerate(spots):
        e = 0.5
        add_beam(
            bm,
            layer,
            (p[0] - n[0] * e, p[1] - n[1] * e, p[2]),
            (p[0] + n[0] * e, p[1] + n[1] * e, p[2]),
            0.13,
            CABLE_RED if k % 4 == 0 else WHITE,
        )
    for p, q in zip(spots, spots[1:], strict=False):
        add_beam(bm, layer, (p[0] + n[0] * 0.75, p[1] + n[1] * 0.75, p[2]),
                 (q[0] + n[0] * 0.75, q[1] + n[1] * 0.75, q[2]), 0.1, STEEL)  # fmt: skip
    fx, fy = x - d[0] * 0.8, y - d[1] * 0.8
    add_beam(bm, layer, (fx, fy, top), (fx, fy, top + 3.0), 0.1, STEEL)
    flag = ((fx, fy, top + 3.0), (fx + n[0] * 1.5, fy + n[1] * 1.5, top + 2.6), (fx, fy, top + 2.1))
    add_face(bm, layer, flag, CABLE_RED)
    add_face(bm, layer, flag[::-1], CABLE_RED)


def cliff_stair(bm, layer, flight, style: str, lit: bool) -> None:
    """Steps along the foot of a cliff, up to the next ledge."""
    a, b = ([v * MM for v in p] for p in flight)
    way = Way((a[0], a[1], a[2] + CURB), (b[0], b[1], b[2] + CURB))
    old = style not in MODERN_STYLES
    rail = {"asian": LACQUER, "countryside": DARK_WOOD, "medieval": DARK_WOOD, "rome": MARBLE,
            "ruins": STONE, "cyberpunk": NEON_CYAN}.get(style, WHITE)  # fmt: skip
    tread = {"rome": MARBLE, "countryside": WOOD, "cyberpunk": (0.30, 0.31, 0.36)}.get(
        style, ROCK_PALE if old else CONCRETE_PALE)  # fmt: skip
    n = max(4, round((b[2] - a[2]) / 0.42))
    flat = Way((a[0], a[1], a[2] + CURB), (b[0], b[1], a[2] + CURB))
    rise = (b[2] - a[2]) / n
    solid = style in ("rome", "medieval", "ruins", "asian")
    for k in range(n):
        s0, s1 = way.length * k / n, way.length * (k + 1) / n + 0.05
        if style == "ruins" and k % 9 == 7:
            continue
        low = -0.4 if solid else rise * k - 0.15
        flat.slab(bm, layer, s0, s1, -0.65, 0.65, low, rise * (k + 1),
                  FIELDSTONE[1] if solid else tread, tread)  # fmt: skip
    glow = style == "cyberpunk"
    for w in (-0.65, 0.65):
        way.beam(
            bm, layer, (0, w, 1.1), (way.length, w, 1.1), 0.11, rail, EMISSIVE if glow else BASE
        )
        for s in way.steps(2.0):
            way.beam(bm, layer, (s, w, 0.0), (s, w, 1.1), 0.09, STEEL if glow else rail)
        if not solid:
            way.beam(
                bm, layer, (0, w, -0.2), (way.length, w, -0.2), 0.26, rail if not glow else STEEL
            )
    if style == "asian":
        # A tunnel of red gates over the steps.
        for s in way.steps(2.3):
            for w in (-0.95, 0.95):
                way.beam(bm, layer, (s, w, -0.6), (s, w, 3.0), 0.26, LACQUER)
            way.beam(bm, layer, (s, -1.3, 2.5), (s, 1.3, 2.5), 0.2, LACQUER)
            way.beam(bm, layer, (s, -1.55, 3.15), (s, 1.55, 3.15), 0.32, (0.14, 0.12, 0.12))
    elif lit and old:
        for s in way.steps(5.0):
            x, y, z = way.at(s, -0.65, 1.1)
            add_prism(bm, layer, (x, y), z, z + 0.45, 0.16, 0.1, 6, FIRE, EMISSIVE)


def lookouts(bm, layer, m, style: str, lit: bool) -> None:
    """A railing along the top's edge, with telescopes, or fires in the old towns."""
    z = (m["base"] + m["height"]) * MM + CURB
    colour = {
        "asian": LACQUER,
        "countryside": DARK_WOOD,
        "medieval": FIELDSTONE[2],
        "rome": MARBLE,
        "ruins": STONE,
        "cyberpunk": NEON_PINK,
        "contemporary": WHITE,
    }.get(style, FUT_WHITE)
    a = math.radians(m["heading"])
    out = (math.sin(a), -math.cos(a))
    for p, q in m["features"]["railings"]:
        way = Way((p[0] * MM, p[1] * MM, z), (q[0] * MM, q[1] * MM, z))
        if style in ("rome", "medieval", "ruins"):
            for k, (s, t) in enumerate(zip(way.steps(1.5), way.steps(1.5)[1:], strict=False)):
                if style == "ruins" and mix32(k, 17) % 3 == 0:
                    continue
                way.slab(bm, layer, s, t, -0.2, 0.2, 0.0, 0.9 if k % 2 or style == "rome" else 1.5,
                         colour, colour)  # fmt: skip
            continue
        handrail(bm, layer, way, 0.0, STEEL if style == "cyberpunk" else colour, 1.15, 1.8)
        if style == "cyberpunk":
            way.beam(bm, layer, (0, 0, 1.2), (way.length, 0, 1.2), 0.13, colour, EMISSIVE)
    for x, y in m["features"]["telescopes"]:
        x, y = x * MM, y * MM
        if style in MODERN_STYLES:
            add_prism(bm, layer, (x, y), z, z + 1.2, 0.14, 0.12, 6, STEEL)
            add_beam(bm, layer, (x - out[0] * 0.5, y - out[1] * 0.5, z + 1.3),
                     (x + out[0] * 0.7, y + out[1] * 0.7, z + 1.5), 0.42, CABLE_RED)  # fmt: skip
        elif style == "asian":
            stone_lantern(bm, layer, x, y, z, lit)
        elif lit or style in ("rome", "medieval"):
            fire(bm, layer, (x, y), z, 1.3)


def camp(bm, layer, m, style: str) -> None:
    """Tents round a fire on the top."""
    tents = m["features"]["tents"]
    z = (m["base"] + m["height"]) * MM + GRASS
    for k, (x, y, heading) in enumerate(tents):
        old = style in ("medieval", "rome", "asian")
        paint = (CANVAS if old else TENTS)[k % (3 if old else 4)]

        def draw(paint=paint, old=old) -> None:
            if old:
                add_prism(bm, layer, (0, 0), z, z + 1.7, 1.7, 1.7, 10, CANVAS[0])
                add_prism(bm, layer, (0, 0), z + 1.7, z + 3.6, 2.0, 0.0, 10, paint)
                add_box(bm, layer, (-0.45, -1.78, 0.45, -1.55), z, z + 1.5, DARK_WOOD, DARK_WOOD)
                return
            # A ridge tent with an open end.
            r, h, d = 1.35, 1.75, 1.7
            add_face(bm, layer, ((r, -d, z), (r, d, z), (0, d, z + h), (0, -d, z + h)), paint)
            add_face(bm, layer, ((-r, d, z), (-r, -d, z), (0, -d, z + h), (0, d, z + h)), paint)
            for y0, turn in ((-d, 1), (d, -1)):
                add_face(bm, layer, ((-r, y0, z), (r, y0, z), (0, y0, z + h))[::turn], CANVAS[0])
            add_face(bm, layer, ((-0.5, -d - 0.03, z), (0.5, -d - 0.03, z),
                                 (0, -d - 0.03, z + 1.2)),
                     (0.12, 0.10, 0.10))  # fmt: skip

        framed(bm, Frame({"origin": [x, y], "heading": heading}), draw)
    if len(tents) > 1:
        # Between the first two.
        x, y = ((tents[0][i] + tents[1][i]) / 2 * MM for i in (0, 1))
        for k in range(7):
            t = 2 * math.pi * k / 7
            add_prism(bm, layer, (x + 0.6 * math.cos(t), y + 0.6 * math.sin(t)), z, z + 0.25, 0.2,
                      0.15, 5, ROCK_DARK)  # fmt: skip
        add_prism(bm, layer, (x, y), z, z + 0.95, 0.36, 0.0, 6, FIRE, EMISSIVE)


SIGHTS = {"observatory": sight_observatory, "grand_hotel": sight_grand_hotel, "relay": sight_relay,
          "halo": sight_halo, "terraces": sight_terraces, "temple": sight_temple,
          "castle": sight_castle, "monastery": sight_monastery, "refuge": sight_refuge,
          "colossus": sight_colossus}  # fmt: skip
RIMS = {"skywalk": rim_skywalk, "neon_sign": rim_neon_sign, "cliff_temple": rim_cliff_temple}


def build_sights(plan, materials, collection, cliffs: Cliffs, ground: Ground) -> None:
    """Everything that stands on the mountain or hangs from it."""
    m, f = plan["massif"], plan["massif"]["features"]
    style, lit = plan["traits"]["style"], plan["lighting"]["lamps_on"]
    palette, grass = plan["traits"]["palette"], GRASS_BY_SEASON[plan["traits"]["season"]]
    snow = None if f["snow"] is None else f["snow"] * MM + CURB
    look = {"style": style, "lit": lit, "roof": oklch(palette["roof"]), "grass": grass,
            "accent": oklch(palette["accents"][0]), "seed": seed_of(*m["origin"])}  # fmt: skip
    lots = {lot["use"]: lot for b in plan["blocks"] for lot in b["lots"]
            if lot["use"] in ("sight", "stack", "station")}  # fmt: skip
    bm, layer = new_bmesh()
    if "sight" in lots:
        lot = lots["sight"]
        what = lot["sight"]
        framed(bm, Frame(what["frame"]), SIGHTS[what["kind"]], bm, layer, rect_m(what["rect"]),
               lot["base"] * MM + GRASS, what["height"] * MM, look)  # fmt: skip
    if f["rim"]:
        x, y, z = f["rim"]["at"]
        framed(bm, Frame({"origin": [x, y], "heading": f["rim"]["heading"]}),
               RIMS[f["rim"]["kind"]], bm, layer, z * MM + CURB, f["rim"]["width"] * MM,
               f["rim"]["reach"] * MM, look)  # fmt: skip
    if f["bridge"]:
        pinnacle(bm, layer, lots["stack"], style, grass, snow, lit)
        mountain_bridge(bm, layer, f["bridge"], style, lit)
    ascent = f["ascent"]
    if ascent and ascent["kind"] == "cableway":
        cableway(bm, layer, ascent, lots["station"], style, lit)
    elif ascent and ascent["kind"] == "funicular":
        funicular(bm, layer, ascent, lots["station"], style, lit)
    elif ascent and ascent["kind"] == "lift":
        glass_lift(bm, layer, ascent, style, lit)
    elif ascent:
        hoist(bm, layer, ascent, m["heading"], style)
    if f["fall"]:
        waterfall(bm, layer, f["fall"], cliffs, ground)
    for mouth in f["mouths"]:
        cave_mouth(bm, layer, mouth, ground, style, lit)
    if f["arch"]:
        rock_arch(bm, layer, f["arch"], ground, snow)
    if f["ferrata"]:
        cliff_ladder(bm, layer, f["ferrata"], cliffs, ground)
    for flight in f["stairs"]:
        cliff_stair(bm, layer, flight, style, lit)
    lookouts(bm, layer, m, style, lit)
    camp(bm, layer, m, style)
    new_object("mountain_sights", bm, materials, collection)


def hillside_stairs(bm, layer, lot, a, b, width: float = 2.4) -> None:
    """A flight up to every terrace, on the one below, and paving between the flights."""
    run = math.dist(a, b)
    d = ((b[0] - a[0]) / run, (b[1] - a[1]) / run)
    bases = [base * MM + CURB for base, _ in lot["terraces"]]
    # Where each wall crosses the stairs.
    cuts = [0.0]
    for _, polygon in lot["terraces"][:-1]:
        along = [(x * MM - a[0]) * d[0] + (y * MM - a[1]) * d[1] for x, y in polygon]
        cuts.append(min(run, max(along)))
    cuts.append(run)

    def piece(s0: float, s1: float, z0: float, z1: float, side, top) -> None:
        corners = [(a[0] + d[0] * s - d[1] * w, a[1] + d[1] * s + d[0] * w)
                   for s, w in ((s0, -width / 2), (s1, -width / 2), (s1, width / 2),
                                (s0, width / 2))]  # fmt: skip
        add_slab(bm, layer, corners, z0, z1, side, top)

    for k, low in enumerate(bases):
        start, end = cuts[k], cuts[k + 1]
        deep = end - start
        rise = bases[k + 1] - low if k + 1 < len(bases) else 0.0
        flight = min(rise * 0.9, deep * 0.8)
        piece(start, end - flight, low - 0.1, low + 0.04, STONE, STONE)
        steps = math.ceil(rise / 0.35)
        for i in range(steps):
            piece(end - flight + flight * i / steps, end - flight + flight * (i + 1) / steps,
                  low - 0.1, low + rise * (i + 1) / steps, ROCK_PALE,
                  STONE if i % 2 else ROCK_PALE)  # fmt: skip


def build_outcrops(plan, materials, collection) -> None:
    """Bare rocks breaking through the meadows and the parks of a rocky city."""
    if not plan["outcrops"]:
        return
    relief = Relief(plan)
    bm, layer = new_bmesh()
    for x_mm, y_mm, r_mm, h_mm in plan["outcrops"]:
        boulder(bm, layer, (x_mm * MM, y_mm * MM), relief.at(x_mm, y_mm) - 1.2, r_mm * MM,
                h_mm * MM + 1.2, x_mm * 7 + y_mm, (ROCK, ROCK_DARK, ROCK_MOSS))  # fmt: skip
    new_object("outcrops", bm, materials, collection)


def boulder(bm, layer, centre, z0: float, r: float, h: float, seed: int, colours) -> None:
    """A faceted rock: jittered rings of seven corners narrowing to an off-centre top."""
    sides, rings = 7, []
    shares = ((0.0, 1.0), (0.45, 0.92), (0.8, 0.62), (1.0, 0.28))
    for k, (up, wide) in enumerate(shares):
        ring = []
        for i in range(sides):
            n = mix32(seed, k * 31 + i)
            a = 2 * math.pi * (i + (n % 100) / 260) / sides
            q = r * wide * (0.78 + (n // 100 % 100) / 230)
            z = z0 + h * up - (h * 0.12 * (n // 10_000 % 100) / 100 if k else 0.0)
            ring.append((centre[0] + q * math.cos(a), centre[1] + q * math.sin(a), z))
        rings.append(ring)
    for k in range(len(rings) - 1):
        for i in range(sides):
            j = (i + 1) % sides
            a, b, c, d = rings[k][i], rings[k][j], rings[k + 1][j], rings[k + 1][i]
            colour = colours[(mix32(seed, 200 + k * 9 + i) % 5) // 2]
            add_face(bm, layer, (a, b, c), colour)
            add_face(bm, layer, (a, c, d), colour)
    add_face(bm, layer, rings[-1], colours[-1])


class Shore:
    """A sea cliff's own frame: `a` metres along the shore, `out` metres out to sea."""

    def __init__(self, plan) -> None:
        x0, y0, x1, y1 = rect_m(plan["site"]["rect"])
        self.side = plan["water"]["side"]
        strip = [rect_m(r) for r in plan["site"]["promenade"]]
        self.along_x = self.side in ("north", "south")
        self.low, self.high = (x0, x1) if self.along_x else (y0, y1)
        k = {"north": 3, "south": 1, "east": 2, "west": 0}[self.side]
        self.sign = 1 if self.side in ("north", "east") else -1
        self.edge = (max if self.sign > 0 else min)(r[k] for r in strip)

    def point(self, a: float, out: float, z: float) -> tuple[float, float, float]:
        v = self.edge + self.sign * out
        return (a, v, z) if self.along_x else (v, a, z)

    def face(self, bm, layer, corners, colour, material: int = BASE) -> None:
        """Corners seen from the sea counter-clockwise when `a` grows to the right."""
        flip = self.side in ("north", "west")
        points = [self.point(*c) for c in corners]
        add_face(bm, layer, points[::-1] if flip else points, colour, material)

    def box(self, bm, layer, a0, a1, o0, o1, z0, z1, side, top) -> None:
        p, q = self.point(a0, o0, 0)[:2], self.point(a1, o1, 0)[:2]
        rect = (min(p[0], q[0]), min(p[1], q[1]), max(p[0], q[0]), max(p[1], q[1]))
        add_box(bm, layer, rect, z0, z1, side, top)

    def span(self, rect) -> tuple[float, float]:
        r = rect_m(rect[:4])
        return (r[0], r[2]) if self.along_x else (r[1], r[3])


def cliff_jetty(plan, rect) -> list[int]:
    """The part of a jetty out at sea: under a cliff it starts at the cliff's foot."""
    shore = Shore(plan)
    out = list(rect)
    k = {"north": 1, "south": 3, "east": 0, "west": 2}[shore.side]
    out[k] = round(shore.edge / MM)
    return out


def build_cliff(plan, materials, collection) -> None:
    """The rock face from the promenade down to the sea, its parapet, a stair to the jetty,
    the hamlet on its ledges and the sea stacks (docs/plan-format.md, "Sea cliffs")."""
    if not plan["traits"]["cliffs"]:
        return
    shore = Shore(plan)
    life = plan["water_life"]
    top = plan["site"]["elevation"]["cliff"] * MM + CURB
    seed = int(plan["terrain_seed"][:8], 16) % 1_000_003
    bm, layer = new_bmesh()
    count = max(2, round((shore.high - shore.low) / CLIFF_STEP))
    foot = GROUND_BOTTOM

    def corner(i: int, row: int):
        """A corner of the face: it juts out further towards the water, in buttresses."""
        n = mix32(seed, i * 17 + row)
        share = CLIFF_ROWS[row]
        buttress = 0.5 + 0.5 * math.sin(i * 0.9 + seed % 7) * math.sin(i * 0.37)
        out = 0.12 + (1 - share) * (0.9 + 1.9 * buttress) + (n % 100) / 110 * (row < 5)
        a = shore.low + (shore.high - shore.low) * i / count
        if 0 < i < count and row < 5:
            a += ((n // 100) % 100 / 100 - 0.5) * CLIFF_STEP * 0.45
        return (a, out, foot + (top - foot) * share)

    for i in range(count):
        for row in range(len(CLIFF_ROWS) - 1):
            a, b = corner(i, row), corner(i + 1, row)
            c, d = corner(i + 1, row + 1), corner(i, row + 1)
            for k, tri in enumerate(((a, b, c), (a, c, d))):
                n = mix32(seed, i * 5 + row * 7919 + k)
                green = row >= 3 and n % 6 == 0
                shore.face(bm, layer, tri, ROCK_MOSS if green else
                           CLIFF_ROCK[(row + n % 3) % len(CLIFF_ROCK)])  # fmt: skip
        a, b = corner(i, 5), corner(i + 1, 5)
        shore.face(bm, layer, (a, b, (b[0], 0.0, top), (a[0], 0.0, top)), CLIFF_ROCK[2])
        # Foam where the waves break on the rocks.
        wash = WATER_LEVEL + 0.012
        a, b = corner(i, 1), corner(i + 1, 1)
        shore.face(bm, layer, ((a[0], 0.2, wash), (a[0], a[1] + 1.3, wash),
                               (b[0], b[1] + 1.3, wash), (b[0], 0.2, wash))[::-1],
                   FOAM, GLOSS)  # fmt: skip
    for i, flip in ((0, False), (count, True)):
        # Where the slab is cut, the rock's own profile closes the face.
        profile = [corner(i, row) for row in range(len(CLIFF_ROWS))]
        profile += [(profile[0][0], 0.0, top), (profile[0][0], 0.0, foot)]
        shore.face(bm, layer, profile[::-1] if flip else profile, CLIFF_ROCK[1])
    gaps = [shore.span(r) for r in life["jetties"]]
    for a, b in _runs(shore.low, shore.high, gaps):
        shore.box(bm, layer, a, b, -0.45, 0.0, top, top + 0.85, TERRACE_WALL, STONE)
    for rect in life["jetties"]:
        a0, a1 = shore.span(rect)
        steps = max(4, round((top - CURB) / 0.42))
        reach = min(12.0, (top - CURB) * 1.15)
        for k in range(steps):
            shore.box(bm, layer, a0 + 0.4, a1 - 0.4, reach * k / steps, reach * (k + 1) / steps,
                      foot, top - (top - CURB) * (k + 1) / steps, TERRACE_WALL, STONE)  # fmt: skip
    hamlet = life["hamlet"] or {"ledges": [], "houses": []}
    for k, ledge in enumerate(hamlet["ledges"]):
        x0, y0, x1, y1 = rect_m(ledge[:4])
        level = ledge[4] * MM
        add_box(bm, layer, (x0, y0, x1, y1), foot, level, CLIFF_ROCK[k % 2], TERRACE_WALL)
        # Rough rock against the ledge's walls.
        for i in range(10):
            n = mix32(seed + k, i)
            t = (n % 100) / 100
            spots = ((x0 + (x1 - x0) * t, y0), (x0 + (x1 - x0) * t, y1),
                     (x0, y0 + (y1 - y0) * t), (x1, y0 + (y1 - y0) * t))  # fmt: skip
            r = 0.7 + (n // 100 % 100) / 130
            boulder(bm, layer, spots[i % 4], foot, r, (level - foot) * (0.45 + t * 0.4), n,
                    CLIFF_ROCK[:3])  # fmt: skip
    new_object("cliff", bm, materials, collection)
    bm, layer = new_bmesh()
    for k, house in enumerate(hamlet["houses"]):
        cliff_house(bm, layer, house, plan, shore, seed + k)
    new_object("hamlet", bm, materials, collection)
    bm, layer = new_bmesh()
    for x, y, r, h in life["stacks"]:
        c = (x * MM, y * MM)
        boulder(bm, layer, c, foot, r * MM, h * MM - foot, x * 7 + y, CLIFF_ROCK[:2] + (ROCK_MOSS,))
        add_prism(bm, layer, c, WATER_LEVEL, WATER_LEVEL + 0.012, r * MM + 0.9, r * MM + 0.9, 10,
                  FOAM, GLOSS)  # fmt: skip
    new_object("sea_stacks", bm, materials, collection)


def cliff_house(bm, layer, house, plan, shore: Shore, seed: int) -> None:
    """A tall narrow fisherman's house: painted walls, shuttered windows and a tiled roof."""
    rect = rect_m(house[:4])
    base, floors = house[4] * MM, house[5]
    palette = plan["traits"]["palette"]
    wall = oklch(palette["walls"][house[6]])
    shutter = SHUTTERS[mix32(seed, 1) % len(SHUTTERS)]
    lit = plan["lighting"]["lamps_on"]
    top = base + floors * 2.9 + 0.3
    add_box(bm, layer, rect, base, top, wall, wall)
    if mix32(seed, 2) % 3:
        add_hip(bm, layer, rect, top, oklch(palette["roof"]))
    else:
        add_ring(bm, layer, rect, top, top + 0.7, 0.25, wall, wall)
    # Windows on the three free sides; the fourth stands against the ledge above.
    behind = {"north": (0, -1), "south": (0, 1), "east": (-1, 0), "west": (1, 0)}[shore.side]
    for side in walls(rect):
        if (round(side.nx), round(side.ny)) == behind:
            continue
        n = 2 if side.length > 3.4 else 1
        for floor in range(floors):
            for i in range(n):
                t, half = (i + 0.5) / n, 0.42 / side.length
                z = base + floor * 2.9 + 0.95
                if floor == 0 and i == 0:
                    side.quad(bm, layer, t - half, t + half, base, base + 2.1, 0.04, shutter)
                    continue
                glow = lit and mix32(seed, floor * 7 + i + round(side.nx * 3 + side.ny)) % 3 > 0
                glass, material = (LIT_WINDOW, EMISSIVE) if glow else (CURTAIN_GLASS, BASE)
                side.quad(bm, layer, t - half, t + half, z, z + 1.25, 0.04, glass, material)
                for s in (-1, 1):
                    m = t + s * half * 1.45
                    side.quad(bm, layer, m - half * 0.4, m + half * 0.4, z, z + 1.25, 0.06,
                              shutter)  # fmt: skip


# --------------------------------------------------------------------------------- scene


def node_tree(owner):
    if owner.node_tree is None:
        owner.use_nodes = True
    return owner.node_tree


def vertex_colour_material(name: str, emission: float = 0.0, roughness: float = 0.8):
    """Principled BSDF fed by the vertex colours; `emission` > 0 also makes them glow."""
    material = bpy.data.materials.new(name)
    tree = node_tree(material)
    principled = tree.nodes["Principled BSDF"]
    principled.inputs["Roughness"].default_value = roughness
    attribute = tree.nodes.new("ShaderNodeVertexColor")
    attribute.layer_name = COLOUR_LAYER
    tree.links.new(attribute.outputs["Color"], principled.inputs["Base Color"])
    if emission:
        tree.links.new(attribute.outputs["Color"], principled.inputs["Emission Color"])
        principled.inputs["Emission Strength"].default_value = emission
    return material


def clear_scene() -> None:
    for collection in (bpy.data.objects, bpy.data.meshes, bpy.data.materials, bpy.data.lights,
                       bpy.data.cameras, bpy.data.curves):  # fmt: skip
        for item in list(collection):
            collection.remove(item)


def frame_points(plan) -> list[Vector]:
    """Points the frame must hold: the slab's top rim over the hills and its bottom
    corners, and the top corners of every building volume and landmark."""
    relief, ground = Relief(plan), Ground(plan)
    x0, y0, x1, y1 = plan["site"]["rect"]
    bottom = GROUND_BOTTOM - slab_depth(plan)
    points = [Vector((x * MM, y * MM, bottom)) for x in (x0, x1) for y in (y0, y1)]
    step = relief.step
    rim = [(x, y) for x in range(x0, x1 + 1, step) for y in (y0, y1)]
    rim += [(x, y) for y in range(y0, y1 + 1, step) for x in (x0, x1)]
    points += [Vector((x * MM, y * MM, 0.1 + relief.at(x, y)
                       + ground.cut(x * MM, y * MM))) for x, y in rim]  # fmt: skip
    for entry in plan["blocks"]:
        for lot in entry["lots"]:
            if lot["use"] in ("sight", "stack"):
                # Masts and spires rise over a sight's own height.
                high = lot[lot["use"]]["height"] * MM
                z = CURB + lot["base"] * MM + (high * 1.4 + 5.0 if lot["use"] == "sight"
                                               else high + 12.0)  # fmt: skip
                points += [Vector((x, y, z)) for x, y in poly_m(lot["polygon"])]
            if lot["use"] != "build":
                continue
            frame = Frame(lot["building"]["frame"])
            for tier in lot["building"]["tiers"]:
                if "polygon" in tier:
                    z = CURB + (lot["base"] + tier["z"][1]) * MM + ROOF_ALLOWANCE
                    points += [Vector((x, y, z)) for x, y in poly_m(tier["polygon"])]
                    continue
                rx0, ry0, rx1, ry1 = rect_m(tier["rect"])
                z = CURB + (lot["base"] + tier["z"][1]) * MM + ROOF_ALLOWANCE
                points += [Vector((*frame.world(x, y), z)) for x in (rx0, rx1)
                           for y in (ry0, ry1)]  # fmt: skip
    for lm in plan["landmarks"]:
        lx0, ly0, lx1, ly1 = rect_m(lm["rect"])
        z = CURB + (lm["base"] + lm["height"]) * MM
        points += [Vector((x, y, z)) for x in (lx0, lx1) for y in (ly0, ly1)]
    return points


class Framing:
    """Where the orthographic camera looks: its scale, and the depth (m from the camera) of
    the slab's centre and of its farthest point."""

    def __init__(self, scale: float, focus: float, far: float) -> None:
        self.scale, self.focus, self.far = scale, focus, far


def fit_camera(plan, camera, rotation: Euler) -> Framing:
    """Aim the orthographic camera at the slab, its hills, buildings and strata, framing
    them in a 4:3 frame with a narrow margin."""
    x0, y0, x1, y1 = rect_m(plan["site"]["rect"])
    basis = rotation.to_matrix()
    local = [basis.transposed() @ point for point in frame_points(plan)]
    xs, ys, zs = ([point[i] for point in local] for i in range(3))
    centre = Vector(((min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2, max(zs) + 100.0))
    camera.rotation_euler = rotation
    camera.location = basis @ centre
    camera.data.clip_end = (max(zs) - min(zs)) + 400.0
    middle = basis.transposed() @ Vector(((x0 + x1) / 2, (y0 + y1) / 2, 0.0))
    scale = max(max(xs) - min(xs), (max(ys) - min(ys)) / ASPECT) * FRAME_MARGIN
    return Framing(scale, centre.z - middle.z, centre.z - min(zs))


def set_background(scene, time_of_day: str) -> None:
    """Lighting from a flat sky. The camera sees nothing of it: the film is transparent
    and the compositor paints the backdrop (see `compositor`)."""
    world = bpy.data.worlds.get("World") or bpy.data.worlds.new("World")
    scene.world = world
    ambient, strength = AMBIENT[time_of_day]
    lighting = node_tree(world).nodes["Background"]
    lighting.inputs["Color"].default_value = (*ambient, 1.0)
    lighting.inputs["Strength"].default_value = strength


def by_id(sockets, identifier: str):
    """A node socket by identifier: Mix nodes repeat names such as "A" for each data type."""
    return next(socket for socket in sockets if socket.identifier == identifier)


def compositor(scene, plan, framing: Framing) -> None:
    """Backdrop gradient (with stars at night) behind the transparent render, haze on the
    far side of the slab for foggy cities, and bloom on lights after dusk."""
    time_of_day = plan["traits"]["time_of_day"]
    fog = plan["traits"]["fog"]
    if fog:
        scene.view_layers[0].use_pass_mist = True
        mist = scene.world.mist_settings
        reach = framing.far - framing.focus
        mist.start, mist.depth, mist.falloff = framing.focus - reach * 0.2, reach * 1.2, "LINEAR"
    tree = bpy.data.node_groups.new("compositor", "CompositorNodeTree")
    scene.compositing_node_group = tree
    tree.interface.new_socket("Image", in_out="OUTPUT", socket_type="NodeSocketColor")
    nodes, links = tree.nodes, tree.links

    def node(kind: str, **inputs):
        new = nodes.new(kind)
        for name, value in inputs.items():
            new.inputs[name].default_value = value
        return new

    def maths(operation: str, *operands):
        new = nodes.new("ShaderNodeMath")
        new.operation = operation
        for socket, value in zip(new.inputs, operands, strict=False):
            if isinstance(value, float):
                socket.default_value = value
            else:
                links.new(value, socket)
        return new.outputs[0]

    render = nodes.new("CompositorNodeRLayers")
    coords = nodes.new("CompositorNodeImageCoordinates")
    links.new(render.outputs["Image"], coords.inputs["Image"])
    split = nodes.new("ShaderNodeSeparateXYZ")
    links.new(coords.outputs["Normalized"], split.inputs["Vector"])
    top, bottom = SKY[time_of_day]
    ramp = nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.elements[0].color = (*bottom, 1.0)
    ramp.color_ramp.elements[1].color = (*top, 1.0)
    links.new(split.outputs["Y"], ramp.inputs["Fac"])
    sky = ramp.outputs["Color"]
    if time_of_day == "night":
        # Stars: a few Voronoi cells, picked by their random colour, hold a small dot.
        cells = node("ShaderNodeTexVoronoi", Scale=90.0)
        cells.voronoi_dimensions = "2D"
        links.new(coords.outputs["Uniform"], cells.inputs["Vector"])
        tint = nodes.new("ShaderNodeSeparateXYZ")
        links.new(cells.outputs["Color"], tint.inputs["Vector"])
        dot = node("ShaderNodeMapRange", **{"From Max": 0.07, "To Min": 1.0, "To Max": 0.0})
        links.new(cells.outputs["Distance"], dot.inputs["Value"])
        star = maths("MULTIPLY", dot.outputs["Result"],
                     maths("LESS_THAN", tint.outputs["X"], STARS))  # fmt: skip
        star = maths("MULTIPLY", star, maths("MULTIPLY_ADD", tint.outputs["Y"], 2.5, 0.5))
        star = maths("MULTIPLY", star, split.outputs["Y"])
        add = nodes.new("ShaderNodeMix")
        add.data_type, add.blend_type = "RGBA", "ADD"
        by_id(add.inputs, "Factor_Float").default_value = 1.0
        links.new(sky, by_id(add.inputs, "A_Color"))
        links.new(star, by_id(add.inputs, "B_Color"))
        sky = by_id(add.outputs, "Result_Color")
    over = nodes.new("CompositorNodeAlphaOver")
    links.new(sky, over.inputs["Background"])
    links.new(render.outputs["Image"], over.inputs["Foreground"])
    image = over.outputs["Image"]
    if fog and "Mist" in render.outputs:
        blend = nodes.new("ShaderNodeMix")
        blend.data_type = "RGBA"
        by_id(blend.inputs, "B_Color").default_value = (*FOG[time_of_day], 1.0)
        haze = maths("MULTIPLY_ADD", render.outputs["Mist"], FOG_STRENGTH[1], FOG_STRENGTH[0])
        haze = maths("MULTIPLY", haze, render.outputs["Alpha"])
        links.new(haze, by_id(blend.inputs, "Factor_Float"))
        links.new(image, by_id(blend.inputs, "A_Color"))
        image = by_id(blend.outputs, "Result_Color")
    threshold = GLARE[time_of_day]
    if threshold is not None and plan["lighting"]["lamps_on"]:
        glare = node("CompositorNodeGlare", Type="Bloom", Quality="High", Threshold=threshold,
                     Strength=1.0, Size=0.7)  # fmt: skip
        links.new(image, glare.inputs["Image"])
        image = glare.outputs["Image"]
    output = nodes.new("NodeGroupOutput")
    links.new(image, output.inputs[0])


def add_sky(plan, materials, framing: Framing) -> None:
    """Low-poly clouds in the upper corners of the frame, far behind the slab, and a small
    flock of birds above the city except at night. Placed in the camera's frame, so they
    suit any view. Render only: added after the glb export. Positions come from the root
    through `Dice`."""
    scene = bpy.context.scene
    time_of_day = plan["traits"]["time_of_day"]
    dice = Dice(int(plan["root"][:8], 16))
    camera = scene.camera.matrix_world
    scale = framing.scale

    def at(u: float, v: float, depth: float) -> Vector:
        return camera @ Vector(((u - 0.5) * scale, (v - 0.5) * scale * ASPECT, -depth))

    # The slab and city as seen on screen: clouds stay clear of them, since the blur of
    # anything far bleeds over what stands in front of it.
    inverse = camera.inverted()
    seen = [inverse @ point for point in frame_points(plan)]
    seen = [(p.x / scale + 0.5, p.y / (scale * ASPECT) + 0.5) for p in seen]

    def clear(u: float, v: float, reach: float) -> bool:
        return all(pv < v - reach * 1.4 - 0.03 for pu, pv in seen if abs(pu - u) < reach + 0.04)

    sky = bpy.data.collections.new("sky")
    scene.collection.children.link(sky)
    bm, layer = new_bmesh()
    colour = CLOUD[time_of_day]
    placed: list[tuple[float, float]] = []
    wanted = 3 if time_of_day == "night" else 5
    for _ in range(80):
        left = len(placed) % 2 == 0
        u = dice.between(0.04, 0.32) if left else dice.between(0.68, 0.96)
        v = dice.between(0.6, 0.94)
        size = scale * dice.between(0.022, 0.036)
        reach = 2.2 * size / scale
        if not clear(u, v, reach) or v + reach * 1.4 > 0.99 or not reach < u < 1 - reach:
            continue
        if any(abs(u - pu) < 0.14 and abs(v - pv) < 0.1 for pu, pv in placed):
            continue
        placed.append((u, v))
        centre = at(u, v, framing.far + 20.0)
        # A big puff in the middle and smaller ones around it, flat at the bottom.
        for k in range(4 + int(dice.unit() * 3)):
            turn, reach = dice.between(0, 2 * math.pi), (0.0 if k == 0 else dice.between(0.7, 1.3))
            r = size * (1.0 if k == 0 else dice.between(0.5, 0.8))
            px = centre.x + math.cos(turn) * reach * size
            py = centre.y + math.sin(turn) * reach * size
            add_blob(bm, layer, (px, py), centre.z - r * 0.25, centre.z + r * 0.95, r, 7, colour)
        if len(placed) == wanted:
            break
    new_object("clouds", bm, materials, sky).visible_shadow = False
    if time_of_day == "night":
        return
    bm, layer = new_bmesh()
    span = scale * 0.0055
    flock = at(dice.between(0.3, 0.7), dice.between(0.74, 0.9), framing.focus - 0.1 * scale)
    heading = dice.between(0, 2 * math.pi)
    fx, fy = math.cos(heading), math.sin(heading)
    for _ in range(5 + int(dice.unit() * 4)):
        x = flock.x + dice.between(-1, 1) * span * 7
        y = flock.y + dice.between(-1, 1) * span * 7
        z = flock.z + dice.between(-1, 1) * span * 3
        flap = dice.between(0.15, 0.6) * span
        for wing in (-1, 1):
            wx, wy = -fy * wing * span, fx * wing * span
            add_face(bm, layer, ((x + fx * span * 0.3, y + fy * span * 0.3, z),
                                 (x - fx * span * 0.2, y - fy * span * 0.2, z),
                                 (x + wx, y + wy, z + flap)), BIRD)  # fmt: skip
    new_object("birds", bm, materials, sky).visible_shadow = False


def use_engine(scene, engine: str) -> None:
    scene.render.engine = ENGINES[engine]
    if engine == "CYCLES":
        # CPU path tracing needs no GPU; a few samples are enough for flat low-poly shading.
        scene.cycles.device = "CPU"
        scene.cycles.samples = CYCLES_SAMPLES
        # Nor may compositing or the .blend's thumbnail open a GPU context: on a Windows
        # machine without a graphics driver that crashes Blender.
        scene.render.compositor_device = "CPU"
        scene.render.compositor_denoise_device = "CPU"
        bpy.context.preferences.filepaths.file_preview_type = "NONE"
    if engine == "EEVEE":
        # Screen-space ray tracing and fast GI give the soft contact shadows of a diorama.
        scene.eevee.use_raytracing = True
        scene.eevee.use_fast_gi = True


MANHOLE = (0.08, 0.08, 0.09)
MANHOLE_RIM = (0.20, 0.20, 0.22)
SLICK = (0.06, 0.08, 0.05)
STEAM = (0.80, 0.80, 0.86)
HOLO_ALPHA = 0.45
HOLO_GLOW = 1.4
RAIN_STREAKS = 2400
RAIN = (0.70, 0.78, 0.95)


def glow_material(name: str, alpha: float, strength: float):
    """See-through vertex colours that glow: holograms and rain."""
    material = vertex_colour_material(name, strength)
    principled = node_tree(material).nodes["Principled BSDF"]
    principled.inputs["Alpha"].default_value = alpha
    material.surface_render_method = "BLENDED"
    return material


def add_holograms(plan, collection) -> None:
    """Holographic adverts rising from the tallest roofs: a stack of glowing panels on two
    crossed planes, so every view sees them, and a faint beam through them. Render only
    unless --holograms-in-glb."""
    if not plan.get("holograms"):
        return
    bm, layer = new_bmesh()
    for h in plan["holograms"]:
        frame = Frame({"origin": h["point"], "heading": h["heading"]})
        base = CURB + h["z"] * MM + 1.5
        height, half = h["height"] * MM, h["width"] * MM / 2
        step = height / len(h["panels"])

        def panels(h=h, base=base, step=step, half=half, height=height):
            for k, paint in enumerate(h["panels"]):
                colour = oklch(paint)
                z0, z1 = base + k * step + 0.4, base + (k + 1) * step - 0.4
                for across in (False, True):
                    a, b = ((0.0, -half), (0.0, half)) if across else ((-half, 0.0), (half, 0.0))
                    add_face(bm, layer, ((*a, z0), (*b, z0), (*b, z1), (*a, z1)), colour)
                    add_face(bm, layer, ((*a, z1), (*b, z1), (*b, z0), (*a, z0)), colour)
            add_prism(bm, layer, (0.0, 0.0), base - 1.5, base + height + 6.0, 0.6, 0.6, 6,
                      (0.55, 0.85, 1.0), cap=False)  # fmt: skip

        framed(bm, frame, panels)
    obj = new_object("holograms", bm, (glow_material("city_holo", HOLO_ALPHA, HOLO_GLOW),),
                     collection)  # fmt: skip
    obj.visible_shadow = False


CORPORATE_LETTER = 8.0
"""Height (m) of a corporate ring's capitals."""
CORPORATE_SEGMENTS = 48


def ring_band(bm, layer, centre, radius: float, z0: float, z1: float, colour) -> None:
    """A thin glowing band round a circle, seen from both sides."""
    cx, cy = centre
    n = CORPORATE_SEGMENTS
    angles = [2 * math.pi * k / n for k in range(n)]
    ring = [(cx + radius * math.cos(t), cy + radius * math.sin(t)) for t in angles]
    for k in range(n):
        a, b = ring[k], ring[(k + 1) % n]
        add_face(bm, layer, ((*a, z0), (*b, z0), (*b, z1), (*a, z1)), colour)
        add_face(bm, layer, ((*a, z1), (*b, z1), (*b, z0), (*a, z0)), colour)


def text_mesh(body: str, size: float):
    """A flat, slightly extruded line of capitals in Blender's own font, as a mesh."""
    curve = bpy.data.curves.new("corporate_text", "FONT")
    curve.body = body
    curve.size = size
    curve.extrude = 0.12
    curve.resolution_u = 2
    curve.align_x = "CENTER"
    curve.align_y = "CENTER"
    obj = bpy.data.objects.new("corporate_text", curve)
    bpy.context.scene.collection.objects.link(obj)
    depsgraph = bpy.context.evaluated_depsgraph_get()
    mesh = bpy.data.meshes.new_from_object(obj.evaluated_get(depsgraph))
    bpy.data.objects.remove(obj)
    bpy.data.curves.remove(curve)
    return mesh


def add_corporate(plan, collection) -> None:
    """A corporation's name in neon capitals wrapped round a tall tower, twice, between
    two thin glowing bands, as if caught while it turns (docs/plan-format.md, "Corporate
    rings"). Render only unless --holograms-in-glb, like the holograms."""
    rings = plan.get("corporate")
    if not rings:
        return
    bm, layer = new_bmesh()
    for ring in rings:
        colour = oklch(ring["colour"])
        centre = (ring["point"][0] * MM, ring["point"][1] * MM)
        z = CURB + ring["z"] * MM
        radius = ring["radius"] * MM
        letters = min(CORPORATE_LETTER, math.pi * radius * 0.8 / max(1, len(ring["name"])) * 1.6)
        ring_band(bm, layer, centre, radius, z - letters * 0.85, z - letters * 0.75, colour)
        ring_band(bm, layer, centre, radius, z + letters * 0.85, z + letters * 0.95, colour)
        mesh = text_mesh(ring["name"].upper(), letters)
        text = bmesh.new()
        text.from_mesh(mesh)
        bpy.data.meshes.remove(mesh)
        for start in (0.0, math.pi):
            for face in text.faces:
                corners = []
                for v in face.verts:
                    x, y, depth = v.co
                    angle = start + x / radius
                    r = radius + depth
                    corners.append((centre[0] + r * math.cos(angle),
                                    centre[1] + r * math.sin(angle), z + y))  # fmt: skip
                add_face(bm, layer, corners, colour)
        text.free()
    obj = new_object("corporate", bm, (glow_material("city_corporate", 0.9, 2.6),), collection)
    obj.visible_shadow = False


def add_rain(plan, framing: Framing) -> None:
    """Thin streaks of rain over the slab, slanting a little, turned to face the camera.
    Render only; positions come from the root through Dice."""
    scene = bpy.context.scene
    dice = Dice(int(plan["root"][8:16], 16))
    camera = scene.camera.matrix_world
    right = (camera.to_3x3() @ Vector((1.0, 0.0, 0.0))).normalized() * 0.05
    x0, y0, x1, y1 = rect_m(plan["site"]["rect"])
    top = max(60.0, framing.scale * 0.25)
    bm, layer = new_bmesh()
    fall = Vector((0.35, 0.2, -2.6))
    for _ in range(RAIN_STREAKS):
        start = Vector((dice.between(x0, x1), dice.between(y0, y1), dice.between(1.0, top)))
        end = start + fall
        add_face(bm, layer, (start - right, start + right, end + right, end - right), RAIN)
    sky = bpy.data.collections.new("rain")
    scene.collection.children.link(sky)
    obj = new_object("rain", bm, (glow_material("city_rain", 0.35, 0.6),), sky)
    obj.visible_shadow = False


def setup_scene(plan, engine: str, resolution: int) -> Framing:
    scene = bpy.context.scene
    time_of_day = plan["traits"]["time_of_day"]
    set_background(scene, time_of_day)

    colour, strength, elevation = SUN[time_of_day]
    sun_data = bpy.data.lights.new("sun", "SUN")
    sun_data.color, sun_data.energy, sun_data.angle = colour, strength, math.radians(5)
    sun = bpy.data.objects.new("sun", sun_data)
    # The sun turns with the view, so every view is lit alike.
    yaw = VIEW_YAW[plan["traits"]["view"]]
    sun.rotation_euler = Euler((math.radians(90 - elevation), 0, math.radians(yaw - 80)))
    scene.collection.objects.link(sun)

    camera_data = bpy.data.cameras.new("camera")
    camera_data.type = "ORTHO"
    camera = bpy.data.objects.new("camera", camera_data)
    framing = fit_camera(plan, camera, Euler((math.radians(CAMERA_TILT), 0, math.radians(yaw))))
    camera_data.ortho_scale = framing.scale
    # Tilt-shift: a narrow depth of field on the slab's centre blurs its near and far edges.
    camera_data.dof.use_dof = True
    camera_data.dof.focus_distance = framing.focus
    camera_data.dof.aperture_fstop = DOF_FSTOP * framing.scale / REFERENCE_SCALE
    scene.collection.objects.link(camera)
    scene.camera = camera

    use_engine(scene, engine)
    scene.render.resolution_x = resolution
    scene.render.resolution_y = round(resolution * ASPECT)
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGB"
    scene.render.film_transparent = True
    scene.view_settings.view_transform = VIEW_TRANSFORM
    scene.view_settings.look, scene.view_settings.exposure = VIEW_LOOK, EXPOSURE
    scene.display.shading.color_type = "VERTEX"
    scene["merkle_root"] = plan["root"]
    compositor(scene, plan, framing)
    return framing


MARKER = (1.0, 0.22, 0.16)
DIM = 0.85
"""How much everything but the proven block fades towards a pale grey."""


def highlight_block(plan, index: int, materials) -> None:
    """Fade every object but those of block `index` (by an object attribute the materials
    read), ring the block with light and float a pin above it. Render only."""
    x0, y0, x1, y1 = bbox_m([p for part in plan["blocks"][index]["polygons"] for p in part])
    own = f"block_{index}_"
    for obj in bpy.context.scene.objects:
        if obj.type != "MESH" or obj.name.startswith(own):
            continue
        x, y = obj.location.x, obj.location.y
        inside = x0 <= x <= x1 and y0 <= y <= y1 and obj.location.length > 0
        if not inside:
            obj["dim"] = 1.0
    for material in materials:
        tree = material.node_tree
        principled = tree.nodes["Principled BSDF"]
        source = next(n for n in tree.nodes if n.bl_idname == "ShaderNodeVertexColor")
        colour = source.outputs["Color"]
        dim = tree.nodes.new("ShaderNodeAttribute")
        dim.attribute_type, dim.attribute_name = "OBJECT", "dim"
        amount = tree.nodes.new("ShaderNodeMath")
        amount.operation = "MULTIPLY"
        amount.inputs[1].default_value = DIM
        tree.links.new(dim.outputs["Fac"], amount.inputs[0])
        grey = tree.nodes.new("ShaderNodeRGBToBW")
        tree.links.new(colour, grey.inputs["Color"])
        pale = tree.nodes.new("ShaderNodeMath")
        pale.operation = "MULTIPLY_ADD"
        pale.inputs[1].default_value, pale.inputs[2].default_value = 0.5, 0.35
        tree.links.new(grey.outputs["Val"], pale.inputs[0])
        mix = tree.nodes.new("ShaderNodeMix")
        mix.data_type = "RGBA"
        tree.links.new(amount.outputs[0], by_id(mix.inputs, "Factor_Float"))
        tree.links.new(colour, by_id(mix.inputs, "A_Color"))
        tree.links.new(pale.outputs[0], by_id(mix.inputs, "B_Color"))
        tree.links.new(by_id(mix.outputs, "Result_Color"), principled.inputs["Base Color"])
        if principled.inputs["Emission Color"].is_linked:
            tree.links.new(by_id(mix.outputs, "Result_Color"),
                           principled.inputs["Emission Color"])  # fmt: skip
            # Faded lights glow much less, so the proven block's windows stand out.
            glow = tree.nodes.new("ShaderNodeMath")
            glow.operation = "MULTIPLY_ADD"
            strength = principled.inputs["Emission Strength"].default_value
            glow.inputs[1].default_value, glow.inputs[2].default_value = -0.85 * strength, strength
            tree.links.new(dim.outputs["Fac"], glow.inputs[0])
            tree.links.new(glow.outputs[0], principled.inputs["Emission Strength"])
    lots = plan["blocks"][index]["lots"]
    tops = [(lot["base"] + t["z"][1]) * MM for lot in lots if lot["use"] == "build"
            for t in lot["building"]["tiers"]]  # fmt: skip
    tops += [(lm["base"] + lm["height"]) * MM for lm in plan["landmarks"] if lm["block"] == index]
    top = CURB + max(tops, default=0.0) + 14.0
    bm, layer = new_bmesh()
    ground = Ground(plan)
    feet = [ground.at(x, y) for x in (x0, x1) for y in (y0, y1)]
    add_ring(bm, layer, (x0, y0, x1, y1), CURB + min(feet), CURB + max(feet) + 0.25, 0.8, MARKER,
             MARKER)  # fmt: skip
    centre = ((x0 + x1) / 2, (y0 + y1) / 2)
    add_prism(bm, layer, centre, top, top + 9.0, 0.0001, 3.2, 12, MARKER, EMISSIVE)
    add_blob(bm, layer, centre, top + 8.0, top + 15.0, 3.8, 12, MARKER)
    pin = new_object("proof_marker", bm, materials, bpy.context.scene.collection)
    for polygon in pin.data.polygons:
        polygon.material_index = EMISSIVE


def add_overlay(plan, framing: Framing, note: str = "") -> None:
    """Root and size in small monospace type at the bottom left of the frame. Added after
    the glb export, so it appears only in the render and the .blend. It stands at the focus
    distance, where the depth of field keeps it sharp; that corner of the frame shows
    only sky, so nothing hides it."""
    scene = bpy.context.scene
    camera = scene.camera
    width = camera.data.ortho_scale
    height = width * ASPECT
    fonts = Path(bpy.utils.system_resource("DATAFILES", path="fonts"))
    curve = bpy.data.curves.new("overlay", "FONT")
    curve.font = bpy.data.fonts.load(str(fonts / "DejaVuSansMono.woff2"))
    size = "from the root alone" if plan["source"] == "root" else f"{plan['leaf_count']} leaves"
    curve.body = (
        f"merkle root {plan['root']}\n"
        f"{size} · {len(plan['blocks'])} blocks · "
        f"{plan['traits']['palette']['name']} · {plan['algorithm']}"
    ) + (f"\n{note}" if note else "")
    curve.size = width * 0.0125
    ink = OVERLAY_INK[plan["traits"]["time_of_day"]]
    material = bpy.data.materials.new("overlay_ink")
    tree = node_tree(material)
    emission = tree.nodes.new("ShaderNodeEmission")
    emission.inputs["Color"].default_value = (ink, ink, ink, 1.0)
    tree.links.new(emission.outputs["Emission"], tree.nodes["Material Output"].inputs["Surface"])
    curve.materials.append(material)
    text = bpy.data.objects.new("overlay", curve)
    text.parent = camera
    margin = width * 0.03
    text.matrix_parent_inverse = Matrix.Identity(4)
    lines = curve.body.count("\n")
    text.location = (-width / 2 + margin, -height / 2 + margin + curve.size * 1.3 * lines,
                     -framing.focus)  # fmt: skip
    scene.collection.objects.link(text)


def render(path: Path, engine: str) -> str:
    """Render with `engine`, falling back along FALLBACK when a GPU engine cannot start
    (for example on a machine without a GPU)."""
    scene = bpy.context.scene
    scene.render.filepath = str(path)
    current = engine
    while True:
        try:
            bpy.ops.render.render(write_still=True)
            return current
        except RuntimeError as error:
            following = FALLBACK.get(current)
            if following is None:
                raise
            print(f"MERKLE_CITY_WARNING {current} render failed ({error}); trying {following}")
            current = following
            use_engine(scene, current)


def main(argv: list[str]) -> None:
    parser = argparse.ArgumentParser(prog="build.py")
    parser.add_argument("plan", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--engine", choices=sorted(ENGINES), default="EEVEE")
    parser.add_argument("--resolution", type=int, default=1024)
    parser.add_argument("--plan-hash", default="")
    parser.add_argument("--no-overlay", action="store_true")
    parser.add_argument("--no-draco", action="store_true")
    parser.add_argument("--holograms-in-glb", action="store_true")
    parser.add_argument("--highlight", type=int, default=None)
    parser.add_argument("--note", default="")
    args = parser.parse_args(argv)

    started = time.perf_counter()
    plan = json.loads(args.plan.read_text(encoding="utf-8"))
    args.out.mkdir(parents=True, exist_ok=True)
    clear_scene()
    apply_look(plan["traits"]["style"])
    rain = plan["traits"]["rain"]
    materials = (vertex_colour_material("city_base", roughness=WET_ROUGHNESS if rain else 0.8),
                 vertex_colour_material("city_lit", LIT_STRENGTH),
                 vertex_colour_material("city_water", roughness=WATER_ROUGHNESS))  # fmt: skip
    collection = bpy.context.scene.collection
    carved = build_ground(plan, materials, collection)
    carved += build_blocks(plan, materials, collection)
    build_hillsides(plan, materials, collection)
    build_massifs(plan, materials, collection)
    build_water(plan, materials, collection, carved)
    build_props(plan, materials, collection)
    build_street_life(plan, materials, collection)
    build_countryside(plan, materials, collection)
    build_sewers(plan, materials, collection)
    build_elevated(plan, materials, collection)
    build_skybridges(plan, materials, collection)
    build_favelas(plan, materials, collection)
    build_walls(plan, materials, collection)
    build_aqueduct(plan, materials, collection)
    build_tombs(plan, materials, collection)
    build_moat(plan, materials, collection)
    build_pastures(plan, materials, collection)
    build_peaks(plan, materials, collection)
    water_gates(plan, materials, collection)
    build_outcrops(plan, materials, collection)
    raise_city(plan)
    build_cliff(plan, materials, collection)
    framing = setup_scene(plan, args.engine, args.resolution)
    if args.holograms_in_glb:
        add_holograms(plan, collection)
        add_corporate(plan, collection)
    if args.plan_hash:
        bpy.context.scene["plan_hash"] = args.plan_hash
    started = timing("geometry", started)

    # Draco shrinks the glb about sevenfold; 20-bit positions keep sub-millimetre precision.
    bpy.ops.export_scene.gltf(
        filepath=str(args.out / "city.glb"),
        export_format="GLB",
        export_yup=True,
        export_extras=True,
        export_cameras=False,
        export_lights=False,
        export_draco_mesh_compression_enable=not args.no_draco,
        export_draco_mesh_compression_level=6,
        export_draco_position_quantization=20,
        export_draco_normal_quantization=10,
        export_draco_color_quantization=8,
    )
    started = timing("export_glb", started)
    add_sky(plan, materials, framing)
    if not args.holograms_in_glb:
        add_holograms(plan, collection)
        add_corporate(plan, collection)
    add_steam(plan)
    if AIRSHIPS:
        airships(plan, framing)
    if SHUTTLES:
        shuttles(plan, framing)
    if rain:
        add_rain(plan, framing)
    if args.highlight is not None:
        highlight_block(plan, args.highlight, materials)
    if not args.no_overlay:
        add_overlay(plan, framing, args.note)
    bpy.ops.wm.save_as_mainfile(filepath=str(args.out / "city.blend"), check_existing=False)
    started = timing("save_blend", started)
    used = render(args.out / "city.png", args.engine)
    print(f"MERKLE_CITY_ENGINE {used}", flush=True)
    timing("render", started)


if __name__ == "__main__":
    main(sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else [])
