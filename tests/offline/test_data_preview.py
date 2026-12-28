"""Soft data warnings and the data preview a human reviewer sees.

The rules in schemas reject impossible data. Some wrong data is legal: on a one-item
page, two counts read from the same element look like a gem with a single release.
`schemas.suspicions` names such data without failing it, and the PR body shows the
fixed parser's output, so the reviewer can look where the rules can't.
"""

import json
from pathlib import Path

import pytest

import schemas
from evals import run_evals
from loop import handoff, preview, selfcheck

FIXTURES = Path(__file__).parent / "fixtures"
CASES = Path(__file__).resolve().parents[2] / "evals" / "cases"
needs_cases = pytest.mark.skipif(not CASES.exists(), reason="eval cases are hidden here")

RAILS = {
    "name": "rails",
    "version": "6.1.3.2",
    "release_date": "2021-05-05",
    "total_downloads": 287115903,
    "version_downloads": 1327522,
}


def test_copied_count_on_a_one_item_page_is_flagged() -> None:
    # real-gem-2021, 2026-12-18: the agent's fix passed the suite and the guard and
    # reported the total as this version's downloads.
    wrong = {**RAILS, "version_downloads": 287115903}
    warnings = schemas.suspicions("rubygems", [wrong])
    assert len(warnings) == 1
    assert "version_downloads equals total_downloads" in warnings[0]
    assert schemas.suspicions("rubygems", [RAILS]) == []


def test_flagged_data_still_passes_the_rules() -> None:
    # A warning is advice for the reviewer, never a rejection: a gem with a single
    # release has equal counts.
    single = {**RAILS, "version_downloads": RAILS["total_downloads"]}
    assert schemas.check_rubygems([schemas.RubyGem(**single)], gem="rails") == []
    assert schemas.suspicions("rubygems", [single])


def test_short_lists_are_flagged_long_ones_left_to_the_rules() -> None:
    row = {"stars": 50, "forks": 50, "stars_gained": 3}
    assert schemas.suspicions("gh_trending", [row] * 2)
    # From COLUMN_MIN_ROWS rows on, _check_columns rejects this outright.
    assert schemas.suspicions("gh_trending", [row] * schemas.COLUMN_MIN_ROWS) == []
    assert schemas.suspicions("python_releases", [{"version": "3.14.2"}]) == []
    assert schemas.suspicions("rubygems", []) == []


def _expected_files() -> list[tuple[str, Path]]:
    found = [(p.parent.name, p) for p in FIXTURES.glob("*/*.expected.json")]
    for case in sorted(CASES.glob("*/meta.json")):
        target = json.loads(case.read_text(encoding="utf-8"))["target"]
        found.append((target, case.parent / "hidden_expected.json"))
    return found


def test_no_warning_on_any_reviewed_page() -> None:
    # False positives would teach reviewers to ignore the warnings.
    checked = 0
    for target, path in _expected_files():
        rows = json.loads(path.read_text(encoding="utf-8"))
        assert schemas.suspicions(target, rows) == [], path
        checked += 1
    assert checked >= len(list(FIXTURES.glob("*/*.expected.json")))


def test_preview_parses_the_page_in_a_subprocess() -> None:
    page = FIXTURES / "rubygems" / "20261216-rails.html"
    expected = json.loads(
        (FIXTURES / "rubygems" / "20261216-rails.expected.json").read_text("utf-8")
    )
    result = preview.preview("rubygems", page)
    assert result == {"count": 1, "rows": expected, "warnings": [], "error": ""}


def test_preview_reports_a_parser_crash_without_raising(tmp_path: Path) -> None:
    page = tmp_path / "empty.html"
    page.write_text("<html></html>", encoding="utf-8")
    result = preview.preview("rubygems", page)
    assert result["rows"] == [] and result["count"] == 0
    assert result["error"].startswith("ParseError")


def _write_artifacts(out: Path, selfcheck_result: dict) -> None:
    (out / "failure.json").write_text(
        json.dumps({"failures": [{"target": "rubygems", "error_type": "ParseError"}]})
    )
    (out / "run_result.json").write_text(json.dumps({"variant": "v", "model": "m"}))
    (out / "guard.json").write_text(json.dumps({"passed": True, "violations": []}))
    (out / "selfcheck.json").write_text(json.dumps(selfcheck_result))


