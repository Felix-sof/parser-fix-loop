"""Reproduce a customer's request against the live SearchApi API, once.

The key comes only from the SEARCHAPI_API_KEY environment variable and goes in the
Authorization header, never in the URL (URLs end up in logs and exception messages).
Parameters come from the model's reading of an untrusted ticket, so they are filtered:
plain names only, bounded values, and never an api_key. The free plan has 100 searches,
so the support loop makes at most one call per ticket. (robots.txt disallows /api/ for
crawlers; this is authenticated use of the product, not crawling.)
"""

import os
import re
from dataclasses import dataclass, field

import httpx

API_URL = "https://www.searchapi.io/api/v1/search"
TIMEOUT_S = 30.0
PARAM_NAME = re.compile(r"^[a-z][a-z0-9_]{0,39}$")
MAX_VALUE_CHARS = 500


@dataclass
class Repro:
    called: bool = False
    status_code: int | None = None
    error: str | None = None
    result_counts: dict[str, int] = field(default_factory=dict)  # e.g. organic_results: 10
    dropped: list[str] = field(default_factory=list)  # params not sent, and why it matters
    note: str = ""


def _clean(params: dict) -> tuple[dict[str, str], list[str]]:
    sent, dropped = {}, []
    for name, value in params.items():
        value = str(value)
        if name == "api_key" or not PARAM_NAME.match(name) or len(value) > MAX_VALUE_CHARS:
            dropped.append(name)
        else:
            sent[name] = value
    return sent, dropped


def reproduce(params: dict, transport: httpx.BaseTransport | None = None) -> Repro:
    key = os.environ.get("SEARCHAPI_API_KEY", "")
    sent, dropped = _clean(params)
    if not key:
        return Repro(dropped=dropped, note="SEARCHAPI_API_KEY is not set: not reproduced")
    try:
        with httpx.Client(timeout=TIMEOUT_S, transport=transport) as client:
            response = client.get(API_URL, params=sent, headers={"Authorization": f"Bearer {key}"})
    except httpx.HTTPError as exc:  # the message may hold the URL; the URL holds no key
        return Repro(dropped=dropped, note=f"request failed: {type(exc).__name__}")
    try:
        body = response.json()
    except ValueError:
        body = {}
    error = body.get("error") if isinstance(body, dict) else None
    counts = {k: len(v) for k, v in body.items() if isinstance(v, list)} if body else {}
    return Repro(
        called=True,
        status_code=response.status_code,
        error=str(error)[:500] if error else None,
        result_counts=counts,
        dropped=dropped,
    )
