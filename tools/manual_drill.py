"""Manual drill: fix an eval case by hand, on a branch, against the clock.

    uv run python -m tools.manual_drill hn-rename-titleline   # start
    uv run python -m tools.manual_drill --done                # stop the clock
    uv run python -m tools.manual_drill --abort               # give up, back to main

Start (needs a clean working tree): creates branch drill/<case> from main, adds the
case's broken page as the failing fixture exactly like the harness does
(tests/offline/fixtures/<target>/<YYYYMMDD>-live.html, committed as "harness: add
failing fixture"), checks that its test fails, prints the failing test and the parser
file to open, and records the start time in .git/manual_drill.json (never committed).

--done runs the offline suite. If it fails, the clock keeps running. If it passes, the
fix is committed on the drill branch, the tool switches back to main and appends the
elapsed minutes to runs/manual_fixes.jsonl. It also records whether the parser's output
now matches the case's hidden oracle (information only; it doesn't gate --done).

The minutes are the "manual fix time" in LOOP_CARD.md's hours-saved estimate. Fix
without AI help and without opening evals/cases/, or the number means nothing.
This tool never edits a parser.
"""

import argparse
import json
import shutil
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

from evals.run_evals import ORACLE_SCRIPT
from loop.prepare_case import fixture_test_id

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = Path("tests/offline/fixtures")
LOG = Path("runs/manual_fixes.jsonl")
TIMEOUT_S = 600


def _git(repo: Path, *args: str, check: bool = True) -> str:
    proc = subprocess.run(
        ["git", *args], cwd=repo, capture_output=True, text=True, encoding="utf-8",
        timeout=120, check=check,
    )  # fmt: skip
    return proc.stdout.strip()


def _pytest(repo: Path, *args: str) -> tuple[bool, str]:
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", *args, "-q", "-rfE", "-p", "no:cacheprovider"],
        cwd=repo, capture_output=True, text=True, encoding="utf-8", timeout=TIMEOUT_S,
    )  # fmt: skip
    return proc.returncode == 0, "\n".join((proc.stdout + proc.stderr).splitlines()[-15:])


def run_suite(repo: Path) -> tuple[bool, str]:
    return _pytest(repo, "tests/offline")


def _state_path(repo: Path) -> Path:
    return repo / _git(repo, "rev-parse", "--git-dir") / "manual_drill.json"


def _fixture_path(repo: Path, target: str) -> Path:
    """Same naming as loop/prepare_case.py: <date>-live.html, then -live2, -live3..."""
    base = f"{datetime.now(UTC):%Y%m%d}-live"
    dest, n = FIXTURES / target / f"{base}.html", 2
    while (repo / dest).exists():
        dest, n = FIXTURES / target / f"{base}{n}.html", n + 1
    return dest


