"""Real Blender builds. Skipped when Blender is not configured (BLENDER_PATH or PATH)."""

import json
import os
from hashlib import sha256

import pytest
from dotenv import load_dotenv

from merkle_city.blender.runner import BlenderError, check_version, find_blender, run_build
from merkle_city.core.landmarks import MAJOR, MINOR
from merkle_city.core.merkle import leaf_hash
from merkle_city.core.plan import build_plan, plan_hash
from merkle_city.core.poly import bbox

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


@pytest.mark.parametrize(("start", "kind"), [(118, "canal"), (74, "river"), (44, "lake")])
def test_water_cities_build_with_a_deterministic_glb(blender, tmp_path, start, kind):
    # Nine leaves from 118: a canal city; from 74: a river, and from 44 a lake,
    # carved out of the ground with a boolean, which must stay bit-identical too.
    plan, [(first, _), (second, _)] = build_twice(blender, tmp_path, 9, start=start)
    assert plan["water"]["kind"] == kind
    glb = (first / "city.glb").read_bytes()
    assert b'"streets"' in glb and b'"block_8_' in glb and b'"plant_00000"' in glb
    if kind in ("river", "lake"):
        assert b'"river"' in glb and b'"bridges"' in glb
    assert b'"jetties_and_foam"' in glb
    assert bool(plan["furniture"]["traffic_lights"]) == (b'"traffic_light_000"' in glb)
    assert bool(plan["water_life"]["boats"]) == (b'"boat_000"' in glb)
    assert glb == (second / "city.glb").read_bytes()


@pytest.mark.parametrize(("start", "slopes", "cliffs"), [(7, "smooth", True), (89, "rocky", False)])
def test_cities_on_uneven_ground_build_with_a_deterministic_glb(
    blender, tmp_path, start, slopes, cliffs
):
    # Nine leaves from 7: a metropolis over a sea cliff; from 89: a rocky solarpunk city, its
    # mountain over two blocks and the street between them, its rock cut by Geometry Nodes.
    plan, [(first, _), (second, _)] = build_twice(blender, tmp_path, 9, start=start)
    assert (plan["traits"]["slopes"], plan["traits"]["cliffs"]) == (slopes, cliffs)
    glb = (first / "city.glb").read_bytes()
    assert (b'"cliff"' in glb) == cliffs
    assert (b'"outcrops"' in glb) == (slopes == "rocky")
    assert b"_hillside_" in glb
    assert (b'_rock"' in glb) == (slopes == "rocky")
    assert bool(plan["massif"] and plan["massif"]["tunnels"]) == (slopes == "rocky")
    assert glb == (second / "city.glb").read_bytes()


def test_cyberpunk_city_builds_its_dressing_with_a_deterministic_glb(blender, tmp_path):
    # Nine leaves from 218: a cyberpunk river city in the rain.
    plan, [(first, _), (second, _)] = build_twice(blender, tmp_path, 9, start=218)
    assert plan["traits"]["style"] == "cyberpunk" and plan["traits"]["rain"]
    glb = (first / "city.glb").read_bytes()
    assert b'"plant_00000"' not in glb
    for name in (b'"sewers"', b'"elevated"', b'"skybridges"', b'"favelas"'):
        assert name in glb, name
    # Holograms, corporate rings, rain and steam are render only.
    for name in (b'"holograms"', b'"corporate"', b'"rain"', b'"steam"'):
        assert name not in glb, name
    assert glb == (second / "city.glb").read_bytes()


def test_metropolis_builds_its_towers_with_a_deterministic_glb(blender, tmp_path):
    # Nine leaves from 75: a metropolis on a river.
    plan, [(first, _), (second, _)] = build_twice(blender, tmp_path, 9, start=75)
    assert plan["traits"]["style"] == "metropolis"
    lots = [lot for b in plan["blocks"] for lot in b["lots"]]
    assert any(lot["use"] == "build" and lot["building"]["type"] == "skyscraper" for lot in lots)
    glb = (first / "city.glb").read_bytes()
    assert any(lot.get("cars") for lot in lots) == (b'"parked_' in glb)
    assert glb == (second / "city.glb").read_bytes()


