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
    rain: tuple[int, int] = (0, 1)
    """Chance of rain, as (numerator, denominator)."""
    scale_bonus: int = 0
    """Added to the dataset's scale for the buildings and parks: a denser style."""
    neon: bool = False
    """Neon on the buildings and holograms over the roofs (core/neon.py)."""
    stretch: tuple[int, int] = (1, 1)
    """Every building is this many times taller (a whole factor, drawn per building), up
    to STRETCH_MAX_FLOORS."""
    port: str = "maybe"
    """A seafront's container port: `maybe` (2 in 3), `always` or `never`."""
    modern: bool = True
    """Cars, buses, traffic lights, bus stops, hydrants, kiosks, bicycles and the railway;
    without them a third of the vehicles are kept, drawn as carts."""
    walls: bool = False
    """City walls with gates on the dry sides (core/rome.py)."""
    walls_chance: tuple[int, int] = (1, 1)
    walls_min_blocks: int = 0
    """Walls only for towns of at least this many blocks."""
    minor_count: tuple[int, int] | None = None
    """How many countryside landmarks, when the style sets its own range."""
    moat: bool = False
    """A moat outside the walls (core/medieval.py)."""
    medieval: bool = False
    """Medieval buildings (core/medieval.py)."""
    rome: bool = False
    """Roman buildings, walls and an aqueduct (core/rome.py)."""
    asian: bool = False
    """Asian buildings, karst pillars and cliff houses (core/asian.py)."""
    mountains: bool = False
    """Steep mountains round the valley instead of soft hills (core/relief.py)."""
    ruins: bool = False
    """An overgrown ruined city (core/ruins.py): no traffic, no street lights."""
    widen_water: int = 100
    """A river's or a lake's width, in percent."""
    futuristic: bool = False
    """Towers of impossible shapes, glass cubes and domes (core/futuristic.py)."""
    solar: bool = False
    """Green towers, condominiums and water plazas (core/solar.py)."""
    vehicle_every: int = 1
    """Keep one vehicle in this many."""
    farm: bool = False
    """A farming town: houses, barns, fields, pens and orchards (core/farm.py)."""
    farmland_counts: dict | None = None
    """The style's own ranges of woods, fields, orchards and pastures."""
    always_major: bool = False
    """The city always has its major landmark, even with few blocks."""
    forest: bool = False
    """Dense forest instead of a scattered meadow in the countryside."""
    town_trees: int = 100
    """Share of the trees in the town that are kept, in percent."""
    major_landmarks: Table = ()
    """The style's own major landmarks, or the usual ones when empty."""
    elevated: bool = False
    """An elevated railway over the streets (core/elevated.py)."""
    skybridges: bool = False
    """Covered walkways between tall buildings (core/neon.py)."""
    slums: bool = False
    """Megablocks, favela blocks and favelas round the city (core/slums.py)."""
    corporate: bool = False
    """A neon ring of a corporation's name round a tall tower (core/neon.py)."""
    metropolis: bool = False
    """Iconic towers, historic walkups, heliports and car parks (core/metropolis.py)."""
    """An elevated railway over the streets (core/elevated.py)."""
    sewers: bool = False
    """Manholes, some steaming, and outfall pipes into the water (core/sewers.py)."""
    lit_percent: int = 100
    """Share of the usual lit windows, in percent."""
    parks: tuple[int, int] | None = None
    """The chance a block is a park, when the style sets its own instead of the usual
    one, which grows rarer with the dataset's scale."""
    trees: bool = True
    """Trees and bushes in the streets, parks and countryside."""
    farmland: bool = True
    """Fields, orchards and woods in the countryside."""
    minor_landmarks: Table = (("radio_mast", 30), ("windmill", 30), ("water_tower", 25),
                              ("observatory", 15))  # fmt: skip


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

CYBERPUNK = Style(
    time_of_day=(("night", 70), ("sunset", 15), ("dawn", 5), ("day", 10)),
    season=(("spring", 30), ("summer", 30), ("autumn", 25), ("winter", 15)),
    fog=(3, 4),
    architecture=(("modern", 70), ("mixed", 30)),
    palettes=(("neon", 1),),
    terrain=(("inland", 20), ("river", 30), ("seafront", 35), ("canal", 10), ("lake", 5)),
    layouts=(("organic", 30), ("warped", 25), ("diagonal", 20), ("grid", 15), ("radial", 10)),
    free_layout_terrains=("inland", "river", "seafront", "lake"),
    rain=(1, 2),
    scale_bonus=4,
    stretch=(2, 4),
    neon=True,
    sewers=True,
    elevated=True,
    skybridges=True,
    corporate=True,
    slums=True,
    lit_percent=55,
    port="always",
    trees=False,
    farmland=False,
    minor_landmarks=(("radio_mast", 55), ("water_tower", 45)),
)  # fmt: skip
"""Dark, crowded towers dressed in neon under pale holographic adverts, on dusty ground
without a tree, mostly at night, in smog and often in the rain."""

