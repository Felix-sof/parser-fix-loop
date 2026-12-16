"""RubyGems gem page (rubygems.org/gems/<name>) -> [RubyGem].

The page is styled with utility classes only (no semantic class names), so this parser
leans on document structure and on the visible labels ("Total downloads").
"""

from datetime import datetime

from selectolax.lexbor import LexborHTMLParser as HTMLParser
from selectolax.lexbor import LexborNode as Node

from parsers.base import ParseError
from schemas import RubyGem


def _next_element(node: Node) -> Node | None:
    sibling = node.next
    while sibling is not None and sibling.tag in ("-text", "_text", "-comment", "_comment"):
        sibling = sibling.next
    return sibling


def _count_after(tree: HTMLParser, label: str) -> int:
    """The number in the <p> right after the <h2> whose text is `label`."""
    for heading in tree.css("h2"):
        if " ".join(heading.text().split()).lower() == label.lower():
            value = _next_element(heading)
            if value is None or value.tag != "p":
                break
            digits = value.text().strip().replace(",", "")
            if not digits.isdigit():
                raise ParseError(f"{label!r} is not a number: {value.text()!r}")
            return int(digits)
    raise ParseError(f"no {label!r} count on the page")


def parse(html: str) -> list[RubyGem]:
    tree = HTMLParser(html)
    title = tree.css_first("h1")
    if title is None:
        raise ParseError("no gem name <h1>")
    details = _next_element(title)  # the row under the name: <code>version</code> + date
    version = details.css_first("code") if details is not None else None
    if version is None:
        raise ParseError("no version <code> under the gem name")
    when = " ".join(details.text().replace(version.text(), "", 1).split())
    try:
        released = datetime.strptime(when, "%B %d, %Y").date()
    except ValueError as exc:
        raise ParseError(f"release date is not 'Month DD, YYYY': {when!r}") from exc
    return [
        RubyGem(
            name=title.text().strip(),
            version=version.text().strip(),
            release_date=released,
            total_downloads=_count_after(tree, "Total downloads"),
            version_downloads=_count_after(tree, "For this version"),
        )
    ]
