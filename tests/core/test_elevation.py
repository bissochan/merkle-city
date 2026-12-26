"""Hills, mountains and sea cliffs under a city."""

import copy
from collections import Counter
from functools import cache
from hashlib import sha256
from itertools import islice

import pytest

from merkle_city.core.elevation import (
    HIGH_SHARE,
    LOW_SHARE,
    MAX_MM,
    climb_share,
    height_on,
    view_of_crest,
)
from merkle_city.core.massif import MAX_HEIGHT_MM, MIN_HEIGHT_MM, SHAPES, ledge_height, summit
from merkle_city.core.plan import build_plan, root_leaves
from merkle_city.core.poly import rect_polygon
from merkle_city.core.traits import city_traits
from merkle_city.core.validate import validate_plan
from merkle_city.core.water import sea_side


def root(i: int) -> bytes:
    return sha256(b"elevation%d" % i).digest()


def traits(i: int) -> dict:
    return city_traits(root(i), root_leaves(root(i), 9)[0])


@cache
def city(slopes: str, cliffs: bool, nth: int = 0) -> dict:
    """The nth sample city with these traits."""
    found = [i for i in range(400)
             if (traits(i)["slopes"], traits(i)["cliffs"]) == (slopes, cliffs)]  # fmt: skip
    r = root(found[nth])
    return build_plan(root_leaves(r, 9), r)


UNEVEN = [(s, c, n) for s in ("smooth", "rocky") for c in (False, True) for n in range(3)]


def heights(plan: dict) -> list[int]:
    return [h for row in plan["site"]["elevation"]["heights"] for h in row]


def test_a_quarter_of_the_cities_stand_on_uneven_ground():
    count = Counter(traits(i)["slopes"] for i in range(4000))
    assert abs(count["smooth"] + count["rocky"] - 1000) < 100
    assert abs(count["smooth"] - 520) < 80 and abs(count["rocky"] - 480) < 80


def test_cliffs_are_the_seafronts_of_uneven_cities_and_the_view_shows_the_climb():
    for i in range(600):
        t, seed = traits(i), root_leaves(root(i), 9)[0]
        assert t["cliffs"] == (t["slopes"] != "flat" and t["terrain"] == "seafront")
        if t["cliffs"]:
            assert sea_side(seed) in t["view"]
        elif t["slopes"] != "flat":
            assert t["view"] == view_of_crest(seed, t["terrain"], t["slopes"])


def test_a_flat_city_has_no_elevation():
    plan = city("flat", False)
    assert plan["site"]["elevation"] is None and plan["outcrops"] == []
    assert not any(lot["base"] for b in plan["blocks"] for lot in b["lots"])


@pytest.mark.parametrize(("slopes", "cliffs", "nth"), UNEVEN)
def test_uneven_cities_are_valid_and_no_higher_than_allowed(slopes, cliffs, nth):
    plan = city(slopes, cliffs, nth)
    assert validate_plan(plan) == []
    assert min(heights(plan)) >= 0 and 6_000 < max(heights(plan)) <= MAX_MM
    assert bool(plan["outcrops"]) == (slopes == "rocky")


