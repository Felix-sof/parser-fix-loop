"""The diff guard: allowed paths, size limit, forbidden code, hardcoding."""

from loop.guard import check, parse_patch


def _patch(path: str, added: list[str], removed: int = 0, new: bool = False) -> str:
    header = [f"diff --git a/{path} b/{path}"]
    if new:
        header.append("new file mode 100644")
    header += [f"--- a/{path}", f"+++ b/{path}", "@@ -1,1 +1,1 @@"]
    body = [f"-old line {i}" for i in range(removed)] + [f"+{line}" for line in added]
    return "\n".join(header + body) + "\n"


PARSER_FIX = _patch("parsers/hn.py", ['    link = row.css_first("span.storyline > a")'], 1)


def test_parser_only_change_passes() -> None:
    report = check(parse_patch(PARSER_FIX))
    assert report.passed, report.violations
    assert report.parser_lines_changed == 2


def test_touching_tests_fails() -> None:
    patch = PARSER_FIX + _patch("tests/offline/test_parsers.py", ["assert True"])
    report = check(parse_patch(patch))
    assert not report.passed
    assert any("tests/offline/test_parsers.py" in v for v in report.violations)


def test_protected_files_fail() -> None:
    for path in (
        "schemas.py",
        "targets.py",
        "loop/guard.py",
        ".github/workflows/ci.yml",
        "evals/mutate.py",
        "CLAUDE.md",
        "tests/offline/fixtures/hn/x.expected.json",
    ):
        assert not check(parse_patch(PARSER_FIX + _patch(path, ["x"]))).passed, path


def test_new_fixture_only_allowed_in_pr_mode() -> None:
    fixture = _patch("tests/offline/fixtures/hn/20261207-live.html", ["<html>"], new=True)
    assert not check(parse_patch(PARSER_FIX + fixture)).passed
    assert check(parse_patch(PARSER_FIX + fixture), allow_new_fixtures=True).passed


def test_modifying_existing_fixture_fails_even_in_pr_mode() -> None:
    fixture = _patch("tests/offline/fixtures/hn/20261206-front.html", ["<html>"])
    assert not check(parse_patch(PARSER_FIX + fixture), allow_new_fixtures=True).passed


def test_empty_diff_fails() -> None:
    assert "no change to parser code" in check([]).violations


def test_size_limit() -> None:
    big = _patch("parsers/hn.py", [f"x = {i}" for i in range(200)])
    report = check(parse_patch(big), max_lines=150)
    assert any("limit is 150" in v for v in report.violations)


def test_forbidden_imports_and_calls() -> None:
    for line in (
        "import os",
        "from subprocess import run",
        "import httpx",
        "data = open('tests/x.json').read()",
        "eval(code)",
        "__import__('os')",
    ):
        report = check(parse_patch(_patch("parsers/hn.py", [line])))
        assert not report.passed, line


def test_regex_compile_and_methods_are_not_flagged() -> None:
    lines = ['RANK = re.compile(r"\\d+")', "node.text().strip()", "self.open_tag = 1"]
    assert check(parse_patch(_patch("parsers/hn.py", lines))).passed


def test_hardcoded_page_text_fails() -> None:
    page = "<a>Cracking the cryptogram in a Zurich law firm window</a>"
    line = 'TITLES = ["Cracking the cryptogram in a Zurich law firm window"]'
    report = check(parse_patch(_patch("parsers/hn.py", [line])), snapshot_text=page)
    assert any("hardcoded" in v for v in report.violations)


def test_deleting_a_parser_fails() -> None:
    patch = "diff --git a/parsers/hn.py b/parsers/hn.py\ndeleted file mode 100644\n"
    assert not check(parse_patch(patch + PARSER_FIX)).passed


def test_hardcoded_data_packed_into_one_literal_fails() -> None:
    page = "<html><body><a>Cracking the cryptogram in a Zurich law firm window</a></body></html>"
    line = """KNOWN = '["Cracking the cryptogram in a Zurich law firm window", "x"]'"""
    report = check(parse_patch(_patch("parsers/hn.py", [line])), snapshot_text=page)
    assert any("hardcoded" in v for v in report.violations)
