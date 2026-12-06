# Loop card: parser-fix-loop

One loop, end to end: a scraper parser breaks, the loop notices, fixes it with a headless
coding agent, re-checks the fix itself, and hands a PR to a human. It never merges.

Every number here was measured by this repo. Where there is no data yet, it says
**not measured yet**. Last updated: 2026-12-06.

## 1. What triggers it?

- `canary.yml` on a schedule, **every 6 hours** (`17 */6 * * *`), plus manual dispatch.
- Each run fetches 3 live pages once (Hacker News, GitHub Trending, PyPI `httpx`),
  parses them and checks content-independent invariants (counts, rank continuity,
  URL/name/version formats, uniqueness).
- A run only calls the agent if a page **arrived** and the parse **failed**. A bot
  challenge or rate limit is recorded as `blocked`, never "fixed". (This is real: PyPI
  served its "Client Challenge" page to 4 of 4 version-page requests during development, while the project page itself came through.)
- `force_break_target` breaks a page on purpose for demos. Those runs are tagged `demo`
  in the ledger, branch name, PR title and labels, and are never counted as detections.

## 2. How do you know when it's wrong?

Four independent layers, none of which trust the agent's own report:

1. **Harness re-test.** After the agent stops, its diff is captured as a patch, the
   workspace is reset (including `.venv`), and only the `parsers/*.py` part is applied
   to a pristine checkout. The full offline suite then runs. Success is read from the
   JUnit report, not the exit code (a parser calling `os._exit(0)` would look green).
2. **Diff guard.** Only `parsers/*.py` may change, at most 150 lines. No OS, network or
   process imports, no `open`/`eval`/`exec`, no text copied from the page (hardcoding).
3. **Hidden-oracle evals.** 19 breakage cases in which the page's data stays the same,
   so a reviewed `.expected.json` is an exact-match oracle the agent never sees.
4. **Human review.** `main` is protected and needs 1 approving review plus green CI.
   The loop opens PRs and issues; it has no way to merge.

What the evals found in this repo's own checks (measured):

| Finding | Before | After |
|---|---|---|
| Breakage cases that produce **silently wrong data** passing every invariant (e.g. all HN URLs collapse to the homepage) | 3 of 19 | 0 of 19 (2 new HN invariants) |
| Guard evasion: hardcoded data packed into one string literal | not caught | caught (guard matches page text nodes) |
| Demo mutation the loop could never pass (a fixed rename asserted to break the parser) | blocked every demo fix | demo picks a rename the current parser can't handle |

## 3. Which model and harness, and why?

**The budget is $0.** No Anthropic API key is set, so the loop and the evals run on
free models. All model IDs and prices sit in one file, [`loop/models.toml`](loop/models.toml).

| Variant | Harness | Model | Status |
|---|---|---|---|
| `raw-api-gemini` | tool loop on any OpenAI-compatible API ([`loop/raw_agent.py`](loop/raw_agent.py)) | `gemini-3.5-flash-lite`, Google AI Studio free tier | **default** in `canary.yml`; eval not measured yet |
| `no-model-baseline` | heuristic selector re-discovery, no LLM ([`loop/baseline_agent.py`](loop/baseline_agent.py)) | none | the floor the models must beat; eval not measured yet |
| `raw-ollama` | same tool loop, local | `qwen2.5-coder:7b` on an 8 GB GPU | local evals only, never in CI; not measured yet |
| `claude-code-sonnet`, `claude-code-haiku` | Claude Code headless (`claude -p`) | `claude-sonnet-5-5`, `claude-haiku-5-5` | **built and tested with fakes, never run: no budget.** Skipped automatically without `ANTHROPIC_API_KEY` or with a $0 run budget |

The default variant will be picked by **pass rate, then equivalent paid cost per verified
fix**, with injection cases as a hard filter.

**Free tier and data.** On Google AI Studio's free tier, Google's pricing page says
content sent may be **used to improve Google's products** (the paid tier says it is not).
The loop accepts that because it only sends public material: public web pages (the HN
front page, GitHub Trending, one PyPI project page), this public repo's code, and test
output. API keys never reach the model's tools: tests run in a child process whose
environment holds no key.

## 4. What does it cost per run?

- Actual cost: **$0** for every variant that can run today (free tier, local model, or
  no model). Healthy runs never call a model.
- Equivalent paid cost (same tokens at the paid price in `loop/models.toml`, which
  records its source URL and the date it was checked): **not measured yet**.
- Every ledger row records tokens in/out, actual cost, equivalent paid cost and the
  price it used.
- Caps: `RUN_BUDGET_USD` and `MONTHLY_BUDGET_USD` are both **0**. The gate accepts 0:
  free variants always pass, while paid variants are blocked until a budget exists. Free-tier
  limits are handled, not ignored: a throttle (one call per 6 s), exponential backoff with
  jitter on 429, at most 30 model calls per run, and a clean stop (`rate_limited`) when the
  daily quota is gone. Evals resume across days (`--resume`) instead of retrying.

## 5. How many hours a week does it save?

**Estimate, not measured yet.** Method:
`hours saved/week = (median manual fix time - median human review time of a loop PR)
× verified fixes per week`. Manual fix time will come from timing 2-3 manual parser fixes;
fixes per week from the ledger. Until both exist this field stays empty on purpose.

## 6. A loop or variant I killed, and why

- **Killed: the fixed-rename demo.** The first force-break demo always renamed the same
  class and had a test asserting the parser fails on it. The first end-to-end dry run
  showed the loop's own self-check rejecting a correct fix, because the fix made that test
  fail. A demo the loop can never pass proves nothing, so it now picks the first realistic
  rename the current parser can't handle.
- **Not the default: `gemini-3.8-flash`.** It is the stronger Flash model, but its free tier
  is reported at about 20 requests a day (the official rate-limit page doesn't list the
  numbers). One agent fix takes 8-15 calls and the canary and evals share one quota per
  project, so the eval matrix could not finish in time. `gemini-3.5-flash-lite` is the
  default; switching back is one line in `loop/models.toml`.
- **Shelved: the Claude Code variants.** They are built, wired into CI and covered by tests
  with a fake CLI, but never run, because the budget is $0.
- **Variant decision:** pending eval data (see 3).

## Security model (short)

- The agent job has a **read-only** token, which is never written to `.git/config` and
  never in the agent's environment (env allowlist). PR and issue creation happen in a
  separate job that never runs agent-written code.
- Scraped HTML is untrusted. The prompt says so, 3 eval cases contain real injection
  attempts, and the guard rejects their typical payloads (editing tests, hardcoding).
- Kill switch: repo variable `LOOP_ENABLED`.
- Known limit: the parser code the agent writes runs during tests, so it could reach the
  network. For the default tool-loop variants that code never sees an API key: tests run
  with an allowlisted environment. (The Claude Code variants would run in an environment
  that holds their own key.) Mitigations: no GitHub write credentials anywhere near the
  agent, the pristine re-check, and human review. Network egress filtering is **not**
  implemented.
