"""Free-tier operation: model config, budget gate at $0, retries, tokens, baseline, skips.

No network: the OpenAI-compatible client is faked.
"""

import json
from datetime import date
from pathlib import Path

import httpx2
import openai
import pytest

from loop import ledger, models, raw_agent, run_agent
from loop.baseline_agent import lost_selectors, run_baseline
from targets import TARGETS, evaluate

FIXTURES = Path(__file__).parent / "fixtures"
REPO = Path(__file__).resolve().parents[2]
CASES = REPO / "evals" / "cases"


# --- config ----------------------------------------------------------------------------


def test_variants_and_paid_flags() -> None:
    found = models.variants()
    assert {"raw-api-gemini", "raw-ollama", "no-model-baseline"} <= set(found)
    assert found["raw-api-gemini"].provider.name == "gemini"
    assert found["raw-api-gemini"].model == models.providers()["gemini"].model
    assert not found["raw-api-gemini"].paid
    assert not found["no-model-baseline"].paid
    assert found["claude-code-sonnet"].paid
    flash = found["raw-api-gemini-flash"]  # a variant overrides model and throttle only
    assert flash.model == flash.provider.model != found["raw-api-gemini"].model
    assert flash.provider.min_interval_s > found["raw-api-gemini"].provider.min_interval_s
    assert flash.provider.base_url == found["raw-api-gemini"].provider.base_url
    assert models.price(flash.model) is not None


def test_equivalent_cost_uses_the_price_in_effect_on_the_day() -> None:
    before = models.equivalent_cost("gemini-3.8-flash", 1_000_000, 1_000_000, date(2026, 12, 6))
    after = models.equivalent_cost("gemini-3.8-flash", 1_000_000, 1_000_000, date(2027, 1, 2))
    assert (before, after) == (4.5, 9.0)
    assert models.equivalent_cost("qwen2.5-coder:7b", 10, 10) is None  # local: no paid price
    priced = models.price(models.providers()["gemini"].model)
    assert priced["source"].startswith("https://") and priced["checked"]


def test_unavailable_reasons(monkeypatch) -> None:
    found = models.variants()
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    assert "ANTHROPIC_API_KEY" in models.unavailable_reason(found["claude-code-haiku"], 5.0)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
    assert "budget is $0" in models.unavailable_reason(found["claude-code-haiku"], 0.0)
    assert "GEMINI_API_KEY" in models.unavailable_reason(found["raw-api-gemini"], 0.0)
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    assert models.unavailable_reason(found["raw-api-gemini"], 0.0) is None  # free at $0
    assert models.unavailable_reason(found["raw-ollama"], 0.0) is None
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    assert "local-only" in models.unavailable_reason(found["raw-ollama"], 0.0)
    assert models.unavailable_reason(found["no-model-baseline"], 0.0) is None


def test_skipped_variant_is_recorded_not_run(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    result = run_agent.run_variant(run_agent.VARIANTS["claude-code-sonnet"], {}, tmp_path, 0.0)
    assert result.subtype == "skipped" and result.is_error
    assert "ANTHROPIC_API_KEY" in result.result_text


def test_base_env_holds_no_keys(monkeypatch) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "secret")
    monkeypatch.setenv("GH_TOKEN", "secret")
    assert "secret" not in run_agent.base_env().values()


# --- budget gate -----------------------------------------------------------------------


def test_budget_gate_accepts_zero_and_lets_free_runs_through(tmp_path: Path, capsys) -> None:
    path = tmp_path / "ledger.jsonl"
    path.touch()
    for variant, expected in [
        ("raw-api-gemini", "false"),
        ("no-model-baseline", "false"),
        ("claude-code-sonnet", "true"),
    ]:
        ledger.main(["budget", "--ledger", str(path), "--monthly-usd", "0", "--variant", variant])
        assert f"over_budget={expected}" in capsys.readouterr().out, variant


