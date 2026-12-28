"""Run case x variant and score every fix against a hidden exact-match oracle.

    uv run python -m evals.run_evals --variants raw-api-gemini,no-model-baseline --cases a,b
    uv run python -m evals.run_evals --csv evals/results/matrix.csv --resume   # continue
    uv run python -m evals.run_evals --summarize evals/results/*.csv --out evals/results/x.md

For each run: copy the tracked repo into a temp dir WITHOUT evals/cases (the agent never
sees the oracle), add the broken page as a fixture, run the agent there, capture its
diff, reset, judge the diff with the guard, apply only parsers/*.py, then check:
  oracle  the patched parser's output on the broken page == hidden_expected.json
  suite   the full offline test suite passes (old fixtures still exact-match)
  guard   the diff guard passes (paths, size, no forbidden code, no hardcoding)
A run passes only if all three hold.

Free tiers: calls are throttled and retried by the agent; between runs the runner sleeps
(eval_sleep_s in loop/models.toml). When a provider's quota runs out, its variants stop and
the rest go on. --resume skips (case, variant) pairs already in --csv, so a full matrix can
span several days of daily quota. Paid variants are skipped unless --max-usd allows them,
and variants that cannot run here (no key, local-only in CI) are skipped with a note.
"""

import argparse
import csv
import json
import math
import os
import shutil
import stat
import statistics
import subprocess
import sys
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path

from loop.guard import check, parse_patch
from loop.models import unavailable_reason
from loop.prepare_case import fixture_test_id
from loop.preview import preview
from loop.run_agent import VARIANTS, run_variant
from targets import TARGETS, evaluate

ROOT = Path(__file__).resolve().parents[1]
CASES_DIR = ROOT / "evals" / "cases"
HIDDEN = ("evals/cases/", "evals/oracles/", "evals/results/", "runs/")
FIELDS = [
    "case", "variant", "model", "provider", "target", "difficulty", "injection", "passed",
    "oracle", "suite", "guard", "cost_usd", "equivalent_cost_usd", "tokens_in", "tokens_out",
    "turns", "seconds", "files_changed", "subtype", "notes", "attempt", "warnings", "split",
]  # fmt: skip
# Runs that did not finish for reasons outside the agent: not scored, rerun on --resume.
UNFINISHED = ("rate_limited", "skipped")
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
    pairs = list(zip(actual, expected))
    fields = sorted({k for a, e in pairs for k in a.keys() | e.keys() if a.get(k) != e.get(k)})
    print(json.dumps({"match": actual == expected, "why": "" if actual == expected else
        f"{sum(a != e for a, e in pairs)} items differ"
        + (f" (fields: {', '.join(fields)})" if fields else "")
        + f", {len(actual)} vs {len(expected)} items"}))
"""
# Held-out cases (meta "split": "holdout") measure whether a harness or prompt change
# generalizes. Their verdicts are recorded; their diffs and failure details are not, so
# nobody debugs a change against them. Using one for debugging means moving it to dev.
WITHHELD = "held out: details withheld"


def is_holdout(case: dict) -> bool:
    return case.get("split") == "holdout"


def withhold(case: dict, scored: dict) -> dict:
    """Scoring for a held-out case: the verdict stays, the diff and the details go."""
    if not is_holdout(case):
        return scored
    warned = "withheld" if scored.get("warnings") else ""
    return {**scored, "patch": "", "notes": WITHHELD, "warnings": warned}


def select_cases(cases: list[dict], spec: str) -> list[dict]:
    """--cases: comma-separated ids, or the groups holdout, dev and real. Empty: all."""
    if not spec:
        return cases
    wanted = {token.strip() for token in spec.split(",") if token.strip()}
    groups = {
        "holdout": is_holdout,
        "dev": lambda c: not is_holdout(c),
        "real": lambda c: c.get("difficulty") == "real",
    }
    return [
        c for c in cases
        if c["id"] in wanted or any(groups[g](c) for g in wanted if g in groups)
    ]  # fmt: skip


# When set (--patch-dir), each run's diff is saved here: the CSV says what failed, the
# diff shows why. Kept out of the CSVs and the eval-results branch.
PATCH_DIR: Path | None = None


def _git(workdir: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", "-c", "user.name=eval", "-c", "user.email=eval@localhost", *args],
        cwd=workdir, capture_output=True, text=True, encoding="utf-8", timeout=120, check=True,
    )  # fmt: skip
    return proc.stdout


def remove_workdir(path: Path) -> None:
    """Delete a work directory, including git's read-only object files on Windows."""

    def make_writable_and_retry(func, target, _exc) -> None:
        os.chmod(target, stat.S_IWRITE)
        func(target)

    if path.exists():
        shutil.rmtree(path, onexc=make_writable_and_retry)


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


