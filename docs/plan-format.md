# City plan format (plan_version 32, planner/32)

The plan is the deterministic JSON document produced by the pure-Python core
and translated 1:1 into geometry by the Blender builder. It holds only hashes,
indices and integers; lengths are millimetres. Floats are rejected. The builder
owns shapes and the colours of things the plan does not name (asphalt, glass,
foliage by season), and adds no randomness.

## Geometry

A `rect` is `[x0, y0, x1, y1]`, axis-aligned. A `polygon` is a list of `[x, y]`
vertices, counter-clockwise, without repeating the first one; a polyline (`points`)
is a list of at least two. Lengths along a polyline add up its segments, each
rounded down to the millimetre (`isqrt`); a point `s` mm along a segment and a
point offset across it (positive to the left, looking along the line) are
rounded to the nearest millimetre, so the plan and the validator always agree
(`core/poly.py`). Headings are whole degrees, 0 along +x and 90 along +y.

## Versions

- `plan_version`: schema of the document. Bump it when fields change meaning or shape.
- `algorithm`: `planner/<n>`. Bump it whenever the same leaves would produce a different plan.

Both changes require updating the golden hashes in `tests/core/test_plan.py`.

## Hash

The plan hash is `sha256` of the canonical JSON: keys sorted, no whitespace,
ASCII only. Files on disk may be pretty-printed; the hash is always taken over
the canonical form.

## Blocks

A city is a small diorama of 1 to 9 blocks (`isolati`) in the nine cells of its
layout (a 3 × 3 grid, warped or not, organic lanes, diagonal avenues or a radial
plan; see Streets).

`source` is `leaves` for a city built from a dataset, or `root` for one built from
a bare merkle root (`--root`): then the leaves are 1–9 stand-ins, one per block,
`sha256("merkle-city/root-leaf/v1" || root || u32be(i))`, and `root` is the given
root rather than theirs, so the atmosphere and the landmarks follow it while the
stand-ins seed the blocks and the terrain. `leaf_count` counts the stand-ins.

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
- `scale` (0–4) tells how big the dataset is: `log2(group_size) // 3`, capped at 4,
  a step for every 8-fold growth (up to 36 leaves: 0; up to 288: 1; up to 2304:
  2; up to 18 432: 3; more: 4). It changes only when the city is
  regrouped. Bigger cities have taller buildings (extra floors by type: walkup
  0/0/1/1/2, apartment 0–4, office 0/2/4/7/10, skyscraper 0/2/5/8/12), more
  offices and skyscrapers on large lots, denser traffic (gaps × 4 / (4 + scale)),
  fewer parks (1 in 6 + 4 · scale), always a major landmark from scale 2, and up
  to `scale // 2` more countryside landmarks.

## Streets

The street network is a graph: intersections are its nodes and street corridors
its edges. The layout (`traits.layout`, `core/layouts.py`) draws the potential
network of all nine cells, from the terrain seed only: node centres, centre lines
from one node's centre to another's, and the node cycles around each cell. A city
keeps the corridors beside its blocks and the intersections they reach, so
appending data never moves a street. Layouts:

- `grid`: straight corridors between 48 m square blocks;
- `warped`: the grid's intersections moved up to 6 m and its streets bowed up to
  8 m (a Bézier curve sampled in 6 segments);
- `organic`: moved up to 10 m and bowed both ways (an S curve in 8 segments), like
  old lanes; a curve is flattened by thirds until neither edge of its corridor
  folds back;
- `diagonal`: the grid cut by the main diagonal (2), the other one (2) or both (1),
  from corner to corner of the nine cells; the blocks it crosses split into two
  triangles (four in the centre, where two diagonals cross at a new node `x_c`);
- `radial`: a round centre block inside a ring road 35 m from the centre, eight
  radial streets at 22.5 + 45 · k degrees, and an outer ring at 99 m; the other
  eight cells are wedges, counter-clockwise from +x. Arcs are sampled every 4.5
  degrees, as integer points along unit vectors from the whole-degree table.

`core/network.py` turns the potential network into ground pieces that share every
vertex they have in common, so they tile exactly. Each corridor is 16 m wide;
around each intersection, the left edge of one corridor and the right edge of the
next (counter-clockwise) meet at a corner (or, when they run on in a straight line,
at the node's own offsets; when the two edges would meet more than 12 m from the
node, as at a sharp outer corner, the corner is cut off between the two segment ends
instead); a corridor ends at a cut across it as far from the node
as its farther corner (on the corner itself, on that side); the intersection's
polygon runs through the cuts and corners, and each block along the corridors and
through their corners. Positions along an edge's offset lines are exact fractions,
so every piece takes the same vertices of a shared edge.

- `streets[]`: a corridor on every side of every block. On the grid, `st_v_i_j`
  runs north between columns i and i+1 for row j and `st_h_i_j` east between
  rows j and j+1 for column i (negative indices are written `m1`); diagonal
  avenues are `st_dm_k` and `st_da_k`, radial streets `st_ri_k`, `st_rr_k` and
  `st_ro_k` (inner ring, ray, outer ring). `from` and `to` name the intersections
  at its ends; `points` is its centre line, from its cut at `from` to its cut at
  `to`; `polygon` its outline, 8 m either side of the centre line, ending at the
  cuts (aslant where corridors meet at an angle). `bridges` lists `[start, end]`
  spans (mm along the centre line, from its start) where it crosses the river.
- `intersections[]`: where corridors meet, with its centre `point`, its `polygon`
  and `sidewalks`, a walkway square at each end of a corridor's edges, 3.5 m along
  that edge into the intersection and 3.5 m along the next corridor's edge (or
  across its own end when none follows); `bridge` is true on the canal line or
  where the river passes; `roundabout` (or null) holds the radii of its `island`
  and of its `ring` and the island's `feature`.
- Roundabouts (`core/layouts.py`) are chosen on the potential network, from the
  terrain seed: an intersection of four or more streets, each at least 40 m long,
  none next to another roundabout, nowhere on the canal or within 30 m of the
  river's water, is one with a chance of 1 in 6 (grid, diagonal), 1 in 4 (warped)
  or 1 in 5 (organic), and always where five or more streets meet (where diagonal
  avenues cross). Its corridors stop at least 14 m from its middle, and each corner
  narrower than 135 degrees is cut off straight from one corridor's end to the next,
  so the blocks around lose a corner (a grid block that does is cut into lots like
  a polygonal one). Its `sidewalks` are 3.5 m strips along the cut-off corners. The
  `ring` runs from the island out to the nearest edge of the intersection less a
  sidewalk; the island is 5 m across, or the ring less 6 m when that is more; when
  the ring would be narrower than 4.5 m the intersection is an ordinary one. The
  island holds a `fountain` 30, `flowers` 30, a `tree` 20 (a plant) or a `statue`
  20, and 0–3 cars, vans or taxis go round it anticlockwise, 45 degrees apart,
  between the island and the outside of the ring. Roundabouts have no traffic
  lights; the builder draws a kerb and a white line round the island. Grid intersections are `x_i_j` (`i`, `j`: where columns
  i/i+1 and rows j/j+1 meet).
- Not every corridor is a street, so the city is not a checkerboard. Kinds come
  from the terrain seed and the corridor's line and id:
  - the outer ring (corridors beside one occupied block) is always driveable:
    `street` 80, `lane` 20;
  - corridors between two blocks: `street` 45, `pedestrian` 25, `lane` 15,
    `garden` 15 (a linear park that joins the two blocks into a superblock);
  - a whole line (a grid line, a ring, a ray) is a `boulevard` (tree-lined median)
    with a chance of 1 in 6, and a diagonal avenue with 1 in 2; an avenue that is
    not a boulevard is a `street` or a `lane`, as on the outer ring;
  - the canal line is a `canal`;
  - if the driveable corridors still do not form one network (when the canal
    takes an outer corridor), pedestrian ways and gardens become streets, in id
    order, until they do.
- `grid.profiles[kind]` is each kind's cross-section as `[surface, width]`
  strips from the corridor's right edge to its left one, 16 m in total: `street`
  sidewalk 3.5 / road 9 / sidewalk 3.5;
  `boulevard` sidewalk 3 / road 3.5 / median 3 / road 3.5 / sidewalk 3; `lane`
  sidewalk 3 / verge 2 / road 6 / verge 2 / sidewalk 3; `pedestrian` paving 16;
  `garden` lawn 6.5 / paving 3 / lawn 6.5; `canal` quay 3 / water 10 / quay 3.
- Things along a corridor are placed by distance along its centre line and
  offset across it. Trees line boulevards (both sidewalks and the median), lanes
  (verges), pedestrian ways and canal quays every 8 m, one species per line;
  gardens are planted freely. Lamps stand every 16 m from 8 m along, between the
  trees on alternating sides, their arms reaching across the corridor; nothing
  placed by distance comes within 4 m of a corridor's end. Pedestrian ways and gardens get
  benches; only driveable kinds get traffic.
- The builder draws curbs, zebra crossings at both ends of every carriageway, a
  dashed centre line (yellow on streets, white on lanes) and paving joints.

## Water

