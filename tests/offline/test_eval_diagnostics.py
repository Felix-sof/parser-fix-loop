"""A failed eval run says which fields were wrong, so a silent wrong fix can be diagnosed."""

import json
import subprocess
import sys
from pathlib import Path

from evals import run_evals
from targets import TARGETS

FIXTURE = Path(__file__).parent / "fixtures" / "gh_trending" / "20261206-daily.html"


def _oracle(tmp_path: Path, expected: list[dict]) -> dict:
    expected_file = tmp_path / "expected.json"
    expected_file.write_text(json.dumps(expected), encoding="utf-8")
    proc = subprocess.run(
        [sys.executable, "-c", run_evals.ORACLE_SCRIPT, "gh_trending", str(FIXTURE),
         str(expected_file)],
        cwd=run_evals.ROOT, capture_output=True, text=True, encoding="utf-8", timeout=120,
    )  # fmt: skip
    return json.loads(proc.stdout.strip().splitlines()[-1])


def _parsed() -> list[dict]:
    html = FIXTURE.read_text(encoding="utf-8")
    return [m.model_dump(mode="json") for m in TARGETS["gh_trending"].parse(html)]


def test_oracle_names_the_fields_that_differ(tmp_path) -> None:
    expected = _parsed()
    for item in expected:
        item["forks"] += 1
    expected[0]["stars"] += 1
    result = _oracle(tmp_path, expected)
    assert result["match"] is False
    assert result["why"] == f"{len(expected)} items differ (fields: forks, stars), " + (
        f"{len(expected)} vs {len(expected)} items"
    )


def test_oracle_match_has_no_explanation(tmp_path) -> None:
    assert _oracle(tmp_path, _parsed()) == {"match": True, "why": ""}
