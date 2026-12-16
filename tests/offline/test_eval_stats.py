"""Repeated runs, confidence intervals and case groups in the eval runner.

One run per case says little: a model can pass a case by luck. --repeat N runs every
(case, variant) pair N times; the summary then gives each pass rate a 95% Wilson
interval, splits synthetic from real-world cases, and names the flaky cases.
"""

import csv
import json
from pathlib import Path

import pytest

from evals import run_evals
from evals.mutate import CASES


def test_wilson_interval_matches_known_values() -> None:
    low, high = run_evals.wilson(9, 10)
    assert (round(low, 3), round(high, 3)) == (0.596, 0.982)
    low, high = run_evals.wilson(0, 5)
    assert round(low, 6) == 0.0 and round(high, 3) == 0.434
    assert run_evals.wilson(0, 0) is None


def _row(case: str, variant: str, passed: bool, attempt: int = 1, difficulty: str = "easy"):
    return {
        **dict.fromkeys(run_evals.FIELDS, ""),
        "case": case, "variant": variant, "model": "m", "difficulty": difficulty,
        "injection": "False", "passed": str(passed), "oracle": str(passed), "suite": "True",
        "guard": "True", "seconds": "10", "turns": "3", "attempt": str(attempt),
    }  # fmt: skip


def test_summary_splits_groups_with_intervals_and_names_flaky_cases() -> None:
    rows = [
        _row("syn-a", "v", True, 1), _row("syn-a", "v", True, 2),
        _row("syn-b", "v", True, 1), _row("syn-b", "v", False, 2),
        _row("real-a", "v", False, 1, "real"), _row("real-a", "v", False, 2, "real"),
    ]  # fmt: skip
    table = run_evals.summarize(rows)
    assert "| v | synthetic | 3/4 (75%) | 30-95% |" in table
    assert "| v | real-world | 0/2 (0%) | 0-66% |" in table
    assert "| v | 3 | 1 | 1 | 1 | syn-b |" in table  # repeated, always, never, flaky, which
    assert "| syn-b | 1/2 |" in table  # a mixed case shows its count in the grid
    assert "| syn-a | PASS |" in table and "| real-a | fail (oracle) |" in table


def test_single_runs_keep_the_old_summary_and_skip_the_repeat_table() -> None:
    table = run_evals.summarize([_row("a", "v", True), _row("b", "v", False)])
    assert "| v | m | 2 | 1/2 (50%) |" in table
    assert "flaky" not in table.lower()


def _fake_cases(monkeypatch, tmp_path: Path, ids: tuple[str, ...]) -> None:
    monkeypatch.setattr(run_evals, "CASES_DIR", tmp_path / "cases")
    for case_id in ids:
        (tmp_path / "cases" / case_id).mkdir(parents=True)
        (tmp_path / "cases" / case_id / "meta.json").write_text(json.dumps({"id": case_id}))


def test_repeat_runs_every_pair_n_times_and_resume_tops_up(monkeypatch, tmp_path) -> None:
    calls = []

    def fake_run_one(case, name, run_budget):
        calls.append(case["id"])
        return {**_row(case["id"], name, True), "subtype": "success", "notes": ""}

    monkeypatch.setattr(run_evals, "run_one", fake_run_one)
    _fake_cases(monkeypatch, tmp_path, ("c1", "c2"))
    out = tmp_path / "m.csv"
    base = ["--variants", "no-model-baseline", "--csv", str(out), "--sleep-s", "0"]
    run_evals.main([*base, "--repeat", "2"])
    assert calls == ["c1", "c1", "c2", "c2"]
    with out.open(encoding="utf-8") as handle:
        assert [(r["case"], r["attempt"]) for r in csv.DictReader(handle)] == [
            ("c1", "1"), ("c1", "2"), ("c2", "1"), ("c2", "2")
        ]  # fmt: skip
    calls.clear()
    run_evals.main([*base, "--repeat", "3", "--resume"])
    assert calls == ["c1", "c2"]  # only attempt 3 was missing


def test_resume_migrates_a_csv_written_before_attempts_existed(monkeypatch, tmp_path) -> None:
    out = tmp_path / "old.csv"
    old_fields = [f for f in run_evals.FIELDS if f != "attempt"]
    with out.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=old_fields)
        writer.writeheader()
        writer.writerow({k: v for k, v in _row("c1", "no-model-baseline", True).items()
                         if k in old_fields})  # fmt: skip
    calls = []
    monkeypatch.setattr(
        run_evals, "run_one",
        lambda case, name, b: calls.append(case["id"]) or
        {**_row(case["id"], name, True), "subtype": "success", "notes": ""},
    )  # fmt: skip
    _fake_cases(monkeypatch, tmp_path, ("c1",))
    run_evals.main(["--variants", "no-model-baseline", "--csv", str(out), "--sleep-s", "0",
                    "--repeat", "2", "--resume"])  # fmt: skip
    assert calls == ["c1"]  # the old row counts as attempt 1
    with out.open(encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    assert [r["attempt"] for r in rows] == ["1", "2"]
    assert None not in rows[0]  # no column spilled past the header


def test_repeat_must_be_positive() -> None:
    with pytest.raises(SystemExit):
        run_evals.main(["--variants", "no-model-baseline", "--repeat", "0"])


def test_compound_cases_combine_two_existing_mutations() -> None:
    ids = {case[0] for case in CASES}
    compound = [case for case in CASES if case[3].startswith("compound:")]
    assert len(compound) >= 10
    for case_id, _target, _stem, mutation, difficulty, injection, _fn in compound:
        parts = mutation.removeprefix("compound:").strip().split(" + ")
        assert len(parts) == 2 and set(parts) <= ids, case_id
        assert all(part.split("-")[0] == case_id.split("-")[0] for part in parts), case_id
        assert difficulty == "hard" and injection is False
