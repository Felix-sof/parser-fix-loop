"""Hand the result to a human: a PR if the independent checks passed, else an issue.

    python -m loop.handoff --out-dir OUT [--dry-run]

Runs in its own workflow job, the only one with write permissions. It never executes
agent-written code: it applies the agent's patch (parsers/*.py only) as data, commits it
with the harness-made fixture, pushes a loop/* branch and opens a PR. It never merges.
Writes OUT/handoff.json.
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

BOT_NAME = "github-actions[bot]"
BOT_EMAIL = "41898282+github-actions[bot]@users.noreply.github.com"
LABELS = {
    "loop": ("0e8a16", "Opened by the parser-fix loop"),
    "needs-review": ("fbca04", "A human must review before merge"),
    "loop-failed": ("d93f0b", "The loop could not produce a verified fix"),
    "loop-budget-exceeded": ("b60205", "Monthly loop budget reached"),
    "demo": ("c5def5", "Forced demo run: the harness broke the page on purpose"),
}


def is_demo(out_dir: Path) -> bool:
    """Forced runs are demos and must never be mixed up with real detections."""
    return bool(_load(out_dir, "detect.json").get("forced_target"))


def _demo_labels(out_dir: Path) -> list[str]:
    return ["--label", "demo"] if is_demo(out_dir) else []


def _load(out_dir: Path, name: str) -> dict:
    path = out_dir / name
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def _sh(*cmd: str, dry_run: bool = False) -> str:
    print("+", " ".join(cmd))
    if dry_run:
        return ""
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", timeout=120)
    if proc.returncode != 0:
        raise RuntimeError(f"{cmd[0]} failed ({proc.returncode}): {proc.stderr.strip()}")
    return proc.stdout.strip()


def _fence(text: str, limit: int = 3000) -> str:
    text = (text or "(empty)")[-limit:].replace("```", "'''")
    return f"```\n{text}\n```"


PREVIEW_ROWS = 5


def _data_row(selfcheck: dict) -> list[str]:
    """The table row that points the reviewer at the data, when there is a preview."""
    data = selfcheck.get("preview")
    if not data:
        return []
    warnings = data.get("warnings") or []
    value = f"{len(warnings)}: check the data below by hand" if warnings else "none"
    return [f"| Data warnings | {value} |"]


def _data_section(selfcheck: dict) -> list[str]:
    """What the fixed parser reads from the new page. The tests say the data is legal; only
    a look at it says it is right (real-gem-2021 copied one count into another)."""
    data = selfcheck.get("preview")
    if not data:
        return []
    lines = ["", "### What the fixed parser reads from the new page"]
    if data.get("error"):
        return lines + ["The fixed parser failed on it:", _fence(data["error"])]
    count, rows = data.get("count", 0), data.get("rows") or []
    shown = f"; the first {PREVIEW_ROWS}:" if count > PREVIEW_ROWS else ":"
    lines += [
        "Output of the code under review: compare it with the page. "
        f"{count} item{'' if count == 1 else 's'}{shown}",
        _fence(json.dumps(rows[:PREVIEW_ROWS], indent=2, ensure_ascii=False)),
    ]
    if data.get("warnings"):
        lines += ["", "### Check by hand", *[f"- {w}" for w in data["warnings"]]]
    return lines


def _also_broken(detect: dict) -> list[str]:
    """Table rows naming the run's other broken targets, if any."""
    mine = detect.get("broken_target")
    others = [f"`{t}` (own fix job)" for t in detect.get("fix_targets", []) if t != mine]
    others += [f"`{t}` (deferred to the next run)" for t in detect.get("deferred", [])]
    return [f"| Also broken in this run | {', '.join(others)} |"] if others else []


def build_body(out_dir: Path, verified: bool) -> str:
    detect = _load(out_dir, "detect.json")
    case = _load(out_dir, "case.json")
    agent = _load(out_dir, "run_result.json")
    selfcheck = _load(out_dir, "selfcheck.json")
    guard = _load(out_dir, "guard.json")
    failure = (_load(out_dir, "failure.json").get("failures") or [{}])[0]
    run_url = (
        f"{os.environ.get('GITHUB_SERVER_URL', '')}/{os.environ.get('GITHUB_REPOSITORY', '')}"
        f"/actions/runs/{os.environ.get('GITHUB_RUN_ID', '')}"
    )
    cost = agent.get("cost_usd")
    equiv = agent.get("equivalent_cost_usd")
    tokens = (
        f"{agent['tokens_in']:,} in / {agent.get('tokens_out') or 0:,} out"
        if agent.get("tokens_in") is not None
        else "n/a"
    )
    duration = agent.get("duration_ms")
    lines = [
        "## Parser-fix loop: " + ("verified fix, needs review" if verified else "no verified fix"),
        "",
        "> Opened automatically. The loop never merges; a human decides.",
    ]
    if detect.get("forced_target"):
        lines += ["", "**Forced demo run:** the harness broke the page on purpose."]
    lines += [
        "",
        "| | |",
        "|---|---|",
        f"| Target | `{failure.get('target', '?')}` |",
        f"| Error | `{failure.get('error_type', '?')}` |",
        f"| Fixture added | `{case.get('fixture', 'n/a')}` |",
        f"| Variant / model | `{agent.get('variant', 'n/a')}` / `{agent.get('model', 'n/a')}` |",
        f"| Cost (actual) | {f'${cost:.4f}' if cost is not None else 'not measured'} |",
        f"| Equivalent paid cost | {f'${equiv:.4f}' if equiv is not None else 'n/a'} |",
        f"| Tokens | {tokens} |",
        f"| Turns | {agent.get('turns', 'n/a')} |",
        f"| Agent duration | {f'{duration / 1000:.0f} s' if duration else 'n/a'} |",
        f"| Agent end state | `{agent.get('subtype', 'n/a')}` |",
        f"| Independent re-test | {'PASS' if selfcheck.get('passed') else 'FAIL'} |",
        f"| Diff guard | {'PASS' if guard.get('passed') else 'FAIL'} |",
        f"| Run | {run_url} |",
        *_data_row(selfcheck),
        *_also_broken(detect),
        *_data_section(selfcheck),
        "",
        "### What the canary saw",
        _fence(failure.get("detail", "")),
        "",
        "### Agent's explanation (unverified claim; the checks above are what count)",
        _fence(agent.get("result_text", "")),
        "",
        "### Harness test run (tail)",
        _fence(selfcheck.get("pytest_tail", "")),
    ]
    reasons = selfcheck.get("reasons", []) + guard.get("violations", [])
    if reasons:
        lines += ["", "### Why it was not accepted", *[f"- {r}" for r in reasons]]
    return "\n".join(lines) + "\n"


