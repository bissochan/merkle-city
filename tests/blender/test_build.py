"""Real Blender builds. Skipped when Blender is not configured (BLENDER_PATH or PATH)."""

import json
import os
from hashlib import sha256

import pytest
from dotenv import load_dotenv

from merkle_city.blender.runner import BlenderError, check_version, find_blender, run_build
from merkle_city.core.merkle import leaf_hash
from merkle_city.core.plan import build_plan, plan_hash

pytestmark = pytest.mark.blender

ENGINE = os.environ.get("MERKLE_CITY_TEST_ENGINE", "WORKBENCH")
"""CI runners have no GPU and set CYCLES (CPU); locally Workbench is faster."""


@pytest.fixture(scope="module")
def blender():
    load_dotenv()
    try:
        path = find_blender(os.environ.get("BLENDER_PATH"))
        check_version(path, os.environ.get("BLENDER_VERSION", "5.2"))
    except BlenderError as error:
        pytest.skip(str(error))
    return path


def build_twice(blender, tmp_path, leaf_count: int, start: int = 0):
    plan = build_plan([leaf_hash(i.to_bytes(4, "big")) for i in range(start, start + leaf_count)])
    plan_path = tmp_path / "plan.json"
    plan_path.write_text(json.dumps(plan), "utf-8")
    outputs = []
    for run in ("a", "b"):
        out = tmp_path / run
        result = run_build(
            blender, plan_path, out, engine=ENGINE, resolution=64, plan_hash=plan_hash(plan)
        )
        outputs.append((out, result))
    return plan, outputs


def test_canal_city_builds_and_its_glb_is_deterministic(blender, tmp_path):
    # 9 leaves from index 3: a nine-block canal city with bridges at its crossings.
    plan, [(first, _), (second, _)] = build_twice(blender, tmp_path, 9, start=3)
    assert plan["water"]["kind"] == "canal"
    glb = (first / "city.glb").read_bytes()
    assert b'"streets"' in glb and b'"block_8_' in glb and b'"plant_00000"' in glb
    assert glb == (second / "city.glb").read_bytes()


def test_build_writes_outputs_and_a_deterministic_glb(blender, tmp_path):
    plan, [(first, result), (second, _)] = build_twice(blender, tmp_path, 5)
    assert result.engine == ENGINE
    assert {"geometry", "render", "export_glb"} <= result.timings.keys()
    for name in ("city.blend", "city.png", "city.glb"):
        assert (first / name).stat().st_size > 0
    glb = (first / "city.glb").read_bytes()
    assert sha256(glb).digest() == sha256((second / "city.glb").read_bytes()).digest()
    assert plan["root"].encode() in glb  # scene extras carry the merkle root


def test_night_glb_has_lit_windows_and_no_overlay(blender, tmp_path):
    plan = build_plan([leaf_hash(i.to_bytes(4, "big")) for i in range(9)])
    plan["traits"]["time_of_day"] = "night"
    plan["lighting"]["lit_permille"] = dict.fromkeys(plan["lighting"]["lit_permille"], 1000)
    plan["lighting"]["lamps_on"] = True
    plan_path = tmp_path / "plan.json"
    plan_path.write_text(json.dumps(plan), "utf-8")
    run_build(blender, plan_path, tmp_path / "draco", engine=ENGINE, resolution=64,
              plan_hash="")  # fmt: skip
    run_build(blender, plan_path, tmp_path / "plain", engine=ENGINE, resolution=64,
              plan_hash="", draco=False)  # fmt: skip
    draco = (tmp_path / "draco" / "city.glb").read_bytes()
    plain = (tmp_path / "plain" / "city.glb").read_bytes()
    assert b'"city_lit"' in draco and b"KHR_materials_emissive_strength" in draco
    # Street lights are real spot lights in the scene, not geometry, so the glb has none.
    assert b'"city_glow"' not in draco and b'"street_light_' not in draco
    assert b"KHR_draco_mesh_compression" in draco
    assert b"KHR_draco_mesh_compression" not in plain
    assert len(draco) * 3 < len(plain)
    assert b'"overlay"' not in draco  # the overlay text lives only in the render and .blend


@pytest.mark.parametrize("kind", ["fountain", "ferris_wheel", "chapel", "clock_tower"])
def test_every_landmark_kind_and_season_builds(blender, tmp_path, kind):
    # The builder owns landmark shapes: put each kind on the centre block of a seafront
    # city with a lighthouse, in winter so snow and bare-tree colours are exercised too.
    plan = build_plan([leaf_hash(i.to_bytes(4, "big")) for i in range(9)])
    assert plan["water"]["kind"] == "sea"
    plan["traits"]["season"] = "winter"
    plan["lighting"]["lamps_on"] = True
    plan["blocks"][0] = {**plan["blocks"][0], "kind": "landmark", "lots": []}
    side = plan["water"]["side"]
    pier = {
        "north": [-3_000, 128_000, 3_000, 164_000],
        "south": [-3_000, -164_000, 3_000, -128_000],
        "east": [128_000, -3_000, 164_000, 3_000],
        "west": [-164_000, -3_000, -128_000, 3_000],
    }
    plan["landmarks"] = [
        {"id": "lm_0", "kind": kind, "block": 0, "rect": plan["blocks"][0]["rect"],
         "height": 30_000},
        {"id": "lm_1", "kind": "lighthouse", "block": None, "rect": pier[side], "side": side,
         "height": 18_000},
    ]  # fmt: skip
    plan_path = tmp_path / "plan.json"
    plan_path.write_text(json.dumps(plan), "utf-8")
    run_build(blender, plan_path, tmp_path / "out", engine=ENGINE, resolution=32,
              plan_hash="")  # fmt: skip
    glb = (tmp_path / "out" / "city.glb").read_bytes()
    assert b'"block_0_landmark"' in glb and b'"lm_1_lighthouse"' in glb


def test_build_failure_is_reported(blender, tmp_path):
    bad_plan = tmp_path / "plan.json"
    bad_plan.write_text("{}", "utf-8")
    with pytest.raises(BlenderError, match="build failed"):
        run_build(blender, bad_plan, tmp_path / "out", engine=ENGINE, resolution=64, plan_hash="")
