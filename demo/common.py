"""Shared helpers for the recorded demo: the throwaway workspace and secret masking.

Everything runs in a clone under the temp folder. The real checkout is never edited, no
site is contacted, no model is called and nothing is written to GitHub.
"""

import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_NAMES = ("parser-fix-loop-demo", "parser-fix-loop-demo-2")
WORKSPACES = [Path(tempfile.gettempdir()) / name for name in _NAMES]
# `steps.py fallback` stages a second breakage and must not wipe the first one's results.
WORKSPACE = WORKSPACES["fallback" in sys.argv[1:]]
WORK = WORKSPACE / "work"  # the clone the loop runs in
OUT = WORKSPACE / "out"  # what the CI jobs call LOOP_OUT

SECRET_NAME = re.compile(r"KEY|TOKEN|SECRET|PASSWORD", re.IGNORECASE)
SECRET_VALUE = re.compile(
    r"AIza[\w-]{20,}|gh[pousr]_\w{20,}|github_pat_\w{20,}|sk-[\w-]{20,}|Bearer\s+[\w.-]{12,}"
)


def mask(text: str) -> str:
    """Hide key-shaped strings and the value of every secret-looking variable."""
    for name, value in os.environ.items():
        if SECRET_NAME.search(name) and len(value) >= 8:
            text = text.replace(value, "***")
    return SECRET_VALUE.sub("***", text)


def say(*lines: str) -> None:
    for line in lines or ("",):
        print(mask(line), flush=True)


def child_env() -> dict[str, str]:
    """The current environment without anything that looks like a secret."""
    env = {k: v for k, v in os.environ.items() if not SECRET_NAME.search(k)}
    return {**env, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}


def run(*args: str, cwd: Path = WORK, check: bool = False) -> subprocess.CompletedProcess:
    return subprocess.run(
        args, cwd=cwd, env=child_env(), capture_output=True, text=True, encoding="utf-8",
        timeout=900, check=check,
    )  # fmt: skip


def python(*args: str) -> subprocess.CompletedProcess:
    return run(sys.executable, *args)


def git(*args: str, cwd: Path = WORK) -> str:
    identity = ("-c", "user.name=demo", "-c", "user.email=demo@localhost")
    return run("git", *identity, *args, cwd=cwd, check=True).stdout


def remove_workspace(path: Path = WORKSPACE) -> bool:
    """Delete a workspace (git object files are read-only on Windows). True if it existed."""

    def make_writable_and_retry(func, target, _exc) -> None:
        os.chmod(target, stat.S_IWRITE)
        func(target)

    if not path.exists():
        return False
    shutil.rmtree(path, onexc=make_writable_and_retry)
    return True
