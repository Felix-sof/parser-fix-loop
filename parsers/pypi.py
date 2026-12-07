"""PyPI project page (pypi.org/project/<name>/) -> [PyPIRelease]."""

from datetime import datetime

from selectolax.lexbor import LexborHTMLParser as HTMLParser

from parsers.base import ParseError
from schemas import PyPIRelease


def _release_time(tree: HTMLParser) -> str:
    """The datetime attribute of the <time> next to the 'Released:' label."""
    for label in tree.css("strong"):
        if label.text().strip() == "Released:":
            time = label.parent.css_first("time") if label.parent else None
            if time is not None and time.attributes.get("datetime"):
                return time.attributes["datetime"]
    raise ParseError("no 'Released:' <time datetime=...> on the page")


def parse(html: str) -> list[PyPIRelease]:
    tree = HTMLParser(html)
    header = tree.css_first("h1.project-header__name, h1.package-header__title")
    if header is None:
        raise ParseError("no project header <h1>")
    parts = header.text().split()
    if len(parts) != 2:
        raise ParseError(f"header is not '<name> <version>': {header.text()!r}")
    name, version = parts
    summary_node = tree.css_first("p.project-header__summary")
    summary = " ".join(summary_node.text().split()) if summary_node else None
    released = datetime.strptime(_release_time(tree), "%Y-%m-%dT%H:%M:%S%z")
    return [PyPIRelease(name=name, version=version, summary=summary or None, release_date=released)]
