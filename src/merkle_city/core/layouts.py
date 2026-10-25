"""Street layouts: the potential network of every cell a city may have.

All of them come from the terrain seed and cover the nine cells of the 3 × 3 spiral,
so a block keeps its shape when data is appended:

- `grid`: straight corridors between 48 m blocks, as in a checkerboard;
- `warped`: the grid with its intersections moved a few metres and gently curved
  streets;
- `organic`: the same, more strongly, with streets that wind like old lanes;
- `diagonal`: the grid cut by one or two diagonal avenues, which split the blocks they
  cross into triangles;
- `radial`: a round central block inside a ring road, eight radial streets and an
  outer ring, so the other eight blocks are wedges.

Node centres and centre lines are integer millimetres; curves are sampled Bézier
curves and circle arcs, computed with integer arithmetic only.
"""

from merkle_city.core.clearance import unit_micro
from merkle_city.core.layout import HALF, PITCH_MM, STREET_MM, label
from merkle_city.core.network import EdgeSpec, Layout
from merkle_city.core.poly import Point, offset, offset_polyline, polyline_length
from merkle_city.core.rng import Stream

HALF_CORRIDOR_MM = STREET_MM // 2
GRID_RANGE = range(-2, 2)
"""Node indices of the 3 × 3 cells' corners."""
WARP_MM = {"warped": (6_000, 8_000), "organic": (10_000, 12_000)}
"""How far nodes move, and how far streets bow, at most."""
CURVE_STEPS = {"warped": 6, "organic": 8}
DIAGONALS = (("main", 2), ("anti", 2), ("both", 1))
RING_MM = (35_000, 99_000)
"""Centre-line radii of the inner and outer ring roads of a radial city."""
ARC_STEP_HALF_DEGREES = 9
"""Arcs are sampled every 4.5 degrees."""
SECTOR_CELLS = ((1, 0), (1, 1), (0, 1), (-1, 1), (-1, 0), (-1, -1), (0, -1), (1, -1))
"""The ring's cells, counter-clockwise from +x: sector k is centred on 45 · k degrees."""


def node_id(i: int, j: int) -> str:
    return f"x_{label(i)}_{label(j)}"


