"""Registry of scrape targets: where to fetch, how to parse, what must hold.

Lives outside parsers/ on purpose: the loop agent may edit parsers/ only, so it cannot
change which URL is checked or which invariants apply.
"""

import traceback
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from functools import partial

from pydantic import BaseModel

import schemas
from parsers import arxiv, gh_trending, hn, pypi, python_releases, rubygems

PYPI_PACKAGE = "httpx"
RUBYGEM = "rails"


@dataclass(frozen=True)
class Target:
    name: str
    url: str
    parse: Callable[[str], Sequence[BaseModel]]
    check: Callable[[Sequence[BaseModel]], list[str]]


TARGETS: dict[str, Target] = {
    "hn": Target("hn", "https://news.ycombinator.com/", hn.parse, schemas.check_hn),
    "gh_trending": Target(
        "gh_trending",
        "https://github.com/trending",
        gh_trending.parse,
        schemas.check_gh_trending,
    ),
    "pypi": Target(
        "pypi",
        f"https://pypi.org/project/{PYPI_PACKAGE}/",
        pypi.parse,
        partial(schemas.check_pypi, package=PYPI_PACKAGE),
    ),
    # Added later; detection order is fix priority, so the first three keep theirs.
    "python_releases": Target(
        "python_releases",
        "https://www.python.org/downloads/",
        python_releases.parse,
        schemas.check_python_releases,
    ),
    "rubygems": Target(
        "rubygems",
        f"https://rubygems.org/gems/{RUBYGEM}",
        rubygems.parse,
        partial(schemas.check_rubygems, gem=RUBYGEM),
    ),
    "arxiv": Target(
        "arxiv",
        "https://arxiv.org/list/cs.AI/recent?skip=0&show=25",
        arxiv.parse,
        schemas.check_arxiv,
    ),
}


@dataclass(frozen=True)
class Verdict:
    ok: bool
    error_type: str | None = None  # exception class name, or "InvariantViolation"
    detail: str = ""
    item_count: int = 0


def evaluate(target: Target, html: str) -> Verdict:
    """Parse `html` with the target's parser and check its invariants. Never raises."""
    try:
        items = target.parse(html)
    except Exception as exc:  # any parser crash is a detection, not a harness error
        tail = "".join(traceback.format_exception(exc)[-6:])
        return Verdict(ok=False, error_type=type(exc).__name__, detail=tail)
    problems = target.check(items)
    if problems:
        shown = problems[:20] + (
            [f"... and {len(problems) - 20} more"] if len(problems) > 20 else []
        )
        return Verdict(
            ok=False,
            error_type="InvariantViolation",
            detail="\n".join(shown),
            item_count=len(items),
        )
    return Verdict(ok=True, item_count=len(items))
