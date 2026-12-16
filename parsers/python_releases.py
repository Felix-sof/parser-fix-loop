"""python.org downloads page (www.python.org/downloads/) -> list[PythonRelease]."""

import re
from datetime import date
from urllib.parse import urljoin

from selectolax.lexbor import LexborHTMLParser as HTMLParser

from parsers.base import ParseError
from schemas import PythonRelease

BASE_URL = "https://www.python.org/"
# Django's "N j, Y" date format: AP-style months ("Jan.", "Sept.", "March", "June").
_DATE = re.compile(r"^([A-Za-z]+)\.? (\d{1,2}), (\d{4})$")
_MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")


def _release_date(text: str) -> date:
    match = _DATE.match(" ".join(text.split()))
    if match is None or match.group(1)[:3].lower() not in _MONTHS:
        raise ParseError(f"release date is not 'Mon. D, YYYY': {text!r}")
    month = _MONTHS.index(match.group(1)[:3].lower()) + 1
    return date(int(match.group(3)), month, int(match.group(2)))


def parse(html: str) -> list[PythonRelease]:
    tree = HTMLParser(html)
    releases = []
    # The page has two such lists; the one under "Looking for a specific release?".
    for row in tree.css("div.download-list-widget ol.list-row-container > li"):
        link = row.css_first("span.release-number a")
        when = row.css_first("span.release-date")
        if link is None or when is None or not link.attributes.get("href"):
            raise ParseError(f"release row without a version link or date: {row.html[:200]}")
        name = " ".join(link.text().split())
        if not name.startswith("Python "):
            raise ParseError(f"release link is not 'Python <version>': {name!r}")
        releases.append(
            PythonRelease(
                version=name.removeprefix("Python "),
                release_date=_release_date(when.text()),
                url=urljoin(BASE_URL, link.attributes["href"]),
            )
        )
    return releases
