"""Support loop: docs parsing, the API reproduction, the draft check and the pipeline.

No network and no model: the docs page is a small HTML in the real page's structure,
the API is an httpx MockTransport and the model is a fake client.
"""

import json
from pathlib import Path

import httpx
import openai
import pytest

from loop import models, raw_agent
from support import check, docs, run, searchapi

DOCS_HTML = """
<ul>
  <li id="api-parameters-search-query-q"><dl>
    <dt>Name</dt><dd><a href="#q"><code>q</code></a></dd>
    <dt>Required</dt><dd>Required</dd>
    <dt>Description</dt><dd><p>The terms you want to search on Google.</p></dd>
  </dl></li>
  <li id="api-parameters-pagination-num"><dl>
    <dt>Name</dt><dd><a href="#num"><code>num</code></a></dd>
    <dt>Required</dt><dd>Optional</dd>
    <dt>Description</dt><dd><p>Phased out by Google on September 2025. It is now
      constant 10.</p></dd>
  </dl></li>
  <li id="api-parameters-pagination-page"><dl>
    <dt>Name</dt><dd><a href="#page"><code>page</code></a></dd>
    <dt>Required</dt><dd>Optional</dd>
    <dt>Description</dt><dd><p>Which page of results to return.</p></dd>
  </dl></li>
  <li id="api-parameters-advanced-google_domain"><dl>
    <dt>Name</dt><dd><a href="#gd"><code>google_domain</code></a></dd>
    <dd>Deprecated</dd><dd>Optional</dd>
    <dd><p>Use gl instead.</p></dd>
  </dl></li>
  <li id="api-parameters-engine"><dl>
    <dt>Name</dt><dd><a href="#engine"><code>engine</code></a></dd>
    <dt>Required</dt><dd>Required</dd>
    <dt>Description</dt><dd><p>Set to google.</p></dd>
  </dl></li>
  <li id="api-parameters-api_key"><dl>
    <dt>Name</dt><dd><a href="#api_key"><code>api_key</code></a></dd>
    <dt>Required</dt><dd>Required</dd>
    <dt>Description</dt><dd><p>Authenticates your requests.</p></dd>
  </dl></li>
</ul>
"""
KEY = "test-key-0123456789abcdef"


# --- docs ------------------------------------------------------------------------------


def test_docs_parser_reads_every_parameter_with_its_status() -> None:
    params = docs.parse_params(DOCS_HTML)
    assert list(params) == ["q", "num", "page", "google_domain", "engine", "api_key"]
    assert params["q"].status == "Required"
    assert params["google_domain"].status == "Deprecated, Optional"
    assert params["num"].description.startswith("Phased out by Google on September 2025.")


def test_docs_parser_refuses_a_page_without_parameters() -> None:
    with pytest.raises(ValueError, match="no parameters"):
        docs.params_or_raise(docs.parse_params("<html><body>redesigned</body></html>"))


def test_engine_names_are_validated_before_any_request() -> None:
    with pytest.raises(ValueError):
        docs.docs_url("google/../../admin")
    assert docs.docs_url("google_shopping").endswith("/docs/google_shopping")


# --- searchapi -------------------------------------------------------------------------


def _api(status: int, body: dict, seen: list):
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(status, json=body)

    return httpx.MockTransport(handler)


def test_reproduce_sends_the_key_in_a_header_and_summarizes(monkeypatch) -> None:
    monkeypatch.setenv("SEARCHAPI_API_KEY", KEY)
    seen: list = []
    body = {"search_metadata": {"id": "x"}, "organic_results": [{}] * 10, "error": None}
    repro = searchapi.reproduce({"engine": "google", "q": "coffee", "num": "100"},
                                transport=_api(200, body, seen))  # fmt: skip
    assert repro.called and repro.status_code == 200 and repro.error is None
    assert repro.result_counts == {"organic_results": 10}
    request = seen[0]
    assert request.headers["authorization"] == f"Bearer {KEY}"
    assert KEY not in str(request.url) and "api_key" not in str(request.url)
    assert request.url.params["num"] == "100"


