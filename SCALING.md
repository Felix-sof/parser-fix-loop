# Scaling: from 3 scrapers to hundreds

This repo watches 6 pages. This page projects what the same loop would need at 100 and
1,000 scrapers, using the numbers this repo measured. **Nothing here ran at that scale.**
Measured inputs are marked as such; everything else is an assumption, stated.

## Inputs

| Input | Value | Source |
|---|---|---|
| Model calls per breakage | 7.4 (mean) | **measured**: `cascade-gemini`, 19-case eval matrix, 2026-12-07 |
| Equivalent paid cost per breakage | $0.0335 (mean; actual $0 on the free tier) | **measured**: same run |
| Breakages the no-model step fixes alone | 9 of 19 | **measured**: same run |
| Verified-fix rate | 95% | eval matrix: 18/19 (`raw-api-gemini`) and 19/19 (`cascade-gemini`), on synthetic breakages. **Real redesigns are harder: 5/8 and 7/8** on archived real pages (LOOP_CARD.md, section 2); at 70%, hours saved shrink by about a quarter (100 scrapers: 9.4 h a week, not 12.8 h) |
| Wall time, detection to verified PR | 7 min for one target; 12 min for two in one run | **measured** on demos (PR #2; PRs #5 and #6) |
| Breakages per scraper | 1 a month | **assumption** |
| Manual fix | 45 min | **assumption** (LOOP_CARD.md, section 5) |
| Review of a verified loop PR | 10 min | **assumption** (same) |

## Projection

| Scrapers | Breakages / week | Model calls / day | Equiv. paid cost / month | Human review / week | Manual fixing it replaces / week | Hours saved / week |
|---|---|---|---|---|---|---|
| 3 (this repo) | 0.7 | 0.7 | $0.10 | 0.1 h | 0.5 h | 0.4 h |
| 100 | 23 | 25 | $3.35 | 4.6 h | 17.3 h | **12.8 h** |
| 1,000 | 231 | 247 | $33.50 | 45.2 h | 173 h | **128 h** |

Human review = verified PRs × 10 min + unverified issues (5%) × 45 min, since an issue
still needs a manual fix. Hours saved = manual fixing replaced − human review.

## Where the current design stops, and what it would need

What exists today, and the change each limit calls for. "Built" means in this repo and
tested; "not built" means a design, not code.

1. **Fix throughput.** Built: every broken target gets its own fix job, one after
   another, at most `MAX_FIXES_PER_RUN` (3) per run, 4 runs a day: **12 fixes a day**.
   The rest wait as `deferred`. At one breakage per scraper a month, that covers
   about 360 scrapers; 1,000 need about 33 fixes a day.
   Change: raise the cap and `max-parallel` up to the provider's per-minute limit.
2. **Model quota.** Built: throttling, backoff, a clean `rate_limited` stop, and the
   cascade (no model call when a selector swap fixes it). The free tier is one daily quota
   per Google Cloud project, shared by the canary and the evals. Change at ~1,000
   scrapers: the paid tier. The projection above shows that costs dollars a month, small
   next to the review time.
3. **One cause, many broken scrapers.** A site redesign can break dozens of scrapers that
   share a template at once. Today each gets its own fix job and PR. Not built: group
   failures by site and error signature, fix one, re-test the whole group, open one PR.
4. **Flaky pages.** A page that is wrong once (an A/B test, a half-rendered response)
   costs one fix run and one issue. Not built: for low-priority targets, call the model
   only if the target is still broken in the next run (the ledger has the history).
   So far 1 scheduled run, 0 false alarms: far too few runs to know the rate.
5. **Review load.** Verified PRs still need a human. Change: route PRs to the scraper's
   owner (CODEOWNERS per parser file) and group them (point 3), so review is a queue
   with owners, not one inbox.
6. **Polite fetching.** Built: robots.txt, an honest User-Agent, a 15 s timeout, one
   request per target per run. Change when many targets share a domain: space requests
   per domain, not only per target.
7. **Evals that follow reality.** Built: `evals/add_case_from_pr.py` turns a PR that a
   human corrected into a new eval case. At scale, real breakages would replace the
   synthetic ones, and the pass rate above would be re-measured on them.

## Why this order

Cost is not the constraint: even at 1,000 scrapers the paid-tier figure stays in the
tens of dollars a month. The constraints are, in order: fix throughput (a config
change), quota (a billing change), and human review (a process change: grouping and
owners). The loop already records what is needed to see each one coming: model calls,
tokens and equivalent cost per run, deferred targets, and PRs per week in the ledger.