@pytest.mark.parametrize(("slopes", "cliffs", "nth"), UNEVEN)
def test_intersections_and_buildings_are_level(slopes, cliffs, nth):
    plan = city(slopes, cliffs, nth)
    grid = plan["site"]["elevation"]
    for n in plan["intersections"]:
        xs, ys = zip(*n["polygon"], strict=True)
        cx, cy = sum(xs) // len(xs), sum(ys) // len(ys)
        # Halfway out, away from the mouths of the streets.
        around = [height_on(grid, (x + cx) // 2, (y + cy) // 2) for x, y in n["polygon"]]
        assert max(around) - min(around) < 700, n["id"]
    for lot in (lot for b in plan["blocks"] if b["kind"] != "massif" for lot in b["lots"]):
        assert isinstance(lot["base"], int) and 0 <= lot["base"] <= MAX_MM


def test_a_cliff_drops_from_a_level_promenade_to_the_sea():
    plan = city("rocky", True)
    grid = plan["site"]["elevation"]
    assert 5_500 <= grid["cliff"] <= 7_500
    for piece in plan["site"]["promenade"]:
        assert {height_on(grid, *p) for p in rect_polygon(tuple(piece))} == {grid["cliff"]}
    life = plan["water_life"]
    assert life["port"] is None and life["stacks"]
    hamlets = [city(s, True, n)["water_life"]["hamlet"]
               for s in ("smooth", "rocky") for n in range(3)]  # fmt: skip
    assert any(h and len(h["houses"]) >= 5 for h in hamlets)


def test_a_smooth_city_lies_on_one_long_hillside():
    seen = Counter()
    for i in range(900):
        t = traits(i)
        if t["slopes"] != "smooth" or seen[t["terrain"]] == 3:
            continue
        seen[t["terrain"]] += 1
        plan = build_plan(root_leaves(root(i), 9), root(i))
        grid = plan["site"]["elevation"]
        z = [height_on(grid, *n["point"]) for n in plan["intersections"]]
        # Water in the middle of the city leaves only its banks to climb.
        dry = t["terrain"] in ("inland", "seafront")
        assert max(z) - min(z) >= (20_000 if dry else 10_000), t["terrain"]
        assert grid["slope"] and grid["crests"] == []
        assert plan["countryside"]["railway"] is None and plan["aqueduct"] is None
    assert set(seen) >= {"inland", "seafront", "river"}


def tallest(blocks) -> int:
    return max((lot["building"]["floors"] for b in blocks for lot in b["lots"]
                if lot["use"] == "build"), default=0)  # fmt: skip


def test_towers_rise_at_the_top_of_the_hillside_and_houses_stay_low_at_its_foot():
    seen, top, foot = 0, [], []
    for i in range(3000):
        t = traits(i)
        if (t["style"], t["slopes"], t["terrain"]) not in {
                (s, "smooth", w) for s in ("metropolis", "cyberpunk", "futuristic")
                for w in ("inland", "seafront")}:  # fmt: skip
            continue
        plan = build_plan(root_leaves(root(i), 9), root(i))
        shape = plan["site"]["elevation"]
        for b in plan["blocks"]:
            xs, ys = zip(*[p for part in b["polygons"] for p in part], strict=True)
            share = climb_share(shape, (min(xs) + max(xs)) // 2, (min(ys) + max(ys)) // 2)
            if share < LOW_SHARE:
                foot.append(tallest([b]))
            elif share > HIGH_SHARE:
                top.append(tallest([b]))
        seen += 1
        if seen == 8:
            break
    assert seen == 8 and max(foot) <= 10 and 20 <= max(top) <= 75


@cache
def rocky_plans() -> tuple:
    """Rocky cities of nine blocks, enough for mountains of every size."""
    found = (root(i) for i in range(2_000) if traits(i)["slopes"] == "rocky")
    return tuple(build_plan(root_leaves(r, 9), r) for r in islice(found, 60))


def blocks_of(plan: dict) -> list[dict]:
    return [b for b in plan["blocks"] if b["kind"] == "massif"]


def is_half(plan: dict) -> bool:
    """Its first lots are the houses on the front of the block."""
    lots = blocks_of(plan)[0]["lots"]
    return lots[0]["use"] not in ("rock", "flank") and any(lot["use"] == "rock" for lot in lots)


def test_mountains_cover_from_half_a_block_to_several():
    sizes = Counter(0 if is_half(p) else len(p["massif"]["blocks"])
                    for p in rocky_plans() if p["massif"])  # fmt: skip
    assert set(sizes) >= {0, 1, 2, 3} and max(sizes) <= 4
    assert sum(sizes.values()) >= 57, "a rocky city seldom has no room for one"


def test_a_massif_has_a_road_to_its_top_and_houses_on_its_ledges():
    for plan in rocky_plans():
        m = plan["massif"]
        if not m:
            continue
        assert m["blocks"] == [b["index"] for b in blocks_of(plan)]
        assert MIN_HEIGHT_MM <= m["height"] <= MAX_HEIGHT_MM <= 75 * 3_200
        heights = [z for _, _, z in m["road"]]
        assert heights == sorted(heights) and heights[0] == 0 and heights[-1] == m["height"]
        assert len(set(heights)) >= 3  # two ramps at least, so a hairpin
        assert m["houses"] and all(ledge_height(m, *p[:2]) is not None for p in m["road"])
        for block in blocks_of(plan):
            assert all(lot["base"] == m["base"] + m["height"] for lot in summit(block["lots"]))


def test_mountains_are_seldom_plain_blocks_of_rock():
    shapes = Counter()
    for plan in rocky_plans():
        m = plan["massif"]
        if not m:
            continue
        shapes[m["shape"]] += 1
        flank = [lot for b in blocks_of(plan) for lot in b["lots"] if lot["use"] == "flank"]
        crags = [lot for b in blocks_of(plan) for lot in b["lots"] if lot["use"] == "crag"]
        assert bool(flank) == (m["shape"] != "mesa")
        assert m["shape"] != "mesa" or not (m["needles"] or m["peaks"] or crags)
        assert len(m["peaks"]) >= len(crags)
    assert set(shapes) == set(dict(SHAPES))
    assert shapes["mesa"] * 4 <= sum(shapes.values())
    assert any(p["massif"]["needles"] for p in rocky_plans() if p["massif"])
    assert any(p["massif"]["peaks"] for p in rocky_plans() if p["massif"])


def test_streets_run_through_a_mountain_of_several_blocks_in_tunnels():
    seen = 0
    for plan in rocky_plans():
        m = plan["massif"]
        if not m:
            continue
        assert len(m["tunnels"]) == {1: 0, 2: 1, 3: 2, 4: 4}[len(m["blocks"])]
        assert bool(m["over"]) == bool(m["tunnels"])
        for tunnel in m["tunnels"]:
            seen += 1
            # A street between two of its blocks comes out at both ends.
            assert len(tunnel["mouths"]) == (1 if len(m["blocks"]) == 4 else 2)
            street = next(s for s in plan["streets"] if s["id"] == tunnel["street"])
            assert not street["bridges"]
    assert seen >= 10
    assert any(p["massif"] and p["massif"]["gallery"] for p in rocky_plans())


def test_only_rocky_cities_have_a_massif_and_small_ones_keep_their_houses():
    for kind in ("smooth", "flat"):
        plan = city(kind, False)
        assert plan["massif"] is None and not blocks_of(plan)
    r = next(root(i) for i in range(400) if traits(i)["slopes"] == "rocky")
    assert build_plan(root_leaves(r, 3), r)["massif"] is None


def test_hillsides_run_across_the_picture_not_up_or_down_it():
    toward = {"southeast": (1, -1), "southwest": (-1, -1),
              "northwest": (-1, 1), "northeast": (1, 1)}  # fmt: skip
    seen = 0
    for i in range(400):
        t = traits(i)
        if t["slopes"] != "smooth":
            continue
        plan = build_plan(root_leaves(root(i), 2), root(i))
        ux, uy, *_ = plan["site"]["elevation"]["slope"]
        x, y = toward[t["view"]]
        assert ux * x + uy * y == 0, t
        seen += 1
    assert seen >= 30


def test_open_hillsides_climb_in_terraces_between_the_houses():
    lots = [lot for slopes, cliffs, n in UNEVEN for b in city(slopes, cliffs, n)["blocks"]
            for lot in b["lots"]]  # fmt: skip
    hillsides = [lot for lot in lots if lot["use"] == "hillside"]
    assert len(hillsides) > 20 and len(hillsides) < len(lots) / 2
    for lot in hillsides:
        bases = [base for base, _ in lot["terraces"]]
        assert bases == sorted(bases) and "building" not in lot
    assert any(lot["terraces"][-1][0] - lot["terraces"][0][0] > 6_000 for lot in hillsides)


def test_a_street_climbs_gently_from_a_level_block_beside_the_river():
    r = bytes.fromhex("f860975354847f7d6eecd85b2a50df32c352f359e1f5d5388a76188fc68cb0d0")
    assert validate_plan(build_plan(root_leaves(r, 9), r)) == []


def test_height_on_is_exact_on_the_vertices_and_linear_along_the_edges():
    grid = {"step": 4_000, "origin": [0, 0], "heights": [[0, 4_000], [4_000, 8_000]]}
    assert [height_on(grid, *p) for p in ((0, 0), (4_000, 0), (4_000, 4_000))] == [0, 4_000, 8_000]
    assert height_on(grid, 2_000, 0) == 2_000


def broken(change) -> list[str]:
    plan = copy.deepcopy(city("rocky", True))
    change(plan)
    return validate_plan(plan)


def test_the_validator_reports_a_broken_massif():
    plan = next(p for p in rocky_plans() if p["massif"] and p["massif"]["tunnels"])
    assert validate_plan(plan) == []

    def broken_by(change) -> list[str]:
        changed = copy.deepcopy(plan)
        change(changed["massif"])
        return validate_plan(changed)

    def lift(m):
        m["road"][2][2] += 9_000

    def shrink(m):
        m["ledges"].pop()

    def lower(m):
        m["over"][0][0] = 2_000

    assert any(e.startswith("massif: the road") for e in broken_by(lift))
    assert "massif: the ledges do not fill the rock" in broken_by(shrink)
    assert "massif: a tunnel has no headroom" in broken_by(lower)
    assert "massif: its shape is wrong" in broken_by(lambda m: m.update(shape="cube"))
    far = broken_by(lambda m: m["needles"].append([0, 0, 2_000, 9_000]))
    assert "massif: a rock at 0, 0 is out of place" in far


def test_the_validator_reports_broken_elevations():
    def spike(plan):
        x, y = plan["streets"][0]["points"][0]
        grid = plan["site"]["elevation"]
        i, j = (x - grid["origin"][0]) // grid["step"], (y - grid["origin"][1]) // grid["step"]
        for dj in (0, 1):
            for di in (0, 1):
                grid["heights"][j + dj][i + di] = MAX_MM

    assert any("too steep" in e or "level" in e for e in broken(spike))
    lot = next(lot for b in city("rocky", True)["blocks"] if b["kind"] != "massif"
               for lot in b["lots"])["id"]  # fmt: skip

    def sink(plan):
        found = next(e for b in plan["blocks"] for e in b["lots"] if e["id"] == lot)
        found["base"] = -1

    assert f"{lot}: the terrace is out of range" in broken(sink)
    flat = broken(lambda plan: plan["site"].update(elevation=None))
    assert "the elevation does not match the city's slopes" in flat
