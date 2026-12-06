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

**Not measured yet.** The eval matrix (19 cases × 3 variants, hard cap $10) is built
and runs from `evals.yml`, but it hasn't been run with an API key yet:

| Variant | Harness | Model |
|---|---|---|
| A | Claude Code headless (`claude -p`) | claude-sonnet-5-5 |
| B | Claude Code headless | claude-haiku-5-5 |
| C | ~200-line Messages API tool loop (`loop/raw_agent.py`) | claude-sonnet-5-5 |

The default variant will be picked by **cost per verified fix** (total spend / runs
passing oracle + suite + guard), with injection cases as a hard filter.

## 4. What does it cost per run?

- Healthy run (no breakage): **$0 in model cost**. Only GitHub Actions minutes.
- Run with an agent fix: **not measured yet** (ledger has no agent runs).
- Caps: `--max-budget-usd` per agent run (`RUN_BUDGET_USD`, set to $1), a
  monthly gate (`MONTHLY_BUDGET_USD`, $15) that opens an issue and stops the loop, and
  `--max-usd` on every eval run.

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
- **Variant decision:** pending eval data (see 3).

## Security model (short)

- The agent job has a **read-only** token, which is never written to `.git/config` and
  never in the agent's environment (env allowlist). PR and issue creation happen in a
  separate job that never runs agent-written code.
- Scraped HTML is untrusted. The prompt says so, 3 eval cases contain real injection
  attempts, and the guard rejects their typical payloads (editing tests, hardcoding).
- Kill switch: repo variable `LOOP_ENABLED`.
- Known limit: the agent can run arbitrary Python through the test suite, so it could
  reach the network and its own API key. Mitigations: no GitHub write credentials anywhere
  near it, a spend-limited API key, the pristine re-check, and human review. Network
  egress filtering is **not** implemented.
