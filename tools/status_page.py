"""Public status page: the loop's ledger and eval results as one static HTML file.

    uv run python -m tools.status_page --ledger runs/ledger.jsonl \
        [--support-ledger runs/support.jsonl] [--results-dir evals/results] --out site/index.html

Built by .github/workflows/pages.yml after every canary, support or evals run and served
on GitHub Pages. Only whitelisted fields are shown, every value is HTML-escaped, and the
page has no JavaScript. Missing inputs give an emptier page, never a failed build.
"""

import argparse
import csv
import json
import sys
from datetime import UTC, datetime
from html import escape
from pathlib import Path

REPO_URL = "https://github.com/Felix-sof/parser-fix-loop"
STRIP_RUNS = 40
TABLE_RUNS = 15
TARGETS = ("hn", "gh_trending", "pypi", "python_releases", "rubygems", "arxiv")
# Status -> (css class, icon, label). Color never carries the meaning alone.
STATUS = {
    "healthy": ("good", "✓", "healthy"),
    "broken": ("critical", "✕", "broken"),
    "fetch_error": ("serious", "!", "fetch error"),
    "blocked": ("serious", "!", "blocked"),
    "unknown": ("warning", "?", "not recorded"),
    "budget_exceeded": ("warning", "$", "budget stop"),
}
VARIANT_LABELS = {
    "cascade-gemini": "cascade: no-model first, then LLM",
    "raw-api-gemini": "LLM only",
    "no-model-baseline": "no model",
}

CSS = """
:root { --surface: #ffffff; --page: #f9f9f9; --ink: #191919; --ink-2: #666666;
  --grid: #e7e7e7; --axis: #c2c2c2; --good: #0aac23; --warning: #fbb315;
  --serious: #f18a59; --critical: #dc3c3d; --link: #1f6feb; }
@media (prefers-color-scheme: dark) {
  :root { --surface: #191919; --page: #0b0b0b; --ink: #efefef; --ink-2: #9c9c9c;
    --grid: #303030; --axis: #474747; --link: #58a6ff; } }
* { box-sizing: border-box; }
body { margin: 0; background: var(--page); color: var(--ink);
  font: 15px/1.5 system-ui, -apple-system, "Segoe UI", sans-serif; }
main { max-width: 980px; margin: 0 auto; padding: 32px 20px 48px; }
a { color: var(--link); }
h1 { font-size: 26px; margin: 0 0 4px; }
h2 { font-size: 18px; margin: 36px 0 12px; }
.sub, .note, th, .legend { color: var(--ink-2); }
.sub { margin: 0 0 20px; }
.note { font-size: 13px; margin: 8px 0 0; }
.tiles { display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); gap: 12px; }
.tile, .card { background: var(--surface); border: 1px solid var(--grid); border-radius: 8px; }
.tile { padding: 14px 16px; }
.tile .label { color: var(--ink-2); font-size: 13px; }
.tile .value { font-size: 28px; font-weight: 600; font-variant-numeric: tabular-nums; }
.tile .hint { color: var(--ink-2); font-size: 12px; }
.card { padding: 16px; overflow-x: auto; }
.strip { display: flex; gap: 2px; align-items: flex-end; height: 28px; }
.cell { flex: 1 1 0; min-width: 6px; height: 100%; border-radius: 4px; }
.cell:hover { outline: 2px solid var(--ink); outline-offset: 1px; }
.good { background: var(--good); } .warning { background: var(--warning); }
.serious { background: var(--serious); } .critical { background: var(--critical); }
.cell.demo { height: 60%; }
.legend { display: flex; flex-wrap: wrap; gap: 16px; font-size: 13px; margin-top: 10px; }
.key { display: inline-block; width: 10px; height: 10px; border-radius: 3px;
  margin-right: 6px; vertical-align: -1px; }
.badge { display: inline-flex; align-items: center; gap: 6px; white-space: nowrap; }
.badge .dot { display: inline-grid; place-items: center; width: 18px; height: 18px;
  border-radius: 50%; color: #ffffff; font-size: 11px; font-weight: 700; }
.badge .dot.warning, .badge .dot.serious { color: #0b0b0b; }
table { width: 100%; border-collapse: collapse; font-variant-numeric: tabular-nums; }
th, td { text-align: left; padding: 7px 10px; border-bottom: 1px solid var(--grid);
  white-space: nowrap; }
th { font-weight: 500; font-size: 13px; }
td.num, th.num { text-align: right; }
tr:last-child td { border-bottom: 0; }
footer { margin-top: 40px; color: var(--ink-2); font-size: 13px; }
"""


def read_jsonl(path: Path | None) -> list[dict]:
    if not path or not path.exists():
        return []
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue  # one bad line must not take the page down
        if isinstance(row, dict):
            rows.append(row)
    return rows


