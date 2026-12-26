from collections import Counter
from hashlib import sha256

import pytest

from merkle_city.core.blocks import TEMPLATES
from merkle_city.core.styles import STYLES
from merkle_city.core.traits import PALETTES, VIEW, city_traits


def seed(i: int) -> bytes:
    return sha256(i.to_bytes(4, "big")).digest()


def test_atmosphere_follows_root_and_terrain_follows_first_leaf():
    base = city_traits(seed(1), seed(2))
    # Another root of the same style: the style weighs the land.
    other = next(i for i in range(3, 50)
                 if city_traits(seed(i), seed(2))["style"] == base["style"])  # fmt: skip
    other_root = city_traits(seed(other), seed(2))
    other_terrain = city_traits(seed(1), seed(4))
    # Uneven ground also picks the corner the city is seen from.
    land = ("terrain", "slopes", "cliffs", "layout", "view")
    assert {k: v for k, v in base.items() if k not in land} == {
        k: v for k, v in other_terrain.items() if k not in land
    }
    assert [base[k] for k in land[:-1]] == [other_root[k] for k in land[:-1]]


@pytest.mark.parametrize("style", sorted(STYLES))
def test_time_of_day_matches_its_style_rarity_table(style):
    traits = [city_traits(seed(i), seed(0)) for i in range(8000)]
    traits = [t for t in traits if t["style"] == style]
    counts = Counter(t["time_of_day"] for t in traits)
    table = STYLES[style].time_of_day
    total_weight = sum(weight for _, weight in table)
    for name, weight in table:
        expected = len(traits) * weight / total_weight
        assert abs(counts[name] - expected) < expected * 0.2 + 10


def test_styles_weigh_the_same_and_only_cyberpunk_rains():
    counts = Counter(city_traits(seed(i), seed(0))["style"] for i in range(9000))
    assert all(abs(n - 9000 / len(STYLES)) < 9000 / len(STYLES) * 0.1 for n in counts.values())
    rainy = {city_traits(seed(i), seed(0))["style"] for i in range(400)
             if city_traits(seed(i), seed(0))["rain"]}  # fmt: skip
    assert rainy == {"cyberpunk"}


def test_palettes_are_integer_oklch_with_enough_distinct_walls():
    most_lots = max(len(cells) for cells in TEMPLATES.values())
    for name, palette in PALETTES.items():
        walls = palette["walls"]
        assert len(set(walls)) == len(walls) >= most_lots, name
        for lightness, chroma, hue in [*walls, *palette["accents"], palette["roof"],
                                       *palette["trim"]]:  # fmt: skip
            assert 0 <= lightness <= 1000 and 0 <= chroma <= 400 and 0 <= hue < 360


def test_every_palette_is_reachable():
    names = {city_traits(seed(i), seed(0))["palette"]["name"] for i in range(300)}
    assert names == set(PALETTES)


def test_style_follows_root_and_every_style_is_reachable():
    styles = {city_traits(seed(i), seed(0))["style"] for i in range(200)}
    assert styles == set(STYLES)
    assert city_traits(seed(5), seed(0))["style"] == city_traits(seed(5), seed(9))["style"]


def test_every_style_names_known_palettes():
    for name, style in STYLES.items():
        assert {p for p, _ in style.palettes} <= set(PALETTES), name


def test_every_view_is_reachable():
    views = {city_traits(seed(i), seed(0))["view"] for i in range(200)}
    assert views == {name for name, _ in VIEW}