METROPOLIS = Style(
    time_of_day=(("day", 60), ("sunset", 20), ("night", 15), ("dawn", 5)),
    season=(("spring", 30), ("summer", 35), ("autumn", 25), ("winter", 10)),
    fog=(1, 12),
    architecture=(("modern", 60), ("mixed", 25), ("classic", 15)),
    palettes=(("metro", 1),),
    terrain=(("seafront", 30), ("river", 30), ("inland", 20), ("lake", 10), ("canal", 10)),
    layouts=(("grid", 45), ("diagonal", 25), ("warped", 15), ("radial", 15)),
    free_layout_terrains=("inland", "river", "seafront", "lake"),
    scale_bonus=3,
    lit_percent=50,
    metropolis=True,
)  # fmt: skip
"""A bright, clean forest of glass towers, each of a recognisable shape, among historic
walkups and green parks, mostly by day."""

ROME = Style(
    time_of_day=(("day", 60), ("sunset", 25), ("dawn", 10), ("night", 5)),
    season=(("summer", 45), ("spring", 25), ("autumn", 25), ("winter", 5)),
    fog=(1, 12),
    architecture=(("classic", 1),),
    palettes=(("roman", 1),),
    terrain=(("river", 40), ("inland", 25), ("seafront", 25), ("lake", 10)),
    layouts=(("grid", 60), ("warped", 25), ("radial", 15)),
    free_layout_terrains=("inland", "river", "seafront", "lake"),
    port="never",
    modern=False,
    parks=(1, 20),
    walls=True,
    rome=True,
    major_landmarks=(("forum", 25), ("amphitheatre", 20), ("grand_temple", 15),
                     ("roman_theatre", 15), ("circus", 10), ("triumphal_arch", 5),
                     ("colonnade", 5), ("column", 5)),
    minor_landmarks=(("villa", 60), ("tholos", 40)),
)  # fmt: skip
"""A Roman town of tiled insulae, domus, temples and baths inside its walls, an
amphitheatre or a grand temple at its heart and an aqueduct striding in."""

MEDIEVAL = Style(
    time_of_day=(("day", 50), ("sunset", 25), ("dawn", 15), ("night", 10)),
    season=(("spring", 25), ("summer", 25), ("autumn", 30), ("winter", 20)),
    fog=(1, 4),
    architecture=(("classic", 1),),
    palettes=(("medieval", 1),),
    terrain=(("river", 40), ("inland", 30), ("lake", 15), ("seafront", 15)),
    layouts=(("organic", 50), ("warped", 30), ("radial", 20)),
    free_layout_terrains=("inland", "river", "seafront", "lake"),
    port="never",
    modern=False,
    parks=(1, 12),
    walls=True,
    walls_chance=(3, 10),
    walls_min_blocks=6,
    minor_count=(1, 3),
    moat=True,
    medieval=True,
    major_landmarks=(("castle", 1),),
    always_major=True,
    forest=True,
    town_trees=15,
    minor_landmarks=(("gallows", 45), ("windmill", 30), ("farmstead", 25)),
)  # fmt: skip
"""A walled medieval town of half-timbered houses round a castle or a cathedral, with
its market square, its gallows outside the gates and mills in the fields."""

COUNTRYSIDE = Style(
    time_of_day=(("day", 60), ("sunset", 25), ("dawn", 10), ("night", 5)),
    season=(("summer", 35), ("autumn", 35), ("spring", 25), ("winter", 5)),
    fog=(1, 10),
    architecture=(("classic", 1),),
    palettes=(("farm", 1),),
    terrain=(("inland", 40), ("river", 30), ("lake", 20), ("seafront", 10)),
    layouts=(("grid", 40), ("warped", 30), ("organic", 30)),
    free_layout_terrains=("inland", "river", "seafront", "lake"),
    port="never",
    modern=False,
    parks=(1, 4),
    farm=True,
    farmland_counts={"woods": (1, 2), "fields": (5, 9), "orchards": (2, 3),
                     "pastures": (2, 4)},
    minor_count=(2, 4),
    major_landmarks=(("grain_elevator", 50), ("chapel", 30), ("water_tower", 20)),
    minor_landmarks=(("wind_pump", 30), ("windmill", 25), ("wind_turbine", 20),
                     ("farmstead", 25)),
)  # fmt: skip
"""A small farming town among fields, orchards and pastures: wooden houses with porches,
red barns and silos, tractors on dirt roads."""

SOLARPUNK = Style(
    time_of_day=(("day", 65), ("sunset", 20), ("dawn", 10), ("night", 5)),
    season=(("spring", 35), ("summer", 35), ("autumn", 20), ("winter", 10)),
    fog=(1, 6),
    architecture=(("modern", 1),),
    palettes=(("solar", 1),),
    terrain=(("river", 30), ("seafront", 30), ("lake", 25), ("inland", 15)),
    layouts=(("warped", 30), ("organic", 25), ("radial", 25), ("grid", 20)),
    free_layout_terrains=("inland", "river", "seafront", "lake"),
    port="never",
    scale_bonus=2,
    parks=(1, 10),
    solar=True,
    elevated=True,
    skybridges=True,
    vehicle_every=3,
    farmland_counts={"woods": (1, 2), "fields": (1, 2), "orchards": (3, 5), "pastures": (0, 0)},
    minor_count=(1, 3),
    major_landmarks=(("supertrees", 40), ("biodome", 30), ("geodesic", 15), ("wind_tower", 15)),
    minor_landmarks=(("wind_turbine", 60), ("greenhouse_farm", 40)),
)  # fmt: skip
"""A dense city of green towers and condominiums wrapped in gardens, with water plazas,
supertrees and glass domes, a light tram and skybridges."""

