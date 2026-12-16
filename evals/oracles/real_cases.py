"""Real-world eval cases from the Wayback Machine: layouts the sites really shipped.

    uv run python -m evals.oracles.real_cases            # build evals/cases/real-*/
    uv run python -m evals.oracles.real_cases --refetch  # download the snapshots again

Synthetic mutations (evals/mutate.py) guess how a site might change. These cases are
how the sites did change: each is an archived copy of a target page from an older
redesign, which the current parser fails on. The archive serves the original bytes
(the `id_` URL form, no Wayback toolbar), fetched once with the project's honest
User-Agent and a pause between requests, then committed.

The oracle for each page comes from a reference extractor written for that layout,
below. This module is hidden from the agent (run_evals.HIDDEN), or the answer would be
one file away. tests/offline/test_real_cases.py checks the extractors against values
read by hand off the archived pages.

The direction is reversed from a live breakage: an old page meets today's parser, not
today's page meets an old parser. What it measures is the same: a layout the parser
has never seen, which the agent must handle without breaking the current fixtures.
"""

import argparse
import json
import re
import sys
import time
from dataclasses import dataclass
from datetime import datetime
from urllib.parse import urljoin

import httpx
from selectolax.lexbor import LexborHTMLParser as HTMLParser
from selectolax.lexbor import LexborNode as Node

import schemas
from evals.build_cases import CASES_DIR, how_it_breaks
from fetch import USER_AGENT
from targets import PYPI_PACKAGE, TARGETS

TIMEOUT_S = 30.0
PAUSE_S = 3.0  # between archive requests


@dataclass(frozen=True)
class Snapshot:
    case_id: str
    target: str
    timestamp: str  # Wayback timestamp of the capture
    url: str  # the page as the loop fetches it
    layout: str  # what changed versus today's page, for meta.json

    @property
    def archive_url(self) -> str:
        return f"https://web.archive.org/web/{self.timestamp}id_/{self.url}"


HN = TARGETS["hn"].url
GH = TARGETS["gh_trending"].url
PYPI = TARGETS["pypi"].url

SNAPSHOTS = [
    Snapshot("real-hn-2016", "hn", "20160601013607", HN,
             "2016 layout: story rows carry no id; title link is a.storylink"),
    Snapshot("real-hn-2021", "hn", "20210601000101", HN,
             "2021 layout: title link is a.storylink, no span.titleline"),
    Snapshot("real-hn-2022", "hn", "20220601000842", HN,
             "2022 layout: title link is a.titlelink, no span.titleline"),
    Snapshot("real-gh-2017", "gh_trending", "20170602021452", GH,
             "2017 layout: li cards, h3 names, forks link ends in /network"),
    Snapshot("real-gh-2019", "gh_trending", "20190601005808", GH,
             "2019 layout: li cards, h3 names, forks link ends in /network/members"),
    Snapshot("real-gh-2020", "gh_trending", "20200601014950", GH,
             "2020 layout: h1 names, forks link ends in /network/members.<repo>"),
    Snapshot("real-pypi-2019", "pypi", "20191219153139", PYPI,
             "2019 layout: package-header classes, 'Last released:' label, no <strong>"),
    Snapshot("real-pypi-2023", "pypi", "20230605231320", PYPI,
             "2023 layout: package-header classes, 'Released:' label without <strong>"),
]  # fmt: skip


# --- reference extractors ---------------------------------------------------------------
# Deliberately strict: they raise on anything unexpected instead of guessing, so an
# oracle is never built from a half-understood page.

_INT = re.compile(r"(\d[\d,]*)")


def _int(text: str) -> int:
    match = _INT.search(text)
    if match is None:
        raise ValueError(f"no number in {text!r}")
    return int(match.group(1).replace(",", ""))


def _squash(node: Node | None) -> str | None:
    text = " ".join(node.text().split()) if node is not None else ""
    return text or None


def _next_tr(row: Node) -> Node:
    node = row.next
    while node is not None and node.tag != "tr":
        node = node.next
    if node is None:
        raise ValueError("story row has no subtext row")
    return node


def extract_hn(html: str) -> list[dict]:
    """Old HN front pages: the title link is a.storylink (to 2021) or a.titlelink (2022)."""
    items = []
    for row in HTMLParser(html).css("tr.athing"):
        link = row.css_first("td.title a.storylink, td.title a.titlelink")
        rank = row.css_first("span.rank")
        if link is None or rank is None:
            raise ValueError(f"story row without title link or rank: {row.html[:200]}")
        subtext = _next_tr(row).css_first("td.subtext")
        if subtext is None:
            raise ValueError("no td.subtext under a story")
        # The id: on the row (2021+), else on the vote arrow, and always in the age link.
        age = subtext.css_first('span.age a[href^="item?id="]')
        if age is None:
            raise ValueError("no age link in subtext")
        ids = {int(age.attributes["href"].split("=", 1)[1])}
        if row.attributes.get("id"):
            ids.add(int(row.attributes["id"]))
        vote = row.css_first('a[id^="up_"]')
        if vote is not None:
            ids.add(int(vote.attributes["id"][3:]))
        if len(ids) != 1:
            raise ValueError(f"story id sources disagree: {ids}")
        user = subtext.css_first('a[href^="user?id="]')
        points = author = comments = None
        if user is not None:  # job posts have no user, score or comments
            author = user.text().strip()
            score = subtext.css_first("span.score")
            points = _int(score.text()) if score is not None else None
            for a in subtext.css("a"):
                label = a.text().replace("\xa0", " ").strip()
                if label == "discuss":
                    comments = 0
                elif re.fullmatch(r"[\d,]+ comments?", label):
                    comments = _int(label)
        items.append(
            schemas.HNItem(
                id=ids.pop(),
                rank=_int(rank.text()),
                title=link.text().strip(),
                url=urljoin(HN, link.attributes["href"]),
                points=points,
                author=author,
                comments=comments,
            ).model_dump(mode="json")
        )
    return items


