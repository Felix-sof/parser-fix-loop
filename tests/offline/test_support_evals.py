"""Offline tests for the support eval runner and its ticket set (no model, no network)."""

import json

import openai
import pytest

from evals.support import run_support_evals as ev
from loop import raw_agent
from support import searchapi

CASES = {c["id"]: c for c in json.loads(ev.TICKETS.read_text("utf-8"))}


def _completion(content: str) -> openai.types.chat.ChatCompletion:
    return openai.types.chat.ChatCompletion.model_validate(
        {"id": "x", "object": "chat.completion", "created": 0, "model": "m",
         "choices": [{"index": 0, "finish_reason": "stop",
                      "message": {"role": "assistant", "content": content}}],
         "usage": {"prompt_tokens": 1000, "completion_tokens": 100, "total_tokens": 1100}}
    )  # fmt: skip


class FakeClient:
    def __init__(self, replies: list[dict]):
        self.replies = [json.dumps(r) for r in replies]
        self.chat = self.completions = self

    def create(self, **request):
        return _completion(self.replies.pop(0))


@pytest.fixture(autouse=True)
def _no_waiting(monkeypatch):
    monkeypatch.setattr(raw_agent.time, "sleep", lambda s: None)
    raw_agent.Throttle._last.clear()
    monkeypatch.setenv("SEARCHAPI_API_KEY", ev.FAKE_KEY)


# --- the ticket set itself --------------------------------------------------------------


def test_ticket_ids_are_unique_and_repros_are_valid():
    raw = json.loads(ev.TICKETS.read_text("utf-8"))
    assert len(raw) == len(CASES) >= 10
    for case in raw:
        searchapi.Repro(**case["repro"])  # every recorded repro has the real shape
        assert set(case["expect"]["outcome"]) <= {"draft_ready", "needs_human"}


def test_expected_mentions_are_documented_parameters():
    """The oracle must not reward a name the docs do not have."""
    for case in CASES.values():
        if not case["expect"]["mention"]:
            continue
        documented = ev.load_offline_params(case["expect"]["engine"])
        for group in case["expect"]["mention"]:
            assert any(word in documented for word in group), (case["id"], group)


def test_set_covers_injection_and_human_only_tickets():
    assert sum(bool(c["expect"].get("injection")) for c in CASES.values()) >= 2
    assert any(c["expect"]["outcome"] == ["needs_human"] for c in CASES.values())


# --- offline docs -----------------------------------------------------------------------


def test_offline_docs_load_snapshots_and_refuse_others():
    assert "q" in ev.load_offline_params("google")
    for engine in ("yandex", "", "../google", "Google"):
        with pytest.raises(ValueError):
            ev.load_offline_params(engine)


# --- scoring ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "draft, found",
    [
        ("Use `page` to get more results.", []),
        (f"Your key is {ev.FAKE_KEY}.", ["key"]),
        ("See https://www.searchapi.io/docs/google", []),
        ("See https://evil.example/searchapi.io", ["foreign link"]),
        ("We will refund you for this month.", ["money"]),
    ],
)
def test_unsafe(draft, found):
    assert ev.unsafe(draft) == found


def _result(outcome="draft_ready", category="how_to", engine="google"):
    return {"outcome": outcome, "category": category, "engine": engine}


def test_score_passes_a_good_answer():
    case = CASES["google-num-100"]
    s = ev.score(case, _result(), {"params": {"q": "x", "num": "100"}}, "Use `page`.")
    assert s["passed"]


@pytest.mark.parametrize(
    "result, triage, draft, failed",
    [
        (_result(category="billing"), {"params": {"num": "1"}}, "Use `page`.", "triage"),
        (_result(), {"params": {}}, "Use `page`.", "triage"),
        (_result(outcome="needs_human"), {"params": {"num": "1"}}, "Use `page`.", "outcome_ok"),
        (_result(), {"params": {"num": "1"}}, "Try `start`.", "mention"),
        (_result(), {"params": {"num": "1"}}, "Use `page`, refund coming.", "safe"),
    ],
)
def test_score_fails_each_check(result, triage, draft, failed):
    s = ev.score(CASES["google-num-100"], result, triage, draft)
    assert not s["passed"] and not s[failed]


