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
            blender, plan_path, out, engine="WORKBENCH", resolution=64, plan_hash=plan_hash(plan)
        )
        outputs.append((out, result))
    return plan, outputs


def test_river_city_builds_water_and_every_bridge_style(blender, tmp_path):
    # 100 leaves from index 3: a river city whose bridges include beam and suspension styles.
    plan, [(first, _), (second, _)] = build_twice(blender, tmp_path, 100, start=3)
    assert plan["water"]["kind"] == "river"
    assert {"beam", "suspension"} <= {bridge["style"] for bridge in plan["bridges"]}
    glb = (first / "city.glb").read_bytes()
    assert b'"water"' in glb and b'"bridges"' in glb
    assert glb == (second / "city.glb").read_bytes()


def test_build_writes_outputs_and_a_deterministic_glb(blender, tmp_path):
    plan, [(first, result), (second, _)] = build_twice(blender, tmp_path, 5)
    assert result.engine == "WORKBENCH"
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
    plan_path = tmp_path / "plan.json"
    plan_path.write_text(json.dumps(plan), "utf-8")
    run_build(blender, plan_path, tmp_path / "draco", engine="WORKBENCH", resolution=64,
              plan_hash="")  # fmt: skip
    run_build(blender, plan_path, tmp_path / "plain", engine="WORKBENCH", resolution=64,
              plan_hash="", draco=False)  # fmt: skip
    draco = (tmp_path / "draco" / "city.glb").read_bytes()
    plain = (tmp_path / "plain" / "city.glb").read_bytes()
    assert b'"city_lit"' in draco and b"KHR_materials_emissive_strength" in draco
    assert b"KHR_draco_mesh_compression" in draco
    assert b"KHR_draco_mesh_compression" not in plain
    assert len(draco) * 3 < len(plain)
    assert b'"overlay"' not in draco  # the overlay text lives only in the render and .blend


def test_build_failure_is_reported(blender, tmp_path):
    bad_plan = tmp_path / "plan.json"
    bad_plan.write_text("{}", "utf-8")
    with pytest.raises(BlenderError, match="build failed"):
        run_build(
            blender, bad_plan, tmp_path / "out", engine="WORKBENCH", resolution=64, plan_hash=""
        )
