"""Stage "the site changed, the parser broke" from a recorded Hacker News page.

    uv run python demo/break_parser.py [--mode rename|format]

The page breaks, not our code: the saved page gets a markup change from evals/mutate.py
and parsers/hn.py can no longer read it. Same page, same change, every time.
  rename  the class `titleline` becomes `storyline` (the no-model step can fix this)
  format  "546 points" becomes "Points: 546" (it cannot; the loop would call the model)
Undo with demo/restore_parser.py.
"""

import argparse
import json
import sys
from datetime import UTC, datetime

from common import OUT, ROOT, WORK, git, python, remove_workspace, say

MODES = {"rename": "hn-rename-titleline", "format": "hn-points-format"}
CHANGE = {
    "rename": 'class="titleline"  ->  class="storyline"',
    "format": '"546 points"  ->  "Points: 546"',
}


def stage(mode: str) -> dict:
    """Clone the repo, break the page, let the harness add it as a failing test."""
    sys.path.insert(0, str(ROOT))
    from evals.mutate import CASES
    from targets import TARGETS, evaluate

    _, target, stem, _, _, _, mutate = next(c for c in CASES if c[0] == MODES[mode])
    page = (ROOT / f"tests/offline/fixtures/{target}/{stem}.html").read_text("utf-8")
    if not evaluate(TARGETS[target], page).ok:
        raise SystemExit("the parser already fails on the original page: fix that first")
    broken = mutate(page)
    verdict = evaluate(TARGETS[target], broken)
    if verdict.ok:
        raise SystemExit("the parser already handles this change: nothing to show")

    remove_workspace()
    OUT.mkdir(parents=True)
    git("clone", "-q", str(ROOT), str(WORK), cwd=ROOT)
    # As in the evals: the hidden answers are not in the copy the fix is made in.
    git("rm", "-rq", "evals/cases")
    git("commit", "-qm", "demo: hide the eval answers")

    now = datetime.now(UTC)
    snapshot = OUT / "snapshots" / target / f"{now:%Y%m%dT%H%M%SZ}-forced.html"
    snapshot.parent.mkdir(parents=True)
    snapshot.write_text(broken, encoding="utf-8", newline="")
    failure = {
        "target": target,
        "ts": now.isoformat(timespec="seconds"),
        "error_type": verdict.error_type,
        "detail": verdict.detail,
        "snapshot": snapshot.as_posix(),
    }
    (OUT / "failure.json").write_text(json.dumps({"failures": [failure]}), encoding="utf-8")
    proc = python("-m", "loop.prepare_case", "--out-dir", str(OUT))
    if proc.returncode != 0:
        raise SystemExit(f"prepare_case failed:\n{proc.stdout}{proc.stderr}")
    git("add", "-A")
    git("commit", "-qm", "harness: add failing fixture")
    return json.loads((OUT / "case.json").read_text("utf-8"))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--mode", choices=sorted(MODES), default="rename")
    mode = parser.parse_args().mode
    case = stage(mode)
    say(
        "Kayıtlı Hacker News sayfası değiştirildi (canlı siteye bağlanılmadı):",
        f"  {CHANGE[mode]}",
        f"  Parser hatası: {case['error_type']}",
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
