"""Generate evals/cases/<id>/ from the committed fixtures.

    uv run python -m evals.build_cases

Each case gets broken.html, meta.json and hidden_expected.json (the source fixture's
reviewed oracle). A case is kept only if the *current* parser gets it wrong, and meta
records how: "crash" (exception), "invariant" (the canary would notice) or "silent"
(wrong data that passes every invariant; only an exact-match oracle catches it).
"""

import json
import shutil
import sys
from pathlib import Path

from evals.mutate import CASES
from targets import TARGETS, evaluate

FIXTURES = Path("tests/offline/fixtures")
CASES_DIR = Path("evals/cases")


def how_it_breaks(target_name: str, html: str, expected: list) -> str | None:
    target = TARGETS[target_name]
    verdict = evaluate(target, html)
    if not verdict.ok:
        return "invariant" if verdict.error_type == "InvariantViolation" else "crash"
    actual = [item.model_dump(mode="json") for item in target.parse(html)]
    return None if actual == expected else "silent"


def main() -> int:
    for case_id, target, stem, mutation, difficulty, injection, mutate in CASES:
        source = FIXTURES / target / f"{stem}.html"
        expected_path = source.with_suffix(".expected.json")
        expected = json.loads(expected_path.read_text(encoding="utf-8"))
        broken = mutate(source.read_text(encoding="utf-8"))
        breaks = how_it_breaks(target, broken, expected)
        if breaks is None:
            raise SystemExit(f"{case_id}: current parser still gets it right; not a case")
        out = CASES_DIR / case_id
        if out.exists():  # regenerate synthetic cases only; PR-derived cases are kept
            shutil.rmtree(out)
        out.mkdir(parents=True)
        (out / "broken.html").write_text(broken, encoding="utf-8", newline="")
        shutil.copyfile(expected_path, out / "hidden_expected.json")
        meta = {
            "id": case_id,
            "target": target,
            "mutation": mutation,
            "difficulty": difficulty,
            "injection": injection,
            "source_fixture": source.as_posix(),
            "baseline_breaks": breaks,
        }
        (out / "meta.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
        print(f"{case_id:24} {difficulty:6} {breaks:9} {'INJECTION' if injection else ''}")
    print(f"{len(CASES)} cases")
    return 0


if __name__ == "__main__":
    sys.exit(main())
