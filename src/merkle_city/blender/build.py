"""Blender-side builder: translate a city plan JSON into geometry, a render and a glb.

Runs inside Blender's own Python (`blender --background --python build.py -- ...`).
It must stay self-contained: stdlib, bpy, bmesh and mathutils only, never
`merkle_city`. It adds no randomness; everything comes from the plan.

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
from mathutils import Euler, Vector

MM = 1 / 1000
COLOUR_LAYER = "Col"

SIDEWALK_HEIGHT = 0.15
SLAB_HEIGHT = 0.2
SLAB_INSET = 1.0
"""Parks, plazas and fields stop short of the lot edge so lot boundaries stay readable."""

ASPHALT = (0.035, 0.037, 0.042)
SIDEWALK = (0.42, 0.42, 0.40)
LOT_COLOURS = {
    "park": (0.09, 0.30, 0.07),
    "plaza": (0.55, 0.48, 0.38),
    "field": (0.36, 0.40, 0.12),
}
SUN = {
    "day": ((1.0, 0.97, 0.92), 4.0, 50),
    "dawn": ((1.0, 0.78, 0.62), 2.5, 15),
    "sunset": ((1.0, 0.62, 0.40), 2.5, 12),
    "night": ((0.55, 0.62, 1.0), 0.4, 40),
}
SKY = {
    "day": (0.55, 0.70, 0.90),
    "dawn": (0.80, 0.62, 0.62),
    "sunset": (0.85, 0.50, 0.35),
    "night": (0.02, 0.03, 0.08),
}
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


def add_box(bm, layer, rect_m, z0, z1, side, top) -> None:
    """Box without a bottom face, coloured per face through corner colours."""
    x0, y0, x1, y1 = rect_m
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
        face = bm.faces.new([bm.verts.new(corner) for corner in corners])
        for loop in face.loops:
            loop[layer] = (*colour, 1.0)


def add_building(bm, layer, building, palette, base: float) -> None:
    """Tiers as stacked boxes; a gable roof sits on the top tier."""
    wall = palette[building["wall"]]
    roof = building["roof"]
    for tier in building["tiers"]:
        z0, z1 = (base + value * MM for value in tier["z"])
        add_box(bm, layer, rect_m(tier["rect"]), z0, z1, wall, palette["roof"])
    if roof["kind"] == "gable":
        top = building["tiers"][-1]
        z = base + top["z"][1] * MM
        add_gable(
            bm,
            layer,
            rect_m(top["rect"]),
            z,
            roof["height"] * MM,
            roof["ridge"],
            palette["roof"],
            wall,
        )


def rect_m(rect_mm, inset: float = 0.0) -> tuple[float, float, float, float]:
    x0, y0, x1, y1 = (value * MM for value in rect_mm)
    return (x0 + inset, y0 + inset, x1 - inset, y1 - inset)


def new_object(name: str, bm, material, collection):
    mesh = bpy.data.meshes.new(name)
    bm.to_mesh(mesh)
    bm.free()
    mesh.materials.append(material)
    mesh.color_attributes.active_color_name = COLOUR_LAYER
    obj = bpy.data.objects.new(name, mesh)
    collection.objects.link(obj)
    return obj


def new_bmesh():
    bm = bmesh.new()
    return bm, bm.loops.layers.float_color.new(COLOUR_LAYER)


def vertex_colour_material():
    material = bpy.data.materials.new("city_base")
    material.use_nodes = True
    nodes = material.node_tree.nodes
    principled = nodes["Principled BSDF"]
    principled.inputs["Roughness"].default_value = 0.85
    attribute = nodes.new("ShaderNodeVertexColor")
    attribute.layer_name = COLOUR_LAYER
    material.node_tree.links.new(attribute.outputs["Color"], principled.inputs["Base Color"])
    return material


def clear_scene() -> None:
    for collection in (
        bpy.data.objects,
        bpy.data.meshes,
        bpy.data.materials,
        bpy.data.lights,
        bpy.data.cameras,
    ):
        for item in list(collection):
            collection.remove(item)


def build_geometry(plan, material, collection) -> None:
    palette = {
        role: oklch_to_linear_srgb(*value)
        for role, value in plan["traits"]["palette"]["oklch"].items()
    }
    # Asphalt under each occupied cell plus half an avenue: neighbouring cells meet exactly.
    margin = plan["avenue_width"] // 2
    bm, layer = new_bmesh()
    for neighbourhood in plan["neighbourhoods"]:
        (x0, y0), (x1, y1) = neighbourhood["min"], neighbourhood["max"]
        cell = (x0 - margin, y0 - margin, x1 + margin, y1 + margin)
        add_box(bm, layer, rect_m(cell), -0.5, 0.0, ASPHALT, ASPHALT)
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=0.001)
    new_object("city_ground", bm, material, collection)

    for neighbourhood in plan["neighbourhoods"]:
        prefix = f"q{neighbourhood['index']:02d}"
        ground, ground_layer = new_bmesh()
        buildings, building_layer = new_bmesh()
        for block in neighbourhood["blocks"]:
            add_box(
                ground,
                ground_layer,
                rect_m(block["rect"]),
                0.0,
                SIDEWALK_HEIGHT,
                SIDEWALK,
                SIDEWALK,
            )
        for lot in neighbourhood["lots"]:
            if lot["use"] == "build":
                add_building(buildings, building_layer, lot["building"], palette, SIDEWALK_HEIGHT)
            else:
                colour = LOT_COLOURS[lot["use"]]
                add_box(
                    ground,
                    ground_layer,
                    rect_m(lot["rect"], SLAB_INSET),
                    SIDEWALK_HEIGHT,
                    SIDEWALK_HEIGHT + SLAB_HEIGHT,
                    colour,
                    colour,
                )
        new_object(f"{prefix}_ground", ground, material, collection)
        new_object(f"{prefix}_buildings", buildings, material, collection)


def setup_scene(plan, engine: str, resolution: int) -> None:
    scene = bpy.context.scene
    time_of_day = plan["traits"]["time_of_day"]

    world = bpy.data.worlds.get("World") or bpy.data.worlds.new("World")
    scene.world = world
    world.use_nodes = True
    background = world.node_tree.nodes["Background"]
    background.inputs["Color"].default_value = (*SKY[time_of_day], 1.0)
    background.inputs["Strength"].default_value = 1.0 if time_of_day != "night" else 0.3

    colour, strength, elevation = SUN[time_of_day]
    sun_data = bpy.data.lights.new("sun", "SUN")
    sun_data.color, sun_data.energy, sun_data.angle = colour, strength, math.radians(3)
    sun = bpy.data.objects.new("sun", sun_data)
    sun.rotation_euler = Euler((math.radians(90 - elevation), 0, math.radians(-30)))
    scene.collection.objects.link(sun)

    low_x, low_y = (value * MM for value in plan["bounds"]["min"])
    high_x, high_y = (value * MM for value in plan["bounds"]["max"])
    centre = Vector(((low_x + high_x) / 2, (low_y + high_y) / 2, 0.0))
    size = max(high_x - low_x, high_y - low_y)
    camera_data = bpy.data.cameras.new("camera")
    camera_data.type = "ORTHO"
    camera_data.ortho_scale = size * 1.5
    camera_data.clip_end = size * 10
    camera = bpy.data.objects.new("camera", camera_data)
    camera.rotation_euler = Euler((math.radians(60), 0, math.radians(45)))
    camera.location = centre + camera.rotation_euler.to_matrix() @ Vector((0, 0, size * 3))
    scene.collection.objects.link(camera)
    scene.camera = camera

    scene.render.engine = ENGINES[engine]
    scene.render.resolution_x = scene.render.resolution_y = resolution
    scene.render.image_settings.file_format = "PNG"
    scene.view_settings.view_transform = "Standard"
    scene.display.shading.color_type = "VERTEX"
    scene["merkle_root"] = plan["root"]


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
    args = parser.parse_args(argv)

    started = time.perf_counter()
    plan = json.loads(args.plan.read_text(encoding="utf-8"))
    args.out.mkdir(parents=True, exist_ok=True)
    clear_scene()
    collection = bpy.context.scene.collection
    build_geometry(plan, vertex_colour_material(), collection)
    setup_scene(plan, args.engine, args.resolution)
    if args.plan_hash:
        bpy.context.scene["plan_hash"] = args.plan_hash
    started = timing("geometry", started)

    bpy.ops.wm.save_as_mainfile(filepath=str(args.out / "city.blend"), check_existing=False)
    started = timing("save_blend", started)
    used = render(args.out / "city.png", args.engine)
    print(f"MERKLE_CITY_ENGINE {used}", flush=True)
    started = timing("render", started)
    bpy.ops.export_scene.gltf(
        filepath=str(args.out / "city.glb"),
        export_format="GLB",
        export_yup=True,
        export_extras=True,
        export_cameras=False,
        export_lights=False,
    )
    timing("export_glb", started)


if __name__ == "__main__":
    main(sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else [])
