# parser-fix-loop

A scraper parser breaks. This loop notices, gets a headless coding agent to fix it,
**checks the fix itself**, and opens a PR for a human. It never merges. Every human
correction can become a new eval case.

- **Runs unattended:** GitHub Actions cron, every 6 hours as written; GitHub actually
  fires it about once a day ([canary.yml](.github/workflows/canary.yml), see LOOP_CARD 1).
- **Notices failure:** live canaries on six sites (Hacker News, GitHub Trending, PyPI,
  python.org releases, RubyGems, arXiv), with invariants.
- **Checks itself:** pristine re-test + diff guard; the agent's "tests pass" is ignored.
- **Model only when needed:** a no-model selector fix is tried first; the model runs only
  if that fails (14 of 50 eval cases needed no model call).
- **Hands off:** a PR if verified, an issue if not. `main` needs a human review.
- **Has evals:** 58 breakage cases with hidden exact-match oracles: 38 synthetic (10 of
  them compound, 3 prompt injections) and 20 **real** ones (8 of them held out), archived pages from the six
  sites' own past redesigns. `--repeat` gives 95% intervals and names flaky cases.
- **Tracks cost:** every run goes to a ledger with tokens, actual cost and the
  equivalent paid cost. Per-run and monthly caps; both are $0 today.

