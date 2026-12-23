"""runs/ledger.jsonl: one JSON object per loop run. Append-only; also the budget source.

The ledger lives on the `ledger` branch (main is protected and only changes via PRs).
The workflow fetches it before the budget check and pushes the new row after the run.

    python -m loop.ledger budget --ledger L --monthly-usd 0 --variant raw-api-gemini
    python -m loop.ledger record --out-dir D --ledger L          # builds + appends a row
    python -m loop.ledger record-run --artifacts A --ledger L    # one row per fixed target
    python -m loop.ledger check --ledger L                       # fail on a silent run

Budget rule: a cap of 0 is valid. Free variants (free tier, local model, no-model
baseline) always pass the gate, because they spend nothing. Paid variants pass only
while this month's actual spend is below the cap, so with a cap of 0 they never run.
Every row records actual cost and the "equivalent paid cost" (same tokens at the paid
price in loop/models.toml, with that table's source URL and date).
"""

import argparse
import json
import os
import shutil
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path

from loop import models
from loop.focus import focus

LEDGER_PATH = Path("runs/ledger.jsonl")


def read(path: Path = LEDGER_PATH) -> list[dict]:
    if not path.exists():
        return []
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            rows.append(json.loads(line))
    return rows


def append(row: dict, path: Path = LEDGER_PATH) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(row, sort_keys=True) + "\n")


def month_cost(rows: list[dict], month: str, field: str = "cost_usd") -> float:
    """Total of `field` (actual cost by default) over rows whose ts starts with "YYYY-MM"."""
    return round(sum(r.get(field) or 0.0 for r in rows if r.get("ts", "").startswith(month)), 4)


def over_budget(spent: float, monthly_usd: float, variant: str | None) -> bool:
    """Free variants never hit the gate; paid ones stop once spend reaches the cap."""
    found = models.variants().get(variant or "")
    if found is not None and not found.paid:
        return False
    return spent >= monthly_usd


def _load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def _pricing(model: str | None) -> dict | None:
    """The price behind equivalent_cost_usd, so every row says where its figure came from."""
    return models.price(model) if model else None


def build_row(out_dir: Path, run_budget_usd: float | None) -> dict:
    """Assemble one ledger row from the artifacts the workflow jobs left in out_dir."""
    detect = _load_json(out_dir / "detect.json")
    agent = _load_json(out_dir / "run_result.json")
    selfcheck = _load_json(out_dir / "selfcheck.json")
    guard = _load_json(out_dir / "guard.json")
    handoff = _load_json(out_dir / "handoff.json")

    cost = agent.get("cost_usd")
    row = {
        "ts": datetime.now(UTC).isoformat(timespec="seconds"),
        "run_id": os.environ.get("GITHUB_RUN_ID"),
        # LOOP_TRIGGER marks a dispatch from the outside scheduler as "schedule-external".
        "trigger": os.environ.get("LOOP_TRIGGER") or os.environ.get("GITHUB_EVENT_NAME", "local"),
        "forced_target": detect.get("forced_target"),
        # Forced demo runs are tagged so reports never count them as real detections.
        "demo": bool(detect.get("forced_target")),
        "statuses": {r["target"]: r["status"] for r in detect.get("results", [])},
        "status": detect.get("status", "unknown"),
        "target": detect.get("broken_target"),
        "detected_at": detect.get("ts"),
        # The workflow's variant if the agent job never delivered its result (e.g. cancelled).
        "variant": agent.get("variant")
        or (os.environ.get("VARIANT") if detect.get("status") == "broken" else None),
        "model": agent.get("model"),
        "provider": agent.get("provider"),
        "tokens_in": agent.get("tokens_in"),
        "tokens_out": agent.get("tokens_out"),
        "cost_usd": cost,  # actual spend; 0.0 on a free tier
        "equivalent_cost_usd": agent.get("equivalent_cost_usd"),
        "pricing": _pricing(agent.get("model")),
        "turns": agent.get("turns"),
        "duration_ms": agent.get("duration_ms"),
        "agent_subtype": agent.get("subtype"),
        "over_run_budget": (
            cost is not None and run_budget_usd is not None and cost > run_budget_usd
        ),
        "selfcheck_passed": selfcheck.get("passed"),
        "data_warnings": (
            len(selfcheck["preview"].get("warnings") or []) if selfcheck.get("preview") else None
        ),
        "guard_passed": guard.get("passed"),
        "outcome": handoff.get("outcome") or detect.get("status", "unknown"),
        "pr_url": handoff.get("pr_url"),
        "issue_url": handoff.get("issue_url"),
        "handoff_at": handoff.get("ts"),
    }
    if row["detected_at"] and row["handoff_at"]:
        start = datetime.fromisoformat(row["detected_at"])
        end = datetime.fromisoformat(row["handoff_at"])
        row["detect_to_handoff_s"] = int((end - start).total_seconds())
    return row


