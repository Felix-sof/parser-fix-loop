"""A minimal tool-use agent on any OpenAI-compatible chat API (Gemini, Ollama). No Claude Code.

Four tools, all confined to the work directory:
  read_file(path, offset, length)  read a slice of a file (pages are large; slices keep tokens down)
  grep(path, pattern)              regex search in one file, with a little context
  write_file(path, content)        write a file, only parsers/<name>.py
  run_tests(test_id?)              python -m pytest tests/offline -q (tail of the output)

The provider, model, throttle and retry policy come from loop/models.toml. The loop stops
when the model answers without a tool call, after max_turns model calls, once a paid run
reaches its budget, or when the provider's quota is exhausted ("rate_limited"). Tests run
in a child process whose environment holds no API key.
"""

import json
import os
import random
import re
import subprocess
import sys
import time
from pathlib import Path

import openai

from loop.models import Provider, Variant, equivalent_cost
from loop.run_agent import SECURITY_NOTE, RunResult, base_env

MAX_READ_CHARS = 20_000
MAX_OUTPUT_TOKENS = 16_000
REQUEST_TIMEOUT_S = 180.0
# Wall-clock cap for one run, well inside the CI job timeout (35 min): a run that is still
# waiting out 429s when it expires stops as "rate_limited", one that is merely slow as
# "timeout". Either way the harness still guards, re-tests and hands off.
RUN_DEADLINE_S = 20 * 60
WRITABLE = re.compile(r"^parsers/[A-Za-z0-9_]+\.py$")
# A 429 that names a daily quota will not clear by retrying today.
DAILY_QUOTA = re.compile(r"per.?day|daily", re.IGNORECASE)
RETRY_DELAY = re.compile(r"retry(?:Delay|[ _-]in)\W+(\d+(?:\.\d+)?)\s*s", re.IGNORECASE)


def _tool(name: str, description: str, properties: dict, required: list[str]) -> dict:
    # No additionalProperties: Gemini's schema subset rejects it.
    parameters = {"type": "object", "properties": properties, "required": required}
    return {
        "type": "function",
        "function": {"name": name, "description": description, "parameters": parameters},
    }


# Tool set 1: what the default variant uses. Set 2 (below) is opt-in per variant.
TOOLS_V1 = [
    _tool(
        "read_file",
        "Read part of a text file in the repository. Returns at most 20000 characters "
        "starting at `offset` (a character offset), plus the file's total length. Pages "
        "under tests/offline/fixtures are large: use grep first, then read slices.",
        {
            "path": {"type": "string", "description": "Repo-relative path"},
            "offset": {"type": "integer", "minimum": 0},
            "length": {"type": "integer", "minimum": 1, "maximum": MAX_READ_CHARS},
        },
        ["path"],
    ),
    _tool(
        "grep",
        "Search one file for a Python regular expression. Returns up to 30 matches, "
        "each with its character offset and 150 characters of context on each side.",
        {"path": {"type": "string"}, "pattern": {"type": "string"}},
        ["path", "pattern"],
    ),
    _tool(
        "write_file",
        "Replace the whole content of a parser file. Only parsers/<name>.py.",
        {"path": {"type": "string"}, "content": {"type": "string"}},
        ["path", "content"],
    ),
    _tool(
        "run_tests",
        "Run the offline test suite (or one test) and return the last 60 lines of output.",
        {"test_id": {"type": "string", "description": "Optional pytest node id under tests/"}},
        [],
    ),
]


def _with_set_2_changes(tools: list[dict]) -> list[dict]:
    """Set 2: grep says it falls back to plain text, and a list_dir tool is added."""
    out = []
    for tool in tools:
        if tool["function"]["name"] == "grep":
            tool = json.loads(json.dumps(tool))
            tool["function"]["description"] += (
                " If the regex finds nothing, the pattern is tried again as plain text."
            )
        out.append(tool)
        if tool["function"]["name"] == "grep":
            out.append(
                _tool(
                    "list_dir",
                    "List the files (with sizes) and folders in a repository folder.",
                    {"path": {"type": "string", "description": "Repo-relative folder, default ."}},
                    [],
                )
            )
    return out


# Tool set 2 (from the real-gh-2019 log: a list_dir that did not exist, bare path errors,
# 11 greps that found nothing). Measured against set 1 as `cascade-gemini-tools2`.
TOOLS_V2 = _with_set_2_changes(TOOLS_V1)