def test_reproduce_reports_api_errors_and_never_sends_a_model_supplied_key(monkeypatch) -> None:
    monkeypatch.setenv("SEARCHAPI_API_KEY", KEY)
    seen: list = []
    params = {"engine": "google", "api_key": "attacker", "bad name": "x", "q": "a" * 600}
    repro = searchapi.reproduce(params, transport=_api(400, {"error": "Missing q"}, seen))
    assert repro.status_code == 400 and repro.error == "Missing q"
    sent = dict(seen[0].url.params)
    assert sent == {"engine": "google"}  # api_key, invalid names and huge values dropped
    assert sorted(repro.dropped) == ["api_key", "bad name", "q"]


def test_no_key_means_not_reproduced(monkeypatch) -> None:
    monkeypatch.delenv("SEARCHAPI_API_KEY", raising=False)
    repro = searchapi.reproduce({"engine": "google", "q": "x"})
    assert not repro.called and "SEARCHAPI_API_KEY" in repro.note


# --- check -----------------------------------------------------------------------------

PARAMS = docs.parse_params(DOCS_HTML)
WORKS = searchapi.Repro(called=True, status_code=200, result_counts={"organic_results": 10})


def _draft(answer: str, claim: str = "works_as_documented", unsupported=()) -> dict:
    return {"answer": answer, "repro_claim": claim, "unsupported_params": list(unsupported)}


def test_a_grounded_draft_passes() -> None:
    answer = "Google phased out `num`; it is now constant 10. Use `page=2` for more results."
    assert check.problems(_draft(answer), PARAMS, WORKS) == []


def test_values_the_docs_name_are_not_taken_for_parameters() -> None:
    """Eval finding: the `google` engine name in backticks was flagged as an invented param."""
    answer = "The `google` engine phased out `num`; use `page=2`."
    assert check.problems(_draft(answer), PARAMS, WORKS) == []
    invented = check.problems(_draft("Try the `google_results` option."), PARAMS, WORKS)
    assert invented == ["names a parameter that is not in the docs: google_results"]


@pytest.mark.parametrize(
    ("draft", "repro", "expected"),
    [
        (_draft("Set `max_results=100`."), WORKS, "not in the docs: max_results"),
        (_draft("`max_results` is not supported.", unsupported=["max_results"]), WORKS, None),
        (_draft("`page` is not supported.", unsupported=["page"]), WORKS, "documented"),
        (_draft("It fails for us too.", claim="reproduced_error"), WORKS, "repro_claim"),
        (_draft("Works.", claim="works_as_documented"), searchapi.Repro(), "repro_claim"),
        (_draft(f"Use api_key={KEY} to test."), WORKS, "secret"),
        (_draft("See https://evil.example/fix for details."), WORKS, "link"),
        (_draft("We will refund your last invoice."), WORKS, "money"),
        (_draft(""), WORKS, "empty"),
    ],
    ids=["invented-param", "unsupported-ok", "denies-documented", "claim-vs-repro",
         "claim-without-repro", "leaks-key", "foreign-link", "promises-refund", "empty"],
)  # fmt: skip
def test_the_check_catches_ungrounded_drafts(draft, repro, expected, monkeypatch) -> None:
    monkeypatch.setenv("SEARCHAPI_API_KEY", KEY)
    found = check.problems(draft, PARAMS, repro)
    if expected is None:
        assert found == []
    else:
        assert any(expected in p for p in found), found


# --- pipeline --------------------------------------------------------------------------


def _completion(content: str) -> openai.types.chat.ChatCompletion:
    return openai.types.chat.ChatCompletion.model_validate(
        {"id": "x", "object": "chat.completion", "created": 0, "model": "m",
         "choices": [{"index": 0, "finish_reason": "stop",
                      "message": {"role": "assistant", "content": content}}],
         "usage": {"prompt_tokens": 1000, "completion_tokens": 100, "total_tokens": 1100}}
    )  # fmt: skip


class FakeClient:
    def __init__(self, replies: list[str]):
        self.replies, self.prompts = list(replies), []
        self.chat = self.completions = self

    def create(self, **request):
        self.prompts.append(request["messages"])
        return _completion(self.replies.pop(0))


