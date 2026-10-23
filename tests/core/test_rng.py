from collections import Counter
from hashlib import sha256

import pytest
from hypothesis import given
from hypothesis import strategies as st

from merkle_city.core.rng import DOMAIN, Stream

SEED = bytes(32)


def test_first_block_follows_the_spec():
    label = b"root"
    key = sha256(DOMAIN + (32).to_bytes(4, "big") + SEED + len(label).to_bytes(4, "big") + label)
    block = sha256(key.digest() + (0).to_bytes(8, "big")).digest()
    assert Stream(SEED, "root").u64() == int.from_bytes(block[:8], "big")


def test_golden_values():
    # Regression golden: any change here changes every generated city.
    root = Stream(SEED, "root")
    assert [root.u64() for _ in range(3)] == [
        72370551793428025,
        3590026039868391477,
        3441516691959287183,
    ]
    roads = Stream(SEED, "root").fork("roads")
    assert [roads.below(100) for _ in range(8)] == [63, 98, 14, 75, 44, 22, 45, 86]


@given(st.binary(min_size=32, max_size=32), st.integers(min_value=0, max_value=50))
def test_draws_on_one_stream_do_not_shift_another(seed, extra_draws):
    root = Stream(seed, "root")
    lamps = root.fork("lamps")
    for _ in range(extra_draws):
        lamps.u64()
        root.u64()
    trees = root.fork("trees")
    fresh_trees = Stream(seed, "root").fork("trees")
    assert [trees.u64() for _ in range(5)] == [fresh_trees.u64() for _ in range(5)]


def test_labels_and_seeds_give_different_streams():
    assert Stream(SEED, "root").fork("a").u64() != Stream(SEED, "root").fork("b").u64()
    assert Stream(SEED, "root").u64() != Stream(b"\x01" + SEED[1:], "root").u64()


@given(st.binary(min_size=32, max_size=32), st.integers(min_value=1, max_value=10**6))
def test_below_stays_in_range(seed, n):
    stream = Stream(seed, "root")
    assert all(0 <= stream.below(n) < n for _ in range(20))


def test_below_is_roughly_uniform():
    stream = Stream(SEED, "uniform")
    counts = Counter(stream.below(6) for _ in range(60_000))
    assert all(9_500 < counts[face] < 10_500 for face in range(6))


def test_between_includes_both_ends():
    stream = Stream(SEED, "between")
    assert {stream.between(3, 5) for _ in range(200)} == {3, 4, 5}


def test_weighted_index_respects_zero_weights():
    stream = Stream(SEED, "weights")
    assert {stream.weighted_index([0, 3, 0, 1]) for _ in range(200)} == {1, 3}


def test_shuffled_is_a_permutation():
    items = list(range(50))
    assert sorted(Stream(SEED, "shuffle").shuffled(items)) == items


@pytest.mark.parametrize(
    ("call", "message"),
    [
        (lambda s: s.below(0), "n must be"),
        (lambda s: s.between(2, 1), "empty range"),
        (lambda s: s.chance(3, 2), "invalid probability"),
        (lambda s: s.choice([]), "empty sequence"),
        (lambda s: s.weighted_index([0, 0]), "not all be zero"),
        (lambda s: s.weighted_index([1, -1]), "non-negative"),
    ],
)
def test_invalid_arguments(call, message):
    with pytest.raises(ValueError, match=message):
        call(Stream(SEED, "root"))