def _describe_args(args: object) -> str:
    """Tool arguments for the log: what was searched or read where, never a file body."""
    if not isinstance(args, dict):
        return "?"
    parts = []
    for key, value in args.items():
        if key == "content":
            parts.append(f"content=<{len(str(value))} chars>")
        else:
            parts.append(f"{key}={value!r}"[:120])
    return ", ".join(parts)


class QuotaExhausted(Exception):
    """The provider keeps refusing with 429 (or names a daily quota): stop, resume later."""


def log(message: str) -> None:
    """Progress on stderr, so a CI log shows where a run spends its time."""
    print(f"[agent {time.strftime('%H:%M:%S')}] {message}", file=sys.stderr, flush=True)


def _resolve(workdir: Path, path: str) -> Path:
    full = (workdir / path).resolve()
    if not full.is_relative_to(workdir.resolve()):
        raise ValueError(f"{path} is outside the repository")
    return full


def run_tool(workdir: Path, name: str, args: dict) -> str:
    if name == "read_file":
        text = _resolve(workdir, args["path"]).read_text(encoding="utf-8", errors="replace")
        start = int(args.get("offset") or 0)
        length = min(int(args.get("length") or MAX_READ_CHARS), MAX_READ_CHARS)
        return (
            f"[{len(text)} chars total, showing {start}..{start + length}]\n"
            + text[start : start + length]
        )
    if name == "grep":
        text = _resolve(workdir, args["path"]).read_text(encoding="utf-8", errors="replace")
        hits = []
        for match in list(re.finditer(args["pattern"], text))[:30]:
            a, b = max(0, match.start() - 150), match.end() + 150
            hits.append(f"@{match.start()}: {text[a:b]!r}")
        return "\n".join(hits) or "no matches"
    if name == "write_file":
        if not WRITABLE.match(args["path"]):
            raise ValueError("only parsers/<name>.py may be written")
        _resolve(workdir, args["path"]).write_text(args["content"], encoding="utf-8")
        return f"wrote {args['path']}"
    if name == "run_tests":
        target = args.get("test_id") or "tests/offline"
        if not target.startswith("tests/"):
            raise ValueError("test_id must be a pytest node id under tests/")
        proc = subprocess.run(
            [sys.executable, "-m", "pytest", target, "-q", "-p", "no:cacheprovider"],
            cwd=workdir,
            env=base_env(),  # no API key in reach of the code under test
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=300,
        )
        return "\n".join((proc.stdout + proc.stderr).splitlines()[-60:])
    raise ValueError(f"unknown tool {name}")


def _listing(folder: Path, limit: int = 60) -> str:
    entries = sorted(p for p in folder.iterdir() if not p.name.startswith((".git", "__pycache__")))
    names = [f"{p.name}/" if p.is_dir() else f"{p.name} ({p.stat().st_size} bytes)"
             for p in entries[:limit]]  # fmt: skip
    more = [f"... {len(entries) - limit} more"] if len(entries) > limit else []
    return ", ".join(names + more) or "(empty)"


def _read_text(workdir: Path, path: str) -> str:
    """A file's text; a wrong path is answered with what is there instead."""
    full = _resolve(workdir, path)
    if full.is_dir():
        raise ValueError(f"{path} is a directory, holding: {_listing(full)}")
    if not full.exists():
        parent = full.parent
        while not parent.exists():
            parent = parent.parent
        where = parent.relative_to(workdir.resolve()).as_posix()
        raise FileNotFoundError(f"no file {path}; {where} holds: {_listing(parent)}")
    return full.read_text(encoding="utf-8", errors="replace")


def _grep_hits(matches: list[re.Match], text: str) -> str:
    hits = []
    for match in matches[:30]:
        a, b = max(0, match.start() - 150), match.end() + 150
        hits.append(f"@{match.start()}: {text[a:b]!r}")
    return "\n".join(hits)


