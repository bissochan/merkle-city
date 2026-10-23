from collections import Counter
from hashlib import sha256

from merkle_city.core.traits import TIME_OF_DAY, city_traits


def seed(i: int) -> bytes:
    return sha256(i.to_bytes(4, "big")).digest()


def test_atmosphere_follows_root_and_terrain_follows_first_leaf():
    base = city_traits(seed(1), seed(2))
    other_root = city_traits(seed(3), seed(2))
    other_terrain = city_traits(seed(1), seed(4))
    assert {k: v for k, v in base.items() if k != "terrain"} == {
        k: v for k, v in other_terrain.items() if k != "terrain"
    }
    assert base["terrain"] == other_root["terrain"]


def test_time_of_day_matches_its_rarity_table():
    samples = 4000
    counts = Counter(city_traits(seed(i), seed(0))["time_of_day"] for i in range(samples))
    total_weight = sum(weight for _, weight in TIME_OF_DAY)
    for name, weight in TIME_OF_DAY:
        expected = samples * weight / total_weight
        assert abs(counts[name] - expected) < expected * 0.15


def test_palette_values_are_integer_oklch_in_range():
    for i in range(200):
        for lightness, chroma, hue in city_traits(seed(i), seed(0))["palette"]["oklch"].values():
            assert 0 <= lightness <= 1000
            assert 0 <= chroma <= 400
            assert 0 <= hue < 360