From the terrain seed (`traits.terrain`), in absolute coordinates, so appending
data never moves it:

- `inland`: no water.
- `river`: a natural river 10–16 m wide with 0–5 bends (`water.river`: `flow`
  axis, `width`, `bends`, `bank`, `points`). Control points run across ±150 m
  along the flow; each bend swings the course 25–45 m to alternate sides of its
  axis. The course is smoothed with three rounds of integer Chaikin subdivision,
  so plan and builder share the same polyline, and all distance tests are exact
  integer arithmetic. Nothing is built, planted or parked within the water plus
  a 3 m bank: such lots become riverside gardens, a block entirely by the water
  becomes a park, and vehicles keep 8 m away. The builder carves the channel
  out of the ground with a boolean (Blender runs single-threaded so the result
  is deterministic): its cross-section is a trapezoid, so the banks slope from
  the bed up to the ground within the 3 m bank, muddy at the waterline and
  grassy above. It lays the water and reeds, and draws a deck, parapets and a
  stone vault over every bridge span.
- `lake`: a closed river (`water.river` with `closed` true, `bends` 0): a short wide
  centre line of 2–4 points, 14–22 m apart along an axis at a whole degree, each
  moved up to 6 m across it, around a middle 115–150 m from the city's centre in
  a whole-degree direction, and 36–56 m wide. Its water is everything within half
  its width of that line, so its shore is a soft rounded outline (round, bean-shaped
  or long) and every rule of the river (banks, bridges, riverside gardens and parks,
  vehicles 8 m away, flat relief) applies to it as it is. The slab widens to hold it
  with 15 m of countryside beyond. A jetty runs out from the shore on the side away
  from the city (along the axis of the lake's middle that points away from the
  centre), with two rowboats moored at it; 2–4 rowboats float near its points and
  1–3 flocks of ducks swim on it. The builder draws its shore round both ends.
- `canal`: one grid line next to the centre block (`line`, `["h", j]` or
  `["v", i]` with i, j in {-1, 0}) becomes a canal: its corridors are 3 m quays
  either side of 10 m of water, and its intersections are stone bridges. The
  canal continues across the countryside.
- `seafront`: the sea lies on one `side` beyond an 8 m promenade
  (`site.promenade`) that starts where the whole potential street network of the
  layout ends on that side (on the grid, beyond the corridors of a full 3 × 3 city),
  so it never moves when data is appended. The canal keeps to the grid, whose lines
  it follows.

`water.rects` holds the water; `site.water` the part outside the street corridors.

## Traits

City-wide traits drawn from weighted tables (`core/traits.py`). The `style` comes
from `root` (stream `style`), every style weighing the same, and every other trait
is drawn from that style's own tables (`core/styles.py`). Atmosphere comes from
`root` too, so any data change changes the mood; terrain and layout come from
`terrain_seed`, so appending data keeps the land as long as the style stays.

| trait | values (weight) | seeded by |
|---|---|---|
| `style` | contemporary 1, cyberpunk 1, metropolis 1, rome 1, medieval 1, countryside 1, solarpunk 1, futuristic 1, ruins 1, asian 1 | root |
| `time_of_day` | day 55, sunset 18, dawn 12, night 15 | root |
| `season` | spring 30, summer 30, autumn 25, winter 15 | root |
| `fog` | true 1 in 6 | root |
| `rain` | never (cyberpunk: 1 in 2) | root |
| `architecture` | classic 40, modern 35, mixed 25 | root |
| `palette` | mediterranean 25, pastel 20, pop 20, candy 20, nordic 15 | root |
| `view` | southeast, southwest, northwest, northeast, 25 each; on uneven ground a corner that sees the hillside climb across the picture, or the one opposite the main crest; over a cliff one of the two that face the sea | root (the choice: terrain_seed) |
| `terrain` | river 30, inland 25, seafront 20, lake 15, canal 10 | terrain_seed |
| `slopes` | flat 75, smooth 13, rocky 12, in every style | terrain_seed |
| `cliffs` | true for a seafront that is not flat | terrain_seed |
| `layout` | grid 30, warped 18, diagonal 18, radial 17, organic 17 (canal: grid) | terrain_seed |

The values above are those of `contemporary`, today's colourful European city.
`cyberpunk` draws from its own tables: night 70, sunset 15, day 10, dawn 5; fog 3 in
4; rain 1 in 2; architecture modern 70, mixed 30; palette `neon`; terrain seafront 35,
river 30, inland 20, canal 10, lake 5; layout organic 30, warped 25, diagonal 20, grid
15, radial 10; minor landmarks radio mast 55, water tower 45. `metropolis`: day 60,
sunset 20, night 15, dawn 5; spring 30, summer 35, autumn 25, winter 10; fog 1 in 12;
architecture modern 60, mixed 25, classic 15; palette `metro`; terrain seafront 30,
river 30, inland 20, lake 10, canal 10; layout grid 45, diagonal 25, warped 15, radial
15. `rome`: day 60, sunset 25, dawn 10, night 5; summer 45, spring 25, autumn 25,
winter 5; fog 1 in 12; architecture classic; palette `roman`; terrain river 40, inland
25, seafront 25, lake 10; layout grid 60, warped 25, radial 15; major landmarks forum 25,
amphitheatre 20, grand temple 15, theatre 15, circus 10, triumphal arch 5, colonnade 5,
honorary column 5; minor landmarks villa 60, tholos 40. `medieval`: day 50, sunset 25,
dawn 15, night 10; autumn 30, spring 25, summer 25, winter 20; fog 1 in 4; palette
`medieval`; terrain river 40, inland 30, lake 15, seafront 15; layout organic 50, warped
30, radial 20; the major landmark is always a castle, even with few blocks; 1–3
countryside landmarks: gallows 45, windmill 30, farmstead 25. `countryside`: day 60,
sunset 25, dawn 10, night 5; summer 35, autumn 35, spring 25, winter 5; fog 1 in 10;
palette `farm`; terrain inland 40, river 30, lake 20, seafront 10; layout grid 40, warped
30, organic 30; major landmarks grain elevator 50, chapel 30, water tower 20; 2–4
countryside landmarks: wind pump 30, windmill 25, wind turbine 20, farmstead 25.
`solarpunk`: day 65, sunset 20, dawn 10, night 5; spring 35, summer 35, autumn 20, winter
10; fog 1 in 6; palette `solar`; terrain river 30, seafront 30, lake 25, inland 15;
layout warped 30, organic 25, radial 25, grid 20; major landmarks supertrees 40, biodome
30, geodesic dome 15, wind tower 15; 1–3 countryside landmarks: wind turbine 60,
greenhouse farm 40. `futuristic`: day 70, sunset 15, night 10, dawn 5; summer 40,
spring 30, autumn 20, winter 10; fog 1 in 12; palette `future`; terrain seafront 35,
lake 25, river 25, canal 15; layout radial 30, warped 25, grid 25, organic 20; major
landmarks space needle 30, sphere 25, sculpture fountain 25, sky arch 20; 1–3
countryside landmarks: spaceport 35, solar field 35, radar 30. `ruins`: day 55, sunset
25, dawn 15, night 5; summer 40, spring 30, autumn 25, winter 5; fog 1 in 8; palette
`ruin`; terrain river 45, lake 35, seafront 20, a river or lake 70% wider; layout organic
35, warped 30, radial 20, grid 15; major landmarks step pyramid 30, waterfall temple 30,
ruined arena 20, great gate 20; 2–4 countryside landmarks: broken tower 35, stone circle
35, broken aqueduct 30. `asian`: day 50, sunset 20, dawn 15, night 15; spring 40,
autumn 30, summer 20, winter 10; fog 1 in 3; palette `asian`; terrain river 40, lake 35,
seafront 15, inland 10; layout grid 35, organic 30, warped 20, radial 15; major landmarks
(always one) pagoda 30, tenshu (a castle keep) 25, sect hall 25, lake pavilion 20; 2–3
countryside landmarks: hanging temple 30, peak pavilion 25, waterfall shrine 25, paifang
20. A winding layout (warped
or organic) whose intersections would fold over themselves is drawn afresh, from the
stream `layout/<name>/<attempt>`, up to 5 times.

## Styles

A style (`core/styles.py`) is a profile: the tables above and what the city adds to
or leaves out of today's look. `cyberpunk`:

- Buildings and parks take the dataset's scale plus 4 (capped at 4): more offices
  and skyscrapers. Then every building is stretched a whole 2–4 times taller (drawn
  per lot from the root, stream `stretch`), at most 60 floors: every tier's `z` and
  `floors` scale together.
- No trees or bushes anywhere (`plants.items` is empty), no fields, orchards or woods.
  Lit windows are 55 % of the usual share (`lighting.lit_permille`).
- A seafront always has its port.
- **Neon** (`core/neon.py`): every walkup, apartment, office and shop gets `neon`
  (null for the others): `{colour, bands, edges, sign, billboard}`, `colour` and the
  sign's and billboard's colours index the palette's accents; `bands` a glowing band
  every that many floors (3 in 5 buildings, 2–4), `edges` strips up the corners (1 in
  2, from 4 floors), `sign` a vertical blade sign on the first street front `{colour,
  at, broken}` (`at` permille along the wall, 2 in 3), `billboard` a billboard on a
  flat roof (1 in 3).
