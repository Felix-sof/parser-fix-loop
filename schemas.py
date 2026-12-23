"""Data models per target, plus invariants that any correct parse must satisfy.

Invariants are content-independent sanity rules ("at least 25 items", "ranks are 1..N").
They work on pages we have never seen, which is what lets the live canary detect breakage
without an expected-output file. Each check returns a list of human-readable problems;
an empty list means the parse looks healthy.
"""

import re
from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta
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


COLUMN_MIN_ROWS = 5  # fewer rows: too few to tell a default from a coincidence


def _check_columns(
    items: Sequence[BaseModel], varying: Sequence[str], counts: Sequence[str] = ()
) -> list[str]:
    """Catch a parse that is well-typed but degenerate: the trace a parser leaves when it
    falls back to a default or reads the wrong element.

    `varying`: fields that differ between items on any real list page.
    `counts`: number fields that are never equal to each other in every item.
    Added after eval case real-gh-2020: a fix passed every other check with forks wrong in
    25 of 25 rows (a default of 0, or a copy of stars, both leave this trace).
    """
    if len(items) < COLUMN_MIN_ROWS:
        return []
    problems = []
    for field in varying:
        values = {repr(getattr(item, field)) for item in items}
        if len(values) == 1:
            problems.append(
                f"{field} is {values.pop()} in every item ({len(items)}): "
                "a default or the wrong element?"
            )
    for i, first in enumerate(counts):
        for second in counts[i + 1 :]:
            if all(getattr(item, first) == getattr(item, second) for item in items):
                problems.append(
                    f"{second} equals {first} in every item ({len(items)}): "
                    "read from the same element?"
                )
    return problems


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
    problems += _check_columns(items, varying=("title", "points"), counts=("points", "comments"))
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
    counts = ("stars", "forks", "stars_gained")
    problems += _check_columns(items, varying=counts, counts=counts)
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


# --- targets added to run the loop at more than three sites -----------------------------


class PythonRelease(_Model):
    version: str  # "3.15.3"
    release_date: date
    url: str


class RubyGem(_Model):
    name: str
    version: str  # RubyGems versions: "8.1.4.1", "7.1.0.rc2"
    release_date: date
    total_downloads: int
    version_downloads: int


class ArxivPaper(_Model):
    rank: int
    arxiv_id: str  # "2612.25135"
    title: str
    authors: list[str]
    primary_subject: str  # "Artificial Intelligence (cs.AI)"


# A broken parse finds 0 or a handful. Real pages: 98 rows in 2018, 276 in 2026-12.
PY_MIN_RELEASES = 50
ARXIV_MIN_PAPERS = 10  # the listing shows 25 per page
_GEM_VERSION = re.compile(r"^\d+(?:\.[0-9A-Za-z]+)+$")
_ARXIV_ID = re.compile(r"^\d{4}\.\d{4,5}$")
_ARXIV_SUBJECT = re.compile(r"^\S.* \([a-z-]+(?:\.[A-Za-z-]+)?\)$")


def _in_range(day: date, first: date) -> bool:
    return first <= day <= datetime.now(UTC).date() + timedelta(days=1)


def check_python_releases(items: Sequence[PythonRelease]) -> list[str]:
    if problems := _check_types(items, PythonRelease):
        return problems
    problems = []
    if len(items) < PY_MIN_RELEASES:
        problems.append(f"expected >= {PY_MIN_RELEASES} releases, got {len(items)}")
    for release in items:
        try:
            Version(release.version)
        except InvalidVersion:
            problems.append(f"version {release.version!r} is not PEP 440")
        if not _in_range(release.release_date, date(1991, 2, 20)):  # Python 0.9.0
            problems.append(f"{release.version}: release_date out of range")
        if not _is_http_url(release.url):
            problems.append(f"{release.version}: url is not absolute http(s): {release.url!r}")
    if len({release.version for release in items}) != len(items):
        problems.append("duplicate versions")
    problems += _check_columns(items, varying=("release_date", "url"))
    return problems


def check_rubygems(items: Sequence[RubyGem], gem: str) -> list[str]:
    if problems := _check_types(items, RubyGem):
        return problems
    if len(items) != 1:
        return [f"expected exactly 1 gem, got {len(items)}"]
    item = items[0]
    problems = []
    if item.name != gem:
        problems.append(f"name {item.name!r} != requested gem {gem!r}")
    if not _GEM_VERSION.match(item.version):
        problems.append(f"version {item.version!r} is not a RubyGems version")
    if not 0 <= item.version_downloads <= item.total_downloads:
        problems.append("downloads: need 0 <= this version <= total")
    if not _in_range(item.release_date, date(2004, 1, 1)):  # rubygems.org's first year
        problems.append(f"release_date out of range: {item.release_date.isoformat()}")
    return problems


def check_arxiv(items: Sequence[ArxivPaper]) -> list[str]:
    if problems := _check_types(items, ArxivPaper):
        return problems
    problems = []
    if len(items) < ARXIV_MIN_PAPERS:
        problems.append(f"expected >= {ARXIV_MIN_PAPERS} papers, got {len(items)}")
    for paper in items:
        if not _ARXIV_ID.match(paper.arxiv_id):
            problems.append(f"paper {paper.rank}: id is not YYMM.NNNNN: {paper.arxiv_id!r}")
        if not paper.title.strip():
            problems.append(f"paper {paper.arxiv_id}: empty title")
        if not paper.authors or not all(name.strip() for name in paper.authors):
            problems.append(f"paper {paper.arxiv_id}: missing or blank authors")
        if not _ARXIV_SUBJECT.match(paper.primary_subject):
            problems.append(f"paper {paper.arxiv_id}: subject is not 'Name (cat)'")
    problems += _check_ranks([paper.rank for paper in items])
    if len({paper.arxiv_id for paper in items}) != len(items):
        problems.append("duplicate arxiv ids")
    # Not primary_subject: one subject on every row is normal for a category listing.
    problems += _check_columns(items, varying=("title", "authors"))
    return problems


# --- soft checks: legal data a reviewer should look at -----------------------------------

# Number fields per target that are rarely equal to each other in every item.
COUNT_FIELDS: dict[str, tuple[str, ...]] = {
    "hn": ("points", "comments"),
    "gh_trending": ("stars", "forks", "stars_gained"),
    "rubygems": ("total_downloads", "version_downloads"),
}


def suspicions(target: str, rows: Sequence[dict]) -> list[str]:
    """Warnings for parsed rows (as JSON dicts) that the rules accept but a human should check.

    Never a rejection: the PR body shows these next to the parsed data, and the eval CSV
    records them. On fewer than COLUMN_MIN_ROWS items, two counts equal in every item are
    legal (a gem with a single release) but are also what a fix leaves when it reads both
    fields from one element: eval case real-gem-2021 passed the suite and the guard with
    this version's downloads copied from the total. Longer lists are left to
    _check_columns, which rejects the same pattern outright.
    """
    if not 1 <= len(rows) < COLUMN_MIN_ROWS:
        return []
    counts = COUNT_FIELDS.get(target, ())
    warnings = []
    for i, first in enumerate(counts):
        for second in counts[i + 1 :]:
            if all(
                row.get(first) is not None and row.get(first) == row.get(second) for row in rows
            ):
                warnings.append(
                    f"{second} equals {first} in every item ({len(rows)}): legal, but often "
                    "two fields read from one element; compare with the page"
                )
    return warnings
