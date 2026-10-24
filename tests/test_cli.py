import json

from typer.testing import CliRunner

from merkle_city.cli import app
from merkle_city.core.inputs import leaves_from_lines
from merkle_city.core.merkle import merkle_root
from merkle_city.core.plan import plan_hash

runner = CliRunner()


def test_root_prints_leaves_and_root(tmp_path):
    source = tmp_path / "data.txt"
    source.write_bytes(b"alpha\nbeta\n")
    result = runner.invoke(app, ["root", str(source)])
    assert result.exit_code == 0, result.output
    expected = merkle_root([leaf.hash for leaf in leaves_from_lines(b"alpha\nbeta\n")]).hex()
    assert result.output.splitlines()[-1] == f"root {expected}"
    assert "line:1" in result.output and "alpha" not in result.output


def test_plan_writes_a_plan_whose_hash_is_reported(tmp_path):
    source = tmp_path / "data.txt"
    source.write_bytes(b"one\ntwo\nthree\n")
    out = tmp_path / "out"
    result = runner.invoke(app, ["plan", str(source), "--out", str(out)])
    assert result.exit_code == 0, result.output
    plan = json.loads((out / "plan.json").read_text("utf-8"))
    assert f"plan hash     {plan_hash(plan)}" in result.output


def test_empty_input_is_rejected(tmp_path):
    source = tmp_path / "empty.txt"
    source.write_bytes(b"\n\n")
    result = runner.invoke(app, ["plan", str(source), "--out", str(tmp_path / "out")])
    assert result.exit_code != 0
    assert "no leaves" in result.output


def test_leaf_cap_from_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("MAX_LEAVES", "1")
    source = tmp_path / "data.txt"
    source.write_bytes(b"a\nb\n")
    result = runner.invoke(app, ["root", str(source)])
    assert result.exit_code != 0
    assert "MAX_LEAVES" in result.output


def test_output_folder_inside_the_input_is_left_out(tmp_path):
    photos = tmp_path / "photos"
    (photos / "trip").mkdir(parents=True)
    (photos / "a.jpg").write_bytes(b"a")
    (photos / "trip" / "b.jpg").write_bytes(b"b")
    out = photos / "merkle-city"
    first = runner.invoke(app, ["plan", str(photos), "--out", str(out)])
    assert first.exit_code == 0, first.output
    second = runner.invoke(app, ["plan", str(photos), "--out", str(out)])
    plan = json.loads((out / "plan.json").read_text("utf-8"))
    assert plan["leaf_count"] == 2
    assert first.stdout.splitlines()[0] == second.stdout.splitlines()[0]  # same root


def test_plan_from_a_bare_root(tmp_path):
    root = "07d3cb061c955881b32915295272de60da323b95a216c48adb36558267513679"
    out = tmp_path / "out"
    result = runner.invoke(app, ["plan", "--root", root, "--blocks", "4", "--out", str(out)])
    assert result.exit_code == 0, result.output
    plan = json.loads((out / "plan.json").read_text("utf-8"))
    assert plan["root"] == root and plan["source"] == "root" and len(plan["blocks"]) == 4
    again = runner.invoke(app, ["plan", "--root", root, "--blocks", "4", "--out", str(out)])
    assert f"plan hash     {plan_hash(plan)}" in again.output


def test_root_needs_64_hex_digits_and_excludes_an_input(tmp_path):
    source = tmp_path / "data.txt"
    source.write_bytes(b"a\n")
    assert runner.invoke(app, ["plan", "--root", "abc"]).exit_code != 0
    assert runner.invoke(app, ["plan", "--root", "ab" * 31]).exit_code != 0
    both = runner.invoke(app, ["plan", str(source), "--root", "ab" * 32])
    assert both.exit_code != 0 and "exactly one" in both.output
