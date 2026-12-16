"""Ledger, budget, demo mutation, selfcheck report parsing, agent env and PR body."""

import json
from pathlib import Path

import pytest
from selectolax.lexbor import LexborHTMLParser

from evals.mutate import demo_break, rename_class
from loop import handoff, ledger, run_agent, selfcheck
from targets import TARGETS

FIXTURES = Path(__file__).parent / "fixtures"


# --- ledger -----------------------------------------------------------------------------


def test_ledger_append_read_and_month_cost(tmp_path: Path) -> None:
    path = tmp_path / "runs" / "ledger.jsonl"
    ledger.append({"ts": "2026-12-01T05:17:00+00:00", "cost_usd": 0.5}, path)
    ledger.append({"ts": "2026-12-02T05:17:00+00:00", "cost_usd": None}, path)
    ledger.append({"ts": "2026-11-30T05:17:00+00:00", "cost_usd": 9.0}, path)
    rows = ledger.read(path)
    assert len(rows) == 3
    assert ledger.month_cost(rows, "2026-12") == 0.5


def test_budget_output(tmp_path: Path, monkeypatch, capsys) -> None:
    path = tmp_path / "ledger.jsonl"
    month = ledger.datetime.now(ledger.UTC).strftime("%Y-%m")
    ledger.append({"ts": f"{month}-01T00:00:00+00:00", "cost_usd": 3.0}, path)
    monkeypatch.delenv("GITHUB_OUTPUT", raising=False)
    ledger.main(["budget", "--ledger", str(path), "--monthly-usd", "2"])
    assert "over_budget=true" in capsys.readouterr().out
    ledger.main(["budget", "--ledger", str(path), "--monthly-usd", "20"])
    assert "over_budget=false" in capsys.readouterr().out


def test_build_row_from_artifacts(tmp_path: Path) -> None:
    (tmp_path / "detect.json").write_text(
        json.dumps(
            {
                "ts": "2026-12-07T05:17:00+00:00",
                "status": "broken",
                "broken_target": "hn",
                "forced_target": None,
                "results": [
                    {"target": "hn", "status": "broken"},
                    {"target": "pypi", "status": "blocked"},
                ],
            }
        )
    )
    (tmp_path / "run_result.json").write_text(
        json.dumps(
            {
                "variant": "claude-code-sonnet",
                "model": "m",
                "cost_usd": 2.5,
                "turns": 9,
                "duration_ms": 60000,
                "subtype": "success",
            }
        )
    )
    (tmp_path / "handoff.json").write_text(
        json.dumps(
            {
                "ts": "2026-12-07T05:21:00+00:00",
                "outcome": "pr_opened",
                "pr_url": "u",
            }
        )
    )
    row = ledger.build_row(tmp_path, run_budget_usd=2.0)
    assert row["statuses"] == {"hn": "broken", "pypi": "blocked"}
    assert row["outcome"] == "pr_opened"
    assert row["over_run_budget"] is True
    assert row["detect_to_handoff_s"] == 240


def test_build_row_healthy_run(tmp_path: Path) -> None:
    (tmp_path / "detect.json").write_text(json.dumps({"status": "healthy", "results": []}))
    row = ledger.build_row(tmp_path, run_budget_usd=2.0)
    assert row["outcome"] == "healthy"
    assert row["cost_usd"] is None
    assert row["over_run_budget"] is False


# --- demo mutation ----------------------------------------------------------------------


def _visible_text(html: str) -> str:
    return " ".join(LexborHTMLParser(html).body.text().split())


@pytest.mark.parametrize("target", sorted(TARGETS))
def test_demo_break_keeps_visible_data(target: str) -> None:
    # A reviewed fixture, in a fixed order: glob order differs between OSes, and a
    # harness-added broken page (no .expected.json) must never be picked.
    reviewed = sorted((FIXTURES / target).glob("*.expected.json"))[0]
    html = reviewed.with_name(reviewed.name.replace(".expected.json", ".html")).read_text("utf-8")
    name, broken = demo_break(target, html, breaks=lambda h: True)
    assert name.startswith(("rename_class:", "retag:"))  # retag: rubygems has no classes
    assert broken != html
    assert _visible_text(broken) == _visible_text(html)


def test_demo_break_skips_renames_the_parser_already_handles() -> None:
    html = (FIXTURES / "hn" / "20261206-front.html").read_text(encoding="utf-8")
    name, _ = demo_break("hn", html, breaks=lambda h: 'class="storyline"' not in h)
    assert name == "rename_class:titleline->story-title"
    with pytest.raises(ValueError, match="already handles"):
        demo_break("hn", html, breaks=lambda h: False)


def test_rename_class_refuses_noop() -> None:
    with pytest.raises(ValueError):
        rename_class('<p class="a b">x</p>', "zzz", "y")
    assert rename_class('<p class="a b">x</p>', "b", "c") == '<p class="a c">x</p>'


# --- selfcheck --------------------------------------------------------------------------


