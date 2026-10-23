"""Deterministic PRNG with independent, labelled streams.

Each stream is SHA-256 in counter mode over a key derived from its parent key
and its label, so adding draws to one stream never shifts another. Only
integer draws are offered: the plan stores integer millimetres, and float
maths from libm is not bit-identical across platforms.
"""

from collections.abc import Sequence
from hashlib import sha256

DOMAIN = b"merkle-city/rng/v1"
U64_RANGE = 1 << 64


def _derive_key(parent: bytes, label: str) -> bytes:
    label_bytes = label.encode("utf-8")
    return sha256(
        DOMAIN
        + len(parent).to_bytes(4, "big")
        + parent
        + len(label_bytes).to_bytes(4, "big")
        + label_bytes
    ).digest()


class Stream:
    """A labelled random stream. Create the root with `Stream(seed, "root")`."""

    def __init__(self, parent: bytes, label: str) -> None:
        self._key = _derive_key(parent, label)
        self._counter = 0
        self._buffer = b""

    def fork(self, label: str) -> Stream:
        """Child stream that depends only on this stream's key and the label, not on draws."""
        return Stream(self._key, label)

    def _bytes(self, count: int) -> bytes:
        while len(self._buffer) < count:
            block = sha256(self._key + self._counter.to_bytes(8, "big")).digest()
            self._buffer += block
            self._counter += 1
        out, self._buffer = self._buffer[:count], self._buffer[count:]
        return out

    def u64(self) -> int:
        return int.from_bytes(self._bytes(8), "big")

    def below(self, n: int) -> int:
        """Uniform integer in [0, n), unbiased by rejection sampling."""
        if not 0 < n <= U64_RANGE:
            raise ValueError(f"n must be in (0, 2^64], got {n}")
        limit = U64_RANGE - U64_RANGE % n
        while (value := self.u64()) >= limit:
            pass
        return value % n

    def between(self, low: int, high: int) -> int:
        """Uniform integer in [low, high], both ends included."""
        if low > high:
            raise ValueError(f"empty range [{low}, {high}]")
        return low + self.below(high - low + 1)

    def chance(self, numerator: int, denominator: int) -> bool:
        """True with probability numerator / denominator."""
        if not 0 <= numerator <= denominator:
            raise ValueError(f"invalid probability {numerator}/{denominator}")
        return self.below(denominator) < numerator

    def choice[T](self, items: Sequence[T]) -> T:
        if not items:
            raise ValueError("cannot choose from an empty sequence")
        return items[self.below(len(items))]

    def weighted_index(self, weights: Sequence[int]) -> int:
        """Index drawn with probability proportional to its non-negative integer weight."""
        if any(weight < 0 for weight in weights):
            raise ValueError("weights must be non-negative")
        total = sum(weights)
        if total == 0:
            raise ValueError("weights must not all be zero")
        target = self.below(total)
        for index, weight in enumerate(weights):
            if target < weight:
                return index
            target -= weight
        raise AssertionError("unreachable")

    def shuffled[T](self, items: Sequence[T]) -> list[T]:
        """New list with the items in Fisher-Yates order."""
        result = list(items)
        for i in range(len(result) - 1, 0, -1):
            j = self.below(i + 1)
            result[i], result[j] = result[j], result[i]
        return result
