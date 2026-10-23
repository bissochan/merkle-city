"""Merkle tree hashing as specified in docs/merkle-spec.md (RFC 6962 style, SHA-256)."""

from collections.abc import Sequence
from hashlib import sha256

LEAF_PREFIX = b"\x00"
NODE_PREFIX = b"\x01"
HASH_SIZE = 32


class EmptyTreeError(ValueError):
    """A merkle root was requested for zero leaves."""


def leaf_hash(data: bytes) -> bytes:
    return sha256(LEAF_PREFIX + data).digest()


def node_hash(left: bytes, right: bytes) -> bytes:
    return sha256(NODE_PREFIX + left + right).digest()


def merkle_root(leaves: Sequence[bytes]) -> bytes:
    """Root of the tree over already-hashed leaves.

    Pairs are hashed level by level and an unpaired last node is promoted
    unchanged, which yields the same tree as RFC 6962's split at the largest
    power of two smaller than n. Aligned blocks of 2^k leaves are therefore
    complete subtrees, which the city planner relies on for neighbourhoods.
    """
    if not leaves:
        raise EmptyTreeError("a merkle tree needs at least one leaf")
    for leaf in leaves:
        if len(leaf) != HASH_SIZE:
            raise ValueError(f"leaf hashes must be {HASH_SIZE} bytes, got {len(leaf)}")
    level = list(leaves)
    while len(level) > 1:
        paired = [node_hash(level[i], level[i + 1]) for i in range(0, len(level) - 1, 2)]
        if len(level) % 2:
            paired.append(level[-1])
        level = paired
    return level[0]


def audit_path(leaves: Sequence[bytes], index: int) -> list[tuple[str, bytes]]:
    """The sibling hashes from leaf `index` up to the root, as ("left"|"right", hash): the
    side the sibling stands on. Levels where the node is promoted unpaired add nothing."""
    if not 0 <= index < len(leaves):
        raise IndexError(f"leaf index {index} out of range for {len(leaves)} leaves")
    path = []
    level = list(leaves)
    while len(level) > 1:
        if index % 2:
            path.append(("left", level[index - 1]))
        elif index + 1 < len(level):
            path.append(("right", level[index + 1]))
        paired = [node_hash(level[i], level[i + 1]) for i in range(0, len(level) - 1, 2)]
        if len(level) % 2:
            paired.append(level[-1])
        level, index = paired, index // 2
    return path


def root_from_path(leaf: bytes, path: Sequence[tuple[str, bytes]]) -> bytes:
    """Fold an audit path back into the root it proves membership in."""
    node = leaf
    for side, sibling in path:
        node = node_hash(sibling, node) if side == "left" else node_hash(node, sibling)
    return node
