"""Hills in the countryside, a flat city."""

from hashlib import sha256

from merkle_city.core.plan import build_plan
from merkle_city.core.poly import bbox
from merkle_city.core.relief import FLAT_MM, STEP_MM, height_at
from merkle_city.core.validate import validate_plan


def dataset(salt: bytes, count: int) -> list[bytes]:
    return [sha256(salt + i.to_bytes(4, "big")).digest() for i in range(count)]


def test_most_cities_have_hills_and_a_flat_centre():
    hilly = 0
    for i in range(30):
        plan = build_plan(dataset(i.to_bytes(2, "big"), 9))
        relief = plan["site"]["relief"]
        hilly += max(map(max, relief["heights"])) > 3_000
        for block in plan["blocks"]:
            x0, y0, x1, y1 = bbox(block["polygons"][0])
            for x, y in ((x0, y0), (x1, y1), ((x0 + x1) // 2, (y0 + y1) // 2)):
                assert height_at(relief, x, y) == 0
    assert hilly >= 25


def test_flat_margin_covers_a_cell_diagonal():
    # A point on flat ground interpolates only vertices within a cell's diagonal of it.
    assert FLAT_MM**2 > 2 * STEP_MM**2


def test_height_at_interpolates_the_grid():
    relief = {"step": 4_000, "origin": [0, 0], "heights": [[0, 4_000], [4_000, 8_000]]}
    assert height_at(relief, 0, 0) == 0
    assert height_at(relief, 2_000, 2_000) == 4_000
    assert height_at(relief, 4_000, 4_000) == 8_000


def test_validator_reports_a_hill_in_the_city():
    plan = build_plan(dataset(b"hill", 9))
    assert validate_plan(plan) == []
    relief = plan["site"]["relief"]
    x0, y0 = relief["origin"]
    bx, by = bbox(plan["blocks"][0]["polygons"][0])[:2]
    relief["heights"][(by - y0) // STEP_MM + 2][(bx - x0) // STEP_MM + 2] = 1_000
    assert any("not flat" in problem for problem in validate_plan(plan))