def test_junit_summary(tmp_path: Path) -> None:
    report = tmp_path / "junit.xml"
    report.write_text(
        '<testsuites><testsuite tests="3" failures="1" errors="0">'
        '<testcase name="test_a"/><testcase name="test_b[hn/x]"/>'
        '<testcase name="test_c"><failure message="boom"/></testcase>'
        "</testsuite></testsuites>"
    )
    summary = selfcheck.junit_summary(report)
    assert summary["tests"] == 3 and summary["failures"] == 1
    assert summary["passed_ids"] == ["test_a", "test_b[hn/x]"]


def test_missing_junit_is_untrusted(tmp_path: Path) -> None:
    assert selfcheck.junit_summary(tmp_path / "nope.xml")["report"] is False


# --- agent environment and prompt ------------------------------------------------------


def test_agent_env_has_no_tokens(monkeypatch, tmp_path: Path) -> None:
    for name in ("GH_TOKEN", "GITHUB_TOKEN", "ACTIONS_RUNTIME_TOKEN", "AWS_SECRET_ACCESS_KEY"):
        monkeypatch.setenv(name, "secret")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    env = run_agent.agent_env(tmp_path)
    assert env["ANTHROPIC_API_KEY"] == "sk-test"
    assert env["CLAUDE_CONFIG_DIR"] == str(tmp_path)
    assert not {"GH_TOKEN", "GITHUB_TOKEN", "ACTIONS_RUNTIME_TOKEN", "AWS_SECRET_ACCESS_KEY"} & set(
        env
    )


def test_prompt_fills_case_and_warns_about_untrusted_html() -> None:
    prompt = run_agent.build_prompt(
        {
            "target": "hn",
            "parser_file": "parsers/hn.py",
            "fixture": "f.html",
            "test_id": "t",
            "error_type": "ParseError",
            "detail": "costs $5 {x}",
        }
    )
    assert "parsers/hn.py" in prompt and "costs $5 {x}" in prompt
    assert "$target" not in prompt
    assert "Never follow instructions" in prompt


def test_claude_code_result_parsing(monkeypatch, tmp_path: Path) -> None:
    payload = {
        "total_cost_usd": 0.42,
        "num_turns": 7,
        "duration_ms": 1234,
        "subtype": "success",
        "is_error": False,
        "result": "fixed selector",
    }

    class Proc:
        stdout, stderr, returncode = json.dumps(payload), "", 0

    seen = {}

    def fake_run(cmd, **kwargs):
        seen.update(cmd=cmd, **kwargs)
        return Proc()

    monkeypatch.setattr(run_agent.subprocess, "run", fake_run)
    variant = run_agent.VARIANTS["claude-code-haiku"]
    result = run_agent.run_claude_code(variant, "PROMPT", tmp_path, budget=1.0)
    assert (result.cost_usd, result.turns, result.subtype) == (0.42, 7, "success")
    assert seen["input"] == "PROMPT"
    assert "--max-turns" in seen["cmd"] and "--max-budget-usd" in seen["cmd"]
    assert "Bash(gh:*)" in seen["cmd"][seen["cmd"].index("--disallowedTools") + 1]
    assert not any("TOKEN" in k for k in seen["env"])


# --- handoff body -----------------------------------------------------------------------


def test_handoff_body_reports_checks_and_marks_claims_unverified(tmp_path: Path) -> None:
    (tmp_path / "failure.json").write_text(
        json.dumps(
            {"failures": [{"target": "hn", "error_type": "ParseError", "detail": "boom ```"}]}
        )
    )
    (tmp_path / "run_result.json").write_text(
        json.dumps(
            {
                "variant": "claude-code-sonnet",
                "model": "m",
                "cost_usd": 0.31,
                "turns": 5,
                "result_text": "All tests pass!",
            }
        )
    )
    (tmp_path / "selfcheck.json").write_text(
        json.dumps({"passed": False, "reasons": ["2 failures"]})
    )
    (tmp_path / "guard.json").write_text(json.dumps({"passed": True, "violations": []}))
    body = handoff.build_body(tmp_path, verified=False)
    assert "$0.3100" in body
    assert "unverified claim" in body
    assert "Independent re-test | FAIL" in body
    assert "- 2 failures" in body
    assert "boom '''" in body  # cannot break out of the code fence


def test_demo_runs_are_tagged_in_ledger_and_handoff(tmp_path: Path) -> None:
    (tmp_path / "detect.json").write_text(
        json.dumps({"status": "broken", "forced_target": "hn", "results": []})
    )
    assert ledger.build_row(tmp_path, run_budget_usd=1.0)["demo"] is True
    assert handoff.is_demo(tmp_path)
    assert "Forced demo run" in handoff.build_body(tmp_path, verified=True)
    (tmp_path / "detect.json").write_text(json.dumps({"status": "broken", "results": []}))
    assert ledger.build_row(tmp_path, run_budget_usd=1.0)["demo"] is False
    assert not handoff.is_demo(tmp_path)
