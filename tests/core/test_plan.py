import json

import pytest

from merkle_city.core.merkle import leaf_hash
from merkle_city.core.plan import ALGORITHM, PLAN_VERSION, build_plan, canonical_json, plan_hash


def leaves(count: int) -> list[bytes]:
    return [leaf_hash(i.to_bytes(4, "big")) for i in range(count)]


# Regression goldens: a change here means every city changes. Update them only
# together with a bump of ALGORITHM (or PLAN_VERSION for schema changes).
GOLDEN_PLAN_HASHES = {
    1: "307bad1df99c01f8f3b007915fd2afa320fbb963f941f1801c9b79dbdd6dd94e",
    100: "565f8189bc394209440161e52c4d949957b39048dfe044420b0b908a56b174a8",
}


@pytest.mark.parametrize("count", sorted(GOLDEN_PLAN_HASHES))
def test_golden_plan_hashes(count):
    assert (PLAN_VERSION, ALGORITHM) == (2, "planner/2")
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
