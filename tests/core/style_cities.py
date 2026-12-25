"""Cities of one style, for the style tests."""

from collections.abc import Iterator
from hashlib import sha256
from itertools import count, islice
from typing import Any

from merkle_city.core.merkle import merkle_root
from merkle_city.core.plan import build_plan, root_leaves
from merkle_city.core.traits import city_traits


def style_of(leaves: list[bytes]) -> str:
    """The style a dataset's city will have, without planning it."""
    return city_traits(merkle_root(leaves), leaves[0])["style"]


def _plans(style: str, salt: bytes) -> Iterator[dict[str, Any]]:
    for i in count():
        root = sha256(salt + i.to_bytes(2, "big")).digest()
        leaves = root_leaves(root)
        # The traits tell the style without the cost of planning a whole city.
        if city_traits(root, leaves[0])["style"] == style:
            plan = build_plan(leaves, root)
            assert plan["traits"]["style"] == style
            yield plan


def styled_plans(style: str, salt: bytes, wanted: int) -> list[dict[str, Any]]:
    """The first `wanted` cities of a style, among the roots `sha256(salt || u16be(i))`."""
    return list(islice(_plans(style, salt), wanted))
