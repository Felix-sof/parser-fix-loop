"""no-model-baseline: heuristic selector re-discovery, no LLM. The floor the agents must beat.

1. Collect the CSS selectors the parser passes to css()/css_first() as string literals.
2. A selector is "lost" if it matches in the old fixtures but nothing in the broken page.
3. Propose alternatives for each lost selector that match the broken page:
   - swap a class that vanished for a class that is new on the broken page,
   - drop the tag in front of a class (article.Box-row -> .Box-row),
   - swap heading levels (h2 -> h1/h3),
   - relax child combinators (a > b -> a b).
4. Rewrite the literal as a selector list "old, new" (lexbor supports it) and keep the
   first combination for which the offline suite passes. At most MAX_ATTEMPTS test runs.

It cannot fix changes in text formats or attributes; the evals show where that line is.
"""

import itertools
import re
import subprocess
import sys
import time
from pathlib import Path

from selectolax.lexbor import LexborHTMLParser

from loop.models import Variant
from loop.run_agent import RunResult, base_env

MAX_ATTEMPTS = 8
MAX_ALTERNATIVES = 6
SELECTOR_LITERAL = re.compile(r"""\.css(?:_first)?\(\s*(["'])(.+?)\1\s*\)""")
CLASS = re.compile(r"\.([A-Za-z_][\w-]*)")
TAG_BEFORE_CLASS = re.compile(r"(?<![\w.#-])([a-z][a-z0-9]*)(?=\.[A-Za-z_])")
HEADING = re.compile(r"\bh([1-6])\b")


def _classes(tree: LexborHTMLParser) -> set[str]:
    found: set[str] = set()
    for node in tree.css("[class]"):
        found.update((node.attributes.get("class") or "").split())
    return found


def _count(tree: LexborHTMLParser, selector: str) -> int:
    try:
        return len(tree.css(selector))
    except Exception:  # an invalid selector proposal simply matches nothing
        return 0


def alternatives(selector: str, broken: LexborHTMLParser, old_classes: set[str]) -> list[str]:
    """Selectors that might mean the same thing on the broken page, best first."""
    broken_classes = _classes(broken)
    new_classes = sorted(broken_classes - old_classes)
    proposals: list[str] = []
    for cls in CLASS.findall(selector):
        if cls in broken_classes:
            continue
        pattern = re.compile(rf"\.{re.escape(cls)}(?![\w-])")
        proposals += [pattern.sub(f".{new}", selector) for new in new_classes]
    proposals.append(TAG_BEFORE_CLASS.sub("", selector))
    for level in range(1, 7):
        proposals.append(HEADING.sub(f"h{level}", selector))
    proposals.append(selector.replace(" > ", " "))
    seen, ranked = {selector}, []
    for proposal in proposals:
        proposal = " ".join(proposal.split())
        if proposal not in seen and _count(broken, proposal) > 0:
            seen.add(proposal)
            ranked.append(proposal)
    return ranked[:MAX_ALTERNATIVES]


def lost_selectors(source: str, old_pages: list[str], broken_page: str) -> list[str]:
    old_trees = [LexborHTMLParser(page) for page in old_pages]
    broken = LexborHTMLParser(broken_page)
    lost = []
    for _, selector in SELECTOR_LITERAL.findall(source):
        if selector in lost:
            continue
        if any(_count(t, selector) for t in old_trees) and not _count(broken, selector):
            lost.append(selector)
    return lost


def _rewrite(source: str, mapping: dict[str, str]) -> str:
    for old, new in mapping.items():
        for quote in ('"', "'"):
            source = source.replace(f"{quote}{old}{quote}", f"{quote}{old}, {new}{quote}")
    return source


def _tests_pass(workdir: Path, target: str) -> tuple[bool, str]:
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", target, "-q", "-x", "-rfE", "-p", "no:cacheprovider"],
        cwd=workdir,
        env=base_env(),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=300,
    )
    lines = (proc.stdout + proc.stderr).strip().splitlines()
    failed = [line for line in lines if line.startswith(("FAILED", "ERROR"))]
    return proc.returncode == 0, "; ".join(failed or lines[-1:])[:300]


def run_baseline(variant: Variant, case: dict, workdir: Path) -> RunResult:
    started = time.monotonic()
    parser_path = workdir / case["parser_file"]
    source = parser_path.read_text(encoding="utf-8")
    fixture = workdir / case["fixture"]
    old_pages = [
        p.read_text(encoding="utf-8")
        for p in sorted(fixture.parent.glob("*.html"))
        if p.resolve() != fixture.resolve()
    ]
    broken_page = fixture.read_text(encoding="utf-8")
    lost = lost_selectors(source, old_pages, broken_page)
    notes = [f"lost selectors: {lost or 'none'}"]
    broken = LexborHTMLParser(broken_page)
    old_classes = set().union(*(_classes(LexborHTMLParser(p)) for p in old_pages))
    options = [alternatives(sel, broken, old_classes) for sel in lost]
    attempts, subtype = 0, "no_candidate"
    if lost and all(options):
        subtype = "error_max_turns"
        for combo in itertools.product(*options):
            if attempts >= MAX_ATTEMPTS:
                break
            attempts += 1
            mapping = dict(zip(lost, combo, strict=True))
            parser_path.write_text(_rewrite(source, mapping), encoding="utf-8")
            ok, _ = _tests_pass(workdir, case.get("test_id") or "tests/offline")
            if ok:
                ok, tail = _tests_pass(workdir, "tests/offline")
                notes.append(f"try {mapping}: suite {'pass' if ok else tail}")
                if ok:
                    subtype = "success"
                    break
            else:
                notes.append(f"try {mapping}: new fixture still fails")
    if subtype != "success":
        parser_path.write_text(source, encoding="utf-8")  # leave no half-fix behind
    return RunResult.empty(
        variant,
        subtype,
        "\n".join(notes)[-4000:],
        cost_usd=0.0,
        turns=attempts,
        duration_ms=int((time.monotonic() - started) * 1000),
        tokens_in=0,
        tokens_out=0,
        equivalent_cost_usd=0.0,
    )