def start(repo: Path, case_id: str) -> int:
    if _git(repo, "status", "--porcelain"):
        print("working tree is not clean; commit or stash first")
        return 1
    if _state_path(repo).exists():
        print("a drill is already running; finish it with --done or --abort")
        return 1
    case_dir = repo / "evals" / "cases" / case_id
    if not (case_dir / "meta.json").exists():
        print(f"no eval case {case_id!r} in evals/cases/")
        return 1
    meta = json.loads((case_dir / "meta.json").read_text(encoding="utf-8"))
    branch = f"drill/{case_id}"
    if _git(repo, "branch", "--list", branch):
        print(f"branch {branch} exists; delete it first: git branch -D {branch}")
        return 1

    _git(repo, "switch", "-q", "-c", branch, "main")
    fixture = _fixture_path(repo, meta["target"])
    (repo / fixture).parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(case_dir / "broken.html", repo / fixture)
    _git(repo, "add", fixture.as_posix())
    _git(repo, "-c", "user.name=loop-harness", "-c", "user.email=harness@localhost",
         "commit", "-qm", "harness: add failing fixture")  # fmt: skip
    test_id = fixture_test_id(fixture)
    passed, tail = _pytest(repo, test_id)
    if passed:
        _git(repo, "switch", "-q", "main")
        _git(repo, "branch", "-q", "-D", branch)
        print(f"{test_id} already passes: the current parser handles {case_id}. Nothing to time.")
        return 1

    state = {
        "case": case_id,
        "target": meta["target"],
        "branch": branch,
        "fixture": fixture.as_posix(),
        "test_id": test_id,
        "parser_file": f"parsers/{meta['target']}.py",
        "started_at": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    _state_path(repo).write_text(json.dumps(state, indent=2), encoding="utf-8")
    print(f"\nDrill started on branch {branch} at {state['started_at']} (clock running).")
    print(f"Open:          {state['parser_file']}")
    print(f'Failing test:  uv run pytest "{test_id}"')
    print(f"Broken page:   {state['fixture']}")
    print(f"\nFailure now:\n{tail}\n")
    print("When the suite passes: uv run python -m tools.manual_drill --done")
    return 0


def _oracle_match(repo: Path, state: dict) -> bool | None:
    expected = repo / "evals" / "cases" / state["case"] / "hidden_expected.json"
    proc = subprocess.run(
        [sys.executable, "-c", ORACLE_SCRIPT, state["target"], state["fixture"], str(expected)],
        cwd=repo, capture_output=True, text=True, encoding="utf-8", timeout=120,
    )  # fmt: skip
    try:
        return bool(json.loads(proc.stdout.strip().splitlines()[-1])["match"])
    except (json.JSONDecodeError, IndexError, KeyError):
        return None


def done(repo: Path) -> int:
    path = _state_path(repo)
    if not path.exists():
        print("no drill running")
        return 1
    state = json.loads(path.read_text(encoding="utf-8"))
    if _git(repo, "branch", "--show-current") != state["branch"]:
        print(f"switch back to {state['branch']} first")
        return 1
    passed, tail = run_suite(repo)
    if not passed:
        print(f"suite still fails; the clock keeps running.\n{tail}")
        return 1

    finished = datetime.now(UTC)
    minutes = (finished - datetime.fromisoformat(state["started_at"])).total_seconds() / 60
    oracle = _oracle_match(repo, state)
    _git(repo, "add", "-A")
    changed = _git(repo, "diff", "--cached", "--name-only").splitlines()
    if changed:
        _git(repo, "commit", "-qm", f"drill: manual fix for {state['case']}")
    commit = _git(repo, "rev-parse", "--short", "HEAD")
    _git(repo, "switch", "-q", "main")

    record = {
        "case": state["case"],
        "target": state["target"],
        "branch": state["branch"],
        "commit": commit,
        "started_at": state["started_at"],
        "finished_at": finished.isoformat(timespec="seconds"),
        "minutes": round(minutes, 1),
        "files_changed": sorted(changed),
        "oracle_match": oracle,
    }
    log = repo / LOG
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(record, sort_keys=True) + "\n")
    path.unlink()
    print(f"Done: {state['case']} in {record['minutes']} min (oracle match: {oracle}).")
    print(f"Fix kept on {state['branch']} ({commit}); back on main. Logged to {LOG}.")
    return 0


def abort(repo: Path) -> int:
    path = _state_path(repo)
    if not path.exists():
        print("no drill running")
        return 1
    state = json.loads(path.read_text(encoding="utf-8"))
    _git(repo, "reset", "-q", "--hard")
    _git(repo, "switch", "-q", "main")
    _git(repo, "branch", "-q", "-D", state["branch"])
    path.unlink()
    print(f"Drill {state['case']} aborted; nothing logged.")
    return 0


def main(argv: list[str] | None = None, repo: Path = ROOT) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("case", nargs="?", help="eval case id, e.g. hn-rename-titleline")
    parser.add_argument("--done", action="store_true", help="run the suite, log the time")
    parser.add_argument("--abort", action="store_true", help="drop the drill, log nothing")
    args = parser.parse_args(argv)
    if args.done:
        return done(repo)
    if args.abort:
        return abort(repo)
    if not args.case:
        parser.error("give a case id, --done or --abort")
    return start(repo, args.case)


if __name__ == "__main__":
    sys.exit(main())
