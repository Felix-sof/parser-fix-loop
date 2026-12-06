"""Run every live canary once and record what happened.

    python -m loop.detect --out-dir OUT [--force-break hn]

Writes OUT/detect.json (all results) and, if something broke, OUT/failure.json plus the
page snapshot under OUT/snapshots/. Sets GitHub outputs `status` and `broken_target`.

--force-break is for demos: the harness fetches the real page as usual, then applies a
known breaking mutation to it before parsing. If the site blocks us, the newest committed
fixture is used instead. The PR this produces is labelled as a forced demo.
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
    mutation, broken = demo_break(target.name, html)
    verdict = evaluate(target, broken)
    if verdict.ok:
        raise SystemExit(f"forced mutation {mutation} did not break {target.name}")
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


def _set_output(name: str, value: str) -> None:
    output = os.environ.get("GITHUB_OUTPUT")
    if output:
        with open(output, "a", encoding="utf-8") as handle:
            handle.write(f"{name}={value}\n")
    print(f"{name}={value}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run live canaries")
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--force-break", choices=sorted(TARGETS), default=None)
    args = parser.parse_args(argv)
    args.out_dir.mkdir(parents=True, exist_ok=True)
    snapshot_dir = args.out_dir / "snapshots"

    results = []
    for name, target in TARGETS.items():
        if name == args.force_break:
            results.append(_forced(target, snapshot_dir))
        else:
            results.append(check_live(target, snapshot_dir))
        print(f"{name}: {results[-1].status} {results[-1].error_type or ''}".rstrip())

    broken = write_failure(results, args.out_dir / "failure.json")
    status = min((r.status for r in results), key=_SEVERITY.index)
    summary = {
        "ts": min(r.ts for r in results),
        "status": status,
        "broken_target": broken[0].target if broken else None,
        "forced_target": args.force_break,
        "results": [asdict(r) for r in results],
    }
    (args.out_dir / "detect.json").write_text(json.dumps(summary, indent=2) + "\n", "utf-8")
    _set_output("status", status)
    _set_output("broken_target", summary["broken_target"] or "")
    return 0


if __name__ == "__main__":
    sys.exit(main())
