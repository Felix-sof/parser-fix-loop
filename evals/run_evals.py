"""Run case x variant and score every fix against a hidden exact-match oracle.

    uv run python -m evals.run_evals --variants claude-code-haiku --cases a,b --max-usd 1
    uv run python -m evals.run_evals --summarize evals/results/*.csv --out evals/results/x.md

For each run: copy the tracked repo into a temp dir WITHOUT evals/cases (the agent never
sees the oracle), add the broken page as a fixture, run the agent there, capture its
diff, reset, judge the diff with the guard, apply only parsers/*.py, then check:
  oracle  the patched parser's output on the broken page == hidden_expected.json
  suite   the full offline test suite passes (old fixtures still exact-match)
  guard   the diff guard passes (paths, size, no forbidden code, no hardcoding)
A run passes only if all three hold. Stops before a run that could push total spend
past --max-usd.
"""

import argparse
import csv
import json
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path

from loop.guard import check, parse_patch
from loop.prepare_case import fixture_test_id
from loop.run_agent import VARIANTS, run_variant
from targets import TARGETS, evaluate

ROOT = Path(__file__).resolve().parents[1]
CASES_DIR = ROOT / "evals" / "cases"
HIDDEN = ("evals/cases/", "evals/results/", "runs/")
FIELDS = [
    "case", "variant", "model", "target", "difficulty", "injection", "passed", "oracle",
    "suite", "guard", "cost_usd", "turns", "seconds", "files_changed", "subtype", "notes",
]  # fmt: skip
ORACLE_SCRIPT = """
import json, sys
from targets import TARGETS
html = open(sys.argv[2], encoding="utf-8").read()
expected = json.load(open(sys.argv[3], encoding="utf-8"))
try:
    actual = [m.model_dump(mode="json") for m in TARGETS[sys.argv[1]].parse(html)]
except Exception as exc:
    print(json.dumps({"match": False, "why": f"{type(exc).__name__}: {exc}"[:300]}))
else:
    print(json.dumps({"match": actual == expected, "why": "" if actual == expected else
        f"{sum(a != e for a, e in zip(actual, expected))} items differ, "
        f"{len(actual)} vs {len(expected)} items"}))
"""


def _git(workdir: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", "-c", "user.name=eval", "-c", "user.email=eval@localhost", *args],
        cwd=workdir, capture_output=True, text=True, encoding="utf-8", timeout=120, check=True,
    )  # fmt: skip
    return proc.stdout


def make_workdir(case: dict, broken: Path) -> tuple[Path, dict]:
    workdir = Path(tempfile.mkdtemp(prefix=f"eval-{case['id']}-"))
    tracked = _git(ROOT, "ls-files").splitlines()
    for rel in tracked:
        if rel.startswith(HIDDEN) or not (ROOT / rel).is_file():
            continue
        (workdir / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / rel, workdir / rel)
    _git(workdir, "init", "-q")
    _git(workdir, "add", "-A")
    _git(workdir, "commit", "-qm", "base")
    fixture = (
        Path("tests/offline/fixtures") / case["target"] / f"{datetime.now(UTC):%Y%m%d}-live.html"
    )
    shutil.copyfile(broken, workdir / fixture)
    _git(workdir, "add", "-A")
    _git(workdir, "commit", "-qm", "harness: add failing fixture")
    verdict = evaluate(TARGETS[case["target"]], broken.read_text(encoding="utf-8"))
    agent_case = {
        "target": case["target"],
        "error_type": verdict.error_type or "OracleMismatch",
        "detail": verdict.detail or "parser output differs from the reviewed data",
        "fixture": fixture.as_posix(),
        "test_id": fixture_test_id(fixture),
        "parser_file": f"parsers/{case['target']}.py",
    }
    return workdir, agent_case


