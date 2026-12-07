"""Time a human fixing an eval case, scored exactly like an agent run.

    uv run python -m evals.time_manual_fix --case gh-stargazers-href

Makes the same work directory an agent gets (repo copy, broken page added as a fixture,
no oracle), prints what the agent would be told, and starts a clock. Fix the parser in
that directory, then press Enter. The fix is scored with the same oracle, suite and
guard as agent runs, and the time goes to evals/results/manual-fixes.csv.

This is the "manual fix time" input of the hours-saved estimate in LOOP_CARD.md.
Do it without AI help (turn off editor completions), or the number means nothing.
"""

import argparse
import csv
import json
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

from evals import run_evals
from evals.run_evals import ROOT, make_workdir, remove_workdir, score

OUT = ROOT / "evals" / "results" / "manual-fixes.csv"
FIELDS = ["date", "case", "who", "seconds", "passed", "oracle", "suite", "guard", "notes"]


def main(argv: list[str] | None = None, wait=input) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--case", required=True)
    parser.add_argument("--who", default="human")
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args(argv)

    cases_dir = run_evals.CASES_DIR
    case = json.loads((cases_dir / args.case / "meta.json").read_text(encoding="utf-8"))
    broken = cases_dir / case["id"] / "broken.html"
    workdir, agent_case = make_workdir(case, broken)
    try:
        print(f"\nWork directory: {workdir}")
        print(f"Open it:        code {workdir}")
        print(f"Edit only:      {agent_case['parser_file']}")
        print(f"Failing test:   uv run pytest {agent_case['test_id']}")
        print(f"\nWhat the canary saw:\n  {agent_case['error_type']}: {agent_case['detail']}\n")
        started = time.monotonic()
        wait("Clock is running. Fix the parser, then press Enter to stop and score... ")
        seconds = round(time.monotonic() - started, 1)
        scored = score(workdir, case, broken)
    finally:
        remove_workdir(workdir)

    row = {
        "date": datetime.now(UTC).date().isoformat(),
        "case": case["id"],
        "who": args.who,
        "seconds": seconds,
        "passed": scored["oracle"] and scored["suite"] and scored["guard"],
        **{k: scored[k] for k in ("oracle", "suite", "guard", "notes")},
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    new = not args.out.exists()
    with args.out.open("a", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS)
        if new:
            writer.writeheader()
        writer.writerow(row)
    verdict = "PASS" if row["passed"] else "fail"
    print(f"\n{verdict} in {seconds / 60:.1f} min -> {args.out}")
    if not row["passed"]:
        print(f"  {row['notes']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