- **Holograms** (`holograms`): on the 1–3 tallest flat roofs (or skyscrapers), a stack
  of 3–6 panels 10–16 m wide and 70–140 m tall in all, `{lot, point, heading, z,
  height, width, panels}`, each panel an OKLCH colour: one pale, nearly grey tint per
  hologram, a little lighter or dimmer from panel to panel.
- **Corporate rings** (`corporate`): in 2 cities in 3, a corporation's name in neon
  capitals round one of the tallest towers that is not a megablock (preferring one
  without a hologram), 62–80 % of the way up; rarely (1 in 6) a second tower carries
  another name. `{lot, name, colour, point, z, radius}`: Arasaka and Trauma Team in
  red, Militech in yellow, Kang Tao in orange, BioTechnica in dark green, SoulKiller
  in light blue, NetWatch in white. They are fictional corporations of the Cyberpunk
  games.
- **Skybridges** (`skybridges`): 2–6 covered walkways `[x0, y0, x1, y1, z]` between
  the centres of tall buildings (at least 36 m) 14–42 m apart, at 35–70 % of the lower
  one's height, each building joined once.
- **Sewers** (`core/sewers.py`, `sewers`): `manholes` `[x, y, steam]` every 26 m along
  the centre line of every driveable street, 9 m clear of its ends and of bridges, 2
  in 5 steaming; `outfalls` `{point, back, tip}`: 2–4 pipes from the river's or lake's
  bank or the promenade's quay, 2.8 m back into the bank and 0.8 m out over the water,
  clear of corridors, piers, landmarks and the port, 30 m apart.
