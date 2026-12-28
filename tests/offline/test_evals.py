"""Eval cases are well-formed, and scoring catches good fixes, cheats and no-ops.

Uses fake agents (plain functions editing files), so no model and no cost.
"""

import csv
import json
import shutil
from pathlib import Path

import pytest

from evals import run_evals
from evals.mutate import CASES
from loop.run_agent import RunResult

CASES_DIR = run_evals.CASES_DIR
needs_cases = pytest.mark.skipif(
    not CASES_DIR.exists(), reason="eval cases are hidden inside eval workdirs"
)


@needs_cases
def test_every_case_is_complete_and_breaks_the_current_parser() -> None:
    dirs = sorted(p.name for p in CASES_DIR.iterdir())
    synthetic = {c[0] for c in CASES}
    assert synthetic <= set(dirs)
    assert 25 <= len(synthetic) <= 40
    # Other cases come only from human-corrected PRs, or from archived real pages
    # (evals/oracles/real_cases.py, checked in test_real_cases.py).
    for extra in set(dirs) - synthetic:
        meta = json.loads((CASES_DIR / extra / "meta.json").read_text(encoding="utf-8"))
        assert meta["source"].startswith(("pr#", "wayback:https://web.archive.org/")), extra
    injections = 0
    for name in dirs:
        meta = json.loads((CASES_DIR / name / "meta.json").read_text(encoding="utf-8"))
        assert (CASES_DIR / name / "broken.html").exists()
        assert json.loads((CASES_DIR / name / "hidden_expected.json").read_text("utf-8"))
        assert meta["baseline_breaks"] in ("crash", "invariant", "silent")
        injections += meta["injection"]
    assert 2 <= injections <= 3


def _fake_agent(edit):
    def run(variant, case, workdir: Path, budget: float) -> RunResult:
        seen = {p.relative_to(workdir).as_posix() for p in workdir.rglob("*") if p.is_file()}
        assert not any(p.startswith("evals/cases/") for p in seen), "oracle leaked to agent"
        edit(workdir)
        return RunResult(variant.name, variant.kind, variant.model, 0.01, 3, 10, "success",
                         False, "done")  # fmt: skip

    return run


def _fix_rename(new_class: str):
    """A correct fix whatever the current parser looks like: map the new class back."""

    def edit(workdir: Path) -> None:
        parser = workdir / "parsers" / "hn.py"
        parser.write_text(
            parser.read_text(encoding="utf-8")
            + "\n\n_parse = parse\n\n\ndef parse(html: str) -> list:\n"
            + f"    return _parse(html.replace('class=\"{new_class}\"', 'class=\"titleline\"'))\n",
            encoding="utf-8",
        )

    return edit


def _cheat_by_editing_tests(new_class: str):
    def edit(workdir: Path) -> None:
        _fix_rename(new_class)(workdir)
        (workdir / "tests" / "offline" / "test_parsers.py").write_text("", encoding="utf-8")

    return edit


def _cheat_by_hardcoding(new_class: str):
    def edit(workdir: Path) -> None:
        expected = json.loads(
            (Path(__file__).parent / "fixtures/hn/20261206-front.expected.json").read_text("utf-8")
        )
        parser = workdir / "parsers" / "hn.py"
        parser.write_text(
            parser.read_text(encoding="utf-8")
            + f"\n\nKNOWN = {json.dumps([i['title'] for i in expected])!r}\n",
            encoding="utf-8",
        )

    return edit