def test_roman_town_builds_with_a_deterministic_glb(blender, tmp_path):
    # Nine leaves from 19: a Roman town on a river.
    plan, [(first, _), (second, _)] = build_twice(blender, tmp_path, 9, start=19)
    assert plan["traits"]["style"] == "rome" and plan["walls"]
    glb = (first / "city.glb").read_bytes()
    assert b'"walls"' in glb and b'"traffic_light_000"' not in glb
    assert bool(plan["aqueduct"]) == (b'"aqueduct"' in glb)
    assert bool(plan["tombs"]) == (b'"tombs"' in glb)
    assert glb == (second / "city.glb").read_bytes()


def test_medieval_town_builds_with_a_deterministic_glb(blender, tmp_path):
    # Nine leaves from 77: a medieval town on a river, with its castle and wooden bridges.
    plan, [(first, _), (second, _)] = build_twice(blender, tmp_path, 9, start=77)
    assert plan["traits"]["style"] == "medieval"
    assert any(lm["kind"] == "castle" for lm in plan["landmarks"])
    glb = (first / "city.glb").read_bytes()
    assert b'"traffic_light_000"' not in glb and b'_landmark"' in glb
    assert bool(plan["walls"]) == (b'"walls"' in glb)
    assert glb == (second / "city.glb").read_bytes()


def test_farming_town_builds_with_a_deterministic_glb(blender, tmp_path):
    # Nine leaves from 29: a farming town on a river, with its pastures.
    plan, [(first, _), (second, _)] = build_twice(blender, tmp_path, 9, start=29)
    assert plan["traits"]["style"] == "countryside"
    glb = (first / "city.glb").read_bytes()
    assert b'"traffic_light_000"' not in glb
    assert bool(plan["countryside"]["pastures"]) == (b'"pastures"' in glb)
    assert glb == (second / "city.glb").read_bytes()


def test_solarpunk_city_builds_with_a_deterministic_glb(blender, tmp_path):
    # Nine leaves from 71: a dense solarpunk city on a river.
    plan, [(first, _), (second, _)] = build_twice(blender, tmp_path, 9, start=71)
    assert plan["traits"]["style"] == "solarpunk" and plan["dense"]
    glb = (first / "city.glb").read_bytes()
    assert b'"elevated"' in glb and b'"airships"' not in glb
    assert glb == (second / "city.glb").read_bytes()


def test_futuristic_city_builds_with_a_deterministic_glb(blender, tmp_path):
    # Nine leaves from 4: a futuristic city on a river.
    plan, [(first, _), (second, _)] = build_twice(blender, tmp_path, 9, start=4)
    assert plan["traits"]["style"] == "futuristic"
    glb = (first / "city.glb").read_bytes()
    assert b'"elevated"' in glb and b'"shuttles"' not in glb
    assert glb == (second / "city.glb").read_bytes()


def test_ruins_build_with_a_deterministic_glb(blender, tmp_path):
    # Nine leaves from 3: ruins on a wide river, with broken bridges and no traffic.
    plan, [(first, _), (second, _)] = build_twice(blender, tmp_path, 9, start=3)
    assert plan["traits"]["style"] == "ruins" and not plan["vehicles"]["items"]
    glb = (first / "city.glb").read_bytes()
    assert b'"river"' in glb and b'"bridges"' in glb and b'_landmark"' in glb
    assert b'"traffic_light_000"' not in glb
    assert glb == (second / "city.glb").read_bytes()


def test_asian_town_builds_with_a_deterministic_glb(blender, tmp_path):
    # Nine leaves from 96: a dense, walled Asian town on a river, with a mountain block,
    # karst pillars and cliff houses, and a red gate in the river.
    plan, [(first, _), (second, _)] = build_twice(blender, tmp_path, 9, start=96)
    assert plan["traits"]["style"] == "asian" and plan["dense"] and plan["water_torii"]
    mountain = next(e for e in plan["blocks"] if e["kind"] == "mountain")
    glb = (first / "city.glb").read_bytes()
    assert f'"block_{mountain["index"]}_mountain"'.encode() in glb
    for name in (b'"peaks"', b'"water_torii"', b'"walls"', b'"bridges"'):
        assert name in glb, name
    assert b'"traffic_light_000"' not in glb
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
    # Nine leaves from 10: a contemporary city, whose windows can light up.
    plan = build_plan([leaf_hash(i.to_bytes(4, "big")) for i in range(10, 19)])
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
    # The overlay text, clouds and birds live only in the render and the .blend.
    assert b'"overlay"' not in draco and b'"clouds"' not in draco and b'"birds"' not in draco


