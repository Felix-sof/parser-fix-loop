"""Real-world eval cases: archived pages from the sites' own past redesigns.

Each case is a Wayback Machine snapshot of a target page in a layout the site really
shipped. The current parser fails on it, and the hidden oracle comes from a reference
extractor written for that layout (evals/oracles/, hidden from the agent like the cases).
"""

import json
from pathlib import Path

import pytest

from evals import run_evals
from targets import TARGETS, evaluate

ROOT = Path(__file__).resolve().parents[2]
CASES_DIR = ROOT / "evals" / "cases"
ORACLES = ROOT / "evals" / "oracles"
needs_oracles = pytest.mark.skipif(
    not (ORACLES / "real_cases.py").exists() or not CASES_DIR.exists(),
    reason="eval cases and oracles are hidden inside eval workdirs",
)


def test_oracles_are_hidden_from_the_agent() -> None:
    assert "evals/oracles/" in run_evals.HIDDEN
    assert "evals/cases/" in run_evals.HIDDEN


def _real_case_dirs() -> list[Path]:
    from evals.oracles.real_cases import SNAPSHOTS

    return [CASES_DIR / snap.case_id for snap in SNAPSHOTS]


@needs_oracles
def test_there_are_real_cases_for_every_target() -> None:
    from evals.oracles.real_cases import SNAPSHOTS

    assert len(SNAPSHOTS) >= 8
    assert {snap.target for snap in SNAPSHOTS} == set(TARGETS)
    assert len({snap.case_id for snap in SNAPSHOTS}) == len(SNAPSHOTS)


@needs_oracles
def test_each_real_case_is_complete_and_points_at_its_archive_copy() -> None:
    for case_dir in _real_case_dirs():
        meta = json.loads((case_dir / "meta.json").read_text(encoding="utf-8"))
        assert meta["id"] == case_dir.name
        assert meta["difficulty"] == "real"
        assert meta["injection"] is False
        assert meta["source"].startswith("wayback:https://web.archive.org/web/")
        assert meta["baseline_breaks"] in ("crash", "invariant", "silent")
        assert (case_dir / "broken.html").stat().st_size > 5000


@needs_oracles
def test_the_oracle_is_a_fixable_answer_and_the_current_parser_misses_it() -> None:
    """The oracle passes the target's invariants (a correct fix can pass the suite),
    and the current parser does not produce it (the case measures something)."""
    for case_dir in _real_case_dirs():
        meta = json.loads((case_dir / "meta.json").read_text(encoding="utf-8"))
        target = TARGETS[meta["target"]]
        expected = json.loads((case_dir / "hidden_expected.json").read_text(encoding="utf-8"))
        from evals.oracles.real_cases import MODELS

        items = [MODELS[meta["target"]].model_validate(row) for row in expected]
        assert target.check(items) == [], case_dir.name
        html = (case_dir / "broken.html").read_text(encoding="utf-8")
        verdict = evaluate(target, html)
        if verdict.ok:
            actual = [m.model_dump(mode="json") for m in target.parse(html)]
            assert actual != expected, f"{case_dir.name}: current parser already handles it"


@needs_oracles
def test_reference_extractors_reproduce_the_committed_oracles() -> None:
    from evals.oracles.real_cases import SNAPSHOTS, extract

    for snap in SNAPSHOTS:
        case_dir = CASES_DIR / snap.case_id
        html = (case_dir / "broken.html").read_text(encoding="utf-8")
        expected = json.loads((case_dir / "hidden_expected.json").read_text(encoding="utf-8"))
        assert extract(snap, html) == expected, snap.case_id


# Values read by hand off the archived pages, so the reference extractors are checked
# against something other than themselves.
SPOT_CHECKS = {
    "real-hn-2016": (0, {"id": 11807450, "rank": 1, "title": "Moving Forward on Basic Income",
                         "url": "http://blog.ycombinator.com/moving-forward-on-basic-income",
                         "points": 870, "author": "dwaxe", "comments": 994}),
    "real-hn-2021": (0, {"id": 27347818, "rank": 1,
                         "title": "Sodium rutin extends lifespan and health span in mice by 10%",
                         "url": "https://pubmed.ncbi.nlm.nih.gov/33555034/",
                         "points": 97, "author": "ve55", "comments": 57}),
    "real-hn-2022": (0, {"id": 31575765, "rank": 1,
                         "title": "Framework laptop water damage repair attempt using "
                                  "partial schematic [video]",
                         "url": "https://www.youtube.com/watch?v=ijRUsxdaLK4",
                         "points": 47, "author": "CaliforniaKarl", "comments": 10}),
    "real-gh-2020": (0, {"rank": 1, "full_name": "dabeaz-course/practical-python",
                         "description": "Practical Python Programming (course by @dabeaz)",
                         "language": "Python"}),
    "real-pypi-2019": (0, {"name": "httpx", "version": "0.9.4",
                           "summary": "The next generation HTTP client.",
                           "release_date": "2019-12-13T10:45:04Z"}),
    "real-py-2018": (0, {"version": "2.7.15", "release_date": "2018-05-01",
                         "url": "https://www.python.org/downloads/release/python-2715/"}),
    "real-gem-2021": (0, {"name": "rails", "version": "6.1.3.2", "release_date": "2021-05-05",
                          "total_downloads": 287115903, "version_downloads": 1327522}),
    "real-arxiv-2018": (0, {"rank": 1, "arxiv_id": "1805.12565",
                            "title": "Approximate Knowledge Compilation by Online Collapsed "
                                     "Importance Sampling",
                            "authors": ["Tal Friedman", "Guy Van den Broeck"]}),
    "real-arxiv-2021": (0, {"rank": 1, "arxiv_id": "2106.02003",
                            "title": "Individual vs. Joint Perception: a Pragmatic Model of "
                                     "Pointing as Communicative Smithian Helping"}),
    "real-pypi-2023": (0, {"name": "httpx", "version": "0.24.1",
                           "summary": "The next generation HTTP client.",
                           "release_date": "2023-05-19T00:50:54Z"}),
}  # fmt: skip


@needs_oracles
@pytest.mark.parametrize("case_id", sorted(SPOT_CHECKS))
def test_oracle_matches_values_read_by_hand(case_id: str) -> None:
    index, fields = SPOT_CHECKS[case_id]
    expected = json.loads((CASES_DIR / case_id / "hidden_expected.json").read_text("utf-8"))
    item = expected[index]
    assert {key: item[key] for key in fields} == fields
