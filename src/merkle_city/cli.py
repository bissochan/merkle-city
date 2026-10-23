"""Command line: `merkle-city root|plan|build INPUT`."""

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
from merkle_city.core.merkle import merkle_root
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


def _read_leaves(source: Path, keep_empty: bool) -> list[Leaf]:
    max_leaves = _env_int("MAX_LEAVES")
    try:
        if source.is_dir():
            result = leaves_from_directory(source, max_leaves=max_leaves)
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


def _write_plan(source: Path, keep_empty: bool, out: Path) -> tuple[dict, str]:
    started = time.perf_counter()
    leaves = _read_leaves(source, keep_empty)
    plan = build_plan([leaf.hash for leaf in leaves])
    digest = plan_hash(plan)
    out.mkdir(parents=True, exist_ok=True)
    (out / "plan.json").write_text(json.dumps(plan, indent=1, sort_keys=True) + "\n", "utf-8")
    typer.echo(f"root          {plan['root']}")
    typer.echo(f"leaves        {plan['leaf_count']}")
    typer.echo(f"blocks        {len(plan['blocks'])}")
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
def plan(
    source: InputArg,
    out: Annotated[Path | None, typer.Option(help="Output folder (default OUTPUT_DIR).")] = None,
    keep_empty: KeepEmpty = False,
) -> None:
    """Write plan.json only, without Blender."""
    _write_plan(source, keep_empty, out or Path(os.environ.get("OUTPUT_DIR", "out")))


@app.command()
def build(
    source: InputArg,
    out: Annotated[Path | None, typer.Option(help="Output folder (default OUTPUT_DIR).")] = None,
    engine: Annotated[str | None, typer.Option(help="EEVEE, WORKBENCH or CYCLES.")] = None,
    resolution: Annotated[int, typer.Option(min=64, max=8192)] = 2048,
    overlay: Annotated[bool, typer.Option(help="Print the root and size on the render.")] = True,
    draco: Annotated[
        bool, typer.Option(help="Draco-compress the glb (needs a Draco decoder).")
    ] = True,
    keep_empty: KeepEmpty = False,
) -> None:
    """Write plan.json, city.blend, city.png and city.glb."""
    out_dir = (out or Path(os.environ.get("OUTPUT_DIR", "out"))).resolve()
    engine_name = (engine or os.environ.get("RENDER_ENGINE") or "EEVEE").upper()
    try:
        blender = find_blender(os.environ.get("BLENDER_PATH"))
        version = check_version(blender, os.environ.get("BLENDER_VERSION", "5.2"))
    except BlenderError as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(2) from error
    typer.echo(f"blender       {'.'.join(map(str, version))}")

    _, digest = _write_plan(source, keep_empty, out_dir)
    started = time.perf_counter()
    try:
        result = run_build(
            blender,
            out_dir / "plan.json",
            out_dir,
            engine=engine_name,
            resolution=resolution,
            plan_hash=digest,
            overlay=overlay,
            draco=draco,
        )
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