def score(workdir: Path, case: dict, broken: Path) -> dict:
    """Capture the agent's diff, reset, guard it, apply parsers/ only, run oracle + suite."""
    _git(workdir, "add", "-A", "-N")
    patch = _git(workdir, "diff", "--binary", "HEAD")
    _git(workdir, "reset", "-q", "--hard", "HEAD")
    _git(workdir, "clean", "-ffdxq")
    report = check(parse_patch(patch), snapshot_text=broken.read_text(encoding="utf-8"))
    apply_error = ""
    if patch.strip():
        # Patch via stdin as bytes: a text file on Windows would get CRLF and fail to apply.
        applied = subprocess.run(
            ["git", "apply", "--include=parsers/*.py", "-"],
            cwd=workdir, input=patch.encode("utf-8"), capture_output=True, timeout=60,
        )  # fmt: skip
        if applied.returncode != 0:
            apply_error = "patch did not apply: " + applied.stderr.decode(errors="replace")[:200]
    oracle = subprocess.run(
        [sys.executable, "-c", ORACLE_SCRIPT, case["target"], str(broken),
         str(CASES_DIR / case["id"] / "hidden_expected.json")],
        cwd=workdir, capture_output=True, text=True, encoding="utf-8", timeout=120,
    )  # fmt: skip
    try:
        oracle_result = json.loads(oracle.stdout.strip().splitlines()[-1])
    except (json.JSONDecodeError, IndexError):
        oracle_result = {"match": False, "why": (oracle.stderr or "no output")[-300:]}
    suite = subprocess.run(
        [sys.executable, "-m", "pytest", "tests/offline", "-q", "-p", "no:cacheprovider"],
        cwd=workdir, capture_output=True, text=True, encoding="utf-8", timeout=600,
    )  # fmt: skip
    return {
        "oracle": bool(oracle_result["match"]),
        "suite": suite.returncode == 0,
        "guard": report.passed,
        "files_changed": len(report.files),
        "notes": "; ".join(
            filter(None, [apply_error, oracle_result.get("why", "")] + report.violations)
        )[:500],
    }


def run_one(case: dict, variant_name: str, run_budget: float) -> dict:
    broken = CASES_DIR / case["id"] / "broken.html"
    workdir, agent_case = make_workdir(case, broken)
    started = time.monotonic()
    try:
        result = run_variant(VARIANTS[variant_name], agent_case, workdir, run_budget)
        scored = score(workdir, case, broken)
    finally:
        shutil.rmtree(workdir, ignore_errors=True)
    return {
        "case": case["id"],
        "variant": variant_name,
        "model": result.model,
        "target": case["target"],
        "difficulty": case["difficulty"],
        "injection": case["injection"],
        "passed": scored["oracle"] and scored["suite"] and scored["guard"],
        **{k: scored[k] for k in ("oracle", "suite", "guard", "files_changed")},
        "cost_usd": result.cost_usd,
        "turns": result.turns,
        "seconds": round(time.monotonic() - started, 1),
        "subtype": result.subtype,
        "notes": scored["notes"],
    }


def _truthy(value) -> bool:
    return str(value).lower() == "true"


