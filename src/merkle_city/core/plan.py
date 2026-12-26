"""The city plan: the deterministic JSON document the Blender builder translates 1:1.

See docs/plan-format.md. The plan holds only hashes, indices and integer
millimetres, never input content or floats.
"""

import json
from collections.abc import Sequence
from hashlib import sha256
from typing import Any

from merkle_city.core.alpine import plan_alpine
from merkle_city.core.asian import (
    dress_asian,
    park_hamlets,
    plan_peaks,
    plan_water_torii,
    raise_mountains,
)
from merkle_city.core.blocks import largest, plan_block, scatter_inside
from merkle_city.core.countryside import (
    plan_country_roads,
    plan_farmland,
    plan_railway,
    road_boxes,
)
from merkle_city.core.elevated import plan_elevated
from merkle_city.core.elevation import (
    camera_side,
    cliff_height,
    massif_spot,
    open_hillsides,
    peak_corner,
    plan_elevation,
    plan_outcrops,
    raise_attached,
    raise_towers,
    set_bases,
    skyline,
)
from merkle_city.core.farm import dress_farm
from merkle_city.core.furniture import obstacles, plan_furniture
from merkle_city.core.futuristic import dress_futuristic
from merkle_city.core.geometry import Rect, intersection, overlaps, subtract_all
from merkle_city.core.greenery import plan_variants, scatter
from merkle_city.core.landmarks import (
    MAJOR,
    MINOR_COUNT,
    choose_major,
    choose_minor,
    fallback_major,
    plaza_dressing,
)
from merkle_city.core.layout import (
    BLOCK_MM,
    MAX_SCALE,
    PITCH_MM,
    SIDEWALK_MM,
    STREET_MM,
    blocks,
    city_scale,
    group_size,
)
from merkle_city.core.layouts import choose_roundabouts, plan_layout
from merkle_city.core.lots import inscribed_rect, is_simple
from merkle_city.core.massif import (
    choose_massif,
    in_front,
    plan_gallery,
    plan_massif,
    plan_massif_block,
    tunnel_polygon,
)
from merkle_city.core.medieval import dress_medieval, plan_moat
from merkle_city.core.merkle import merkle_root
from merkle_city.core.metropolis import dress_metropolis
from merkle_city.core.neon import dress_neon, plan_corporate, plan_skybridges, stretch
from merkle_city.core.network import build_network, city_network
from merkle_city.core.poly import (
    area2,
    as_rect,
    bbox,
    contains_point,
    polygons_overlap,
    rect_polygon,
)
from merkle_city.core.props import catalogue, vehicle_footprint
from merkle_city.core.relief import plan_relief
from merkle_city.core.river import BANK_MM, point_near, polygon_near
from merkle_city.core.rng import Stream
from merkle_city.core.rome import dress_rome, plan_aqueduct, plan_tombs, plan_walls
from merkle_city.core.ruins import dress_ruins
from merkle_city.core.sewers import plan_sewers
from merkle_city.core.slums import favela_blocks, mark_megablocks, ring_favelas
from merkle_city.core.solar import dress_solar
from merkle_city.core.streets import PROFILES, plan_streets
from merkle_city.core.styles import STYLES
from merkle_city.core.traits import city_traits
from merkle_city.core.water import (
    PROMENADE_MM,
    QUAY_MM,
    Water,
    intersection_on_canal,
    plan_water,
)
from merkle_city.core.waterlife import plan_water_life

PLAN_VERSION = 32
"""Schema of the JSON document."""
ALGORITHM = "planner/32"
"""Bump whenever the same leaves would produce a different plan."""
LAYOUT_ATTEMPTS = 6
DENSE_CHANCE = (1, 2)
DENSE_PARKS = (1, 30)
SITE_BORDER_MM = 30_000
"""Countryside around the outer streets on the diorama slab."""
SEA_VIEW_MM = 30_000
"""Sea shown beyond the promenade when the slab is widened to include it."""
MEADOW_SPACING_MM = 7_000
MEADOW_KEEP = (1, 3)
MEADOW_BUSHES = (1, 2)
FOREST_SPACING_MM = 5_000
FOREST_KEEP = (4, 5)
"""A style's forest: trees on a closer grid, four points in five."""
ROUNDABOUT_DRY_MM = 30_000
"""Roundabouts keep this far from the river's water."""
RIVER_VIEW_MM = 15_000
"""Countryside kept beyond the river's outermost bend when the slab is widened for it."""

