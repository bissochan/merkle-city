"""Blender-side builder: translate a city plan JSON into geometry, a render and a glb.

Runs inside Blender's own Python (`blender --background --python build.py -- ...`).
It must stay self-contained: stdlib, bpy, bmesh and mathutils only, never
`merkle_city`. It adds no randomness; everything comes from the plan, including
which windows are lit (see `window_is_lit`, specified in docs/plan-format.md).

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

MM = 1 / 1000
COLOUR_LAYER = "Col"
BASE, EMISSIVE = 0, 1
"""Material slots: everything uses BASE except lit windows."""

SIDEWALK_HEIGHT = 0.15
SLAB_HEIGHT = 0.2
SLAB_INSET = 1.0
"""Parks, plazas and fields stop short of the lot edge so lot boundaries stay readable."""

GROUND_BOTTOM = -4.0
WATER_LEVEL = -1.5
DECK_TOP = 0.0
DECK_THICKNESS = 0.9
RAILING_HEIGHT = 1.1
RAILING_WIDTH = 0.3
ARCH_SEGMENTS = 10
PYLON_HEIGHT = 18.0
PYLON_SIDE = 1.6
CABLE_SEGMENTS = 12
CABLE_SAG = 0.85
"""Share of the pylon height the main cable drops to at mid-span."""

STRATA = ((0.25, (0.17, 0.11, 0.06)), (0.35, (0.26, 0.18, 0.11)), (0.40, (0.30, 0.29, 0.27)))
"""Diorama layers below the ground: share of the slab depth and colour, top to bottom."""
SLAB_DEPTH_SHARE = 0.05
"""Slab depth as a share of the site side, so the cut stays visible at any city size."""

SILL, HEAD = 0.30, 0.75
"""Window band within a floor, as shares of the floor height."""
JAMB = 0.20
"""Wall on each side of a window, as a share of the bay width."""
MIN_BAY_SHARE = 0.8
"""Walls shorter than this share of one bay get no windows."""
WINDOW_OFFSET = 0.05
"""Window panes float this far (m) in front of their wall."""

ASPHALT = (0.035, 0.037, 0.042)
SIDEWALK = (0.42, 0.42, 0.40)
BANK = (0.20, 0.16, 0.11)
MEADOW = (0.16, 0.27, 0.09)
WATER = (0.03, 0.12, 0.20)
CONCRETE = (0.45, 0.44, 0.42)
GLASS = (0.035, 0.05, 0.07)
LIT_WINDOW = (1.0, 0.72, 0.38)
LIT_STRENGTH = 6.0
LOT_COLOURS = {
    "park": (0.09, 0.30, 0.07),
    "plaza": (0.55, 0.48, 0.38),
    "field": (0.36, 0.40, 0.12),
}
SUN = {
    "day": ((1.0, 0.97, 0.92), 4.0, 50),
    "dawn": ((1.0, 0.78, 0.62), 2.5, 15),
    "sunset": ((1.0, 0.62, 0.40), 2.5, 12),
    "night": ((0.55, 0.62, 1.0), 0.7, 40),
}
AMBIENT = {
    "day": ((0.55, 0.70, 0.90), 1.0),
    "dawn": ((0.80, 0.62, 0.62), 1.0),
    "sunset": ((0.85, 0.50, 0.35), 1.0),
    "night": ((0.10, 0.13, 0.26), 1.0),
}
"""World light (colour, strength); the backdrop the camera sees is SKY."""
SKY = {
    "day": (0.55, 0.70, 0.90),
    "dawn": (0.80, 0.62, 0.62),
    "sunset": (0.85, 0.50, 0.35),
    "night": (0.02, 0.03, 0.07),
}
OVERLAY_INK = {"day": 0.06, "dawn": 0.08, "sunset": 0.08, "night": 0.75}
ENGINES = {"EEVEE": "BLENDER_EEVEE", "WORKBENCH": "BLENDER_WORKBENCH", "CYCLES": "CYCLES"}


def timing(phase: str, started: float) -> float:
    now = time.perf_counter()
    print(f"MERKLE_CITY_TIMING {phase} {now - started:.3f}", flush=True)
    return now


def oklch_to_linear_srgb(lightness: int, chroma: int, hue: int) -> tuple[float, float, float]:
    """Plan colours are OKLCH in thousandths (L, C) and degrees (H)."""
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


def window_is_lit(lit_seed: int, index: int, permille: int) -> bool:
    """murmur3 fmix32 of (lit_seed + index * 0x9E3779B1) mod 2^32, compared per mille."""
    x = (lit_seed + index * 0x9E3779B1) & 0xFFFFFFFF
    x ^= x >> 16
    x = (x * 0x85EBCA6B) & 0xFFFFFFFF
    x ^= x >> 13
    x = (x * 0xC2B2AE35) & 0xFFFFFFFF
    x ^= x >> 16
    return x % 1000 < permille


def add_face(bm, layer, corners, colour, material: int = BASE) -> None:
    face = bm.faces.new([bm.verts.new(corner) for corner in corners])
    face.material_index = material
    for loop in face.loops:
        loop[layer] = (*colour, 1.0)


def add_box(bm, layer, rect, z0, z1, side, top) -> None:
    """Box without a bottom face, coloured per face through corner colours."""
    x0, y0, x1, y1 = rect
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
        for loop in face.loops:
            loop[layer] = (*colour, 1.0)


def add_gable(bm, layer, rect, z, height, ridge: str, roof, wall) -> None:
    """Two roof slopes meeting at a ridge along `ridge`, closed by two wall-coloured gables."""
    x0, y0, x1, y1 = rect
    top = z + height
    if ridge == "x":
        ym = (y0 + y1) / 2
        faces = [
            (((x0, y0, z), (x1, y0, z), (x1, ym, top), (x0, ym, top)), roof),
            (((x1, y1, z), (x0, y1, z), (x0, ym, top), (x1, ym, top)), roof),
            (((x0, y1, z), (x0, y0, z), (x0, ym, top)), wall),
            (((x1, y0, z), (x1, y1, z), (x1, ym, top)), wall),
        ]
    else:
        xm = (x0 + x1) / 2
        faces = [
            (((x1, y0, z), (x1, y1, z), (xm, y1, top), (xm, y0, top)), roof),
            (((x0, y1, z), (x0, y0, z), (xm, y0, top), (xm, y1, top)), roof),
            (((x0, y0, z), (x1, y0, z), (xm, y0, top)), wall),
            (((x1, y1, z), (x0, y1, z), (xm, y1, top)), wall),
        ]
    for corners, colour in faces:
        add_face(bm, layer, corners, colour)


class WindowCounter:
    """Numbers a building's windows in the canonical order of docs/plan-format.md."""

    def __init__(self, lit_seed: int, permille: int) -> None:
        self.lit_seed, self.permille, self.index = lit_seed, permille, 0

    def next_is_lit(self) -> bool:
        lit = window_is_lit(self.lit_seed, self.index, self.permille)
        self.index += 1
        return lit


