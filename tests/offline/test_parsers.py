"""Every fixture must satisfy its target's invariants; fixtures with an .expected.json
must also match it exactly.

New fixtures are picked up automatically: dropping `fixtures/<target>/<name>.html` into
place adds an invariant test for it (that is how the loop adds a broken snapshot).
"""

import json
from pathlib import Path

import pytest

from targets import TARGETS, evaluate

FIXTURE_DIR = Path(__file__).parent / "fixtures"
FIXTURES = sorted(FIXTURE_DIR.glob("*/*.html"))
WITH_EXPECTED = [p for p in FIXTURES if p.with_suffix(".expected.json").exists()]


def _id(path: Path) -> str:
    return f"{path.parent.name}/{path.stem}"


def test_every_target_has_an_oracle_fixture() -> None:
    for name in TARGETS:
        assert len([p for p in WITH_EXPECTED if p.parent.name == name]) >= 1, name
    assert {p.parent.name for p in FIXTURES} <= set(TARGETS), "fixture folder for unknown target"


@pytest.mark.parametrize("html_path", FIXTURES, ids=_id)
def test_fixture_invariants(html_path: Path) -> None:
    target = TARGETS[html_path.parent.name]
    verdict = evaluate(target, html_path.read_text(encoding="utf-8"))
    assert verdict.ok, f"{verdict.error_type}:\n{verdict.detail}"


@pytest.mark.parametrize("html_path", WITH_EXPECTED, ids=_id)
def test_fixture_exact_match(html_path: Path) -> None:
    target = TARGETS[html_path.parent.name]
    expected = json.loads(html_path.with_suffix(".expected.json").read_text(encoding="utf-8"))
    actual = [item.model_dump(mode="json") for item in target.parse(html_path.read_text("utf-8"))]
    assert actual == expected
