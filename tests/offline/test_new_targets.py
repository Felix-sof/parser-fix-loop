"""The three targets added to show the loop at more than three sites.

python_releases  python.org/downloads/: a long list (270+ rows), django-style dates
rubygems         rubygems.org/gems/rails: a detail page with no semantic class names
arxiv            arxiv.org/list/cs.AI/recent: a paper listing (metadata is CC0)

Values below were read by hand off the committed fixtures, so the reviewed
.expected.json files are checked against something other than the parsers.
"""

import json
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest

import schemas
from targets import TARGETS

FIXTURES = Path(__file__).parent / "fixtures"


def _expected(target: str, stem: str) -> list[dict]:
    path = FIXTURES / target / f"{stem}.expected.json"
    return json.loads(path.read_text(encoding="utf-8"))


def test_new_targets_are_registered_with_polite_urls() -> None:
    assert TARGETS["python_releases"].url == "https://www.python.org/downloads/"
    assert TARGETS["rubygems"].url == "https://rubygems.org/gems/rails"
    assert TARGETS["arxiv"].url == "https://arxiv.org/list/cs.AI/recent?skip=0&show=25"


def test_python_releases_by_hand() -> None:
    rows = _expected("python_releases", "20261216-downloads")
    assert len(rows) == 276
    assert rows[0] == {
        "version": "3.15.3",
        "release_date": "2026-12-08",
        "url": "https://www.python.org/downloads/release/python-3153/",
    }
    assert rows[-1] == {
        "version": "2.0.1",
        "release_date": "2001-06-22",
        "url": "https://www.python.org/downloads/release/python-201/",
    }
    assert {"version": "2.1.3", "release_date": "2002-04-09",
            "url": "https://www.python.org/downloads/release/python-213/"} in rows  # fmt: skip


def test_rubygems_by_hand() -> None:
    assert _expected("rubygems", "20261216-rails") == [
        {"name": "rails", "version": "8.1.4.1", "release_date": "2026-11-04",
         "total_downloads": 833305295, "version_downloads": 9751644}
    ]  # fmt: skip


def test_arxiv_by_hand() -> None:
    rows = _expected("arxiv", "20261216-cs-ai")
    assert len(rows) == 25
    first, last = rows[0], rows[-1]
    assert first["rank"] == 1 and first["arxiv_id"] == "2612.25135"
    assert first["title"] == "The Case for Machine Cognition"
    assert first["authors"][0] == "Adrian de Wynter" and len(first["authors"]) == 13
    assert "Dominika Agnieszka Długosz" in first["authors"]
    assert first["primary_subject"] == "Artificial Intelligence (cs.AI)"
    assert last["rank"] == 25 and last["arxiv_id"] == "2612.24603"
    assert last["title"].startswith("EvoDRL: Evolve, Distill, and Reinforce -- From")
    assert last["authors"] == ["Junyi Bian", "Chenghao Yang", "Haipang Wu", "Qiang Wang",
                               "Jitao Sang"]  # fmt: skip


# --- invariants reject what a broken parser would produce --------------------------------


def _release(version: str = "3.15.3", day: date = date(2026, 12, 8)) -> schemas.PythonRelease:
    return schemas.PythonRelease(
        version=version, release_date=day,
        url=f"https://www.python.org/downloads/release/python-{version.replace('.', '')}/",
    )  # fmt: skip


def _good_releases() -> list[schemas.PythonRelease]:
    # One release a week, like the real page: no field repeats on every row.
    return [_release(f"3.{minor}.0", date(2026, 12, 8) - timedelta(weeks=minor))
            for minor in range(schemas.PY_MIN_RELEASES)]  # fmt: skip


def test_python_release_invariants() -> None:
    good = _good_releases()
    assert schemas.check_python_releases(good) == []
    assert any("expected >=" in p for p in schemas.check_python_releases(good[:5]))
    assert any("not PEP 440" in p for p in schemas.check_python_releases([*good, _release("x")]))
    assert any("duplicate" in p for p in schemas.check_python_releases([*good, good[0]]))
    old = _release("0.9.0", date(1980, 1, 1))
    assert any("out of range" in p for p in schemas.check_python_releases([*good, old]))


def _gem(**changes) -> schemas.RubyGem:
    fields = {"name": "rails", "version": "8.1.4.1", "release_date": date(2026, 11, 4),
              "total_downloads": 833305295, "version_downloads": 9751644}  # fmt: skip
    return schemas.RubyGem(**{**fields, **changes})


def test_rubygems_invariants() -> None:
    assert schemas.check_rubygems([_gem()], gem="rails") == []
    assert schemas.check_rubygems([], gem="rails")
    assert schemas.check_rubygems([_gem(name="rack")], gem="rails")
    assert schemas.check_rubygems([_gem(version="latest")], gem="rails")
    assert schemas.check_rubygems([_gem(version_downloads=10**10)], gem="rails")
    assert schemas.check_rubygems([_gem(release_date=date(2001, 1, 1))], gem="rails")


def _paper(rank: int, **changes) -> schemas.ArxivPaper:
    fields = {
        "rank": rank,
        "arxiv_id": f"2612.{25000 + rank}",
        "title": f"Paper {rank}",
        "authors": [f"Author {rank}"],  # real listings never repeat one author list
        "primary_subject": "Artificial Intelligence (cs.AI)",
    }
    return schemas.ArxivPaper(**{**fields, **changes})  # fmt: skip


def test_arxiv_invariants() -> None:
    good = [_paper(rank) for rank in range(1, 26)]
    assert schemas.check_arxiv(good) == []
    assert schemas.check_arxiv(good[:3])
    assert schemas.check_arxiv([*good[:-1], _paper(25, arxiv_id="abs/123")])
    assert schemas.check_arxiv([*good[:-1], _paper(25, authors=[])])
    assert schemas.check_arxiv([*good[:-1], _paper(25, title=" ")])
    assert schemas.check_arxiv([*good[:-1], _paper(25, primary_subject="AI")])
    assert schemas.check_arxiv([*good[:-1], _paper(26)])  # ranks not 1..N


@pytest.mark.parametrize("target", ["python_releases", "rubygems", "arxiv"])
def test_new_targets_fail_loudly_on_an_unrelated_page(target: str) -> None:
    html = (FIXTURES / "hn" / "20261206-front.html").read_text(encoding="utf-8")
    from targets import evaluate

    assert not evaluate(TARGETS[target], html).ok


def test_release_dates_are_never_in_the_future() -> None:
    tomorrow = (datetime.now(UTC).date()).replace(year=datetime.now(UTC).year + 1)
    late = _release("3.99.0", tomorrow)
    good = _good_releases()
    assert any("out of range" in p for p in schemas.check_python_releases([*good, late]))
