"""Markdown summary of the ledger. Demo (forced) runs are reported separately and never
counted as detections.

    uv run python -m loop.report --ledger runs/ledger.jsonl [--since 2026-12-01] [--merged]

--merged asks GitHub (gh) which loop PRs were merged; without it that line says
"not checked".
"""

import argparse
import statistics
import subprocess
import sys
from pathlib import Path

from loop.ledger import LEDGER_PATH, read


def _pr_merged(url: str) -> bool:
    out = subprocess.run(
        ["gh", "pr", "view", url, "--json", "state", "--jq", ".state"],
        capture_output=True, text=True, timeout=60,
    )  # fmt: skip
    return out.stdout.strip() == "MERGED"


def _median(values: list[float]) -> float | None:
    return statistics.median(values) if values else None


def _money(value: float | None) -> str:
    return f"${value:.4f}" if value is not None else "not measured yet"


def summarize(rows: list[dict], merged_check=None) -> str:
    real = [r for r in rows if not r.get("demo")]
    demo = [r for r in rows if r.get("demo")]
    agent_runs = [r for r in real if r.get("cost_usd") is not None]
    detections = [r for r in real if r.get("status") == "broken"]
    prs = [r for r in real if r.get("outcome") == "pr_opened"]
    issues = [r for r in real if r.get("outcome") == "issue_opened"]
    blocked_target_checks = sum(
        1 for r in real for status in (r.get("statuses") or {}).values() if status == "blocked"
    )
    target_checks = sum(len(r.get("statuses") or {}) for r in real)
    lead_times = [r["detect_to_handoff_s"] for r in prs if r.get("detect_to_handoff_s")]
    total_cost = sum(r.get("cost_usd") or 0 for r in real)
    equiv = [
        r["equivalent_cost_usd"] for r in agent_runs if r.get("equivalent_cost_usd") is not None
    ]
    first = min((r["ts"] for r in rows), default=None)
    last = max((r["ts"] for r in rows), default=None)

    if merged_check is None:
        merged = "not checked"
    else:
        merged = str(sum(1 for r in prs if r.get("pr_url") and merged_check(r["pr_url"])))

    lines = [
        f"# Loop report ({first[:10] if first else 'no runs'} .. {last[:10] if last else ''})",
        "",
        "Real scheduled/manual runs only. Forced demo runs are listed separately below.",
        "",
        "| Metric | Value |",
        "|---|---|",
        f"| Runs | {len(real)} |",
        f"| Runs where no parser broke | {sum(r.get('status') != 'broken' for r in real)} |",
        f"| Target checks blocked by the site (no agent run) | "
        f"{blocked_target_checks} of {target_checks} |",
        f"| Detections (a parser really broke) | {len(detections)} |",
        f"| PRs opened | {len(prs)} |",
        f"| PRs merged | {merged} |",
        f"| Failed fixes (issue opened) | {len(issues)} |",
        f"| Total model cost | {_money(total_cost) if agent_runs else '$0 (no agent runs)'} |",
        f"| Median cost per agent run | {_money(_median([r['cost_usd'] for r in agent_runs]))} |",
        f"| Median equivalent paid cost per agent run | {_money(_median(equiv))} |",
        "| Median time detection -> PR | "
        + (f"{_median(lead_times) / 60:.1f} min" if lead_times else "not measured yet")
        + " |",
    ]
    if demo:
        demo_prs = [r for r in demo if r.get("outcome") == "pr_opened"]
        lines += [
            "",
            "## Demo runs (forced breakage, not detections)",
            "",
            "| When | Target | Variant | Outcome | Cost | Equiv. paid cost | Turns "
            "| Detection -> handoff |",
            "|---|---|---|---|---|---|---|---|",
        ]
        for r in demo:
            lead = r.get("detect_to_handoff_s")
            lines.append(
                f"| {r['ts'][:16]} | {r.get('target')} | {r.get('variant')} "
                f"| {r.get('outcome')} {r.get('pr_url') or r.get('issue_url') or ''} "
                f"| {_money(r.get('cost_usd'))} | {_money(r.get('equivalent_cost_usd'))} "
                f"| {r.get('turns')} "
                f"| {f'{lead / 60:.1f} min' if lead else 'n/a'} |"
            )
        lines.append(f"\n{len(demo_prs)} of {len(demo)} demo runs ended in a verified PR.")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--ledger", type=Path, default=LEDGER_PATH)
    parser.add_argument("--since", default="", help="only rows with ts >= this (YYYY-MM-DD)")
    parser.add_argument("--merged", action="store_true", help="ask gh which PRs merged")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args(argv)
    rows = [r for r in read(args.ledger) if r.get("ts", "") >= args.since]
    text = summarize(rows, _pr_merged if args.merged else None)
    if args.out:
        args.out.write_text(text, encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
