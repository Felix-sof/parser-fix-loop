"""GitHub Trending repositories (github.com/trending) -> list[GHRepo]."""

import re

from selectolax.lexbor import LexborHTMLParser as HTMLParser
from selectolax.lexbor import LexborNode as Node

from parsers.base import ParseError
from schemas import GHRepo

_LEADING_INT = re.compile(r"^\s*(\d[\d,]*)")


def _leading_int(text: str) -> int:
    match = _LEADING_INT.match(text)
    if not match:
        raise ParseError(f"expected a number at the start of {text!r}")
    return int(match.group(1).replace(",", ""))


def _text_or_none(node: Node | None) -> str | None:
    if node is None:
        return None
    text = " ".join(node.text().split())
    return text or None


def _count_link(article: Node, suffix: str) -> int:
    link = article.css_first(f'a[href$="/{suffix}"]')
    if link is None:
        raise ParseError(f"no /{suffix} link in repo card")
    return _leading_int(link.text())


def _stars_gained(article: Node) -> int:
    for span in article.css("span"):
        text = " ".join(span.text().split())
        if re.match(r"^[\d,]+ stars? (today|this week|this month)$", text):
            return _leading_int(text)
    raise ParseError("no 'N stars today/this week' text in repo card")


def parse(html: str) -> list[GHRepo]:
    tree = HTMLParser(html)
    repos = []
    for rank, article in enumerate(tree.css("article.Box-row"), start=1):
        link = article.css_first("h2 a")
        if link is None or not link.attributes.get("href"):
            raise ParseError(f"repo card {rank} has no name link")
        repos.append(
            GHRepo(
                rank=rank,
                full_name=link.attributes["href"].strip("/"),
                description=_text_or_none(article.css_first("p")),
                language=_text_or_none(article.css_first('[itemprop="programmingLanguage"]')),
                stars=_count_link(article, "stargazers"),
                forks=_count_link(article, "forks"),
                stars_gained=_stars_gained(article),
            )
        )
    return repos
