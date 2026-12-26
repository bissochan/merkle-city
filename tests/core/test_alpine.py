"""Sights, bridges, ways up and wild corners of the mountain in the city."""

import copy
from collections import Counter
from functools import cache
from hashlib import sha256
from itertools import islice

from merkle_city.core.alpine import ASCENTS, BRIDGES, SIGHTS, sight_lots
from merkle_city.core.plan import build_plan, root_leaves
from merkle_city.core.traits import city_traits
from merkle_city.core.validate import validate_plan


def root(i: int) -> bytes:
    return sha256(b"alpine%d" % i).digest()


@cache
def mountains() -> tuple:
    """Rocky cities of nine blocks, in every style."""
    found = (r for r in map(root, range(3_000))
             if city_traits(r, root_leaves(r, 9)[0])["slopes"] == "rocky")  # fmt: skip
    plans = (build_plan(root_leaves(r, 9), r) for r in found)
    return tuple(islice((p for p in plans if p["massif"]), 70))


def features(plan: dict) -> set[str]:
    f = plan["massif"]["features"]
    kinds = ("bridge", "ascent", "fall", "arch", "ferrata", "stairs", "railings", "tents", "snow")
    found = {k for k in kinds if f[k]} | {m["kind"] for m in f["mouths"]}
    return found | ({"sight"} if f["rim"] or sight_lots(plan, "sight") else set())


def test_everything_appears_but_nothing_always():
    counts = Counter(k for p in mountains() for k in features(p))
    assert set(counts) == {"sight", "bridge", "ascent", "fall", "arch", "ferrata", "stairs",
                           "railings", "tents", "snow", "cave", "mine"}  # fmt: skip
    assert max(counts.values()) < len(mountains())


def test_mountains_with_sights_are_valid():
    for plan in mountains():
        assert validate_plan(plan) == []


def test_a_sight_takes_the_hologram_of_the_building_it_replaces():
    r = bytes.fromhex("d4070709f08b49fac22a10df4cbcf60a5eda08b0d82ac083a4aa3dc54a3d7ccd")
    plan = build_plan(root_leaves(r, 9), r)
    assert [lot["sight"]["kind"] for lot in sight_lots(plan, "sight")] == ["relay"]
    assert validate_plan(plan) == []


def test_pines_keep_off_the_planters_on_the_pavement():
    r = bytes.fromhex("7d92c133b0345096d7d8d0c7458fe8a3eeef85e5b774e88cda187f165d97a468")
    assert validate_plan(build_plan(root_leaves(r, 4), r)) == []


def test_bridges_sights_and_ways_up_match_the_style():
    seen = set()
    for plan in mountains():
        style, f = plan["traits"]["style"], plan["massif"]["features"]
        kinds = [lot["sight"]["kind"] for lot in sight_lots(plan, "sight")]
        kinds += [f["rim"]["kind"]] if f["rim"] else []
        assert len(kinds) <= 1 and all(k in sum(SIGHTS[style], ()) for k in kinds)
        assert not f["bridge"] or f["bridge"]["kind"] == BRIDGES[style]
        assert not f["ascent"] or f["ascent"]["kind"] in ASCENTS[style]
        assert not f["snow"] or plan["traits"]["season"] == "winter"
        seen.add(style)
    assert seen == set(BRIDGES)


def test_a_bridge_runs_level_from_the_top_to_its_pinnacle():
    spans = [p for p in mountains() if p["massif"]["features"]["bridge"]]
    for plan in spans:
        m = plan["massif"]
        bridge, (lot,) = m["features"]["bridge"], sight_lots(plan, "stack")
        top = m["base"] + m["height"]
        assert bridge["from"][2] == bridge["to"][2] == top
        assert lot["base"] + lot["stack"]["height"] == top
        assert "building" not in lot


def test_the_validator_reports_misplaced_sights():
    def with_feature(check) -> dict:
        return copy.deepcopy(next(p for p in mountains() if check(p)))

    plan = with_feature(lambda p: p["massif"]["features"]["bridge"])
    plan["massif"]["features"]["bridge"]["to"][2] -= 2_000
    assert "massif: its bridge is out of place" in validate_plan(plan)

    plan = with_feature(lambda p: sight_lots(p, "station"))
    plan["massif"]["features"]["ascent"] = None
    assert "massif: a cableway and its station do not match" in validate_plan(plan)

    plan = with_feature(lambda p: sight_lots(p, "sight"))
    lot = sight_lots(plan, "sight")[0]
    lot["sight"]["rect"][2] += 60_000
    assert f"{lot['id']}: its sight leaves the lot" in validate_plan(plan)

    plan = with_feature(lambda p: p["massif"]["features"]["mouths"])
    plan["massif"]["features"]["mouths"][0]["clear"][:2] = [0, 0]
    assert "massif: a pool or a cave is off its flank" in validate_plan(plan)
