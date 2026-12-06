"""Data models per target, plus invariants that any correct parse must satisfy.

Invariants are content-independent sanity rules ("at least 25 items", "ranks are 1..N").
They work on pages we have never seen, which is what lets the live canary detect breakage
without an expected-output file. Each check returns a list of human-readable problems;
an empty list means the parse looks healthy.
"""

import re
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from urllib.parse import urlparse

from packaging.utils import canonicalize_name
from packaging.version import InvalidVersion, Version
from pydantic import BaseModel, ConfigDict


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class HNItem(_Model):
    id: int
    rank: int
    title: str
    url: str
    points: int | None  # None for job posts, which have no score
    author: str | None  # None for job posts
    comments: int | None  # 0 for "discuss", None for job posts


class GHRepo(_Model):
    rank: int
    full_name: str  # "owner/name"
    description: str | None
    language: str | None
    stars: int
    forks: int
    stars_gained: int  # "N stars today" / "N stars this week", depending on the page


class PyPIRelease(_Model):
    name: str
    version: str
    summary: str | None
    release_date: datetime


# --- invariants -------------------------------------------------------------------------

HN_MIN_ITEMS = 25
HN_MAX_WITHOUT_AUTHOR = 3  # job posts have no author; real pages show 0-2 of them
GH_MIN_REPOS = 10
_REPO_NAME = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?/[A-Za-z0-9._-]+$")


def _is_http_url(url: str) -> bool:
    parsed = urlparse(url)
    return parsed.scheme in ("http", "https") and bool(parsed.netloc)


def _check_types(items: Sequence[object], model: type[BaseModel]) -> list[str]:
    bad = [type(item).__name__ for item in items if not isinstance(item, model)]
    return [f"expected {model.__name__} items, got {bad[0]}"] if bad else []


def _check_ranks(ranks: list[int]) -> list[str]:
    expected = list(range(1, len(ranks) + 1))
    return [] if ranks == expected else [f"ranks are not 1..{len(ranks)}: {ranks}"]


def check_hn(items: Sequence[HNItem]) -> list[str]:
    if problems := _check_types(items, HNItem):
        return problems
    problems = []
    if len(items) < HN_MIN_ITEMS:
        problems.append(f"expected >= {HN_MIN_ITEMS} items, got {len(items)}")
    for item in items:
        if not item.title.strip():
            problems.append(f"item {item.id}: empty title")
        if not _is_http_url(item.url):
            problems.append(f"item {item.id}: url is not absolute http(s): {item.url!r}")
        if item.points is not None and item.points < 0:
            problems.append(f"item {item.id}: negative points {item.points}")
        if item.comments is not None and item.comments < 0:
            problems.append(f"item {item.id}: negative comments {item.comments}")
    problems += _check_ranks([item.rank for item in items])
    if len({item.id for item in items}) != len(items):
        problems.append("duplicate item ids")
    # Added after evals showed silent failures (wrong data that passed every check above).
    if items and len({item.url for item in items}) < 0.8 * len(items):
        problems.append(f"only {len({i.url for i in items})} unique urls in {len(items)} items")
    missing = sum(1 for item in items if item.author is None)
    if missing > HN_MAX_WITHOUT_AUTHOR:
        problems.append(f"{missing} items without author (job posts are rare)")
    return problems


def check_gh_trending(items: Sequence[GHRepo]) -> list[str]:
    if problems := _check_types(items, GHRepo):
        return problems
    problems = []
    if len(items) < GH_MIN_REPOS:
        problems.append(f"expected >= {GH_MIN_REPOS} repos, got {len(items)}")
    for repo in items:
        if not _REPO_NAME.match(repo.full_name):
            problems.append(f"repo {repo.rank}: not owner/name: {repo.full_name!r}")
        for field in ("stars", "forks", "stars_gained"):
            if getattr(repo, field) < 0:
                problems.append(f"repo {repo.full_name}: negative {field}")
        if repo.language is not None and not repo.language.strip():
            problems.append(f"repo {repo.full_name}: language is blank, should be None")
    problems += _check_ranks([repo.rank for repo in items])
    if len({repo.full_name for repo in items}) != len(items):
        problems.append("duplicate repos")
    return problems


def check_pypi(items: Sequence[PyPIRelease], package: str) -> list[str]:
    if problems := _check_types(items, PyPIRelease):
        return problems
    if len(items) != 1:
        return [f"expected exactly 1 release, got {len(items)}"]
    release = items[0]
    problems = []
    if canonicalize_name(release.name) != canonicalize_name(package):
        problems.append(f"name {release.name!r} != requested package {package!r}")
    try:
        Version(release.version)
    except InvalidVersion:
        problems.append(f"version {release.version!r} is not PEP 440")
    date = release.release_date
    if date.tzinfo is None:
        problems.append("release_date has no timezone")
    elif not datetime(2003, 1, 1, tzinfo=UTC) <= date <= datetime.now(UTC) + timedelta(days=1):
        problems.append(f"release_date out of range: {date.isoformat()}")
    return problems