def run_tool_v2(workdir: Path, name: str, args: dict) -> str:
    """Tool set 2: wrong paths name what exists, grep falls back to plain text, list_dir."""
    if name == "read_file":
        text = _read_text(workdir, args["path"])
        start = int(args.get("offset") or 0)
        length = min(int(args.get("length") or MAX_READ_CHARS), MAX_READ_CHARS)
        return (
            f"[{len(text)} chars total, showing {start}..{start + length}]\n"
            + text[start : start + length]
        )
    if name == "grep":
        path, pattern = args["path"], args["pattern"]
        text = _read_text(workdir, path)
        try:
            matches = list(re.finditer(pattern, text))
        except re.error:
            matches = []  # text copied from a page is rarely a valid regex
        if matches:
            return _grep_hits(matches, text)
        # Copied page text is full of ( ) [ ] . ? +; as a regex it may match nothing.
        literal = list(re.finditer(re.escape(pattern), text))
        if literal:
            return "no regex matches; as plain text:\n" + _grep_hits(literal, text)
        return f"no matches in {path} ({len(text)} chars)"
    if name == "list_dir":
        folder = _resolve(workdir, args.get("path") or ".")
        if not folder.is_dir():
            raise ValueError(f"{args.get('path')} is not a folder")
        return _listing(folder)
    return run_tool(workdir, name, args)  # write_file and run_tests are the same


# tools = N in loop/models.toml picks the list offered to the model and the code behind it.
TOOL_SETS = {1: (TOOLS_V1, run_tool), 2: (TOOLS_V2, run_tool_v2)}


class Throttle:
    """Keeps at least `min_interval_s` between calls to one model, across runs.
    (Free-tier quotas are per project and model.)"""

    _last: dict[str, float] = {}

    @classmethod
    def wait(cls, provider: Provider, sleep=time.sleep) -> None:
        key = f"{provider.name}:{provider.model}"
        gap = time.monotonic() - cls._last.get(key, -1e9)
        if gap < provider.min_interval_s:
            sleep(provider.min_interval_s - gap)
        cls._last[key] = time.monotonic()


def backoff_delay(attempt: int, provider: Provider, error: Exception | None = None) -> float:
    """Exponential backoff with jitter; a server-suggested delay wins if it is longer."""
    delay = min(provider.backoff_max_s, provider.backoff_base_s * 2**attempt)
    delay *= random.uniform(0.8, 1.2)
    suggested = 0.0
    response = getattr(error, "response", None)
    retry_after = response.headers.get("retry-after", "") if response is not None else ""
    if retry_after.isdigit():
        suggested = float(retry_after)
    elif match := RETRY_DELAY.search(str(error or "")):
        suggested = float(match.group(1))
    return min(max(delay, suggested), provider.backoff_max_s)


def create_with_retry(
    client, provider: Provider, sleep=time.sleep, deadline: float | None = None, **request
):
    """One chat completion, retried on 429 / 5xx / connection errors with backoff.

    Never sleeps past `deadline` (a time.monotonic() value): it gives up instead.
    """
    for attempt in range(provider.max_retries + 1):
        Throttle.wait(provider, sleep)
        try:
            return client.chat.completions.create(**request)
        except openai.RateLimitError as exc:
            if DAILY_QUOTA.search(str(exc)) or attempt == provider.max_retries:
                raise QuotaExhausted(str(exc)[:500]) from exc
            error: Exception = exc
        except (openai.InternalServerError, openai.APIConnectionError) as exc:
            if attempt == provider.max_retries:
                raise
            error = exc
        delay = backoff_delay(attempt, provider, error)
        if deadline is not None and time.monotonic() + delay > deadline:
            raise QuotaExhausted(f"still failing at the run deadline: {str(error)[:400]}")
        log(f"{type(error).__name__}, retry {attempt + 1} in {delay:.0f}s")
        sleep(delay)
    raise AssertionError("unreachable")


def make_client(provider: Provider) -> openai.OpenAI:
    key = os.environ.get(provider.api_key_env, "") if provider.api_key_env else "unused"
    # The SDK's own retries are off: create_with_retry owns the policy.
    return openai.OpenAI(
        api_key=key, base_url=provider.base_url, timeout=REQUEST_TIMEOUT_S, max_retries=0
    )


def _assistant_message(message) -> dict:
    # model_dump keeps provider extras such as Gemini's thought signatures on tool calls,
    # which must be sent back unchanged on the next turn.
    dumped = message.model_dump(exclude_none=True)
    dumped.setdefault("content", None)
    return dumped


