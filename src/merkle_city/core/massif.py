"""A mountain inside a rocky city (docs/plan-format.md, "Massif").

The back of a town block, a whole block, or two to four neighbours with the streets between
them are a massif of living rock. A road climbs its face towards the camera in hairpins, on
ledges cut one above the other, with houses set into the cliffs between them; towers stand
on its flat top. The streets it covers run through it in tunnels; beside a small one a
street runs through a rock gallery.

Most are no plain blocks of rock: lines cut the blocks back at odd angles to the mountain's
body, and on what is left, its `flank`, the rock spreads out to a ragged foot (in Blender) and
needles stand, by its `shape`.

Everything is laid out in a frame whose x runs along the face and whose y goes into the
mountain; every block and street under it is then cut along the same lines. Heights are
above the block's level (`massif["base"]`).
"""

from typing import Any

from merkle_city.core.buildings import plan_building
from merkle_city.core.clearance import heading_of, unit_micro
from merkle_city.core.geometry import area
from merkle_city.core.greenery import tree
from merkle_city.core.layout import Block
from merkle_city.core.lots import _slice, cut, fit, from_frame, to_frame
from merkle_city.core.poly import (
    area2,
    bbox,
    contains_point,
    length,
    point_along,
    point_near_polygon,
    polyline_length,
    segment_point_at_most,
    strip_polygon,
)
from merkle_city.core.rng import Stream

MIN_BLOCKS = 4
"""A smaller city keeps its houses."""
LEDGE_MM = 6_400
"""Depth of a ledge: the road, and room for a house against the cliff behind it."""
ROAD_MM = 4_200
ROAD_IN_MM = 2_500
"""The road's middle from the ledge's outer edge."""
TURN_MM = 7_000
"""Level ground at both ends of a ledge, where the road turns back."""
LEGS = (3, 5)
HALF_LEGS = 2
HALF_TOP_MM = 11_000
"""A massif on the back of a block: two ledges and a narrow top."""
SIZES = ((0, 20), (1, 25), (2, 30), (3, 10), (4, 15))
"""How many blocks it covers (0: the back of one), with weights; at most half the city."""
SHAPES = (("mesa", 12), ("crags", 32), ("slopes", 28), ("needles", 28))
"""What the mountain looks like, with weights: sheer on the blocks' edges, or cut back to an
irregular body with ribs and gullies, a wide foot, or needles of rock around it."""
INSET_MM = {"crags": (7_000, 20_000), "slopes": (10_000, 22_000), "needles": (9_000, 23_000)}
"""How far the lines cut into a block, seen square to them, where the road allows it."""
TRIM_LINES = 9
TRIM_DEGREES = 15
TRIMS = (1_000, 600, 350)
"""Shares (thousandths) of the insets tried, before the mountain stays sheer."""
MIN_BODY_PERMILLE = 450
SIDE_PERMILLE = (40, 110)
"""How much shorter the road's ledges are at each end, to leave a flank beside them."""
MOUTH_INSET_MM = (3_000, 10_000)
"""How far a tunnel's mouth, and the rock beside it, stand back from the end of its street."""
MOUTH_DEGREES = 12
STAGGER_MM = (7_000, 14_000)
STAGGER_PERMILLE = {"crags": (0, 1_150), "slopes": (250, 850), "needles": (0, 1_300)}
"""Beyond the road's bends the ledges break into steps this long, raised by a share of the
climb of a ledge."""
PEAKS = {"crags": ((4, 5), (450, 850)), "slopes": ((2, 5), (250, 450)),
         "needles": ((3, 5), (500, 1_000))}  # fmt: skip
"""The chance that the back of a block's top is a peak, and its height as a share of its
width."""
PEAK_MM = (5_000, 13_000)
"""Its radius."""
NEEDLES = {"crags": 8, "slopes": 4, "needles": 40}
"""Tries for a needle, a block."""
NEEDLE_RADIUS_MM = (1_800, 3_800)
NEEDLE_PERMILLE = {"crags": (200, 550), "slopes": (120, 300), "needles": (350, 1_150)}
"""Heights of the needles, as shares of the mountain's; low ones before its face."""
FRONT_NEEDLE_PERMILLE = 220
APPROACH_MM = 4_200
"""Room the road needs on its way in over the flank, either side of its middle."""
HEADROOM_MM = 9_500
"""Rock over a street stands at least this high, or not at all."""
APRON_MM = 12_000
"""A block of the massif starts at most this far before its first ledge."""
MOUTH_MM = 5_600
"""Half the width a tunnel's mouth needs."""
GRADE = 380
"""Climb of the road (thousandths)."""
MAX_RISE_MM = 15_000
MIN_RUN_MM = 18_000
MIN_HEIGHT_MM = 20_000
MAX_HEIGHT_MM = LEGS[1] * MAX_RISE_MM
TOP_MM = 14_000
"""The flat top is at least this deep, behind an esplanade."""
ESPLANADE_MM = 4_000
FACE_MM = 14_000
"""Shortest street edge the face may run along."""
TRY_DEGREES = 15
FACING_PERMILLE = 350
"""How squarely (cosine) the face must look at the camera."""
TOWER_LOT_MM = 21_000
HOUSE_WIDTH_MM = (4_600, 6_400)
HOUSE_FLOOR_MM = 2_900
HOUSE_ROOM_MM = 4_600
"""A cliff this much taller than its ledge has room for a house."""
TUNNEL_MM = 24_000
TUNNEL_ENDS_MM = 9_000
"""Open street at both ends of a gallery."""
TUNNEL_KINDS = ("street", "lane")
HALF_STREET_MM = 8_000
SHADOW_MM = 70_000
"""Blocks before the massif within this of its line to the camera stay low."""