def test_ledger_row_has_tokens_actual_and_equivalent_cost(tmp_path: Path) -> None:
    model = models.providers()["gemini"].model
    (tmp_path / "run_result.json").write_text(
        json.dumps(
            {
                "variant": "raw-api-gemini",
                "model": model,
                "provider": "gemini",
                "cost_usd": 0.0,
                "equivalent_cost_usd": 0.0123,
                "tokens_in": 40000,
                "tokens_out": 1200,
            }
        )
    )
    row = ledger.build_row(tmp_path, run_budget_usd=0.0)
    assert (row["cost_usd"], row["equivalent_cost_usd"]) == (0.0, 0.0123)
    assert (row["tokens_in"], row["tokens_out"], row["provider"]) == (40000, 1200, "gemini")
    assert row["pricing"]["source"].startswith("https://")
    assert row["over_run_budget"] is False


# --- raw agent: retries, quota, tokens ---------------------------------------------------


def _completion(tool_calls=None, content=None, prompt=100, completion=10, total=None) -> dict:
    return openai.types.chat.ChatCompletion.model_validate(
        {
            "id": "x",
            "object": "chat.completion",
            "created": 0,
            "model": "m",
            "choices": [
                {
                    "index": 0,
                    "finish_reason": "tool_calls" if tool_calls else "stop",
                    "message": {"role": "assistant", "content": content, "tool_calls": tool_calls},
                }
            ],
            "usage": {
                "prompt_tokens": prompt,
                "completion_tokens": completion,
                "total_tokens": total or prompt + completion,
            },
        }
    )


def _rate_limit(message: str) -> openai.RateLimitError:
    request = httpx2.Request("POST", "http://test/v1/chat/completions")
    return openai.RateLimitError(message, response=httpx2.Response(429, request=request), body=None)


class FakeClient:
    def __init__(self, replies):
        self.replies, self.requests = list(replies), []
        self.chat = self
        self.completions = self

    def create(self, **request):
        self.requests.append(json.loads(json.dumps(request["messages"])))
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


def _gemini() -> models.Variant:
    return models.variants()["raw-api-gemini"]


@pytest.fixture(autouse=True)
def _no_waiting(monkeypatch):
    monkeypatch.setattr(raw_agent.time, "sleep", lambda s: None)
    raw_agent.Throttle._last.clear()


def test_raw_agent_runs_tools_counts_tokens_and_keeps_thought_signatures(tmp_path: Path) -> None:
    (tmp_path / "parsers").mkdir()
    call = {
        "id": "c1",
        "type": "function",
        "function": {
            "name": "write_file",
            "arguments": json.dumps({"path": "parsers/hn.py", "content": "X = 1\n"}),
        },
        "extra_content": {"google": {"thought_signature": "sig"}},
    }
    client = FakeClient(
        [
            _rate_limit("429 Resource exhausted: GenerateRequestsPerMinutePerProject"),
            _completion([call], prompt=1000, completion=50, total=1300),  # 250 thinking tokens
            _completion(content="fixed the selector", prompt=1500, completion=20),
        ]
    )
    result = raw_agent.run_raw_agent(_gemini(), "PROMPT", tmp_path, budget=0.0, client=client)
    assert (tmp_path / "parsers" / "hn.py").read_text() == "X = 1\n"
    assert (result.subtype, result.turns) == ("success", 2)
    assert (result.tokens_in, result.tokens_out) == (2500, 320)
    assert result.cost_usd == 0.0  # free tier
    assert result.equivalent_cost_usd == models.equivalent_cost(_gemini().model, 2500, 320)
    second = client.requests[-1]
    assert second[0]["role"] == "system" and "untrusted" in second[0]["content"]
    assert second[2]["tool_calls"][0]["extra_content"]["google"]["thought_signature"] == "sig"
    assert second[3] == {"role": "tool", "tool_call_id": "c1", "content": "wrote parsers/hn.py"}


def test_tool_log_shows_the_arguments_but_not_file_contents(tmp_path: Path, capsys) -> None:
    # real-gh-2019: the cascade spent 30 turns on greps that found nothing, and the log
    # showed only "no matches", not what was searched where.
    (tmp_path / "parsers").mkdir()
    (tmp_path / "page.html").write_text("<p>hi</p>", encoding="utf-8")
    calls = [
        {"id": "g", "type": "function", "function": {"name": "grep", "arguments": json.dumps(
            {"path": "page.html", "pattern": "class=\"Box-row\""})}},
        {"id": "w", "type": "function", "function": {"name": "write_file", "arguments": json.dumps(
            {"path": "parsers/hn.py", "content": "SECRET_LOOKING_BODY = 1\n"})}},
    ]  # fmt: skip
    client = FakeClient([_completion(calls), _completion(content="done")])
    raw_agent.run_raw_agent(_gemini(), "PROMPT", tmp_path, budget=0.0, client=client)
    err = capsys.readouterr().err
    assert "tool grep(path='page.html', pattern='class=\"Box-row\"'): no matches" in err
    assert "tool write_file(path='parsers/hn.py', content=<24 chars>): wrote" in err
    assert "SECRET_LOOKING_BODY" not in err


