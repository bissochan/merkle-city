# City plan format (plan_version 7, planner/7)

The plan is the deterministic JSON document produced by the pure-Python core
and translated 1:1 into geometry by the Blender builder. It holds only hashes,
indices and integers; lengths are millimetres. Floats are rejected. The builder
owns shapes and the colours of things the plan does not name (asphalt, glass,
foliage by season), and adds no randomness.

## Versions

- `plan_version`: schema of the document. Bump it when fields change meaning or shape.
- `algorithm`: `planner/<n>`. Bump it whenever the same leaves would produce a different plan.

Both changes require updating the golden hashes in `tests/core/test_plan.py`.

## Hash

The plan hash is `sha256` of the canonical JSON: keys sorted, no whitespace,
ASCII only. Files on disk may be pretty-printed; the hash is always taken over
the canonical form.

## Blocks

A city is a small diorama of 1 to 9 blocks (`isolati`) on a 3 × 3 grid.

- Leaves are grouped into aligned groups of `group_size` = the smallest power of
  two that gives at most 9 groups. Each complete group is a subtree of the
  dataset's merkle tree, and its `seed` is that subtree's root.
- Appending leaves changes only the trailing incomplete group, except when the
  leaf count crosses 9 · 2^k: then `group_size` doubles and the city is regrouped.
- Group `i` is block `i`, on cell `i` of a square spiral from the centre `(0, 0)`
  to `(1, 0)` and counter-clockwise. A block's cell never depends on how many
  blocks exist.
- `grid`: blocks are 48 m square on a 64 m pitch; between them run 16 m street
  corridors (3.5 m sidewalk, 9 m carriageway, 3.5 m sidewalk).

## Streets

- `streets[]`: a corridor on every side of every block, `st_v_i_j` between
  columns i and i+1 for row j (running along y) or `st_h_i_j` between rows j and
  j+1 for column i (running along x); negative indices are written `m1`. `kind` is
  `street`, or `canal` on the canal line. `trees` marks boulevards.
- `intersections[]`: the squares where corridors meet, `x_i_j`; `bridge` is
  true on the canal line.
- Boulevards: each whole grid line is tree-lined with a chance of 2 in 5 drawn
  from the terrain seed, with one species per line; canal quays are always
  tree-lined. Street trees stand in both sidewalks every 8 m; lamps stand
  between them on alternating sides.
- The builder draws sidewalks with curbs, a dashed yellow centre line and
  zebra crossings at both ends of every carriageway.

## Water

From the terrain seed (`traits.terrain`), in absolute coordinates, so appending
data never moves it:

- `inland`: no water.
- `canal`: one grid line next to the centre block (`line`, `["h", j]` or
  `["v", i]` with i, j in {-1, 0}) becomes a canal: its corridors are 3 m quays
  either side of 10 m of water, and its intersections are stone bridges. The
  canal continues across the countryside.
- `seafront`: the sea lies on one `side` beyond the corridors of a full 3 × 3
  city and an 8 m promenade (`site.promenade`).

`water.rects` holds the water; `site.water` the part outside the street corridors.

## Traits

City-wide traits drawn from weighted tables (`core/traits.py`). Atmosphere comes
from `root`, so any data change changes the mood; terrain comes from
`terrain_seed`, so appending data keeps the land.

| trait | values (weight) | seeded by |
|---|---|---|
| `time_of_day` | day 55, sunset 18, dawn 12, night 15 | root |
| `season` | spring 30, summer 30, autumn 25, winter 15 | root |
| `fog` | true 1 in 6 (not rendered yet) | root |
| `architecture` | classic 40, modern 35, mixed 25 | root |
| `palette` | mediterranean 25, pastel 20, pop 20, candy 20, nordic 15 | root |
| `terrain` | inland 40, canal 35, seafront 25 | terrain_seed |

`palette` holds integer OKLCH colours (lightness and chroma in thousandths, hue
in degrees): ten `walls`, four `accents` (awnings, signs, balconies, doors), a
`roof` and two `trim`s (light, dark).

## Block contents

Each block's `kind` is drawn from its own seed:

- `landmark`: the centre block, when the root places a landmark (see below).
- `park` (1 in 6, never the centre block): lawn, two crossing 3 m paths
  (`park.paths`), an optional pond (`park.pond`, 1 in 2), two flower beds
  (`park.beds`), trees and bushes in the quadrants and benches facing the paths.
- `buildings`: lots from a `template` on a 12 × 12 grid of 4 m units, possibly
  transposed: `halves`, `quads`, `rows6`, `rows8`, `L3`, `court` (four buildings
  around a courtyard garden) or `single` (one building on the whole block, set
  back 10 m behind a tree-lined forecourt). Every built lot touches the block
  edge. In templates of three or more lots, a lot may be a pocket `garden`
  (1 in 9) with trees and a bench.

Ids: lots `b<block>_l<k>`, the courtyard `b<block>_court`.

