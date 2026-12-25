"""Railway, farmland, port, civic buildings, skyscrapers and the city's scale."""

from collections import Counter
from hashlib import sha256

from style_cities import style_of

from merkle_city.core.buildings import CIVIC, SKYSCRAPER_SHAPES
from merkle_city.core.layout import city_scale, group_size
from merkle_city.core.plan import build_plan
from merkle_city.core.poly import bbox, rect_polygon
from merkle_city.core.validate import validate_plan


def dataset(salt: bytes, count: int) -> list[bytes]:
    return [sha256(salt + i.to_bytes(4, "big")).digest() for i in range(count)]


def buildings(plan):
    return [lot["building"] for b in plan["blocks"] for lot in b["lots"] if lot["use"] == "build"]


def test_countryside_features_appear():
    seen: Counter = Counter()
    # Only the modern styles lay a railway: look until enough of them have.
    for i in range(200):
        if seen["railway"] >= 15 and seen["port"]:
            break
        plan = build_plan(dataset(i.to_bytes(2, "big"), 9))
        country = plan["countryside"]
        seen["railway"] += bool(country["railway"])
        seen["station"] += bool(country["railway"] and country["railway"]["station"])
        seen["train"] += bool(country["railway"] and country["railway"]["train"])
        for key in ("fields", "orchards", "woods"):
            seen[key] += len(country[key])
        seen["port"] += bool(plan["water_life"]["port"])
        seen["sea"] += plan["water"]["kind"] == "sea"
    assert seen["railway"] >= 15 and seen["station"] and seen["train"]
    assert seen["fields"] and seen["orchards"] and seen["woods"]
    assert 0 < seen["port"] <= seen["sea"]


def test_civic_buildings_and_skyscrapers_appear():
    kinds: Counter = Counter()
    for i in range(1000):
        if all(kinds[n] for n, _ in CIVIC) and all(kinds[n] for n, _ in SKYSCRAPER_SHAPES):
            break
        leaves = dataset(i.to_bytes(2, "big"), 9 * 32)
        if style_of(leaves) != "contemporary":
            continue  # other styles turn their buildings into their own
        plan = build_plan(leaves)
        for block in plan["blocks"]:
            civic = [lot for lot in block["lots"] if lot.get("building", {}).get("type")
                     in dict(CIVIC)]  # fmt: skip
            assert len(civic) <= 1
        for b in buildings(plan):
            kinds[b["type"]] += 1
            if b["type"] == "skyscraper":
                kinds[b["shape"]] += 1
    assert all(kinds[name] for name, _ in CIVIC)
    assert all(kinds[name] for name, _ in SKYSCRAPER_SHAPES)


def test_bigger_datasets_make_bigger_cities():
    assert [city_scale(group_size(n)) for n in (1, 9, 72, 576, 4608, 36864, 10**6)] == [
        0, 0, 1, 2, 3, 4, 4]  # fmt: skip
    # Datasets whose roots both give today's style, which stretches no building; the
    # tallest building of each, averaged over a few such pairs.
    pairs = []
    for k in range(256):
        small = dataset(bytes([k]), 9)
        if style_of(small) != "contemporary":
            continue
        large = dataset(bytes([k]), 9 * 4096)
        if style_of(large) == "contemporary":
            pairs.append((build_plan(small), build_plan(large)))
        if len(pairs) == 4:
            break
    assert all((s["scale"], g["scale"]) == (0, 4) for s, g in pairs)

    def tallest(plan):
        return max(b["floors"] for b in buildings(plan))

    assert sum(tallest(g) for _, g in pairs) > sum(tallest(s) for s, _ in pairs)
    # Bigger cities have fewer parks.
    parks = [sum(b["kind"] == "park" for b in p["blocks"]) for pair in pairs for p in pair]
    assert sum(parks[1::2]) <= sum(parks[0::2]) + 2


def test_validator_reports_plants_on_the_railway():
    for i in range(40):
        plan = build_plan(dataset(i.to_bytes(2, "big"), 9))
        if plan["countryside"]["railway"]:
            break
    assert validate_plan(plan) == []
    x0, y0, x1, y1 = plan["countryside"]["railway"]["rect"]
    plan["plants"]["items"].append([(x0 + x1) // 2, (y0 + y1) // 2, 0, 1000])
    assert any("railway or farmland" in p for p in validate_plan(plan))


def test_country_roads_reach_the_slab_edge_on_every_land_side():
    for i in range(30):
        plan = build_plan(dataset(i.to_bytes(2, "big"), 9))
        site = plan["site"]["rect"]
        roads = plan["countryside"]["roads"]
        sides = {road["side"] for road in roads}
        land = {"north", "south", "east", "west"} - {plan["water"]["side"]}
        if plan["traits"]["layout"] == "radial":
            assert roads, i  # some of its rays carry on out
        else:
            assert len(sides) >= len(land) - 1, (i, sides)
        for road in roads:
            # A slanting road is drawn back so that its square end stays on the slab.
            x, y = road["points"][-1]
            gap = min(x - site[0], y - site[1], site[2] - x, site[3] - y)
            assert gap <= (0 if road["axis"] else 8_000), (i, road["points"])
        assert validate_plan(plan) == []


def test_validator_reports_a_country_road_through_the_city():
    plan = build_plan(dataset(b"roads", 9))
    road = plan["countryside"]["roads"][0]
    x0, y0, x1, y1 = bbox(plan["blocks"][0]["polygons"][0])
    road["polygon"] = [list(p) for p in rect_polygon((x0, y0, x0 + 8_000, y1))]
    assert any("crosses the city" in p for p in validate_plan(plan))