LIT_PERMILLE = {
    "day": {"rowhouse": 0, "walkup": 0, "apartment": 0, "office": 0, "shop": 0,
            "skyscraper": 0, "church": 0, "cinema": 0, "theatre": 0},
    "dawn": {"rowhouse": 150, "walkup": 150, "apartment": 200, "office": 250, "shop": 500,
             "skyscraper": 300, "church": 300, "cinema": 600, "theatre": 500},
    "sunset": {"rowhouse": 200, "walkup": 200, "apartment": 250, "office": 350, "shop": 700,
               "skyscraper": 450, "church": 500, "cinema": 900, "theatre": 800},
    "night": {"rowhouse": 400, "walkup": 450, "apartment": 500, "office": 350, "shop": 900,
              "skyscraper": 400, "church": 700, "cinema": 1000, "theatre": 900},
}  # fmt: skip
"""Share of windows lit, by time of day and building type."""


def lighting(time_of_day: str, lit_percent: int = 100) -> dict[str, Any]:
    """Window shares, and whether street lights, shop signs and landmark lights are on."""
    shares = {k: v * lit_percent // 100 for k, v in LIT_PERMILLE[time_of_day].items()}
    return {"lit_permille": shares, "lamps_on": time_of_day != "day"}


def _river_gaps(river, box) -> list[list[int]]:
    """Squares over the river where it crosses the band round `box` that walls follow."""
    gaps = []
    x0, y0, x1, y1 = box
    reach = 40_000
    for a, b in zip(river.points, river.points[1:], strict=False):
        for t in range(0, 11):
            x = a[0] + (b[0] - a[0]) * t // 10
            y = a[1] + (b[1] - a[1]) * t // 10
            if x0 - reach <= x <= x1 + reach and y0 - reach <= y <= y1 + reach:
                r = river.half + 6_000
                gaps.append([x - r, y - r, x + r, y + r])
    return gaps


def _site(ground: list[Rect], water: Water) -> dict[str, Any]:
    """The diorama slab: the smallest square around the streets plus a countryside border,
    widened on a seafront to show the promenade and some sea, and for a river so that
    it crosses the slab from edge to edge.

    Streets, intersections and blocks (`ground`), `water`, `promenade` and `fill`
    tile the slab exactly; canal water inside the street corridors belongs to them.
    """
    b = SITE_BORDER_MM
    x0 = min(r[0] for r in ground) - b
    y0 = min(r[1] for r in ground) - b
    x1 = max(r[2] for r in ground) + b
    y1 = max(r[3] for r in ground) + b
    if water.river and water.river.closed:
        # Widen to hold the whole lake and some countryside beyond it.
        lake = water.river
        reach = lake.half + RIVER_VIEW_MM
        x0 = min(x0, min(p[0] for p in lake.points) - reach)
        y0 = min(y0, min(p[1] for p in lake.points) - reach)
        x1 = max(x1, max(p[0] for p in lake.points) + reach)
        y1 = max(y1, max(p[1] for p in lake.points) + reach)
    elif water.river:
        # Widen across the flow so the river crosses the slab from edge to edge.
        river = water.river
        margin = river.half + RIVER_VIEW_MM
        for _ in range(2):
            low, high = (x0, x1) if river.flow == "x" else (y0, y1)
            cross = [p[1] if river.flow == "x" else p[0] for p in river.points
                     if low <= (p[0] if river.flow == "x" else p[1]) <= high]  # fmt: skip
            if river.flow == "x":
                y0, y1 = min(y0, min(cross) - margin), max(y1, max(cross) + margin)
            else:
                x0, x1 = min(x0, min(cross) - margin), max(x1, max(cross) + margin)
            side = max(x1 - x0, y1 - y0)
            cx, cy = (x0 + x1) // 2, (y0 + y1) // 2
            x0, y0, x1, y1 = (
                cx - side // 2,
                cy - side // 2,
                cx - side // 2 + side,
                cy - side // 2 + side,
            )
    reach = water.sea_start + SEA_VIEW_MM
    if water.side == "north":
        y1 = max(y1, reach)
    elif water.side == "south":
        y0 = min(y0, -reach)
    elif water.side == "east":
        x1 = max(x1, reach)
    elif water.side == "west":
        x0 = min(x0, -reach)
    side = max(x1 - x0, y1 - y0)
    cx, cy = (x0 + x1) // 2, (y0 + y1) // 2
    rect: Rect = (cx - side // 2, cy - side // 2, cx - side // 2 + side, cy - side // 2 + side)
    wet = [p for w in water.rects if (c := intersection(rect, w)) for p in subtract_all(c, ground)]
    promenade = []
    if water.promenade and (c := intersection(rect, water.promenade)):
        promenade = subtract_all(c, ground)
    fill = subtract_all(rect, ground + wet + promenade)
    return {"rect": list(rect), "water": [list(p) for p in wet],
            "promenade": [list(p) for p in promenade], "fill": [list(p) for p in fill]}  # fmt: skip


def _meadow(fill, landmarks, water: Water, terrain_seed: bytes, keep_clear: list[Rect],
            apron=(), forest: bool = False) -> list[list[int]]:  # fmt: skip
    """Countryside trees and bushes, clear of landmarks, the railway, farmland and woods,
    and the river's banks; and on the grass between a city and its bounding box."""
    meadow = Stream(terrain_seed, "meadow")
    m = 3_000
    rects = [lm["rect"] for lm in landmarks] + list(keep_clear)
    avoid = [(r[0] - m, r[1] - m, r[2] + m, r[3] + m) for r in rects]
    plants = []
    for piece in fill:
        stream = meadow.fork(f"{piece[0]},{piece[1]}")
        spacing, keep = (FOREST_SPACING_MM, FOREST_KEEP) if forest else (MEADOW_SPACING_MM,
                                                                          MEADOW_KEEP)  # fmt: skip
        for plant in scatter(piece, spacing, keep, 1_500, stream, avoid, MEADOW_BUSHES):
            if not (water.river and point_near(water.river, (plant[0], plant[1]), BANK_MM)):
                plants.append(plant)
    for k, piece in enumerate(apron):
        stream = meadow.fork(f"apron{k}")
        for plant in scatter_inside(piece, MEADOW_SPACING_MM, MEADOW_KEEP, 1_500, stream,
                                    MEADOW_BUSHES):  # fmt: skip
            x, y = plant[0], plant[1]
            if any(r[0] <= x <= r[2] and r[1] <= y <= r[3] for r in avoid):
                continue
            if not (water.river and point_near(water.river, (x, y), BANK_MM)):
                plants.append(plant)
    return plants


def city_apron(pieces: list, box: Rect) -> list[tuple]:
    """The parts of the box outside the city: between the city's outline (the edges of
    its pieces that no other piece shares) and the box, as counter-clockwise polygons."""
    edges = {(p, q) for piece in pieces for p, q in zip(piece, piece[1:] + piece[:1], strict=True)}
    after = {p: q for p, q in edges if (q, p) not in edges}
    outline, seen = None, set()
    for start in sorted(after):
        if start in seen:
            continue
        ring, p = [], start
        while p not in seen:
            seen.add(p)
            ring.append(p)
            p = after[p]
        if outline is None or area2(ring) > area2(outline):
            outline = ring
    x0, y0, x1, y1 = box
    perimeter = 2 * (x1 - x0) + 2 * (y1 - y0)

    def place(p):
        """Distance counter-clockwise along the box from its south-west corner, or None."""
        x, y = p
        if y == y0:
            return x - x0
        if x == x1:
            return (x1 - x0) + (y - y0)
        if y == y1:
            return (x1 - x0) + (y1 - y0) + (x1 - x)
        if x == x0:
            return 2 * (x1 - x0) + (y1 - y0) + (y1 - y)
        return None

    corners = [((x0, y0), 0), ((x1, y0), x1 - x0), ((x1, y1), (x1 - x0) + (y1 - y0)),
               ((x0, y1), 2 * (x1 - x0) + (y1 - y0))]  # fmt: skip
    touching = [k for k, p in enumerate(outline) if place(p) is not None]
    found = []
    for n, k in enumerate(touching):
        m = touching[(n + 1) % len(touching)]
        chain = outline[k : m + 1] if m > k else outline[k:] + outline[: m + 1]
        a, b = place(chain[0]), place(chain[-1])
        span = (b - a) % perimeter
        if span == 0 and len(touching) == 1:
            span = perimeter
        # Back along the box from the chain's start to its end, then back along the chain.
        between = sorted(((at - a) % perimeter, c) for c, at in corners
                         if 0 < (at - a) % perimeter < span)  # fmt: skip
        polygon = tuple([chain[0], *(c for _, c in between), *chain[::-1][:-1]])
        if len(polygon) >= 3 and area2(polygon) > 0:
            found.append(polygon)
    return found


ROOT_LEAF_DOMAIN = b"merkle-city/root-leaf/v1"
ROOT_BLOCKS = 9


def root_leaves(root: bytes, blocks: int = ROOT_BLOCKS) -> list[bytes]:
    """Stand-in leaves for a city drawn from a bare root, one per block:
    `sha256(domain || root || u32be(i))`. They seed the blocks and the terrain; the
    atmosphere still comes from the root itself."""
    if not 1 <= blocks <= ROOT_BLOCKS:
        raise ValueError(f"a city has 1 to {ROOT_BLOCKS} blocks, got {blocks}")
    if len(root) != 32:
        raise ValueError(f"a merkle root is 32 bytes, got {len(root)}")
    return [sha256(ROOT_LEAF_DOMAIN + root + i.to_bytes(4, "big")).digest() for i in range(blocks)]


def build_plan(leaves: Sequence[bytes], root: bytes | None = None) -> dict[str, Any]:
    """Plan for already-hashed leaves in dataset order. With `root`, the leaves are the
    stand-ins of `root_leaves` and the city takes that root instead of theirs."""
    source = "leaves" if root is None else "root"
    root = merkle_root(leaves) if root is None else root
    terrain_seed = leaves[0]
    traits = city_traits(root, terrain_seed)
    city = blocks(leaves)
    scale = city_scale(group_size(len(leaves)))

    grid = traits["layout"] == "grid"
    layout = plan_layout(traits["layout"], terrain_seed)
    # A seafront's promenade starts where the whole potential network ends on its side.
    potential = build_network(layout)
    # Rarely, winding streets fold an intersection over itself: draw them afresh.
    for attempt in range(1, LAYOUT_ATTEMPTS):
        if all(is_simple([tuple(p) for p in n.polygon]) for n in potential.nodes):
            break
        layout = plan_layout(traits["layout"], terrain_seed, attempt)
        potential = build_network(layout)
    outline = [p for e in potential.edges for p in e.polygon]
    outline += [p for n in potential.nodes for p in n.polygon]
    x0, y0, x1, y1 = bbox(outline)
    reach = {"north": y1, "south": -y0, "east": x1, "west": -x0}
    water = plan_water(traits["terrain"], terrain_seed, reach,
                       STYLES[traits["style"]].widen_water)  # fmt: skip

    def wet(node: str, point) -> bool:
        """No roundabout on the canal or by the river."""
        if layout.node_grid.get(node) and intersection_on_canal(*layout.node_grid[node], water):
            return True
        return bool(water.river and point_near(water.river, point, ROUNDABOUT_DRY_MM))

    roundabouts = choose_roundabouts(layout, terrain_seed, wet)
    network = city_network(build_network(layout, roundabouts), [b.cell for b in city])
    streets = plan_streets(network, {b.cell: b.ring for b in city}, water, terrain_seed, scale)
    plants, benches = list(streets["plants"]), list(streets["benches"])
    pieces = [tuple(map(tuple, s["polygon"])) for s in streets["streets"]]
    pieces += [tuple(map(tuple, x["polygon"])) for x in streets["intersections"]]
    pieces += [part for b in city for part in network.faces[b.cell]]
    # A grid block next to a roundabout loses a corner, and is then cut into lots.
    square = {b.cell: grid and all(as_rect(p) for p in network.faces[b.cell]) for b in city}
    if all(as_rect(p) for p in pieces):
        # The grid's streets, intersections and blocks are rectangles: the countryside is
        # the slab minus them.
        ground = [bbox(p) for p in pieces]
        apron = []
    else:
        # Any other city is cut out of its bounding box, and grass fills the rest of it.
        box = bbox([p for piece in pieces for p in piece])
        ground = [box]
        apron = city_apron(pieces, box)
    site = _site(ground, water)
    site["apron"] = [[list(p) for p in a] for a in apron]
    rays = None
    if traits["layout"] == "radial":
        # A radial city's rays carry on out into the countryside.
        rays = {n.id: n.point for n in network.nodes if n.id.startswith("x_o")}
    country_roads = plan_country_roads(tuple(site["rect"]), streets["intersections"], ground,
                                       water, terrain_seed, pieces, rays)  # fmt: skip
    roads = [b for r in country_roads for b in road_boxes(r)]
    style = STYLES[traits["style"]]
    railway = (plan_railway(tuple(site["rect"]), ground, water, terrain_seed, roads)
               if style.modern and traits["slopes"] != "smooth" else None)  # fmt: skip
    if railway:
        # A level crossing is square to the tracks: a slanting road that would cross them
        # is not built. No car waits on a level crossing or its ramps.
        bed = rect_polygon(tuple(railway["rect"]))
        country_roads = [r for r in country_roads if r["axis"] or not polygons_overlap(
            tuple(map(tuple, r["polygon"])), bed)]  # fmt: skip
        roads = [b for r in country_roads for b in road_boxes(r)]
        x0, y0, x1, y1 = railway["rect"]
        crossing = (x0 - 5_000, y0 - 5_000, x1 + 5_000, y1 + 5_000)
        for road in country_roads:
            road["vehicles"] = [
                v for v in road["vehicles"] if not overlaps(vehicle_footprint(v), crossing)
            ]
    rails = [tuple(railway[k]) for k in ("rect", "station", "platform")
             if railway and railway[k]] + roads  # fmt: skip
    city_box = bbox([p for r in ground for p in rect_polygon(r)])
    walls, moat, aqueduct, tombs = [], [], None, []
    built_up = len(city) >= style.walls_min_blocks
    if style.walls and built_up and Stream(root, "walls").chance(*style.walls_chance):
        blocked = [tuple(r) for r in site["water"]]
        if water.river:
            # No wall across the river: leave it a gap where it flows.
            blocked += [tuple(r) for r in _river_gaps(water.river, city_box)]
        walls = plan_walls(city_box, tuple(site["rect"]), roads, water, blocked)
        rails += [tuple(w) for w in walls]
    # No water stands level round a hillside town, and no aqueduct crosses it.
    if style.moat and traits["slopes"] != "smooth":
        moat = plan_moat(walls, city_box, [tuple(r) for r in site["water"] + site["promenade"]])
        rails += [tuple(m) for m in moat]
    if style.rome:
        if traits["slopes"] != "smooth":
            aqueduct = plan_aqueduct(city_box, tuple(site["rect"]), rails, water, root)
        if aqueduct:
            rails.append(tuple(aqueduct["rect"]))
        tombs = plan_tombs(country_roads, tuple(site["rect"]), city_box,
                           rails + [tuple(r) for r in site["water"]], water, root)  # fmt: skip
        rails += [(x - 2_500, y - 2_500, x + 2_500, y + 2_500) for x, y, _ in tombs]
    farmland = plan_farmland(site["fill"] if style.farmland else [], ground + rails, water,
                             terrain_seed, style.farmland_counts)  # fmt: skip
    farms = [tuple(r[:4]) for k in ("fields", "orchards", "woods") for r in farmland[k]]
    farms += [tuple(p["rect"]) for p in farmland["pastures"]]

    # Landmarks: a major one on a block, countryside ones, and always at least one.
    sites = None
    if not all(square.values()):
        sites = {b.index: (inscribed_rect(largest(network.faces[b.cell]), square=True),
                           network.faces[b.cell]) for b in city}  # fmt: skip
    major = choose_major(root, city, water, scale, sites, style.major_landmarks or MAJOR,
                         style.always_major)  # fmt: skip
    landmarks = choose_minor(root, site["fill"], water, major is not None, scale, rails + farms,
                             style.minor_landmarks, style.minor_count or MINOR_COUNT)  # fmt: skip
    if major is None and (not landmarks or style.always_major):
        major = fallback_major(root, city, sites, style.major_landmarks or MAJOR)
    if major:
        landmarks.insert(0, major)
        dressing_plants, dressing_benches = plaza_dressing(major, Stream(root, "plaza"))

        # A fallback landmark may stand on a block the river crosses: keep off its banks.
        def dry(item, river=water.river):
            return not (river and point_near(river, (item[0], item[1]), BANK_MM))

        plants += [p for p in dressing_plants if dry(p)]
        benches += [b for b in dressing_benches if dry(b)]

    cliff = cliff_height(terrain_seed) if traits["cliffs"] else None
    building_scale = min(MAX_SCALE, scale + style.scale_bonus)
    # Half the solarpunk cities are dense: towers and taller condominiums nearly everywhere.
    dense = (style.solar or style.asian) and Stream(root, "solar-density").chance(*DENSE_CHANCE)
    # On a hillside the houses at its foot stay low, and the towers rise at its top.
    boxes = {b.index: b.rect if square[b.cell] else bbox(
             [p for part in network.faces[b.cell] for p in part]) for b in city}  # fmt: skip
    centres = {k: ((r[0] + r[2]) // 2, (r[1] + r[3]) // 2) for k, r in boxes.items()}
    low, high = skyline(traits["slopes"], centres, water, cliff, terrain_seed)
    massif = None
    tower = None  # what a massif's top is built up with
    if style.modern and not style.farm:
        drawn = style.asian or style.solar or style.futuristic
        tower = "office" if drawn else "skyscraper"
    if traits["slopes"] == "rocky":
        side = camera_side(water, cliff, terrain_seed)
        canal = [tuple(r) for r in water.rects]
        free = [(b, [rect_polygon(b.rect)] if square[b.cell] else network.faces[b.cell],
                 not (major and b.index == major["block"])
                 and not any(overlaps(boxes[b.index], r) for r in canal)
                 and not (water.river and any(polygon_near(water.river, p, BANK_MM)
                                              for p in network.faces[b.cell])))
                for b in city]  # fmt: skip
        massif = choose_massif(free, streets["streets"], streets["intersections"], side,
                               massif_spot(water, cliff, terrain_seed), terrain_seed)  # fmt: skip
        low = in_front(centres, massif, side)
    mountain, summit_plants = None, []
    if massif:
        mountain, summit_plants = plan_massif(massif, terrain_seed,
                                              len(traits["palette"]["walls"]))  # fmt: skip
        # An elevated railway keeps the streets it may run over open.
        if (len(massif["blocks"]) == 1 and massif["shape"] == "mesa"
                and not style.elevated):  # fmt: skip
            rock = massif["parts"][massif["blocks"][0]]["rock"]
            mountain["gallery"] = plan_gallery(mountain, rock, streets["streets"], side)
    entries = []
    for block in city:
        if massif and block.index in massif["blocks"]:
            before = massif["parts"][block.index]["before"]
            if before:
                # Low houses on the front of the block, never a park.
                before, more_plants, more_benches = plan_block(
                    block, traits["architecture"], traits["palette"], False, None, -1,
                    [before], traits["layout"], (0, 1))  # fmt: skip
                plants += more_plants
                benches += more_benches
            entries.append(plan_massif_block(massif, block, traits["architecture"],
                                             traits["palette"], MAX_SCALE, tower,
                                             before, mountain))  # fmt: skip
            continue
        is_landmark = major is not None and block.index == major["block"]
        entry, block_plants, block_benches = plan_block(
            block,
            traits["architecture"],
            traits["palette"],
            is_landmark,
            water.river,
            -1 if block.index in low else building_scale,
            None if square[block.cell] else network.faces[block.cell],
            traits["layout"],
            DENSE_PARKS if dense else style.parks,
        )
        if traits["slopes"] != "flat":
            block_plants, block_benches = open_hillsides(
                entry, block_plants, block_benches, traits["slopes"], water, cliff, terrain_seed
            )
        entries.append(entry)
        plants += block_plants
        benches += block_benches
    if style.slums:
        favela_blocks(entries, root)
        favelas = [tuple(map(tuple, part)) for e in entries if e["kind"] == "favela"
                   for part in e["polygons"]]  # fmt: skip
        benches = [b for b in benches
                   if not any(contains_point(f, (b[0], b[1])) for f in favelas)]  # fmt: skip
    if style.metropolis:
        dress_metropolis(entries, root, len(catalogue()["paints"]), low)
    if style.ruins:
        dress_ruins(entries, root, len(traits["palette"]["walls"]))
    rocks = []
    if style.asian:
        dress_asian(entries, root, len(traits["palette"]["walls"]), water.river, dense)
        rocks = raise_mountains(entries, root, water.river)
        rocks += [rect_polygon(r) for r in park_hamlets(entries, root, water.river, dense)]

        def off_rock(item):
            return not any(contains_point(r, (item[0], item[1])) for r in rocks)

        plants = [p for p in plants if off_rock(p)]
        benches = [b for b in benches if off_rock(b)]
    if style.futuristic:
        dress_futuristic(entries, root, len(traits["palette"]["walls"]), scale, low)
    if style.solar:
        dress_solar(entries, root, len(traits["palette"]["walls"]), scale, dense, low)
    if style.rome or style.medieval or style.farm or style.solar or style.futuristic or (
            style.ruins or style.asian):  # fmt: skip
        if style.rome:
            dress_rome(entries, root, len(traits["palette"]["walls"]), water.river)
        elif style.medieval:
            dress_medieval(entries, root, len(traits["palette"]["walls"]), water.river)
        elif style.farm:
            dress_farm(entries, root, len(traits["palette"]["walls"]))
        # Buildings now fill their lots: no tree stays where a house stands.
        houses = [tuple(lot["building"]["tiers"][0]["rect"]) for e in entries
                  for lot in e["lots"] if lot["use"] == "build"
                  and any(lot["building"].get(k)
                          for k in ("roman", "medieval", "farm", "solar", "futur", "ruin",
                                    "asian"))
                  and lot["building"]["frame"] == {"origin": [0, 0], "heading": 0}]  # fmt: skip

        def free(item, m=1_500):
            return not any(r[0] - m <= item[0] <= r[2] + m and r[1] - m <= item[1] <= r[3] + m
                           for r in houses)  # fmt: skip

        plants = [p for p in plants if free(p)]
        benches = [b for b in benches if free(b)]
    tunnels = []
    if mountain:
        tunnels = [tuple(map(tuple, p)) for _, _, p in mountain["over"]]
        if mountain["gallery"]:
            tunnels.append(tunnel_polygon(mountain["gallery"], 600))

    def open_air(item) -> bool:
        return not any(contains_point(t, (item[0], item[1])) for t in tunnels)

    plants = [p for p in plants if open_air(p)]
    plants += summit_plants
    benches = [b for b in benches if open_air(b)]
    streets["lamps"] = [p for p in streets["lamps"] if open_air(p)]
    stretch(entries, root, style.stretch, low)
    raise_towers(entries, high)
    if style.slums:
        mark_megablocks(entries, root)
    holograms = dress_neon(entries, root, len(traits["palette"]["accents"])) if style.neon else []
    plants += farmland["plants"]
    if style.town_trees < 100:
        # Few trees in the town itself: keep a share of them, the same ones every time.
        x0, y0, x1, y1 = city_box
        plants = [p for p in plants if not (x0 <= p[0] <= x1 and y0 <= p[1] <= y1)
                  or (p[0] // 1_000 * 7 + p[1] // 1_000) % 100 < style.town_trees]  # fmt: skip
    plants += _meadow(site["fill"], landmarks, water, terrain_seed, rails + farms, apron,
                      style.forest)  # fmt: skip

    # Water life first (its jetties block the promenade), then street furniture, all
    # clear of lamps, plants, benches and each other.
    clearance = obstacles(streets["lamps"], plants, benches)
    taken = ground + [tuple(lm["rect"]) for lm in landmarks] + rails + farms
    shanties = []
    if style.slums:
        shanties = ring_favelas(site, city_box, taken, water, root)
        taken += [tuple(s[:4]) for s in shanties]
    water_life = plan_water_life(water, site, streets["streets"], streets["intersections"],
                                 entries, landmarks, taken, clearance, terrain_seed,
                                 ([tuple(railway["rect"])] if railway and railway["bridges"]
                                  else []) + [b for r in country_roads if r["bridges"]
                                              for b in road_boxes(r)],
                                 style.port, cliff, len(traits["palette"]["walls"]))  # fmt: skip
    piers = [tuple(r) for r in water_life["jetties"]]
    water_torii = []
    if style.asian:
        water_torii = plan_water_torii(water, tuple(site["rect"]), streets["streets"],
                                       water_life, root)  # fmt: skip
    sewers = {"manholes": [], "outfalls": []}
    if style.sewers:
        avoid = [tuple(map(tuple, s["polygon"])) for s in streets["streets"]]
        avoid += [tuple(map(tuple, x["polygon"])) for x in streets["intersections"]]
        avoid += [rect_polygon(tuple(r)) for r in piers]
        avoid += [rect_polygon(tuple(lm["rect"])) for lm in landmarks if lm["block"] is None]
        if water_life["port"]:
            avoid.append(rect_polygon(tuple(water_life["port"]["quay"])))
        sewers = plan_sewers(streets["streets"], water, site, avoid, root)
        if cliff:
            sewers["outfalls"] = []
    piers += [tuple(lm["rect"]) for lm in landmarks if lm["kind"] == "lighthouse"]
    furniture = plan_furniture(streets["streets"], streets["intersections"], entries,
                               site["promenade"], water, clearance, piers, terrain_seed,
                               len(traits["palette"]["accents"]))  # fmt: skip
    furniture = {k: [i for i in items if open_air(i)] for k, items in furniture.items()}
    vehicles = streets["vehicles"] + [v for r in country_roads for v in r["vehicles"]]
    if not style.modern:
        # Market stalls and planters stay; a third of the traffic, drawn as carts.
        for key in ("traffic_lights", "bus_stops", "hydrants", "kiosks", "bicycles"):
            furniture[key] = []
        vehicles = vehicles[::3]
    vehicles = [] if style.ruins else vehicles[:: style.vehicle_every]
    # Hills in the countryside, flat wherever something stands or water flows.
    flat = taken + [tuple(r) for r in site["water"] + site["promenade"]] + piers
    flat = [r for r in flat if r not in [tuple(w) for w in farmland["woods"]]]
    if water_life["port"]:
        flat.append(tuple(water_life["port"]["quay"]))
    peak = peak_corner(traits["slopes"], water, cliff, terrain_seed)
    site["relief"] = plan_relief(tuple(site["rect"]), flat, water.river, terrain_seed,
                                 style.mountains, peak)  # fmt: skip
    site["elevation"] = None
    outcrops = []
    if traits["slopes"] != "flat":
        # The railway, an aqueduct, a moat and countryside landmarks need level ground.
        works = [tuple(railway[k]) for k in ("rect", "station", "platform")
                 if railway and railway[k]]  # fmt: skip
        works += [tuple(m) for m in moat]
        if traits["slopes"] == "rocky":
            works += [tuple(r[:4]) for r in farmland["fields"]]
        works += [tuple(lm["rect"]) for lm in landmarks
                  if lm["block"] is None and lm["kind"] != "lighthouse"]  # fmt: skip
        if aqueduct:
            works.append(tuple(aqueduct["rect"]))
        if massif and len(massif["blocks"]) > 1:
            works.append(bbox([p for polygon in massif["full"].values() for p in polygon]))
        site["elevation"] = plan_elevation(
            traits["slopes"], water, site, streets["streets"], streets["intersections"],
            entries, works, terrain_seed, cliff,
        )  # fmt: skip
        if traits["slopes"] == "rocky":
            outcrops = plan_outcrops(site, flat, entries, benches, water, terrain_seed)
            plants = [p for p in plants if all(
                (p[0] - x) ** 2 + (p[1] - y) ** 2 > (r + 1_000) ** 2
                for x, y, r, _ in outcrops)]  # fmt: skip
    set_bases(site["elevation"], entries, landmarks, water, mountain)
    if mountain:
        mountain["features"], pines, avoid = plan_alpine(
            mountain, massif, entries, traits["style"], traits["season"], streets["streets"],
            streets["intersections"], landmarks, site["elevation"], side,
            {h["lot"] for h in holograms}, plan_variants(terrain_seed), terrain_seed,
        )  # fmt: skip
        # A sight may have taken the place of a building that wore a hologram.
        built = {lot["id"] for e in entries for lot in e["lots"] if lot["use"] == "build"}
        holograms = [h for h in holograms if h["lot"] in built]
        plants = [p for p in plants if all(
            (p[0] - x) ** 2 + (p[1] - y) ** 2 >= r * r for x, y, r in avoid)]  # fmt: skip
        # A ledge may end at a pavement: its pines keep off what stands there.
        placed = [i for items in (streets["lamps"], benches, *furniture.values()) for i in items]
        plants += [p for p in pines if all(
            abs(p[0] - i[0]) + abs(p[1] - i[1]) >= 6_000 for i in placed)]  # fmt: skip
    peaks = {"pillars": [], "cliff_houses": []}
    if style.asian:
        peaks = plan_peaks(site["relief"], tuple(site["rect"]), root)
        # No tree grows inside a pillar or a cliff house.
        rocks = [(x, y, r + 1_500) for x, y, r, _ in peaks["pillars"]]
        rocks += [(x, y, 5_000) for x, y, *_ in peaks["cliff_houses"]]

        def clear(p):
            return all((p[0] - x) ** 2 + (p[1] - y) ** 2 > r * r for x, y, r in rocks)

        plants = [p for p in plants if clear(p)]

    if not style.trees:
        plants = []
    corporate = plan_corporate(entries, holograms, root) if style.corporate else []
    level = [e for e in entries if e["kind"] != "massif"]
    skybridges = plan_skybridges(level, root) if style.skybridges else []
    raise_attached(entries, holograms, corporate, skybridges)
    bored = {t["street"] for t in mountain["tunnels"]} if mountain else set()
    return {
        "plan_version": PLAN_VERSION,
        "algorithm": ALGORITHM,
        "units": "mm",
        "root": root.hex(),
        "source": source,
        "leaf_count": len(leaves),
        "group_size": group_size(len(leaves)),
        "scale": scale,
        "terrain_seed": terrain_seed.hex(),
        "traits": traits,
        "grid": {
            "block": BLOCK_MM,
            "street": STREET_MM,
            "sidewalk": SIDEWALK_MM,
            "pitch": PITCH_MM,
            "quay": QUAY_MM,
            "promenade": PROMENADE_MM,
            "profiles": PROFILES,
        },  # fmt: skip
        "water": {
            "kind": water.kind,
            "line": list(water.line) if water.line else None,
            "side": water.side,
            "rects": [list(r) for r in water.rects],
            "river": {
                "flow": water.river.flow,
                "closed": water.river.closed,
                "width": water.river.width,
                "bends": water.river.bends,
                "bank": BANK_MM,
                "points": [list(p) for p in water.river.points],
            }
            if water.river
            else None,
        },
        "site": site,
        "lighting": lighting(traits["time_of_day"], style.lit_percent),
        "streets": streets["streets"],
        "intersections": streets["intersections"],
        "blocks": entries,
        "landmarks": landmarks,
        "holograms": holograms,
        "favelas": shanties,
        "dense": dense,
        "walls": walls,
        "moat": moat,
        "aqueduct": aqueduct,
        "tombs": tombs,
        "peaks": peaks,
        "massif": mountain,
        "outcrops": outcrops,
        "water_torii": water_torii,
        "corporate": corporate,
        "sewers": sewers,
        "skybridges": skybridges,
        "elevated": plan_elevated(
            [s for s in streets["streets"] if s["id"] not in bored],
            streets["intersections"],
            streets["lamps"],
            root,
        )
        if style.elevated
        else None,
        "plants": {"variants": plan_variants(terrain_seed), "items": plants},
        "benches": benches,
        "lamps": streets["lamps"],
        "vehicles": {
            **catalogue(),
            "items": vehicles,
        },
        "furniture": furniture,
        "countryside": {
            "roads": [{k: v for k, v in r.items() if k != "vehicles"} for r in country_roads],
            "railway": railway,
            "fields": farmland["fields"],
            "pastures": farmland["pastures"],
            "orchards": farmland["orchards"],
            "woods": farmland["woods"],
        },
        "water_life": water_life,
    }


def _reject_floats(value: Any, path: str = "$") -> None:
    if isinstance(value, float):
        raise TypeError(f"floats are not allowed in a plan ({path} = {value!r})")
    if isinstance(value, dict):
        for key, item in value.items():
            _reject_floats(item, f"{path}.{key}")
    elif isinstance(value, list):
        for index, item in enumerate(value):
            _reject_floats(item, f"{path}[{index}]")


def canonical_json(plan: dict[str, Any]) -> bytes:
    """Sorted keys, no whitespace, ASCII only: the bytes the plan hash is taken over."""
    _reject_floats(plan)
    return json.dumps(plan, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode(
        "ascii"
    )


def plan_hash(plan: dict[str, Any]) -> str:
    return sha256(canonical_json(plan)).hexdigest()