def _grid_centre(i: int, j: int) -> Point:
    return (i * PITCH_MM + HALF + STREET_MM // 2, j * PITCH_MM + HALF + STREET_MM // 2)


def _grid_edges() -> list[tuple[str, int, int, str, str]]:
    """(kind, i, j, start node, end node) of the potential grid, in id order."""
    edges = []
    for i in GRID_RANGE:
        for j in range(-1, 2):
            edges.append(("v", i, j, node_id(i, j - 1), node_id(i, j)))
    for i in range(-1, 2):
        for j in GRID_RANGE:
            edges.append(("h", i, j, node_id(i - 1, j), node_id(i, j)))
    return sorted(edges)


def _cell_cycle(i: int, j: int) -> list[str]:
    return [node_id(i - 1, j - 1), node_id(i, j - 1), node_id(i, j), node_id(i - 1, j)]


def grid_layout(nodes: dict[str, Point] | None = None, curve=None, name: str = "grid") -> Layout:
    """The grid; `nodes` may move its intersections and `curve(id, a, b)` bend its
    streets."""
    centres = {node_id(i, j): _grid_centre(i, j) for i in GRID_RANGE for j in GRID_RANGE}
    centres.update(nodes or {})
    grid = {node_id(i, j): (i, j) for i in GRID_RANGE for j in GRID_RANGE}
    edges = []
    for kind, i, j, a, b in _grid_edges():
        corridor_id = f"st_{kind}_{label(i)}_{label(j)}"
        points = curve(corridor_id, centres[a], centres[b]) if curve else (centres[a], centres[b])
        edges.append(EdgeSpec(corridor_id, a, b, tuple(points), f"{kind}{i if kind == 'v' else j}",
                              f"{kind}/{i}/{j}", f"{kind}{i}{j}", (kind, i, j)))  # fmt: skip
    faces = {(i, j): [_cell_cycle(i, j)] for i in range(-1, 2) for j in range(-1, 2)}
    return Layout(name, centres, grid, edges, faces)


def _bezier(a: Point, controls: list[Point], b: Point, steps: int) -> list[Point]:
    """A quadratic (one control) or cubic (two) Bézier curve sampled at `steps` segments."""
    pts = [a, *controls, b]
    degree = len(pts) - 1
    binomial = (1, 1) if degree == 1 else (1, 2, 1) if degree == 2 else (1, 3, 3, 1)
    out = []
    for k in range(steps + 1):
        den = steps**degree
        x = y = 0
        for n, (px, py) in enumerate(pts):
            w = binomial[n] * k**n * (steps - k) ** (degree - n)
            x += w * px
            y += w * py
        out.append(((x * 2 + den) // (2 * den), (y * 2 + den) // (2 * den)))
    out[0], out[-1] = a, b
    return out


def warped_layout(terrain_seed: bytes, name: str, attempt: int = 0) -> Layout:
    """`attempt` > 0 draws the layout afresh, when an earlier one folded an intersection."""
    stream = Stream(terrain_seed, f"layout/{name}" + (f"/{attempt}" if attempt else ""))
    move, bow = WARP_MM[name]
    nodes = {}
    for i in GRID_RANGE:
        for j in GRID_RANGE:
            s = stream.fork(node_id(i, j))
            x, y = _grid_centre(i, j)
            nodes[node_id(i, j)] = (x + s.between(-move, move), y + s.between(-move, move))

    def curve(corridor_id: str, a: Point, b: Point) -> list[Point]:
        s = stream.fork(corridor_id)
        d = (b[0] - a[0], b[1] - a[1])
        if name == "warped":
            mid = ((a[0] + b[0]) // 2, (a[1] + b[1]) // 2)
            swings = [s.between(-bow, bow), 0]
        else:
            # Organic lanes wind: two controls bowed to either side.
            first = s.between(bow // 3, bow) * (1 if s.chance(1, 2) else -1)
            swings = [first, -first * s.between(1, 3) // 3]
        # Gentler and gentler until neither edge of the corridor folds back on itself.
        for _ in range(6):
            if name == "warped":
                points = _bezier(a, [offset(mid, d, swings[0])], b, CURVE_STEPS[name])
            else:
                c1 = (a[0] + d[0] // 3, a[1] + d[1] // 3)
                c2 = (a[0] + 2 * d[0] // 3, a[1] + 2 * d[1] // 3)
                controls = [offset(c1, d, swings[0]), offset(c2, d, swings[1])]
                points = _bezier(a, controls, b, CURVE_STEPS[name])
            if _clean_edges(points):
                return points
            swings = [v * 2 // 3 for v in swings]
        return [a, b]

    return grid_layout(nodes, curve, name)


def _clean_edges(points: list[Point]) -> bool:
    """Both edges of a corridor along `points` run forward everywhere: every segment of
    each offset line points the same way as its centre-line segment, with room to spare."""
    for side in (-HALF_CORRIDOR_MM, HALF_CORRIDOR_MM):
        line = offset_polyline(points, side)
        for k in range(len(points) - 1):
            c = (points[k + 1][0] - points[k][0], points[k + 1][1] - points[k][1])
            o = (line[k + 1][0] - line[k][0], line[k + 1][1] - line[k][1])
            # The offset segment keeps at least a third of the centre one's length.
            if 3 * (c[0] * o[0] + c[1] * o[1]) < c[0] * c[0] + c[1] * c[1]:
                return False
    return True


def diagonal_layout(terrain_seed: bytes) -> Layout:
    """The grid with one or two diagonal avenues from corner to corner of the 3 × 3 cells,
    meeting in the middle of the centre block when there are two."""
    which = Stream(terrain_seed, "layout/diagonal").fork("which")
    choice = DIAGONALS[which.weighted_index([w for _, w in DIAGONALS])][0]
    base = grid_layout(name="diagonal")
    nodes, edges, faces = dict(base.nodes), list(base.edges), dict(base.faces)
    main = choice in ("main", "both")
    anti = choice in ("anti", "both")
    if main and anti:
        nodes["x_c"] = (0, 0)
    lines = []
    if main:
        lines.append(("dm", [node_id(k, k) for k in GRID_RANGE]))
    if anti:
        lines.append(("da", [node_id(-1 - k, k) for k in GRID_RANGE]))
    for tag, chain in lines:
        # The two avenues cross at the centre, which becomes a node of both.
        if main and anti:
            chain = chain[:2] + ["x_c"] + chain[2:]
        for k, (a, b) in enumerate(zip(chain, chain[1:], strict=False)):
            corridor_id = f"st_{tag}_{k}"
            edges.append(EdgeSpec(corridor_id, a, b, (nodes[a], nodes[b]), f"diag/{tag}",
                                  corridor_id, corridor_id))  # fmt: skip
    for i in range(-1, 2):
        for j in range(-1, 2):
            sw, se, ne, nw = _cell_cycle(i, j)
            on_main, on_anti = main and i == j, anti and i == -j
            if on_main and on_anti:
                c = "x_c"
                faces[(i, j)] = [[sw, se, c], [se, ne, c], [ne, nw, c], [nw, sw, c]]
            elif on_main:
                faces[(i, j)] = [[sw, se, ne], [sw, ne, nw]]
            elif on_anti:
                faces[(i, j)] = [[sw, se, nw], [se, ne, nw]]
    return Layout("diagonal", nodes, base.node_grid, edges, faces)


def polar(radius: int, half_degrees: int) -> Point:
    """The point at `radius` mm and an angle in half degrees, from the integer table."""
    if half_degrees % 2 == 0:
        c, s = unit_micro(half_degrees // 2)
    else:
        c0, s0 = unit_micro(half_degrees // 2)
        c1, s1 = unit_micro(half_degrees // 2 + 1)
        c, s = c0 + c1, s0 + s1
    # Moving `radius` to the left of (s, -c) is moving along (c, s).
    return offset((0, 0), (s, -c), radius)


def radial_layout() -> Layout:
    inner, outer = RING_MM
    nodes, edges = {}, []
    angle = [45 + 90 * m for m in range(8)]
    """Node angles in half degrees: 22.5 + 45 · m degrees."""
    for m in range(8):
        nodes[f"x_i{m}"] = polar(inner, angle[m])
        nodes[f"x_o{m}"] = polar(outer, angle[m])

    def arc(radius: int, m: int) -> tuple[Point, ...]:
        start = angle[m]
        steps = range(start, start + 90 + 1, ARC_STEP_HALF_DEGREES)
        return tuple(polar(radius, h) for h in steps)

    for m in range(8):
        n = (m + 1) % 8
        edges.append(EdgeSpec(f"st_ri_{m}", f"x_i{m}", f"x_i{n}", arc(inner, m), "ring0",
                              f"st_ri_{m}", f"st_ri_{m}"))  # fmt: skip
        edges.append(EdgeSpec(f"st_ro_{m}", f"x_o{m}", f"x_o{n}", arc(outer, m), "ring1",
                              f"st_ro_{m}", f"st_ro_{m}"))  # fmt: skip
        edges.append(EdgeSpec(f"st_rr_{m}", f"x_i{m}", f"x_o{m}",
                              (nodes[f"x_i{m}"], nodes[f"x_o{m}"]), f"ray{m}", f"st_rr_{m}",
                              f"st_rr_{m}"))  # fmt: skip
    faces = {(0, 0): [[f"x_i{m}" for m in range(8)]]}
    for k, cell in enumerate(SECTOR_CELLS):
        p = (k - 1) % 8
        faces[cell] = [[f"x_i{p}", f"x_o{p}", f"x_o{k}", f"x_i{k}"]]
    return Layout("radial", nodes, {}, sorted(edges, key=lambda e: e.id), faces)


def plan_layout(name: str, terrain_seed: bytes, attempt: int = 0) -> Layout:
    if name == "grid":
        return grid_layout()
    if name in WARP_MM:
        return warped_layout(terrain_seed, name, attempt)
    if name == "diagonal":
        return diagonal_layout(terrain_seed)
    if name == "radial":
        return radial_layout()
    raise ValueError(f"unknown layout {name!r}")


ROUNDABOUT_CHANCE = {"grid": (1, 6), "warped": (1, 4), "organic": (1, 5), "radial": (1, 4),
                     "diagonal": (1, 6)}  # fmt: skip
"""Chance that an intersection of four or more streets is a roundabout (where three
meet, the straight side leaves no room for the ring)."""
ROUNDABOUT_ARMS = 5
"""Where five or more streets meet (on a diagonal avenue), there is always one."""
ROUNDABOUT_EDGE_MM = 40_000
"""Every street at a roundabout is at least this long, to leave room for its ends."""


def choose_roundabouts(layout: Layout, terrain_seed: bytes, avoid) -> frozenset[str]:
    """Intersections that are roundabouts, from the terrain seed and the potential network
    only, so they stay put when data is appended: never two side by side, never where a
    street is short, nor where `avoid(node, point)` (water)."""
    stream = Stream(terrain_seed, "roundabouts")
    chance = ROUNDABOUT_CHANCE[layout.name]
    arms: dict[str, list[EdgeSpec]] = {n: [] for n in layout.nodes}
    for e in layout.edges:
        arms[e.a].append(e)
        arms[e.b].append(e)
    chosen: set[str] = set()
    for node in sorted(layout.nodes):
        around = arms[node]
        if len(around) < 4 or avoid(node, layout.nodes[node]):
            continue
        if any(polyline_length(e.points) < ROUNDABOUT_EDGE_MM for e in around):
            continue
        if any((e.b if e.a == node else e.a) in chosen for e in around):
            continue
        if len(around) >= ROUNDABOUT_ARMS or stream.fork(node).chance(*chance):
            chosen.add(node)
    return frozenset(chosen)