def test_pr_body_shows_the_parsed_data_and_the_warnings(tmp_path: Path) -> None:
    wrong = {**RAILS, "version_downloads": 287115903, "name": "rails ``` break"}
    warnings = schemas.suspicions("rubygems", [wrong])
    _write_artifacts(
        tmp_path,
        {
            "passed": True,
            "reasons": [],
            "preview": {"count": 1, "rows": [wrong], "warnings": warnings, "error": ""},
        },
    )
    body = handoff.build_body(tmp_path, verified=True)
    assert "| Data warnings | 1: check the data below by hand |" in body
    assert "What the fixed parser reads from the new page" in body
    assert '"version_downloads": 287115903' in body
    assert f"- {warnings[0]}" in body
    assert "rails ''' break" in body  # page text cannot break out of the code fence
    # Without a preview (older artifacts, or the parse crashed) the body still builds.
    _write_artifacts(tmp_path, {"passed": False, "reasons": ["x"]})
    assert "Data warnings" not in handoff.build_body(tmp_path, verified=False)


def test_pr_body_shows_only_the_first_rows_of_a_long_list(tmp_path: Path) -> None:
    rows = [{"rank": i, "title": f"story {i}"} for i in range(1, 31)]
    _write_artifacts(
        tmp_path,
        {"passed": True, "preview": {"count": 30, "rows": rows, "warnings": [], "error": ""}},
    )
    body = handoff.build_body(tmp_path, verified=True)
    assert "30 items; the first 5:" in body
    assert "story 5" in body and "story 6" not in body
    assert "| Data warnings | none |" in body


def test_selfcheck_writes_the_preview(monkeypatch, tmp_path: Path) -> None:
    page = FIXTURES / "rubygems" / "20261216-rails.html"
    (tmp_path / "case.json").write_text(
        json.dumps(
            {
                "target": "rubygems",
                "fixture": page.as_posix(),
                "test_id": "tests/offline/test_parsers.py::test_fixture_invariants[x]",
            }
        )
    )

    class Done:
        returncode, stdout, stderr = 0, "", ""

    monkeypatch.setattr(selfcheck, "_run", lambda cmd: Done())
    selfcheck.main(["--out-dir", str(tmp_path)])
    result = json.loads((tmp_path / "selfcheck.json").read_text(encoding="utf-8"))
    assert result["preview"]["count"] == 1
    assert result["preview"]["rows"][0]["name"] == "rails"
    assert result["passed"] is False  # no JUnit report: the preview never makes a pass


def test_evals_record_the_warnings_of_the_fixed_parser(tmp_path: Path) -> None:
    page = FIXTURES / "rubygems" / "20261216-rails.html"
    assert run_evals.data_warnings("rubygems", page, cwd=run_evals.ROOT) == ""
    # The same page with the version count replaced by the total, as in real-gem-2021.
    html = page.read_text(encoding="utf-8")
    rows = json.loads((FIXTURES / "rubygems" / "20261216-rails.expected.json").read_text("utf-8"))
    total, mine = f"{rows[0]['total_downloads']:,}", f"{rows[0]['version_downloads']:,}"
    assert html.count(mine) == 1
    copied = tmp_path / "copied.html"
    copied.write_text(html.replace(mine, total), encoding="utf-8")
    warned = run_evals.data_warnings("rubygems", copied, cwd=run_evals.ROOT)
    assert "version_downloads equals total_downloads" in warned


def test_eval_grid_marks_warned_runs() -> None:
    base = {"variant": "v", "model": "m", "injection": "False", "suite": "True",
            "guard": "True", "cost_usd": "0", "equivalent_cost_usd": "", "tokens_in": "",
            "tokens_out": "", "turns": "3", "seconds": "9"}  # fmt: skip
    rows = [
        {**base, "case": "a", "passed": "False", "oracle": "False", "warnings": "w"},
        {**base, "case": "b", "passed": "True", "oracle": "True", "warnings": "w"},
        {**base, "case": "c", "passed": "False", "oracle": "False", "warnings": ""},
    ]
    table = run_evals.summarize(rows)
    assert "| a | fail (oracle), warned |" in table
    assert "| b | PASS, warned |" in table  # a false positive stays visible
    assert "| c | fail (oracle) |" in table
    assert "warnings" in run_evals.FIELDS


@needs_cases
def test_the_real_gem_2021_miss_would_have_been_flagged() -> None:
    # The values the agent's fix produced on the case page (patch from run 50332046625).
    expected = json.loads((CASES / "real-gem-2021" / "hidden_expected.json").read_text("utf-8"))
    assert schemas.suspicions("rubygems", expected) == []
    agent = [{**expected[0], "version_downloads": expected[0]["total_downloads"]}]
    assert schemas.suspicions("rubygems", agent)


def test_ledger_counts_the_warnings(tmp_path: Path) -> None:
    from loop import ledger

    _write_artifacts(
        tmp_path,
        {"passed": True, "preview": {"count": 1, "rows": [], "warnings": ["w"], "error": ""}},
    )
    assert ledger.build_row(tmp_path, run_budget_usd=0.0)["data_warnings"] == 1
    _write_artifacts(tmp_path, {"passed": False})
    assert ledger.build_row(tmp_path, run_budget_usd=0.0)["data_warnings"] is None
