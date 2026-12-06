"""Fetcher politeness and block detection, using a mock transport (no network)."""

from pathlib import Path

import httpx
import pytest

import fetch

CHALLENGE_HTML = (Path(__file__).parent / "data" / "pypi-client-challenge.html").read_text(
    encoding="utf-8"
)
ROBOTS_ALLOW = "User-agent: *\nDisallow: /private/\n"


@pytest.fixture(autouse=True)
def _fresh_run():
    fetch.reset_run()
    yield
    fetch.reset_run()


def _transport(page_status=200, page_body="<html>ok</html>", robots=ROBOTS_ALLOW, seen=None):
    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        if request.url.path == "/robots.txt":
            if robots is None:
                return httpx.Response(404)
            return httpx.Response(200, text=robots)
        return httpx.Response(page_status, text=page_body)

    return httpx.MockTransport(handler)


def test_fetch_returns_page_and_sends_honest_user_agent() -> None:
    seen: list[httpx.Request] = []
    html = fetch.fetch("t", "https://example.com/page", transport=_transport(seen=seen))
    assert html == "<html>ok</html>"
    assert [r.url.path for r in seen] == ["/robots.txt", "/page"]
    assert all(r.headers["User-Agent"] == fetch.USER_AGENT for r in seen)
    assert "github.com" in fetch.USER_AGENT  # contact URL


def test_robots_disallow_stops_before_page_request() -> None:
    seen: list[httpx.Request] = []
    with pytest.raises(fetch.RobotsDisallowed):
        fetch.fetch("t", "https://example.com/private/x", transport=_transport(seen=seen))
    assert [r.url.path for r in seen] == ["/robots.txt"]


def test_missing_robots_means_allowed() -> None:
    assert fetch.fetch("t", "https://example.com/a", transport=_transport(robots=None))


def test_second_fetch_of_same_target_is_refused() -> None:
    fetch.fetch("t", "https://example.com/a", transport=_transport())
    with pytest.raises(RuntimeError, match="1 request/target"):
        fetch.fetch("t", "https://example.com/a", transport=_transport())


@pytest.mark.parametrize("status", [403, 429, 503])
def test_rate_limit_statuses_are_blocked(status: int) -> None:
    with pytest.raises(fetch.Blocked):
        fetch.fetch("t", "https://example.com/a", transport=_transport(page_status=status))


def test_other_error_status_is_fetch_error_not_blocked() -> None:
    with pytest.raises(fetch.FetchError) as info:
        fetch.fetch("t", "https://example.com/a", transport=_transport(page_status=500))
    assert not isinstance(info.value, fetch.Blocked)


def test_real_pypi_challenge_page_is_blocked() -> None:
    assert fetch.looks_like_challenge(CHALLENGE_HTML)
    with pytest.raises(fetch.Blocked):
        fetch.fetch("t", "https://example.com/a", transport=_transport(page_body=CHALLENGE_HTML))


def test_real_pages_are_not_mistaken_for_challenges() -> None:
    for path in (Path(__file__).parent / "fixtures").glob("*/*.html"):
        assert not fetch.looks_like_challenge(path.read_text(encoding="utf-8")), path


def test_network_error_becomes_fetch_error() -> None:
    def boom(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("timed out", request=request)

    with pytest.raises(fetch.FetchError):
        fetch.fetch("t", "https://example.com/a", transport=httpx.MockTransport(boom))
