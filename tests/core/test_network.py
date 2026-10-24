from merkle_city.core.layout import corridor_rect, intersection_rect, spiral_cell
from merkle_city.core.network import grid_network
from merkle_city.core.poly import as_rect, polyline_length


def test_the_grid_network_joins_corridors_at_their_intersections():
    edges, nodes = grid_network([spiral_cell(k) for k in range(9)])
    assert (len(edges), len(nodes)) == (24, 16)
    by_id = {n.id: n for n in nodes}
    for edge in edges:
        kind, i, j = edge.grid
        assert as_rect(edge.polygon) == corridor_rect(kind, i, j)
        assert polyline_length(edge.points) == 48_000
        start, end = by_id[edge.start], by_id[edge.end]
        # The centre line runs from the edge of one intersection to the edge of the next.
        for node, point in ((start, edge.points[0]), (end, edge.points[-1])):
            x0, y0, x1, y1 = as_rect(node.polygon)
            assert as_rect(node.polygon) == intersection_rect(*node.grid)
            assert (point[0] in (x0, x1) and y0 < point[1] < y1) or (
                point[1] in (y0, y1) and x0 < point[0] < x1
            )


def test_a_single_block_has_its_ring_only():
    edges, nodes = grid_network([(0, 0)])
    assert (len(edges), len(nodes)) == (4, 4)
    assert all((0, 0) in edge.cells for edge in edges)
