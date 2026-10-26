"""Render the site's gallery: one city per style, each from a bare merkle root.

    uv run python scripts/build_gallery.py [--engine EEVEE] [--resolution 1280]

The roots are the first of `sha256("merkle-city/gallery/" || u32be(i))` that give each
style, so the gallery is the same on every machine for a given planner. Each city goes to
`site/public/cities/<style>/` (plan.json, city.png, city.glb), and the list to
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

from merkle_city.core.plan import build_plan, root_leaves
from merkle_city.core.styles import STYLES
from merkle_city.summary import summary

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


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--engine", default=os.environ.get("RENDER_ENGINE") or "EEVEE")
    parser.add_argument("--resolution", type=int, default=1280)
    parser.add_argument("--styles", nargs="*", help="Only these styles (default: all).")
    parser.add_argument("--keep", action="store_true", help="Keep cities already rendered.")
    args = parser.parse_args()
    cities = []
    for style, root in gallery_roots().items():
        folder = OUT / style
        wanted = not args.styles or style in args.styles
        if wanted and not (args.keep and (folder / "city.glb").exists()):
            shutil.rmtree(folder, ignore_errors=True)
            command = ["merkle-city", "build", "--root", root.hex(), "--out", str(folder),
                       "--engine", args.engine, "--resolution", str(args.resolution)]  # fmt: skip
            print(style, root.hex(), flush=True)
            subprocess.run(command, check=True)
            (folder / "city.blend").unlink(missing_ok=True)
        if (folder / "plan.json").exists():
            plan = json.loads((folder / "plan.json").read_text("utf-8"))
            cities.append({"folder": style, **summary(plan)})
    (OUT / "index.json").write_text(json.dumps(cities, indent=1) + "\n", "utf-8")
    print(f"{len(cities)} cities in {OUT}", file=sys.stderr)


if __name__ == "__main__":
    main()