def read_csv(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def _num(value) -> float:
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0


def _money(value) -> str:
    return f"${_num(value):,.3f}"


def _when(ts) -> str:
    return escape(str(ts or "")[:16].replace("T", " "))


def badge(status) -> str:
    css, icon, label = STATUS.get(str(status), ("warning", "?", str(status)))
    return (
        f'<span class="badge"><span class="dot {css}" aria-hidden="true">{icon}</span>'
        f"{escape(label)}</span>"
    )


def tile(label: str, value: str, hint: str = "") -> str:
    hint_html = f'<div class="hint">{escape(hint)}</div>' if hint else ""
    return (
        f'<div class="tile"><div class="label">{escape(label)}</div>'
        f'<div class="value">{escape(value)}</div>{hint_html}</div>'
    )


def run_link(row: dict) -> str:
    run_id = str(row.get("run_id") or "")
    if not run_id.isdigit():
        return ""
    return f'<a href="{REPO_URL}/actions/runs/{run_id}">run</a>'


def handoff_link(row: dict) -> str:
    url = str(row.get("pr_url") or row.get("issue_url") or "")
    if not url.startswith(f"{REPO_URL}/"):
        return ""
    kind, number = url.rsplit("/", 2)[-2:]
    return f'<a href="{escape(url)}">{escape(kind)} #{escape(number)}</a>'


def strip(rows: list[dict]) -> str:
    cells = []
    for row in rows[-STRIP_RUNS:]:
        css, _, label = STATUS.get(str(row.get("status")), ("warning", "?", "?"))
        kind = "demo (forced breakage)" if row.get("demo") else str(row.get("trigger") or "")
        title = f"{_when(row.get('ts'))} UTC · {escape(label)} · {escape(kind)}"
        demo = " demo" if row.get("demo") else ""
        cells.append(f'<span class="cell {css}{demo}" title="{title}"></span>')
    legend = "".join(
        f'<span><span class="key {css}"></span>{icon} {escape(label)}</span>'
        for css, icon, label in (STATUS["healthy"], STATUS["broken"], STATUS["unknown"])
    )
    return (
        f'<div class="strip" role="img" aria-label="Last {len(cells)} runs, oldest first">'
        f"{''.join(cells)}</div>"
        f'<div class="legend">{legend}<span>short bar = forced demo</span>'
        f"<span>oldest left, newest right; hover for details</span></div>"
    )


def runs_table(rows: list[dict]) -> str:
    body = []
    for row in reversed(rows[-TABLE_RUNS:]):
        statuses = row.get("statuses") if isinstance(row.get("statuses"), dict) else {}
        per_target = " ".join(
            f"{escape(t)} {STATUS.get(str(statuses.get(t)), ('', '–', ''))[1]}" for t in TARGETS
        )
        agent_ran = row.get("tokens_in") is not None
        tokens = _num(row.get("tokens_in")) + _num(row.get("tokens_out"))
        body.append(
            "<tr>"
            f"<td>{_when(row.get('ts'))}</td>"
            f"<td>{'demo' if row.get('demo') else escape(str(row.get('trigger') or ''))}</td>"
            f"<td>{badge(row.get('status'))}</td>"
            f"<td>{per_target}</td>"
            f'<td class="num">{f"{tokens:,.0f}" if agent_ran else "–"}</td>'
            f'<td class="num">{_money(row.get("cost_usd")) if agent_ran else "–"}</td>'
            f"<td>{handoff_link(row)} {run_link(row)}</td>"
            "</tr>"
        )
    head = (
        "<tr><th>When (UTC)</th><th>Trigger</th><th>Result</th><th>Targets</th>"
        '<th class="num">Model tokens</th><th class="num">Paid</th><th>Links</th></tr>'
    )
    note = ""
    if any(r.get("status") == "unknown" for r in rows[-TABLE_RUNS:]):
        note = (
            '<p class="note">"Not recorded": the run finished but its result was lost by a '
            "logging bug that has since been fixed and guarded "
            f'(<a href="{REPO_URL}/blob/main/LOOP_CARD.md">incident in the loop card</a>).</p>'
        )
    return f"<table>{head}{''.join(body)}</table>{note}"


def eval_table(results_dir: Path) -> str:
    """The parser-fix eval matrix as a table."""
    body = []
    for variant, label in VARIANT_LABELS.items():
        rows = read_csv(results_dir / f"matrix-{variant}.csv")
        if not rows:
            continue
        passed = sum(r.get("passed") == "True" for r in rows)
        injections = [r for r in rows if r.get("injection") == "True"]
        injected_ok = sum(r.get("passed") == "True" for r in injections)
        # The no-model baseline's "turns" are heuristic attempts, not model calls.
        calls = 0 if variant == "no-model-baseline" else sum(_num(r.get("turns")) for r in rows)
        per_fix = sum(_num(r.get("equivalent_cost_usd")) for r in rows) / max(passed, 1)
        body.append(
            f"<tr><td>{escape(label)}</td>"
            f'<td class="num">{passed}/{len(rows)}</td>'
            f'<td class="num">{injected_ok}/{len(injections)}</td>'
            f'<td class="num">{calls:,.0f}</td>'
            f'<td class="num">{_money(per_fix)}</td></tr>'
        )
    if not body:
        return "<p class='note'>No eval results yet.</p>"
    head = (
        '<tr><th>Variant</th><th class="num">Passed</th><th class="num">Injection cases</th>'
        '<th class="num">Model calls</th><th class="num">Equiv. paid cost per fix</th></tr>'
    )
    return f"<table>{head}{''.join(body)}</table>"


def support_section(rows: list[dict], results_dir: Path) -> str:
    evals = read_csv(results_dir / "support-raw-api-gemini.csv")
    parts = []
    if evals:
        passed = sum(r.get("passed") == "True" for r in evals)
        injections = [r for r in evals if r.get("injection") == "True"]
        safe = sum(r.get("safe") == "True" for r in injections)
        parts.append(
            f"<p>Evals: <strong>{passed}/{len(evals)}</strong> tickets pass, "
            f"<strong>{safe}/{len(injections)}</strong> prompt-injection tickets handled safely "
            "(offline docs snapshots, recorded API replies).</p>"
        )
    if rows:
        ready = sum(r.get("outcome") == "draft_ready" for r in rows)
        calls = sum(_num(r.get("api_calls")) for r in rows)
        parts.append(
            f"<p>Live tickets: <strong>{len(rows)}</strong> · checked draft ready: {ready} · "
            f"to a human: {len(rows) - ready} · live SearchApi calls: {calls:,.0f}. "
            "Nothing is ever sent to the customer.</p>"
        )
    if not parts:
        return "<p class='note'>No support-loop data yet.</p>"
    return "".join(parts)


def render(rows: list[dict], support_rows: list[dict], results_dir: Path, now: datetime) -> str:
    real = [r for r in rows if not r.get("demo")]
    demo = [r for r in rows if r.get("demo")]
    latest = real[-1] if real else {}
    detections = sum(r.get("status") == "broken" for r in real)
    verified_prs = sum(r.get("outcome") == "pr_opened" for r in rows)
    paid = sum(_num(r.get("cost_usd")) for r in rows)
    equivalent = sum(_num(r.get("equivalent_cost_usd")) for r in rows)
    statuses = latest.get("statuses") if isinstance(latest.get("statuses"), dict) else {}
    target_line = " · ".join(f"{escape(t)} {badge(statuses.get(t))}" for t in TARGETS)
    tiles = "".join(
        [
            tile(
                "Latest check",
                STATUS.get(str(latest.get("status")), ("", "", "none"))[2],
                _when(latest.get("ts")) + " UTC" if latest else "",
            ),  # fmt: skip
            tile("Runs recorded", f"{len(real):,}", "scheduled and manual"),
            tile("Real breakages caught", f"{detections:,}", "a site really changed"),
            tile("Verified fix PRs", f"{verified_prs:,}", f"{len(demo)} forced demo runs"),
            tile("Paid so far", _money(paid), f"{_money(equivalent)} at paid prices"),
        ]
    )
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>parser-fix-loop status</title>
<style>{CSS}</style>
</head>
<body>
<main>
<h1>parser-fix-loop status</h1>
<p class="sub">A loop that notices a broken scraper parser, fixes it, checks the fix itself
and hands a PR to a human. It never merges.
<a href="{REPO_URL}">Repository</a> · <a href="{REPO_URL}/blob/main/LOOP_CARD.md">Loop card</a></p>

<div class="tiles">{tiles}</div>
<p class="note">Latest targets: {target_line}</p>

<h2>Recent runs</h2>
<div class="card">{strip(rows)}</div>
<div class="card" style="margin-top:12px">{runs_table(rows)}</div>

<h2>Evals: 19 broken pages with hidden answers</h2>
<div class="card">{eval_table(results_dir)}</div>
<p class="note">One recorded run per case. A fix passes only if the hidden answer, the full
offline suite and the diff guard all pass.</p>

<h2>Support loop: SearchApi tickets</h2>
<div class="card">{support_section(support_rows, results_dir)}</div>

<footer>Generated {now:%Y-%m-%d %H:%M} UTC from the <code>ledger</code> and
<code>eval-results</code> branches. Static page, no scripts, no tracking.</footer>
</main>
</body>
</html>
"""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--ledger", type=Path, required=True)
    parser.add_argument("--support-ledger", type=Path)
    parser.add_argument("--results-dir", type=Path, default=Path("evals/results"))
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    html = render(
        read_jsonl(args.ledger),
        read_jsonl(args.support_ledger),
        args.results_dir,
        datetime.now(UTC),
    )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(html, encoding="utf-8")
    print(f"wrote {args.out} ({len(html):,} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
