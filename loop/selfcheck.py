"""Independent re-check after the agent: never trust the agent's "tests pass".

    python -m loop.selfcheck --out-dir OUT

Runs ruff on parsers/ and the full offline suite, then reads the JUnit XML report rather
than trusting the exit code alone: a parser that calls os._exit(0) on import would exit
"green" without writing a report. Passes only if tests ran, none failed or errored, and
the new fixture's test (from OUT/case.json) is among those that passed.
Also records what the fixed parser reads from the new fixture, with soft warnings, for
the PR body (loop/preview.py). That preview is advice for the reviewer; it never makes a
pass.
Writes OUT/selfcheck.json.
"""

import argparse
import json
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

from loop import preview


def _run(cmd: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", timeout=600)


def _tail(proc: subprocess.CompletedProcess, lines: int = 40) -> str:
    return "\n".join((proc.stdout + proc.stderr).splitlines()[-lines:])


def junit_summary(path: Path) -> dict:
    if not path.exists():
        return {"tests": 0, "failures": 0, "errors": 0, "passed_ids": [], "report": False}
    root = ET.parse(path).getroot()
    suites = [root] if root.tag == "testsuite" else list(root.iter("testsuite"))
    passed_ids = []
    for case in root.iter("testcase"):
        if not any(child.tag in ("failure", "error", "skipped") for child in case):
            passed_ids.append(case.get("name", ""))
    return {
        "tests": sum(int(s.get("tests", 0)) for s in suites),
        "failures": sum(int(s.get("failures", 0)) for s in suites),
        "errors": sum(int(s.get("errors", 0)) for s in suites),
        "passed_ids": passed_ids,
        "report": True,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out-dir", type=Path, required=True)
    args = parser.parse_args(argv)
    case = json.loads((args.out_dir / "case.json").read_text(encoding="utf-8"))
    junit = args.out_dir / "junit.xml"
    junit.unlink(missing_ok=True)

    ruff = _run([sys.executable, "-m", "ruff", "check", "parsers"])
    tests = _run(
        [
            sys.executable,
            "-m",
            "pytest",
            "tests/offline",
            "-q",
            "-p",
            "no:cacheprovider",
            f"--junitxml={junit}",
        ]
    )
    summary = junit_summary(junit)
    new_test = case["test_id"].split("::", 1)[1]  # e.g. test_fixture_invariants[hn/2026...]
    reasons = []
    if ruff.returncode != 0:
        reasons.append("ruff failed on parsers/")
    if tests.returncode != 0:
        reasons.append(f"pytest exit code {tests.returncode}")
    if not summary["report"] or summary["tests"] == 0:
        reasons.append("no JUnit report or zero tests: results cannot be trusted")
    if summary["failures"] or summary["errors"]:
        reasons.append(f"{summary['failures']} failures, {summary['errors']} errors")
    if new_test not in summary["passed_ids"]:
        reasons.append(f"new fixture test did not pass: {new_test}")

    result = {
        "passed": not reasons,
        "reasons": reasons,
        "tests": summary["tests"],
        "failures": summary["failures"],
        "errors": summary["errors"],
        "pytest_tail": _tail(tests),
        "ruff_tail": _tail(ruff, 20),
        "preview": preview.preview(case["target"], Path(case["fixture"])),
    }
    (args.out_dir / "selfcheck.json").write_text(json.dumps(result, indent=2) + "\n", "utf-8")
    print("selfcheck:", "PASS" if result["passed"] else "FAIL", *reasons, sep="\n  ")
    print(result["pytest_tail"])
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
