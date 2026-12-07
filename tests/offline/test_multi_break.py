"""Several targets break in one run: each gets its own fix job, up to a cap per run."""

import json
from pathlib import Path

import pytest

from loop import detect, focus, handoff, ledger


def test_fix_targets_are_capped_and_the_rest_deferred() -> None:
    assert detect.plan_fixes(["hn", "gh_trending", "pypi"], cap=2) == (
        ["hn", "gh_trending"],
        ["pypi"],
    )
    assert detect.plan_fixes(["pypi"], cap=3) == (["pypi"], [])
    assert detect.plan_fixes([], cap=3) == ([], [])
    assert detect.plan_fixes(["hn"], cap=0) == ([], ["hn"])  # cap 0: detect only


def test_force_break_accepts_several_targets() -> None:
    assert detect.parse_targets("hn, pypi") == ["hn", "pypi"]
    assert detect.parse_targets("") == []
    with pytest.raises(ValueError, match="unknown target"):
        detect.parse_targets("hn,nope")


def _two_broken(out: Path) -> None:
    results = [
        {"target": "hn", "status": "broken", "error_type": "ParseError", "detail": "a"},
        {"target": "gh_trending", "status": "healthy"},
        {"target": "pypi", "status": "broken", "error_type": "InvariantViolation"},
    ]
    detect_json = {
        "ts": "2026-12-07T12:00:00+00:00",
        "status": "broken",
        "broken_target": "hn",
        "fix_targets": ["hn", "pypi"],
        "deferred": [],
        "forced_target": None,
        "results": results,
    }
    (out / "detect.json").write_text(json.dumps(detect_json), encoding="utf-8")
    failures = [r for r in results if r["status"] == "broken"]
    (out / "failure.json").write_text(json.dumps({"failures": failures}), encoding="utf-8")


def test_focus_narrows_the_run_to_one_target(tmp_path: Path) -> None:
    _two_broken(tmp_path)
    focus.focus(tmp_path, "pypi")
    focus.focus(tmp_path, "pypi")  # idempotent: the handoff and ledger jobs re-run it
    detect_json = json.loads((tmp_path / "detect.json").read_text(encoding="utf-8"))
    failures = json.loads((tmp_path / "failure.json").read_text(encoding="utf-8"))["failures"]
    assert detect_json["broken_target"] == "pypi"
    assert detect_json["fix_targets"] == ["hn", "pypi"]  # the run's plan is kept
    assert [f["target"] for f in failures] == ["pypi"]
    assert ledger.build_row(tmp_path, 0.0)["target"] == "pypi"
    body = handoff.build_body(tmp_path, verified=False)
    assert "`pypi`" in body and "`InvariantViolation`" in body
    assert "| Also broken in this run | `hn` (own fix job) |" in body


def test_focus_refuses_a_target_that_did_not_break(tmp_path: Path) -> None:
    _two_broken(tmp_path)
    with pytest.raises(ValueError, match="gh_trending did not break"):
        focus.focus(tmp_path, "gh_trending")
