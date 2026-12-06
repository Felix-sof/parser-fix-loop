"""Polite fetcher: robots.txt, honest User-Agent, 15 s timeout, one page per target per run.

A fetch that hits a bot challenge or rate limit raises `Blocked`. The loop must not send
the agent to "fix" a parser when the site simply refused to serve the page.
"""

from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser

import httpx

USER_AGENT = "parser-fix-loop/0.1 (+https://github.com/Felix-sof/parser-fix-loop)"
ROBOTS_AGENT = "parser-fix-loop"
TIMEOUT_S = 15.0

# Titles of interstitial pages that are not the real content.
_CHALLENGE_MARKERS = (
    "<title>client challenge</title>",
    "<title>just a moment...</title>",
    "<title>attention required!",
)

_fetched_this_run: set[str] = set()


class FetchError(Exception):
    """Network error or unexpected HTTP status."""


class RobotsDisallowed(FetchError):
    """robots.txt forbids this URL for our User-Agent."""


class Blocked(FetchError):
    """The site served a bot challenge or rate-limit instead of the page."""


def looks_like_challenge(html: str) -> bool:
    head = html[:5000].lower()
    return any(marker in head for marker in _CHALLENGE_MARKERS)


def _robots_allows(client: httpx.Client, url: str) -> bool:
    parts = urlsplit(url)
    response = client.get(f"{parts.scheme}://{parts.netloc}/robots.txt")
    if response.status_code in (404, 410):
        return True  # no robots.txt: everything allowed
    if response.status_code >= 400:
        raise FetchError(f"robots.txt returned HTTP {response.status_code}")
    rules = RobotFileParser()
    rules.parse(response.text.splitlines())
    return rules.can_fetch(ROBOTS_AGENT, url)


def fetch(target_name: str, url: str, transport: httpx.BaseTransport | None = None) -> str:
    """Fetch one page for `target_name`. Raises on a second call for the same target."""
    if target_name in _fetched_this_run:
        raise RuntimeError(f"already fetched {target_name!r} this run (limit: 1 request/target)")
    _fetched_this_run.add(target_name)

    headers = {"User-Agent": USER_AGENT, "Accept": "text/html"}
    try:
        with httpx.Client(
            headers=headers, timeout=TIMEOUT_S, follow_redirects=True, transport=transport
        ) as client:
            if not _robots_allows(client, url):
                raise RobotsDisallowed(f"robots.txt disallows {url}")
            response = client.get(url)
    except httpx.HTTPError as exc:
        raise FetchError(f"{type(exc).__name__}: {exc}") from exc

    if response.status_code in (403, 429, 503):
        raise Blocked(f"HTTP {response.status_code} from {url}")
    if response.status_code != 200:
        raise FetchError(f"HTTP {response.status_code} from {url}")
    if looks_like_challenge(response.text):
        raise Blocked(f"bot challenge page served for {url}")
    return response.text


def reset_run() -> None:
    """Forget which targets were fetched (tests only)."""
    _fetched_this_run.clear()
