"""Parse the 3 live pages and compare the result to independent sources.

    uv run python -m tools.live_accuracy [--out DIR]

The canary's invariants say whether a parse looks sane. This says whether it is right:
- Hacker News: every parsed story against the official HN API (title, URL, author,
  points, comments), fetched right after the page;
- PyPI: name, version, summary and release time against PyPI's JSON API;
- GitHub Trending has no API: counts and internal consistency only.

One page request per target through fetch.py (robots.txt, honest User-Agent, 15 s
timeout), plus one API call per HN story and one for PyPI. Manual tool, not part of the
loop. Saves the pages and parsed items to --out.
"""

import argparse
import json
import sys
import tempfile
from collections import Counter
from pathlib import Path

import httpx

from fetch import TIMEOUT_S, USER_AGENT, fetch
from targets import TARGETS, evaluate

HN_ITEM_API = "https://hacker-news.firebaseio.com/v0/item/{id}.json"
PYPI_JSON_API = "https://pypi.org/pypi/{name}/json"


def compare_hn(items: list, client: httpx.Client) -> dict:
    fields = (("title", "title"), ("url", "url"), ("author", "by"))
    matches = Counter()
    mismatches, points_diff, comments_diff = [], Counter(), Counter()
    for item in items:
        api = client.get(HN_ITEM_API.format(id=item.id)).json() or {}
        # Ask/Show HN posts have no url in the API; the page links to the item itself.
        expected = {
            **api,
            "url": api.get("url") or f"https://news.ycombinator.com/item?id={item.id}",
        }
        for ours, theirs in fields:
            if getattr(item, ours) == expected.get(theirs):
                matches[ours] += 1
            else:
                mismatches.append((item.id, ours, getattr(item, ours), expected.get(theirs)))
        if item.points is not None:
            points_diff[(api.get("score") or 0) - item.points] += 1
        if item.comments is not None:
            comments_diff[(api.get("descendants") or 0) - item.comments] += 1
    return {
        "stories": len(items),
        "exact_matches": dict(matches),
        "mismatches": mismatches,
        "points_api_minus_page": dict(points_diff),
        "comments_api_minus_page": dict(comments_diff),
    }


def compare_pypi(items: list, client: httpx.Client) -> dict:
    item = items[0]
    info = client.get(PYPI_JSON_API.format(name=item.name)).json()
    uploads = [f["upload_time_iso_8601"] for f in info["releases"].get(item.version, [])]
    return {
        "version": (item.version, info["info"]["version"]),
        "summary": (item.summary, info["info"]["summary"]),
        "release": (item.release_date.isoformat(), min(uploads) if uploads else None),
    }


def describe_gh(items: list) -> dict:
    return {
        "repos": len(items),
        "without_description": sum(i.description is None for i in items),
        "without_language": sum(i.language is None for i in items),
        "stars_gained_above_total": [i.full_name for i in items if i.stars_gained > i.stars],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, default=Path(tempfile.mkdtemp(prefix="live-")))
    args = parser.parse_args(argv)
    args.out.mkdir(parents=True, exist_ok=True)
    report = {}
    with httpx.Client(headers={"User-Agent": USER_AGENT}, timeout=TIMEOUT_S) as client:
        for name, target in TARGETS.items():
            html = fetch(name, target.url)
            (args.out / f"{name}.html").write_text(html, encoding="utf-8")
            verdict = evaluate(target, html)
            entry = {"canary": "healthy" if verdict.ok else verdict.error_type}
            report[name] = entry
            if not verdict.ok:
                entry["detail"] = verdict.detail[:1000]
                continue
            items = list(target.parse(html))
            dumped = [i.model_dump(mode="json") for i in items]
            (args.out / f"{name}.json").write_text(json.dumps(dumped, indent=2), "utf-8")
            if name == "hn":
                entry.update(compare_hn(items, client))
            elif name == "pypi":
                entry.update(compare_pypi(items, client))
            else:
                entry.update(describe_gh(items))
    print(json.dumps(report, indent=2, default=str))
    print(f"pages and parsed items: {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
