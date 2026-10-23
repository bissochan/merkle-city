from hashlib import sha256

import pytest
from hypothesis import given
from hypothesis import strategies as st

from merkle_city.core.merkle import (
    EmptyTreeError,
    audit_path,
    leaf_hash,
    merkle_root,
    node_hash,
    root_from_path,
)

# Certificate Transparency (RFC 6962) reference vectors: roots of the first n
# of these leaf inputs, as used by the CT and Trillian test suites.
CT_INPUTS = [
    b"",
    bytes.fromhex("00"),
    bytes.fromhex("10"),
    bytes.fromhex("2021"),
    bytes.fromhex("3031"),
    bytes.fromhex("40414243"),
    bytes.fromhex("5051525354555657"),
    bytes.fromhex("606162636465666768696a6b6c6d6e6f"),
]
CT_ROOTS = [
    "6e340b9cffb37a989ca544e6bb780a2c78901d3fb33738768511a30617afa01d",
    "fac54203e7cc696cf0dfcb42c92a1d9dbaf70ad9e621f4bd8d98662f00e3c125",
    "aeb6bcfe274b70a14fb067a5e5578264db0fa9b51af5e0ba159158f329e06e77",
    "d37ee418976dd95753c1c73862b9398fa2a2cf9b4ff0fdfe8b30cd95209614b7",
    "4e3bbb1f7b478dcfe71fb631631519a3bca12c9aefca1612bfce4c13a86264d4",
    "76e67dadbcdf1e10e1b74ddc608abd2f98dfb16fbce75277b5232a127f2087ef",
    "ddb89be403809e325750d3d263cd78929c2942b7942a34b77e122c9594a74c8c",
    "5dc9da79a70659a9ad559cb701ded9a2ab9d823aad2f4960cfe370eff4604328",
]


def rfc6962_root(leaves: list[bytes]) -> bytes:
    """Independent recursive definition from RFC 6962 section 2.1."""
    if len(leaves) == 1:
        return leaves[0]
    split = 1 << ((len(leaves) - 1).bit_length() - 1)
    return node_hash(rfc6962_root(leaves[:split]), rfc6962_root(leaves[split:]))


def leaves(count: int) -> list[bytes]:
    return [leaf_hash(i.to_bytes(4, "big")) for i in range(count)]


@pytest.mark.parametrize("count", range(1, len(CT_INPUTS) + 1))
def test_certificate_transparency_vectors(count):
    root = merkle_root([leaf_hash(data) for data in CT_INPUTS[:count]])
    assert root.hex() == CT_ROOTS[count - 1]


def test_hashes_use_domain_prefixes():
    assert leaf_hash(b"a") == sha256(b"\x00a").digest()
    assert node_hash(b"l" * 32, b"r" * 32) == sha256(b"\x01" + b"l" * 32 + b"r" * 32).digest()


@pytest.mark.parametrize("count", [1, 2, 3, 5, 7, 63, 64, 65, 127, 129])
def test_matches_rfc6962_recursive_definition(count):
    hashes = leaves(count)
    assert merkle_root(hashes) == rfc6962_root(hashes)


@pytest.mark.parametrize("block", [1, 2, 4, 8, 16])
def test_aligned_blocks_are_complete_subtrees(block):
    # 65 leaves: every aligned block of 2^k leaves is one subtree of the full tree,
    # so the root can be rebuilt from block roots.
    hashes = leaves(65)
    block_roots = [merkle_root(hashes[i : i + block]) for i in range(0, len(hashes), block)]
    assert merkle_root(block_roots) == merkle_root(hashes)


@given(st.integers(min_value=1, max_value=200))
def test_any_size_matches_rfc6962(count):
    hashes = leaves(count)
    assert merkle_root(hashes) == rfc6962_root(hashes)


def test_empty_tree_is_an_error():
    with pytest.raises(EmptyTreeError):
        merkle_root([])


def test_rejects_unhashed_leaves():
    with pytest.raises(ValueError, match="32 bytes"):
        merkle_root([b"not a hash"])


def test_audit_paths_prove_every_leaf():
    for count in (1, 2, 3, 5, 7, 64, 65):
        leaves = [leaf_hash(i.to_bytes(4, "big")) for i in range(count)]
        root = merkle_root(leaves)
        for index in range(count):
            path = audit_path(leaves, index)
            assert root_from_path(leaves[index], path) == root
            assert len(path) <= max(1, (count - 1).bit_length())
        assert root_from_path(leaves[0], audit_path(leaves, 0)[:-1] or [("left", root)]) != root
