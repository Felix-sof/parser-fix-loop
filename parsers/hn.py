"""Hacker News front page (news.ycombinator.com) -> list[HNItem]."""

import re
from urllib.parse import urljoin

from selectolax.lexbor import LexborHTMLParser as HTMLParser
from selectolax.lexbor import LexborNode as Node

from parsers.base import ParseError
from schemas import HNItem

BASE_URL = "https://news.ycombinator.com/"
_LEADING_INT = re.compile(r"^\s*(\d[\d,]*)")


def _leading_int(text: str) -> int:
    match = _LEADING_INT.match(text)
    if not match:
        raise ParseError(f"expected a number at the start of {text!r}")
    return int(match.group(1).replace(",", ""))


def _next_row(row: Node) -> Node | None:
    """The <tr> right after `row` (selectolax siblings include text nodes)."""
    node = row.next
    while node is not None and node.tag != "tr":
        node = node.next
    return node


def _parse_subtext(subtext: Node | None) -> tuple[int | None, str | None, int | None]:
    """(points, author, comments) from the row under a story. Job posts have none."""
    if subtext is None:
        return None, None, None
    score = subtext.css_first("span.score")
    points = _leading_int(score.text()) if score else None
    user = subtext.css_first('a[href^="user?id="]')
    author = user.text().strip() if user else None
    comments = None
    for link in subtext.css("a"):
        label = link.text().strip()
        if label == "discuss":
            comments = 0
        elif "comment" in label:
            comments = _leading_int(label)
    if author is None:  # job post: only an age link, no score/comments
        return None, None, None
    return points, author, comments


def parse(html: str) -> list[HNItem]:
    tree = HTMLParser(html)
    items = []
    for row in tree.css("tr.athing"):
        rank_node = row.css_first("span.rank")
        link = row.css_first("span.titleline > a, span.storyline > a")
        if rank_node is None or link is None:
            raise ParseError(f"story row {row.attributes.get('id')} lacks rank or title link")
        subtext_row = _next_row(row)
        subtext = subtext_row.css_first("td.subtext") if subtext_row else None
        points, author, comments = _parse_subtext(subtext)
        items.append(
            HNItem(
                id=int(row.attributes["id"]),
                rank=_leading_int(rank_node.text()),
                title=link.text().strip(),
                url=urljoin(BASE_URL, link.attributes.get("href") or ""),
                points=points,
                author=author,
                comments=comments,
            )
        )
    return items