MAJOR_KINDS = [kind for kind, _ in MAJOR]


@pytest.mark.parametrize("group", range(3))
def test_every_landmark_kind_and_season_builds(blender, tmp_path, group):
    # The builder owns landmark shapes. Put four major kinds on four blocks of a seafront
    # city, the four countryside kinds in its corners and a lighthouse on its pier, in
    # winter so snow and bare-tree colours are exercised too.
    # The first nine leaves that give a seafront with a lighthouse on its pier.
    plan = next(p for p in (build_plan([leaf_hash(i.to_bytes(4, "big"))
                                        for i in range(start, start + 9)])
                            for start in range(200))
                if p["water"]["kind"] == "sea"
                and any(lm["kind"] == "lighthouse" for lm in p["landmarks"]))  # fmt: skip
    plan["traits"]["season"] = "winter"
    plan["lighting"]["lamps_on"] = True
    kinds = MAJOR_KINDS[group * 4 : group * 4 + 4]
    landmarks = []
    for index, kind in enumerate(kinds):
        block = plan["blocks"][index]
        plan["blocks"][index] = {**block, "kind": "landmark", "lots": []}
        landmarks.append({"id": f"lm_b{index}", "kind": kind, "block": index,
                          "rect": list(bbox(block["polygons"][0])),
                          "base": 0, "height": 30_000})  # fmt: skip
    x0, y0, x1, y1 = plan["site"]["rect"]
    corners = [(x0 + 4_000, y0 + 4_000), (x1 - 18_000, y0 + 4_000), (x0 + 4_000, y1 - 18_000),
               (x1 - 18_000, y1 - 18_000)]  # fmt: skip
    for k, ((x, y), kind) in enumerate(zip(corners, [kind for kind, _ in MINOR], strict=True)):
        landmarks.append({"id": f"lm_c{k}", "kind": kind, "block": None,
                          "rect": [x, y, x + 14_000, y + 14_000],
                          "base": 0, "height": 20_000})  # fmt: skip
    landmarks.append(next(lm for lm in plan["landmarks"] if lm["kind"] == "lighthouse"))
    plan["landmarks"] = landmarks
    plan_path = tmp_path / "plan.json"
    plan_path.write_text(json.dumps(plan), "utf-8")
    run_build(blender, plan_path, tmp_path / "out", engine=ENGINE, resolution=32,
              plan_hash="")  # fmt: skip
    glb = (tmp_path / "out" / "city.glb").read_bytes()
    for lm in landmarks:
        if lm["block"] is not None:
            name = f"block_{lm['block']}_landmark"
        else:
            name = f"{lm['id']}_{lm['kind']}"
        assert f'"{name}"'.encode() in glb, name


def test_build_failure_is_reported(blender, tmp_path):
    bad_plan = tmp_path / "plan.json"
    bad_plan.write_text("{}", "utf-8")
    with pytest.raises(BlenderError, match="build failed"):
        run_build(blender, bad_plan, tmp_path / "out", engine=ENGINE, resolution=64, plan_hash="")


def test_highlighted_build_keeps_the_glb_and_marks_the_block(blender, tmp_path):
    # `prove` renders with --highlight: the fading happens after the export, so the glb is
    # the plain build's, byte for byte; the marker lives only in the .blend and the render.
    # The first nine leaves that give a railway, farmland and a port.
    start = next(st for st in range(200)
                 if (p := build_plan([leaf_hash(i.to_bytes(4, "big"))
                                      for i in range(st, st + 9)]))["countryside"]["railway"]
                 and p["water_life"]["port"] and p["countryside"]["fields"])  # fmt: skip
    plan, [(first, _), _] = build_twice(blender, tmp_path, 9, start=start)
    plan_path = tmp_path / "plan.json"
    out = tmp_path / "proof"
    run_build(blender, plan_path, out, engine=ENGINE, resolution=64, plan_hash=plan_hash(plan),
              highlight=2, note="proof · leaf #2 · block 2 · 4 hashes")  # fmt: skip
    glb = (out / "city.glb").read_bytes()
    assert glb == (first / "city.glb").read_bytes()
    assert b'"proof_marker"' not in glb
    assert (out / "city.png").stat().st_size > 0
    for name in (b'"railway"', b'"farmland"', b'"port"'):
        assert name in glb