FUTURISTIC = Style(
    time_of_day=(("day", 70), ("sunset", 15), ("night", 10), ("dawn", 5)),
    season=(("summer", 40), ("spring", 30), ("autumn", 20), ("winter", 10)),
    fog=(1, 12),
    architecture=(("modern", 1),),
    palettes=(("future", 1),),
    terrain=(("seafront", 35), ("lake", 25), ("river", 25), ("canal", 15)),
    layouts=(("radial", 30), ("warped", 25), ("grid", 25), ("organic", 20)),
    free_layout_terrains=("inland", "river", "seafront", "lake"),
    port="never",
    scale_bonus=2,
    parks=(1, 8),
    futuristic=True,
    elevated=True,
    farmland_counts={"woods": (1, 2), "fields": (0, 1), "orchards": (1, 2), "pastures": (0, 0)},
    minor_count=(1, 3),
    major_landmarks=(("space_needle", 30), ("sphere", 25), ("sculpture_fountain", 25),
                     ("sky_arch", 20)),
    minor_landmarks=(("spaceport", 35), ("solar_field", 35), ("radar", 30)),
)  # fmt: skip
"""A bright retro-futuristic city of white, glass and turquoise: towers of impossible
shapes, glass cubes and domes, a monorail, flying shuttles and water everywhere."""

RUINS = Style(
    time_of_day=(("day", 55), ("sunset", 25), ("dawn", 15), ("night", 5)),
    season=(("summer", 40), ("spring", 30), ("autumn", 25), ("winter", 5)),
    fog=(1, 8),
    architecture=(("classic", 1),),
    palettes=(("ruin", 1),),
    terrain=(("river", 45), ("lake", 35), ("seafront", 20)),
    layouts=(("organic", 35), ("warped", 30), ("radial", 20), ("grid", 15)),
    free_layout_terrains=("inland", "river", "seafront", "lake"),
    port="never",
    modern=False,
    parks=(1, 4),
    ruins=True,
    widen_water=170,
    farmland_counts={"woods": (3, 5), "fields": (0, 0), "orchards": (0, 0), "pastures": (0, 0)},
    forest=True,
    minor_count=(2, 4),
    major_landmarks=(("step_pyramid", 30), ("waterfall_temple", 30), ("ruined_arena", 20),
                     ("great_gate", 20)),
    minor_landmarks=(("broken_tower", 35), ("stone_circle", 35), ("broken_aqueduct", 30)),
)  # fmt: skip
"""An ancient city overgrown by nature: broken colonnades, walls and arches among sand,
grass, palms and wide water."""

ASIAN = Style(
    time_of_day=(("day", 50), ("sunset", 20), ("dawn", 15), ("night", 15)),
    season=(("spring", 40), ("autumn", 30), ("summer", 20), ("winter", 10)),
    fog=(1, 3),
    architecture=(("classic", 1),),
    palettes=(("asian", 1),),
    terrain=(("river", 40), ("lake", 35), ("seafront", 15), ("inland", 10)),
    layouts=(("grid", 35), ("organic", 30), ("warped", 20), ("radial", 15)),
    free_layout_terrains=("inland", "river", "seafront", "lake"),
    port="never",
    modern=False,
    parks=(1, 8),
    walls=True,
    walls_chance=(1, 2),
    walls_min_blocks=6,
    asian=True,
    mountains=True,
    farmland_counts={"woods": (2, 3), "fields": (3, 5), "orchards": (1, 2), "pastures": (0, 0)},
    forest=True,
    minor_count=(2, 3),
    major_landmarks=(("pagoda", 30), ("tenshu", 25), ("sect_hall", 25), ("lake_pavilion", 20)),
    always_major=True,
    minor_landmarks=(("hanging_temple", 30), ("peak_pavilion", 25), ("waterfall_shrine", 25),
                     ("paifang", 20)),
)  # fmt: skip
"""A town of Japan, China and the murim in a valley among steep mountains and karst
pillars: curved tiled roofs, pagodas, temples, training yards, cherry trees and paddies."""

STYLES: dict[str, Style] = {"contemporary": CONTEMPORARY, "cyberpunk": CYBERPUNK,
                            "metropolis": METROPOLIS, "rome": ROME, "medieval": MEDIEVAL,
                            "countryside": COUNTRYSIDE, "solarpunk": SOLARPUNK,
                            "futuristic": FUTURISTIC, "ruins": RUINS,
                            "asian": ASIAN}  # fmt: skip
STYLE_WEIGHTS: Table = tuple((name, 1) for name in STYLES)
"""Every style weighs the same."""
