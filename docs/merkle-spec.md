# Merkle and randomness specification (v1)

Everything a city depends on is derived from the bytes defined here. Changing
any rule changes every city, so changes require a new version.

## Leaves

All hashes are SHA-256. A leaf hash is `sha256(0x00 || payload)`.

### Text lines

- The input is split on line terminators `\n`, `\r\n` and `\r`, which are removed.
- Nothing else is changed: no trimming, no Unicode normalisation; the payload is the raw line bytes.
- Empty lines are skipped (they can be kept with `--keep-empty`).
- Leaves keep the order of the lines in the file. Locator: `line:<n>`, 1-based.

### Files in a directory

- Payload: `u32be(len(path)) || path || content`, where `path` is the
  UTF-8 relative path with `/` separators and `content` the raw file bytes.
  A renamed file therefore changes its leaf.
- Leaves are ordered by the UTF-8 bytes of their relative path.
- Only regular files become leaves. Symlinks and Windows junctions are not
  followed; they are reported as skipped.

### Limits

An empty input is an error (there is no root of zero leaves). A configurable
cap (`MAX_LEAVES`) stops runaway inputs.

## Tree

- Internal node: `sha256(0x01 || left || right)`.
- Levels are built pairwise from the left; an unpaired last node is promoted
  unchanged to the next level.

This is the same tree as RFC 6962 section 2.1 (split at the largest power of
two smaller than n). Any aligned block of 2^k leaves is a complete subtree,
which is what lets a city neighbourhood be a subtree and stay unchanged when
leaves are appended.

### Test vectors

The roots for the first n of these leaf payloads come from the Certificate
Transparency test suite and are checked in `tests/core/test_merkle.py`:

| n | last payload (hex) | root |
|---|---|---|
| 1 | (empty) | `6e340b9cffb37a989ca544e6bb780a2c78901d3fb33738768511a30617afa01d` |
| 2 | `00` | `fac54203e7cc696cf0dfcb42c92a1d9dbaf70ad9e621f4bd8d98662f00e3c125` |
| 3 | `10` | `aeb6bcfe274b70a14fb067a5e5578264db0fa9b51af5e0ba159158f329e06e77` |
| 4 | `2021` | `d37ee418976dd95753c1c73862b9398fa2a2cf9b4ff0fdfe8b30cd95209614b7` |
| 5 | `3031` | `4e3bbb1f7b478dcfe71fb631631519a3bca12c9aefca1612bfce4c13a86264d4` |
| 6 | `40414243` | `76e67dadbcdf1e10e1b74ddc608abd2f98dfb16fbce75277b5232a127f2087ef` |
| 7 | `5051525354555657` | `ddb89be403809e325750d3d263cd78929c2942b7942a34b77e122c9594a74c8c` |
| 8 | `606162636465666768696a6b6c6d6e6f` | `5dc9da79a70659a9ad559cb701ded9a2ab9d823aad2f4960cfe370eff4604328` |

## Random streams

A stream key is derived from a parent key and a UTF-8 label:

```
key = sha256("merkle-city/rng/v1" || u32be(len(parent)) || parent || u32be(len(label)) || label)
```

The root stream uses the seed (for example the merkle root) as parent. Child
streams (`fork`) use the parent stream's key, so they never depend on how many
values were drawn elsewhere.

Output is SHA-256 in counter mode: block `i` is `sha256(key || u64be(i))`,
consumed as a byte string. A `u64` is the next 8 bytes, big-endian.

- `below(n)`: rejection sampling on `u64` with limit `2^64 - (2^64 mod n)`, then `value mod n`.
- `between(a, b)`: `a + below(b - a + 1)`.
- `chance(p, q)`: `below(q) < p`.
- `weighted_index(w)`: `below(sum(w))` walked through the cumulative integer weights.
- `shuffled`: Fisher-Yates from the last index down, with `below(i + 1)`.

There are no float draws: the city plan uses integer millimetres, because
libm results are not bit-identical across platforms.

## Proofs

`merkle-city prove INPUT TARGET` proves that a leaf belongs to the tree. The audit
path lists, from the leaf up, the sibling of each node and the side it stands on
(`left` or `right`); a level where the node is the unpaired last one, promoted
unchanged, adds nothing. Folding the path, `node = H(0x01 || left || right)` with
the node on the side opposite its sibling, must give the root.

`proof.json` holds `root`, `leaf_index`, `leaf_hash`, `leaf_count`, `block` (the
block the leaf's group became, `leaf_index // group_size`) and `path` as
`[side, hex]` pairs. It never holds the file name or the content.

## Cities from a bare root

`merkle-city build --root <hex>` (or `plan --root`) builds a city with no dataset
from a 32-byte root. Each of its `--blocks` (1–9, default 9) blocks gets a
stand-in leaf `sha256("merkle-city/root-leaf/v1" || root || u32be(i))`, and the
plan keeps the given root, with `source: "root"`. It is not a merkle tree of
those stand-ins: the same root always gives the same city, but no file can be
proven to belong to it.
