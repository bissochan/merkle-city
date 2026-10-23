# City plan format (plan_version 4, planner/4)

The plan is the deterministic JSON document produced by the pure-Python core
and translated 1:1 into geometry by the Blender builder. It holds only hashes,
indices and integers; lengths are millimetres. Floats are rejected.

## Versions

- `plan_version`: schema of the document. Bump it when fields change meaning or shape.
- `algorithm`: `planner/<n>`. Bump it whenever the same leaves would produce a different plan.

Both changes require updating the golden hashes in `tests/core/test_plan.py`.

## Hash

The plan hash is `sha256` of the canonical JSON: keys sorted, no whitespace,
ASCII only. Files on disk may be pretty-printed; the hash is always taken over
the canonical form.

## Neighbourhoods

- Leaves are grouped into aligned blocks of `block_size` = the smallest power of
  two that gives at most 64 blocks. Each complete block is a subtree of the
  dataset's merkle tree, and its `seed` is that subtree's root.
- Appending leaves changes only the trailing incomplete block, except when the
  leaf count crosses 64 · 2^k: then `block_size` doubles and the city is regrouped.
- Blocks take the cells of a square spiral in order, starting at the centre
  `(0, 0)`, going to `(1, 0)` and counter-clockwise ring by ring. Cells that are
  mostly under water are skipped. Water depends only on the first leaf, so a
  cell never depends on how many neighbourhoods exist.
- `ring` is the cell's Chebyshev distance from the centre, used for zoning.
- Cells are `neighbourhood_size` square, centred on `cell × (neighbourhood_size + avenue_width)`,
  so neighbouring cells are separated by one avenue.
- `ground`: the dry part of the cell plus half an avenue on each side.

## Traits

City-wide traits drawn from weighted tables (weights in `core/traits.py`).
Atmosphere comes from `root`, so any data change changes the mood; terrain
comes from `terrain_seed`, so appending data keeps the land.

| trait | values (weight) | seeded by |
|---|---|---|
| `time_of_day` | day 50, sunset 20, dawn 15, night 15 | root |
| `season` | spring 30, summer 30, autumn 25, winter 15 | root |
| `fog` | true 1 in 5 | root |
| `architecture` | modern 40, classic 35, mixed 25 | root |
| `palette.scheme` | analogous 40, complementary 30, triadic 20, monochrome 10 | root |
| `terrain` | inland 40, river 35, coast 25 | terrain_seed |

`palette.oklch` maps the roles `wall_a`, `wall_b`, `wall_c`, `roof`, `accent`,
`ground` to `[L, C, H]`: lightness and chroma in thousandths of OKLCH, hue in degrees.

## Water

Water comes from `terrain_seed` and is placed in absolute coordinates, clipped
to a fixed world extent (10 cell pitches from the centre).

- `inland`: no water.
- `river`: a straight band 40–70 m wide that `flow`s along `x` or `y`, centred
  up to 300 m from the city centre.
- `coast`: the sea covers everything beyond a coastline on one `side`
  (`north`, `east`, `south`, `west`), 1.6–3.4 cell pitches from the centre.
  The centre cell is always dry.

Roads, blocks and lots are planned on dry land first and then clipped:

- A road running perpendicular to a river keeps its wet part as a bridge
  candidate; any other wet road part is removed. Dry road pieces narrower than
  6 m across the road are not roads and are removed.
- Avenue pieces that touch no dry cell land (cut off by water) are removed.
- Blocks keep their dry pieces. Pieces under 20 m on their short side become
  sidewalk with no lots.
- Lots are cut from dry pieces. A `build` or `field` lot with no road on any
  side (it faces only water) becomes a waterfront `park`.

## Avenues

`avenues[]` are explicit segments on the cell grid next to at least one
occupied cell. `av_v_i_j` runs along y between columns i and i+1 for row j;
`av_h_i_j` runs along x between rows j and j+1 for column i (negative indices
are written `m3`). Each spans one pitch, so consecutive segments meet end to end.

## Bridges

Bridge candidates from avenues and streets are merged when they share a
cross-section and meet end to end, and kept only when both ends rest on a dry
road. Each bridge runs perpendicular to the river's flow.

| style | weight | allowed span |
|---|---|---|
| `beam` | 40 | any |
| `arch` | 35 | up to 60 m |
| `suspension` | 25 | from 45 m |

The style is drawn from `terrain_seed` and the bridge's road id, so it is
stable when appending data.

## Districts

Each neighbourhood is filled from its own seed:

