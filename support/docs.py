"""SearchApi engine docs: fetch one engine's docs page and parse its parameter list.

    uv run python -m support.docs google [--out evals/support/docs/google.json]

The parameter list is the ground truth the support loop checks drafts against: a draft
may only name parameters this page documents. Each parameter on the page is an
`li[id^="api-parameters-"]` holding name, status badges and description as <dd> cells.
"""

import argparse
import json
import re
import sys
from dataclasses import asdict, dataclass
from pathlib import Path

from selectolax.lexbor import LexborHTMLParser

from fetch import fetch

DOCS_URL = "https://www.searchapi.io/docs/{engine}"
ENGINE = re.compile(r"^[a-z][a-z0-9_]{1,39}$")
SNAPSHOT_DESCRIPTION_CHARS = 300  # offline snapshots keep a short excerpt, not the page


@dataclass(frozen=True)
class Param:
    name: str
    status: str  # "Required", "Optional", or badges like "Deprecated, Optional"
    description: str


def docs_url(engine: str) -> str:
    if not ENGINE.match(engine or ""):
        raise ValueError(f"not an engine name: {engine!r}")
    return DOCS_URL.format(engine=engine)


def parse_params(html: str) -> dict[str, Param]:
    params: dict[str, Param] = {}
    for item in LexborHTMLParser(html).css('li[id^="api-parameters-"]'):
        cells = item.css("dl > dd")
        code = cells[0].css_first("code") if cells else None
        if len(cells) < 3 or code is None:
            continue
        name = code.text(strip=True)
        status = ", ".join(cell.text(strip=True) for cell in cells[1:-1])
        params[name] = Param(name, status, " ".join(cells[-1].text().split()))
    return params


def params_or_raise(params: dict[str, Param]) -> dict[str, Param]:
    if not params:
        raise ValueError("no parameters found: the docs page layout may have changed")
    return params


def fetch_params(engine: str) -> dict[str, Param]:
    """One polite request (robots.txt, honest User-Agent, 15 s timeout) per engine per run."""
    url = docs_url(engine)
    return params_or_raise(parse_params(fetch(f"searchapi-docs:{engine}", url)))


def load_snapshot(path: Path) -> dict[str, Param]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    return params_or_raise({p["name"]: Param(**p) for p in raw["params"]})


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("engine")
    parser.add_argument("--out", type=Path, help="write an offline snapshot for the evals")
    args = parser.parse_args(argv)
    params = fetch_params(args.engine)
    if args.out:
        short = [
            {**asdict(p), "description": p.description[:SNAPSHOT_DESCRIPTION_CHARS]}
            for p in params.values()
        ]
        snapshot = {"engine": args.engine, "source": docs_url(args.engine), "params": short}
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(snapshot, indent=2) + "\n", encoding="utf-8")
    for p in params.values():
        print(f"{p.name:24} {p.status:24} {p.description[:70]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