def add_wall(bm, layer, a, b, z0, z1, floors: int, bay: float, wall, windows: WindowCounter):
    """One wall quad from corner a to corner b (outward normal on the right), with one window
    quad per floor and bay floating WINDOW_OFFSET in front of it. Floating panes keep the
    face count at one per window instead of cutting the wall around each of them."""
    add_face(bm, layer, ((*a, z0), (*b, z0), (*b, z1), (*a, z1)), wall)
    length = math.dist(a, b)
    bays = round(length / bay)
    if length < bay * MIN_BAY_SHARE or bays < 1:
        return
    nx, ny = (b[1] - a[1]) / length * WINDOW_OFFSET, (a[0] - b[0]) / length * WINDOW_OFFSET

    def point(t: float, z: float) -> tuple[float, float, float]:
        return (a[0] + (b[0] - a[0]) * t + nx, a[1] + (b[1] - a[1]) * t + ny, z)

    floor_height = (z1 - z0) / floors
    for floor in range(floors):
        bottom = z0 + floor * floor_height
        sill, head = bottom + floor_height * SILL, bottom + floor_height * HEAD
        for i in range(bays):
            w0, w1 = (i + JAMB) / bays, (i + 1 - JAMB) / bays
            lit = windows.next_is_lit()
            add_face(
                bm, layer, (point(w0, sill), point(w1, sill), point(w1, head), point(w0, head)),
                LIT_WINDOW if lit else GLASS, EMISSIVE if lit else BASE,
            )  # fmt: skip


