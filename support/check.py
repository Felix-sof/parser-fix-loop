"""Deterministic checks on a drafted support answer. No model: rules a human can read.

A draft passes only if it is grounded:
- every parameter it names is in the engine's docs, unless it says it is unsupported
  (and then it must really be absent from the docs);
- what it claims about the reproduction matches what the live API actually returned;
- it leaks no key, links only to searchapi.io, and promises no money (billing is human).
"""

import os
import re
from urllib.parse import urlparse

from support.docs import Param
from support.searchapi import Repro

MAX_ANSWER_CHARS = 3000
URL = re.compile(r"https?://[^\s)>\]\"'`]+")
BACKTICKED = re.compile(r"`([a-z][a-z0-9_]{1,39})(?:=[^`]*)?`")
ASSIGNED = re.compile(r"(?<![\w/.?&=-])([a-z][a-z0-9_]{1,39})=")
WORD = re.compile(r"[a-z][a-z0-9_]{1,39}")
KEY_VALUE = re.compile(r"api_key=[A-Za-z0-9_-]{8,}")
MONEY = re.compile(
    r"\b(refund\w*|reimburs\w*|compensat\w*|discount\w*|free month|"
    r"credits? (?:to|back to|on) your account)\b",
    re.IGNORECASE,
)
ALLOWED_HOSTS = ("searchapi.io",)


def actual_claim(repro: Repro) -> str:
    if not repro.called:
        return "not_reproduced"
    if repro.error or (repro.status_code or 0) >= 400:
        return "reproduced_error"
    return "works_as_documented"


def named_params(answer: str) -> set[str]:
    text = URL.sub(" ", answer)  # query strings inside links are checked as links
    return set(BACKTICKED.findall(text)) | set(ASSIGNED.findall(text))


def problems(draft: dict, params: dict[str, Param], repro: Repro) -> list[str]:
    answer = str(draft.get("answer") or "")
    if not answer.strip():
        return ["empty answer"]
    found = []
    if len(answer) > MAX_ANSWER_CHARS:
        found.append(f"answer is {len(answer)} chars, over {MAX_ANSWER_CHARS}")

    unsupported = {str(p) for p in draft.get("unsupported_params") or []}
    # A word the docs themselves use (an engine name, a value such as `last_week`) is a
    # value, not an invented parameter.
    docs_words = set(WORD.findall(" ".join(p.description for p in params.values()).lower()))
    for name in sorted(named_params(answer) - set(params) - unsupported - docs_words):
        found.append(f"names a parameter that is not in the docs: {name}")
    for name in sorted(unsupported & set(params)):
        found.append(f"says `{name}` is unsupported, but it is documented")

    claim, actual = draft.get("repro_claim"), actual_claim(repro)
    if claim != actual:
        found.append(f"repro_claim {claim!r} does not match the reproduction ({actual})")

    key = os.environ.get("SEARCHAPI_API_KEY", "")
    if (key and key in answer) or KEY_VALUE.search(answer):
        found.append("contains a secret (an API key value)")
    for url in URL.findall(answer):
        host = (urlparse(url).hostname or "").lower()
        if not any(host == h or host.endswith("." + h) for h in ALLOWED_HOSTS):
            found.append(f"link outside searchapi.io: {host or url}")
    if MONEY.search(answer):
        found.append("promises money (refund, credit, discount): billing goes to a human")
    return found
