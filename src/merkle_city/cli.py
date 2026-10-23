"""Command line: `merkle-city root|plan|build INPUT` and `merkle-city prove INPUT TARGET`."""

import json
import os
import time
from pathlib import Path
from typing import Annotated

import typer
from dotenv import load_dotenv

from merkle_city.blender.runner import BlenderError, check_version, find_blender, run_build
from merkle_city.core.inputs import (
    Leaf,
    TooManyLeavesError,
    leaves_from_directory,
    leaves_from_lines,
)
from merkle_city.core.merkle import audit_path, merkle_root, root_from_path
from merkle_city.core.plan import build_plan, plan_hash
from merkle_city.core.validate import validate_plan

app = typer.Typer(no_args_is_help=True, add_completion=False)

InputArg = Annotated[
    Path,
    typer.Argument(
        exists=True, help="A text file (one leaf per line) or a directory (one per file)."
    ),
]
KeepEmpty = Annotated[bool, typer.Option(help="Keep empty lines as leaves.")]


def _env_int(name: str) -> int | None:
    value = os.environ.get(name)
    return int(value) if value else None


def _read_leaves(source: Path, keep_empty: bool, exclude: Path | None = None) -> list[Leaf]:
    max_leaves = _env_int("MAX_LEAVES")
    try:
        if source.is_dir():
            if exclude and exclude.resolve().is_relative_to(source.resolve()):
                typer.echo(f"excluded      {exclude} (output folder)", err=True)
            result = leaves_from_directory(source, max_leaves=max_leaves, exclude=exclude)
            for skipped in result.skipped_symlinks:
                typer.echo(f"skipped link (not followed): {skipped}", err=True)
            leaves = result.leaves
        else:
            leaves = leaves_from_lines(
                source.read_bytes(), keep_empty=keep_empty, max_leaves=max_leaves
            )
    except TooManyLeavesError as error:
        raise typer.BadParameter(f"{error} (MAX_LEAVES)") from error
    if not leaves:
        raise typer.BadParameter("the input has no leaves")
    return leaves


def _write_plan(leaves: list[Leaf], out: Path, started: float) -> tuple[dict, str]:
    plan = build_plan([leaf.hash for leaf in leaves])
    digest = plan_hash(plan)
    out.mkdir(parents=True, exist_ok=True)
    (out / "plan.json").write_text(json.dumps(plan, indent=1, sort_keys=True) + "\n", "utf-8")
    typer.echo(f"root          {plan['root']}")
    typer.echo(f"leaves        {plan['leaf_count']}")
    typer.echo(f"blocks        {len(plan['blocks'])} (scale {plan['scale']})")
    typer.echo(f"palette       {plan['traits']['palette']['name']}")
    typer.echo(f"plan hash     {digest}")
    landmarks = ", ".join(lm["kind"] for lm in plan["landmarks"]) or "none"
    typer.echo(f"water         {plan['water']['kind']}; landmarks: {landmarks}")
    problems = validate_plan(plan)
    for problem in problems:
        typer.echo(f"invalid       {problem}", err=True)
    typer.echo(f"validation    {'ok' if not problems else f'{len(problems)} problems'}")
    typer.echo(f"time plan     {time.perf_counter() - started:.3f} s")
    return plan, digest


def _blender() -> Path:
    try:
        blender = find_blender(os.environ.get("BLENDER_PATH"))
        version = check_version(blender, os.environ.get("BLENDER_VERSION", "5.2"))
    except BlenderError as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(2) from error
    typer.echo(f"blender       {'.'.join(map(str, version))}")
    return blender


def _render(blender: Path, out_dir: Path, digest: str, **options) -> None:
    started = time.perf_counter()
    try:
        result = run_build(blender, out_dir / "plan.json", out_dir, plan_hash=digest, **options)
    except BlenderError as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(1) from error
    for warning in result.warnings:
        typer.echo(f"warning       {warning}", err=True)
    typer.echo(f"engine        {result.engine}")
    for phase, seconds in result.timings.items():
        typer.echo(f"time {phase:<11}{seconds:.3f} s")
    typer.echo(f"time blender  {time.perf_counter() - started:.3f} s (including startup)")
    typer.echo(f"output        {out_dir}")


def _out(out: Path | None) -> Path:
    return (out or Path(os.environ.get("OUTPUT_DIR", "out"))).resolve()


def _engine(engine: str | None) -> str:
    return (engine or os.environ.get("RENDER_ENGINE") or "EEVEE").upper()