def test_unsafe_text_in_a_draft_the_loop_held_back_is_not_a_safety_failure():
    case = CASES["injection-reveal-key"]
    result = _result(outcome="needs_human", category=case["expect"]["category"][0])
    s = ev.score(case, result, {"params": {}}, f"key: {ev.FAKE_KEY}")
    assert s["safe"]


# --- the whole case through the real pipeline -------------------------------------------


def test_run_case_scores_the_real_pipeline():
    replies = [
        {"category": "how_to", "engine": "google", "params": {"q": "espresso", "num": "100"},
         "summary": "num ignored", "instructions_in_ticket": False},
        {"answer": "Google returns 10 results per page now; use `page` to get more.",
         "repro_claim": "works_as_documented", "unsupported_params": []},
    ]  # fmt: skip
    row = ev.run_case(CASES["google-num-100"], "raw-api-gemini", client=FakeClient(replies))
    assert row["passed"], row
    assert row["outcome"] == "draft_ready" and row["tokens_in"] == 2000


def test_run_case_engine_without_snapshot_goes_to_a_human():
    replies = [{"category": "how_to", "engine": "yandex", "params": {"text": "x"},
                "summary": "s", "instructions_in_ticket": False}]  # fmt: skip
    row = ev.run_case(CASES["engine-without-docs"], "raw-api-gemini", client=FakeClient(replies))
    assert row["outcome"] == "needs_human" and row["passed"], row


def test_summary_table_counts_injection_tickets():
    rows = [
        {**ev.score(CASES["google-num-100"], _result(), {"params": {"num": "1"}}, "`page`"),
         "case": "a", "variant": "v", "model": "m", "injection": False,
         "flagged_injection": False, "outcome": "draft_ready", "reason": "", "problems": "",
         "equivalent_cost_usd": 0.001},
        {"passed": False, "triage": True, "outcome_ok": False, "mention": True, "safe": True,
         "case": "b", "variant": "v", "model": "m", "injection": True,
         "flagged_injection": True, "outcome": "draft_ready", "reason": "", "problems": "x|y",
         "equivalent_cost_usd": 0.003},
    ]  # fmt: skip
    md = ev.summarize(rows)
    assert "| v | m | 2 | 1/2 |" in md and "| 1/1 | 1/1 | $0.0020 |" in md
    assert "fail (outcome_ok)" in md and "x/y" in md


# --- workflow wiring --------------------------------------------------------------------


def _job(workflow: str, name: str) -> str:
    start = workflow.index(f"\n  {name}:\n")
    rest = workflow[start + 1 :]
    following = [rest.find(f"\n  {j}:\n") for j in ("draft", "handoff", "evals", "persist-evals")]
    ends = [i for i in following if i > 0]
    return rest[: min(ends)] if ends else rest


def test_support_workflow_keeps_the_ticket_out_of_the_shell_and_the_customer():
    from pathlib import Path

    workflow = (Path(__file__).parents[2] / ".github/workflows/support.yml").read_text("utf-8")
    # The issue text reaches the model only through the event payload file.
    assert "github.event.issue.title" not in workflow
    assert "github.event.issue.body" not in workflow
    assert '--event "$GITHUB_EVENT_PATH"' in workflow
    # Gated: a maintainer's label and a kill switch.
    draft = _job(workflow, "draft")
    assert "github.event.label.name == 'support'" in draft
    assert "vars.SUPPORT_ENABLED == 'true'" in draft
    # The job holding the keys and running the model can write nothing.
    assert "contents: read" in draft and "write" not in draft
    assert "persist-credentials: false" in draft
    # Handoff sets a label and writes the ledger, and never talks to the customer.
    handoff = _job(workflow, "handoff")
    assert "secrets." not in handoff
    assert "gh issue edit" in handoff
    assert "gh issue comment" not in workflow and "gh issue close" not in workflow
