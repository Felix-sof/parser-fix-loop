"""Turn a merged loop PR that a human corrected into a new eval case.

    uv run python -m evals.add_case_from_pr 42 [--force]

"Every human correction becomes a new eval case." The case is:
  broken.html          the page the loop added as a fixture in that PR (the real breakage)
  hidden_expected.json the output of the parser as finally MERGED (the human's version),
                       run on that page; a human reviewed it, so it is the oracle
  meta.json            source "pr#42", and how the pre-PR parser failed on the page

Without --force the PR must contain a parsers/ commit by someone other than the bot,
i.e. an actual human correction of the agent's fix.
"""

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path

from evals.build_cases import CASES_DIR

BOT_LOGINS = {"github-actions", "github-actions[bot]", "app/github-actions"}
ORACLE_SCRIPT = """
import json, sys
from targets import TARGETS
html = open(sys.argv[2], encoding="utf-8").read()
items = TARGETS[sys.argv[1]].parse(html)
print(json.dumps([m.model_dump(mode="json") for m in items], ensure_ascii=False))
"""


def _run(*cmd: str, cwd: Path | None = None) -> str:
    return subprocess.run(
        cmd, cwd=cwd, capture_output=True, text=True, encoding="utf-8", check=True, timeout=300
    ).stdout


def _parse_at(commit: str, target: str, page: Path) -> list | str:
    """Run the parser as it was at `commit` on `page`. Returns items, or the error text."""
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp) / "wt"
        _run("git", "worktree", "add", "--detach", str(work), commit)
        try:
            proc = subprocess.run(
                [sys.executable, "-c", ORACLE_SCRIPT, target, str(page)],
                cwd=work, capture_output=True, text=True, encoding="utf-8", timeout=120,
            )  # fmt: skip
            if proc.returncode != 0:
                return proc.stderr.strip().splitlines()[-1] if proc.stderr else "crashed"
            return json.loads(proc.stdout)
        finally:
            _run("git", "worktree", "remove", "--force", str(work))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("pr", type=int)
    parser.add_argument("--force", action="store_true", help="add even without a human commit")
    args = parser.parse_args(argv)

    pr = json.loads(_run("gh", "pr", "view", str(args.pr), "--json",
                         "state,mergeCommit,files,commits,url"))  # fmt: skip
    if pr["state"] != "MERGED":
        raise SystemExit(f"PR #{args.pr} is {pr['state']}, not merged")
    merge = pr["mergeCommit"]["oid"]
    human = [
        c for c in pr["commits"]
        if not {a.get("login") for a in c.get("authors", [])} & BOT_LOGINS
    ]  # fmt: skip
    if not human and not args.force:
        raise SystemExit("no human commit in this PR: nothing was corrected (use --force)")

    paths = [f["path"] for f in pr["files"]]
    fixtures = [p for p in paths if p.startswith("tests/offline/fixtures/") and p.endswith(".html")]
    if len(fixtures) != 1:
        raise SystemExit(f"expected one new fixture page in the PR, found {fixtures}")
    fixture = Path(fixtures[0])
    target = fixture.parent.name
    _run("git", "fetch", "-q", "origin", merge)
    page_html = _run("git", "show", f"{merge}:{fixture.as_posix()}")

    case_id = f"pr{args.pr}-{target}"
    out = CASES_DIR / case_id
    out.mkdir(parents=True, exist_ok=False)
    page = out / "broken.html"
    page.write_text(page_html, encoding="utf-8", newline="")

    final = _parse_at(merge, target, page)
    if isinstance(final, str):
        raise SystemExit(f"the merged parser fails on its own fixture: {final}")
    before = _parse_at(f"{merge}^1", target, page)
    (out / "hidden_expected.json").write_text(
        json.dumps(final, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    meta = {
        "id": case_id,
        "target": target,
        "mutation": "real-world change (loop PR)",
        "difficulty": "real",
        "injection": False,
        "source": f"pr#{args.pr} {pr['url']}",
        "human_commits": len(human),
        "baseline_breaks": "crash" if isinstance(before, str) else
                           ("silent" if before != final else "none"),
    }  # fmt: skip
    (out / "meta.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    print(f"added {out} ({meta['baseline_breaks']} before the fix)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
