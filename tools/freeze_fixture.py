"""Write <fixture>.expected.json from the current parser output, for a human to review.

    uv run python -m tools.freeze_fixture tests/offline/fixtures/hn/20261206-front.html

Refuses to overwrite an existing .expected.json unless --force is given: rewriting an
oracle to match new output is exactly how tests get weakened, so it must be deliberate.
The target is taken from the fixture's parent folder name.
"""

import argparse
import json
import sys
from pathlib import Path

from targets import TARGETS, evaluate


def expected_path(html_path: Path) -> Path:
    return html_path.with_suffix(".expected.json")


def freeze(html_path: Path, force: bool = False) -> Path:
    target = TARGETS[html_path.parent.name]
    html = html_path.read_text(encoding="utf-8")
    verdict = evaluate(target, html)
    if not verdict.ok:
        raise SystemExit(f"{html_path}: invariants fail, not freezing:\n{verdict.detail}")
    out = expected_path(html_path)
    if out.exists() and not force:
        raise SystemExit(f"{out} exists; pass --force to overwrite an oracle on purpose")
    data = [item.model_dump(mode="json") for item in target.parse(html)]
    out.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("fixtures", nargs="+", type=Path)
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args(argv)
    for path in args.fixtures:
        print(f"wrote {freeze(path, args.force)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