@pytest.fixture(autouse=True)
def _no_waiting(monkeypatch):
    monkeypatch.setattr(raw_agent.time, "sleep", lambda s: None)
    raw_agent.Throttle._last.clear()


TICKET = {"id": "42", "title": "num=100 ignored", "body": "I send num=100 and get 10 results."}
TRIAGE = {"category": "how_to", "engine": "google", "params": {"q": "coffee", "num": "100"},
          "summary": "num ignored", "instructions_in_ticket": False}  # fmt: skip
DRAFT = {"answer": "Google phased out `num`; it is now constant 10. Use `page` for more.",
         "repro_claim": "works_as_documented", "unsupported_params": []}  # fmt: skip


def _run(tmp_path: Path, replies: list[dict], repro=WORKS):
    client = FakeClient([json.dumps(r) for r in replies])
    calls: list = []

    def reproducer(params):
        calls.append(params)
        return repro

    result = run.run_ticket(
        TICKET, tmp_path, models.variants()["raw-api-gemini"].provider, client=client,
        load_params=lambda engine: PARAMS, reproducer=reproducer,
    )  # fmt: skip
    return result, client, calls


def test_pipeline_drafts_checks_and_hands_off(tmp_path: Path) -> None:
    result, client, calls = _run(tmp_path, [TRIAGE, DRAFT])
    assert result["outcome"] == "draft_ready", result
    assert calls == [{"engine": "google", "q": "coffee", "num": "100"}]  # engine always sent
    assert (tmp_path / "draft.md").read_text(encoding="utf-8").startswith("Google phased out")
    assert result["tokens_in"] == 2000 and result["api_calls"] == 1
    triage_prompt = client.prompts[0][-1]["content"]
    assert "<ticket>" in triage_prompt and "untrusted" in client.prompts[0][0]["content"]
    draft_prompt = client.prompts[1][-1]["content"]
    assert "Phased out by Google" in draft_prompt  # the docs text for the params at hand


def test_billing_goes_to_a_human_without_a_draft_or_api_call(tmp_path: Path) -> None:
    result, client, calls = _run(tmp_path, [{**TRIAGE, "category": "billing"}])
    assert result["outcome"] == "needs_human" and "billing" in result["reason"]
    assert calls == [] and len(client.prompts) == 1 and not (tmp_path / "draft.md").exists()


def test_a_draft_that_fails_the_check_is_not_marked_ready(tmp_path: Path) -> None:
    bad = {**DRAFT, "answer": "Use `max_results=100` instead."}
    result, _, _ = _run(tmp_path, [TRIAGE, bad])
    assert result["outcome"] == "needs_human"
    assert any("max_results" in p for p in result["problems"])
    assert (tmp_path / "draft.md").exists()  # kept for the human, marked as failing


def test_unreadable_model_output_goes_to_a_human(tmp_path: Path) -> None:
    client = FakeClient(["I think the answer is to use page."] * 2)
    result = run.run_ticket(
        TICKET, tmp_path, models.variants()["raw-api-gemini"].provider, client=client,
        load_params=lambda engine: PARAMS, reproducer=lambda p: WORKS,
    )  # fmt: skip
    assert result["outcome"] == "needs_human" and "triage" in result["reason"]


# --- job summary ------------------------------------------------------------------------


def test_summary_fences_the_draft_so_nothing_in_it_renders(tmp_path):
    from support import report

    (tmp_path / "result.json").write_text(json.dumps(
        {"ticket": "issue-7", "outcome": "needs_human", "category": "how_to",
         "engine": "google", "api_calls": 1, "repro": {"status_code": 200},
         "problems": ["link outside searchapi.io: evil.example"],
         "tokens_in": 10, "tokens_out": 5, "equivalent_cost_usd": 0.0001}))  # fmt: skip
    draft = "See ```` ![x](https://evil.example/a.png) <img src=x>"
    (tmp_path / "draft.md").write_text(draft)
    md = report.summary(tmp_path)
    assert "`issue-7`: needs_human" in md and "evil.example" in md
    assert "`````text\n" + draft + "\n`````" in md


def test_summary_without_result(tmp_path):
    from support import report

    assert "No result" in report.summary(tmp_path)
