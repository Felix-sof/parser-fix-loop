"""The public status page: escaping, honest counts, and the Pages workflow's wiring."""

import csv
import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from tools import status_page

NOW = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)
ROOT = Path(__file__).parents[2]


def _render(rows, support=(), results_dir=Path("missing")) -> str:
    return status_page.render(list(rows), list(support), results_dir, NOW)


def test_empty_inputs_still_give_a_page() -> None:
    html = _render([])
    assert html.startswith("<!DOCTYPE html>") and "No eval results yet" in html


def test_ledger_text_is_escaped_and_the_page_has_no_scripts() -> None:
    evil = "<script>alert(1)</script>"
    rows = [{"ts": evil, "status": evil, "trigger": evil, "statuses": {"hn": evil}}]
    html = _render(rows, support=[{"outcome": evil, "api_calls": evil}])
    assert "<script" not in html.lower()
    assert "&lt;script&gt;" in html


def test_only_links_into_this_repo_are_rendered() -> None:
    rows = [
        {"status": "broken", "demo": True, "pr_url": "https://evil.example/pull/1",
         "run_id": "1 x"},
        {"status": "broken", "demo": True, "outcome": "pr_opened",
         "pr_url": f"{status_page.REPO_URL}/pull/5", "run_id": "47823655432"},
    ]  # fmt: skip
    html = _render(rows)
    assert "evil.example" not in html
    assert f'{status_page.REPO_URL}/pull/5">pull #5' in html
    assert "/actions/runs/47823655432" in html and "/actions/runs/1 x" not in html


def test_demo_runs_are_not_counted_as_real_breakages() -> None:
    rows = [
        {"status": "broken", "demo": True, "outcome": "pr_opened", "cost_usd": 0.0},
        {"status": "healthy", "trigger": "schedule", "statuses": {"hn": "healthy"}},
    ]
    html = _render(rows)
    caught = html.index("Real breakages caught")
    assert '<div class="value">0</div>' in html[caught : caught + 120]
    runs = html.index("Runs recorded")
    assert '<div class="value">1</div>' in html[runs : runs + 120]


def test_bad_ledger_lines_are_skipped(tmp_path) -> None:
    ledger = tmp_path / "ledger.jsonl"
    ledger.write_text('{"status": "healthy"}\nnot json\n[1]\n', encoding="utf-8")
    assert status_page.read_jsonl(ledger) == [{"status": "healthy"}]
    assert status_page.read_jsonl(tmp_path / "missing.jsonl") == []


# Eval workdirs hide evals/results/ (see evals/run_evals.py HIDDEN), and the eval runner
# runs this suite there: without the skip, one hidden file fails every eval (CI, 2026-12-16).
@pytest.mark.skipif(
    not (ROOT / "evals/results/matrix-cascade-gemini.csv").exists(),
    reason="eval results are hidden inside eval workdirs",
)
def test_eval_table_reads_the_committed_results() -> None:
    html = _render([], results_dir=ROOT / "evals" / "results")
    with (ROOT / "evals/results/matrix-cascade-gemini.csv").open(encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    passed = sum(r["passed"] == "True" for r in rows)
    assert f'<td>cascade: no-model first, then LLM</td><td class="num">{passed}/{len(rows)}' in (
        html
    )


def test_cli_writes_the_page(tmp_path) -> None:
    ledger = tmp_path / "ledger.jsonl"
    ledger.write_text(json.dumps({"status": "healthy", "ts": "2026-12-16T08:36:00"}) + "\n")
    out = tmp_path / "site" / "index.html"
    assert status_page.main(["--ledger", str(ledger), "--out", str(out)]) == 0
    assert "2026-12-16 08:36" in out.read_text(encoding="utf-8")


def test_pages_workflow_is_read_only_and_holds_no_secrets() -> None:
    workflow = (ROOT / ".github" / "workflows" / "pages.yml").read_text(encoding="utf-8")
    assert "${{ secrets." not in workflow and "${{secrets." not in workflow
    assert "contents: write" not in workflow and "issues: write" not in workflow
    assert "pages: write" in workflow and "id-token: write" in workflow
    assert "workflow_run:" in workflow  # the ledger is pushed by GITHUB_TOKEN: no push event
