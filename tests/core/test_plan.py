import json

import pytest

from merkle_city.core.merkle import leaf_hash
from merkle_city.core.plan import ALGORITHM, PLAN_VERSION, build_plan, canonical_json, plan_hash


def leaves(count: int) -> list[bytes]:
    return [leaf_hash(i.to_bytes(4, "big")) for i in range(count)]


# Regression goldens: a change here means every city changes. Update them only
# together with a bump of ALGORITHM (or PLAN_VERSION for schema changes).
GOLDEN_PLAN_HASHES = {
    1: "57b70a64202e6dcac00710a12817af3cae577f448141d31cd4a43804d09a5c90",
    100: "82199de817eaf607b2d1a7d59c675e507a6b33f5b40169bf0819f990951a2d2f",
}


@pytest.mark.parametrize("count", sorted(GOLDEN_PLAN_HASHES))
def test_golden_plan_hashes(count):
    assert (PLAN_VERSION, ALGORITHM) == (3, "planner/3")
    assert plan_hash(build_plan(leaves(count))) == GOLDEN_PLAN_HASHES[count]


def test_plan_is_stable_across_calls():
    assert canonical_json(build_plan(leaves(100))) == canonical_json(build_plan(leaves(100)))


def test_plan_summary_fields():
    plan = build_plan(leaves(100))
    assert plan["units"] == "mm"
    assert plan["leaf_count"] == 100
    assert plan["block_size"] == 2
    assert len(plan["neighbourhoods"]) == 50
    assert plan["terrain_seed"] == leaves(1)[0].hex()


def test_canonical_json_round_trips():
    plan = build_plan(leaves(10))
    assert json.loads(canonical_json(plan)) == plan


def test_floats_are_rejected():
    plan = build_plan(leaves(1))
    plan["neighbourhoods"][0]["min"][0] = 0.5
    with pytest.raises(TypeError, match=r"neighbourhoods\[0\]\.min\[0\]"):
        canonical_json(plan)
