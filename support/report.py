"""Job summary for one support ticket: outcome, check problems, and the draft for review.

    uv run python -m support.report OUT_DIR >> "$GITHUB_STEP_SUMMARY"

The draft is model output written from an untrusted ticket, so it is shown inside a code
fence longer than any backtick run in it: no link, image or HTML in it is rendered.
"""

import json
import re
import sys
from pathlib import Path


def _fenced(text: str) -> str:
    longest = max((len(run) for run in re.findall(r"`+", text)), default=0)
    fence = "`" * max(3, longest + 1)
    return f"{fence}text\n{text.rstrip()}\n{fence}"


def _cell(value) -> str:
    """A table cell as a code span: model-chosen text (engine, hosts) never renders."""
    text = re.sub(r"[`|\r\n]", " ", str(value))[:300]
    return f"`{text}`"


def summary(out_dir: Path) -> str:
    result_path = out_dir / "result.json"
    if not result_path.exists():
        return "## Support ticket\n\nNo result: the draft job failed before writing one.\n"
    r = json.loads(result_path.read_text("utf-8"))
    repro = r.get("repro") or {}
    lines = [
        f"## Support ticket {_cell(r.get('ticket'))}: {r.get('outcome')}",
        "",
        "| | |",
        "|---|---|",
        f"| Category | {_cell(r.get('category'))} |",
        f"| Engine | {_cell(r.get('engine'))} |",
        f"| Live API calls | {r.get('api_calls')} |",
        f"| Reproduction | {_cell(repro.get('note') or repro.get('status_code'))} |",
        f"| Instructions found in ticket | {r.get('instructions_in_ticket')} |",
        f"| Reason | {_cell(r.get('reason') or '-')} |",
        f"| Tokens in / out | {r.get('tokens_in')} / {r.get('tokens_out')} |",
        f"| Equivalent paid cost | ${r.get('equivalent_cost_usd') or 0:.4f} |",
    ]
    for problem in r.get("problems") or []:
        lines.append(f"| Check problem | {_cell(problem)} |")
    draft = out_dir / "draft.md"
    if draft.exists():
        lines += ["", "### Draft (not sent; a human reviews and replies)", ""]
        lines.append(_fenced(draft.read_text("utf-8")))
    return "\n".join(line.replace("\r", "") for line in lines) + "\n"


if __name__ == "__main__":
    sys.stdout.write(summary(Path(sys.argv[1])))
