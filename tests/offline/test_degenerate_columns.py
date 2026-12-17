"""Silent wrong data: a fix that falls back to a default or reads the wrong element.

Eval case real-gh-2020 (GitHub Trending, June 2020) found this: the agent's fix passed the
suite and the diff guard, but forks was wrong in all 25 rows. The 2020 fork link ends in
/network/members.<repo>, not /forks. Rebuilding the fix by hand gives two natural wrong
versions, and both give the same score the eval recorded (25 of 25 rows wrong, forks only):
forks falls back to 0, or forks reads the stargazers link. Both leave a trace no real list
page has: a field with one value in every row, or a field that copies another one.
"""

import json
from pathlib import Path

import pytest

from evals import run_evals
from schemas import ArxivPaper, GHRepo, HNItem, PythonRelease
from targets import TARGETS

FIXTURES = Path(__file__).parent / "fixtures"
CASES_DIR = run_evals.CASES_DIR
MODELS = {"hn": HNItem, "gh_trending": GHRepo, "python_releases": PythonRelease,
          "arxiv": ArxivPaper}  # fmt: skip
needs_cases = pytest.mark.skipif(
    not CASES_DIR.exists(), reason="eval cases are hidden inside eval workdirs"
)


def _load(target: str, rows: list[dict]) -> list:
    return [MODELS[target](**row) for row in rows]


def _fixture(target: str, name: str) -> list[dict]:
    return json.loads((FIXTURES / target / name).read_text(encoding="utf-8"))


def _problems(target: str, rows: list[dict]) -> list[str]:
    return TARGETS[target].check(_load(target, rows))


@pytest.mark.parametrize(
    ("target", "fixture", "field", "value"),
    [
        ("gh_trending", "20261206-daily.expected.json", "forks", 0),
        ("gh_trending", "20261206-daily.expected.json", "stars_gained", 0),
        ("hn", "20261206-front.expected.json", "points", 1),
        ("hn", "20261206-front.expected.json", "title", "Same title"),
        ("python_releases", "20261216-downloads.expected.json", "release_date", "2026-12-01"),
        ("arxiv", "20261216-cs-ai.expected.json", "authors", ["A. Author"]),
    ],
)
def test_one_value_in_every_row_is_rejected(target, fixture, field, value) -> None:
    rows = _fixture(target, fixture)
    assert _problems(target, rows) == []
    flat = [{**row, field: value} for row in rows]
    assert any(f"{field} is" in p and "every item" in p for p in _problems(target, flat))


@pytest.mark.parametrize(
    ("target", "fixture", "copy", "source"),
    [
        ("gh_trending", "20261206-daily.expected.json", "forks", "stars"),
        ("gh_trending", "20261206-daily.expected.json", "stars_gained", "stars"),
        ("hn", "20261206-front.expected.json", "comments", "points"),
    ],
)
def test_a_field_copying_another_in_every_row_is_rejected(target, fixture, copy, source) -> None:
    rows = _fixture(target, fixture)
    copied = [{**row, copy: row[source]} for row in rows]
    problems = _problems(target, copied)
    assert any(copy in p and source in p and "every item" in p for p in problems), problems


def test_short_lists_and_single_items_are_not_judged() -> None:
    # Too few rows to tell a default from a coincidence; the row-count checks cover those.
    rows = _fixture("gh_trending", "20261206-daily.expected.json")[:4]
    problems = _problems("gh_trending", [{**row, "forks": 0} for row in rows])
    assert not any("every item" in p for p in problems)


def test_a_field_that_legitimately_repeats_is_not_judged() -> None:
    # The cs.AI listing can show one primary subject on every row (the real fixture does).
    rows = _fixture("arxiv", "20261216-cs-ai.expected.json")
    assert len({row["primary_subject"] for row in rows}) == 1
    assert _problems("arxiv", rows) == []


@needs_cases
@pytest.mark.parametrize("wrong", ["forks falls back to 0", "forks reads the stars link"])
def test_both_rebuilt_real_gh_2020_fixes_are_rejected(wrong) -> None:
    oracle = json.loads((CASES_DIR / "real-gh-2020" / "hidden_expected.json").read_text("utf-8"))
    assert _problems("gh_trending", oracle) == []
    if wrong == "forks falls back to 0":
        rows = [{**row, "forks": 0} for row in oracle]
    else:
        rows = [{**row, "forks": row["stars"]} for row in oracle]
    assert any("every item" in p for p in _problems("gh_trending", rows))


@needs_cases
def test_every_eval_oracle_passes() -> None:
    # The new rule must not reject a real page: every hidden oracle (synthetic and archived
    # real pages) is known-good data. Fixtures are covered by test_fixture_invariants.
    checked = 0
    for case in sorted(CASES_DIR.iterdir()):
        meta = json.loads((case / "meta.json").read_text(encoding="utf-8"))
        if meta["target"] not in MODELS:
            continue  # single-item pages (pypi, rubygems): nothing to compare across rows
        rows = json.loads((case / "hidden_expected.json").read_text(encoding="utf-8"))
        assert _problems(meta["target"], rows) == [], case.name
        checked += 1
    assert checked >= 35  # 37 list-page cases on 2026-12-17
