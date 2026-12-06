"""Diff guard: the agent may change parser code and nothing else.

    python -m loop.guard --patch agent.patch [--snapshot page.html]   # loop: agent's diff
    python -m loop.guard --base origin/main                           # PR: whole branch

Rules:
  * agent mode: every changed file is parsers/<name>.py (no deletes, no binaries)
  * PR mode: the same, plus new fixture pages the harness added (never modified ones)
  * at most --max-lines changed lines of parser code, and at least one
  * no added line imports OS/network/process modules or calls open/eval/exec/__import__
  * no added string literal of 25+ characters copied from the broken page (hardcoding)

The guard reads a patch as text and never imports or runs the code it is judging.
"""

import argparse
import json
import re
import subprocess
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path

from selectolax.lexbor import LexborHTMLParser

PARSER_FILE = re.compile(r"^parsers/[A-Za-z0-9_]+\.py$")
NEW_FIXTURE = re.compile(r"^tests/offline/fixtures/[a-z_]+/\d{8}-(live|forced)\d*\.html$")
FORBIDDEN_CODE = [
    (
        re.compile(
            r"^\s*(import|from)\s+(os|sys|subprocess|socket|shutil|pathlib|importlib|ctypes|"
            r"pickle|marshal|builtins|io|httpx|requests|urllib\.request|http|asyncio)\b"
        ),
        "forbidden import",
    ),
    (
        re.compile(r"(?<![\w.])(open|eval|exec|__import__|breakpoint|globals)\s*\("),
        "forbidden call",
    ),
]
HARDCODE_MIN_LEN = 25
# A quoted string literal of at least HARDCODE_MIN_LEN characters.
_STRING_LITERAL = re.compile(r"""(["'])((?:\\.|(?!\1).){25,})\1""")
DEFAULT_MAX_LINES = 150


@dataclass
class FileChange:
    path: str
    status: str = "modified"  # added | modified | deleted | renamed
    binary: bool = False
    added: list[str] = field(default_factory=list)
    removed: int = 0


@dataclass
class GuardReport:
    passed: bool
    violations: list[str]
    files: list[str]
    parser_lines_changed: int


def parse_patch(text: str) -> list[FileChange]:
    changes: list[FileChange] = []
    current: FileChange | None = None
    in_hunk = False
    for line in text.splitlines():
        if line.startswith("diff --git "):
            match = re.match(r"diff --git a/(.+?) b/(.+)$", line)
            current = FileChange(path=match.group(2) if match else line)
            if match and match.group(1) != match.group(2):
                current.status = "renamed"
            changes.append(current)
            in_hunk = False
        elif current is None:
            continue
        elif line.startswith("new file mode"):
            current.status = "added"
        elif line.startswith("deleted file mode"):
            current.status = "deleted"
        elif line.startswith(("rename from", "rename to", "similarity index")):
            current.status = "renamed"
        elif line.startswith(("Binary files", "GIT binary patch")):
            current.binary = True
        elif line.startswith("@@"):
            in_hunk = True
        elif in_hunk and line.startswith("+"):
            current.added.append(line[1:])
        elif in_hunk and line.startswith("-"):
            current.removed += 1
    return changes


def page_text_fragments(html: str) -> set[str]:
    """Visible text nodes of the page that are long enough to be data, not markup."""
    if not html:
        return set()
    tree = LexborHTMLParser(html)
    root = tree.body or tree.root
    if root is None:
        return set()
    texts = (" ".join(node.text(deep=False).split()) for node in root.traverse(include_text=True))
    return {t for t in texts if len(t) >= HARDCODE_MIN_LEN}


def check(
    changes: list[FileChange],
    allow_new_fixtures: bool = False,
    snapshot_text: str = "",
    max_lines: int = DEFAULT_MAX_LINES,
) -> GuardReport:
    violations = []
    parser_lines = 0
    page_texts = page_text_fragments(snapshot_text)
    for change in changes:
        is_parser = bool(PARSER_FILE.match(change.path))
        is_new_fixture = (
            allow_new_fixtures and change.status == "added" and NEW_FIXTURE.match(change.path)
        )
        if not (is_parser or is_new_fixture):
            violations.append(f"{change.path}: outside the allowed paths")
            continue
        if is_new_fixture:
            continue
        if change.status in ("deleted", "renamed") or change.binary:
            violations.append(f"{change.path}: {change.status or 'binary'} change not allowed")
        parser_lines += len(change.added) + change.removed
        for line in change.added:
            for pattern, reason in FORBIDDEN_CODE:
                if pattern.search(line):
                    violations.append(f"{change.path}: {reason}: {line.strip()[:120]}")
            literals = _STRING_LITERAL.findall(line)
            copied = {lit[1] for lit in literals if snapshot_text and lit[1] in snapshot_text}
            # Also catch data packed into one big literal (e.g. a JSON string of titles).
            copied |= {text for text in page_texts if text in line}
            for value in sorted(copied)[:5]:
                violations.append(
                    f"{change.path}: hardcoded text copied from the page: {value[:80]!r}"
                )
    if parser_lines == 0:
        violations.append("no change to parser code")
    if parser_lines > max_lines:
        violations.append(f"{parser_lines} parser lines changed, limit is {max_lines}")
    return GuardReport(
        passed=not violations,
        violations=violations,
        files=[c.path for c in changes],
        parser_lines_changed=parser_lines,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Diff guard for agent changes")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--patch", type=Path, help="unified diff of the agent's changes")
    source.add_argument("--base", help="git ref; checks base...HEAD (PR mode)")
    parser.add_argument("--snapshot", type=Path, help="broken page, for the hardcoding check")
    parser.add_argument("--max-lines", type=int, default=DEFAULT_MAX_LINES)
    parser.add_argument("--json-out", type=Path)
    args = parser.parse_args(argv)

    if args.patch:
        patch = args.patch.read_text(encoding="utf-8", errors="replace")
    else:
        patch = subprocess.run(
            ["git", "diff", "--no-color", f"{args.base}...HEAD"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=True,
            timeout=60,
        ).stdout
    snapshot = args.snapshot.read_text(encoding="utf-8") if args.snapshot else ""
    report = check(
        parse_patch(patch),
        allow_new_fixtures=args.base is not None,
        snapshot_text=snapshot,
        max_lines=args.max_lines,
    )
    if args.json_out:
        args.json_out.write_text(json.dumps(asdict(report), indent=2) + "\n", encoding="utf-8")
    print("guard:", "PASS" if report.passed else "FAIL")
    for violation in report.violations:
        print("  -", violation)
    return 0 if report.passed else 1


if __name__ == "__main__":
    sys.exit(main())
