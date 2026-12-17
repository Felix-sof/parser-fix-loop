"""The invariants must reject bad parses, not just accept good ones."""

from datetime import UTC, datetime, timedelta

from schemas import (
    GHRepo,
    HNItem,
    PyPIRelease,
    check_gh_trending,
    check_hn,
    check_pypi,
)


def _hn(n: int = 30, **overrides) -> list[HNItem]:
    items = []
    for rank in range(1, n + 1):
        fields = dict(
            id=1000 + rank,
            rank=rank,
            title=f"Story {rank}",
            url=f"https://example.com/{rank}",
            points=10 + rank,  # real pages never repeat one count on every row
            author="pg",
            comments=rank,
        )
        items.append(HNItem(**fields))
    if overrides:
        items[0] = items[0].model_copy(update=overrides)
    return items


def _gh(n: int = 12, **overrides) -> list[GHRepo]:
    repos = [
        GHRepo(
            rank=rank,
            full_name=f"owner{rank}/repo.{rank}",
            description=None,
            language="Python",
            stars=100 + 10 * rank,  # real pages never repeat one count on every row
            forks=5 + rank,
            stars_gained=rank,
        )
        for rank in range(1, n + 1)
    ]
    if overrides:
        repos[0] = repos[0].model_copy(update=overrides)
    return repos


def _release(**overrides) -> list[PyPIRelease]:
    fields = dict(
        name="httpx",
        version="0.29.0",
        summary="x",
        release_date=datetime(2026, 11, 26, tzinfo=UTC),
    )
    fields.update(overrides)
    return [PyPIRelease(**fields)]


def test_hn_accepts_good_parse() -> None:
    assert check_hn(_hn()) == []


def test_hn_accepts_job_post_without_score() -> None:
    assert check_hn(_hn(points=None, author=None, comments=None)) == []


def test_hn_rejects_too_few_items() -> None:
    assert any(">= 25" in p for p in check_hn(_hn(n=10)))


def test_hn_rejects_empty_parse() -> None:
    assert check_hn([]) != []


def test_hn_rejects_empty_title() -> None:
    assert any("empty title" in p for p in check_hn(_hn(title="  ")))


def test_hn_rejects_relative_url() -> None:
    assert any("url" in p for p in check_hn(_hn(url="item?id=1")))


def test_hn_rejects_negative_points() -> None:
    assert any("negative points" in p for p in check_hn(_hn(points=-1)))


def test_hn_rejects_rank_gap() -> None:
    assert any("ranks" in p for p in check_hn(_hn(rank=99)))


def test_hn_rejects_wrong_type() -> None:
    assert check_hn(_gh()) != []


def test_gh_accepts_good_parse() -> None:
    assert check_gh_trending(_gh()) == []


def test_gh_rejects_too_few_repos() -> None:
    assert any(">= 10" in p for p in check_gh_trending(_gh(n=5)))


def test_gh_rejects_bad_full_name() -> None:
    assert any("owner/name" in p for p in check_gh_trending(_gh(full_name="just-a-name")))
    assert any("owner/name" in p for p in check_gh_trending(_gh(full_name="a/b/c")))


def test_gh_rejects_negative_stars_gained() -> None:
    assert any("stars_gained" in p for p in check_gh_trending(_gh(stars_gained=-3)))


def test_gh_rejects_duplicates() -> None:
    repos = _gh()
    repos[1] = repos[1].model_copy(update={"full_name": repos[0].full_name})
    assert "duplicate repos" in check_gh_trending(repos)


def test_pypi_accepts_good_parse() -> None:
    assert check_pypi(_release(), package="httpx") == []


def test_pypi_name_comparison_is_normalized() -> None:
    assert check_pypi(_release(name="Typing_Extensions"), package="typing-extensions") == []


def test_pypi_rejects_other_package() -> None:
    assert any("requested package" in p for p in check_pypi(_release(), package="requests"))


def test_pypi_rejects_non_pep440_version() -> None:
    assert any("PEP 440" in p for p in check_pypi(_release(version="v-latest!"), "httpx"))


def test_pypi_rejects_future_or_naive_date() -> None:
    future = datetime.now(UTC) + timedelta(days=30)
    assert any("out of range" in p for p in check_pypi(_release(release_date=future), "httpx"))
    naive = datetime(2026, 1, 1)
    assert any("timezone" in p for p in check_pypi(_release(release_date=naive), "httpx"))


def test_pypi_rejects_zero_or_many() -> None:
    assert check_pypi([], "httpx") != []
    assert check_pypi(_release() * 2, "httpx") != []


def test_hn_rejects_collapsed_urls() -> None:
    # Found by eval case hn-href-moved: every URL fell back to the HN home page.
    items = [i.model_copy(update={"url": "https://news.ycombinator.com/"}) for i in _hn()]
    assert any("unique" in p for p in check_hn(items))


def test_hn_rejects_mass_missing_metadata() -> None:
    # Found by eval case hn-subtext-rename: points/author silently became None everywhere.
    items = [i.model_copy(update={"points": None, "author": None}) for i in _hn()]
    assert any("without author" in p for p in check_hn(items))