def add_building(bm, layer, building, palette, base: float, permille: int) -> None:
    """Tiers with windowed walls and a roof-coloured top; a gable roof sits on the top tier.
    Walls go south, east, north, west, matching the window numbering."""
    wall = palette[building["wall"]]
    roof = building["roof"]
    bay = building["bay"] * MM
    windows = WindowCounter(building["lit_seed"], permille)
    for tier in building["tiers"]:
        x0, y0, x1, y1 = rect_m(tier["rect"])
        z0, z1 = (base + value * MM for value in tier["z"])
        add_face(
            bm, layer, ((x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)), palette["roof"]
        )
        corners = ((x0, y0), (x1, y0), (x1, y1), (x0, y1))
        for i in range(4):
            add_wall(bm, layer, corners[i], corners[(i + 1) % 4], z0, z1, tier["floors"], bay,
                     wall, windows)  # fmt: skip
    if roof["kind"] == "gable":
        top = building["tiers"][-1]
        z = base + top["z"][1] * MM
        add_gable(bm, layer, rect_m(top["rect"]), z, roof["height"] * MM, roof["ridge"],
                  palette["roof"], wall)  # fmt: skip


def add_beam(bm, layer, start, end, thickness: float, colour) -> None:
    """Square prism between two 3D points (cables, arch ribs); open at both ends."""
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
        for loop in face.loops:
            loop[layer] = (*colour, 1.0)


def add_bridge(bm, layer, bridge, accent) -> None:
    """Deck and railings for every bridge, plus piers (beam), ribs (arch) or pylons and
    cables (suspension). Geometry is built along the bridge axis in local (u, v) terms."""
    x0, y0, x1, y1 = rect_m(bridge["rect"])
    along_y = bridge["axis"] == "y"
    u0, u1, v0, v1 = (y0, y1, x0, x1) if along_y else (x0, x1, y0, y1)

    def at(u: float, v: float, z: float) -> tuple[float, float, float]:
        return (v, u, z) if along_y else (u, v, z)

    def box(ua, ub, va, vb, z0, z1, colour) -> None:
        corners = (va, ua, vb, ub) if along_y else (ua, va, ub, vb)
        add_box(bm, layer, corners, z0, z1, colour, colour)

    deck_bottom = DECK_TOP - DECK_THICKNESS
    box(u0, u1, v0, v1, deck_bottom, DECK_TOP, CONCRETE)
    for va, vb in ((v0, v0 + RAILING_WIDTH), (v1 - RAILING_WIDTH, v1)):
        box(u0, u1, va, vb, DECK_TOP, DECK_TOP + RAILING_HEIGHT, CONCRETE)

    span = u1 - u0
    style = bridge["style"]
    if style == "beam":
        for share in (1 / 3, 2 / 3):
            u = u0 + span * share
            box(u - 1.0, u + 1.0, v0 + 1.0, v1 - 1.0, GROUND_BOTTOM, deck_bottom, CONCRETE)
    elif style == "arch":
        rise = deck_bottom - WATER_LEVEL
        for v in (v0 + 1.0, v1 - 1.0):
            points = []
            for k in range(ARCH_SEGMENTS + 1):
                t = k / ARCH_SEGMENTS
                points.append(at(u0 + span * t, v, WATER_LEVEL + rise * 4 * t * (1 - t)))
            for start, end in zip(points, points[1:], strict=False):
                add_beam(bm, layer, start, end, 0.9, accent)
    elif style == "suspension":
        towers = (u0 + span * 0.2, u0 + span * 0.8)
        top = DECK_TOP + PYLON_HEIGHT
        for u in towers:
            for v in (v0, v1):
                box(u - PYLON_SIDE / 2, u + PYLON_SIDE / 2, v - PYLON_SIDE / 2, v + PYLON_SIDE / 2,
                    GROUND_BOTTOM, top, accent)  # fmt: skip
            box(u - 0.5, u + 0.5, v0, v1, top - 1.5, top - 0.5, accent)
        for v in (v0, v1):
            # Back stays to the banks, then a sagging main span between the pylons.
            add_beam(bm, layer, at(u0, v, DECK_TOP), at(towers[0], v, top), 0.35, accent)
            add_beam(bm, layer, at(towers[1], v, top), at(u1, v, DECK_TOP), 0.35, accent)
            previous = at(towers[0], v, top)
            for k in range(1, CABLE_SEGMENTS + 1):
                t = k / CABLE_SEGMENTS
                z = top - PYLON_HEIGHT * CABLE_SAG * 4 * t * (1 - t)
                point = at(towers[0] + (towers[1] - towers[0]) * t, v, z)
                add_beam(bm, layer, previous, point, 0.35, accent)
                previous = point