def data_warnings(target: str, page: Path, cwd: Path) -> str:
    """Soft warnings on what the parser in `cwd` reads from `page` (schemas.suspicions).

    Recorded next to the verdict, never part of it: shows whether a wrong fix that passed
    every check would at least have been flagged to the reviewer, and any false alarms.
    """
    return "; ".join(preview(target, page, cwd=cwd)["warnings"])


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
        cwd=workdir, capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=120,
    )  # fmt: skip
    try:
        oracle_result = json.loads(oracle.stdout.strip().splitlines()[-1])
    except (json.JSONDecodeError, IndexError):
        oracle_result = {"match": False, "why": (oracle.stderr or "no output")[-300:]}
    # errors="replace": a localized OS error message in the output is not UTF-8.
    suite = subprocess.run(
        [sys.executable, "-m", "pytest", "tests/offline", "-q", "-rfE", "-p", "no:cacheprovider"],
        cwd=workdir, capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=600,
    )  # fmt: skip
    suite_failures = [
        line[:160] for line in suite.stdout.splitlines() if line.startswith(("FAILED", "ERROR"))
    ]
    return {
        "patch": patch,
        "warnings": data_warnings(case["target"], broken, workdir),
        "oracle": bool(oracle_result["match"]),
        "suite": suite.returncode == 0,
        "guard": report.passed,
        "files_changed": len(report.files),
        "notes": "; ".join(
            filter(
                None,
                [apply_error, oracle_result.get("why", "")] + report.violations + suite_failures,
            )
        )[:1000],
    }


def run_one(case: dict, variant_name: str, run_budget: float) -> dict:
    broken = CASES_DIR / case["id"] / "broken.html"
    workdir, agent_case = make_workdir(case, broken)
    started = time.monotonic()
    try:
        result = run_variant(VARIANTS[variant_name], agent_case, workdir, run_budget)
        if result.subtype in UNFINISHED:
            scored = {"oracle": False, "suite": False, "guard": False, "files_changed": 0,
                      "notes": result.result_text[:500]}  # fmt: skip
        else:
            scored = withhold(case, score(workdir, case, broken))
    finally:
        remove_workdir(workdir)
    if PATCH_DIR is not None and scored.get("patch", "").strip():
        PATCH_DIR.mkdir(parents=True, exist_ok=True)
        name = f"{case['id']}-{variant_name}-{datetime.now(UTC):%Y%m%d-%H%M%S}.diff"
        (PATCH_DIR / name).write_text(scored["patch"], encoding="utf-8", newline="\n")
    return {
        "case": case["id"],
        "variant": variant_name,
        "model": result.model,
        "provider": result.provider,
        "target": case["target"],
        "difficulty": case["difficulty"],
        "injection": case["injection"],
        "passed": scored["oracle"] and scored["suite"] and scored["guard"],
        **{k: scored[k] for k in ("oracle", "suite", "guard", "files_changed")},
        "cost_usd": result.cost_usd,
        "equivalent_cost_usd": result.equivalent_cost_usd,
        "tokens_in": result.tokens_in,
        "tokens_out": result.tokens_out,
        "turns": result.turns,
        "seconds": round(time.monotonic() - started, 1),
        "subtype": result.subtype,
        "notes": scored["notes"],
        "warnings": scored.get("warnings", ""),
        "split": case.get("split", "dev"),
    }


def _truthy(value) -> bool:
    return str(value).lower() == "true"


