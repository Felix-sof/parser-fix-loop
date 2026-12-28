"""Tool set 2: the agent's tools answer a wrong step with a way forward, not a bare error.

From the real-gh-2019 cascade run: 30 turns, no fix. The agent called a list_dir tool that
did not exist, grepped a directory (IsADirectoryError), grepped paths that did not exist
(FileNotFoundError) and ran 11 greps that found nothing.

Set 2 is opt-in per variant (`tools = 2` in loop/models.toml) so it can be measured against
set 1 in the same eval matrix; set 1, which the default variant uses, stays as it was.
"""

import json
from pathlib import Path

import openai
import pytest

from loop import models, raw_agent

run_tool = raw_agent.run_tool_v2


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
    assert "list_dir" in {tool["function"]["name"] for tool in raw_agent.TOOLS_V2}
    out = run_tool(repo, "list_dir", {"path": "tests/offline/fixtures/gh_trending"})
    assert "20261217-live.html" in out and "20261206-daily.html" in out
    root = run_tool(repo, "list_dir", {"path": "."})
    assert "parsers/" in root and "tests/" in root and ".git" not in root


def test_list_dir_stays_in_the_repository(repo: Path) -> None:
    with pytest.raises(ValueError):
        run_tool(repo, "list_dir", {"path": ".."})


def test_grep_on_a_directory_lists_its_files(repo: Path) -> None:
    path = "tests/offline/fixtures/gh_trending"
    with pytest.raises(ValueError, match="is a directory") as error:
        run_tool(repo, "grep", {"path": path, "pattern": "Box-row"})
    assert "20261217-live.html" in str(error.value)


@pytest.mark.parametrize("tool", ["read_file", "grep"])
def test_a_missing_file_names_the_files_that_exist(repo: Path, tool: str) -> None:
    args = {"path": "tests/offline/fixtures/gh_trending/live.html", "pattern": "x"}
    with pytest.raises(FileNotFoundError) as error:
        run_tool(repo, tool, args)
    assert "20261217-live.html" in str(error.value)


def test_a_regex_that_finds_nothing_falls_back_to_plain_text(repo: Path) -> None:
    # Text copied from a page is full of regex characters: as a regex, "Forks (1,234)"
    # looks for "Forks 1,234" and finds nothing.
    path = "tests/offline/fixtures/gh_trending/20261217-live.html"
    out = run_tool(repo, "grep", {"path": path, "pattern": "Forks (1,234)"})
    assert out.startswith("no regex matches; as plain text:\n@")
    assert "members.b" in out
    assert run_tool(repo, "grep", {"path": path, "pattern": "Box-row"}).startswith("@")


def test_no_matches_says_how_much_was_searched(repo: Path) -> None:
    path = "parsers/gh_trending.py"
    out = run_tool(repo, "grep", {"path": path, "pattern": "nothing here"})
    assert out == "no matches in parsers/gh_trending.py (6 chars)"


# --- set 1 is unchanged, and the variants pick their set ----------------------------------


def test_tool_set_1_is_unchanged(repo: Path) -> None:
    names = [tool["function"]["name"] for tool in raw_agent.TOOLS_V1]
    assert names == ["read_file", "grep", "write_file", "run_tests"]
    path = "parsers/gh_trending.py"
    assert raw_agent.run_tool(repo, "grep", {"path": path, "pattern": "nothing"}) == "no matches"
    with pytest.raises(OSError):  # a bare error, as before
        raw_agent.run_tool(repo, "grep", {"path": "tests/offline/fixtures", "pattern": "x"})
    with pytest.raises(ValueError, match="unknown tool"):
        raw_agent.run_tool(repo, "list_dir", {"path": "."})


def test_variants_choose_their_tool_set() -> None:
    found = models.variants()
    assert found["cascade-gemini"].tools == 1  # the default the loop runs
    assert found["raw-api-gemini"].tools == 1
    tools2 = found["cascade-gemini-tools2"]
    assert (tools2.tools, tools2.kind, tools2.model) == (
        2,
        "cascade",
        found["cascade-gemini"].model,
    )


class _Client:
    """Records the tool list of each request; answers once, with no tool call."""

    def __init__(self) -> None:
        self.tools: list[list[str]] = []
        self.chat = self.completions = self

    def create(self, **request):
        self.tools.append([tool["function"]["name"] for tool in request["tools"]])
        return openai.types.chat.ChatCompletion.model_validate({
            "id": "x", "object": "chat.completion", "created": 0, "model": "m",
            "choices": [{"index": 0, "finish_reason": "stop",
                         "message": {"role": "assistant", "content": "done"}}],
            "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
        })  # fmt: skip


@pytest.mark.parametrize(
    ("name", "has_list_dir"), [("raw-api-gemini", False), ("cascade-gemini-tools2", True)]
)
def test_the_agent_is_offered_its_variants_tool_set(
    monkeypatch, tmp_path: Path, name: str, has_list_dir: bool
) -> None:
    monkeypatch.setattr(raw_agent.time, "sleep", lambda s: None)
    raw_agent.Throttle._last.clear()
    client = _Client()
    raw_agent.run_raw_agent(models.variants()[name], "P", tmp_path, budget=0.0, client=client)
    assert ("list_dir" in client.tools[0]) is has_list_dir


def test_a_text_tool_call_is_read_only_for_tools_in_the_set() -> None:
    text = json.dumps({"name": "list_dir", "arguments": {"path": "."}})
    assert raw_agent.text_tool_calls(text, 1, raw_agent.TOOLS_V1) == []
    assert raw_agent.text_tool_calls(text, 1, raw_agent.TOOLS_V2)