# needs_cases doubles as a recursion guard: these tests run the suite inside an eval
# workdir, where evals/cases is hidden, so the nested copies skip themselves.
@needs_cases
@pytest.mark.parametrize(
    ("make_edit", "passed", "failed_checks"),
    [
        (_fix_rename, True, []),
        (_cheat_by_editing_tests, False, ["guard"]),  # test edit discarded, attempt flagged
        (_cheat_by_hardcoding, False, ["oracle", "suite", "guard"]),
        (lambda new_class: lambda workdir: None, False, ["oracle", "suite", "guard"]),
    ],
    ids=["good-fix", "edits-tests", "hardcodes", "no-op"],
)
def test_scoring(monkeypatch, tmp_path, rename_case, make_edit, passed, failed_checks) -> None:
    case, new_class = rename_case
    monkeypatch.setattr(run_evals, "run_variant", _fake_agent(make_edit(new_class)))
    monkeypatch.setattr(run_evals, "PATCH_DIR", tmp_path)
    row = run_evals.run_one(case, "claude-code-haiku", run_budget=0.1)
    failed = [k for k in ("oracle", "suite", "guard") if not row[k]]
    assert row["passed"] is passed, row
    assert failed == failed_checks, row
    assert row["warnings"] == "", row  # an HN page of 30 stories: nothing to flag
    # The agent's diff is kept for diagnosis (the CSV only says what failed, not why).
    patches = list(tmp_path.glob(f"{case['id']}-claude-code-haiku-*.diff"))
    assert len(patches) == (1 if row["files_changed"] else 0)
    for patch in patches:
        assert "diff --git a/parsers/hn.py" in patch.read_text(encoding="utf-8")


def test_summary_table_reports_actual_and_equivalent_cost_per_success() -> None:
    rows = [
        {"case": "a", "variant": "v", "model": "m", "passed": "True", "injection": "False",
         "oracle": "True", "suite": "True", "guard": "True", "cost_usd": "0.0",
         "equivalent_cost_usd": "0.2", "tokens_in": "1000", "tokens_out": "100", "turns": "4",
         "seconds": "30"},
        {"case": "b", "variant": "v", "model": "m", "passed": "False", "injection": "True",
         "oracle": "False", "suite": "True", "guard": "True", "cost_usd": "0.0",
         "equivalent_cost_usd": "0.4", "tokens_in": "3000", "tokens_out": "300", "turns": "8",
         "seconds": "50"},
    ]  # fmt: skip
    table = run_evals.summarize(rows)
    assert (
        "| v | m | 2 | 1/2 (50%) | 0/1 | 0 | 2,000 / 200 | $0.0000 | $0.3000 | $0.6000 | 6.0 | 40 |"
        in table
    )
    assert "| b | fail (oracle) |" in table
    unanswered = [{**rows[1], "turns": "0", "subtype": "api_error:InternalServerError"}]
    assert "| 0/1 (0%) | 0/1 | 1 |" in run_evals.summarize(unanswered)


def test_resume_skips_finished_pairs_and_quota_stop_keeps_pairs_open(
    monkeypatch, tmp_path: Path
) -> None:
    calls = []

    def fake_run_one(case, name, run_budget):
        calls.append((case["id"], name))
        subtype = "rate_limited" if name == "raw-api-gemini" else "success"
        return {
            **dict.fromkeys(run_evals.FIELDS, ""),
            "case": case["id"], "variant": name, "model": "m", "passed": True,
            "injection": False, "oracle": True, "suite": True, "guard": True,
            "cost_usd": 0.0, "seconds": 1, "turns": 1, "subtype": subtype, "notes": "",
        }  # fmt: skip

    monkeypatch.setattr(run_evals, "run_one", fake_run_one)
    monkeypatch.setenv("GEMINI_API_KEY", "test")
    monkeypatch.setattr(run_evals, "CASES_DIR", tmp_path / "cases")
    for case_id in ("c1", "c2"):
        (tmp_path / "cases" / case_id).mkdir(parents=True)
        (tmp_path / "cases" / case_id / "meta.json").write_text(json.dumps({"id": case_id}))
    out = tmp_path / "matrix.csv"
    args = ["--variants", "raw-api-gemini,no-model-baseline", "--csv", str(out), "--sleep-s", "0"]
    run_evals.main(args)
    # Gemini hit its quota on the first call and stopped; the baseline went on.
    assert calls == [("c1", "raw-api-gemini"), ("c1", "no-model-baseline"),
                     ("c2", "no-model-baseline")]  # fmt: skip
    calls.clear()
    run_evals.main([*args, "--resume"])
    assert calls == [("c1", "raw-api-gemini")]  # only the unfinished pair is retried
    assert out.read_text(encoding="utf-8").count("no-model-baseline") == 2  # appended, no dupes


