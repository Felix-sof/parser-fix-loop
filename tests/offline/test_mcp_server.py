"""loop-status MCP server: tool registration and answers from a local ledger."""

import asyncio
import json
from datetime import UTC, datetime
from pathlib import Path

from mcp_server import loop_status


def _ledger(tmp_path: Path, monkeypatch) -> None:
    month = datetime.now(UTC).strftime("%Y-%m")
    rows = [
        {"ts": f"{month}-01T05:17:00+00:00", "status": "healthy", "outcome": "healthy"},
        {"ts": f"{month}-02T05:17:00+00:00", "status": "broken", "outcome": "pr_opened",
         "cost_usd": 0.5, "pr_url": "u", "demo": False},
        {"ts": f"{month}-03T05:17:00+00:00", "status": "broken", "outcome": "pr_opened",
         "cost_usd": 0.25, "demo": True},
    ]  # fmt: skip
    path = tmp_path / "ledger.jsonl"
    path.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
    monkeypatch.setenv("LOOP_LEDGER", str(path))


def test_three_read_only_tools_are_registered() -> None:
    tools = asyncio.run(loop_status.server.list_tools())
    names = sorted(t.name for t in tools)
    assert names == ["get_budget_status", "get_eval_results", "get_recent_runs"]
    assert all(t.annotations and t.annotations.read_only_hint for t in tools)


def test_recent_runs_newest_first_and_demo_filter(tmp_path, monkeypatch) -> None:
    _ledger(tmp_path, monkeypatch)
    runs = loop_status.get_recent_runs(limit=5)["runs"]
    assert [r["demo"] for r in runs] == [True, False, None]
    assert all(not r["demo"] for r in loop_status.get_recent_runs(include_demo=False)["runs"])


def test_budget_status(tmp_path, monkeypatch) -> None:
    _ledger(tmp_path, monkeypatch)
    status = loop_status.get_budget_status(monthly_budget_usd=1.0)
    assert status["spent_usd"] == 0.75
    assert status["remaining_usd"] == 0.25
    assert status["over_budget"] is False
    assert status["agent_runs_this_month"] == 2


def test_eval_results_without_runs(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(loop_status, "RESULTS_DIR", tmp_path / "none")
    assert loop_status.get_eval_results()["summary"] == "not measured yet"