- **Elevated railway** (`core/elevated.py`, `elevated`): along the longest chain of
  driveable streets that run on through their intersections turning less than 35°,
  12 m over their centre lines through the intersections' centres: `{points, height,
  pillars, train}`. `pillars` `[x, y, dx, dy, legs]` every 24 m along each street, 7 m
  clear of its ends, 3 m of lamps and 4 m of bridges, `(dx, dy)` the street's
  direction in thousandths, `legs` how far each leg of a portal stands from the
  centre line (6.3 m on a street, 4 m on a lane, 0 for one column in a boulevard's
  median); `train` `{at, cars, car}`: 2–4 cars of 14 m, `at` mm along the track.
- **Slums** (`core/slums.py`): about a third of the walkups, apartments and offices
  at least 30 m tall become megablocks (`megablock` true; false for the others):
  1.6 m bays of tiny windows, no balconies, cornices or string courses, no roof use,
  and a broken blade sign at most. With 4 blocks or more, every park and the 1–2
  building blocks farthest from the centre become favelas (`kind` `favela`); a park's
  shacks are in its block's `shacks`, a building lot's become `favela` lots holding
  their own `shacks`. 3–6 clusters, 12–26 m across and centred 16 m out from the
  city's bounding box, put more shacks (`favelas`) on the countryside, 2 m clear of
  the water, the promenade, the railway, roads, landmarks and the city, and 6 m of
  the river. A shack is `[x0, y0, x1, y1, z0, z1, paint, lit, tank]`: a 2.3–3.3 m box
  in a 4 m cell, stacked 1–4 high (each level up to 0.5 m smaller and 0.3 m shifted),
  2.45 m a level, `paint` one of 6 colours, `lit` 1 in 4, `tank` 1 in 5 on the top.
  Benches in a favela are left out, and the relief is flat under the shacks.

`metropolis` (`core/metropolis.py`), drawn per lot from the root (stream `metropolis`):

- Buildings and parks take the dataset's scale plus 3 (capped at 4); lit windows are
  50 % of the usual share.
- A shop or rowhouse on a rectangular lot becomes a car park 1 in 4 times: the lot's
  `use` is `parking` and `cars` lists the parked cars `[x, y, heading, paint]`, in two
  rows of 2.6 × 5.2 m stalls along the lot's longer side facing an aisle, 3 stalls in 4
  taken.
- An office, apartment or walkup becomes a tower 3 times in 4 when its footprint (or,
  on an odd lot, the lot's largest square 1.5 m in from each side, the building then
  square to the plan) is at least 13 m across: a skyscraper of 24–42 floors on that
  square, 3.8 m a floor.
- Every skyscraper takes a `shape`: `tubes` 12 (stacked tubes of a full square, two
  thirds and a corner third, with dark bands and two antennas), `rings` 10 (stacked
  cylinders), `bullet` 10, `sail` 10 (tapering towards one corner, with a slanting fin),
  `taipei` 8 (a tapering base, then eight flared segments and a spire), `deco` 12 (four
  setbacks with white bands and a spire), `oneworld` 12 (a square base chamfered into an
  octagon as it tapers, with a tall antenna), `dome` 8 (an octagon under a dome),
  `fins` 10 (a glass box with light vertical fins) or `pyramid` 8; and `podium`, 2 in
  3: a two-floor podium with shop windows over the whole footprint.
- A rowhouse, walkup, apartment or shop of at most 8 floors is `historic` 1 in 3: one of
  the palette's first four walls (brick, terracotta, pink, beige), a cornice, round
  arches over its windows and, on a flat roof, a wooden water tower.
- An office or apartment with a flat roof at least 36 m up has a `heliport` 1 in 3
  (`{helicopter}`, a helicopter 1 in 2), and no roof props.

The builder's metropolis look has a clear blue sky and glossy curtain glass.

`rome` (`core/rome.py`), drawn per lot from the root (streams `rome`, `aqueduct`, `tombs`):

- Nothing modern: no traffic lights, bus stops, hydrants, kiosks, bicycles, railway or
  container port; a third of the vehicles are kept (drawn as carts), market stalls stand
  where café tables would. A dry block is a park 1 in 20 times.
- Every building stands on one rectangle of its lot, 0.3 m in from its edges (an odd
  lot's largest rectangle, the building then square to the plan), and a garden lot off
  the river's bank gets a house like its neighbours. Its `roman` is drawn from what the
  plan first put there: a large lot holds a `temple` 45, `domus` 20, `basilica` 15,
  `baths` 10 or `insula` 10; a medium one a domus 45, insula 25, temple 20 or `tholos`
  10; a small one a domus 60, insula 25 or tholos 15. A church becomes a temple, a
  cinema baths, a theatre or skyscraper a basilica; a temple needs 12 m and at most two
  stand on a block, a tholos 9 m, else a domus. Plants and benches that the larger
  buildings would cover are left out.
- An insula has 4 masonry floors of 3.2 m with shops and striped awnings and 4.2 m bays,
  and `rickety` 1–2 ramshackle wooden floors piled on its flat roof. A domus has 1–2
  floors of 3.6 m: a row of houses about 13 m long on a long lot, each with an atrium
  open to the sky over a rainwater basin on its ground floor. Temples, tholoi, baths and
  basilicas are 8–14 m high.
- `walls`: rectangles 2.4 m thick, 6 m out from the city's bounding box, with a gate
  gap where a country road leaves and none over the river or past the slab's edge.
- `aqueduct` (5 in 6 towns): `{rect, axis, height}`, 3 m wide and 9–12 m high, straight
  in from the slab's edge to the walls on a dry side, clear of roads and landmarks.
- `tombs` `[x, y, kind]`: every 16 m along both sides of the country roads, 7.5 m out,
  beyond the walls: a tomb under a pyramid (0), a round mausoleum (1) or a cypress (2),
  clear of everything taken, the water and the river.

`medieval` (`core/medieval.py`), drawn per lot from the root (stream `medieval`):

- Nothing modern, as in a Roman town; a dry block is a park 1 in 12 times. The
  countryside is dense forest (trees on a 5 m grid, four points in five) instead of a
  scattered meadow, and only one tree in about seven stays inside the town.
- A lot that is not a civic building's becomes a field (`use` `field`, `crop` 0–3) 1 in
  7 times. Every other building stands on one rectangle of its lot, as in a Roman town,
  and its `medieval` is drawn from what the plan first put there: a large lot holds a
  `timber` house 35, a `church` 20, a `tavern` 15, a `tower` 15 or a `stone` house 15; a
  medium one a timber house 50, a `shop` 20, a stone house 15, a tavern 10 or a tower 5;
  a small one a timber house 35, a `thatch` cottage 30, a stone house 15, a shop 15 or a
  `smithy` 5. A church needs 12 m and stands once per block, a tower 7 m, once per block;
  houses have 1–2 floors of 3 m (a tavern 2), churches are 12–16 m high and towers 22–32
  m. One house in three is thatched (`thatch`). In half the towns the largest house lot
  at least 18 × 28 m becomes a `cathedral`, 24–30 m high.
- The builder draws a house lot as rows of small houses 4.5–6.5 m wide and 5.5–8 m deep,
  0.8–2 m apart and set back unevenly, each of 1–2 floors under its own steep roof.
- With 6 blocks or more, 3 towns in 10 have walls (as in a Roman town) and a `moat`:
  5 m of water outside every stretch of wall.

`countryside` (`core/farm.py`), drawn per lot from the root (stream `farm`):

- Nothing modern, as in a Roman town; a dry block is a park 1 in 4 times. The
  countryside holds 1–2 woods, 5–9 fields, 2–3 orchards and 2–4 `pastures`
  (`countryside.pastures`, `{rect, animals}`): animals of one kind `[x, y, heading,
  kind]` (0 sheep, 1 pig, 2 cow) about every 4 m, one point in three.
- Every lot takes a `farm` role from what the plan first put there: a large lot holds a
  barn 35, a field 25, a house 15, a pen 15 or a store 10; a medium one a house 30, a
  barn 20, a field 20, a pen 15 or an orchard 15; a small one a house 40, a field 15, a
  pen 15, an orchard 15, beehives 10 or a store 5. A church becomes a chapel (one per
  block), a cinema or theatre a store, a skyscraper a barn. Fields, pens, orchards and
  beehives are lots without a building (`use` `field` with its `crop`, `pen` with its
  `animals` about every 3.5 m, two points in five, `orchard`, `hives`). A building stands
  on one rectangle of its lot, as in a Roman town; a house (1–2 floors of 3.2 m) is at
  most 12 × 9 m, a store (1–2 floors) 14 × 10 m and a chapel 18 × 10 m, in the middle of
  that rectangle; barns are 7–10 m high, 2 in 3 with a `silo`, half with a `gambrel`
  roof. Plants and benches under the buildings are left out.

`solarpunk` (`core/solar.py`), drawn per lot from the root (stream `solar`):

- Buildings take the dataset's scale plus 2; a third of the vehicles are kept; there
  are skybridges and an elevated railway (a light tram) as in a cyberpunk city, and the
  countryside holds 1–2 woods, 1–2 fields and 3–5 orchards.
- Half the cities are `dense` (stream `solar-density`): a dry block is a park 1 in 30
  times instead of 1 in 10, and lots take the dense mix below.
- Every lot takes a `solar` role from what the plan first put there. Towers are
  `forest` (a vertical forest of staggered planted balconies), `rings` (glass rings
  wrapped in hedges), `pebbles` (stacked glass pebbles with gardens), `waves` (terraces
  swelling and narrowing) and `modules` (white modules with trees growing out of them).
  A large lot holds a forest 20, rings 15, pebbles 15, waves 15, modules 15 or a plaza
  20; a medium one a `condo` 40, a forest 15, rings 10, waves 10, modules 10 or a plaza
  15; a small one a condo 80 or a plaza 20. In a dense city: forest 20, rings 20,
  pebbles 15, waves 20, modules 15, plaza 10; condo 25, forest 20, rings 15, waves 15,
  modules 15, plaza 10; condo 35, rings 20, forest 20, waves 15, plaza 10. A block has
  at most one plaza; an odd lot with no room for a building becomes that plaza, or a
  garden.
- A tower stands on a square of its lot at most 26 m across, at least 9 m (7 m in a
  dense city), 18–34 floors of 3.4 m plus 2 a scale step; a condo fills its rectangle,
  4–8 floors of 3.2 m (8–14 in a dense city). Each takes a `green_roof` (garden 40,
  greenhouse 20, solar panels 25, turbines 15), `vines` 1 in 2 and `water` (none 55, a
  waterfall down its street wall into a basin 25, a pool on its roof 20).
- A plaza (`use` `plaza`) holds 2–4 round `pools` `[x, y, r]`, 3–7 m in radius, apart
  from one another and from its edges; its `feature` is a fountain.

`futuristic` (`core/futuristic.py`), drawn per lot from the root (stream `futuristic`):

- Buildings take the dataset's scale plus 2; a dry block is a park 1 in 8 times; there
  is an elevated railway (a monorail); the countryside holds 1–2 woods, at most one field
  and 1–2 orchards.
- Every building takes a `futur` role from what the plan first put there: a large lot
  holds a tower 85, a glass `cube` 10 or a `dome` 5; a medium one a tower 65, a cube 15,
  a dome 10 or a low white `block` 10; a small one a tower 40, a cube 20, a dome 20 or a
  block 20. A tower takes one of ten shapes, each as likely: `needle` (a slim shaft with
  discs), `cone` (a white bell with a glass tower out of its tip), `drop` (a glass drop
  with white ribs on a stem), `pyramid`, `pagoda` (stacked glass octagons), `organ`
  (organ-pipe cylinders), `twist` (stacked boxes turning), `blade` (a glass slab
  between white piers, with a floating ring), `helix` (a glass cone wound with a white
  spiral) or `mushroom` (an octagonal glass head on a stem). A tower stands on a square
  of its lot at most 24 m across and at least 7.5 m (else it is a dome), 20–36 floors of
  3.6 m plus 2 a scale step; a cube or block fills its rectangle and a dome its square,
  2–5 floors of 3.6 m. A lot with no room for a building is a garden.

`ruins` (`core/ruins.py`), drawn per lot from the root (stream `ruins`):

- There is no port, no traffic and no street lights; a dry block is a park 1 in 4 times;
  the countryside holds 3–5 woods and a forest round the city.
- A built lot is left to grass, sand and trees 1 in 5 times (`use` `garden`); otherwise
  its building becomes a `ruin` on one rectangle of the lot: a `colonnade` 20 (9–13 m),
  crumbling `walls` 20 (5–9 m), a lone `arch` 10 (11–16 m), a broken `tower` 12
  (16–26 m), a roofless `house` 20 (5–8 m), a stepped `terrace` 10 (5–8 m) or a `pool`
  8. Its `decay` (0–65535) seeds how the builder breaks, tilts and overgrows it.

`asian` (`core/asian.py`), drawn from the root (streams `asian`, `solar-density`,
`mountain-blocks`, `hamlets`, `peaks`, `water-torii`):

- There is no port and no railway, a third of the traffic drawn as carts; half the towns
  with at least 6 blocks are walled; the countryside holds 2–3 woods, 3–5 fields (rice
  paddies) and 1–2 orchards (tea), and a forest round the town; the relief has
  mountains (see `site.relief`).
- Half the towns are `dense` (as solarpunk's): a dry block is a park 1 in 30 times,
  else 1 in 8.
- Every building takes an `asian` role on one rectangle of its lot: a church lot a
  `temple`, a cinema an `inn`, a theatre a `bell_tower`, a skyscraper a `pagoda`; an
  office lot a `teahouse` 30, a `courtyard` house 25, an `inn` 15, a `temple` 10, a
  `watchtower` 10 or a training `yard` 10; an apartment lot a row of `machiya` 35, a
  teahouse 25, a courtyard 20, an inn 10, a watchtower 5 or a yard 5; any other lot
  machiya 40, a `hut` 25, a courtyard 15, a teahouse 10, a `shrine` 5 or a raked `zen`
  garden 5. A dense town's mix: office teahouse 35, inn 20, courtyard 20, machiya 15,
  temple 5, watchtower 5; apartment machiya 50, teahouse 30, inn 10, courtyard 10; other
  machiya 70, hut 15, teahouse 10, shrine 5. A kind too big for its lot (temple 12 m,
  courtyard 12 m, yard 10 m, pagoda 8 m, zen 8 m, bell tower 6 m, shrine and watchtower
  5 m on its shorter side), or a second tall one (temple, pagoda, bell or watchtower) on
  a block, is machiya. The town's first yard is a raised duelling `arena` 1 in 2 times.
  Machiya 1–2 floors, teahouses and inns 2–3, courtyards and huts 1, of 3.2 m, one more
  in a dense town (not a hut); a temple 9–13 m, watchtower 12–18 m, bell tower 10–14 m,
  pagoda 16–26 m, shrine 4–6 m, yard and zen 0.5 m, arena 1.5 m. `tiles` is the roof's
  colour: black 35, teal 20, orange 15, slate 15, jade 10, red 5.
- In a town of at least 4 blocks a dry block (not the first, not a landmark) is a
  `mountain` 2 in 3 times, then a second 1 in 3 times: `mountain.peak` `[x, y, radius,
  height]` over the block's largest rectangle (radius 0.6 of its half side, 26–40 m
  high), 2–4 `spires` `[x, y, radius, height]` (3–6 m, 12–28 m) and up to four `houses`
  `[x, y, heading, z]` against the peak's flanks at 25–55% of its height, facing its
  edge. Its `lots` are empty, and plants and benches keep off it.
- A park holds a hamlet: `park.houses` `[x0, y0, x1, y1, floors, tiles]`, 6 × 7.5 m on
  an 8.5 × 10 m grid (7 × 8.5 m, dense), each kept 2 in 3 times (9 in 10, dense), 1–2
  floors (1–3, dense), inside the block, 1 m clear of its paths, beds and pond, 3.5 m
  from its walks and off the river's banks; plants and benches keep off them.
- `peaks.pillars` `[x, y, radius, height]`: 4–8 karst pillars (2.5–5 m, 14–34 m) on
  relief vertices at least 8 m high, 12 m apart, 6 m inside the slab;
  `peaks.cliff_houses` `[x, y, heading, floors]`: 4–9 houses on stilts (1–2 floors) on
  vertices 5–30 m high, 9 m apart and from the pillars, facing the slab's middle.
  Plants keep 1.5 m off a pillar and 5 m off a cliff house.
- `water_torii` `[x, y, heading]`: 1–2 red gates in a river or a lake, at quarter
  points along its course, or one in the sea 14 m off the shore, 12 m from any street and
  from the slab's edge, 36 m apart; boats within 9 m of one are taken away.

The builder's Asian look: curved tiled roofs, red lacquer, white plaster and warm wood;
ochre earth streets, light stone sidewalks and plazas with a red ring; humped stone
bridges with red railings; sampans; red paper lanterns on wooden posts for lamps;
bamboo for poplars and wind-shaped pines for conifers; cherry pink in spring (white
blossom in summer) and red maples in autumn; rice paddies and tea; bare rock and moss on
steep slopes and terraced bands on gentler ones; white walls with curved roofs on their
towers; white cranes for birds.

The builder's ruins look: sandy streets and plazas, dirt paths, turquoise water, broken
bridges whose middle third is stepping stones, palms, moss and ivy on the stone, and
green trees in every season.

The builder's futuristic look: dark streets with cyan and magenta lines, white
sidewalks and plazas, turquoise water, a white monorail, apple-green trees in every
season, towers on magenta plinths, one tower in three in violet glass, and flying
shuttles (render only).

The builder's solarpunk look: pale teal streets, cream paving, white tram and
skybridges, palms in place of poplars and blossom, bright grass, a teal sky and white
airships (render only).

The builder's countryside look: orange dirt streets without sidewalks, plank bridges,
wooden utility poles for lamps, tractors and pickups, bright green grass.

The builder's medieval look: beaten-earth streets without sidewalks, a street in four
gone back to grass with two wheel ruts, narrow earth footpaths in the parks, plank
bridges on timber trestles, lanterns on wooden posts, carts, firs and broadleaves.

The builder's Roman look: earthen carriageways with a band of basalt slabs, stone
sidewalks, hay-coloured ground, stone pines, cypresses and olives, vineyards and olive
groves, horti in the parks, braziers for lamps, galleys for the larger boats and stone
bridges on arches.

`dense` is false in every other style, which also leaves `peaks` without pillars or
cliff houses, `water_torii`, `holograms`, `corporate`,
`skybridges`, `favelas`, `walls` and
`tombs`, `moat` and `countryside.pastures` empty, `aqueduct` null,
`sewers` with no manholes or outfalls and `elevated` null. The builder draws the
holograms and the corporate rings only in the render, unless `--holograms-in-glb`;
rain (streaks over the slab) and steam over the manholes only in the render. A style
also changes the builder's colours and lights (`LOOKS` in `blender/build.py`):
cyberpunk has a purple sky, smog without stars, dusty ground, cyan lamps, wet glossy
surfaces in the rain, suspension towers with glowing cables on river bridges and much
less depth of field, so the neon stays sharp.

`palette` holds integer OKLCH colours (lightness and chroma in thousandths, hue
in degrees): ten `walls`, four `accents` (awnings, signs, balconies, doors), a
`roof` and two `trim`s (light, dark).

## Block contents

Each block's `kind` is drawn from its own seed:

- `landmark`: the centre block, when the root places a landmark (see below).
- `park` (1 in 6, never the centre block): on the grid, lawn, two crossing 3 m
  paths (`park.paths`), an optional pond (`park.pond`, 1 in 2), two flower beds
  (`park.beds`), trees and bushes in the quadrants and benches facing the paths.
  On other layouts the park follows its block: 3 m `walks` (`[start, end]`) from the
  centroid of its largest part out to its edge, three in a triangle and four
  otherwise, square to its longest edge; an 8 × 6 m pond on the centroid (1 in 2,
  with 3 m of lawn around it); trees and bushes clear of the walks and the pond;
  benches beside the walks. `paths` and `beds` are then empty, and `walks` is empty
  on the grid.
- `buildings`: on the grid, lots from a `template` on a 12 × 12 grid of 4 m units,
  possibly transposed: `halves`, `quads`, `rows6`, `rows8`, `L3`, `court` (four
  buildings around a courtyard garden) or `single` (one building on the whole
  block, set back 10 m behind a tree-lined forecourt). On other layouts
  (`template` null), lots are cut from the block (`core/lots.py`): straight cuts
  across the longer side of the smallest bounding box among the directions of its
  edges, at 42–58 %, until a lot is at most 1800 m² (centre block) or 1200 m²
  (on a radial city, 1200 m² or 520 m², so a wedge fills with several buildings),
  keeping a cut only when both pieces are at least 150 m² with 8 m on the block's
  edge. A cut's ends are rounded to the lattice point nearest the exact one on the
  block's side of the edge, so lots never leave their block and cover it up to
  slivers under a millimetre. Every built lot touches the block edge. In blocks of
  three or more lots, a lot may be a pocket `garden` (1 in 9) with trees and a
  bench; a lot no building fits in is a garden too. A block part smaller than
  450 m², and a triangle (up to five corners) smaller than 800 m² half the time, is
  not cut but becomes a `plaza` lot: paving, a `feature` (`kind`: `fountain` 30,
  `statue` 25, `tree` 30, `obelisk` 15; `point`: the part's centroid), trees half way
  to its farthest corners and two benches facing the middle.

A block has its `polygons`: the cell's 48 m square on the grid, the cell's face
otherwise (two triangles where a diagonal crosses it, four in the centre where two
do). Its lots have theirs. A park or a landmark on a polygonal block takes the
largest rectangle (square, for a landmark) that fits in its largest part, searched
on a 1 m grid; the rest of the block is lawn or plaza. Ids: lots `b<block>_l<k>`,
the courtyard `b<block>_court`.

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
that face another lot are inset 0.6 m. A building is drawn in its own `frame`
(`origin`, `heading`): its rectangles (`footprint`, tier and roof-use rects, roof
props) and its sides (`s`, `e`, `n`, `w`) are in that frame, turned by the
heading through the table of `core/clearance.py` (in millionths, rounded down) and
moved to the origin. On the grid the frame is the plan's own (`[0, 0]`, 0). On a
polygonal lot, x runs along its longest side on the block's edge (from its start,
the origin) and y into the lot; the lot as a rectangle of that frame is the largest
one that fits with its south side on that edge, 0.3 m inside the lot; `s` faces the
street, and so does any other side whose middle, 1.5 m out, lies outside the lot
within 3 m of its street edge. The frame faces the chord of the lot's longest run of
street edges that turn less than 30° from one to the next, so a front along a
curve faces the street as a whole (or its longest street edge, when the lot lies
behind that chord); the rectangle's south side may stand from 2 m in front of to 8
m behind the chord, and a rectangle narrower than 6 m does not count. The
building's type follows the whole lot's area, up to one and a half times the
rectangle's.

Buildings are squared off as a rule: on a lot its rectangle fills poorly, the rest
is paving. A building's footprint is a polygon (`plan` `polygon`) only:

- on a lot with no rectangle, or, from a stream forked by the lot id, on a lot whose
  rectangle fills less than 76 % of it (a wedge) with a chance of 2 in 3 on a
  diagonal city, 1 in 5 on a radial or organic one and 1 in 8 on a warped one: the
  footprint follows the lot;
- otherwise, on a lot with a front of three or more street edges that turns more than
  12° end to end (along a curved street), with a chance of 1 in 3 (organic), 1 in 4
  (radial, diagonal) or 1 in 6 (warped): the lot's rectangle with its street side
  following the lot, squared off on its other three sides.

The lot is first inset, its street edges 5 cm and its other edges 0.6 m (each edge
moved along its own normal, corners where neighbours meet). A footprint that
follows the lot then has corners sharper than 60° cut back 2.5 m along both edges
into a blunt prow; a curved front keeps the part of the inset lot within the sides
and back of the rectangle. It is
a `walkup` or `shop` (small lot), `walkup`, `apartment` or `shop` (medium),
or `apartment` or `office` (large), with a `flat` or `garden` roof (classic 80/20,
mixed 65/35, modern 60/40; offices flat). Its `footprint` and its tiers'
`polygon`s are in plan coordinates (an identity `frame`); `fronts` are the indices
of the footprint's edges on the street (edge k runs from vertex k); an office of 9
floors or more may step back once, every edge 2.5–4 m in. It has no wings, tower,
roof use or mural; roof props stand at least 2 m inside the roof.

Fields:

- `fronts`: lot sides on the block edge (`s`, `e`, `n`, `w`), which face a street.
- `footprint`: the lot minus its setbacks; every volume stands inside it.
- `plan` and `tiers`, the building's volumes `{rect, z, floors, part}`:
  - `bar` (35 %): one `body`; offices of 9+ floors may step back once
    (12–20 % per side) with a `setback` stacked on it;
  - `L` (40 %) or `U` (25 %), for walkups, apartments and offices whose footprint
    is at least 18 m each way and has a side that faces no street: a `body` bar
    42–56 % deep along the street and one or two `wing`s 30–40 % wide back
    towards that side, up to two floors lower, around a yard. An L's wing takes
    a street side when there is one, so corner buildings wrap their corner;
  - a corner `tower` (walkups and apartments on a street corner, 1 in 3): a
    6–7.5 m square one or two floors above the body's roof, flush with both
    street fronts.

  Bodies and setbacks are listed bottom-up, then wings, then the tower; `floors`
  counts the body and its setback. Massing comes from the block seed only.
- `colour` (index into `palette.walls`), `accent`, `trim` (0 light, 1 dark).
- `windows`: `single`, `pair`, `band` (ribbon with mullions) or `curtain` (glass wall).
- `cornice`, `string_course`, `balconies` (on fronts), `parapet`: booleans.
- `ground`: `shop` (glass front, `awning` `striped` or `plain`, a sign),
  `lobby` (door with canopy) or `door` (rowhouses).
- `roof`: `flat`, `gable` (rowhouses), `garden` (planted roof), `mansard` (a
  slate storey with dormers) or `hip`. Walkups and apartments draw it by
  architecture: classic mansard 40, hip 20, garden 10, flat 30; mixed 15, 15, 20,
  50; modern garden 25, flat 75. Wings repeat the body's roof (a garden becomes
  flat).
- `roof_props`: `[kind, x, y]` with kinds `ac`, `tank`, `antenna`, `skylight`, on
  the top of the body or setback, clear of the tower and the roof use.
- `roof_use`: on half of a flat roof, `{kind, rect}` with kinds `terrace`
  (umbrellas on a deck), `solar` (rows of panels), `greenhouse` or `vegetables`
  (raised beds), weighted by architecture; or null.
- `tower_cap`: the tower's top by architecture: classic `dome`, mixed `pyramid`,
  modern `flat` (a glass lid); null without a tower.
- `facade`: `plain` 78, `two_tone` 14 (the two lowest floors of ground-standing
  volumes in `colour2`, another wall colour) or `mural` 8: the body's wall on
  `mural.side`, a side that faces no street, has no windows but a painted panel
  up to 14 m wide (a light field, three bands and a disc in the two
  `mural.accents`).
- Style fields (roof, roof props and use, tower cap, facade, ornament, windows)
  follow the root's architecture; massing never does.
- `bay`, `lit_seed`: see "Windows and lighting".

### Special buildings

`skyscraper`, `church`, `cinema` and `theatre` are shaped whole by the builder from
a single `body` volume (no wings, tower, roof use, mural or ornament; `roof` is
`special`):

- a block of buildings gives one of its lots of at least 500 m² (not a whole-block
  lot) to a civic building with a chance of 1 in 3: `church` 40 (nave, bell tower
  with spire, rose window, stained glass), `cinema` 30 (poster panels, a marquee of
  bulbs, a lit blade sign) or `theatre` 30 (a hall behind a portico of six columns
  under a pediment);
- large lots may hold a `skyscraper` (weight 35 + 15 · scale on centre-block large
  lots, 8 + 8 · scale on other large lots), 20–28 floors (24–34 on the centre
  block) of 3.8 m plus the scale bonus, on the largest square of its footprint,
  with a `shape`: `bullet` 40 (a rounded ogive of glass facets with a spiral of
  wall colour), `pyramid` 35 (an extended pyramid tapering to a spire) or
  `stepped` 25 (three narrowing cylinders under a crown and a beacon). `shape`
  is null for other buildings.

Their windows are numbered floor by floor: a skyscraper's facets around each
floor (16 for a bullet, 20 for a stepped tower; a pyramid's bays face by face,
the corner bays being solid), a church's stained windows along its long walls,
a cinema's two poster lights per street front, a theatre's three doors.

## Windows and lighting

`lighting.lit_permille` gives, per building type, how many windows in a thousand
are lit (0 by day, most at night); `lighting.lamps_on` (all but day) switches
street lights (a real spot light under every lamp head, in the render only, not
in the glb), shop fronts and signs, and landmark lights.

The builder fits `round(length / bay)` bays per wall. Windows are numbered from
0 per building: tier by tier from the ground, walls south, east, north, west
(on a polygonal footprint, its edges in order),
floors bottom-up, bays along the wall (a `pair` bay counts two windows, a
`band` floor one, a `curtain` cell one; shop and door ground floors on a front
count none, and so does a mural wall). Window `k` is lit when

```
x = (lit_seed + k * 0x9E3779B1) mod 2^32
x ^= x >> 16; x = x * 0x85EBCA6B mod 2^32
x ^= x >> 13; x = x * 0xC2B2AE35 mod 2^32
x ^= x >> 16
lit = x mod 1000 < lit_permille[type]
```

## Landmarks

From the root, so they change with the data. **Every city has at least one.**

- Major (on a block): with at least 3 blocks, in 3 cities out of 4, the first
  block clear of the river (the centre one when it is dry) becomes one of
  `fountain` 12, `tv_tower` 12, `ferris_wheel` 10, `chapel` 10, `clock_tower` 10,
  `triumphal_arch` 10, `cathedral` 10, `obelisk` 8, `statue` 8, `theatre` 8,
  `museum` 8, `stadium` 6. Plaza kinds get four corner trees and four benches;
  `chapel`, `cathedral`, `theatre` and `stadium` stand on a lawn.
- Minor (in the countryside, on a free square of the meadow clear of the river):
  0–2 of `radio_mast` 30, `windmill` 30, `water_tower` 25, `observatory` 15.
- In seafront cities, a `lighthouse` stands at the end of a pier from the
  promenade (2 in 5); its `rect` is the pier.
- If nothing else was placed, a minor landmark is forced; if even that finds no
  room, the first block carries a major one.

`landmarks[]`: `id`, `kind`, `block` (index, or null outside the blocks), `rect`,
`height`, and `side` for the lighthouse.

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
  street carriageway, heading along the centre line, right-hand traffic, denser
  around the centre block.
  `vehicles.types` gives `[name, length, width, height]`, `vehicles.paints` the
  OKLCH paints and `vehicles.taxi` the taxi colour.

Street props come from the terrain seed and the corridor id, block contents
from the block seed: both stable when appending data. Countryside plants follow
the site, which grows with the city.

## Street furniture

`furniture` holds small things on the walkways (sidewalks, pedestrian paving,
quays, the corner squares of intersections, the promenade), each `[x, y,
heading, ...]` with the heading facing the carriageway:

- `traffic_lights`: in each walkway square of every dry intersection where three or
  more driveable corridors meet, 2.8 m in from its corner along both of its sides,
  pointing at the middle;
- `bus_stops`: a shelter on one sidewalk of a third of the streets and
  boulevards, 16 m or 32 m along, between the lamps;
- `hydrants`: by the curb of two driveable corridors in three;
- `dehors`: café tables with an umbrella in front of shops (`ground == "shop"`),
  every 3 m along the front, 2 m out, `[x, y, heading, accent]` in the shop's
  accent colour; from the block seed and the lot;
- `kiosks`: `[x, y, heading, accent]` on half the pedestrian ways and on the
  promenade;
- `planters`: against the buildings, 12 m and 36 m along, on half the slots;
- `bicycles`: `[x, y, heading, paint]` in racks of 2–4 side by side.

Corridor items come from the terrain seed and the corridor id. Nothing stands
on a bridge or within the river's bank.

## Water life

`water_life`, from the terrain seed (park ponds: their block's seed):

- `jetties`: wooden decks `[x0, y0, x1, y1]`: on a river, from one bank where the
  course runs nearly along its flow axis, out in the countryside (2 m on land,
  3.5 m over the water); on a seafront, 16 m out from the promenade;
- `boats`: `[x, y, heading, type, paint]`, `type` indexing `boat_types`
  (`[name, length, width]`: `rowboat`, `sailboat`, `ferry`), `paint` the vehicle
  paints. Rowboats moor beside the jetties, float along the river and line the
  canal's quays; a seafront has a ferry along the shore and sailboats that all
  head into the same wind;
- `ducks`: `[x, y, heading]` in small groups on rivers, canals and park ponds.

Boats and ducks head in multiples of 15 degrees. Headings turn through an integer
table of cosines and sines (`core/clearance.py`: millionths for every whole degree,
rounded to thousandths to turn a point), so footprints are exact integers. Boats keep their corners 0.4 m inside the water, clear of bridges,
piers and jetties.

Under a cliff there is no port, and `water_life` also holds (otherwise null and empty):

- `hamlet`: a fishing hamlet on both sides of the jetty, climbing the cliff in up to
  three steps. `ledges` are its rock terraces `[x0, y0, x1, y1, top]`, `houses` are
  `[x0, y0, x1, y1, base, floors, wall]`, each on the ledge whose `top` is its `base`;
- `stacks`: rocks in the water, `[x, y, radius, height]`.

## Countryside

`countryside`, from the terrain seed:

- `roads`: country roads from the street network out to the slab's edge, 1–2 on
  every side that does not face the sea, each straight out along an axis from the
  middle of an intersection within 12 m of the city's edge (not a bridge), from
  that intersection's outermost point, clear of the city's other pieces. In a
  radial city, 3–5 of the rays carry on out instead, from their outer intersection
  (from where it ends along the ray, at least 8 m out) to the slab's edge, drawn
  back a metre at a time until the road's square end lies on the slab; such a
  slanting road is not built where it would meet the railway (a level crossing is
  square to the tracks). A road is 8 m wide (a 6 m carriageway between gravel
  shoulders), flat, `{side, axis, from, points, polygon, rect, bridges}`: `from`
  the intersection it leaves from, `points` its centre line, `polygon` its outline,
  `rect` the outline's bounding box, `axis` `x`, `y` or null when it slants,
  `bridges` spans in mm along it. It bridges the river and the canal (a road that
  would run along the river for more than 32 m is dropped) and crosses the railway
  on a level crossing. Farmland, the relief and boats keep clear of a slanting road
  through 6 m pieces of it, each with its bounding box. Its
  traffic joins `vehicles.items`, right-hand as on the city streets, clear of
  bridges and of the level crossing; the station keeps off the roads.
- `railway` (3 cities in 4, when the border has room): two tracks on an 8 m bed
  along one side of the city that does not face the sea, from edge to edge of the
  slab, stopping at the promenade. From the city's outer ground edge: 1 m of
  grass, the station (5 m deep, 20 m long), a 3 m platform (44 m long), then the
  bed, with at least 4 m of countryside beyond. `axis`, `rect`, `city_edge` (the
  bed's edge on the city side, `low` or `high`), `tracks` (centre lines from that
  edge), `bridges` (`[start, end]` along the axis over the river and the canal,
  3 m past the water), `station` and `platform` (the first of the offsets 0, ±40,
  ±80 m from the centre line that is dry), and `train` (`start` along the axis,
  `track`, 2–4 `cars` of 14 m) in 2 cities in 3. Boats keep out from under a
  railway that has bridges.
- `fields`: 2–4 `[x0, y0, x1, y1, crop]` in stripes along their longer side
  (crop colours by season), `orchards`: 1–2 rectangles of fruit trees every 4 m,
  `woods`: 1–3 rectangles of dense trees (a 3.2 m grid, 9 in 10 kept), whose
  trees are ordinary `plants`. They are carved out of countryside pieces, 3 m
  apart and clear of the railway and the river's bank; meadow plants and
  countryside landmarks keep 3 m from all of them. Fields, orchards and the
  railway are flat; woods follow the hills.

## Port

On a seafront (2 cities in 3), `water_life.port` holds a 32 × 15 m concrete
`quay` out from the promenade at one of ±64 or ±84 m from the centre line (the
first that fits), two gantry `cranes` `[x, y, heading]` 2.5 m from its sea edge,
`containers` `[x, y, heading, levels, colour]` (6 × 2.4 m, 1–3 high, one in five
slots empty) behind them, and a `cargo` ship (34 × 8 m) moored along it. The
jetty, the ferry and the sailboats keep clear of it.

## Footprints

Furniture, boats and ducks have footprints made of circles (`SHAPES` in
`core/clearance.py`; a boat or a vehicle is a row of circles of its half width), and
are placed
so that no footprint overlaps another one, a lamp post (0.3 m), a tree (1.5 m), a
bush (0.8 m) or a bench (0.9 m). Water life is placed first, then furniture kind
by kind in the order above.

## Site

`site` is the diorama slab: the smallest square around the street network with a
30 m countryside border, widened on a seafront to show the promenade and 30 m
of sea, and for a river so that it crosses the slab from edge to edge with 15 m
of countryside beyond its outermost bend. On the grid, streets, intersections and
blocks are rectangles, and the countryside (`site.fill`, rectangles) is the slab
minus them. Any other city is cut out of its bounding box: `site.apron` holds the
flat grass between the city's outline (the edges of its pieces that no other piece
shares) and the box, as polygons, with meadow trees, and `site.fill` is the slab
minus the box. Streets, intersections, blocks, `site.apron`, `site.water`,
`site.promenade` and `site.fill` tile the slab exactly.

`site.relief` gives the countryside soft hills (an Asian town's mountains: 10–14,
30–60 m across, 22–42 m high, centred from 20 m outside to 6 m inside the edge, capped
at 48 m) while the city stays flat:
`heights[j][i]` (mm) at `origin + (i, j) · step`, with `step` 4 m, over the
whole slab (one row and column past its far edges). `hills` lists the
`[x, y, radius, height]` that shape it, 6–10 from the terrain seed, centred near
the slab's edge (from 14 m outside to 10 m inside), so its cut runs through them.
A hill adds `height · (r² − d²)² / r⁴` within its radius. Every vertex within
6 m of the city's ground, the water, the promenade, a landmark, a jetty, or the
river and its bank is 0; beyond, the hills rise through a smoothstep over 16 m
of chamfer distance (3-4 weights) from those flat vertices, capped at 14 m. All
integers, in `core/relief.py`.

The builder interpolates the grid bilinearly: since 6 m exceeds a cell's
diagonal, flat ground interpolates to exactly 0. Countryside pieces become
faceted height fields on shared grid lines (no cracks between them), plants
stand on the surface, and the slab's cut shows layers of earth that follow the
hills above them, flatter the deeper they lie, down to a flat bottom.

## Elevation

A city is planned on flat ground, then raised. `site.elevation` is null in a flat city
and otherwise holds the height of the ground (mm, 0 to 76 000) on the
same grid as `site.relief`, which adds to it: `step`, `origin`, `heights[j][i]`,
`slope`, `crests` (`[x, y, radius, height]`) and `cliff`, the height of the sea cliff or null.
Each cell is two triangles, split along the diagonal from vertex `[j][i]` to
`[j + 1][i + 1]`, and the ground is the plane of the triangle (`height_on` in `core/elevation.py`).

- A `smooth` city lies on one long hillside that climbs 58–70 m across the picture, from
  its left to its right or back: never towards the camera or away from it, where the climb
  would not show. `slope` is `[ux, uy, start, reach, height]`: a point is
  `t = ((x·ux + y·uy) / 1000 − start) / reach` of the way up, and the ground there is
  `height` times the mean of `t` and its S-curve. It climbs over 290 m, its middle at the
  city's centre; over a river or a canal it starts nearer, so that one bank is the high
  one; it climbs away from a lake, and behind a sea cliff away from one end of the shore,
  no higher than 25 % of the way inland. `slope` is null in a rocky city.
- A `rocky` city stands on crags: `crests` (empty in a smooth city) holds a main tableland
  15–20 m high in its middle, or one on each bank of a river or a canal, and 3–4 lower
  crests around, with even scarps. On them rises its massif (see below).
- Slopes are limited to 32 % and 42 % before the streets are laid, and the countryside
  meets the streets no steeper than that.
- The water and its banks stay at 0, and the ground rises away from them.
- Intersections are level. Streets are level across and climb evenly between two
  intersections (27 % at most, 31 % in a rocky city); where a short one would be too
  steep, its higher end comes down.
  The ground inside a block settles between the streets around it.
- Railways, moats, aqueducts, park ponds and landmarks get level ground. A smooth city has
  no railway, moat or aqueduct: none of them climbs a hillside.
- On a hillside the skyline follows the ground: the blocks less than 42 % of the way up
  have no offices or towers, and buildings of ten floors or more above 57 % are half as
  tall again, up to 75 floors.
- Every lot is a level terrace at `base`, the height of the ground at its building's
  door, and a landmark stands at its own `base`; both are 0 in a flat city. The z of
  holograms, corporate rings and skybridges already includes it. The builder lifts
  buildings without bending them and holds terraces with retaining walls: dry stone on
  smooth ground, bare rock on rocky ground.
- The lots that fall more than 4 m towards the camera become `hillside` lots, without a
  building, so the hill shows; at least a third of a block's houses always stay, and two
  thirds on a hillside. `terraces` are
  its steps `[base, polygon]`, the lowest first (two with a cliff between them on rocky
  ground, two or three behind dry-stone walls on smooth ground), and `stairs` the two
  ends of the line that climbs them; the builder draws one flight a block.
- A rocky city also has a mountain on the slab's corner behind its main crest (one more
  of `site.relief`'s `hills`, 28–36 m high) and `outcrops`: rocks `[x, y, radius,
  height]` in the countryside and the parks.

### Massif

A rocky city of four blocks or more has a mountain among its blocks, when one finds room (99
in 100 do). `massif` is null otherwise. The terrain seed picks its size: the back of a block
(20 %), a block (25 %), two (30 %), three (10 %) or four round an intersection (15 %), at most
half the city, or the next smaller size that fits. Of those sets of blocks, clear of the
water and of a major landmark, it takes the nearest to a point just behind the city's middle
that has a face towards the camera and room for the road. The blocks between it and the
camera stay low. Its blocks have the `kind` `massif`. `massif` holds, with heights over
`base`, the blocks' level:

- `blocks`: their indices;
- `shape`: `mesa` (12 %), sheer on the blocks' edges, or an irregular body: `crags` (32 %),
  `slopes` (28 %) or `needles` (28 %). For these, lines at odd angles cut every block back, up
  to 23 m from its corners where the road leaves room, and may set a tunnel's mouth 3–10 m
  back from the end of its street. A mountain that cannot be cut so stays a `mesa`;
- `height` (20–75 m) of its flat top, and `origin` and `heading` of a frame whose x runs
  along the face and whose y goes into the rock;
- `ledges` `[z0, z1, polygon]`: 3–5 ledges (two on the back of a block) 6.4 m deep, one above
  the other, level but for a ramp from z0 to z1 between the frame's x `ramp[0]` and
  `ramp[1]` (38 % at most), then an esplanade on the top. Every block under the mountain is
  cut along the same lines, so a ledge may have several pieces. Beyond the road's bends an
  irregular mountain's ledges break into steps 7–14 m long, each at a height of its own;
- `needles` `[x, y, radius, height]`: spires of rock on the flanks, low ones before the face;
- `peaks` `[x, y, radius, height]`: rock standing on the top, over the streets and on the
  `crag` lots;
- `approach`: where the road leaves the street, when it crosses the flank to `road[0]`, or null;
- `over` `[z0, z1, polygon]`: the same ledges, and the top, over the streets and the
  intersection between its blocks, 9.5 m or more above them. Where a ledge is at 0 the street
  stays open;
- `tunnels`: `street`, the centre line `points` under the rock and `mouths`, the edges
  `[a, b]` of the rock where it comes out. No bridge, canal or roundabout lies under it;
- `road` `[x, y, z]`, `road_width` wide: up every ledge in turn, in hairpins on one block,
  from the street to the esplanade;
- `houses` `[x, y, z, width, floors, wall]`: 1–3 floors, half inside the cliff behind a ledge
  where it is tall enough, facing out (the face looks along the frame's −y);
- `gallery`: for a `mesa` of one block or less, the centre line of a rock gallery over a
  street beside it, or null. It stands over a `street` or a `lane` without bridges, never the
  one before the face, and not in a city with an elevated railway.

No lamp, tree, bench or furniture stands in a tunnel or a gallery, and an elevated railway
keeps off the streets in tunnels. In each block the lot with the use `rock` holds its ledges;
the lots after it are the top, built up with towers in a modern city and with the style's own
buildings elsewhere, but for a `crag` at the back that a peak covers; those before it are the
low houses before a massif on the back of the block, then its `flank` lots, the ground
between the body and the block's edge.

Blender draws the rock with Geometry Nodes (`rock_nodes`): plain walls, cut into facets, spread
over the flanks towards their foot, in ribs and gullies of noise and Voronoi cells. How far each
point may move is worked out first, so the rock keeps off the streets, the road and the houses.
The shift depends on the place alone; the nodes are applied before the export.

### Sights of the mountain

`massif.features` holds what stands on the mountain and hangs from it. Each thing is drawn
with a chance of its own (`CHANCES` in `core/alpine.py`) and left out where it finds no room,
so no mountain has them all. Heights here are absolute.

| Style | Bridge | Main sight | Way up |
|---|---|---|---|
| contemporary | `suspension` | `skywalk`, `observatory` | `cableway`, `funicular` |
| metropolis | `arch` | `grand_hotel` | `cableway`, `funicular` |
| cyberpunk | `truss` | `neon_sign`, `relay` | `cableway`, `lift` |
| futuristic | `tube` | `halo` | `cableway`, `lift` |
| solarpunk | `garden` | `terraces` | `cableway`, `lift` |
| rome | `viaduct` | `temple` | – |
| medieval | `stone` | `castle`, `monastery` | `hoist` |
| countryside | `rope` | `refuge` | `hoist` |
| ruins | `broken` | `colossus` | – |
| asian | `red` | `cliff_temple`, `monastery` | `hoist` |

- `bridge` `{kind, from, to, width, piers}`: level, 12–75 m long, from an end of the esplanade
  to a pinnacle as high as the mountain on another block, clear of every roof. `piers` are
  `[x, y, z]`, off the streets;
- `ascent`, with the same fields: a cableway or a funicular to a station on another block, a
  lift up a wall the picture shows, or a hoist on the rim;
- `rim` `{kind, at, heading, width, reach}`: a sight that hangs on the cliff (`skywalk`,
  `neon_sign`, `cliff_temple`). The other sights have a lot; a mountain has one at most;
- `fall` `{at, heading, width, pool}`: a waterfall and its pool `[x, y, radius]` on a flank;
- `mouths` `{kind, at, heading, clear}`: a `cave`, or a `mine` in five of the styles;
- `arch` `[x, y, heading, half span, height]`: a natural arch on a flank;
- `ferrata` `{at, heading}`: iron rungs up a wall; `stairs` `[from, to]`: flights that cut a
  bend of the road short; `railings` and `telescopes` along the rim; `tents` `[x, y,
  heading]`;
- `snow`: the height above which the rock is white, in winter, or null;
- `clear` `[x, y, radius]`: where the rock is not shifted.

Three uses of lots go with them: `sight` (`{kind, frame, rect, height}`), `stack` (`{at, radius,
height}`, the pinnacle under the bridge's far end) and `station` (`{kind, at, radius}`). The
needles and houses in the way are left out, and pines grow on the ledges.

### Sea cliffs

A seafront on uneven ground ends in a **sea cliff**: the promenade runs level along its
edge, 5.5–7.5 m over the water, the ground climbs on behind it, and a hamlet and sea
stacks stand at its foot (see Water life).

## Rendering

The camera is orthographic, tilted 58° from the vertical and turned to look
from the corner of the slab that `view` names; the sun turns with it, so every
view is lit alike. The frame fits the slab's rim over the hills, its bottom
corners and the tops of every building volume (plus 5 m for roofs) and landmark,
with a 4 % margin, so little sky is left above the city.

The render, not the glb, adds a miniature look the plan does not describe:

- tilt-shift: the orthographic camera has a narrow depth of field focused on the
  centre of the slab, scaled with the frame, so its near and far edges blur;
- the film is transparent and the compositor paints the backdrop gradient of the
  time of day behind it, with stars at night;
- after dusk, bloom on lit windows, signs, street lights and beacons;
- `fog`: a light haze over the slab, thicker towards its far side (mist pass);
- low-poly clouds in the upper corners of the frame, far behind the slab and
  clear of its silhouette, and, except at night, a small flock of birds above
  the city. Their positions are not random: the n-th number the builder needs is
  `mix32(seed, n) / 2^32`, the hash used for lit windows, with `seed` the first
  32 bits of the root, so the same plan always gets the same sky;
- the `Standard` view transform with the `Medium High Contrast` look;
- water (rivers, canals, the sea, ponds and fountains) uses a third, glossy
  material, and a light ribbon of foam lines river banks, canal quays and the
  promenade.

`merkle-city prove` renders with `--highlight <block>`: after the export, every
object outside that block fades towards a pale grey (an object attribute read by
the materials, lights dimmed too), and a lit ring and a pin mark the block; the
overlay gets a third line with the proof.

Clouds, birds and the overlay are added after the glb export, and street lights (real spot
lights) are not exported.

## Validation

`core/validate.py` checks a whole plan, with exact polygon tests: the elevation is there
only when `slopes` says so, stays between 0 and 76 m, is 0 along the river and level on the
promenade; no street climbs more than 45 % over 4 m; no terrace stands more than 24 m off
the ground around it; a massif's ledges fill its rock, its road stays on them up to the top and its tunnels have headroom and nothing in them, its needles stand on its flanks and its peaks on its top; its bridge is level, ends on its pinnacle and, like its cableway and its funicular, clears the roofs and the traffic, no pier stands in a street, and its sights keep to their lots; ledges and sea stacks lie in the sea; the ground
pieces tile the site (their areas add up to the slab's and no two overlap); the
driveable network (streets, lanes and boulevards, through the intersections they
join, and the country roads from theirs) is connected; the city has a landmark;
lots cover their block (up to slivers under a millimetre on polygonal blocks)
without overlapping, face a corridor, stay off the river and its bank, and hold
their building;
countryside landmarks stand on the meadow, clear of the river; vehicles stay on
carriageways (every corner of their footprint), or round a roundabout's ring
(0.3 m clear of its island and its outside), out of the river and without
overlapping; lamps stand beside the
carriageway; plants stand on the site, clear of buildings, water, the river and
carriageways; furniture stands on a walkway without reaching a road, water, a
pier or a block; boats lie in the water and in the site, clear of bridges and
piers; ducks swim; jetties stay off the city; no footprint overlaps another
one, a lamp, a plant or a bench; vehicles may also drive on country roads, which
belong to the driveable network, stay off the city, farmland and the station,
and keep plants off; and the relief grid covers the slab and is flat
wherever the city, the water, a landmark, the railway, farmland or the port
stands; the railway, farmland, woods and the port stay inside the slab and off
the city and the landmarks, plants keep off the tracks, fields and orchards, and
the port's cranes and containers stand on its quay; shacks stay on the site and in
their block, the countryside ones off corridors and water; manholes lie on a
driveable corridor; holograms and corporate rings stand on a building; parked cars
stay inside their car park; a Roman town's walls, aqueduct and tombs stay on the site,
off the city and the water, and so do a medieval town's moat and a farming town's
pastures. Property tests
run it on random datasets and roots, and check that appending a leaf keeps the water
when the style stays, and in a contemporary city every complete block that is not a
major landmark's block in either plan, a massif or a block before one, apart from the style fields that follow the
root.