def test_daily_quota_stops_cleanly_without_retrying(tmp_path: Path) -> None:
    client = FakeClient([_rate_limit("Quota exceeded: GenerateRequestsPerDayPerProjectPerModel")])
    result = raw_agent.run_raw_agent(_gemini(), "PROMPT", tmp_path, budget=0.0, client=client)
    assert result.subtype == "rate_limited"
    assert client.replies == []  # one call, no retry storm


def test_run_deadline_stops_waiting_out_429s(tmp_path: Path) -> None:
    client = FakeClient([_rate_limit("429 per minute")] * 3)
    result = raw_agent.run_raw_agent(
        _gemini(), "PROMPT", tmp_path, budget=0.0, client=client, deadline_s=1.0
    )
    assert result.subtype == "rate_limited"  # backoff would sleep past the deadline
    assert "deadline" in result.result_text


def test_run_deadline_ends_a_slow_run_as_timeout(tmp_path: Path) -> None:
    result = raw_agent.run_raw_agent(
        _gemini(), "PROMPT", tmp_path, budget=0.0, client=FakeClient([]), deadline_s=0.0
    )
    assert (result.subtype, result.turns) == ("timeout", 0)


def test_backoff_grows_and_honours_server_delay() -> None:
    provider = models.providers()["gemini"]
    first = raw_agent.backoff_delay(0, provider)
    third = raw_agent.backoff_delay(2, provider)
    assert first < third <= provider.backoff_max_s
    hinted = raw_agent.backoff_delay(0, provider, Exception('"retryDelay": "55s"'))
    assert hinted >= 55


