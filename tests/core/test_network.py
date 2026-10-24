from hashlib import sha256

import pytest

from merkle_city.core.layout import cell_rect, corridor_rect, intersection_rect, spiral_cell
from merkle_city.core.layouts import plan_layout
from merkle_city.core.network import build_network, city_network
from merkle_city.core.poly import area2, as_rect, bbox, polygons_overlap, polyline_length

LAYOUTS = ("grid", "warped", "organic", "diagonal", "radial")


def network(name: str, k: int = 0):
    return build_network(plan_layout(name, sha256(name.encode() + bytes([k])).digest()))


def pieces(net):
    return ([e.polygon for e in net.edges] + [n.polygon for n in net.nodes]
            + [p for parts in net.faces.values() for p in parts])  # fmt: skip


def test_the_grid_is_the_checkerboard_of_48_m_blocks():
    net = network("grid")
    assert (len(net.edges), len(net.nodes)) == (24, 16)
    for edge in net.edges:
        assert as_rect(edge.polygon) == corridor_rect(*edge.grid)
        assert polyline_length(edge.points) == 48_000
    for node in net.nodes:
        # A square, with a point on its straight side where a T meets the city's edge.
        assert bbox(node.polygon) == intersection_rect(*node.grid)
        assert len(node.polygon) in (4, 5) and len(node.sidewalks) in (3, 4)
    assert {c: [as_rect(p) for p in ps] for c, ps in net.faces.items()} == {
        c: [cell_rect(c)] for c in net.faces
    }


@pytest.mark.parametrize("name", LAYOUTS)
@pytest.mark.parametrize("k", range(4))
def test_layouts_tile_without_overlaps(name, k):
    shapes = pieces(network(name, k))
    assert all(area2(p) > 0 for p in shapes)
    assert not any(polygons_overlap(a, b) for i, a in enumerate(shapes) for b in shapes[:i])


def test_layouts_split_or_reshape_blocks():
    assert len(network("radial").faces) == 9
    assert all(len(parts) == 1 for parts in network("radial").faces.values())
    diagonal = network("diagonal")
    assert sum(len(parts) for parts in diagonal.faces.values()) >= 12
    assert all(len(p) == 3 for parts in diagonal.faces.values() if len(parts) > 1 for p in parts)


def test_a_city_keeps_the_corridors_beside_its_blocks():
    net = network("radial")
    one = city_network(net, [(0, 0)])
    assert len(one.edges) == 8 and set(one.faces) == {(0, 0)}
    nine = city_network(net, [spiral_cell(k) for k in range(9)])
    assert len(nine.edges) == 24 and len(nine.nodes) == 16