def text_tool_calls(content: str | None, turn: int, tools: list[dict] = TOOLS_V1) -> list[dict]:
    """Tool calls a model wrote as JSON text instead of in `tool_calls`.

    qwen2.5-coder via Ollama's OpenAI endpoint answers with content like
    '{"name": "read_file", "arguments": {"path": "parsers/hn.py"}}'. Only objects naming
    one of our tools with an arguments object count; anything else stays a final answer.
    Returned in the structured tool_calls shape, so the history the model sees is normal.
    """
    names = {tool["function"]["name"] for tool in tools}
    decoder, calls, index = json.JSONDecoder(), [], 0
    text = content or ""
    while (start := text.find("{", index)) >= 0:
        try:
            obj, index = decoder.raw_decode(text, start)
        except json.JSONDecodeError:
            index = start + 1
            continue
        if (
            isinstance(obj, dict)
            and obj.get("name") in names
            and isinstance(obj.get("arguments", {}), dict)
        ):
            calls.append(
                {
                    "id": f"text-{turn}-{len(calls)}",
                    "type": "function",
                    "function": {
                        "name": obj["name"],
                        "arguments": json.dumps(obj.get("arguments", {})),
                    },
                }
            )
    return calls


def run_raw_agent(
    variant: Variant,
    prompt: str,
    workdir: Path,
    budget: float,
    max_turns: int = 30,
    client=None,
    deadline_s: float = RUN_DEADLINE_S,
) -> RunResult:
    provider = variant.provider
    assert provider is not None, f"{variant.name} has no provider"
    client = client or make_client(provider)
    tools, execute = TOOL_SETS[variant.tools]
    messages: list = [
        {"role": "system", "content": SECURITY_NOTE},
        {"role": "user", "content": prompt},
    ]
    tokens_in = tokens_out = turns = 0
    subtype, final_text = "error_max_turns", ""
    started = time.monotonic()
    deadline = started + deadline_s

    def spent() -> float:
        if provider.free_tier:
            return 0.0
        return equivalent_cost(variant.model, tokens_in, tokens_out) or 0.0

    try:
        while turns < max_turns:
            if not provider.free_tier and spent() >= budget:
                subtype = "error_max_budget_usd"
                break
            if time.monotonic() >= deadline:
                subtype = "timeout"
                break
            log(f"call {turns + 1}/{max_turns} to {variant.model}, {tokens_in:,} tokens in so far")
            response = create_with_retry(
                client,
                provider,
                deadline=deadline,
                model=variant.model,
                messages=messages,
                tools=tools,
                max_tokens=MAX_OUTPUT_TOKENS,
            )
            turns += 1
            usage = response.usage
            if usage:
                prompt_tokens = usage.prompt_tokens or 0
                tokens_in += prompt_tokens
                # Some providers leave thinking tokens out of completion_tokens.
                tokens_out += max(
                    usage.completion_tokens or 0, (usage.total_tokens or 0) - prompt_tokens
                )
            choice = response.choices[0]
            message = _assistant_message(choice.message)
            calls = message.get("tool_calls") or text_tool_calls(message["content"], turns, tools)
            if calls and not message.get("tool_calls"):
                log(f"{len(calls)} tool call(s) parsed from text content")
                message = {"role": "assistant", "content": None, "tool_calls": calls}
            messages.append(message)
            final_text = choice.message.content or final_text
            if not calls:
                subtype = "success" if choice.finish_reason == "stop" else str(choice.finish_reason)
                break
            for call in calls:
                name, args = call["function"]["name"], {}
                try:
                    args = json.loads(call["function"].get("arguments") or "{}")
                    output = execute(workdir, name, args)
                except Exception as exc:  # tool errors go back to the model, not up
                    output = f"ERROR {type(exc).__name__}: {exc}"
                first_line = output.splitlines()[0][:100] if output else ""
                log(f"tool {name}({_describe_args(args)}): {first_line}")
                messages.append({"role": "tool", "tool_call_id": call["id"], "content": output})
    except QuotaExhausted as exc:
        subtype, final_text = "rate_limited", str(exc)
    except openai.APIError as exc:
        subtype, final_text = f"api_error:{type(exc).__name__}", str(exc)[:2000]
    return RunResult(
        variant=variant.name,
        kind=variant.kind,
        model=variant.model,
        cost_usd=round(spent(), 6),
        turns=turns,
        duration_ms=int((time.monotonic() - started) * 1000),
        subtype=subtype,
        is_error=subtype != "success",
        result_text=final_text[-4000:],
        provider=provider.name,
        tokens_in=tokens_in,
        tokens_out=tokens_out,
        equivalent_cost_usd=equivalent_cost(variant.model, tokens_in, tokens_out),
    )
