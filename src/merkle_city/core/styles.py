"""City styles (docs/plan-format.md, "Styles").

The root picks one style per city, every style weighing the same. A style is the
profile the other traits are drawn from: its tables replace the city-wide ones, so a
style can shift the time of day, the weather, the land and the street layout, and
later its own buildings, palettes and effects. The size of the dataset acts only
within a style.
"""

from dataclasses import dataclass

Table = tuple[tuple[str, int], ...]


@dataclass(frozen=True)
class Style:
    time_of_day: Table
    season: Table
    fog: tuple[int, int]
    """Chance of fog, as (numerator, denominator)."""
    architecture: Table
    palettes: Table
    terrain: Table
    layouts: Table
    free_layout_terrains: tuple[str, ...]
    """Terrains that take any layout; the others (the canal) keep to the grid, whose
    lines they follow."""


CONTEMPORARY = Style(
    time_of_day=(("day", 55), ("sunset", 18), ("dawn", 12), ("night", 15)),
    season=(("spring", 30), ("summer", 30), ("autumn", 25), ("winter", 15)),
    fog=(1, 6),
    architecture=(("modern", 35), ("classic", 40), ("mixed", 25)),
    palettes=(("mediterranean", 25), ("pastel", 20), ("pop", 20), ("nordic", 15),
              ("candy", 20)),
    terrain=(("inland", 25), ("river", 30), ("canal", 10), ("seafront", 20), ("lake", 15)),
    layouts=(("grid", 30), ("warped", 18), ("diagonal", 18), ("radial", 17), ("organic", 17)),
    free_layout_terrains=("inland", "river", "seafront", "lake"),
)  # fmt: skip
"""Today's colourful European city."""

STYLES: dict[str, Style] = {"contemporary": CONTEMPORARY}
STYLE_WEIGHTS: Table = tuple((name, 1) for name in STYLES)
"""Every style weighs the same."""
