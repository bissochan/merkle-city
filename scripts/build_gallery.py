"""Render the site's gallery: one city per style and one with a mountain per style, each
from a bare merkle root.

    uv run python scripts/build_gallery.py [--engine EEVEE] [--resolution 1280]

The roots are the first of `sha256("merkle-city/gallery/" || u32be(i))` that give each
style, then a mountain with a bridge and a main sight, so the gallery is the same on every
machine for a given planner. Each city goes to `site/public/cities/<style>/` or
`<style>-mountain/` (plan.json, city.png, city.glb), and the list to
`site/public/cities/index.json`, which the site reads.
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
from hashlib import sha256
from pathlib import Path

from merkle_city.core.plan import ALGORITHM, build_plan, root_leaves
from merkle_city.core.styles import STYLES
from merkle_city.core.traits import city_traits
from merkle_city.summary import summary

CLI = "from merkle_city.cli import app; app()"
OUT = Path(__file__).resolve().parents[1] / "site" / "public" / "cities"


def gallery_roots() -> dict[str, bytes]:
    """The first root that gives each style."""
    found: dict[str, bytes] = {}
    i = 0
    while len(found) < len(STYLES):
        root = sha256(b"merkle-city/gallery/" + i.to_bytes(4, "big")).digest()
        style = build_plan(root_leaves(root), root)["traits"]["style"]
        found.setdefault(style, root)
        i += 1
    return {style: found[style] for style in STYLES}


def mountain_roots() -> dict[str, bytes]:
    """The first root that gives each style a mountain with a bridge and a main sight."""
    found: dict[str, bytes] = {}
    i = 0
    while len(found) < len(STYLES):
        root = sha256(b"merkle-city/gallery/" + i.to_bytes(4, "big")).digest()
        i += 1
        # The traits are cheap to read: plan the rocky cities alone.
        traits = city_traits(root, root_leaves(root)[0])
        if traits["slopes"] != "rocky" or traits["style"] in found:
            continue
        city = summary(build_plan(root_leaves(root), root))
        if len(city["sights"]) >= 2 and city["sights"][1].endswith("_bridge"):
            found[traits["style"]] = root
    return {style: found[style] for style in STYLES}


def current(folder: Path, root: bytes) -> bool:
    """Whether the folder holds this root's city, as this planner makes it."""
    if not all((folder / name).exists() for name in ("plan.json", "city.png", "city.glb")):
        return False
    plan = json.loads((folder / "plan.json").read_text("utf-8"))
    return (plan["root"], plan["algorithm"]) == (root.hex(), ALGORITHM)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--engine", default=os.environ.get("RENDER_ENGINE") or "EEVEE")
    parser.add_argument("--resolution", type=int, default=1280)
    parser.add_argument("--styles", nargs="*", help="Only these styles (default: all).")
    parser.add_argument("--keep", action="store_true", help="Keep cities already rendered.")
    args = parser.parse_args()
    cities = []
    chosen = [("styles", style, style, root) for style, root in gallery_roots().items()]
    chosen += [("mountains", style, f"{style}-mountain", root)
               for style, root in mountain_roots().items()]  # fmt: skip
    for section, style, name, root in chosen:
        folder = OUT / name
        wanted = not args.styles or style in args.styles
        if wanted and not (args.keep and current(folder, root)):
            shutil.rmtree(folder, ignore_errors=True)
            command = [sys.executable, "-c", CLI, "build", "--root", root.hex(),
                       "--out", str(folder), "--engine", args.engine,
                       "--resolution", str(args.resolution)]  # fmt: skip
            print(name, root.hex(), flush=True)
            subprocess.run(command, check=True)
            (folder / "city.blend").unlink(missing_ok=True)
        if current(folder, root):
            plan = json.loads((folder / "plan.json").read_text("utf-8"))
            cities.append({"folder": name, "section": section, **summary(plan)})
    (OUT / "index.json").write_text(json.dumps(cities, indent=1) + "\n", "utf-8")
    print(f"{len(cities)} cities in {OUT}", file=sys.stderr)


if __name__ == "__main__":
    main()
