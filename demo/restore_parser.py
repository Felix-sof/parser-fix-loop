"""Undo demo/break_parser.py: delete the demo workspace and confirm the repo is untouched.

uv run python demo/restore_parser.py
"""

import sys

from common import ROOT, WORKSPACES, git, remove_workspace, say


def main() -> int:
    existed = any([remove_workspace(path) for path in WORKSPACES])
    say("Demo ortamı silindi." if existed else "Silinecek demo ortamı yok.")
    changed = git("status", "--porcelain", "--", "parsers", "tests", "loop", cwd=ROOT).strip()
    if changed:
        say("DİKKAT: asıl repoda değişiklik var (demo bunu yapmaz):", changed)
        return 1
    say("Asıl repodaki parsers/, tests/ ve loop/ değişmemiş.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
