"""Live canaries: fetch each real page once, parse, check invariants (no exact match).

    uv run pytest -m live

A broken parse saves the page to snapshots/<target>/<ts>.html and writes failure.json.
A blocked or failed fetch is skipped: it is not evidence that the parser is broken.
"""

import pytest

from loop.canary import check_live, write_failure
from targets import TARGETS


@pytest.mark.live
@pytest.mark.parametrize("name", sorted(TARGETS))
def test_canary(name: str) -> None:
    result = check_live(TARGETS[name])
    if result.status in ("blocked", "fetch_error"):
        pytest.skip(f"{result.status}: {result.detail}")
    if result.status == "broken":
        write_failure([result])
    assert result.status == "healthy", f"{result.error_type}:\n{result.detail}"
