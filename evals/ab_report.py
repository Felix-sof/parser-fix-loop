"""Report of a two-variant A/B on the real cases, once every run is in.

    uv run python -m evals.ab_report --csv A.csv B.csv --baseline cascade-gemini \
        --candidate cascade-gemini-tools2 --repeat 2 --out report.md

Writes --out only when both variants have every (real case, attempt) run; otherwise it
writes nothing, and the evals workflow keeps resuming. When the file appears, the workflow
opens one issue with it. The rule it applies was written down before the runs (LOOP_CARD
2): switch the default only if the candidate is ahead on the held-out cases and not
behind on the rest. Nothing changes automatically; a human reads the report and decides.
"""

import argparse
import csv
import json
import sys
from pathlib import Path

from evals.run_evals import CASES_DIR, is_holdout, is_stale, wilson


def _cell(passed: int, runs: int) -> str:
    low, high = wilson(passed, runs) or (0.0, 0.0)
    return f"{passed}/{runs} ({100 * passed / runs:.0f}%), {100 * low:.0f}-{100 * high:.0f}%"


def report(
    rows: list[dict], cases: list[dict], baseline: str, candidate: str, repeat: int
) -> str | None:
    """Markdown report, or None while any (case, attempt) run of either variant is missing."""
    real = [c for c in cases if c.get("difficulty") == "real"]
    ids = {c["id"] for c in real}
    want = {(c["id"], str(n)) for c in real for n in range(1, repeat + 1)}
    passed: dict[str, dict[tuple[str, str], bool]] = {baseline: {}, candidate: {}}
    for row in rows:
        if row["variant"] in passed and row["case"] in ids:
            key = (row["case"], str(row.get("attempt") or "1"))
            passed[row["variant"]][key] = str(row["passed"]).lower() == "true"
    if any(not want <= set(runs) for runs in passed.values()):
        return None

    groups = {
        "dev": [c["id"] for c in real if not is_holdout(c)],
        "holdout": [c["id"] for c in real if is_holdout(c)],
    }
    score = {
        (variant, group): sum(passed[variant][(case, str(n))]
                              for case in members for n in range(1, repeat + 1))
        for variant in passed for group, members in groups.items()
    }  # fmt: skip
    runs = {group: len(members) * repeat for group, members in groups.items()}
    lines = [
        f"## A/B finished: `{candidate}` vs `{baseline}`",
        "",
        f"Every real case, {repeat} runs per variant, run case by case. Pass = hidden oracle, "
        "full offline suite and diff guard all pass. 95% Wilson intervals.",
        "",
        f"| Variant | Dev real cases ({runs['dev']} runs) | Held out ({runs['holdout']} runs) |",
        "|---|---|---|",
    ]
    for variant in (baseline, candidate):
        lines.append(
            f"| {variant} | {_cell(score[variant, 'dev'], runs['dev'])} "
            f"| {_cell(score[variant, 'holdout'], runs['holdout'])} |"
        )
    lines += ["", f"| Case | {baseline} | {candidate} |", "|---|---|---|"]
    for case in sorted(ids):
        label = f"{case} (held out)" if case in groups["holdout"] else case
        cells = [
            f"{sum(passed[v][(case, str(n))] for n in range(1, repeat + 1))}/{repeat}"
            for v in (baseline, candidate)
        ]
        lines.append(f"| {label} | {cells[0]} | {cells[1]} |")

    ahead = score[candidate, "holdout"] > score[baseline, "holdout"]
    not_behind = score[candidate, "dev"] >= score[baseline, "dev"]
    rule = (
        f"Rule met: {candidate} is ahead on the held-out cases and not behind on the rest."
        if ahead and not_behind
        else f"Rule not met: {candidate} is "
        + ("not ahead on the held-out cases" if not ahead else "behind on the dev cases")
        + "."
    )
    overlap = []
    for group in ("dev", "holdout"):
        a = wilson(score[baseline, group], runs[group])
        b = wilson(score[candidate, group], runs[group])
        if a and b and a[0] <= b[1] and b[0] <= a[1]:
            overlap.append(group)
    lines += [
        "",
        "Decision rule, written before the runs (LOOP_CARD 2): switch the default only if "
        "the candidate is ahead on the held-out cases and not behind on the rest.",
        "",
        f"**{rule}**",
    ]
    if overlap:
        lines.append(
            f"The intervals overlap ({', '.join(overlap)}): at this sample size the "
            "difference is within run-to-run noise, so read it as a direction, not a proof."
        )
    lines += [
        "",
        "Nothing changes automatically. Switching the default is a human decision: the "
        "variant in `.github/workflows/canary.yml`, then a note in LOOP_CARD.",
    ]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--csv", type=Path, nargs="+", required=True)
    parser.add_argument("--baseline", required=True)
    parser.add_argument("--candidate", required=True)
    parser.add_argument("--repeat", type=int, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    rows = []
    for path in args.csv:
        if path.exists():
            with path.open(encoding="utf-8") as handle:
                rows += list(csv.DictReader(handle))
    cases = [json.loads((d / "meta.json").read_text("utf-8")) for d in sorted(CASES_DIR.iterdir())]
    cases = [c for c in cases if not (c.get("difficulty") == "real" and is_stale(c))]
    text = report(rows, cases, args.baseline, args.candidate, args.repeat)
    if text is None:
        print("A/B not finished yet: no report")
        return 0
    args.out.write_text(text, encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
