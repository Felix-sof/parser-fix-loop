"""Run every live canary once and record what happened.

    python -m loop.detect --out-dir OUT [--force-break hn,pypi]

Writes OUT/detect.json (all results) and, if something broke, OUT/failure.json plus the
page snapshot under OUT/snapshots/. Sets GitHub outputs `status`, `broken_target` (the
first) and `fix_targets` (JSON list). Every broken target gets its own fix job, up to
MAX_FIXES_PER_RUN (env, default 3) per run; the rest are recorded as `deferred` and are
picked up by the next run, which sees them still broken.

--force-break is for demos (one target or several, comma-separated): the harness fetches
the real page as usual, then applies a known breaking mutation to it before parsing. If
the site blocks us, the newest committed fixture is used instead. The PRs this produces
are labelled as forced demos.
"""

import argparse
import json
import os
import sys
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path

from evals.mutate import demo_break
from fetch import FetchError, fetch
from loop.canary import CanaryResult, check_live, write_failure
from targets import TARGETS, Target, evaluate

FIXTURE_DIR = Path("tests/offline/fixtures")
DEFAULT_MAX_FIXES = 3
# Worst first: the run's overall status is the most severe one seen.
_SEVERITY = ["broken", "fetch_error", "blocked", "healthy"]


def _forced(target: Target, snapshot_dir: Path) -> CanaryResult:
    now = datetime.now(UTC)
    source = target.url
    try:
        html = fetch(target.name, target.url)
    except FetchError:
        newest = sorted((FIXTURE_DIR / target.name).glob("*.expected.json"))[-1]
        source = newest.with_name(newest.name.replace(".expected.json", ".html")).as_posix()
        html = Path(source).read_text(encoding="utf-8")
    mutation, broken = demo_break(target.name, html, lambda h: not evaluate(target, h).ok)
    verdict = evaluate(target, broken)
    path = snapshot_dir / target.name / f"{now:%Y%m%dT%H%M%SZ}-forced.html"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(broken, encoding="utf-8", newline="")
    return CanaryResult(
        target.name,
        "broken",
        now.isoformat(timespec="seconds"),
        verdict.error_type,
        f"[forced demo: {mutation} applied to {source}]\n{verdict.detail}",
        snapshot=path.as_posix(),
        item_count=verdict.item_count,
    )


def parse_targets(value: str) -> list[str]:
    names = [name.strip() for name in value.split(",") if name.strip()]
    unknown = [name for name in names if name not in TARGETS]
    if unknown:
        raise ValueError(f"unknown target(s): {', '.join(unknown)}")
    return names


def plan_fixes(broken: list[str], cap: int) -> tuple[list[str], list[str]]:
    """Which broken targets get a fix job this run, and which wait for the next run.

    Detection order (targets.py) is the priority. A cap keeps one run's model calls,
    free-tier quota and PRs to review bounded when many scrapers break at once.
    """
    cap = max(cap, 0)
    return broken[:cap], broken[cap:]


def _set_output(name: str, value: str) -> None:
    output = os.environ.get("GITHUB_OUTPUT")
    if output:
        with open(output, "a", encoding="utf-8") as handle:
            handle.write(f"{name}={value}\n")
    print(f"{name}={value}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run live canaries")
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--force-break", default="", help="comma-separated targets")
    args = parser.parse_args(argv)
    forced = parse_targets(args.force_break)
    cap = int(os.environ.get("MAX_FIXES_PER_RUN") or DEFAULT_MAX_FIXES)
    args.out_dir.mkdir(parents=True, exist_ok=True)
    snapshot_dir = args.out_dir / "snapshots"

    results = []
    for name, target in TARGETS.items():
        if name in forced:
            results.append(_forced(target, snapshot_dir))
        else:
            results.append(check_live(target, snapshot_dir))
        print(f"{name}: {results[-1].status} {results[-1].error_type or ''}".rstrip())

    broken = write_failure(results, args.out_dir / "failure.json")
    status = min((r.status for r in results), key=_SEVERITY.index)
    fix_targets, deferred = plan_fixes([r.target for r in broken], cap)
    if deferred:
        print(f"deferred to the next run (cap {cap}): {', '.join(deferred)}")
    summary = {
        "ts": min(r.ts for r in results),
        "status": status,
        "broken_target": fix_targets[0] if fix_targets else None,
        "fix_targets": fix_targets,
        "deferred": deferred,
        "forced_target": ",".join(forced) or None,
        "results": [asdict(r) for r in results],
    }
    (args.out_dir / "detect.json").write_text(json.dumps(summary, indent=2) + "\n", "utf-8")
    _set_output("status", status)
    _set_output("broken_target", summary["broken_target"] or "")
    _set_output("fix_targets", json.dumps(fix_targets))
    return 0


if __name__ == "__main__":
    sys.exit(main())
