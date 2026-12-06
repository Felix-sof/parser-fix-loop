"""loop-status: a read-only MCP server over the loop's ledger, evals and budget.

    uv run python -m mcp_server.loop_status          # stdio transport

Ledger source, in order: $LOOP_LEDGER (a path), the `ledger` branch on origin (via git,
15 s timeout), then runs/ledger.jsonl. All tools only read.
"""

import csv
import json
import os
import subprocess
from datetime import UTC, datetime
from pathlib import Path

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

from loop.ledger import month_cost

ROOT = Path(__file__).resolve().parents[1]
RESULTS_DIR = ROOT / "evals" / "results"
READ_ONLY = ToolAnnotations(read_only_hint=True, open_world_hint=False)

server = MCPServer(
    name="loop-status",
    instructions=(
        "Read-only status of the parser-fix loop: recent runs from the ledger, the latest "
        "eval results, and this month's spend against the budget. Demo runs are flagged "
        "with demo=true and are not real detections."
    ),
)


def _ledger_lines() -> tuple[list[str], str]:
    if path := os.environ.get("LOOP_LEDGER"):
        return Path(path).read_text(encoding="utf-8").splitlines(), path
    try:
        subprocess.run(["git", "-C", str(ROOT), "fetch", "-q", "origin", "ledger"],
                       check=True, capture_output=True, timeout=15)  # fmt: skip
        text = subprocess.run(
            ["git", "-C", str(ROOT), "show", "FETCH_HEAD:runs/ledger.jsonl"],
            check=True, capture_output=True, text=True, encoding="utf-8", timeout=15,
        ).stdout  # fmt: skip
        return text.splitlines(), "origin/ledger"
    except (subprocess.SubprocessError, OSError):
        local = ROOT / "runs" / "ledger.jsonl"
        lines = local.read_text(encoding="utf-8").splitlines() if local.exists() else []
        return lines, str(local)


def _rows() -> tuple[list[dict], str]:
    lines, source = _ledger_lines()
    return [json.loads(line) for line in lines if line.strip()], source


@server.tool(annotations=READ_ONLY)
def get_recent_runs(limit: int = 10, include_demo: bool = True) -> dict:
    """Most recent loop runs, newest first: status per target, outcome, PR/issue link,
    variant, model, cost, turns. Set include_demo=false to hide forced demo runs."""
    rows, source = _rows()
    if not include_demo:
        rows = [r for r in rows if not r.get("demo")]
    keep = (
        "ts", "demo", "status", "statuses", "target", "outcome", "pr_url", "issue_url",
        "variant", "model", "cost_usd", "turns", "duration_ms", "detect_to_handoff_s",
    )  # fmt: skip
    recent = sorted(rows, key=lambda r: r.get("ts", ""), reverse=True)[: max(1, min(limit, 100))]
    return {"source": source, "runs": [{k: r.get(k) for k in keep} for r in recent]}


@server.tool(annotations=READ_ONLY)
def get_eval_results() -> dict:
    """The latest eval run: its markdown summary table and per-run rows (case, variant,
    passed, oracle/suite/guard, cost, turns). Empty if no eval has been run yet."""
    summaries = sorted(RESULTS_DIR.glob("*.md")) if RESULTS_DIR.exists() else []
    if not summaries:
        return {"latest": None, "summary": "not measured yet", "rows": []}
    latest = summaries[-1]
    rows = []
    for path in sorted(RESULTS_DIR.glob(f"{latest.stem}*.csv")):
        with path.open(encoding="utf-8") as handle:
            rows += list(csv.DictReader(handle))
    return {"latest": latest.name, "summary": latest.read_text(encoding="utf-8"), "rows": rows}


@server.tool(annotations=READ_ONLY)
def get_budget_status(monthly_budget_usd: float | None = None) -> dict:
    """This month's model spend from the ledger versus the monthly cap (argument, else
    $MONTHLY_BUDGET_USD, else 0). A cap of 0 is normal: free-tier runs spend nothing.
    Also reports what the same tokens would have cost on a paid tier."""
    rows, source = _rows()
    if monthly_budget_usd is None:
        monthly_budget_usd = float(os.environ.get("MONTHLY_BUDGET_USD") or 0)
    cap = monthly_budget_usd
    month = datetime.now(UTC).strftime("%Y-%m")
    spent = month_cost(rows, month)
    month_rows = [r for r in rows if r.get("ts", "").startswith(month)]
    return {
        "source": source,
        "month": month,
        "spent_usd": spent,
        "monthly_budget_usd": cap,
        "remaining_usd": round(max(cap - spent, 0.0), 4),
        "over_budget": spent > cap,
        "equivalent_paid_usd": month_cost(rows, month, "equivalent_cost_usd"),
        "runs_this_month": len(month_rows),
        "agent_runs_this_month": sum(1 for r in month_rows if r.get("cost_usd") is not None),
    }


def main() -> None:
    server.run("stdio")


if __name__ == "__main__":
    main()