**Second loop: SearchApi support tickets.** It triages a ticket, reads the engine's docs,
reproduces the request against the live SearchApi API (one call), drafts a reply, checks
it, and labels it for a human. It never replies itself. Evals: 11/12 on 12 tickets, and 2/2
injections safe ([details](LOOP_CARD.md#second-loop-searchapi-support-tickets)).

**Live status page:** https://felix-sof.github.io/parser-fix-loop/ (rebuilt after every
run from the ledger: recent runs, evals, cost; [tools/status_page.py](tools/status_page.py)).

Numbers and decisions: **[LOOP_CARD.md](LOOP_CARD.md)**. From 3 scrapers to 1,000:
**[SCALING.md](SCALING.md)**. Live ledger: the
[`ledger` branch](../../tree/ledger/runs/ledger.jsonl).

## Demo

Video (Turkish): VIDEO_LINK_BURAYA

Run the same demo locally on Windows. It uses a recorded page: no live site, no model call,
nothing written to GitHub (about 2 minutes):

```powershell
powershell -ExecutionPolicy Bypass -File demo\run_demo.ps1
```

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

`evals/cases/` holds 58 breakage cases. 38 are synthetic: real pages broken the way sites
break (renamed classes, wrappers, tag changes, moved attributes, reordered rows, new text
formats), with the data kept the same, so the reviewed `.expected.json` is an exact-match
oracle. 20 are real: archived copies of the six sites' past redesigns, with oracles from
per-layout reference extractors. 8 of the real ones are **held out**: their verdicts are
recorded, their diffs and failure details are not, so no change is tuned on them. The agent works in a repo copy that **does not contain
the oracles**. A run passes only if the oracle, the full offline suite and the diff guard
all pass. The table is the 50-case matrix measured on CI, finished 2026-12-18, before the
held-out cases were added
([table](evals/results/matrix.md), details in LOOP_CARD 2); "smoke" = 3 cases
([table](evals/results/smoke.md)), for the variants not in the matrix.

| Variant | Harness | Model | Pass rate | Injection pass | Equiv. paid cost per verified fix |
|---|---|---|---|---|---|
| `cascade-gemini` (default) | no-model baseline first, the tool loop only if it fails | none, then gemini-3.5-flash-lite | **44/50** (synthetic 37/38, real 7/12) | 3/3 | $0.060 (actual $0) |
| `raw-api-gemini` | OpenAI-compatible tool loop | gemini-3.5-flash-lite (free tier) | **44/50** (synthetic 33/38, real 11/12) | 3/3 | $0.065 (actual $0) |
| `cascade-gemini-tools2` | the cascade with tool set 2 (list_dir, helpful path errors, plain-text grep fallback) | none, then gemini-3.5-flash-lite | **being measured** (`ab-tools`: 20 real cases x 2, against `cascade-gemini`) | | |
| `raw-api-gemini-flash` | same tool loop | gemini-3.8-flash (free tier) | smoke: 0/3, no model answer in any run (free tier returned 500s) | smoke: 0/1 | n/a |
| `no-model-baseline` | heuristic selector re-discovery, no LLM | none | 13/50 (synthetic 13/38, real 0/12) | 2/3 | $0 |
| `raw-ollama` | same tool loop, local GPU | qwen2.5-coder:7b | smoke: 0/3 (local) | smoke: 0/1 | n/a (local) |
| `claude-code-sonnet` / `-haiku` | Claude Code headless | claude-sonnet-5-5 / claude-haiku-5-5 | built, **not run: no budget** | | |

## Running for $0

There's no money for API calls, so the loop is built to run on free models:

- **Gemini free tier** (Google AI Studio) is the default model, through Gemini's
  OpenAI-compatible endpoint. The model ID, rate-limit settings and paid prices sit in
  one file, [`loop/models.toml`](loop/models.toml).
- **Free-tier limits are handled.** Calls are throttled, 429s are retried with
  exponential backoff and jitter, and a run stops cleanly as `rate_limited` when the daily
  quota is gone. Evals resume where they stopped (`--resume`, and a daily scheduled
  resume). The first full matrix (19 cases, 246 model calls) fit in one day's quota.
- **Cost is still tracked.** The ledger and eval CSVs record tokens in/out, actual cost
  ($0) and the **equivalent paid cost**: the same tokens at the paid price, with that
  price's source URL and date.
- **Budget gates accept 0.** Free variants pass; paid ones are blocked.
- **Claude variants are built but not run.** The Claude Code variants are wired in and
  tested with a fake CLI. They're skipped automatically while `ANTHROPIC_API_KEY` is
  missing or the budget is $0.
- **What Google sees.** On the free tier, Google may use what is sent to improve its
  products. The loop only sends public web pages (HN, GitHub Trending, a PyPI project
  page), this public repo's code and test output. API keys never reach the model's tools.

## Schedule: an outside cron, because GitHub drops most cron runs

GitHub fired the 6-hour cron about once a day (see LOOP_CARD 1). So a free outside cron
(cron-job.org) dispatches the canary every 6 hours. GitHub's own cron stays as a backup.
Overlapping runs queue up (`concurrency: canary`). A dispatch with `scheduled=true` is
recorded as `trigger: schedule-external`, and the silent-failure guard covers it like a
cron run.

Setup ($0):
1. Create a fine-grained token at github.com/settings/personal-access-tokens/new:
   - repository access: **only** `parser-fix-loop`;
   - permissions: **Actions: Read and write** and nothing else;
   - expiry: 90 days.

   That token can start, cancel and re-run this repo's workflows, and delete their logs
   and artifacts. It can't read secrets or push code. The kill switch `LOOP_ENABLED`
   still applies.
2. On cron-job.org, create a job with these settings:

   | Setting | Value |
   |---|---|
   | URL | `https://api.github.com/repos/Felix-sof/parser-fix-loop/actions/workflows/canary.yml/dispatches` |
   | Schedule | every 6 hours, at minute 37 |
   | Method | `POST` |
   | Body | `{"ref":"main","inputs":{"scheduled":"true"}}` |
   | Header | `Authorization: Bearer <token>` |
   | Header | `Accept: application/vnd.github+json` |
   | Header | `X-GitHub-Api-Version: 2022-11-28` |
   | Header | `Content-Type: application/json` |

   A working call returns `204`.

## Security model

| Risk | Control |
|---|---|
| Prompt injection in scraped HTML | HTML is declared untrusted data in the prompt; 3 eval cases carry real injection payloads |
| Agent pushes, merges or edits CI | Agent job token is read-only, never persisted, filtered out of the agent's env; PRs are opened by a separate job; `main` requires review |
| A bot approves its own PR | Actions can open PRs, but only a code owner review satisfies branch protection, so a bot approval cannot merge |
| Agent edits tests or the harness | Diff guard (only `parsers/*.py`); everything else is discarded before the re-test |
| Agent fakes success | Workspace reset, pristine tests, result read from JUnit XML |
| Hardcoded output | Guard rejects page text inside added lines; hidden oracle |
| Runaway spend | Budgets are $0: paid variants can't start. Free tier: throttle, 429 backoff, 30 calls per run, clean stop on daily quota. `LOOP_ENABLED` kill switch |
| Data sent to a free model | Only public pages, public code and test output; keys are kept out of the tools' environment |
| Being a bad citizen | robots.txt checked, honest User-Agent, 15 s timeout, 1 page request per target per run |

Known limit: parser code the agent writes runs during tests, so network egress isn't
sandboxed. Those tests run without any API key in their environment, and the agent has
no GitHub write access.

## Run it locally (Windows / PowerShell)

```powershell
uv sync
uv run pytest tests/offline          # offline tests, no network
uv run pytest -m live                # live canaries (1 request per site)
uv run python -m loop.detect --out-dir out --force-break hn   # demo breakage
uv run python -m evals.build_cases   # regenerate eval cases

# Free: the no-model baseline on every case
uv run python -m evals.run_evals --variants no-model-baseline --csv evals/results/local-baseline.csv

# Gemini free tier (key from https://aistudio.google.com/apikey)
$env:GEMINI_API_KEY = "..."
uv run python -m evals.run_evals --variants raw-api-gemini --cases hn-rename-titleline --csv evals/results/local-gemini.csv --resume
```

Local model on an 8 GB GPU (never runs in CI):

```powershell
ollama pull qwen2.5-coder:7b
$env:OLLAMA_CONTEXT_LENGTH = "32768"; ollama serve     # separate window; default context is too small
uv run python -m evals.run_evals --variants raw-ollama --csv evals/results/local-ollama.csv --resume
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
(detect, prepare_case, run_agent, raw_agent, baseline_agent, guard, selfcheck, handoff,
ledger, report; `models.toml` holds every model ID and price) ·
`evals/` cases, mutations, runner · `support/` the support-ticket loop (docs, searchapi,
check, run, report) · `tests/` offline + live.

MIT licensed.