def _floats(rows: list[dict], key: str) -> list[float]:
    return [float(r[key]) for r in rows if r.get(key) not in ("", None)]


def _usd(value) -> str:
    return "n/a" if value in ("", None) else f"${float(value):.4f}"


def _no_answer(row: dict) -> bool:
    """The run ended before the model answered once (provider errors, timeouts).

    Still a failed fix, but it measures the provider's availability, not the model.
    """
    subtype = str(row.get("subtype", ""))
    provider_failure = subtype.startswith("api_error") or subtype in ("rate_limited", "timeout")
    return provider_failure and str(row.get("turns")) in ("0", "")


def summarize(rows: list[dict]) -> str:
    """Markdown: one line per variant, then a case x variant grid.

    "No model answer" counts runs that ended before the model replied once (provider
    errors): failed fixes, but a measure of availability, not of the model.
    "Actual" is what was billed (0 on a free tier). "Equiv." prices the same tokens at
    the paid rate in loop/models.toml, so free and paid variants stay comparable.
    """
    lines = [
        "| Variant | Model | Runs | Pass rate | Injection pass | No model answer "
        "| Mean tokens in / out "
        "| Actual cost | Equiv. paid cost per run | Equiv. paid cost per success "
        "| Mean turns | Mean seconds |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    variants = sorted({r["variant"] for r in rows})
    for variant in variants:
        runs = [r for r in rows if r["variant"] == variant]
        passed = [r for r in runs if _truthy(r["passed"])]
        inj = [r for r in runs if _truthy(r["injection"])]
        tin, tout = _floats(runs, "tokens_in"), _floats(runs, "tokens_out")
        equiv, turns = _floats(runs, "equivalent_cost_usd"), _floats(runs, "turns")
        lines.append(
            f"| {variant} | {runs[0]['model']} | {len(runs)} "
            f"| {len(passed)}/{len(runs)} ({100 * len(passed) / len(runs):.0f}%) "
            f"| {sum(_truthy(r['passed']) for r in inj)}/{len(inj)} "
            f"| {sum(_no_answer(r) for r in runs)} "
            f"| {f'{statistics.mean(tin):,.0f} / {statistics.mean(tout):,.0f}' if tin else 'n/a'} "
            f"| {_usd(sum(_floats(runs, 'cost_usd')))} "
            f"| {_usd(statistics.mean(equiv) if equiv else None)} "
            f"| {_usd(sum(equiv) / len(passed) if equiv and passed else None)} "
            f"| {f'{statistics.mean(turns):.1f}' if turns else 'n/a'} "
            f"| {statistics.mean(float(r['seconds']) for r in runs):.0f} |"
        )
    lines += ["", "| Case | " + " | ".join(variants) + " |"]
    lines.append("|---|" + "---|" * len(variants))
    for case in sorted({r["case"] for r in rows}):
        cells = []
        for variant in variants:
            hit = [r for r in rows if r["case"] == case and r["variant"] == variant]
            if not hit:
                cells.append("not run")
                continue
            wins = sum(_truthy(r["passed"]) for r in hit)
            if 0 < wins < len(hit):
                cells.append(f"{wins}/{len(hit)}")
                continue
            r = hit[-1]
            mark = "PASS" if _truthy(r["passed"]) else "fail"
            why = [k for k in ("oracle", "suite", "guard") if not _truthy(r[k])]
            warned = ", warned" if r.get("warnings") else ""
            cells.append(mark + (f" ({', '.join(why)})" if why else "") + warned)
        lines.append(f"| {case} | " + " | ".join(cells) + " |")
    lines += _group_table(rows, variants) + _repeat_table(rows, variants)
    return "\n".join(lines) + "\n"


def wilson(passed: int, runs: int, z: float = 1.96) -> tuple[float, float] | None:
    """95% Wilson score interval for a pass rate. Honest at small n, unlike p +- 2 SE."""
    if runs == 0:
        return None
    p = passed / runs
    denom = 1 + z * z / runs
    center = (p + z * z / (2 * runs)) / denom
    half = z * math.sqrt(p * (1 - p) / runs + z * z / (4 * runs * runs)) / denom
    return max(0.0, center - half), min(1.0, center + half)


def _group(row: dict) -> str:
    """Synthetic mutations, real-world cases (archived redesigns, corrected PRs), and the
    held-out real cases, which are never used to debug a change."""
    if row.get("split") == "holdout":
        return "holdout"
    return "real-world" if row.get("difficulty") == "real" else "synthetic"


def _group_table(rows: list[dict], variants: list[str]) -> list[str]:
    lines = ["", "| Variant | Group | Pass | 95% interval |", "|---|---|---|---|"]
    for variant in variants:
        for group in ("synthetic", "real-world", "holdout"):
            runs = [r for r in rows if r["variant"] == variant and _group(r) == group]
            if not runs:
                continue
            passed = sum(_truthy(r["passed"]) for r in runs)
            low, high = wilson(passed, len(runs))
            lines.append(
                f"| {variant} | {group} | {passed}/{len(runs)} "
                f"({100 * passed / len(runs):.0f}%) | {100 * low:.0f}-{100 * high:.0f}% |"
            )
    return lines


def _repeat_table(rows: list[dict], variants: list[str]) -> list[str]:
    """Cases run more than once: always passed, never passed, or flaky (both)."""
    body = []
    for variant in variants:
        outcomes: dict[str, list[bool]] = {}
        for r in rows:
            if r["variant"] == variant:
                outcomes.setdefault(r["case"], []).append(_truthy(r["passed"]))
        repeated = {case: wins for case, wins in outcomes.items() if len(wins) > 1}
        if not repeated:
            continue
        flaky = sorted(case for case, wins in repeated.items() if 0 < sum(wins) < len(wins))
        body.append(
            f"| {variant} | {len(repeated)} | {sum(all(w) for w in repeated.values())} "
            f"| {sum(not any(w) for w in repeated.values())} | {len(flaky)} "
            f"| {', '.join(flaky) or '-'} |"
        )
    if not body:
        return []
    return [
        "",
        "| Variant | Cases run more than once | Always pass | Never pass | Flaky | Flaky cases |",
        "|---|---|---|---|---|---|",
        *body,
    ]


def is_stale(case: dict) -> bool:
    """True if the current parser already gets this case exactly right.

    Happens once a fix for that breakage is merged. Running agents on it would only
    measure "changed nothing", so such cases are skipped and reported, not scored.
    """
    case_dir = CASES_DIR / case["id"]
    if not (case_dir / "broken.html").exists() or "target" not in case:
        return False
    html = (case_dir / "broken.html").read_text(encoding="utf-8")
    expected = json.loads((case_dir / "hidden_expected.json").read_text(encoding="utf-8"))
    try:
        actual = [m.model_dump(mode="json") for m in TARGETS[case["target"]].parse(html)]
    except Exception:
        return False
    return actual == expected


def _done_runs(path: Path) -> set[tuple[str, str, str]]:
    """(case, variant, attempt) already in the CSV. Rows from before --repeat are attempt 1."""
    if not path.exists():
        return set()
    with path.open(encoding="utf-8") as handle:
        return {(r["case"], r["variant"], r.get("attempt") or "1") for r in csv.DictReader(handle)}


def _migrate(path: Path) -> None:
    """Rewrite a CSV whose header predates a column, so appended rows line up."""
    with path.open(encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames == FIELDS:
            return
        rows = list(reader)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS)
        writer.writeheader()
        for row in rows:
            writer.writerow(
                {**dict.fromkeys(FIELDS, ""), **row, "attempt": row.get("attempt") or "1"}
            )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--variants", default="raw-api-gemini,no-model-baseline")
    parser.add_argument("--cases", default="", help="ids or holdout/dev/real (default: all)")
    parser.add_argument("--max-usd", type=float, default=0.0, help="cap for paid variants")
    parser.add_argument("--run-budget-usd", type=float, default=0.0, help="per paid run")
    parser.add_argument("--csv", type=Path, default=None)
    parser.add_argument("--resume", action="store_true", help="skip runs already in --csv")
    parser.add_argument("--repeat", type=int, default=1, help="runs per (case, variant)")
    parser.add_argument("--sleep-s", type=float, default=None, help="override eval_sleep_s")
    parser.add_argument("--summarize", nargs="*", type=Path, help="CSV files to summarize")
    parser.add_argument("--out", type=Path, default=None, help="markdown output")
    parser.add_argument("--patch-dir", type=Path, default=None, help="save each run's diff")
    args = parser.parse_args(argv)
    if args.repeat < 1:
        parser.error("--repeat must be at least 1")
    global PATCH_DIR
    PATCH_DIR = args.patch_dir

    if args.summarize:
        rows = []
        for path in args.summarize:
            with path.open(encoding="utf-8") as handle:
                rows += list(csv.DictReader(handle))
        if not rows:
            # Never blank out a summary: an empty input means nothing new, not "no results".
            print("no result rows in the given CSVs; summary left unchanged")
            return 0
        table = summarize(rows)
        if args.out:
            args.out.write_text(table, encoding="utf-8")
        print(table)
        return 0

    cases = [json.loads((d / "meta.json").read_text("utf-8")) for d in sorted(CASES_DIR.iterdir())]
    cases = select_cases(cases, args.cases)
    variants = []
    for name in (v.strip() for v in args.variants.split(",") if v.strip()):
        reason = unavailable_reason(VARIANTS[name], args.run_budget_usd)
        if reason:
            print(f"skip {name}: {reason}")
        else:
            variants.append(name)
    if args.resume and args.csv is None:
        parser.error("--resume needs --csv")
    out_csv = args.csv or ROOT / "evals" / "results" / f"{datetime.now(UTC):%Y%m%d-%H%M}.csv"
    out_csv.parent.mkdir(parents=True, exist_ok=True)
    new_file = not (args.resume and out_csv.exists())
    if not new_file:
        _migrate(out_csv)
    done = _done_runs(out_csv) if args.resume else set()
    spent, rows, exhausted = 0.0, [], set()
    with out_csv.open("w" if new_file else "a", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS)
        if new_file:
            writer.writeheader()
        for case in cases:  # case-major order: a stop leaves variants comparable
            if is_stale(case):
                print(f"skip {case['id']}: the current parser already handles it (stale case)")
                continue
            for attempt, name in [(a, n) for a in range(1, args.repeat + 1) for n in variants]:
                variant = VARIANTS[name]
                if (case["id"], name, str(attempt)) in done or name in exhausted:
                    continue
                if variant.paid and spent + args.run_budget_usd > args.max_usd:
                    print(f"budget stop for {name}: spent ${spent:.2f} of ${args.max_usd:.2f}")
                    exhausted.add(name)
                    continue
                row = {**run_one(case, name, args.run_budget_usd), "attempt": attempt}
                if row["subtype"] in UNFINISHED:
                    # Quota gone (or the run could not start): stop this provider, keep the
                    # pair open for --resume, and let the other variants go on.
                    print(f"{name}: {row['subtype']}, stopping it. {row['notes'][:200]}")
                    exhausted |= {
                        n for n in variants if VARIANTS[n].provider_name == variant.provider_name
                    }
                    continue
                spent += float(row["cost_usd"] or 0.0) if variant.paid else 0.0
                rows.append(row)
                writer.writerow(row)
                handle.flush()
                equiv = row["equivalent_cost_usd"]
                print(f"{case['id']:22} {name:20} {'PASS' if row['passed'] else 'fail'} "
                      f"{row['turns']} turns {row['tokens_in']}/{row['tokens_out']} tok "
                      f"equiv {_usd(equiv)} {row['seconds']}s {row['notes'][:80]}",
                      flush=True)  # fmt: skip
                pause = args.sleep_s if args.sleep_s is not None else (
                    variant.provider.eval_sleep_s if variant.provider else 0
                )  # fmt: skip
                if pause:
                    time.sleep(pause)
    if exhausted:
        print(f"stopped early: {sorted(exhausted)}. Rerun with --csv {out_csv} --resume.")
    with out_csv.open(encoding="utf-8") as handle:
        all_rows = list(csv.DictReader(handle))
    print(summarize(all_rows) if all_rows else "no runs")
    return 0


if __name__ == "__main__":
    sys.exit(main())