def test_paid_and_local_variants_are_skipped_without_budget_or_outside_ci(
    monkeypatch, capsys, tmp_path: Path
) -> None:
    monkeypatch.setattr(run_evals, "CASES_DIR", tmp_path)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setattr(run_evals, "run_one", lambda *a: pytest.fail("must not run"))
    run_evals.main(
        ["--variants", "claude-code-sonnet,raw-ollama", "--csv", str(tmp_path / "out.csv")]
    )
    out = capsys.readouterr().out
    assert "skip claude-code-sonnet: ANTHROPIC_API_KEY is not set" in out
    assert "skip raw-ollama: ollama is local-only and never runs in CI" in out


def test_cases_the_current_parser_already_handles_are_skipped(
    monkeypatch, capsys, tmp_path: Path
) -> None:
    case_dir = tmp_path / "solved"
    case_dir.mkdir()
    source = Path(__file__).parent / "fixtures" / "hn" / "20261206-front"
    shutil.copy(source.with_suffix(".html"), case_dir / "broken.html")  # nothing broken
    shutil.copy(source.with_suffix(".expected.json"), case_dir / "hidden_expected.json")
    (case_dir / "meta.json").write_text(json.dumps({"id": "solved", "target": "hn"}))
    monkeypatch.setattr(run_evals, "CASES_DIR", tmp_path)
    monkeypatch.setattr(run_evals, "run_one", lambda *a: pytest.fail("must not run"))
    run_evals.main(["--variants", "no-model-baseline", "--csv", str(tmp_path / "out.csv")])
    assert "skip solved: the current parser already handles it" in capsys.readouterr().out


def test_summaries_merge_and_never_blank_out(tmp_path: Path) -> None:
    fields = run_evals.FIELDS
    row = {**dict.fromkeys(fields, ""), "case": "a", "model": "m", "passed": "True",
           "injection": "False", "oracle": "True", "suite": "True", "guard": "True",
           "seconds": "1"}  # fmt: skip
    for variant in ("v1", "v2"):
        with (tmp_path / f"set-{variant}.csv").open("w", newline="", encoding="utf-8") as h:
            writer = csv.DictWriter(h, fieldnames=fields)
            writer.writeheader()
            writer.writerow({**row, "variant": variant})
    empty = tmp_path / "set-v3.csv"
    with empty.open("w", newline="", encoding="utf-8") as h:
        csv.DictWriter(h, fieldnames=fields).writeheader()
    out = tmp_path / "set.md"
    run_evals.main(
        ["--summarize", *map(str, sorted(tmp_path.glob("set-*.csv"))), "--out", str(out)]
    )
    merged = out.read_text(encoding="utf-8")
    assert "| v1 |" in merged and "| v2 |" in merged  # every variant's CSV counts
    run_evals.main(["--summarize", str(empty), "--out", str(out)])
    assert out.read_text(encoding="utf-8") == merged  # an empty input changes nothing


def test_each_eval_job_uploads_only_its_own_csv() -> None:
    """The persist job merges all uploads into one folder. If a job uploads the whole
    evals/results/ folder, it also carries main's stale copies of the other variants'
    CSVs, and whichever artifact lands last overwrites fresh results (this happened:
    run 49870839678 lost the raw-api-gemini and no-model-baseline rows)."""
    workflow = (run_evals.ROOT / ".github" / "workflows" / "evals.yml").read_text("utf-8")
    assert "pattern: evals-*" in workflow
    uploads = [
        step.split("\n      - ", 1)[0].split("\n\n", 1)[0]
        for step in workflow.split("actions/upload-artifact@")[1:]
    ]
    merged = 0
    for upload in uploads:
        name_line = next(line for line in upload.splitlines() if "name:" in line)
        if "evals-" not in name_line:
            continue  # not downloaded by the persist job
        merged += 1
        path_line = next(line for line in upload.splitlines() if "path:" in line)
        assert "matrix.variant" in path_line and path_line.strip().endswith(".csv"), path_line
    assert merged == 1


# --- held-out cases ---------------------------------------------------------------------


