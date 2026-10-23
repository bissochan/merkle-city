from collections import Counter

from hypothesis import given, settings
from hypothesis import strategies as st

from merkle_city.core.buildings import (
    CENTRE_TOWER_FLOORS,
    FLOOR_HEIGHT_MM,
    FLOORS,
    MIN_SIDE_MM,
    TYPE_WEIGHTS,
    plan_building,
)
from merkle_city.core.merkle import leaf_hash
from merkle_city.core.plan import build_plan
from merkle_city.core.rng import Stream

ARCHITECTURES = ("modern", "classic", "mixed")


def inside(inner, outer) -> bool:
    return (
        outer[0] <= inner[0]
        and outer[1] <= inner[1]
        and inner[2] <= outer[2]
        and inner[3] <= outer[3]
    )


lots = st.tuples(
    st.integers(min_value=14_000, max_value=60_000), st.integers(min_value=15_000, max_value=40_000)
).map(lambda size: (0, 0, *size))


@settings(max_examples=300, deadline=None)
@given(
    st.binary(min_size=32, max_size=32),
    lots,
    st.sampled_from(sorted(TYPE_WEIGHTS)),
    st.integers(min_value=0, max_value=5),
    st.sampled_from(ARCHITECTURES),
)
def test_building_is_valid(seed, lot, zone, ring, architecture):
    building = plan_building(lot, "q00_b00_l00", zone, ring, architecture, Stream(seed, "district"))
    kind = building["type"]
    assert kind in {name for name, _ in TYPE_WEIGHTS[zone]}
    low, high = CENTRE_TOWER_FLOORS if kind == "tower" and ring == 0 else FLOORS[kind]
    assert low <= building["floors"] <= high

    # Tiers stack without gaps, shrink upwards, stay in the lot and are never too thin.
    tiers = building["tiers"]
    assert tiers[0]["z"][0] == 0
    assert sum(tier["floors"] for tier in tiers) == building["floors"]
    assert tiers[-1]["z"][1] == building["floors"] * FLOOR_HEIGHT_MM[kind]
    for lower, upper in zip(tiers, tiers[1:], strict=False):
        assert lower["z"][1] == upper["z"][0]
        assert inside(upper["rect"], lower["rect"])
    for tier in tiers:
        x0, y0, x1, y1 = tier["rect"]
        assert inside(tier["rect"], lot)
        assert min(x1 - x0, y1 - y0) >= MIN_SIDE_MM

    roof = building["roof"]
    assert roof["kind"] == "flat" or kind in ("house", "apartment")
    if roof["kind"] == "gable":
        assert roof["height"] > 0


def test_modern_apartments_are_flat_roofed():
    for i in range(200):
        stream = Stream(i.to_bytes(32, "big"), "district")
        building = plan_building(
            (0, 0, 30_000, 30_000), "q00_b00_l00", "mixed", 1, "modern", stream
        )
        if building["type"] == "apartment":
            assert building["roof"]["kind"] == "flat"


def test_architecture_changes_roofs_only():
    stream = Stream(bytes(32), "district")
    results = [
        plan_building((0, 0, 20_000, 30_000), f"q00_b00_l{i:02d}", "residential", 2, style, stream)
        for style in ARCHITECTURES
        for i in range(30)
    ]
    by_style = [results[i * 30 : (i + 1) * 30] for i in range(3)]
    strip = [[{k: v for k, v in b.items() if k != "roof"} for b in group] for group in by_style]
    assert strip[0] == strip[1] == strip[2]
    roofs = [Counter(b["roof"]["kind"] for b in group) for group in by_style]
    assert roofs[1]["gable"] > roofs[0]["gable"]  # classic has more gables than modern


def test_only_build_lots_have_buildings():
    plan = build_plan([leaf_hash(i.to_bytes(4, "big")) for i in range(30)])
    for neighbourhood in plan["neighbourhoods"]:
        for lot in neighbourhood["lots"]:
            assert ("building" in lot) == (lot["use"] == "build")
