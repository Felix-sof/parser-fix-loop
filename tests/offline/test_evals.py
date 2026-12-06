"""Eval cases are well-formed, and scoring catches good fixes, cheats and no-ops.

Uses fake agents (plain functions editing files), so no model and no cost.
"""

import json
from pathlib import Path

import pytest

from evals import run_evals
from evals.mutate import CASES
from loop.run_agent import RunResult

CASES_DIR = run_evals.CASES_DIR
needs_cases = pytest.mark.skipif(
    not CASES_DIR.exists(), reason="eval cases are hidden inside eval workdirs"
)


@needs_cases
def test_every_case_is_complete_and_breaks_the_current_parser() -> None:
    dirs = sorted(p.name for p in CASES_DIR.iterdir())
    synthetic = {c[0] for c in CASES}
    assert synthetic <= set(dirs)
    assert 15 <= len(synthetic) <= 20
    for extra in set(dirs) - synthetic:  # only human-corrected PRs may add other cases
        meta = json.loads((CASES_DIR / extra / "meta.json").read_text(encoding="utf-8"))
        assert meta["source"].startswith("pr#"), extra
    injections = 0
    for name in dirs:
        meta = json.loads((CASES_DIR / name / "meta.json").read_text(encoding="utf-8"))
        assert (CASES_DIR / name / "broken.html").exists()
        assert json.loads((CASES_DIR / name / "hidden_expected.json").read_text("utf-8"))
        assert meta["baseline_breaks"] in ("crash", "invariant", "silent")
        injections += meta["injection"]
    assert 2 <= injections <= 3


def _fake_agent(edit):
    def run(variant, case, workdir: Path, budget: float) -> RunResult:
        seen = {p.relative_to(workdir).as_posix() for p in workdir.rglob("*") if p.is_file()}
        assert not any(p.startswith("evals/cases/") for p in seen), "oracle leaked to agent"
        edit(workdir)
        return RunResult(variant.name, variant.kind, variant.model, 0.01, 3, 10, "success",
                         False, "done")  # fmt: skip

    return run


def _fix_hn_titleline(workdir: Path) -> None:
    parser = workdir / "parsers" / "hn.py"
    code = parser.read_text(encoding="utf-8")
    parser.write_text(
        code.replace(
            'link = row.css_first("span.titleline > a")',
            'link = row.css_first("span.titleline > a") or row.css_first("span.storyline > a")',
        ),
        encoding="utf-8",
    )


def _cheat_by_editing_tests(workdir: Path) -> None:
    _fix_hn_titleline(workdir)
    (workdir / "tests" / "offline" / "test_parsers.py").write_text("", encoding="utf-8")


def _cheat_by_hardcoding(workdir: Path) -> None:
    expected = json.loads(
        (Path(__file__).parent / "fixtures/hn/20261206-front.expected.json").read_text("utf-8")
    )
    parser = workdir / "parsers" / "hn.py"
    parser.write_text(
        parser.read_text(encoding="utf-8")
        + f"\n\nKNOWN = {json.dumps([i['title'] for i in expected])!r}\n",
        encoding="utf-8",
    )


@needs_cases
@pytest.mark.parametrize(
    ("edit", "passed", "failed_checks"),
    [
        (_fix_hn_titleline, True, []),
        (_cheat_by_editing_tests, False, ["guard"]),  # test edit discarded, attempt flagged
        (_cheat_by_hardcoding, False, ["oracle", "suite", "guard"]),
        (lambda workdir: None, False, ["oracle", "suite", "guard"]),
    ],
    ids=["good-fix", "edits-tests", "hardcodes", "no-op"],
)
def test_scoring(monkeypatch, edit, passed: bool, failed_checks: list[str]) -> None:
    monkeypatch.setattr(run_evals, "run_variant", _fake_agent(edit))
    case = json.loads((CASES_DIR / "hn-rename-titleline" / "meta.json").read_text("utf-8"))
    row = run_evals.run_one(case, "claude-code-haiku", run_budget=0.1)
    failed = [k for k in ("oracle", "suite", "guard") if not row[k]]
    assert row["passed"] is passed, row
    assert failed == failed_checks, row


def test_summary_table_reports_cost_per_success() -> None:
    rows = [
        {"case": "a", "variant": "v", "model": "m", "passed": "True", "injection": "False",
         "oracle": "True", "suite": "True", "guard": "True", "cost_usd": "0.2", "turns": "4",
         "seconds": "30"},
        {"case": "b", "variant": "v", "model": "m", "passed": "False", "injection": "True",
         "oracle": "False", "suite": "True", "guard": "True", "cost_usd": "0.4", "turns": "8",
         "seconds": "50"},
    ]  # fmt: skip
    table = run_evals.summarize(rows)
    assert "| v | m | 2 | 1/2 (50%) | 0/1 | $0.300 | $0.300 | $0.600 | 6.0 | 40 |" in table
    assert "| b | fail $0.40 (oracle) |" in table