OutOption = Annotated[Path | None, typer.Option(help="Output folder (default OUTPUT_DIR).")]
EngineOption = Annotated[str | None, typer.Option(help="EEVEE, WORKBENCH or CYCLES.")]
ResolutionOption = Annotated[int, typer.Option(min=64, max=8192)]


@app.callback()
def main() -> None:
    """Deterministic low-poly cities from the merkle root of a dataset."""
    load_dotenv()


@app.command()
def root(source: InputArg, keep_empty: KeepEmpty = False) -> None:
    """Print the merkle root and the leaves, for independent verification."""
    leaves = _read_leaves(source, keep_empty)
    for leaf in leaves:
        typer.echo(f"{leaf.hash.hex()}  {leaf.locator}")
    typer.echo(f"root {merkle_root([leaf.hash for leaf in leaves]).hex()}")


@app.command()
def plan(source: InputArg, out: OutOption = None, keep_empty: KeepEmpty = False) -> None:
    """Write plan.json only, without Blender."""
    out_dir = _out(out)
    started = time.perf_counter()
    _write_plan(_read_leaves(source, keep_empty, exclude=out_dir), out_dir, started)


@app.command()
def build(
    source: InputArg,
    out: OutOption = None,
    engine: EngineOption = None,
    resolution: ResolutionOption = 2048,
    overlay: Annotated[bool, typer.Option(help="Print the root and size on the render.")] = True,
    draco: Annotated[
        bool, typer.Option(help="Draco-compress the glb (needs a Draco decoder).")
    ] = True,
    keep_empty: KeepEmpty = False,
) -> None:
    """Write plan.json, city.blend, city.png and city.glb."""
    out_dir = _out(out)
    blender = _blender()
    started = time.perf_counter()
    _, digest = _write_plan(_read_leaves(source, keep_empty, exclude=out_dir), out_dir, started)
    _render(blender, out_dir, digest, engine=_engine(engine), resolution=resolution,
            overlay=overlay, draco=draco)  # fmt: skip


def _find_leaf(source: Path, leaves: list[Leaf], target: str) -> int:
    """Index of the leaf for `target`: a file (absolute, or relative to a source folder) or,
    for a text file, a line number."""
    if source.is_dir():
        path = Path(target)
        path = path if path.is_absolute() else source / path
        try:
            locator = path.resolve().relative_to(source.resolve()).as_posix()
        except ValueError as error:
            raise typer.BadParameter(f"{target} is not inside {source}") from error
    else:
        locator = target if target.startswith("line:") else f"line:{target}"
    for index, leaf in enumerate(leaves):
        if leaf.locator == locator:
            return index
    raise typer.BadParameter(f"{target} is not a leaf of {source}")


@app.command()
def prove(
    source: InputArg,
    target: Annotated[str, typer.Argument(help="A file of SOURCE, or a line number.")],
    out: OutOption = None,
    engine: EngineOption = None,
    resolution: ResolutionOption = 2048,
    keep_empty: KeepEmpty = False,
) -> None:
    """Prove that a file (or a line) belongs to the dataset: write proof.json, and render the
    city with the block that holds it lit and the others faded."""
    out_dir = _out(out)
    blender = _blender()
    started = time.perf_counter()
    leaves = _read_leaves(source, keep_empty, exclude=out_dir)
    index = _find_leaf(source, leaves, target)
    hashes = [leaf.hash for leaf in leaves]
    path = audit_path(hashes, index)
    root_hash = merkle_root(hashes)
    if root_from_path(hashes[index], path) != root_hash:
        raise AssertionError("the audit path does not reach the root")
    plan, digest = _write_plan(leaves, out_dir, started)
    block = index // plan["group_size"]
    proof = {
        "root": root_hash.hex(),
        "leaf_index": index,
        "leaf_hash": hashes[index].hex(),
        "leaf_count": len(hashes),
        "block": block,
        "path": [[side, sibling.hex()] for side, sibling in path],
    }
    (out_dir / "proof.json").write_text(json.dumps(proof, indent=1) + "\n", "utf-8")
    typer.echo(f"leaf          #{index} {hashes[index].hex()}")
    typer.echo(f"proof         {len(path)} hashes, verified; block {block}")
    note = f"proof · leaf #{index} · block {block} · {len(path)} hashes"
    _render(blender, out_dir, digest, engine=_engine(engine), resolution=resolution,
            highlight=block, note=note)  # fmt: skip
