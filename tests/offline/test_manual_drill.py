"""tools/manual_drill.py, run in a throwaway git repo built from the tracked files."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from evals import run_evals
from tools import manual_drill

ROOT = manual_drill.ROOT
needs_cases = pytest.mark.skipif(
    not run_evals.CASES_DIR.exists(), reason="eval cases are hidden inside eval workdirs"
)


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=repo, check=True, capture_output=True, text=True, encoding="utf-8"
    ).stdout.strip()


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    for rel in _git(ROOT, "ls-files").splitlines():
        if (ROOT / rel).is_file():
            (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / rel, tmp_path / rel)
    _git(tmp_path, "init", "-q", "-b", "main")
    _git(tmp_path, "config", "user.name", "drill-test")
    _git(tmp_path, "config", "user.email", "drill@localhost")
    _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "-qm", "base")
    yield tmp_path
    run_evals.remove_workdir(tmp_path)


def _breaking_case() -> dict:
    """An eval case whose fixture test fails with the current parser."""
    for case_dir in sorted(run_evals.CASES_DIR.iterdir()):
        meta = json.loads((case_dir / "meta.json").read_text(encoding="utf-8"))
        if meta["baseline_breaks"] in ("crash", "invariant") and not run_evals.is_stale(meta):
            return meta
    pytest.skip("no eval case breaks the current parser")


@needs_cases
def test_drill_start_then_done(repo: Path, monkeypatch, capsys) -> None:
    case = _breaking_case()
    branch = f"drill/{case['id']}"
    assert manual_drill.main([case["id"]], repo=repo) == 0
    out = capsys.readouterr().out
    assert f"parsers/{case['target']}.py" in out and "test_fixture_invariants" in out
    assert _git(repo, "branch", "--show-current") == branch
    assert _git(repo, "log", "-1", "--format=%s") == "harness: add failing fixture"
    assert _git(repo, "status", "--porcelain") == ""  # state lives in .git, not the tree

    # Suite still red: the clock keeps running, nothing is logged.
    monkeypatch.setattr(manual_drill, "run_suite", lambda repo: (False, "1 failed"))
    assert manual_drill.main(["--done"], repo=repo) == 1
    assert _git(repo, "branch", "--show-current") == branch
    assert not (repo / manual_drill.LOG).exists()

    # A human edit (stand-in) and a green suite: committed on the branch, back to main.
    parser = repo / "parsers" / f"{case['target']}.py"
    parser.write_text(parser.read_text(encoding="utf-8") + "\n# edited\n", encoding="utf-8")
    monkeypatch.setattr(manual_drill, "run_suite", lambda repo: (True, ""))
    assert manual_drill.main(["--done"], repo=repo) == 0
    assert _git(repo, "branch", "--show-current") == "main"
    assert _git(repo, "log", "-1", "--format=%s", branch) == f"drill: manual fix for {case['id']}"
    record = json.loads((repo / manual_drill.LOG).read_text(encoding="utf-8"))
    assert record["case"] == case["id"] and record["minutes"] >= 0
    assert record["files_changed"] == [f"parsers/{case['target']}.py"]
    assert record["oracle_match"] is False  # the stand-in edit fixes nothing, and it shows
    assert not manual_drill._state_path(repo).exists()


@needs_cases
def test_drill_refuses_a_dirty_tree_and_abort_cleans_up(repo: Path, capsys) -> None:
    case = _breaking_case()
    (repo / "README.md").write_text("dirty", encoding="utf-8")
    assert manual_drill.main([case["id"]], repo=repo) == 1
    assert "not clean" in capsys.readouterr().out
    _git(repo, "checkout", "--", "README.md")

    assert manual_drill.main([case["id"]], repo=repo) == 0
    assert manual_drill.main(["--abort"], repo=repo) == 0
    assert _git(repo, "branch", "--show-current") == "main"
    assert _git(repo, "branch", "--list", f"drill/{case['id']}") == ""
    assert not (repo / manual_drill.LOG).exists()
