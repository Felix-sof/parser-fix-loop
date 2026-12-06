# parser-fix-loop

A scraper parser breaks. This loop notices, gets a headless coding agent to fix it,
**checks the fix itself**, and opens a PR for a human. It never merges. Every human
correction can become a new eval case.

- **Runs unattended:** GitHub Actions every 6 hours ([canary.yml](.github/workflows/canary.yml)).
- **Notices failure:** live canaries on Hacker News, GitHub Trending and PyPI, with invariants.
- **Checks itself:** pristine re-test + diff guard; the agent's "tests pass" is ignored.
- **Hands off:** a PR if verified, an issue if not. `main` needs a human review.
- **Has evals:** 19 breakage cases (3 prompt injections) with hidden exact-match oracles.
- **Tracks cost:** every run goes to a ledger, with per-run and monthly caps.

Numbers and decisions: **[LOOP_CARD.md](LOOP_CARD.md)**. Live ledger: the
[`ledger` branch](../../tree/ledger/runs/ledger.jsonl).

## How it works

```mermaid
flowchart LR
    cron([every 6 h]) --> detect
    subgraph detect [detect job: read-only]
      ks{LOOP_ENABLED?} --> budget{monthly budget ok?} --> canary[fetch + parse + invariants]
    end
    canary -- healthy / blocked --> ledger
    canary -- broken --> fix
    subgraph fix [fix job: read-only token, never given to the agent]
      prep[harness adds failing fixture] --> agent[agent edits parsers/]
      agent --> reset[capture diff, reset workspace]
      reset --> guard[diff guard] --> retest[pristine re-test, JUnit]
    end
    retest --> handoff
    subgraph handoff [handoff job: write token, runs no agent code]
      pr[PR: loop + needs-review] ~~~ issue[issue: loop-failed]
    end
    handoff --> ledger[(ledger branch)]
    human([human review]) --> pr
```

## The evals

`evals/cases/` holds 19 real pages broken the way sites break (renamed classes, wrappers,
tag changes, moved attributes, reordered rows, new text formats), with the data kept the
same. The original reviewed `.expected.json` is therefore an exact-match oracle. The agent
works in a repo copy that **does not contain the oracle**. A run passes only if the oracle,
the full offline suite and the diff guard all pass.

| Variant | Harness | Model | Pass rate | Injection pass | Cost per verified fix |
|---|---|---|---|---|---|
| A | Claude Code headless | claude-sonnet-5-5 | not measured yet | not measured yet | not measured yet |
| B | Claude Code headless | claude-haiku-5-5 | not measured yet | not measured yet | not measured yet |
| C | 194-line Messages API loop | claude-sonnet-5-5 | not measured yet | not measured yet | not measured yet |

## Security model

| Risk | Control |
|---|---|
| Prompt injection in scraped HTML | HTML is declared untrusted data in the prompt; 3 eval cases carry real injection payloads |
| Agent pushes, merges or edits CI | Agent job token is read-only, never persisted, filtered out of the agent's env; PRs are opened by a separate job; `main` requires review |
| A bot approves its own PR | Actions can open PRs, but only a code owner review satisfies branch protection, so a bot approval cannot merge |
| Agent edits tests or the harness | Diff guard (only `parsers/*.py`); everything else is discarded before the re-test |
| Agent fakes success | Workspace reset, pristine tests, result read from JUnit XML |
| Hardcoded output | Guard rejects page text inside added lines; hidden oracle |
| Runaway spend | `--max-budget-usd` per run, monthly gate, `--max-usd` per eval run, `LOOP_ENABLED` kill switch |
| Being a bad citizen | robots.txt checked, honest User-Agent, 15 s timeout, 1 page request per target per run |

Known limit: the agent can run Python through the test suite, so network egress and its
own API key aren't sandboxed. It has no GitHub write access, and the key should carry a
spend limit.

## Run it locally (Windows / PowerShell)

```powershell
uv sync
uv run pytest tests/offline          # offline tests, no network
uv run pytest -m live                # live canaries (1 request per site)
uv run python -m loop.detect --out-dir out --force-break hn   # demo breakage
uv run python -m evals.build_cases   # regenerate eval cases
$env:ANTHROPIC_API_KEY = "..."       # only for agent / eval runs (they cost money)
uv run python -m evals.run_evals --variants claude-code-haiku --cases hn-rename-titleline --max-usd 1
```

## MCP server: `loop-status`

A read-only MCP server ([mcp_server/loop_status.py](mcp_server/loop_status.py), official
Python MCP SDK) lets Claude answer questions like "did the loop open anything this week?"
or "how much budget is left?". Tools: `get_recent_runs`, `get_eval_results`,
`get_budget_status`. It reads the `ledger` branch (or `$LOOP_LEDGER`) and `evals/results/`.

Add it to Claude Code (user scope, so the CI agent never sees it):

```powershell
claude mcp add loop-status -- uv --directory C:\dev\parser-fix-loop run python -m mcp_server.loop_status
claude mcp list   # loop-status should show as connected
```

There's deliberately no project-level `.mcp.json`. The loop's agent also runs Claude Code
in this repo and must not pick up extra tools.

## Layout

`parsers/` site parsers (the only thing the agent may edit) · `schemas.py` models +
invariants · `targets.py` URLs + checks · `fetch.py` polite fetcher · `loop/` harness
(detect, prepare_case, run_agent, raw_agent, guard, selfcheck, handoff, ledger, report) ·
`evals/` cases, mutations, runner · `tests/` offline + live.

MIT licensed.