- `zone` by ring: 0 centre, 1 mixed, 2–3 residential, 4+ green.
- `regularity` 0–100: how far street cuts may move from the middle of a block.
- Streets: the cell is cut recursively across its longer side until blocks are
  at most 80 × 160 m; blocks are never thinner than 30 m. Cuts are 12 m
  `street`s; from depth 2 in centre and mixed zones they are 6 m pedestrian
  `lane`s. Every cut spans its whole parent, so streets end on another street
  or an avenue.
- Lots: a block is split into one strip (short side under 40 m) or two strips
  along its long side, each cut into lots of zone-dependent width (centre
  25–40 m, mixed 18–30 m, residential 14–22 m, green 30–60 m).
- `use`: `build` in built zones and `field` in the green belt, with a 1 in 10
  per-lot exception (`park` in built zones, `build` in the green belt).
  Neighbourhoods in rings 0–1 turn the dry block nearest their centre into a
  `plaza`; every 4th neighbourhood (`index % 4 == 3`) turns its largest
  remaining dry block into a `park`.
- Ids are stable and double as Blender object names: `qNN_sNN` (street),
  `qNN_bNN` (block), `qNN_bNN_lNN` (lot).

## Buildings

Every `build` lot has a `building`, drawn from a stream forked by the lot id,
so it depends only on its neighbourhood seed and lot.

| zone | type weights |
|---|---|
| centre | tower 45, apartment 35, shop 20 |
| mixed | apartment 50, shop 30, tower 10, house 10 |
| residential | house 75, apartment 15, shop 10 |
| green | house 100 |

| type | floors | floor height | setback |
|---|---|---|---|
| house | 1–3 | 3.0 m | 3.0 m, footprint capped at 10–16 m per side |
| apartment | 4–9 | 3.0 m | 1.5 m |
| shop | 1–2 | 4.0 m | 0.5 m |
| tower | 12–24 (20–40 in ring 0) | 3.5 m | 3.0 m |

- `tiers`: stacked boxes from the ground (`z` in mm above the sidewalk). Towers
  have 1–3 tiers, each upper tier inset by 10–20% per side; other types have one.
  No side is ever under 6 m.
- `wall`: palette role; shops use `accent`, the rest one of `wall_a`, `wall_b`, `wall_c`.
- `roof`: `flat`, or `gable` with `ridge` (`x` or `y`, along the longer side)
  and `height` (40–70% of half the span). Only houses and apartments get gables,
  with a chance set by the city's `architecture` trait (house: classic 90%,
  mixed 65%, modern 40%; apartment: classic 50%, mixed 25%, modern never).
  Roofs use a separate stream, so the root restyles roofs but never moves or
  resizes a building.

## Validation

`core/validate.py` checks a whole plan: no road, block or lot under water; no
block overlapping a road or bridge; no overlapping lots; every `build` lot
touching a dry road; buildings inside their lots; bridges over water; and one
connected road network (avenues, streets, lanes and bridges). Property tests run
it on random datasets, and check that appending a leaf keeps the water and every
complete neighbourhood (except roof styles, which follow the root).

## Fields

| field | meaning |
|---|---|
| `root` | dataset merkle root (hex): seeds atmosphere and traits |
| `leaf_count` | number of leaves |
| `block_size` | leaves per neighbourhood |
| `terrain_seed` | first leaf hash (hex): seeds terrain, water and bridges |
| `traits` | see "Traits" |
| `neighbourhood_size`, `avenue_width` | mm |
| `bounds.min`, `bounds.max` | extent of the occupied cells in mm, `[x, y]` |
| `water` | `kind`, `flow` (river), `side` (coast), `rects[]` |
| `avenues[]` | `id`, `rect` (planned), `land[]` (dry pieces) |
| `bridges[]` | `id`, `road` id, `rect`, `axis`, `span`, `style` |
| `neighbourhoods[].index` | block index (leaf order) |
| `neighbourhoods[].leaves` | `[start, end)` leaf indices |
| `neighbourhoods[].complete` | false only for a short trailing block |
| `neighbourhoods[].seed` | block subtree root (hex) |
| `neighbourhoods[].cell`, `ring` | spiral cell and its ring |
| `neighbourhoods[].min`, `max` | cell extent in mm |
| `neighbourhoods[].ground[]` | dry ground pieces |
| `neighbourhoods[].zone`, `regularity` | see "Districts" |
| `neighbourhoods[].streets[]` | `id`, `kind` (`street` or `lane`), `rect`, `land[]` |
| `neighbourhoods[].blocks[]` | `id`, `rect`, `land[]` |
| `neighbourhoods[].lots[]` | `id`, `block` id, `use`, `rect`, and `building` for `build` lots |
| `building` | `type`, `floors`, `wall`, `tiers[]` (`rect`, `z`, `floors`), `roof` |
