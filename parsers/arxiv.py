"""arXiv listing (arxiv.org/list/<category>/recent) -> list[ArxivPaper]."""

import re

from selectolax.lexbor import LexborHTMLParser as HTMLParser
from selectolax.lexbor import LexborNode as Node

from parsers.base import ParseError
from schemas import ArxivPaper

_RANK = re.compile(r"^\[(\d+)\]$")


def _next_element(node: Node) -> Node | None:
    sibling = node.next
    while sibling is not None and sibling.tag in ("-text", "_text", "-comment", "_comment"):
        sibling = sibling.next
    return sibling


def _without_descriptor(node: Node) -> str:
    """Text of a field like 'Title: The Case for ...', without its 'Title:' label."""
    label = node.css_first("span.descriptor")
    text = node.text()
    if label is not None:
        text = text.replace(label.text(), "", 1)
    return " ".join(text.split())


def parse(html: str) -> list[ArxivPaper]:
    tree = HTMLParser(html)
    papers = []
    for dt in tree.css("dl#articles > dt"):
        dd = _next_element(dt)
        rank = dt.css_first('a[name^="item"]')
        abstract = dt.css_first('a[title="Abstract"]')
        title = dd.css_first("div.list-title") if dd is not None else None
        subject = dd.css_first("span.primary-subject") if dd is not None else None
        if None in (rank, abstract, title, subject) or dd.tag != "dd":
            raise ParseError(f"listing entry without rank, id, title or subject: {dt.html[:200]}")
        rank_match = _RANK.match(rank.text().strip())
        if rank_match is None:
            raise ParseError(f"rank is not '[N]': {rank.text()!r}")
        papers.append(
            ArxivPaper(
                rank=int(rank_match.group(1)),
                arxiv_id=abstract.text().strip().removeprefix("arXiv:"),
                title=_without_descriptor(title),
                authors=[" ".join(a.text().split()) for a in dd.css("div.list-authors a")],
                primary_subject=" ".join(subject.text().split()),
            )
        )
    return papers
