# City plan format (plan_version 1, planner/1)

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
- Block `i` sits at cell `i` of a square spiral starting at the centre
  `(0, 0)`, going to `(1, 0)` and counter-clockwise ring by ring. A cell
  never depends on how many neighbourhoods exist.
- `ring` is the cell's Chebyshev distance from the centre, used for zoning.
- Cells are `neighbourhood_size` square, centred on `cell × (neighbourhood_size + avenue_width)`,
  so neighbouring cells are separated by one avenue.

## Fields

| field | meaning |
|---|---|
| `root` | dataset merkle root (hex): seeds atmosphere and traits |
| `leaf_count` | number of leaves |
| `block_size` | leaves per neighbourhood |
| `terrain_seed` | first leaf hash (hex): seeds terrain and water, stable when appending |
| `neighbourhood_size`, `avenue_width` | mm |
| `bounds.min`, `bounds.max` | city extent in mm, `[x, y]` |
| `neighbourhoods[].index` | spiral position |
| `neighbourhoods[].leaves` | `[start, end)` leaf indices |
| `neighbourhoods[].complete` | false only for a short trailing block |
| `neighbourhoods[].seed` | block subtree root (hex) |
| `neighbourhoods[].cell`, `ring` | spiral cell and its ring |
| `neighbourhoods[].min`, `max` | cell extent in mm |
