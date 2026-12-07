"""Narrow a run's detect output to one broken target.

    python -m loop.focus --out-dir OUT --target hn

When several targets break in one run, each gets its own fix job (a matrix in
canary.yml). This rewrites OUT/detect.json (broken_target) and OUT/failure.json (only
that target's failure) so prepare_case, handoff and the ledger work on one target.
The run's plan (fix_targets, deferred, results) is kept. Running it twice is harmless.
"""

import argparse
import json
import sys
from pathlib import Path


def focus(out_dir: Path, target: str) -> None:
    detect_path, failure_path = out_dir / "detect.json", out_dir / "failure.json"
    detect = json.loads(detect_path.read_text(encoding="utf-8"))
    failures = json.loads(failure_path.read_text(encoding="utf-8"))
    mine = [f for f in failures["failures"] if f["target"] == target]
    if not mine:
        raise ValueError(f"{target} did not break in this run")
    detect["broken_target"] = target
    failures["failures"] = mine
    detect_path.write_text(json.dumps(detect, indent=2) + "\n", encoding="utf-8")
    failure_path.write_text(json.dumps(failures, indent=2) + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--target", required=True)
    args = parser.parse_args(argv)
    focus(args.out_dir, args.target)
    print(f"focused {args.out_dir} on {args.target}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
