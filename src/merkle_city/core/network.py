"""The street network as a graph: intersections are nodes, street corridors are edges.

A layout draws the potential network of every cell a city may have, from the terrain
seed only; a city keeps the corridors beside its blocks and the intersections they
reach, so appending data never moves a street. Each corridor is 16 m wide around a
centre line, a polyline from the edge of its start intersection to the edge of its end
one; its outline and cross-section strips are offsets of that line (`core/poly.py`).

Only the grid layout exists so far: corridor `v` (i, j) runs north along x = const
between columns i and i+1, from intersection (i, j-1) to (i, j); corridor `h` (i, j)
runs east between rows j and j+1, from intersection (i-1, j) to (i, j).
"""

from collections.abc import Iterable
from dataclasses import dataclass

from merkle_city.core.layout import STREET_MM, label, street_grid
from merkle_city.core.poly import Point, Polygon, rect_polygon, strip_polygon

HALF_STREET_MM = STREET_MM // 2
Cell = tuple[int, int]


@dataclass(frozen=True)
class Node:
    id: str
    point: Point
    """The centre of the intersection."""
    polygon: Polygon
    grid: tuple[int, int]
    """`(i, j)`: where columns i/i+1 and rows j/j+1 meet."""


@dataclass(frozen=True)
class Edge:
    id: str
    grid: tuple[str, int, int]
    """`(kind, i, j)` of the grid corridor: `v` or `h`."""
    cells: tuple[Cell, Cell]
    """The cells either side of the corridor, which may hold blocks."""
    start: str
    end: str
    points: tuple[Point, ...]
    """Centre line, from the start intersection to the end one."""

    @property
    def polygon(self) -> Polygon:
        return strip_polygon(self.points, -HALF_STREET_MM, HALF_STREET_MM)


def node_id(i: int, j: int) -> str:
    return f"x_{label(i)}_{label(j)}"


def grid_network(cells: Iterable[Cell]) -> tuple[list[Edge], list[Node]]:
    """Corridors beside the occupied cells and the intersections at their ends, in a
    stable order."""
    corridors, corners = street_grid(cells)
    nodes = []
    for corner_id, i, j, rect in corners:
        centre = ((rect[0] + rect[2]) // 2, (rect[1] + rect[3]) // 2)
        nodes.append(Node(corner_id, centre, rect_polygon(rect), (i, j)))
    edges = []
    for corridor_id, kind, i, j, rect in corridors:
        x0, y0, x1, y1 = rect
        if kind == "v":
            cx = (x0 + x1) // 2
            points = ((cx, y0), (cx, y1))
            ends, cells_ = (node_id(i, j - 1), node_id(i, j)), ((i, j), (i + 1, j))
        else:
            cy = (y0 + y1) // 2
            points = ((x0, cy), (x1, cy))
            ends, cells_ = (node_id(i - 1, j), node_id(i, j)), ((i, j), (i, j + 1))
        edges.append(Edge(corridor_id, (kind, i, j), cells_, *ends, points))
    return edges, nodes
