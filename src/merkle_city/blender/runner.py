"""Find, check and launch Blender headless on build.py."""

import re
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

BUILD_SCRIPT = Path(__file__).with_name("build.py")
VERSION_PATTERN = re.compile(r"^Blender (\d+)\.(\d+)\.(\d+)", re.MULTILINE)
BUILD_TIMEOUT_S = 1800


class BlenderError(RuntimeError):
    """Blender is missing, has the wrong version, or the build failed."""


@dataclass(frozen=True)
class BuildResult:
    engine: str
    timings: dict[str, float] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)


def find_blender(configured: str | None) -> Path:
    """`configured` (BLENDER_PATH) if set, otherwise `blender` on PATH."""
    if configured:
        path = Path(configured)
        if not path.is_file():
            raise BlenderError(f"BLENDER_PATH does not point to a file: {path}")
        return path
    found = shutil.which("blender")
    if not found:
        raise BlenderError("Blender not found: set BLENDER_PATH in .env or add it to PATH")
    return Path(found)


def blender_version(blender: Path) -> tuple[int, int, int]:
    result = subprocess.run(
        [str(blender), "--factory-startup", "--version"],
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )
    match = VERSION_PATTERN.search(result.stdout)
    if not match:
        raise BlenderError(f"could not read the Blender version from {blender}")
    major, minor, patch = (int(part) for part in match.groups())
    return major, minor, patch


def check_version(blender: Path, required: str) -> tuple[int, int, int]:
    """`required` is `major.minor`; the patch level may differ."""
    version = blender_version(blender)
    if f"{version[0]}.{version[1]}" != required:
        found = ".".join(map(str, version))
        raise BlenderError(f"Blender {required} required, found {found} at {blender}")
    return version


def run_build(
    blender: Path,
    plan_path: Path,
    out_dir: Path,
    *,
    engine: str,
    resolution: int,
    plan_hash: str,
    overlay: bool = True,
    draco: bool = True,
    holograms_in_glb: bool = False,
    highlight: int | None = None,
    note: str = "",
) -> BuildResult:
    command = [
        str(blender),
        "--background",
        "--factory-startup",
        "--disable-autoexec",
        # One thread: the boolean that carves rivers splits faces differently from run to
        # run when it works in parallel, which would break the glb's determinism.
        "--threads",
        "1",
        "--python-exit-code",
        "1",
        "--python",
        str(BUILD_SCRIPT),
        "--",
        str(plan_path),
        str(out_dir),
        "--engine",
        engine,
        "--resolution",
        str(resolution),
        "--plan-hash",
        plan_hash,
        *([] if overlay else ["--no-overlay"]),
        *([] if draco else ["--no-draco"]),
        *(["--holograms-in-glb"] if holograms_in_glb else []),
        *([] if highlight is None else ["--highlight", str(highlight)]),
        *(["--note", note] if note else []),
    ]
    try:
        result = subprocess.run(
            command, capture_output=True, text=True, check=False, timeout=BUILD_TIMEOUT_S
        )
    except subprocess.TimeoutExpired as error:
        raise BlenderError(f"Blender build timed out after {BUILD_TIMEOUT_S} s") from error
    if result.returncode != 0:
        tail = "\n".join((result.stdout + result.stderr).splitlines()[-30:])
        raise BlenderError(f"Blender build failed (exit {result.returncode}):\n{tail}")

    timings: dict[str, float] = {}
    warnings: list[str] = []
    used_engine = engine
    for line in result.stdout.splitlines():
        if line.startswith("MERKLE_CITY_TIMING "):
            _, phase, seconds = line.split()
            timings[phase] = float(seconds)
        elif line.startswith("MERKLE_CITY_ENGINE "):
            used_engine = line.split()[1]
        elif line.startswith("MERKLE_CITY_WARNING "):
            warnings.append(line.removeprefix("MERKLE_CITY_WARNING "))
    return BuildResult(used_engine, timings, warnings)
