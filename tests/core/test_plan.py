import json

import pytest

from merkle_city.core.merkle import leaf_hash
from merkle_city.core.plan import ALGORITHM, PLAN_VERSION, build_plan, canonical_json, plan_hash


def leaves(count: int) -> list[bytes]:
    return [leaf_hash(i.to_bytes(4, "big")) for i in range(count)]


# Regression goldens: a change here means every city changes. Update them only
# together with a bump of ALGORITHM (or PLAN_VERSION for schema changes).
GOLDEN_PLAN_HASHES = {
    1: "88d82c9b196e7ea708a1f4aa9c6c168015e6dafbca617ce522883870cea0460a",
    100: "aac6c511a93b38f349320b370f800b9942562a683f6acdbbc8a6289a2506b8f5",
}


@pytest.mark.parametrize("count", sorted(GOLDEN_PLAN_HASHES))
def test_golden_plan_hashes(count):
    assert (PLAN_VERSION, ALGORITHM) == (1, "planner/1")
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