def rect_m(rect_mm, inset: float = 0.0) -> tuple[float, float, float, float]:
    x0, y0, x1, y1 = (value * MM for value in rect_mm)
    return (x0 + inset, y0 + inset, x1 - inset, y1 - inset)


def slab_depth(plan) -> float:
    x0, _, x1, _ = rect_m(plan["site"]["rect"])
    return (x1 - x0) * SLAB_DEPTH_SHARE


def new_object(name: str, bm, materials, collection):
    mesh = bpy.data.meshes.new(name)
    bm.to_mesh(mesh)
    bm.free()
    for material in materials:
        mesh.materials.append(material)
    mesh.color_attributes.active_color_name = COLOUR_LAYER
    obj = bpy.data.objects.new(name, mesh)
    collection.objects.link(obj)
    return obj


def new_bmesh():
    bm = bmesh.new()
    # 8-bit colours: a quarter of the size of float colours in the glb.
    return bm, bm.loops.layers.color.new(COLOUR_LAYER)


def node_tree(owner):
    if owner.node_tree is None:
        owner.use_nodes = True
    return owner.node_tree


def vertex_colour_material(name: str, emission: float = 0.0):
    """Principled BSDF fed by the vertex colours; `emission` > 0 also makes them glow."""
    material = bpy.data.materials.new(name)
    tree = node_tree(material)
    principled = tree.nodes["Principled BSDF"]
    principled.inputs["Roughness"].default_value = 0.85
    attribute = tree.nodes.new("ShaderNodeVertexColor")
    attribute.layer_name = COLOUR_LAYER
    tree.links.new(attribute.outputs["Color"], principled.inputs["Base Color"])
    if emission:
        tree.links.new(attribute.outputs["Color"], principled.inputs["Emission Color"])
        principled.inputs["Emission Strength"].default_value = emission
    return material


def clear_scene() -> None:
    for collection in (
        bpy.data.objects,
        bpy.data.meshes,
        bpy.data.materials,
        bpy.data.lights,
        bpy.data.cameras,
        bpy.data.curves,
    ):
        for item in list(collection):
            collection.remove(item)


def build_diorama(plan, materials, collection) -> None:
    """Strata under the whole site, meadow on the free land and water inside the slab."""
    site = rect_m(plan["site"]["rect"])
    depth = slab_depth(plan)
    bm, layer = new_bmesh()
    top = GROUND_BOTTOM
    for share, colour in STRATA:
        add_box(bm, layer, site, top - depth * share, top, colour, colour)
        top -= depth * share
    new_object("site_strata", bm, materials, collection)

    bm, layer = new_bmesh()
    for piece in plan["site"]["fill"]:
        add_box(bm, layer, rect_m(piece), GROUND_BOTTOM, 0.0, BANK, MEADOW)
    new_object("site_land", bm, materials, collection)

    if plan["site"]["water"]:
        bm, layer = new_bmesh()
        for piece in plan["site"]["water"]:
            add_box(bm, layer, rect_m(piece), GROUND_BOTTOM, WATER_LEVEL, WATER, WATER)
        new_object("water", bm, materials, collection)


def build_geometry(plan, materials, collection) -> None:
    palette = {
        role: oklch_to_linear_srgb(*value)
        for role, value in plan["traits"]["palette"]["oklch"].items()
    }
    lit_permille = plan["lighting"]["lit_permille"]
    build_diorama(plan, materials, collection)

    # Asphalt on the dry ground of each cell plus half an avenue; its sides form the banks.
    bm, layer = new_bmesh()
    for neighbourhood in plan["neighbourhoods"]:
        for piece in neighbourhood["ground"]:
            add_box(bm, layer, rect_m(piece), GROUND_BOTTOM, 0.0, BANK, ASPHALT)
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=0.001)
    new_object("city_ground", bm, materials, collection)

    bm, layer = new_bmesh()
    for bridge in plan["bridges"]:
        add_bridge(bm, layer, bridge, palette["accent"])
    new_object("bridges", bm, materials, collection)

    for neighbourhood in plan["neighbourhoods"]:
        prefix = f"q{neighbourhood['index']:02d}"
        ground, ground_layer = new_bmesh()
        buildings, building_layer = new_bmesh()
        for block in neighbourhood["blocks"]:
            for piece in block["land"]:
                add_box(
                    ground, ground_layer, rect_m(piece), 0.0, SIDEWALK_HEIGHT, SIDEWALK, SIDEWALK
                )
        for lot in neighbourhood["lots"]:
            if lot["use"] == "build":
                building = lot["building"]
                add_building(buildings, building_layer, building, palette, SIDEWALK_HEIGHT,
                             lit_permille[building["type"]])  # fmt: skip
            else:
                colour = LOT_COLOURS[lot["use"]]
                add_box(ground, ground_layer, rect_m(lot["rect"], SLAB_INSET), SIDEWALK_HEIGHT,
                        SIDEWALK_HEIGHT + SLAB_HEIGHT, colour, colour)  # fmt: skip
        new_object(f"{prefix}_ground", ground, materials, collection)
        new_object(f"{prefix}_buildings", buildings, materials, collection)