def record_run(artifacts: Path, run_budget_usd: float | None) -> list[dict]:
    """Ledger rows for one canary run, from its artifacts.

    Expected layout (canary.yml makes it so whatever the number of artifacts):
    artifacts/detect/, plus artifacts/fix-<target>/ and artifacts/handoff-<target>/ for
    each target that got a fix job. One row per fixed target, or one row for the run if
    nothing was fixed. If detect.json is missing, the row says "unknown" and `check`
    fails the job: a run that recorded nothing must never look green.
    """
    detect_dir = artifacts / "detect"
    detect = _load_json(detect_dir / "detect.json")
    targets = detect.get("fix_targets") or []
    if not targets:
        return [build_row(detect_dir, run_budget_usd)]
    rows = []
    for target in targets:
        with tempfile.TemporaryDirectory(prefix=f"row-{target}-") as tmp:
            merged = Path(tmp)
            for part in ("detect", f"fix-{target}", f"handoff-{target}"):
                if (artifacts / part).is_dir():
                    shutil.copytree(artifacts / part, merged, dirs_exist_ok=True)
            focus(merged, target)
            rows.append(build_row(merged, run_budget_usd))
    return rows


SCHEDULED = ("schedule", "schedule-external")


def silent_failures(rows: list[dict]) -> list[str]:
    """Scheduled runs that ended without a known status: the loop ran but recorded nothing."""
    return [
        f"run {row.get('run_id')} ({row.get('ts', '?')}): status "
        f"{row.get('status')!r}, {len(row.get('statuses') or {})} target statuses"
        for row in rows
        if row.get("trigger") in SCHEDULED
        and (row.get("status") in (None, "unknown") or not row.get("statuses"))
    ]


def _set_output(name: str, value: str) -> None:
    output = os.environ.get("GITHUB_OUTPUT")
    if output:
        with open(output, "a", encoding="utf-8") as handle:
            handle.write(f"{name}={value}\n")
    print(f"{name}={value}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Loop ledger tools")
    sub = parser.add_subparsers(dest="cmd", required=True)
    budget = sub.add_parser("budget", help="compare this month's spend to the cap")
    budget.add_argument("--ledger", type=Path, default=LEDGER_PATH)
    budget.add_argument("--monthly-usd", type=float, required=True)
    budget.add_argument("--variant", default=None, help="free variants always pass")
    record = sub.add_parser("record", help="build a row from run artifacts and append it")
    record.add_argument("--out-dir", type=Path, required=True)
    record.add_argument("--ledger", type=Path, default=LEDGER_PATH)
    record.add_argument("--run-budget-usd", type=float, default=None)
    run = sub.add_parser("record-run", help="rows for a whole canary run, from its artifacts")
    run.add_argument("--artifacts", type=Path, required=True)
    run.add_argument("--ledger", type=Path, default=LEDGER_PATH)
    run.add_argument("--run-budget-usd", type=float, default=None)
    check = sub.add_parser("check", help="exit 1 if a scheduled run recorded no status")
    check.add_argument("--ledger", type=Path, required=True)
    args = parser.parse_args(argv)

    if args.cmd == "check":
        reasons = silent_failures(read(args.ledger))
        _set_output("silent_failure", "true" if reasons else "false")
        for reason in reasons:
            print(f"silent failure: {reason}")
        return 1 if reasons else 0

    if args.cmd == "record-run":
        for row in record_run(args.artifacts, args.run_budget_usd):
            append(row, args.ledger)
            print(json.dumps(row, indent=2))
        return 0

    if args.cmd == "budget":
        month = datetime.now(UTC).strftime("%Y-%m")
        spent = month_cost(read(args.ledger), month)
        _set_output("month_spent_usd", f"{spent:.4f}")
        _set_output(
            "over_budget", "true" if over_budget(spent, args.monthly_usd, args.variant) else "false"
        )
        return 0

    row = build_row(args.out_dir, args.run_budget_usd)
    append(row, args.ledger)
    print(json.dumps(row, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