def test_tools_stay_in_parsers_and_tests(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        raw_agent.run_tool(tmp_path, "write_file", {"path": "tests/x.py", "content": ""})
    with pytest.raises(ValueError):
        raw_agent.run_tool(tmp_path, "read_file", {"path": "../secret"})
    with pytest.raises(ValueError):
        raw_agent.run_tool(tmp_path, "run_tests", {"test_id": "-p evil"})


# --- no-model baseline ------------------------------------------------------------------

needs_cases = pytest.mark.skipif(not CASES.exists(), reason="eval cases hidden in workdirs")


def test_lost_selector_detection() -> None:
    old = (FIXTURES / "hn" / "20261206-front.html").read_text(encoding="utf-8")
    broken = old.replace('class="titleline"', 'class="storyline"')
    # A fixed source, not parsers/hn.py: an agent's fix must not break this test.
    source = 'row.css_first("span.titleline > a")\nrow.css_first("span.rank")\n'
    assert lost_selectors(source, [old], broken) == ["span.titleline > a"]


@needs_cases  # also a recursion guard: the nested suite in the workdir skips this
def test_baseline_fixes_a_class_rename_and_passes_the_hidden_oracle(rename_case) -> None:
    from evals import run_evals

    case, _ = rename_case
    row = run_evals.run_one(case, "no-model-baseline", run_budget=0.0)
    assert row["passed"], row["notes"]
    assert (row["cost_usd"], row["tokens_in"], row["provider"]) == (0.0, 0, "none")


@needs_cases
def test_baseline_leaves_no_half_fix_when_it_cannot_help(tmp_path: Path) -> None:
    from evals import run_evals

    case = json.loads((CASES / "hn-points-format" / "meta.json").read_text("utf-8"))
    broken = (CASES / case["id"] / "broken.html").read_text(encoding="utf-8")
    if evaluate(TARGETS["hn"], broken).ok:
        pytest.skip("the current parser already handles this case")
    workdir, agent_case = run_evals.make_workdir(case, CASES / case["id"] / "broken.html")
    try:
        before = (workdir / "parsers" / "hn.py").read_text(encoding="utf-8")
        result = run_baseline(models.variants()["no-model-baseline"], agent_case, workdir)
        assert result.subtype != "success"
        assert (workdir / "parsers" / "hn.py").read_text(encoding="utf-8") == before
    finally:
        run_evals.remove_workdir(workdir)


def test_text_tool_calls_are_parsed_only_for_known_tools() -> None:
    content = 'ok {"name": "read_file", "arguments": {"path": "parsers/hn.py"}} {"name": "rm"}'
    calls = raw_agent.text_tool_calls(content, turn=3)
    assert [c["function"]["name"] for c in calls] == ["read_file"]
    assert json.loads(calls[0]["function"]["arguments"]) == {"path": "parsers/hn.py"}
    assert calls[0]["id"] == "text-3-0"
    assert raw_agent.text_tool_calls("All done, the selector is fixed.", 1) == []


def test_raw_agent_runs_tool_calls_written_as_text(tmp_path: Path) -> None:
    (tmp_path / "parsers").mkdir()
    text_call = json.dumps(
        {"name": "write_file", "arguments": {"path": "parsers/hn.py", "content": "Y = 2\n"}}
    )
    client = FakeClient([_completion(content=text_call), _completion(content="done")])
    result = raw_agent.run_raw_agent(_gemini(), "PROMPT", tmp_path, budget=0.0, client=client)
    assert (tmp_path / "parsers" / "hn.py").read_text() == "Y = 2\n"
    assert (result.subtype, result.turns) == ("success", 2)
    history = client.requests[-1]
    assert history[2]["tool_calls"][0]["function"]["name"] == "write_file"
    assert history[3]["role"] == "tool" and history[3]["tool_call_id"] == "text-1-0"


# --- cascade: no-model baseline first, the model only if it fails ----------------------


def test_cascade_variant_is_free_and_needs_the_provider_key(monkeypatch) -> None:
    cascade = models.variants()["cascade-gemini"]
    assert cascade.kind == "cascade" and cascade.provider.name == "gemini"
    assert cascade.model == models.variants()["raw-api-gemini"].model
    assert not cascade.paid
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    assert "GEMINI_API_KEY" in models.unavailable_reason(cascade, 0.0)


def _fake_steps(monkeypatch, baseline_subtype: str) -> list[str]:
    from loop import baseline_agent

    calls: list[str] = []

    def fake_baseline(variant, case, workdir):
        calls.append("baseline")
        return run_agent.RunResult.empty(
            variant, baseline_subtype, "lost selectors: [...]", cost_usd=0.0, turns=3,
            duration_ms=1000, tokens_in=0, tokens_out=0, equivalent_cost_usd=0.0,
        )  # fmt: skip

    def fake_model(variant, prompt, workdir, budget, max_turns):
        calls.append("model")
        return run_agent.RunResult.empty(
            variant, "success", "fixed", cost_usd=0.0, turns=9, duration_ms=5000,
            tokens_in=50_000, tokens_out=500,
        )  # fmt: skip

    monkeypatch.setattr(baseline_agent, "run_baseline", fake_baseline)
    monkeypatch.setattr(raw_agent, "run_raw_agent", fake_model)
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    return calls


def test_cascade_skips_the_model_when_the_baseline_fixes_it(monkeypatch, tmp_path) -> None:
    calls = _fake_steps(monkeypatch, "success")
    result = run_agent.run_variant(run_agent.VARIANTS["cascade-gemini"], {}, tmp_path, 0.0)
    assert calls == ["baseline"]
    assert (result.subtype, result.turns, result.tokens_in) == ("success", 0, 0)
    assert result.equivalent_cost_usd == 0.0
    assert "no model call" in result.result_text


def test_cascade_calls_the_model_when_the_baseline_fails(monkeypatch, tmp_path) -> None:
    calls = _fake_steps(monkeypatch, "no_candidate")
    result = run_agent.run_variant(run_agent.VARIANTS["cascade-gemini"], {}, tmp_path, 0.0)
    assert calls == ["baseline", "model"]
    assert (result.subtype, result.turns, result.tokens_in) == ("success", 9, 50_000)
    assert result.duration_ms == 6000  # both steps count
    assert result.equivalent_cost_usd > 0
    assert "baseline no_candidate" in result.result_text
