"""Live canary: fetch one target, parse, check invariants, snapshot the page on failure.

Statuses:
  healthy      parse succeeded and every invariant holds
  broken       the page arrived but the parser crashed or an invariant failed -> fixable
  blocked      the site served a challenge / rate limit -> not a parser problem, no agent
  fetch_error  network or HTTP error -> not a parser problem, no agent
"""

import json
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path

from fetch import Blocked, FetchError, fetch
from targets import Target, evaluate

SNAPSHOT_DIR = Path("snapshots")
FAILURE_FILE = Path("failure.json")


@dataclass
class CanaryResult:
    target: str
    status: str
    ts: str
    error_type: str | None = None
    detail: str = ""
    snapshot: str | None = None
    item_count: int = 0


def _now() -> datetime:
    return datetime.now(UTC)


def check_live(target: Target, snapshot_dir: Path = SNAPSHOT_DIR) -> CanaryResult:
    now = _now()
    ts = now.isoformat(timespec="seconds")
    try:
        html = fetch(target.name, target.url)
    except Blocked as exc:
        return CanaryResult(target.name, "blocked", ts, type(exc).__name__, str(exc))
    except FetchError as exc:
        return CanaryResult(target.name, "fetch_error", ts, type(exc).__name__, str(exc))

    verdict = evaluate(target, html)
    if verdict.ok:
        return CanaryResult(target.name, "healthy", ts, item_count=verdict.item_count)

    path = snapshot_dir / target.name / f"{now:%Y%m%dT%H%M%SZ}.html"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(html, encoding="utf-8", newline="")
    return CanaryResult(
        target.name,
        "broken",
        ts,
        verdict.error_type,
        verdict.detail,
        snapshot=path.as_posix(),
        item_count=verdict.item_count,
    )


def write_failure(results: list[CanaryResult], path: Path = FAILURE_FILE) -> list[CanaryResult]:
    """Write the broken results to failure.json. Returns them (empty list: nothing written)."""
    broken = [r for r in results if r.status == "broken"]
    if broken:
        payload = {
            "ts": _now().isoformat(timespec="seconds"),
            "failures": [asdict(r) for r in broken],
        }
        path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return broken
