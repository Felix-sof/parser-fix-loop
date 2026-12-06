"""Realistic, data-preserving breakages of real pages.

Each mutation changes markup the way sites really change (renamed classes, extra
wrappers, moved attributes...) but keeps the visible data identical. So the original
fixture's .expected.json stays a valid exact-match oracle for the mutated page.
"""

import re
from collections.abc import Callable

Mutation = Callable[[str], str]

_CLASS_ATTR = re.compile(r"""class=(["'])(.*?)\1""", re.DOTALL)


def rename_class(html: str, old: str, new: str) -> str:
    """Rename one class token everywhere it appears in class="..." attributes."""
    count = 0

    def swap(match: re.Match) -> str:
        nonlocal count
        quote, value = match.group(1), match.group(2)
        tokens = value.split()
        if old not in tokens:
            return match.group(0)
        count += 1
        return f"class={quote}{' '.join(new if t == old else t for t in tokens)}{quote}"

    out = _CLASS_ATTR.sub(swap, html)
    if count == 0:
        raise ValueError(f"class {old!r} not found; mutation would be a no-op")
    return out


# The class each parser leans on hardest, and plausible redesign names for it. The demo
# uses the first rename the *current* parser cannot handle, so a merged demo fix does not
# make the next demo a no-op.
_DEMO_RENAMES = {
    "hn": ("titleline", ["storyline", "story-title", "item-title", "athing-title"]),
    "gh_trending": ("Box-row", ["trending-repo-card", "repo-card", "TrendingRow", "Box-item"]),
    "pypi": (
        "project-header__name",
        ["package-header__title", "project-title", "package-title", "pkg-header__name"],
    ),
}


def demo_break(target: str, html: str, breaks: Callable[[str], bool]) -> tuple[str, str]:
    """The mutation used by the canary's force_break_target demo. Returns (name, html).

    `breaks(html)` says whether the current parser fails on a page.
    """
    old, candidates = _DEMO_RENAMES[target]
    for new in candidates:
        mutated = rename_class(html, old, new)
        if breaks(mutated):
            return f"rename_class:{old}->{new}", mutated
    raise ValueError(f"the {target} parser already handles every demo rename of {old!r}")