def _cut_at(polygon, frame, axis: str, value: int):
    """The polygon cut by the frame's line x = value or y = value: (below, above)."""
    origin, heading = frame
    c, s = unit_micro(heading)
    m = from_frame(origin, heading, (value, 0) if axis == "x" else (0, value))
    if axis == "y":
        found = cut(polygon, m, (c, s))
        return (found[1], found[0]) if found else None
    return cut(polygon, m, (-s, c))


def _split(polygon, frame, axis: str, value: int, step: int = 13):
    """`_cut_at`, moving the line by a few millimetres off the polygon's own corners."""
    for k in range(6):
        found = _cut_at(polygon, frame, axis, value + k * step)
        if found:
            return found
    return None


class _Unfit(Exception):
    """A piece the massif's lines cut in more than two."""


def _halves(polygon, frame, axis: str, value: int) -> tuple:
    """The polygon's parts below and above a line of the frame, None where there is none."""
    k = 0 if axis == "x" else 1
    along = [to_frame(*frame, p)[k] for p in polygon]
    if value <= min(along) + 80:
        return None, polygon
    if value >= max(along) - 80:
        return polygon, None
    found = _split(polygon, frame, axis, value)
    if found is None:
        raise _Unfit
    return found


def _trim(polygon, fixed: list, s: Stream, shape: str, share: int) -> list[tuple]:
    """Lines `(point, direction)` that cut an irregular body out of a block, each with the
    body on its left. The `fixed` corners, beside the streets it covers, stay on it."""
    lines, whole = [], area2(polygon)
    start = s.fork("start").below(360)
    for k in range(TRIM_LINES):
        t = s.fork(f"line{k}")
        out = (start + 360 * k // TRIM_LINES + t.between(-TRIM_DEGREES, TRIM_DEGREES)) % 360
        c, n = unit_micro(out)
        reach = max(p[0] * c + p[1] * n for p in polygon) // 1_000_000
        inset = t.fork("inset").between(*INSET_MM[shape]) * share // 1_000
        while inset >= 700:
            at = max([reach - inset, *((p[0] * c + p[1] * n) // 1_000_000 + 200 for p in fixed)])
            line = ((at * c // 1_000_000, at * n // 1_000_000), (-n, c))
            left = cut(polygon, *line) if reach - at >= 700 else None
            if left and area2(left[0]) * 1_000 >= whole * MIN_BODY_PERMILLE:
                lines.append(line)
                polygon = left[0]
                break
            inset = inset * 6 // 10
    return lines


def _set_back(group: dict[str, Any], road: list, home: int, s: Stream,
              share: int) -> tuple[dict[int, list], list]:  # fmt: skip
    """The lines that move the ends of the covered streets, with the blocks beside them, back
    into the mountain: by block, and the streets and intersections cut by them."""
    lines: dict[int, list] = {k: [] for k in group["blocks"]}
    covered = []
    for street, polygon in zip(group["streets"], group["covered"], strict=False):
        points = [tuple(p) for p in street["points"]]
        beside = [k for k, p in group["blocks"].items() if set(p) & set(polygon)]
        for name, end, back in (("a", points[0], points[1]), ("b", points[-1], points[-2])):
            t = s.fork(f"mouth/{street['id']}/{name}")
            run = length(end, back)
            ahead = tuple(end[i] + (end[i] - back[i]) * 1_000 // run for i in (0, 1))
            if any(contains_point(p, ahead) for p in group["covered"] if p is not polygon):
                continue
            out = heading_of(end[0] - back[0], end[1] - back[1])
            c, n = unit_micro((out + t.between(-MOUTH_DEGREES, MOUTH_DEGREES)) % 360)
            at = (end[0] * c + end[1] * n) // 1_000_000
            at -= t.fork("inset").between(*MOUTH_INSET_MM) * share // 1_000
            if home in beside:
                at = max([at, *((p[0] * c + p[1] * n) // 1_000_000 + 200 for p in road)])
            line = ((at * c // 1_000_000, at * n // 1_000_000), (-n, c))
            found = cut(polygon, *line)
            if found and area2(found[0]) > area2(polygon) // 2:
                polygon = found[0]
                for k in beside:
                    lines[k].append(line)
        covered.append(polygon)
    return lines, covered + group["covered"][len(covered) :]


def _body(polygon, lines: list[tuple]) -> tuple[Any, list]:
    """The polygon's part left of every line, and the pieces cut off."""
    flank = []
    for m, u in lines:
        found = cut(polygon, m, u)
        if found:
            polygon = found[0]
            flank.append(found[1])
    return polygon, flank


def _survey(road_block, polygons: list, camera: tuple[int, int], half: bool) -> list[tuple]:
    """The faces a massif over `polygons` can have with its road on `road_block`, the best
    first: `(height, straight, heading, origin, front, legs, left, right)`, the last two
    being the ends of the road's ledges along the face."""
    found = []
    norm2 = camera[0] ** 2 + camera[1] ** 2
    edges = [(heading_of(b[0] - a[0], b[1] - a[1]), a) for a, b in
             zip(road_block, [*road_block[1:], road_block[0]], strict=True)
             if length(a, b) >= FACE_MM]  # fmt: skip
    # Along its straight edges first, then any way that fits.
    tries = [(1, heading, a) for heading, a in edges]
    tries += [(0, heading, road_block[0]) for heading in range(0, 360, TRY_DEGREES)]
    for straight, heading, a in tries:
        c, s = unit_micro(heading)
        # The face looks to the right of a counter-clockwise edge.
        dot = (s * camera[0] - c * camera[1]) // 1_000
        if dot <= 0 or dot * dot < FACING_PERMILLE**2 * norm2:
            continue
        local = [to_frame(a, heading, p) for p in road_block]
        y0, y1 = min(p[1] for p in local), max(p[1] for p in local)
        widths = {y: _slice(local, y) for y in range(y0, y1 + 1, 500)}
        wide = {y: w[1] - w[0] if w else 0 for y, w in widths.items()}
        enough = max(MIN_RUN_MM + 2 * TURN_MM, max(wide.values()) * 6 // 10)
        front = next((y for y in sorted(wide) if wide[y] >= enough), None)
        if front is None:
            continue
        deep = [y for y in wide if wide[y] >= TOWER_LOT_MM]
        end = max(deep, default=front)
        if len(polygons) > 1:
            reach = [[to_frame(a, heading, p)[1] for p in polygon] for polygon in polygons]
            if min(map(min, reach)) < front - APRON_MM:
                continue  # another of its blocks would stand before the face
            end = max(end, max(map(max, reach)))
        choices = range(min(LEGS[1], (end - front - TOP_MM - ESPLANADE_MM) // LEDGE_MM),
                        LEGS[0] - 1, -1)  # fmt: skip
        if half:
            front, choices = end - HALF_LEGS * LEDGE_MM - ESPLANADE_MM - HALF_TOP_MM, (HALF_LEGS,)
            if front < y0 + HALF_TOP_MM:
                continue  # no room for houses before it
        for legs in choices:
            last = front + legs * LEDGE_MM + ESPLANADE_MM
            band = [w for y, w in widths.items() if front <= y <= last]
            if any(w is None for w in band):
                continue
            left, right = max(w[0] for w in band), min(w[1] for w in band)
            rise = min(MAX_RISE_MM, (right - left - 2 * TURN_MM) * GRADE // 1_000)
            if right - left < MIN_RUN_MM + 2 * TURN_MM or legs * rise < MIN_HEIGHT_MM:
                continue
            found.append((legs * rise, straight, heading, a, front, legs, left, right))
            break
    return sorted(found, reverse=True)


def _carve(group: dict[str, Any], face: tuple) -> dict[str, Any] | None:
    """Every piece of the group cut into ledges: `ledges` on its blocks and `over` its
    streets `[z0, z1, polygon]`, and the `rock`, `top` and (of a half) `before` it of each
    block. None when a street would run into the rock."""
    height, _, heading, origin, front, legs, left, right = face
    frame, rise = (origin, heading), height // legs
    ua, ub = left + TURN_MM, right - TURN_MM
    flip, lines = group["flip"], group["lines"]

    # The steps beyond the bends: how far out each starts, and how high it is raised.
    steps, rough = {}, group["rough"]
    for side in "we" if rough else "":
        t = rough.fork(f"steps/{side}")
        steps[side] = [(1_200, 0)]
        for n in range(1, 14):
            steps[side].append((steps[side][-1][0] + t.fork(f"run{n}").between(*STAGGER_MM), n))

    def beyond(strip, k: int, z: int, side: str, street: bool) -> list:
        """The level end of a ledge, broken into steps past the road's bend; in one piece over
        a street, whose mouth would not bear a step."""
        found = []
        if strip and street and rough:
            xs = [to_frame(*frame, p)[0] for p in strip]
            clear = left - max(xs) if side == "w" else min(xs) - right
            if clear >= steps[side][0][0]:
                share = rough.fork(f"rise/{side}{k}").between(*STAGGER_PERMILLE[group["shape"]])
                z = min(z + rise * share // 1_000, height)
            return [[z, z, strip]]
        for far, n in steps.get(side, ()):
            if not strip:
                break
            if side == "w":
                strip, piece = _halves(strip, frame, "x", left - far)
            else:
                piece, strip = _halves(strip, frame, "x", right + far)
            if piece:
                share = rough.fork(f"rise/{side}{k}/{n}").between(*STAGGER_PERMILLE[group["shape"]])
                # The road comes in level at the side of a massif on the back of a block.
                way_in = group["half"] and k == 0 and side == ("e" if flip else "w")
                up = min(z + rise * share // 1_000, height) if n and not way_in else z
                found.append([up, up, piece])
        return found + ([[z, z, strip]] if strip else [])

    def ledges_of(polygon, street: bool = False) -> tuple[list, Any, Any, Any]:
        """The ledges, and the piece's parts before the massif, below its top and on it."""
        found = []
        rock, top = _halves(polygon, frame, "y", front + legs * LEDGE_MM + ESPLANADE_MM)
        before, rest = _halves(rock, frame, "y", front) if rock else (None, None)
        if before:
            # A curved street leaves a strip of scree before the first ledge.
            found.append([0, 0, before])
        for k in range(legs):
            if not rest:
                break
            strip, rest = _halves(rest, frame, "y", front + (k + 1) * LEDGE_MM)
            climbs = (k % 2 == 0) != flip
            z0, z1 = (k * rise, (k + 1) * rise) if climbs else ((k + 1) * rise, k * rise)
            west, strip = _halves(strip, frame, "x", ua) if strip else (None, None)
            middle, east = _halves(strip, frame, "x", ub) if strip else (None, None)
            found += beyond(west, k, z0, "w", street)
            if middle:
                found.append([z0, z1, middle])
            found += beyond(east, k, z1, "e", street)
        if rest:
            found.append([height, height, rest])
        return found, before, rock, top

    try:
        ledges, over, parts = [], [], {}
        for index, polygon in group["full"].items():
            houses = None
            if group["half"]:
                houses, polygon = _halves(polygon, frame, "y", front)
            body, flank = _body(polygon, lines[index])
            found, _, rock, top = ledges_of(body)
            ledges += found
            parts[index] = {"rock": rock, "top": top, "before": houses, "flank": flank}
        for polygon in group["covered"]:
            found, _, _, top = ledges_of(polygon, True)
            if top:
                found.append([height, height, top])
            for z0, z1, piece in found:
                _, y = to_frame(*frame, _middle(piece))
                if y < front + LEDGE_MM and z0 == z1 < HEADROOM_MM:
                    continue  # an open street before the rock
                if min(z0, z1) < HEADROOM_MM:
                    return None
                over.append([z0, z1, piece])
    except _Unfit:
        return None
    solid = [p for z0, z1, p in ledges + over if max(z0, z1)]
    solid += [p["top"] for p in parts.values() if p["top"]]
    tunnels = []
    for street in group["streets"]:
        tunnel = _bore(street, over, solid)
        if tunnel is None:
            return None
        tunnels.append(tunnel)
    return {"ledges": ledges, "over": over, "parts": parts, "tunnels": tunnels}


def _middle(polygon) -> tuple[int, int]:
    n = len(polygon)
    return sum(p[0] for p in polygon) // n, sum(p[1] for p in polygon) // n


def _bore(street: dict[str, Any], over: list, solid: list) -> dict[str, Any] | None:
    """A street's tunnel: the centre line under the rock, and the edges of the rock where it
    comes out."""
    line = [tuple(p) for p in street["points"]]
    body = [tuple(p) for p in street["polygon"]]
    total = polyline_length(line)
    under = []
    for u in range(0, total + 1, 500):
        p, _ = point_along(line, u)
        if contains_point(body, p) and any(contains_point(rock, p) for _, _, rock in over):
            under.append(u)
    if not under or under[-1] - under[0] != (len(under) - 1) * 500:
        return None
    n = max(2, (under[-1] - under[0]) // 6_000)
    points = [point_along(line, under[0] + (under[-1] - under[0]) * k // n)[0]
              for k in range(n + 1)]  # fmt: skip
    mouths = []
    for _, _, piece in over:
        if not contains_point(body, _middle(piece)):
            continue
        for a, b in zip(piece, [*piece[1:], piece[0]], strict=True):
            size = length(a, b)
            if size < 2 * MOUTH_MM:
                continue
            out = ((a[0] + b[0]) // 2 + (b[1] - a[1]) * 400 // size,
                   (a[1] + b[1]) // 2 - (b[0] - a[0]) * 400 // size)  # fmt: skip
            if any(contains_point(p, out) for p in solid):
                continue
            end = min((points[0], points[-1]), key=lambda p, o=out: length(p, o))
            back = points[1] if end == points[0] else points[-2]
            # Both of the edge's ends clear the roadway, seen along the street.
            dx, dy = end[0] - back[0], end[1] - back[1]
            run = length(end, back)
            sides = [((p[0] - end[0]) * dy - (p[1] - end[1]) * dx) // run for p in (a, b)]
            if min(sides) > -MOUTH_MM or max(sides) < MOUTH_MM:
                return None
            mouths.append([list(a), list(b)])
    # Every end that does not run on under the rock has its mouth.
    ends = 0
    for end, back in ((points[0], points[1]), (points[-1], points[-2])):
        run = length(end, back)
        beyond = (end[0] + (end[0] - back[0]) * 3_000 // run,
                  end[1] + (end[1] - back[1]) * 3_000 // run)  # fmt: skip
        ends += not any(contains_point(p, beyond) for p in solid)
    if not mouths or len(mouths) != ends:
        return None
    return {"street": street["id"], "points": [list(p) for p in points], "mouths": mouths}


def _groups(size: int, blocks: dict[int, Any], streets: list[dict],
            intersections: list[dict]) -> list[dict]:  # fmt: skip
    """The sets of `size` neighbouring blocks, with the streets and intersections between."""
    if size < 2:
        return [{"blocks": {k: p}, "covered": [], "streets": [], "half": size == 0}
                for k, p in blocks.items()]  # fmt: skip
    owner = {(a, b): k for k, polygon in blocks.items()
             for a, b in zip(polygon, [*polygon[1:], polygon[0]], strict=True)}  # fmt: skip
    between = {}
    for street in streets:
        q = [tuple(p) for p in street["polygon"]]
        sides = {owner[b, a] for a, b in zip(q, [*q[1:], q[0]], strict=True) if (b, a) in owner}
        if len(sides) == 2 and not street["bridges"] and street["kind"] != "canal":
            between[frozenset(sides)] = street
    found: dict[frozenset, list] = {}
    if size == 2:
        found = {pair: [] for pair in between}
    elif size == 3:
        found = {a | b: [] for a in between for b in between if len(a | b) == 3}
    else:
        for x in intersections:
            around = [(pair, s) for pair, s in between.items() if x["id"] in (s["from"], s["to"])]
            members = frozenset().union(*(pair for pair, _ in around))
            if len(around) == 4 == len(members) and not x.get("roundabout"):
                found[members] = [x]
    groups = []
    for members, nodes in sorted(found.items(), key=lambda item: sorted(item[0])):
        inner = [s for pair, s in between.items() if pair <= members]
        if size == 3 and len(inner) != 2:
            continue
        covered = [tuple(tuple(p) for p in x["polygon"]) for x in inner + nodes]
        groups.append({"blocks": {k: blocks[k] for k in sorted(members)}, "covered": covered,
                       "streets": inner, "half": False})  # fmt: skip
    return groups


def choose_massif(blocks: list[tuple[Block, list, bool]], streets: list[dict],
                  intersections: list[dict], camera: tuple[int, int], target: tuple[int, int],
                  terrain_seed: bytes) -> dict[str, Any] | None:  # fmt: skip
    """The blocks that become the massif: of the size the terrain seed asks for, or the next
    smaller one that fits, those nearest `target` with a face towards the camera and room for
    the road. `blocks` holds `(block, parts, free)`."""
    if len(blocks) < MIN_BLOCKS:
        return None
    free = {b.index: tuple(tuple(p) for p in parts[0]) for b, parts, ok in blocks
            if ok and len(parts) == 1}  # fmt: skip
    s = Stream(terrain_seed, "massif")
    size = SIZES[s.fork("size").weighted_index([w for _, w in SIZES])][0]
    size = min(size, len(blocks) // 2)
    drawn = SHAPES[s.fork("shape").weighted_index([w for _, w in SHAPES])][0]
    flip = s.fork("flip").chance(1, 2)
    for wanted in [*range(size, 0, -1), 0] if size else (0, 1):
        options = []
        # The first block stays a town block unless its neighbours join it.
        allowed = free if wanted > 1 else {k: p for k, p in free.items() if k}
        for group in _groups(wanted, allowed, streets, intersections):
            r = bbox([p for polygon in group["blocks"].values() for p in polygon])
            d = length(target, ((r[0] + r[2]) // 2, (r[1] + r[3]) // 2))
            options.append((d, list(group["blocks"]), group))
        for _, _, group in sorted(options, key=lambda o: o[:2]):
            found = _face(group, camera, flip, drawn, s)
            if found:
                return {"blocks": list(group["blocks"]), "full": group["blocks"],
                        "half": group["half"], **found}  # fmt: skip
    return None


def _face(group: dict[str, Any], camera: tuple[int, int], flip: bool, drawn: str,
          s: Stream) -> dict[str, Any] | None:  # fmt: skip
    """The best face of the mountain that can be cut into ledges, and its pieces: of the
    `drawn` shape, or sheer when no other leaves room for the road."""
    full = group["blocks"]
    polygons = list(full.values())
    faces = sorted((f for p in polygons for f in _survey(p, polygons, camera, group["half"])),
                   reverse=True)  # fmt: skip
    first = [f for f in faces if f[:2] == faces[0][:2]]
    first = s.fork("face").shuffled(first)
    faces = first + faces[len(first) :]
    # An irregular mountain has the choice of the best faces only.
    ways = [(share, back) for share in TRIMS for back in ((1, 0) if group["covered"] else (0,))]
    tries = [(drawn, *way, f) for f in faces[:6] for way in ways if drawn != "mesa"]
    for shape, share, back, face in [*tries, *(("mesa", 0, 0, f) for f in faces)]:
        lines: dict[int, list] = {k: [] for k in full}
        rough, covered = None, group["covered"]
        if share:
            rough = s.fork("rough")
            face = _narrow(face, rough)
            _, _, heading, origin, front, legs, left, right = face
            last = front + legs * LEDGE_MM + ESPLANADE_MM
            middle = (left + right) // 2
            centre = from_frame(origin, heading, (middle, (front + last) // 2))
            depth = HALF_TOP_MM if group["half"] else TOP_MM
            ends = [(x, y) for x in (left, right) for y in (front, last)]
            ends += [(middle + side * TOP_MM // 2, last + depth) for side in (-1, 1)]
            road = [from_frame(origin, heading, p) for p in ends]
            home = next(k for k, polygon in full.items() if contains_point(polygon, centre))
            if back:
                lines, covered = _set_back(group, road, home, s, share)
            for k, polygon in full.items():
                polygon, _ = _body(polygon, lines[k])
                fixed = [q for q in polygon for p in covered
                         if point_near_polygon(p, q, 300)]  # fmt: skip
                fixed += road if k == home else []
                lines[k] += _trim(polygon, fixed, s.fork(f"trim{k}"), shape, share)
        bodies = {k: _body(polygon, lines[k])[0] for k, polygon in full.items()}
        if any(area2(bodies[k]) * 1_000 < area2(full[k]) * MIN_BODY_PERMILLE for k in full):
            continue
        for turned in (flip, not flip):
            carved = _carve({**group, "full": full, "lines": lines, "covered": covered,
                             "flip": turned, "shape": shape, "rough": rough}, face)  # fmt: skip
            if carved:
                return {"flip": turned, "face": face, "shape": shape, "polygons": bodies,
                        **carved}  # fmt: skip
    return None


def _narrow(face: tuple, s: Stream) -> tuple:
    """The face with shorter ledges, when the mountain stays high enough."""
    _, straight, heading, origin, front, legs, left, right = face
    a, b = (s.fork(side).between(*SIDE_PERMILLE) for side in "we")
    left, right = left + (right - left) * a // 1_000, right - (right - left) * b // 1_000
    rise = min(MAX_RISE_MM, (right - left - 2 * TURN_MM) * GRADE // 1_000)
    if right - left < MIN_RUN_MM + 2 * TURN_MM or legs * rise < MIN_HEIGHT_MM:
        return face
    return legs * rise, straight, heading, origin, front, legs, left, right


def in_front(centres: dict[int, tuple[int, int]], massif: dict[str, Any] | None,
             camera: tuple[int, int]) -> frozenset:  # fmt: skip
    """The blocks between the massif and the camera, which stay low."""
    if not massif:
        return frozenset()
    size = length((0, 0), camera)
    low = set()
    for mx, my in (centres[k] for k in massif["blocks"]):
        for k, (x, y) in centres.items():
            along = ((x - mx) * camera[0] + (y - my) * camera[1]) // size
            across = abs((x - mx) * camera[1] - (y - my) * camera[0]) // size
            if along > 20_000 and across < SHADOW_MM:
                low.add(k)
    return frozenset(low.difference(massif["blocks"]))


def plan_massif(massif: dict[str, Any], terrain_seed: bytes,
                walls: int) -> tuple[dict[str, Any], list]:  # fmt: skip
    """The plan's `massif` and its trees; `walls` is the palette's count of wall colours."""
    s = Stream(terrain_seed, "massif")
    height, _, heading, origin, front, legs, left, right = massif["face"]
    rise, flip = height // legs, massif["flip"]
    ua, ub = left + TURN_MM, right - TURN_MM
    polygons = list(massif["polygons"].values())
    local = [to_frame(origin, heading, p) for polygon in polygons for p in polygon]
    x0, x1 = min(p[0] for p in local), max(p[0] for p in local)

    def place(x: int, y: int) -> list[int]:
        return list(from_frame(origin, heading, (x, y)))

    def on_block(x: int, y: int) -> bool:
        p = tuple(place(x, y))
        return any(contains_point(polygon, p) for polygon in polygons)

    def level(k: int, x: int) -> int:
        """The height of ledge k, or of the esplanade behind the last."""
        if k == legs:
            return height
        t = min(max(x - ua, 0), ub - ua)
        t = t if (k % 2 == 0) != flip else ub - ua - t
        return k * rise + rise * t // (ub - ua)

    whole = list(massif["full"].values())
    road, houses, approach = [], [], None
    for k in range(legs):
        y = front + k * LEDGE_MM
        climbs = (k % 2 == 0) != flip
        m = y + ROAD_IN_MM
        xs = [left + ROAD_IN_MM, ua, ub, right - ROAD_IN_MM]
        xs = xs if climbs else xs[::-1]
        if k == 0:
            # In from the street before the face, or beside a massif on the back of a block.
            x, start = xs[0], front + 300
            if massif["half"]:
                start = m
                step = -200 if climbs else 200
                while on_block(x + 2 * step, m):
                    x += step
            while start < m and not on_block(x, start):
                start += 200  # behind a curved street
            road.append([*place(x, start), 0])
            # On over the mountain's flank to the street.
            dx, dy = (0, -200) if not massif["half"] else (-200 if climbs else 200, 0)
            u, v = x, start
            while any(contains_point(p, tuple(place(u + dx, v + dy))) for p in whole):
                u, v = u + dx, v + dy
            if abs(u - x) + abs(v - start) > 400:
                approach = place(u, v)
        road += [[*place(x, m), level(k, x)] for x in xs]
        # Houses against the cliff behind the ledge, where it is tall enough, along the ramp
        # and beyond the road's bends.
        t = s.fork(f"ledge{k}")
        runs = [(ua + 1_000, ub), (x0 + 1_500, left - 1_000), (right + 1_000, x1 - 1_500)]
        for part, (a, b) in enumerate(runs if massif["shape"] == "mesa" else runs[:1]):
            x, n = a, 0
            while True:
                h = t.fork(f"{part}/{n}")
                width = h.between(*HOUSE_WIDTH_MM)
                if x + width > b:
                    break
                ends = (x, x + width)
                low = min(level(k, u) for u in ends)
                high = min(level(k + 1, u) for u in ends)
                floors = min(3, (high - low - 1_200) // HOUSE_FLOOR_MM)
                spot = place(x + width // 2, y + LEDGE_MM)
                if (high - low >= HOUSE_ROOM_MM and floors > 0 and h.fork("built").chance(4, 5)
                        and all(on_block(u, y + v) for u in (x - 800, x + width + 800)
                                for v in (LEDGE_MM - 2_500, LEDGE_MM + 1_500))):  # fmt: skip
                    houses.append([*spot, low, width, floors, h.fork("paint").below(walls)])
                x += width + h.fork("gap").between(600, 2_600)
                n += 1
    y = front + legs * LEDGE_MM
    x, _ = to_frame(origin, heading, tuple(road[-1][:2]))
    road.append([*place(x, y + ESPLANADE_MM // 2), height])

    # Trees at the hairpins, inside the turn, on the esplanade and beyond the bends.
    plants = []
    spots = [(x, front + k * LEDGE_MM + LEDGE_MM - 1_200) for k in range(legs)
             for x in (left + 5_500, right - 5_500)]  # fmt: skip
    spots += [(x, y + 1_500) for x in range(left + 9_000, right - 9_000, 6_500)]
    for k in range(legs):
        for a, b in ((x0 + 3_000, left - 2_000), (right + 2_000, x1 - 3_000)):
            spots += [(x, front + k * LEDGE_MM + 2_200) for x in range(a, b, 7_500)]
    for k, (x, v) in enumerate(spots):
        if on_block(x - 900, v) and on_block(x + 900, v) and s.fork(f"tree{k}").chance(2, 3):
            plants.append(tree(s.fork(f"plant{k}"), *place(x, v)))

    # Peaks over the streets it covers.
    peaks = []
    chance, tall = PEAKS.get(massif["shape"], ((0, 1), (0, 0)))
    for k, (z, _, polygon) in enumerate(massif["over"]):
        p = _middle(polygon)
        if z == height and s.fork(f"peak{k}").chance(*chance):
            peaks += _peaks(polygon, p, tall, s.fork(f"peak{k}"))

    # Needles of rock on the flanks, clear of the body and of the road.
    needles = []
    flank = [p for part in massif["parts"].values() for p in part["flank"]]
    for k in range(NEEDLES.get(massif["shape"], 0) * len(massif["blocks"]) if flank else 0):
        n = s.fork(f"needle{k}")
        polygon = flank[n.fork("where").below(len(flank))]
        b = bbox(polygon)
        r = n.fork("r").between(*NEEDLE_RADIUS_MM)
        x, y = n.fork("x").between(b[0], b[2]), n.fork("y").between(b[1], b[3])

        def ring(share: int, x=x, y=y, r=r) -> list[tuple[int, int]]:
            return [(x + r * share * dx // 100_000, y + r * share * dy // 100_000) for dx, dy in
                    ((100, 0), (71, 71), (0, 100), (-71, 71), (-100, 0), (-71, -71), (0, -100),
                     (71, -71))]  # fmt: skip

        if not (
            all(any(contains_point(p, q) for p in flank) for q in [(x, y), *ring(450)])
            and all(any(contains_point(p, q) for p in whole) for q in ring(1_000))
        ):
            continue
        if any(length((x, y), (q[0], q[1])) < (r + q[2]) * 7 // 10 for q in needles):
            continue
        if approach and segment_point_at_most(tuple(approach), tuple(road[0][:2]), (x, y),
                                              r + APPROACH_MM):  # fmt: skip
            continue
        share = n.fork("h").between(*NEEDLE_PERMILLE[massif["shape"]])
        if to_frame(origin, heading, (x, y))[1] < front + LEDGE_MM:
            share = min(share, FRONT_NEEDLE_PERMILLE)
        needles.append([x, y, r, max(3 * r, height * share // 1_000)])

    def plain(pieces: list) -> list:
        return [[a, b, [list(p) for p in polygon]] for a, b, polygon in pieces]

    return {"blocks": massif["blocks"], "base": 0, "height": height, "origin": list(origin),
            "heading": heading, "ramp": [ua, ub], "ledges": plain(massif["ledges"]),
            "over": plain(massif["over"]), "road": road, "road_width": ROAD_MM, "houses": houses,
            "tunnels": massif["tunnels"], "gallery": None,
            "shape": massif["shape"], "approach": approach, "needles": needles,
            "peaks": peaks}, plants  # fmt: skip


def _peaks(polygon, p: tuple[int, int], tall: tuple[int, int], s: Stream) -> list[list[int]]:
    """A peak `[x, y, radius, height]` round a point of a piece of the top, as wide as fits,
    with lower ones on its shoulders."""

    def room(p: tuple[int, int]) -> int:
        r = 0
        while r < PEAK_MM[1] and all(
                contains_point(polygon, (p[0] + (r + 500) * c // 1_000_000,
                                         p[1] + (r + 500) * n // 1_000_000))
                for c, n in map(unit_micro, range(0, 360, 30))):  # fmt: skip
            r += 500
        return r

    r = room(p)
    if r < PEAK_MM[0]:
        return []
    found = [[*p, r, 2 * r * s.fork("h").between(*tall) // 1_000]]
    for k in range(5):
        t = s.fork(f"shoulder{k}")
        c, n = unit_micro(t.fork("turn").below(360))
        d = r * t.fork("d").between(550, 1_300) // 1_000
        q = (p[0] + d * c // 1_000_000, p[1] + d * n // 1_000_000)
        size = min(room(q), r * 7 // 10) if contains_point(polygon, q) else 0
        if size >= 2_000:
            found.append([*q, size, 2 * size * t.fork("h").between(*tall) // 1_000])
    return found


def summit(lots: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Those of a massif block's lots that stand on its top: the ones after its flanks and
    its rock."""
    at = max((k for k, lot in enumerate(lots) if lot["use"] in ("rock", "flank")), default=-1)
    return lots[at + 1 :]


def plan_massif_block(massif: dict[str, Any], block: Block, architecture: str,
                      palette: dict[str, Any], scale: int, tower: str | None,
                      before: dict[str, Any] | None,
                      mountain: dict[str, Any]) -> dict[str, Any]:  # fmt: skip
    """The plan entry of one of the massif's blocks: the lots `before` a massif on its back,
    its flanks, its rock, and lots on the top. `tower` is the kind of building the top gets (None:
    whatever the lot suits). A lot at the back may be a peak (`crag`), added to `mountain`."""
    s = Stream(block.seed, "massif")
    _, _, heading, origin, *_ = massif["face"]
    polygon, part = massif["polygons"][block.index], massif["parts"][block.index]
    frame = (origin, heading)
    lots = list(before["lots"]) if before else []
    for piece in part["flank"]:
        lots.append({"id": f"b{block.index}_l{len(lots)}", "use": "flank",
                     "polygon": [list(p) for p in piece]})  # fmt: skip
    if part["rock"]:
        lots.append({"id": f"b{block.index}_l{len(lots)}", "use": "rock",
                     "polygon": [list(p) for p in part["rock"]]})  # fmt: skip
    pieces = [part["top"]] if part["top"] else []
    for axis, limit in (("x", 3), ("y", 2)):
        rest, pieces = pieces, []
        for piece in rest:
            along = [to_frame(*frame, p)[axis == "y"] for p in piece]
            low, high = min(along), max(along)
            count = max(1, min(limit, (high - low) // TOWER_LOT_MM))
            for k in range(1, count):
                found = _split(piece, frame, axis, low + (high - low) * k // count)
                if found:
                    pieces.append(found[0])
                    piece = found[1]
            pieces.append(piece)
    colours = s.fork("colours").shuffled(range(len(palette["walls"])))
    chance, tall = PEAKS.get(massif["shape"], ((0, 1), (0, 0)))
    crag, peaks = None, []
    if len(pieces) > 1 and s.fork("crag").chance(*chance):
        crag = max(range(len(pieces)), key=lambda k: (to_frame(*frame, _middle(pieces[k]))[1], k))
        peaks = _peaks(pieces[crag], _middle(pieces[crag]), tall, s.fork("crag"))
        mountain["peaks"] += peaks
    for k, piece in enumerate(pieces):
        name = f"b{block.index}_l{len(lots)}"
        if k == crag and peaks:
            lots.append({"id": name, "use": "crag", "polygon": [list(p) for p in piece]})
            continue
        lot = {"id": name, "use": "garden", "polygon": [list(p) for p in piece]}
        found = fit(piece, polygon)
        if found:
            where, rect, fronts = found
            building = plan_building(rect, name, None, block.ring, colours[k % len(colours)],
                                     architecture, palette, s, scale,
                                     tower if area(rect) > 120_000_000 else None, fronts,
                                     area2(piece) // 2)  # fmt: skip
            building["frame"] = where
            lot.update({"use": "build", "building": building})
        lots.append(lot)
    return {
        "index": block.index,
        "leaves": [block.leaf_start, block.leaf_end],
        "complete": block.complete,
        "seed": block.seed.hex(),
        "cell": list(block.cell),
        "ring": block.ring,
        "polygons": [[list(p) for p in massif["full"][block.index]]],
        "kind": "massif",
        "template": None,
        "lots": lots,
    }


def plan_gallery(m: dict[str, Any], polygon: tuple, streets: list[dict],
                 camera: tuple[int, int]) -> list | None:  # fmt: skip
    """The gallery of rock over a street beside the massif: `points` of its centre line.
    Never the street before the hairpins, which it would hide; one the camera sees rather
    than one behind."""
    c, s = unit_micro(m["heading"])
    best = None
    for street in streets:
        points = [tuple(p) for p in street["points"]]
        total = polyline_length(points)
        if (street["kind"] not in TUNNEL_KINDS or street["bridges"]
                or total < 2 * TUNNEL_ENDS_MM + TUNNEL_MM // 2):  # fmt: skip
            continue
        (x, y), _ = point_along(points, total // 2)
        if not point_near_polygon(polygon, (x, y), HALF_STREET_MM + 1_000):
            continue
        r = bbox(polygon)
        dx, dy = x - (r[0] + r[2]) // 2, y - (r[1] + r[3]) // 2
        if (dx * s - dy * c) * 10 > 7 * 1_000_000 * length((0, 0), (dx, dy)):
            continue  # before the face
        score = (dx * camera[0] + dy * camera[1], street["id"])
        if best is None or score > best[0]:
            best = (score, points, total)
    if best is None:
        return None
    _, points, total = best
    span = min(TUNNEL_MM, total - 2 * TUNNEL_ENDS_MM)
    steps = 6
    marks = [(total - span) // 2 + span * k // steps for k in range(steps + 1)]
    return [list(point_along(points, u)[0]) for u in marks]


def tunnel_polygon(points: list, margin: int = 0) -> tuple:
    return strip_polygon([tuple(p) for p in points], -HALF_STREET_MM - margin,
                         HALF_STREET_MM + margin)  # fmt: skip


def ledge_height(massif: dict[str, Any], x: int, y: int) -> int | None:
    """The height above the block's level of the ledge a point lies on."""
    a, b = massif["ramp"]
    for z0, z1, polygon in massif["ledges"]:
        if contains_point([tuple(p) for p in polygon], (x, y)):
            u, _ = to_frame(tuple(massif["origin"]), massif["heading"], (x, y))
            return z0 + (z1 - z0) * min(max(u - a, 0), b - a) // (b - a)
    return None
