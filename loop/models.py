"""Read loop/models.toml: providers, variants, and the paid price table.

Also decides whether a variant may run here (key present, budget, CI or local) and
what a run would have cost on a paid tier ("equivalent paid cost").
"""

import os
import tomllib
from dataclasses import dataclass, fields, replace
from datetime import UTC, date, datetime
from functools import cache
from pathlib import Path

CONFIG_PATH = Path(__file__).with_name("models.toml")


@dataclass(frozen=True)
class Provider:
    name: str
    base_url: str
    api_key_env: str
    model: str
    free_tier: bool
    local_only: bool
    min_interval_s: float
    max_retries: int
    backoff_base_s: float
    backoff_max_s: float
    eval_sleep_s: float


@dataclass(frozen=True)
class Variant:
    name: str
    kind: str  # "raw-api" | "baseline" | "cascade" | "claude-code"
    model: str
    provider: Provider | None = None
    tools: int = 1  # raw-api tool set (loop/raw_agent.TOOL_SETS)

    @property
    def paid(self) -> bool:
        """True if a run costs real money (Claude Code, or a provider without a free tier)."""
        if self.kind == "baseline":
            return False
        if self.kind == "claude-code":
            return True
        return not (self.provider and self.provider.free_tier)

    @property
    def provider_name(self) -> str:
        if self.provider:
            return self.provider.name
        return "anthropic" if self.kind == "claude-code" else "none"


@cache
def _config() -> dict:
    return tomllib.loads(CONFIG_PATH.read_text(encoding="utf-8"))


def providers() -> dict[str, Provider]:
    return {name: Provider(name=name, **raw) for name, raw in _config()["providers"].items()}


def variants() -> dict[str, Variant]:
    found = {}
    settings = {f.name for f in fields(Provider)} - {"name"}
    for name, raw in _config()["variants"].items():
        provider = providers()[raw["provider"]] if "provider" in raw else None
        if provider is not None:  # a variant may override the model or any setting
            provider = replace(provider, **{k: v for k, v in raw.items() if k in settings})
        model = raw.get("model") or (provider.model if provider else "none")
        found[name] = Variant(
            name=name, kind=raw["kind"], model=model, provider=provider, tools=raw.get("tools", 1)
        )
    return found


def unavailable_reason(variant: Variant, run_budget_usd: float) -> str | None:
    """Why this variant must be skipped here, or None if it may run."""
    in_ci = os.environ.get("GITHUB_ACTIONS") == "true"
    if variant.kind == "claude-code":
        if not os.environ.get("ANTHROPIC_API_KEY"):
            return "ANTHROPIC_API_KEY is not set (Claude variants are paid; budget is $0)"
        if run_budget_usd <= 0:
            return "paid variant and the run budget is $0"
    provider = variant.provider
    if provider is None:
        return None
    if provider.local_only and in_ci:
        return f"{provider.name} is local-only and never runs in CI"
    if provider.api_key_env and not os.environ.get(provider.api_key_env):
        return f"{provider.api_key_env} is not set"
    if not provider.free_tier and run_budget_usd <= 0:
        return "paid provider and the run budget is $0"
    return None


def price(model: str, on: date | None = None) -> dict | None:
    """Paid price in effect on `on` (default today): {input, output, source, checked}."""
    entry = _config().get("pricing", {}).get(model)
    if not entry:
        return None
    on = on or datetime.now(UTC).date()
    periods = sorted(entry["periods"], key=lambda p: p["from"])
    current = [p for p in periods if p["from"] <= on] or periods[:1]
    return {
        "input": current[-1]["input"],
        "output": current[-1]["output"],
        "source": entry["source"],
        "checked": str(entry["checked"]),
    }


def equivalent_cost(model: str, tokens_in: int, tokens_out: int, on: date | None = None):
    """What these tokens would cost on the paid tier, in USD; None if there is no price."""
    found = price(model, on)
    if found is None:
        return None
    return round((tokens_in * found["input"] + tokens_out * found["output"]) / 1_000_000, 6)
