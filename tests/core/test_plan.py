import json

import pytest

from merkle_city.core.merkle import leaf_hash
from merkle_city.core.plan import ALGORITHM, PLAN_VERSION, build_plan, canonical_json, plan_hash


def leaves(count: int, start: int = 0) -> list[bytes]:
    return [leaf_hash(i.to_bytes(4, "big")) for i in range(start, start + count)]


# Regression goldens: a change here means every city changes. Update them only
# together with a bump of ALGORITHM (or PLAN_VERSION for schema changes).
# (count, first leaf index) -> plan hash; (100, 3) is a river city with bridges.
GOLDEN_PLAN_HASHES = {
    (1, 0): "f8b829b8518eac004f666905c799ce29f5a229bb689eb095e013eb46dc1985a0",
    (100, 0): "103457d44c03eae82565a40b740504c6fb23a77ed1ad001a6eca32808c7acaa6",
    (100, 3): "fca1d158f3c2261fb4595183605f6c77f2c2c3ae331ab9f330e456335758860c",
}


@pytest.mark.parametrize(("count", "start"), sorted(GOLDEN_PLAN_HASHES))
def test_golden_plan_hashes(count, start):
    assert (PLAN_VERSION, ALGORITHM) == (4, "planner/4")
    assert plan_hash(build_plan(leaves(count, start))) == GOLDEN_PLAN_HASHES[(count, start)]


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
