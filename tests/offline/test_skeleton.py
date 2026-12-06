"""Smoke test: the package layout imports and the live marker is opt-in.

Keeps the offline suite non-empty (pytest exits 5 on zero tests, which fails CI).
"""

import importlib
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("package", ["parsers", "loop", "evals"])
def test_package_imports(package: str) -> None:
    assert importlib.import_module(package) is not None


def test_live_tests_are_opt_in() -> None:
    config = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    addopts = config["tool"]["pytest"]["ini_options"]["addopts"]
    assert "not live" in addopts
