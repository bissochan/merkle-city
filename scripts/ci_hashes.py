"""Record and compare the reference city's hashes across CI systems.

    ci_hashes.py OUT_DIR HASHES.json            write plan and glb hashes of a build
    ci_hashes.py --compare A.json B.json        fail if the plans differ; report the glb

The compare mode uses only the standard library, so it runs without installing the project.
"""

import json
import os
import sys
from hashlib import sha256
from pathlib import Path


def record(out_dir: Path, target: Path) -> None:
    from merkle_city.core.plan import plan_hash

    plan = json.loads((out_dir / "plan.json").read_text("utf-8"))
    hashes = {
        "plan": plan_hash(plan),
        "glb": sha256((out_dir / "city.glb").read_bytes()).hexdigest(),
    }
    target.write_text(json.dumps(hashes, indent=1) + "\n", "utf-8")
    print(json.dumps(hashes))


def compare(paths: list[Path]) -> int:
    hashes = {path.stem: json.loads(path.read_text("utf-8")) for path in paths}
    plans = {h["plan"] for h in hashes.values()}
    glbs = {h["glb"] for h in hashes.values()}
    lines = ["| system | plan | glb |", "|---|---|---|"]
    lines += [f"| {name} | `{h['plan'][:16]}` | `{h['glb'][:16]}` |" for name, h in hashes.items()]
    lines.append("")
    lines.append(f"Plan identical across systems: **{'yes' if len(plans) == 1 else 'NO'}**")
    lines.append(f"glb identical across systems: **{'yes' if len(glbs) == 1 else 'no'}** "
                 "(measured, not promised)")  # fmt: skip
    report = "\n".join(lines)
    print(report)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as handle:
            handle.write(report + "\n")
    return 0 if len(plans) == 1 else 1


if __name__ == "__main__":
    if sys.argv[1:2] == ["--compare"]:
        sys.exit(compare([Path(p) for p in sys.argv[2:]]))
    record(Path(sys.argv[1]), Path(sys.argv[2]))
