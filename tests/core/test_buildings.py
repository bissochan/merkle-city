from hypothesis import given, settings
from hypothesis import strategies as st

from merkle_city.core.blocks import plan_block
from merkle_city.core.buildings import TYPES, front_sides, plan_building
from merkle_city.core.geometry import contains
from merkle_city.core.layout import blocks
from merkle_city.core.merkle import leaf_hash
from merkle_city.core.rng import Stream
from merkle_city.core.traits import palette

PALETTE = palette("pop")
BLOCK = (0, 0, 48_000, 48_000)


def test_front_sides_are_the_block_edges():
    assert front_sides((0, 0, 24_000, 24_000), BLOCK) == ["s", "w"]
    assert front_sides((16_000, 0, 32_000, 24_000), BLOCK) == ["s"]
    assert front_sides(BLOCK, BLOCK) == ["s", "e", "n", "w"]


lots = st.sampled_from([(0, 0, 24_000, 24_000), (0, 0, 16_000, 24_000), (0, 0, 48_000, 24_000),
                        (0, 0, 12_000, 24_000), BLOCK])  # fmt: skip


@settings(max_examples=300, deadline=None)
@given(st.binary(min_size=32, max_size=32), lots, st.integers(0, 1),
       st.sampled_from(["modern", "classic", "mixed"]))  # fmt: skip
def test_building_is_valid(seed, lot, ring, architecture):
    b = plan_building(lot, "b0_l0", BLOCK, ring, 3, architecture, PALETTE, Stream(seed, "block"))
    floors, centre_floors, floor_height, _, _ = TYPES[b["type"]]
    low, high = centre_floors if ring == 0 else floors
    assert low <= b["floors"] <= high
    assert b["fronts"] == front_sides(lot, BLOCK)
    stack = [t for t in b["tiers"] if t["part"] in ("body", "setback")]
    assert sum(t["floors"] for t in stack) == b["floors"]
    assert stack[-1]["z"][1] == b["floors"] * floor_height
    for lower, upper in zip(stack, stack[1:], strict=False):
        assert lower["z"][1] == upper["z"][0] and contains(lower["rect"], upper["rect"])
    assert all(contains(lot, tuple(t["rect"])) for t in b["tiers"])
    assert all(contains(tuple(b["footprint"]), tuple(t["rect"])) for t in b["tiers"])
    top = tuple(stack[-1]["rect"])
    for wing in (t for t in b["tiers"] if t["part"] == "wing"):
        assert wing["z"][0] == 0 and 2 <= wing["floors"] <= b["floors"]
        assert b["plan"] in ("L", "U")
    for tower in (t for t in b["tiers"] if t["part"] == "tower"):
        assert contains(top, tuple(tower["rect"])) and tower["z"][0] == stack[-1]["z"][1]
        assert b["tower_cap"] in ("dome", "pyramid", "flat")
    assert all(contains(top, (x, y, x, y)) for _, x, y in b["roof_props"])
    if b["roof_use"]:
        assert b["roof"] == "flat" and contains(top, tuple(b["roof_use"]["rect"]))
    assert (b["roof"] == "gable") <= (b["type"] == "rowhouse")
    assert (b["roof"] in ("mansard", "hip")) <= (b["type"] in ("walkup", "apartment"))
    assert b["roof_props"] == [] or b["roof"] == "flat"
    assert (b["colour2"] is not None) == (b["facade"] == "two_tone") and b["colour2"] != 3
    if b["mural"]:
        assert b["mural"]["side"] not in b["fronts"]
    assert 0 <= b["accent"] < len(PALETTE["accents"]) and b["trim"] in (0, 1)


def test_every_massing_and_roof_appears():
    seen = set()
    stream = Stream(bytes(32), "block")
    for i in range(400):
        lot = ((0, 0, 24_000, 24_000), (0, 0, 48_000, 24_000))[i % 2]
        b = plan_building(lot, f"b0_l{i}", BLOCK, i % 2, 0, ("classic", "modern")[i // 2 % 2],
                          PALETTE, stream)  # fmt: skip
        seen |= {b["plan"], b["roof"], b["facade"], b["tower_cap"],
                 b["roof_use"] and b["roof_use"]["kind"]}  # fmt: skip
    assert {
        "bar",
        "L",
        "U",
        "mansard",
        "hip",
        "flat",
        "garden",
        "two_tone",
        "mural",
        "dome",
        "terrace",
        "solar",
        "greenhouse",
        "vegetables",
    } <= seen


def test_wall_colours_are_distinct_within_a_block():
    for block in blocks([leaf_hash(i.to_bytes(4, "big")) for i in range(9)]):
        for k in range(40):
            entry, _, _ = plan_block(
                type(block)(**{**block.__dict__, "seed": bytes([k]) * 32}), "mixed", PALETTE, False
            )
            colours = [lot["building"]["colour"] for lot in entry["lots"] if lot["use"] == "build"]
            assert len(colours) == len(set(colours))


def test_architecture_restyles_but_never_moves_buildings():
    stream = Stream(bytes(32), "block")
    shape = ("type", "floors", "floor_height", "fronts", "tiers", "colour", "accent", "lit_seed")
    lot = (0, 0, 24_000, 24_000)
    results = [
        plan_building(lot, f"b0_l{i}", BLOCK, 1, 0, style, PALETTE, stream)
        for style in ("modern", "classic")
        for i in range(30)
    ]
    modern, classic = results[:30], results[30:]
    assert [{k: b[k] for k in shape} for b in modern] == [{k: b[k] for k in shape} for b in classic]