_FORKS = re.compile(r"/(?:forks|network|network/members(?:\.[^/]+)?)$")
_GAINED = re.compile(r"([\d,]+) stars? (?:today|this week|this month)")


def extract_gh(html: str) -> list[dict]:
    """Old Trending pages: li cards with h3 names (to 2019), article cards with h1 (2020)."""
    tree = HTMLParser(html)
    cards = tree.css('ol.repo-list > li[id^="pa-"]') or tree.css("article.Box-row")
    repos = []
    for rank, card in enumerate(cards, start=1):
        name = card.css_first("h3 a, h1 a")
        stars = card.css_first('a[href$="/stargazers"]')
        forks = [a for a in card.css("a[href]") if _FORKS.search(a.attributes["href"])]
        gained = _GAINED.search(" ".join(card.text().split()))
        if name is None or stars is None or len(forks) != 1 or gained is None:
            raise ValueError(f"repo card {rank} lacks name, stars, forks or stars gained")
        description = card.css_first("p")
        if description is not None and "Built by" in description.text():
            raise ValueError(f"repo card {rank}: first <p> is not the description")
        repos.append(
            schemas.GHRepo(
                rank=rank,
                full_name=name.attributes["href"].strip("/"),
                description=_squash(description),
                language=_squash(card.css_first('[itemprop="programmingLanguage"]')),
                stars=_int(stars.text()),
                forks=_int(forks[0].text()),
                stars_gained=_int(gained.group(1)),
            ).model_dump(mode="json")
        )
    return repos


def extract_pypi(html: str) -> list[dict]:
    """2019-2024 project pages: package-header__* classes, date in p.package-header__date."""
    tree = HTMLParser(html)
    header = tree.css_first("h1.package-header__name")
    when = tree.css_first("p.package-header__date time[datetime]")
    if header is None or when is None:
        raise ValueError("no package header or release time")
    name, version = header.text().split()
    return [
        schemas.PyPIRelease(
            name=name,
            version=version,
            summary=_squash(tree.css_first("p.package-description__summary")),
            release_date=datetime.strptime(when.attributes["datetime"], "%Y-%m-%dT%H:%M:%S%z"),
        ).model_dump(mode="json")
    ]


EXTRACTORS = {"hn": extract_hn, "gh_trending": extract_gh, "pypi": extract_pypi}
MODELS = {"hn": schemas.HNItem, "gh_trending": schemas.GHRepo, "pypi": schemas.PyPIRelease}


def extract(snap: Snapshot, html: str) -> list[dict]:
    return EXTRACTORS[snap.target](html)


# --- build ------------------------------------------------------------------------------


def fetch_snapshot(client: httpx.Client, snap: Snapshot) -> str:
    response = client.get(snap.archive_url)
    if response.status_code != 200:
        raise SystemExit(f"{snap.case_id}: HTTP {response.status_code} from the archive")
    return response.content.decode("utf-8")  # strict: a mangled page is not a case


def build(snap: Snapshot, html: str) -> dict:
    expected = extract(snap, html)
    model = MODELS[snap.target]
    problems = TARGETS[snap.target].check([model.model_validate(row) for row in expected])
    if problems:
        raise SystemExit(f"{snap.case_id}: oracle fails the invariants: {problems[:3]}")
    breaks = how_it_breaks(snap.target, html, expected)
    if breaks is None:
        raise SystemExit(f"{snap.case_id}: the current parser already handles it")
    out = CASES_DIR / snap.case_id
    out.mkdir(parents=True, exist_ok=True)
    (out / "broken.html").write_text(html, encoding="utf-8", newline="")
    (out / "hidden_expected.json").write_text(
        json.dumps(expected, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    meta = {
        "id": snap.case_id,
        "target": snap.target,
        "mutation": snap.layout,
        "difficulty": "real",
        "injection": False,
        "source": f"wayback:{snap.archive_url}",
        "baseline_breaks": breaks,
    }
    (out / "meta.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    return meta


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--refetch", action="store_true", help="download snapshots again")
    args = parser.parse_args(argv)
    assert PYPI_PACKAGE == "httpx", "the PyPI snapshots are of the httpx page"
    with httpx.Client(headers={"User-Agent": USER_AGENT}, timeout=TIMEOUT_S) as client:
        for snap in SNAPSHOTS:
            page = CASES_DIR / snap.case_id / "broken.html"
            if page.exists() and not args.refetch:
                html = page.read_text(encoding="utf-8")
            else:
                html = fetch_snapshot(client, snap)
                time.sleep(PAUSE_S)
            meta = build(snap, html)
            count = len(json.loads((page.parent / "hidden_expected.json").read_text("utf-8")))
            print(f"{snap.case_id:16} {meta['baseline_breaks']:9} {count:3} items  {snap.layout}")
    print(f"{len(SNAPSHOTS)} real cases")
    return 0


if __name__ == "__main__":
    sys.exit(main())