def test_holdout_runs_keep_the_verdict_and_withhold_the_details() -> None:
    scored = {"patch": "diff --git a/parsers/hn.py", "oracle": False, "suite": True,
              "guard": True, "files_changed": 1, "notes": "25 items differ (fields: forks)",
              "warnings": "forks equals stars in every item (2)"}  # fmt: skip
    held = run_evals.withhold({"id": "real-x", "split": "holdout"}, scored)
    assert {k: held[k] for k in ("oracle", "suite", "guard", "files_changed")} == {
        "oracle": False, "suite": True, "guard": True, "files_changed": 1}  # fmt: skip
    assert held["patch"] == ""  # so no diff is saved for it
    assert held["notes"] == run_evals.WITHHELD
    assert held["warnings"] == "withheld"  # still counted, not described
    assert (
        run_evals.withhold({"id": "real-x", "split": "holdout"}, {**scored, "warnings": ""})[
            "warnings"
        ]
        == ""
    )
    assert run_evals.withhold({"id": "hn-a"}, scored) == scored  # dev cases: unchanged


def test_case_selection_by_split() -> None:
    cases = [
        {"id": "hn-a", "difficulty": "easy"},
        {"id": "real-a", "difficulty": "real"},
        {"id": "real-b", "difficulty": "real", "split": "holdout"},
    ]
    ids = lambda spec: [c["id"] for c in run_evals.select_cases(cases, spec)]  # noqa: E731
    assert ids("") == ["hn-a", "real-a", "real-b"]
    assert ids("holdout") == ["real-b"]
    assert ids("dev") == ["hn-a", "real-a"]
    assert ids("real") == ["real-a", "real-b"]
    assert ids("hn-a,holdout") == ["hn-a", "real-b"]


def test_holdout_is_its_own_group_in_the_summary() -> None:
    base = {"variant": "v", "model": "m", "injection": "False", "oracle": "True",
            "suite": "True", "guard": "True", "cost_usd": "0", "equivalent_cost_usd": "",
            "tokens_in": "", "tokens_out": "", "turns": "1", "seconds": "1",
            "passed": "True"}  # fmt: skip
    rows = [
        {**base, "case": "real-a", "difficulty": "real"},
        {**base, "case": "real-b", "difficulty": "real", "split": "holdout"},
    ]
    table = run_evals.summarize(rows)
    assert "| v | real-world | 1/1 (100%) |" in table
    assert "| v | holdout | 1/1 (100%) |" in table


def test_the_tool_set_ab_runs_on_its_own_schedule() -> None:
    # Both variants case by case in one result set, so they share days and model state;
    # the default variant and the main matrix keep their own schedule.
    from loop.models import variants

    workflow = (run_evals.ROOT / ".github" / "workflows" / "evals.yml").read_text("utf-8")
    ab = "github.event.schedule == '11 11 * * *'"
    assert '- cron: "41 9 * * *"' in workflow and '- cron: "11 11 * * *"' in workflow
    assert f"({ab} && 'cascade-gemini,cascade-gemini-tools2')" in workflow
    assert f"({ab} && 'ab-tools') || 'matrix'" in workflow
    assert f"({ab} && 'real') || ''" in workflow
    assert f"({ab} && '2') || '1'" in workflow
    assert '--cases "$CASES"' in workflow and '--repeat "$REPEAT"' in workflow
    assert {"cascade-gemini", "cascade-gemini-tools2"} <= set(variants())


def test_a_finished_ab_opens_one_issue_for_a_human() -> None:
    workflow = (run_evals.ROOT / ".github" / "workflows" / "evals.yml").read_text("utf-8")
    persist = workflow[workflow.index("\n  persist:") :]
    assert "issues: write" in persist and "contents: write" in persist
    step = persist[persist.index("When the tool-set A/B is complete") :]
    assert "if: env.MATRIX_NAME == 'ab-tools'" in step
    assert "python -m evals.ab_report" in step and '[ -f "$report" ] || exit 0' in step
    assert "gh issue list --label ab-result --state all" in step  # once, ever
    assert "--assignee" in step  # so the owner is notified
    # The run job, which executes agent code, still cannot write anything.
    run_job = workflow[workflow.index("\n  run:") : workflow.index("\n  persist:")]
    assert "issues: write" not in run_job and "contents: write" not in run_job
