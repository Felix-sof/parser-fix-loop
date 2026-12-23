"""What the fixed parser reads from a page, for the human reviewer and the evals.

    preview("rubygems", Path("tests/offline/fixtures/rubygems/20261216-rails.html"))

The parser is code under review, so it runs in a subprocess, like the tests. The result
is advice only and never makes a run pass: the rows come from that code, which could
print anything. The verdict stays with the tests, the guard and a human.
"""

import json
import subprocess
import sys
from pathlib import Path

import schemas

SCRIPT = """
import json, sys
from targets import TARGETS
html = open(sys.argv[2], encoding="utf-8").read()
try:
    rows = [m.model_dump(mode="json") for m in TARGETS[sys.argv[1]].parse(html)]
except Exception as exc:
    print(json.dumps({"rows": [], "error": f"{type(exc).__name__}: {exc}"}))
else:
    print(json.dumps({"rows": rows, "error": ""}))
"""


def preview(target: str, page: Path, cwd: Path | None = None, timeout: int = 120) -> dict:
    """{"count", "rows", "warnings", "error"} for `page` parsed by the parser in `cwd`."""
    try:
        proc = subprocess.run(
            [sys.executable, "-c", SCRIPT, target, str(page)],
            cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=timeout,
        )  # fmt: skip
        out = json.loads(proc.stdout.strip().splitlines()[-1])
    except subprocess.TimeoutExpired:
        out = {"error": f"parsing took over {timeout} s"}
    except (json.JSONDecodeError, IndexError):
        out = {"error": (proc.stderr or "no output").strip()[-300:]}
    if not isinstance(out, dict):
        out = {"error": "unexpected output"}
    rows = out.get("rows") if isinstance(out.get("rows"), list) else []
    rows = [row for row in rows if isinstance(row, dict)]
    return {
        "count": len(rows),
        "rows": rows,
        "warnings": schemas.suspicions(target, rows),
        "error": str(out.get("error") or "")[:300],
    }
