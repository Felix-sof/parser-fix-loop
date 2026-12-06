"""The ledger report keeps demo runs out of the real numbers."""

from loop.report import summarize

ROWS = [
    {"ts": "2026-12-07T05:17:00+00:00", "status": "blocked", "outcome": "blocked",
     "statuses": {"hn": "healthy", "gh_trending": "healthy", "pypi": "blocked"}},
    {"ts": "2026-12-07T11:17:00+00:00", "status": "broken", "outcome": "pr_opened",
     "cost_usd": 0.40, "pr_url": "u1", "detect_to_handoff_s": 300,
     "statuses": {"hn": "broken", "gh_trending": "healthy", "pypi": "healthy"}},
    {"ts": "2026-12-07T12:00:00+00:00", "status": "broken", "outcome": "pr_opened",
     "demo": True, "target": "hn", "variant": "claude-code-sonnet", "cost_usd": 9.99,
     "turns": 7, "pr_url": "u2", "detect_to_handoff_s": 600,
     "statuses": {"hn": "broken"}},
]  # fmt: skip


def test_demo_runs_do_not_count_as_detections_or_cost() -> None:
    text = summarize(ROWS)
    assert "| Runs | 2 |" in text
    assert "| Runs where no parser broke | 1 |" in text
    assert "| Detections (a parser really broke) | 1 |" in text
    assert "| PRs opened | 1 |" in text
    assert "| Total model cost | $0.4000 |" in text
    assert "| Median time detection -> PR | 5.0 min |" in text
    assert "| Target checks blocked by the site (no agent run) | 1 of 6 |" in text
    assert "## Demo runs" in text and "$9.9900" in text


def test_merged_check_is_explicit() -> None:
    assert "| PRs merged | not checked |" in summarize(ROWS)
    assert "| PRs merged | 1 |" in summarize(ROWS, merged_check=lambda url: url == "u1")


def test_empty_ledger_says_not_measured() -> None:
    text = summarize([])
    assert "not measured yet" in text
    assert "| Runs | 0 |" in text
