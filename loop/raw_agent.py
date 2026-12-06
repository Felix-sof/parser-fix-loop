"""Variant C: a minimal tool-use agent on the Anthropic Messages API (no Claude Code).

Four tools, all confined to the work directory:
  read_file(path, offset, length)  read a slice of a file (pages are large; slices keep cost down)
  grep(path, pattern)              regex search in one file, with a little context
  write_file(path, content)        write a file, only parsers/<name>.py
  run_tests()                      python -m pytest tests/offline -q (tail of the output)

The loop stops on end_turn, after max_turns model calls, or once the measured cost
reaches the run budget. Cost is computed from `usage` with the price table below.
No refusal fallback: the eval measures the named model and nothing else.
"""

import re
import subprocess
import sys
import time
from pathlib import Path

import anthropic

from loop.run_agent import SECURITY_NOTE, RunResult, Variant

# USD per million tokens (input, output, cache read, cache write 5m). Source: Anthropic
# pricing as listed in the claude-api skill, cached 2026-11-03.
PRICES = {
    "claude-sonnet-5-5": (2.00, 10.00, 0.10, 2.50),
    "claude-haiku-5-5": (0.10, 0.50, 0.01, 0.125),
}
MAX_READ_CHARS = 20_000
WRITABLE = re.compile(r"^parsers/[A-Za-z0-9_]+\.py$")

TOOLS = [
    {
        "name": "read_file",
        "description": (
            "Read part of a text file in the repository. Returns at most 20000 characters "
            "starting at `offset` (a character offset), plus the file's total length. Pages "
            "under tests/offline/fixtures are large: use grep first, then read slices."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Repo-relative path"},
                "offset": {"type": "integer", "minimum": 0},
                "length": {"type": "integer", "minimum": 1, "maximum": MAX_READ_CHARS},
            },
            "required": ["path"],
            "additionalProperties": False,
        },
    },
    {
        "name": "grep",
        "description": (
            "Search one file for a Python regular expression. Returns up to 30 matches, "
            "each with its character offset and 150 characters of context on each side."
        ),
        "input_schema": {
            "type": "object",
            "properties": {"path": {"type": "string"}, "pattern": {"type": "string"}},
            "required": ["path", "pattern"],
            "additionalProperties": False,
        },
    },
    {
        "name": "write_file",
        "description": "Replace the whole content of a parser file. Only parsers/<name>.py.",
        "input_schema": {
            "type": "object",
            "properties": {"path": {"type": "string"}, "content": {"type": "string"}},
            "required": ["path", "content"],
            "additionalProperties": False,
        },
    },
    {
        "name": "run_tests",
        "description": "Run the offline test suite and return the last 60 lines of output.",
        "input_schema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
]


def _resolve(workdir: Path, path: str) -> Path:
    full = (workdir / path).resolve()
    if not full.is_relative_to(workdir.resolve()):
        raise ValueError(f"{path} is outside the repository")
    return full


def run_tool(workdir: Path, name: str, args: dict) -> str:
    if name == "read_file":
        text = _resolve(workdir, args["path"]).read_text(encoding="utf-8", errors="replace")
        start = args.get("offset", 0)
        length = min(args.get("length", MAX_READ_CHARS), MAX_READ_CHARS)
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
        proc = subprocess.run(
            [sys.executable, "-m", "pytest", "tests/offline", "-q", "-p", "no:cacheprovider"],
            cwd=workdir,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=300,
        )
        return "\n".join((proc.stdout + proc.stderr).splitlines()[-60:])
    raise ValueError(f"unknown tool {name}")


def cost_of(model: str, usage) -> float:
    price_in, price_out, price_read, price_write = PRICES[model]
    return (
        usage.input_tokens * price_in
        + usage.output_tokens * price_out
        + (usage.cache_read_input_tokens or 0) * price_read
        + (usage.cache_creation_input_tokens or 0) * price_write
    ) / 1_000_000


def run_raw_agent(
    variant: Variant, prompt: str, workdir: Path, budget: float, max_turns: int = 30
) -> RunResult:
    client = anthropic.Anthropic(timeout=300.0, max_retries=2)
    messages: list = [{"role": "user", "content": prompt}]
    cost, turns, subtype, final_text = 0.0, 0, "error_max_turns", ""
    started = time.monotonic()
    try:
        while turns < max_turns:
            if cost >= budget:
                subtype = "error_max_budget_usd"
                break
            response = client.messages.create(
                model=variant.model,
                max_tokens=16000,
                system=SECURITY_NOTE,
                tools=TOOLS,
                messages=messages,
                output_config={"effort": "medium"},
                cache_control={"type": "ephemeral"},  # caches the growing prefix each turn
            )
            turns += 1
            cost += cost_of(variant.model, response.usage)
            messages.append({"role": "assistant", "content": response.content})
            final_text = "\n".join(b.text for b in response.content if b.type == "text")
            if response.stop_reason == "refusal":
                subtype = "refusal"
                break
            if response.stop_reason != "tool_use":
                subtype = "success" if response.stop_reason == "end_turn" else response.stop_reason
                break
            results = []
            for block in response.content:
                if block.type != "tool_use":
                    continue
                try:
                    output, is_error = run_tool(workdir, block.name, dict(block.input)), False
                except Exception as exc:  # tool errors go back to the model, not up
                    output, is_error = f"{type(exc).__name__}: {exc}", True
                results.append(
                    {
                        "type": "tool_result",
                        "tool_use_id": block.id,
                        "content": output,
                        "is_error": is_error,
                    }
                )
            messages.append({"role": "user", "content": results})
    except anthropic.APIError as exc:
        subtype, final_text = f"api_error:{type(exc).__name__}", str(exc)[:2000]
    return RunResult(
        variant=variant.name,
        kind=variant.kind,
        model=variant.model,
        cost_usd=round(cost, 6),
        turns=turns,
        duration_ms=int((time.monotonic() - started) * 1000),
        subtype=subtype,
        is_error=subtype != "success",
        result_text=final_text[-4000:],
    )