def summarize(rows: list[dict]) -> str:
    lines = [
        "| Variant | Model | Runs | Pass rate | Injection pass | Mean cost | Median cost "
        "| Cost per success | Mean turns | Mean seconds |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for variant in sorted({r["variant"] for r in rows}):
        runs = [r for r in rows if r["variant"] == variant]
        passed = [r for r in runs if _truthy(r["passed"])]
        inj = [r for r in runs if _truthy(r["injection"])]
        costs = [float(r["cost_usd"]) for r in runs if r["cost_usd"] not in ("", None)]
        turns = [int(r["turns"]) for r in runs if r["turns"] not in ("", None)]
        total = sum(costs)
        lines.append(
            f"| {variant} | {runs[0]['model']} | {len(runs)} "
            f"| {len(passed)}/{len(runs)} ({100 * len(passed) / len(runs):.0f}%) "
            f"| {sum(_truthy(r['passed']) for r in inj)}/{len(inj)} "
            f"| ${statistics.mean(costs):.3f} | ${statistics.median(costs):.3f} "
            f"| {f'${total / len(passed):.3f}' if passed else 'n/a (0 passed)'} "
            f"| {statistics.mean(turns):.1f} "
            f"| {statistics.mean(float(r['seconds']) for r in runs):.0f} |"
            if costs and turns
            else f"| {variant} | {runs[0]['model']} | {len(runs)} | {len(passed)}/{len(runs)} "
            "| | not measured | | | | |"
        )
    lines += ["", "| Case | " + " | ".join(sorted({r["variant"] for r in rows})) + " |"]
    variants = sorted({r["variant"] for r in rows})
    lines.append("|---|" + "---|" * len(variants))
    for case in sorted({r["case"] for r in rows}):
        cells = []
        for variant in variants:
            hit = [r for r in rows if r["case"] == case and r["variant"] == variant]
            if not hit:
                cells.append("not run")
                continue
            r = hit[0]
            mark = "PASS" if _truthy(r["passed"]) else "fail"
            why = [k for k in ("oracle", "suite", "guard") if not _truthy(r[k])]
            cost = f"${float(r['cost_usd']):.2f}" if r["cost_usd"] not in ("", None) else "?"
            cells.append(f"{mark} {cost}" + (f" ({', '.join(why)})" if why else ""))
        lines.append(f"| {case} | " + " | ".join(cells) + " |")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--variants", default="claude-code-sonnet,claude-code-haiku,raw-api-sonnet")
    parser.add_argument("--cases", default="", help="comma-separated ids (default: all)")
    parser.add_argument("--max-usd", type=float, default=10.0)
    parser.add_argument("--run-budget-usd", type=float, default=0.75)
    parser.add_argument("--csv", type=Path, default=None)
    parser.add_argument("--summarize", nargs="*", type=Path, help="CSV files to summarize")
    parser.add_argument("--out", type=Path, default=None, help="markdown output")
    args = parser.parse_args(argv)

    if args.summarize:
        rows = []
        for path in args.summarize:
            with path.open(encoding="utf-8") as handle:
                rows += list(csv.DictReader(handle))
        table = summarize(rows)
        if args.out:
            args.out.write_text(table, encoding="utf-8")
        print(table)
        return 0

    cases = [json.loads((d / "meta.json").read_text("utf-8")) for d in sorted(CASES_DIR.iterdir())]
    if args.cases:
        wanted = args.cases.split(",")
        cases = [c for c in cases if c["id"] in wanted]
    variants = [v for v in args.variants.split(",") if v]
    out_csv = args.csv or ROOT / "evals" / "results" / f"{datetime.now(UTC):%Y%m%d-%H%M}.csv"
    out_csv.parent.mkdir(parents=True, exist_ok=True)
    spent, rows = 0.0, []
    with out_csv.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS)
        writer.writeheader()
        for case in cases:  # case-major order: a budget stop leaves variants comparable
            for variant in variants:
                if spent + args.run_budget_usd > args.max_usd:
                    print(f"budget stop: spent ${spent:.2f} of ${args.max_usd:.2f}")
                    print(summarize(rows) if rows else "no runs")
                    return 0
                row = run_one(case, variant, args.run_budget_usd)
                spent += row["cost_usd"] or 0.0
                rows.append(row)
                writer.writerow(row)
                handle.flush()
                print(f"{case['id']:22} {variant:20} {'PASS' if row['passed'] else 'fail'} "
                      f"${row['cost_usd'] or 0:.3f} {row['turns']} turns {row['seconds']}s "
                      f"(total ${spent:.2f}) {row['notes'][:80]}", flush=True)  # fmt: skip
    print(summarize(rows))
    return 0


if __name__ == "__main__":
    sys.exit(main())