## Buildings

Each `build` lot has a `building` drawn from a stream forked by the lot id, so it
depends only on its block seed and lot. Facade style comes from a separate
stream that also reads the root's `architecture`, so data changes restyle
buildings but never move or resize them. Wall colours are distinct within a block.

| type | floors (centre block) | floor height | front setback | bay |
|---|---|---|---|---|
| rowhouse | 2–3 | 3.2 m | 3.0 m front garden with hedge | 3.2 m |
| walkup | 4–6 (5–7) | 3.2 m | 0 | 3.0 m |
| apartment | 6–9 (7–11) | 3.0 m | 0 | 3.2 m |
| office | 9–14 (12–18) | 3.6 m | 0 | 2.8 m |
| shop | 1–2 | 4.2 m | 0 | 4.0 m |

Types are weighted by lot area (small < 450 m², large ≥ 1000 m²). Lot sides
that face another lot are inset 0.6 m. Fields:

- `fronts`: lot sides on the block edge (`s`, `e`, `n`, `w`), which face a street.
- `tiers`: offices of 9+ floors may step back once (12–20 % per side).
- `colour` (index into `palette.walls`), `accent`, `trim` (0 light, 1 dark).
- `windows`: `single`, `pair`, `band` (ribbon with mullions) or `curtain` (glass wall).
- `cornice`, `string_course`, `balconies` (on fronts), `parapet`: booleans.
- `ground`: `shop` (glass front, `awning` `striped` or `plain`, a sign),
  `lobby` (door with canopy) or `door` (rowhouses).
- `roof`: `flat`, `gable` (rowhouses) or `garden` (planted roof);
  `roof_props`: `[kind, x, y]` with kinds `ac`, `tank`, `antenna`, `skylight`.
- `bay`, `lit_seed`: see "Windows and lighting".

## Windows and lighting

`lighting.lit_permille` gives, per building type, how many windows in a thousand
are lit (0 by day, most at night); `lighting.lamps_on` (all but day) switches
street lights (a real spot light under every lamp head, in the render only, not
in the glb), shop fronts and signs, and landmark lights.

The builder fits `round(length / bay)` bays per wall. Windows are numbered from
0 per building: tier by tier from the ground, walls south, east, north, west,
floors bottom-up, bays along the wall (a `pair` bay counts two windows, a
`band` floor one, a `curtain` cell one; shop and door ground floors on a front
count none). Window `k` is lit when

```
x = (lit_seed + k * 0x9E3779B1) mod 2^32
x ^= x >> 16; x = x * 0x85EBCA6B mod 2^32
x ^= x >> 13; x = x * 0xC2B2AE35 mod 2^32
x ^= x >> 16
lit = x mod 1000 < lit_permille[type]
```

## Landmarks

From the root, so they change with the data:

- With at least 3 blocks, a landmark fills the centre block in 3 cities out of 4:
  `fountain` (30), `ferris_wheel` (20), `chapel` (25) or `clock_tower` (25), with
  four plaza trees and four benches.
- In seafront cities, a `lighthouse` stands at the end of a pier from the
  promenade (2 in 5); its `rect` is the pier.

## Plants, benches, lamps and vehicles

- `plants.variants`: six trees (`round`, `conifer`, `poplar`, `blossom`) and two
  bushes from the terrain seed, with trunk, crown height and radius in mm. The
  builder colours them by `season` (blossom pink in spring, orange in autumn,
  snow in winter).
- `plants.items`: `[x, y, variant, scale_permille]` in parks, gardens,
  forecourts, plazas, boulevards and the countryside (a 7 m jittered grid,
  1 tree in 3 and otherwise a bush 1 in 2).
- `benches`, `lamps`: `[x, y, heading]`.
- `vehicles.items`: `[x, y, heading, type, paint]` in the two lanes of every
  street carriageway, right-hand traffic, denser around the centre block.
  `vehicles.types` gives `[name, length, width, height]`, `vehicles.paints` the
  OKLCH paints and `vehicles.taxi` the taxi colour.

Street props come from the terrain seed and the corridor id, block contents
from the block seed: both stable when appending data. Countryside plants follow
the site, which grows with the city.

## Site

`site` is the diorama slab: the smallest square around the street grid with a
22 m countryside border, widened on a seafront to show the promenade and 30 m
of sea. Streets, intersections and blocks, `site.water`, `site.promenade` and
`site.fill` (countryside) tile the slab exactly.

## Validation

`core/validate.py` checks a whole plan: the ground pieces tile the site; the
street network (streets and intersections, bridges included) is connected;
built lots tile their block, face a street and hold their building; vehicles
stay on carriageways without overlapping; lamps stand on sidewalks or quays;
plants stand on the site, clear of buildings, water and carriageways.
Property tests run it on random datasets, and check that appending a leaf
keeps the water and every complete block other than the centre (which may
become a landmark), apart from the style fields that follow the root.
