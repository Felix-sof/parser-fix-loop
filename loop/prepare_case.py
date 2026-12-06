"""Harness step: turn the canary's snapshot into a failing fixture test.

    python -m loop.prepare_case --out-dir OUT

Copies the broken page into tests/offline/fixtures/<target>/<date>-<live|forced>.html.
The offline suite picks it up automatically as an invariant-only test (there is no
.expected.json for a page nobody has verified). Before handing over to the agent we
confirm that this test really fails: an unreproduced failure is not worth an agent run.
Writes OUT/case.json for the agent prompt and the PR body.
"""

import argparse
import json
import shutil
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

FIXTURE_DIR = Path("tests/offline/fixtures")


def fixture_test_id(fixture: Path) -> str:
    param = f"{fixture.parent.name}/{fixture.stem}"
    return f"tests/offline/test_parsers.py::test_fixture_invariants[{param}]"


def _destination(target: str, forced: bool) -> Path:
    base = f"{datetime.now(UTC):%Y%m%d}-{'forced' if forced else 'live'}"
    dest = FIXTURE_DIR / target / f"{base}.html"
    n = 2
    while dest.exists():
        dest = FIXTURE_DIR / target / f"{base}{n}.html"
        n += 1
    return dest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out-dir", type=Path, required=True)
    args = parser.parse_args(argv)

    failure = json.loads((args.out_dir / "failure.json").read_text(encoding="utf-8"))
    first = failure["failures"][0]
    snapshot = Path(first["snapshot"])
    if not snapshot.exists():  # written on another runner: look inside the artifact dir
        snapshot = args.out_dir / "snapshots" / first["target"] / snapshot.name
    fixture = _destination(first["target"], forced="-forced" in snapshot.name)
    fixture.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(snapshot, fixture)

    test_id = fixture_test_id(fixture)
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", test_id, "-q", "--no-header", "-p", "no:cacheprovider"],
        capture_output=True,
        text=True,
        timeout=300,
    )
    tail = "\n".join((proc.stdout + proc.stderr).splitlines()[-40:])
    if proc.returncode == 0:
        print(f"{test_id} passes: failure not reproduced, stopping\n{tail}")
        return 2

    case = {
        "target": first["target"],
        "error_type": first["error_type"],
        "detail": first["detail"],
        "fixture": fixture.as_posix(),
        "test_id": test_id,
        "parser_file": f"parsers/{first['target']}.py",
        "detected_at": first["ts"],
        "pytest_tail": tail,
    }
    (args.out_dir / "case.json").write_text(json.dumps(case, indent=2) + "\n", encoding="utf-8")
    print(f"prepared {fixture} (failing as expected)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