def tallest_point(plan) -> float:
    heights = [PYLON_HEIGHT if plan["bridges"] else 0.0]
    for neighbourhood in plan["neighbourhoods"]:
        for lot in neighbourhood["lots"]:
            if lot["use"] == "build":
                building = lot["building"]
                roof = building["roof"].get("height", 0)
                heights.append((building["tiers"][-1]["z"][1] + roof) * MM + SIDEWALK_HEIGHT)
    return max(heights)


def fit_camera(plan, camera, rotation: Euler) -> float:
    """Aim the orthographic camera at the whole slab, buildings and strata included,
    and return the ortho scale that frames it with a small margin."""
    x0, y0, x1, y1 = rect_m(plan["site"]["rect"])
    low = GROUND_BOTTOM - slab_depth(plan)
    high = tallest_point(plan)
    corners = [Vector((x, y, z)) for x in (x0, x1) for y in (y0, y1) for z in (low, high)]
    basis = rotation.to_matrix()
    inverse = basis.transposed()
    local = [inverse @ corner for corner in corners]
    xs, ys, zs = ([point[i] for point in local] for i in range(3))
    centre = Vector(((min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2, max(zs) + 100.0))
    camera.rotation_euler = rotation
    camera.location = basis @ centre
    span = max(max(xs) - min(xs), max(ys) - min(ys))
    camera.data.clip_end = (max(zs) - min(zs)) + 200.0
    return span * 1.06


def set_background(scene, plan, palette_ground) -> None:
    """Lighting from a flat sky; camera rays see a vertical gradient towards the ground colour."""
    time_of_day = plan["traits"]["time_of_day"]
    sky = SKY[time_of_day]
    bottom = tuple(0.55 * s + 0.45 * g * (0.25 if time_of_day == "night" else 1.0)
                   for s, g in zip(sky, palette_ground, strict=True))  # fmt: skip
    world = bpy.data.worlds.get("World") or bpy.data.worlds.new("World")
    scene.world = world
    tree = node_tree(world)
    nodes, links = tree.nodes, tree.links
    ambient, strength = AMBIENT[time_of_day]
    lighting = nodes["Background"]
    lighting.inputs["Color"].default_value = (*ambient, 1.0)
    lighting.inputs["Strength"].default_value = strength
    coords = nodes.new("ShaderNodeTexCoord")
    split = nodes.new("ShaderNodeSeparateXYZ")
    ramp = nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.elements[0].color = (*bottom, 1.0)
    ramp.color_ramp.elements[1].color = (*sky, 1.0)
    backdrop = nodes.new("ShaderNodeBackground")
    path = nodes.new("ShaderNodeLightPath")
    mix = nodes.new("ShaderNodeMixShader")
    links.new(coords.outputs["Window"], split.inputs["Vector"])
    links.new(split.outputs["Y"], ramp.inputs["Fac"])
    links.new(ramp.outputs["Color"], backdrop.inputs["Color"])
    links.new(path.outputs["Is Camera Ray"], mix.inputs["Fac"])
    links.new(lighting.outputs["Background"], mix.inputs[1])
    links.new(backdrop.outputs["Background"], mix.inputs[2])
    links.new(mix.outputs["Shader"], nodes["World Output"].inputs["Surface"])


def setup_scene(plan, engine: str, resolution: int) -> None:
    scene = bpy.context.scene
    time_of_day = plan["traits"]["time_of_day"]
    ground = oklch_to_linear_srgb(*plan["traits"]["palette"]["oklch"]["ground"])
    set_background(scene, plan, ground)

    colour, strength, elevation = SUN[time_of_day]
    sun_data = bpy.data.lights.new("sun", "SUN")
    sun_data.color, sun_data.energy, sun_data.angle = colour, strength, math.radians(3)
    sun = bpy.data.objects.new("sun", sun_data)
    sun.rotation_euler = Euler((math.radians(90 - elevation), 0, math.radians(-30)))
    scene.collection.objects.link(sun)

    camera_data = bpy.data.cameras.new("camera")
    camera_data.type = "ORTHO"
    camera = bpy.data.objects.new("camera", camera_data)
    camera_data.ortho_scale = fit_camera(
        plan, camera, Euler((math.radians(60), 0, math.radians(45)))
    )
    scene.collection.objects.link(camera)
    scene.camera = camera

    scene.render.engine = ENGINES[engine]
    scene.render.resolution_x = scene.render.resolution_y = resolution
    scene.render.image_settings.file_format = "PNG"
    scene.view_settings.view_transform = "Standard"
    scene.display.shading.color_type = "VERTEX"
    scene["merkle_root"] = plan["root"]


def add_overlay(plan) -> None:
    """Root and size in small monospace type at the bottom left of the frame. Added after
    the glb export, so it appears only in the render and the .blend."""
    scene = bpy.context.scene
    camera = scene.camera
    scale = camera.data.ortho_scale
    fonts = Path(bpy.utils.system_resource("DATAFILES", path="fonts"))
    curve = bpy.data.curves.new("overlay", "FONT")
    curve.font = bpy.data.fonts.load(str(fonts / "DejaVuSansMono.woff2"))
    count = len(plan["neighbourhoods"])
    curve.body = (
        f"merkle root {plan['root']}\n"
        f"{plan['leaf_count']} leaves · {count} neighbourhoods · {plan['algorithm']}"
    )
    curve.size = scale * 0.0125
    ink = OVERLAY_INK[plan["traits"]["time_of_day"]]
    material = bpy.data.materials.new("overlay_ink")
    tree = node_tree(material)
    emission = tree.nodes.new("ShaderNodeEmission")
    emission.inputs["Color"].default_value = (ink, ink, ink, 1.0)
    tree.links.new(emission.outputs["Emission"], tree.nodes["Material Output"].inputs["Surface"])
    curve.materials.append(material)
    text = bpy.data.objects.new("overlay", curve)
    text.parent = camera
    margin = scale * 0.03
    text.matrix_parent_inverse = Matrix.Identity(4)
    text.location = (-scale / 2 + margin, -scale / 2 + margin + curve.size * 1.3, -1.0)
    scene.collection.objects.link(text)


def render(path: Path, engine: str) -> str:
    scene = bpy.context.scene
    scene.render.filepath = str(path)
    try:
        bpy.ops.render.render(write_still=True)
        return engine
    except RuntimeError as error:
        if engine != "EEVEE":
            raise
        print(f"MERKLE_CITY_WARNING EEVEE render failed ({error}); falling back to WORKBENCH")
        scene.render.engine = ENGINES["WORKBENCH"]
        bpy.ops.render.render(write_still=True)
        return "WORKBENCH"


def main(argv: list[str]) -> None:
    parser = argparse.ArgumentParser(prog="build.py")
    parser.add_argument("plan", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--engine", choices=sorted(ENGINES), default="EEVEE")
    parser.add_argument("--resolution", type=int, default=1024)
    parser.add_argument("--plan-hash", default="")
    parser.add_argument("--no-overlay", action="store_true")
    parser.add_argument("--no-draco", action="store_true")
    args = parser.parse_args(argv)

    started = time.perf_counter()
    plan = json.loads(args.plan.read_text(encoding="utf-8"))
    args.out.mkdir(parents=True, exist_ok=True)
    clear_scene()
    materials = (vertex_colour_material("city_base"),
                 vertex_colour_material("city_lit", LIT_STRENGTH))  # fmt: skip
    build_geometry(plan, materials, bpy.context.scene.collection)
    setup_scene(plan, args.engine, args.resolution)
    if args.plan_hash:
        bpy.context.scene["plan_hash"] = args.plan_hash
    started = timing("geometry", started)

    # Draco shrinks the glb about sevenfold; 20-bit positions keep ~2 mm precision on 2 km.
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
    if not args.no_overlay:
        add_overlay(plan)
    bpy.ops.wm.save_as_mainfile(filepath=str(args.out / "city.blend"), check_existing=False)
    started = timing("save_blend", started)
    used = render(args.out / "city.png", args.engine)
    print(f"MERKLE_CITY_ENGINE {used}", flush=True)
    timing("render", started)


if __name__ == "__main__":
    main(sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else [])
