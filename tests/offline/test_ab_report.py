"""The A/B report: written once both variants finished every real case, never before.

The A/B runs unattended for days on the free quota; when it is done, the evals workflow
opens one issue with this report, so nobody has to remember to look.
"""

from evals import ab_report

CASES = [
    {"id": "real-a", "difficulty": "real"},
    {"id": "real-b", "difficulty": "real"},
    {"id": "real-h", "difficulty": "real", "split": "holdout"},
]


def _rows(variant: str, passes: dict[str, list[bool]]) -> list[dict]:
    return [
        {"case": case, "variant": variant, "attempt": str(n), "passed": str(ok)}
        for case, results in passes.items()
        for n, ok in enumerate(results, start=1)
    ]


def _report(base: dict, cand: dict) -> str | None:
    rows = _rows("v1", base) + _rows("v2", cand)
    return ab_report.report(rows, CASES, baseline="v1", candidate="v2", repeat=2)


def test_no_report_until_both_variants_finished_every_run() -> None:
    done = {"real-a": [True, True], "real-b": [True, False], "real-h": [False, False]}
    assert _report(done, {**done, "real-h": [True]}) is None  # one run missing
    assert _report({**done, "real-b": [True]}, done) is None
    assert _report(done, done) is not None


def test_report_counts_dev_and_holdout_and_applies_the_rule() -> None:
    base = {"real-a": [True, True], "real-b": [False, False], "real-h": [False, False]}
    cand = {"real-a": [True, True], "real-b": [False, True], "real-h": [True, False]}
    text = _report(base, cand)
    assert "| v1 | 2/4 (50%), 15-85% | 0/2 (0%), 0-66% |" in text
    assert "| v2 | 3/4 (75%), 30-95% | 1/2 (50%), 9-91% |" in text
    assert "| real-h (held out) | 0/2 | 1/2 |" in text
    assert "Rule met: v2 is ahead on the held-out cases and not behind on the rest." in text
    assert "intervals overlap" in text  # small n: say it is within noise
    assert "Nothing changes automatically" in text


def test_rule_not_met_when_the_candidate_is_behind_on_dev() -> None:
    base = {"real-a": [True, True], "real-b": [True, True], "real-h": [False, False]}
    cand = {"real-a": [True, True], "real-b": [False, False], "real-h": [True, True]}
    assert "Rule not met" in _report(base, cand)


def test_rows_outside_the_ab_are_ignored() -> None:
    done = {"real-a": [True, True], "real-b": [True, True], "real-h": [True, True]}
    extra = _rows("v1", {"hn-synthetic": [True, True]}) + _rows("other", done)
    rows = _rows("v1", done) + _rows("v2", done) + extra
    text = ab_report.report(rows, CASES, baseline="v1", candidate="v2", repeat=2)
    assert "| v1 | 4/4 (100%)" in text
