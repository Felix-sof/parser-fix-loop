"""Ledger rows built from a run's downloaded artifacts, and the silent-failure guard.

Incident 2026-12-08..10: on healthy scheduled runs the only artifact was `detect`,
which download-artifact extracted without its folder, so the ledger step found no
detect.json and logged 4 rows as "unknown" while the job stayed green.
"""

import json
from pathlib import Path

from loop import ledger

RESULTS = [
    {"target": "hn", "status": "healthy"},
    {"target": "gh_trending", "status": "healthy"},
    {"target": "pypi", "status": "healthy"},
]


def _write(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")


def _healthy_detect(artifacts: Path) -> None:
    _write(
        artifacts / "detect" / "detect.json",
        {"ts": "2026-12-10T03:04:56+00:00", "status": "healthy", "fix_targets": [],
         "deferred": [], "forced_target": None, "results": RESULTS},
    )  # fmt: skip


def test_healthy_run_gives_one_row_with_every_status(tmp_path: Path) -> None:
    _healthy_detect(tmp_path)
    (row,) = ledger.record_run(tmp_path, run_budget_usd=0.0)
    assert row["status"] == "healthy" and row["outcome"] == "healthy"
    assert row["statuses"] == {"hn": "healthy", "gh_trending": "healthy", "pypi": "healthy"}


def test_each_fixed_target_gets_its_own_row(tmp_path: Path) -> None:
    results = [{**RESULTS[0], "status": "broken"}, RESULTS[1], {**RESULTS[2], "status": "broken"}]
    _write(
        tmp_path / "detect" / "detect.json",
        {"ts": "2026-12-07T12:47:30+00:00", "status": "broken", "broken_target": "hn",
         "fix_targets": ["hn", "pypi"], "deferred": [], "forced_target": "hn,pypi",
         "results": results},
    )  # fmt: skip
    failures = [
        {**r, "ts": "2026-12-07T12:47:30+00:00"} for r in results if r["status"] == "broken"
    ]
    _write(tmp_path / "detect" / "failure.json", {"failures": failures})
    _write(tmp_path / "fix-hn" / "run_result.json", {"variant": "cascade-gemini", "turns": 0})
    _write(
        tmp_path / "handoff-hn" / "handoff.json",
        {"ts": "2026-12-07T12:59:22+00:00", "outcome": "pr_opened", "pr_url": "u"},
    )
    _write(tmp_path / "fix-pypi" / "run_result.json", {"variant": "cascade-gemini"})
    rows = ledger.record_run(tmp_path, run_budget_usd=0.0)
    assert [(r["target"], r["outcome"]) for r in rows] == [("hn", "pr_opened"), ("pypi", "broken")]
    assert rows[0]["detect_to_handoff_s"] == 712 and rows[0]["demo"] is True


def test_the_incident_layout_is_caught_not_logged_as_green(tmp_path: Path, monkeypatch) -> None:
    # What download-artifact did with a single artifact: no detect/ folder.
    _healthy_detect(tmp_path)
    (tmp_path / "detect" / "detect.json").rename(tmp_path / "detect.json")
    monkeypatch.setenv("GITHUB_EVENT_NAME", "schedule")
    rows = ledger.record_run(tmp_path, run_budget_usd=0.0)
    assert [r["status"] for r in rows] == ["unknown"]
    assert ledger.silent_failures(rows)  # the guard fires


def test_silent_failure_guard_only_flags_scheduled_unknown_runs() -> None:
    scheduled_unknown = {"trigger": "schedule", "status": "unknown", "statuses": {}, "run_id": "1"}
    healthy = {"trigger": "schedule", "status": "healthy", "statuses": {"hn": "healthy"}}
    manual_unknown = {"trigger": "workflow_dispatch", "status": "unknown", "statuses": {}}
    reasons = ledger.silent_failures([scheduled_unknown, healthy, manual_unknown])
    assert len(reasons) == 1 and "run 1" in reasons[0]
    assert ledger.silent_failures([healthy]) == []


def test_check_command_fails_and_sets_an_output(tmp_path: Path, monkeypatch, capsys) -> None:
    rows = tmp_path / "new_row.jsonl"
    ledger.append({"trigger": "schedule", "status": "unknown", "statuses": {}, "run_id": "7"}, rows)
    out = tmp_path / "github_output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    assert ledger.main(["check", "--ledger", str(rows)]) == 1
    assert "silent_failure=true" in out.read_text(encoding="utf-8")
    rows.write_text("", encoding="utf-8")
    ledger.append({"trigger": "schedule", "status": "healthy", "statuses": {"hn": "ok"}}, rows)
    assert ledger.main(["check", "--ledger", str(rows)]) == 0


def test_canary_ledger_job_runs_the_check_and_opens_an_issue() -> None:
    workflow = (Path(__file__).parents[2] / ".github" / "workflows" / "canary.yml").read_text(
        encoding="utf-8"
    )
    ledger_job = workflow[workflow.index("\n  ledger:") :]
    assert ledger_job.index("Append row") < ledger_job.index("loop.ledger check")  # row kept
    assert "issues: write" in ledger_job
    assert "--label loop-silent-failure" in ledger_job
    assert "steps.silent.outputs.silent_failure == 'true'" in ledger_job
    # Default `run:` shell is `bash -e` without pipefail: `check | tee` would exit 0 and the
    # guard itself would fail silently (seen in the first run with this step).
    check_line = next(line for line in ledger_job.splitlines() if "loop.ledger check" in line)
    assert " | " not in check_line
    assert "exit $status" in ledger_job


def test_ledger_writes_never_switch_the_main_checkout() -> None:
    """Steps after a ledger write still run code from main.

    Seen in run 48665827365 (2026-12-10): the append step ran `git switch ledger` in the
    main checkout, so the silent-failure check that followed found no `loop/` package
    ("No module named loop.ledger"), failed a healthy run, and could not have opened the
    issue for a real silent failure either. Ledger writes go through a separate worktree.
    """
    workflows = Path(__file__).parents[2] / ".github" / "workflows"
    for name in ("canary.yml", "support.yml"):
        text = (workflows / name).read_text(encoding="utf-8")
        assert "git switch" not in text and "git checkout" not in text, name
        assert "git worktree add" in text, name


def test_external_schedule_runs_are_recorded_and_guarded_like_scheduled_ones(
    tmp_path, monkeypatch
) -> None:
    """GitHub drops most cron runs, so an outside cron dispatches the canary instead.

    Those runs arrive as workflow_dispatch; the silent-failure guard must cover them too.
    """
    monkeypatch.setenv("GITHUB_EVENT_NAME", "workflow_dispatch")
    monkeypatch.setenv("LOOP_TRIGGER", "schedule-external")
    assert ledger.build_row(tmp_path, None)["trigger"] == "schedule-external"
    monkeypatch.delenv("LOOP_TRIGGER")
    assert ledger.build_row(tmp_path, None)["trigger"] == "workflow_dispatch"

    external_unknown = {"trigger": "schedule-external", "status": "unknown", "statuses": {}}
    assert ledger.silent_failures([external_unknown])


def test_canary_accepts_an_external_scheduler() -> None:
    workflow = (Path(__file__).parents[2] / ".github" / "workflows" / "canary.yml").read_text(
        encoding="utf-8"
    )
    dispatch = workflow[workflow.index("workflow_dispatch:") : workflow.index("permissions:")]
    assert "scheduled:" in dispatch and "type: boolean" in dispatch
    ledger_job = workflow[workflow.index("\n  ledger:") :]
    assert "LOOP_TRIGGER: ${{ inputs.scheduled && 'schedule-external' || github.event_name }}" in (
        ledger_job
    )
