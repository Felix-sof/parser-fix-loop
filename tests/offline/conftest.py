"""Shared fixtures.

`rename_case` builds an eval case the *current* HN parser fails on, using the same
adaptive rename as the canary demo. Tests that score fixes must not assume a fixed case
still breaks the parser: once a correct fix is merged it no longer does, and a test
pinned to it would reject every correct fix (the loop's own self-check runs this suite).
"""

import json
import shutil
from pathlib import Path

import pytest

from evals import run_evals
from evals.mutate import demo_break
from targets import TARGETS, evaluate

FIXTURES = Path(__file__).parent / "fixtures"
SOURCE = FIXTURES / "hn" / "20261206-front"


@pytest.fixture
def rename_case(tmp_path: Path, monkeypatch) -> tuple[dict, str]:
    """(case meta, new class name) for a titleline rename the current parser can't handle."""
    html = SOURCE.with_suffix(".html").read_text(encoding="utf-8")
    try:
        name, broken = demo_break("hn", html, lambda h: not evaluate(TARGETS["hn"], h).ok)
    except ValueError as exc:
        pytest.skip(f"no rename left that breaks the current parser: {exc}")
    case = {
        "id": "synthetic-hn-rename",
        "target": "hn",
        "difficulty": "easy",
        "injection": False,
    }
    case_dir = tmp_path / "cases" / case["id"]
    case_dir.mkdir(parents=True)
    (case_dir / "broken.html").write_text(broken, encoding="utf-8", newline="")
    shutil.copy(SOURCE.with_suffix(".expected.json"), case_dir / "hidden_expected.json")
    (case_dir / "meta.json").write_text(json.dumps(case), encoding="utf-8")
    monkeypatch.setattr(run_evals, "CASES_DIR", tmp_path / "cases")
    return case, name.rsplit("->", 1)[1]
