"""Canary status classification and failure artifacts, with fetch stubbed out."""

import json
from pathlib import Path

import pytest

import fetch
from loop import canary
from targets import TARGETS

HN_FIXTURE = Path(__file__).parent / "fixtures" / "hn" / "20261206-front.html"


def _stub_fetch(monkeypatch, result):
    def fake_fetch(target_name: str, url: str) -> str:
        if isinstance(result, Exception):
            raise result
        return result

    monkeypatch.setattr(canary, "fetch", fake_fetch)


def test_healthy_page(monkeypatch, tmp_path: Path) -> None:
    _stub_fetch(monkeypatch, HN_FIXTURE.read_text(encoding="utf-8"))
    result = canary.check_live(TARGETS["hn"], snapshot_dir=tmp_path)
    assert result.status == "healthy"
    assert result.item_count == 30
    assert not any(tmp_path.iterdir())


def test_broken_page_saves_snapshot_and_failure_json(monkeypatch, tmp_path: Path) -> None:
    broken = HN_FIXTURE.read_text(encoding="utf-8").replace('class="titleline"', 'class="tl"')
    _stub_fetch(monkeypatch, broken)
    result = canary.check_live(TARGETS["hn"], snapshot_dir=tmp_path / "snapshots")
    assert result.status == "broken"
    assert result.error_type == "ParseError"
    assert Path(result.snapshot).read_text(encoding="utf-8") == broken

    failure_file = tmp_path / "failure.json"
    canary.write_failure([result], failure_file)
    payload = json.loads(failure_file.read_text(encoding="utf-8"))
    assert payload["failures"][0]["target"] == "hn"
    assert payload["failures"][0]["snapshot"] == result.snapshot
    assert "lacks rank or title link" in payload["failures"][0]["detail"]


@pytest.mark.parametrize(
    ("error", "status"),
    [(fetch.Blocked("challenge"), "blocked"), (fetch.FetchError("timeout"), "fetch_error")],
)
def test_fetch_problems_are_not_parser_breakage(monkeypatch, tmp_path, error, status) -> None:
    _stub_fetch(monkeypatch, error)
    result = canary.check_live(TARGETS["hn"], snapshot_dir=tmp_path)
    assert result.status == status
    assert result.snapshot is None
    assert canary.write_failure([result], tmp_path / "failure.json") == []
    assert not (tmp_path / "failure.json").exists()
