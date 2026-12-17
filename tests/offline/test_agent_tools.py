"""The agent's tools answer a wrong step with a way forward, not a bare exception.

From the real-gh-2019 cascade run: 30 turns, no fix. The agent called a list_dir tool that
did not exist, grepped a directory (IsADirectoryError), grepped paths that did not exist
(FileNotFoundError) and ran 11 greps that found nothing.
"""

from pathlib import Path

import pytest

from loop import raw_agent


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    fixtures = tmp_path / "tests" / "offline" / "fixtures" / "gh_trending"
    fixtures.mkdir(parents=True)
    (fixtures / "20261217-live.html").write_text(
        '<article class="Box-row"><a href="/a/b/network/members.b">Forks (1,234)</a></article>',
        encoding="utf-8",
    )
    (fixtures / "20261206-daily.html").write_text("<p>old</p>", encoding="utf-8")
    (tmp_path / "parsers").mkdir()
    (tmp_path / "parsers" / "gh_trending.py").write_text("X = 1\n", encoding="utf-8")
    (tmp_path / ".git").mkdir()
    return tmp_path


def test_the_agent_has_a_list_dir_tool(repo: Path) -> None:
    assert "list_dir" in {tool["function"]["name"] for tool in raw_agent.TOOLS}
    out = raw_agent.run_tool(repo, "list_dir", {"path": "tests/offline/fixtures/gh_trending"})
    assert "20261217-live.html" in out and "20261206-daily.html" in out
    root = raw_agent.run_tool(repo, "list_dir", {"path": "."})
    assert "parsers/" in root and "tests/" in root and ".git" not in root


def test_list_dir_stays_in_the_repository(repo: Path) -> None:
    with pytest.raises(ValueError):
        raw_agent.run_tool(repo, "list_dir", {"path": ".."})


def test_grep_on_a_directory_lists_its_files(repo: Path) -> None:
    path = "tests/offline/fixtures/gh_trending"
    with pytest.raises(ValueError, match="is a directory") as error:
        raw_agent.run_tool(repo, "grep", {"path": path, "pattern": "Box-row"})
    assert "20261217-live.html" in str(error.value)


@pytest.mark.parametrize("tool", ["read_file", "grep"])
def test_a_missing_file_names_the_files_that_exist(repo: Path, tool: str) -> None:
    args = {"path": "tests/offline/fixtures/gh_trending/live.html", "pattern": "x"}
    with pytest.raises(FileNotFoundError) as error:
        raw_agent.run_tool(repo, tool, args)
    assert "20261217-live.html" in str(error.value)


def test_a_regex_that_finds_nothing_falls_back_to_plain_text(repo: Path) -> None:
    # Text copied from a page is full of regex characters: as a regex, "Forks (1,234)"
    # looks for "Forks 1,234" and finds nothing.
    path = "tests/offline/fixtures/gh_trending/20261217-live.html"
    out = raw_agent.run_tool(repo, "grep", {"path": path, "pattern": "Forks (1,234)"})
    assert out.startswith("no regex matches; as plain text:\n@")
    assert "members.b" in out
    assert raw_agent.run_tool(repo, "grep", {"path": path, "pattern": "Box-row"}).startswith("@")


def test_no_matches_says_how_much_was_searched(repo: Path) -> None:
    path = "parsers/gh_trending.py"
    out = raw_agent.run_tool(repo, "grep", {"path": path, "pattern": "nothing here"})
    assert out == "no matches in parsers/gh_trending.py (6 chars)"