def _ensure_labels(dry_run: bool) -> None:
    for name, (color, description) in LABELS.items():
        _sh(
            "gh",
            "label",
            "create",
            name,
            "--color",
            color,
            "--description",
            description,
            "--force",
            dry_run=dry_run,
        )


def open_pr(out_dir: Path, body: str, dry_run: bool) -> str:
    case = _load(out_dir, "case.json")
    day = datetime.now(UTC).strftime("%Y%m%d")
    kind = "demo" if is_demo(out_dir) else "fix"
    branch = f"loop/{kind}-{case['target']}-{day}"
    if not dry_run and _sh("git", "ls-remote", "--heads", "origin", branch):
        branch += f"-{os.environ.get('GITHUB_RUN_NUMBER', datetime.now(UTC).strftime('%H%M%S'))}"
    fixture = Path(case["fixture"])
    _sh("git", "switch", "-c", branch, dry_run=dry_run)
    if not dry_run:
        fixture.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(out_dir / "fixture.html", fixture)
    _sh("git", "apply", "--include=parsers/*.py", str(out_dir / "agent.patch"), dry_run=dry_run)
    _sh("git", "add", "parsers", str(fixture), dry_run=dry_run)
    _sh(
        "git",
        "-c",
        f"user.name={BOT_NAME}",
        "-c",
        f"user.email={BOT_EMAIL}",
        "commit",
        "-m",
        f"Fix {case['target']} parser for changed page markup\n\n"
        f"Adds the broken page as fixture {fixture.name} and the agent's parser change.\n"
        "Verified by the loop harness (offline suite + diff guard); needs human review.",
        dry_run=dry_run,
    )
    _sh("git", "push", "origin", branch, dry_run=dry_run)
    title = ("[demo] " if is_demo(out_dir) else "") + f"loop: fix {case['target']} parser ({day})"
    url = _sh(
        "gh",
        "pr",
        "create",
        "--base",
        "main",
        "--head",
        branch,
        "--title",
        title,
        "--body",
        body,
        "--label",
        "loop",
        "--label",
        "needs-review",
        *_demo_labels(out_dir),
        dry_run=dry_run,
    )
    # PRs opened with GITHUB_TOKEN do not trigger pull_request workflows; dispatch is allowed.
    for workflow in ("ci.yml", "guard.yml"):
        _sh("gh", "workflow", "run", workflow, "--ref", branch, dry_run=dry_run)
    return url


def open_issue(out_dir: Path, body: str, dry_run: bool) -> str:
    target = (_load(out_dir, "detect.json").get("broken_target")) or "unknown"
    title = ("[demo] " if is_demo(out_dir) else "") + (
        f"loop: could not fix {target} parser ({datetime.now(UTC):%Y-%m-%d})"
    )
    return _sh(
        "gh",
        "issue",
        "create",
        "--title",
        title,
        "--body",
        body,
        "--label",
        "loop-failed",
        *_demo_labels(out_dir),
        dry_run=dry_run,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)

    selfcheck = _load(args.out_dir, "selfcheck.json")
    guard = _load(args.out_dir, "guard.json")
    has_patch = (args.out_dir / "agent.patch").exists() and (args.out_dir / "fixture.html").exists()
    verified = bool(selfcheck.get("passed") and guard.get("passed") and has_patch)
    body = build_body(args.out_dir, verified)
    (args.out_dir / "handoff_body.md").write_text(body, encoding="utf-8")

    _ensure_labels(args.dry_run)
    result = {"ts": datetime.now(UTC).isoformat(timespec="seconds"), "demo": is_demo(args.out_dir)}
    if verified:
        result.update(outcome="pr_opened", pr_url=open_pr(args.out_dir, body, args.dry_run))
    else:
        result.update(
            outcome="issue_opened", issue_url=open_issue(args.out_dir, body, args.dry_run)
        )
    (args.out_dir / "handoff.json").write_text(json.dumps(result, indent=2) + "\n", "utf-8")
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
