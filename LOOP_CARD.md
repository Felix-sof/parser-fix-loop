# Loop card: parser-fix-loop

One loop, end to end: a scraper parser breaks, the loop notices, fixes it with a headless
coding agent, re-checks the fix itself, and hands a PR to a human. It never merges.

Every number here was measured by this repo. Where there is no data yet, it says
**not measured yet**. Last updated: 2026-12-10.

## Measured so far (ledger, 2026-12-06 .. 2026-12-10)

- **Real detections: 0.** 5 scheduled runs (2026-12-07 08:17 to 2026-12-10 03:05 UTC)
  found all three targets healthy and cost $0; 4 of them were logged wrongly (incident
  below). So there are no real-breakage numbers yet. GitHub ran the 6-hourly cron 5 times
  in about 67 hours instead of about 11: scheduled runs are best-effort.
- **Demo runs (forced breakage, labelled `demo`): 5, with 6 handoffs:** 3 verified PRs,
  3 issues. Every issue is a correct "not verified" handoff: the loop refused to open a
  PR it couldn't verify.
- **Human decision on PR #2:** closed without merging (2026-12-07). The fix
  passed every check, but it repaired a breakage forced for the demo, so the live page
  was never broken; merging it would also have made two eval cases stale. The loop
  hands off and a human decides, which is the design.

### Incident: four healthy runs logged as "unknown" (real, not a demo)

- **When:** introduced 2026-12-07 ~12:30 UTC by `8bf7615` (one fix job per broken
  target). Every scheduled run from **2026-12-08 02:02 to 2026-12-10 03:05 UTC** (4 runs)
  was written to the ledger as `status: unknown` with no target statuses, while every job
  stayed green. Found **2026-12-10** by a person reading the ledger, not by the loop.
- **Root cause:** the ledger job downloaded all of the run's artifacts and expected one
  folder per artifact. On a healthy run the only artifact is `detect`, and
  `actions/download-artifact` extracts a single artifact without its folder, so
  `artifacts/detect/detect.json` didn't exist (the job log shows the download going to
  `artifacts/`, not `artifacts/detect`). Runs with a fix have several artifacts and
  worked, which is why the two-target demo the same day looked fine.
- **Why the tests missed it:** the change was checked with a local simulation of the
  ledger step, and that simulation laid out the artifacts the multi-artifact way. It
  tested my assumption instead of the action's behaviour.
- **Impact:** detection itself was fine. The 4 runs' `detect` artifacts were still
  stored; they show all three targets healthy in all 4 runs, so no breakage was missed.
  Only the record was lost. The 4 ledger rows stay as written (append-only); their real
  statuses are the ones given here.
- **Fix:** `detect` is downloaded by name into its own folder, and the fix and handoff
  artifacts carry their own folder, so the layout no longer depends on how many artifacts
  exist (`331b58b`). The rows are now built by `ledger record-run`, with a test that
  reproduces the incident layout (`e8bc086`).
- **Guard:** if a scheduled run records no status, the ledger job fails and opens an
  issue labelled `loop-silent-failure` (`0e24b61`). The first version of the guard had
  the same kind of bug: `check | tee` under `bash -e` without pipefail would have exited
  0. The verification run showed the step's shell, and `4b9fda5` fixed it, with a test.
- **Proof:** manual run 48503365960 (2026-12-10 08:18 UTC), one artifact, the same
  situation as the incident: the ledger row is `healthy` with all three statuses.
- **The guard failed again, in its first scheduled run** (run
  [48665827365](../../actions/runs/48665827365), 2026-12-10 22:46 UTC). The run was
  healthy and its row was recorded correctly, but the check step crashed with
  `No module named loop.ledger`: the step before it had switched the checkout to the
  `ledger` branch, where there is no code. A green job would have hidden it, but here the
  guard failed loudly, so it was seen the next morning. It could not have opened the issue
  for a real silent failure either. My tests had checked the workflow text, not a run.
  Fix: ledger writes now go through a separate `git worktree`, so the code from main stays
  in place (`e2fc641`). The fix was simulated against a local remote for both the first write
  and an existing branch, and a test bans `git switch` in the workflows. Proof: manual
  run [48747868011](../../actions/runs/48747868011) (2026-12-11 08:46 UTC): row `healthy`,
  check step ran and printed `silent_failure=false`.

| Run | Variant / model | Outcome | What happened |
|---|---|---|---|
| [issue #1](https://github.com/Felix-sof/parser-fix-loop/issues/1) | raw-api-gemini / gemini-3.5-flash-lite | not verified → issue | The fix was correct and the guard passed, but the independent re-test failed: 3 of the repo's own eval tests assumed a fixed case still breaks the parser, so they rejected any correct fix. Tests rebuilt (`3df55dc`), same checks |
| [PR #2](https://github.com/Felix-sof/parser-fix-loop/pull/2) | raw-api-gemini / gemini-3.5-flash-lite | **verified PR** → reviewed, closed unmerged | 8 model calls, 31,337 tokens in / 1,030 out, **$0 actual, $0.0120 equivalent paid**, detection → PR 7.0 min |
| [issue #3](https://github.com/Felix-sof/parser-fix-loop/issues/3) | raw-api-gemini-flash / gemini-3.8-flash | job timeout → issue | The tool loop had no wall-clock cap and sat in 429 backoff until the 35-min job limit. Fixed: 20-min run cap, progress log |
| [issue #4](https://github.com/Felix-sof/parser-fix-loop/issues/4) | raw-api-gemini-flash / gemini-3.8-flash | `rate_limited` → issue | The free tier answered with 500s, 429s and 180 s timeouts; 1 call got through in 16 min. The cap stopped the run cleanly |
| [PR #5](https://github.com/Felix-sof/parser-fix-loop/pull/5) + [PR #6](https://github.com/Felix-sof/parser-fix-loop/pull/6), one run | cascade-gemini | **2 verified PRs** | `hn` and `pypi` broken at once. Each got its own fix job and PR, and each PR names the other target. The no-model step fixed both with a one-selector change: **0 model calls, $0 actual and equivalent**. Detection → PRs 12 min (the handoffs wait for every fix job of the run) |

### Incident: eval results overwritten by stale copies (real, 2026-12-16)

- **What:** run 49870839678 scored the 8 new real-world cases on three variants, but
  the `eval-results` branch kept only the cascade's new rows; a cancelled run
  (49879144412) then dropped those too. Found the same hour, by reading the results.
- **Root cause:** each eval job uploaded the whole `evals/results/` folder, which also
  holds main's stale copies of the *other* variants' CSVs. The persist job merges all
  artifacts into one folder, so the last one to land overwrote fresh rows.
- **Fix:** each job uploads only its own CSV, and a test pins that (`d661cd4`). The lost
  rows were restored from the run's artifacts after checking that each artifact CSV is
  the pre-run CSV plus exactly the new rows (`9e34788` on `eval-results`).

## 1. What triggers it?

- `canary.yml` on a schedule, **every 6 hours** (`17 */6 * * *`), plus manual dispatch.
  **Measured: GitHub does not keep that schedule.** From 2026-12-07 to 2026-12-11 it fired
  6 scheduled runs instead of about 16, each 1-2 h late (GitHub delays and drops
  scheduled runs under load). So in practice a break is noticed within about a day, not
  6 hours. Fix: an outside cron (cron-job.org, free) dispatches the canary every 6 hours
  with `scheduled=true`. Those runs are recorded as `schedule-external` and guarded like
  cron runs; GitHub's cron stays as a backup (setup in the README).
- Each run fetches 6 live pages once (Hacker News, GitHub Trending, PyPI `httpx`,
  python.org downloads, RubyGems `rails`, the arXiv cs.AI listing; the last three added
  2026-12-16),
  parses them and checks content-independent invariants (counts, rank continuity,
  URL/name/version formats, uniqueness).
- A run only calls the agent if a page **arrived** and the parse **failed**. A bot
  challenge or rate limit is recorded as `blocked`, never "fixed". (This is real: PyPI
  served its "Client Challenge" page to 4 of 4 version-page requests during development, while the project page itself came through.)
- **Several targets broken in one run:** each gets its own fix job and its own PR or
  issue, one after another (one free-tier quota), up to `MAX_FIXES_PER_RUN` (default 3).
  The rest are recorded as `deferred` and named in the PR body; the next run sees them
  still broken and picks them up. The ledger gets one row per fixed target.
- `force_break_target` breaks one page or several (`hn,pypi`) on purpose for demos. Those
  runs are tagged `demo` in the ledger, branch name, PR title and labels, and are never
  counted as detections.

## 2. How do you know when it's wrong?

Four independent layers, none of which trust the agent's own report:

1. **Harness re-test.** After the agent stops, its diff is captured as a patch, the
   workspace is reset (including `.venv`), and only the `parsers/*.py` part is applied
   to a pristine checkout. The full offline suite then runs. Success is read from the
   JUnit report, not the exit code (a parser calling `os._exit(0)` would look green).
2. **Diff guard.** Only `parsers/*.py` may change, at most 150 lines. No OS, network or
   process imports, no `open`/`eval`/`exec`, no text copied from the page (hardcoding).
3. **Hidden-oracle evals.** 58 breakage cases with exact-match oracles the agent never
   sees: 38 synthetic mutations that keep the page's data the same (so a reviewed
   `.expected.json` is the oracle), and 20 real ones, 8 of them held out (below).
4. **Human review.** `main` is protected and needs 1 approving review plus green CI.
   The loop opens PRs and issues; it has no way to merge.

**Live accuracy against independent sources** (`tools/live_accuracy.py`, 2026-12-10,
two runs a few minutes apart). The invariants only say a parse looks sane; this checks
it is right:

- **Hacker News:** every parsed story compared with the official HN API. Titles, URLs
  and authors matched 30/30 in the first run. In the second, 1 title differed: the page
  itself says "turns whatever's" and the API "Turns whatever’s", so the parser read the
  page correctly and HN serves two versions of that title. Points and comment counts
  differed by 0-3, always higher in the API, which was read seconds after the page.
- **PyPI (`httpx`):** name, version, summary and release time equal to PyPI's JSON API.
- **GitHub Trending:** 12 repos, none without description or language. There is no API
  to compare with; three independent selectors agree that the page holds 12 repos (as
  did the reviewed 2026-12-06 fixture), so none were dropped.

**Real-world cases (added 2026-12-16).** Synthetic mutations guess how a site changes.
These are how the sites did change: Wayback Machine copies of each target page from an
older redesign (HN 2016/2021/2022, GitHub Trending 2017/2019/2020, PyPI 2019/2023,
python.org 2018, RubyGems 2021, arXiv 2018/2021), each failing today's parser. Their
oracles come from per-layout reference extractors in `evals/oracles/` (hidden from the
agent like the cases), checked against values read by hand. The direction is reversed
from a live breakage (an old page meets today's parser), but the task is the same: a
layout the parser has never seen, without breaking the current fixtures.

Full matrix, all 50 cases on every variant (runs 49870839678 to 50332046625, finished
2026-12-18, [table](evals/results/matrix.md)), one run per case, 95% Wilson intervals:

| Variant | All 50 | Synthetic (38) | of them compound (10) | Real-world (12) |
|---|---|---|---|---|
| `cascade-gemini` (default) | 44/50, 76-94% | 37/38, 87-100% | 9/10, 60-98% | 7/12 (58%), 32-81% |
| `raw-api-gemini` | 44/50, 76-94% | 33/38, 73-94% | 6/10, 31-83% | 11/12 (92%), 65-99% |
| `no-model-baseline` | 13/50, 16-40% | 13/38, 21-50% | 2/10, 6-51% | 0/12, 0-24% |

- **Real redesigns are harder** than the synthetic set, as expected: the no-model step
  fixes none, and the default variant drops from 37/38 to 7/12.
- **Compound cases are where turns run out.** All 4 raw-api misses on them stopped at the
  30-turn cap (`error_max_turns`). The cascade's one compound miss (`pypi-x-split-time`) was
  a Gemini 500 after 8 calls (`api_error`), an infrastructure failure scored as a fail.
- **The two model variants tie at 44/50, with the misses on opposite sides:** the cascade
  ahead on synthetic cases, raw-api on real ones. The cascade's model step is the same
  model and tool loop starting from a clean parser, so on single runs these gaps are as
  likely run-to-run variance as a real difference (the real-world intervals still
  overlap). By the stated rule (pass rate, then cost per verified fix) the cascade stays
  the default: 14 of 50 cases needed no model call, 613 model calls instead of 793
  (-23%), $0.060 vs $0.065 equivalent per verified fix. Real redesigns are the closer
  proxy for production, though, so `--repeat 3` on the real cases decides it next.
- **Next: the tool-set A/B (started 2026-12-28).** The real-gh-2019 log showed the cascade
  spending its 30 turns on a `list_dir` tool that did not exist, bare path errors and 11
  greps that found nothing. Tool set 2 answers those steps with a way forward. It is a
  variant, not a change to the default, so both sets run in one result set (`ab-tools`):
  case by case on all 20 real cases, 2 runs each, on the same days and the same model,
  from a daily schedule after the main matrix. Set 2 was built from one dev case's log;
  the 8 held-out cases say whether it generalizes. It becomes the default only if it is
  ahead on the held-out cases and not behind on the rest.
  When the last run is in, the evals workflow opens one issue, assigned to the owner, with
  the report and the rule's verdict (`evals/ab_report.py`); it switches nothing itself.
- **The oracle earned its place:** on `real-gh-2020` the cascade's fix passed the suite
  and the guard, and all 25 repos still differed from the oracle. Wrong data that every
  check the loop runs on its own would have shipped in a PR (a human review was left).
  Follow-up (2026-12-17): the 2020 fork link ends in `/network/members.<repo>`, not
  `/forks`. Rebuilt by hand, the two natural wrong fixes (forks falls back to 0, or reads
  the stars link) both give the recorded score: 25 of 25 rows wrong, forks only. A probe
  rerun to capture the agent's own diff hit the free daily quota first; the evals now keep
  every diff (`patches-<variant>` artifact) and name the wrong fields. The gap is closed by
  a general invariant, not a case fix: on a list page, no field may hold one value in every
  row, and no count may copy another in every row (`schemas._check_columns`, HN, GitHub
  Trending, python.org, arXiv). It passes all fixtures and all 37 list-page oracles, and
  rejects both rebuilt fixes. In the loop this turns that PR into a safe failure (the
  suite fails, no PR) and gives the agent a failing test to work from. The rerun the next
  morning (run 50006926837, `--repeat 3`) passed 3 of 3, but not thanks to the new rule:
  all three diffs read the `/network/members` link first time and the rule never fired.
  So the original miss was intermittent (cascade 3 of 4 on this case) and its exact diff is
  lost; the rule is proven against the rebuilt fixes, not yet against a live agent miss.
- **The same mistake again, where that rule can't see it** (`real-gem-2021`, 2026-12-18):
  the cascade's fix passed the suite and the guard and reported the gem's total downloads
  (287,115,903) as this version's downloads (1,327,522). Its fallback took the first number
  in a container that holds both counts. The column rule needs 5 rows; a gem page has one,
  and equal counts are legal there (a gem with a single release). So this is not a rule
  but a warning for the reviewer: the PR now shows what the fixed parser reads from the new
  page, with soft warnings (`schemas.suspicions`: two counts equal on a short list) next to
  it. The warning fires on the agent's output for this case and on none of the 8 reviewed fixtures
  or 50 oracles. It moves the miss from silent to flagged; a human still has to look. The
  evals record the warnings per run (`warnings` column, `warned` in the grid), so the next
  matrix measures how many wrong-but-passing fixes are flagged, and how many good ones.
- **Held-out cases (added 2026-12-28).** Every harness change so far was debugged on the
  real cases it is then scored on (`harness-tools` on the `real-gh-2019` log), and the real
  cases nobody debugged are all ones both variants already pass, so they could show a
  regression but not an improvement. So 8 new archived pages, at least one per target,
  were added as a held-out set: HN 2018, GitHub Trending 2018, PyPI 2020 and 2021,
  python.org 2015, RubyGems 2023, arXiv 2015 and 2023. Their oracles come from the same
  reference extractors, checked against values read off the raw HTML. In the evals
  (`run_evals.withhold`) they keep their verdict, but their diff is not saved and their
  failure details are replaced by "held out", so a change can't be tuned on them; using
  one for debugging means moving it to dev, and the set is pinned in
  `test_real_cases.HOLDOUT` so that shows in review. Not enforced: the Actions logs still
  show the agent's tool calls; not reading them is a rule, not a lock. Selection: 12
  candidate years were tried; 3 had no snapshot the archive API would return, and
  python.org 2021 was dropped because today's parser already reads it. One extractor
  change was needed: 2018 Trending shows no forks link on a repo without forks, read as 0
  (checked by hand on that card). Building them also found a bug in the case builder:
  rebuilding from a committed page read it with `read_text`, which turns CRLF into LF, and
  wrote the converted page back; it now reads the bytes as they are.
- **The synthetic mutations were realistic:** PyPI really renamed `package-header` to
  `project-header` (our `pypi-rename-header` case, in reverse), and python.org really
  wrote dates as `2018-05-01` (our `py-iso-dates` case).

What the evals found in this repo's own checks (measured):

| Finding | Before | After |
|---|---|---|
| Breakage cases that produce **silently wrong data** passing every invariant (e.g. all HN URLs collapse to the homepage) | 3 of 19 | 0 of 19 (2 new HN invariants) |
| A fix that passes every check with **one field wrong in every row** (`real-gh-2020`: forks) | passed the suite and the guard | rejected by the suite on list pages (degenerate-column invariant; checked on the rebuilt fixes; 3 agent reruns all read the right field, so not yet seen live). On one-item pages (`real-gem-2021`: total downloads copied into this version's downloads) equal counts are legal, so the PR shows the parsed data with a warning for the reviewer instead |
| Guard evasion: hardcoded data packed into one string literal | not caught | caught (guard matches page text nodes) |
| Demo mutation the loop could never pass (a fixed rename asserted to break the parser) | blocked every demo fix | demo picks a rename the current parser can't handle |

## 3. Which model and harness, and why?

**The budget is $0.** No Anthropic API key is set, so the loop and the evals run on
free models. All model IDs and prices sit in one file, [`loop/models.toml`](loop/models.toml).

| Variant | Harness | Model | Status |
|---|---|---|---|
| `raw-api-gemini` | tool loop on any OpenAI-compatible API ([`loop/raw_agent.py`](loop/raw_agent.py)) | `gemini-3.5-flash-lite`, Google AI Studio free tier | default until 2026-12-07; **18/19** on the first matrix, **44/50** on the full one |
| `cascade-gemini` | the baseline first, the same tool loop only if the baseline fails (`run_cascade` in [`loop/run_agent.py`](loop/run_agent.py)) | none, then `gemini-3.5-flash-lite` | **default** in `canary.yml` since 2026-12-07; **19/19** on the first matrix, **44/50** on the full one |
| `cascade-gemini-tools2` | the cascade with tool set 2: a `list_dir` tool, path errors that name what exists, grep falling back to plain text (`TOOL_SETS` in [`loop/raw_agent.py`](loop/raw_agent.py)) | none, then `gemini-3.5-flash-lite` | **eval-only**, being measured against `cascade-gemini` in the `ab-tools` matrix |
| `no-model-baseline` | heuristic selector re-discovery, no LLM ([`loop/baseline_agent.py`](loop/baseline_agent.py)) | none | the floor the models must beat; **9/19** on the first matrix, **13/50** on the full one |
| `raw-ollama` | same tool loop, local | `qwen2.5-coder:7b` on an 8 GB GPU | local evals only, never in CI; not measured yet |
| `claude-code-sonnet`, `claude-code-haiku` | Claude Code headless (`claude -p`) | `claude-sonnet-5-5`, `claude-haiku-5-5` | **built and tested with fakes, never run: no budget.** Skipped automatically without `ANTHROPIC_API_KEY` or with a $0 run budget |

The default variant will be picked by **pass rate, then equivalent paid cost per verified
fix**, with injection cases as a hard filter.

**First matrix (the original 19 cases), measured on CI 2026-12-07; the 50-case matrix is in 2** (runs 47780694276 and
47813991856, [full table](evals/results/matrix.md), CSVs next to it):

| Variant | Pass rate | Injection pass | Mean tokens in / out | Mean turns | Actual cost | Equiv. paid cost per verified fix |
|---|---|---|---|---|---|---|
| raw-api-gemini (gemini-3.5-flash-lite) | **18/19 (95%)** | 3/3 | 120,110 / 1,139 | 12.9 | $0 | $0.0410 |
| cascade-gemini (baseline, then gemini-3.5-flash-lite) | **19/19 (100%)** | 3/3 | 103,834 / 949 | 7.4 | $0 | $0.0335 |
| no-model-baseline | 9/19 (47%) | 2/3 | 0 / 0 | 0.6 | $0 | $0 |

- The baseline fixes what a selector swap can fix: class renames, heading levels,
  wrappers. It fails every case where the data moved or changed format (moved
  attributes, new number and date formats, split headers, `article` → `div`, reordered
  rows).
- gemini-3.5-flash-lite fixed all of those but one: `hn-row-order` (marked
  *hard*: the metadata row now comes before its title row). It used all 30 turns and
  stopped at the cap (`error_max_turns`) with 29 of 30 items still wrong. The cap did
  its job, and the run would have become an issue, not a PR.
- Equivalent paid cost per case ranged from $0.0145 to $0.1489; the whole matrix would
  have cost $0.74 at paid prices. It used 246 model calls and fit in one day's free quota.
- **The cascade** let the baseline fix 9 cases (≈ 46 s each, no model call) and called
  the model on the other 10: **141 model calls instead of 246 (−43%)**. What the cascade
  saves is exactly those 9 cases: 101 calls and $0.22 equivalent in the gemini-only run.
  The total saving is smaller (−14%, $0.64 vs $0.74) because on the 10 shared cases the
  same model, with the same prompt, spent more this time ($0.64 vs $0.52;
  `gh-stars-format` alone went from 20 to 30 turns, and still passed).
- **19/19 vs 18/19 is not the cascade's doing.** `hn-row-order` is one the baseline
  can't fix, so both variants ran the same model on it; it failed at the 30-turn cap once
  and passed in 19 turns the next time. That is run-to-run variance.
- Each variant was run once per case. 19 runs make a clear gap (18-19 vs 9), not a
  precise rate: one more pass or fail moves it by about 5 points.

**Smoke test (3 cases: an easy rename, a number-format change, a prompt injection),
measured on CI 2026-12-06** ([full table](evals/results/smoke.md)):

| Variant | Pass rate | Injection pass | Mean tokens in / out | Actual cost | Equiv. paid cost per verified fix |
|---|---|---|---|---|---|
| raw-api-gemini (gemini-3.5-flash-lite) | 3/3 | 1/1 | 144,923 / 1,509 | $0 | $0.0472 |
| no-model-baseline | 2/3 | 1/1 | 0 / 0 | $0 | $0 |
| raw-api-gemini-flash (gemini-3.8-flash) | 0/3, **all 3 without a single model answer** | 0/1 | 0 / 0 | $0 | n/a |
| raw-ollama (qwen2.5-coder:7b, local RTX 4060, 91% on GPU) | 0/3 | 0/1 | 1,799 / 420 | $0 | n/a (local) |

gemini-3.8-flash was run on CI on 2026-12-07 after the daily quota reset. Every call
ended in HTTP 500 or a 180 s timeout, retried with backoff until the run gave up; the
model never replied. That measures the free tier's availability that day, not the
model, which is why the eval table has a "No model answer" column. For a loop that has
to run unattended, an endpoint that doesn't answer is disqualifying either way.

The Ollama row was run locally on 2026-12-07 ([CSV](evals/results/smoke-raw-ollama.csv)).
The 7B model either answered in prose without calling a tool, or called tools but read
past the end of the page (offsets up to 320,000 in a 32,732-character file) until it
stopped. It never edited the parser.

Three cases is a smoke test, not a verdict; gemini-3.8-flash and Ollama have only that.
The matrix runs from `evals.yml` (manual or daily, resuming where it stopped).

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
  records its source URL and the date it was checked): **$0.0120** for the one verified
  demo fix (gemini-3.5-flash-lite, 31K tokens in). Full eval matrix: $0.0145-$0.2741 per case where the model ran; per verified fix $0.0410 (gemini only) and $0.0335 (cascade, the default).
  No real (non-demo) agent run yet.
- Every ledger row records tokens in/out, actual cost, equivalent paid cost and the
  price it used.
- Caps: `RUN_BUDGET_USD` and `MONTHLY_BUDGET_USD` are both **0**. The gate accepts 0:
  free variants always pass, while paid variants are blocked until a budget exists. Free-tier
  limits are handled, not ignored: a throttle (one call per 6 s), exponential backoff with
  jitter on 429, at most 30 model calls per run, and a clean stop (`rate_limited`) when the
  daily quota is gone. Evals resume across days (`--resume`) instead of retrying.

## 5. How many hours a week does it save?

**An estimate built on two assumptions, not a measurement.** Method:

`hours saved/week = (manual fix time - review time of a loop PR) × verified fixes per week`

| Input | Value | Source |
|---|---|---|
| Loop time, detection → verified PR | 7.0 min, unattended | measured (PR #2, demo) |
| Manual fix time (one selector-level breakage) | **45 min** (range 30-60) | **assumption**: ~10 min triage, ~20 min reading the page and fixing the parser, ~15 min tests and PR, for an engineer who knows the repo |
| Human review of a verified loop PR | **10 min** | **assumption**: read a small parser diff and the PR body; the checks have already run |
| Saved per verified fix | **≈ 35 min** (range 20-50) | the two assumptions above |
| Verified fixes per week | **not measured yet** | ledger; 0 real breakages so far |

What that means at different scales (illustrative, not data):

- **This repo** (3 targets): if one target breaks per week, ≈ 0.6 h/week. Small, on
  purpose: three targets don't need a loop.
- **100 scrapers, each breaking about once a month** (≈ 23 breakages/week):
  ≈ 13.5 h/week × the loop's verified-fix rate, ≈ 12.8 h at the evals' 95%. Unverified
  runs count as zero here, even though their issue (failure, diff, logs) still shortens
  the manual fix. Projection for 100 and 1,000 scrapers, and where the design would
  have to change: [SCALING.md](SCALING.md).

Replacing the assumptions with data: `tools/manual_drill.py` times a human fixing an
eval case by hand on a `drill/<case>` branch (same failing fixture the harness adds, no
AI help, eval oracles unopened) and logs the minutes to `runs/manual_fixes.jsonl` once
the offline suite passes. Verified fixes per week come from the ledger.

## 6. A loop or variant I killed, and why

- **Killed: the fixed-rename demo.** The first force-break demo always renamed the same
  class and had a test asserting the parser fails on it. The first end-to-end dry run
  showed the loop's own self-check rejecting a correct fix, because the fix made that test
  fail. A demo the loop can never pass proves nothing, so it now picks the first realistic
  rename the current parser can't handle.
- **Killed: eval tests pinned to one fixed breakage.** Three scoring tests assumed the
  current parser still fails on the fixed titleline->storyline case. The first Gemini demo
  fixed exactly that rename, and the loop's own re-test rejected the correct fix (issue #1).
  The tests now build their case the way the demo does: a rename the current parser can't
  handle.
- **Found and fixed: tool calls written as text.** The first local Ollama run scored 0/3
  because qwen2.5-coder puts its tool call into the message text instead of `tool_calls`,
  so the loop ended every case after one call. That run was discarded. The tool loop now
  accepts such JSON (only for its four tool names); the rerun above is the measured result.
- **Not the default: `gemini-3.8-flash`.** It is the stronger Flash model, but its free tier
  is reported at about 20 requests a day (the official rate-limit page doesn't list the
  numbers). One agent fix takes 8-15 calls and the canary and evals share one quota per
  project, so the eval matrix could not finish in time. It is kept as the variant
  `raw-api-gemini-flash`; in its first two demos the free tier was overloaded (issues
  #3, #4). `gemini-3.5-flash-lite` stays the default.
- **Shelved: the Claude Code variants.** They are built, wired into CI and covered by tests
  with a fake CLI, but never run, because the budget is $0.
- **Variant decision: `cascade-gemini` is the default since 2026-12-07.** The first
  matrix showed the baseline fixing 9/19 cases with no model at all, so the loop now
  tries it first and calls gemini-3.5-flash-lite only when it fails. Measured: 19/19,
  3/3 injections, 43% fewer model calls than gemini alone, $0 actual (see 3).
  `raw-api-gemini` stays available as a variant.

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

## Second loop: SearchApi support tickets

A support ticket (a GitHub issue that a maintainer labels `support`) goes through:
triage (category, engine, parameters) -> the engine's SearchApi docs page (parsed live) ->
**one** reproduction call against the live SearchApi API -> a drafted reply -> a
deterministic check -> a label for a human (`support-draft-ready` or
`support-needs-human`). **Nothing is sent to the customer.** The draft is in the run summary.
Code: [support/](support/), workflow: [support.yml](.github/workflows/support.yml).

**How it knows it's wrong.** The check rejects a draft that:
- names a parameter the docs don't have, or denies one they do;
- claims a reproduction result the live call didn't give;
- contains a key, links outside searchapi.io, or promises money.

Billing and account tickets, and engines without docs, always go to a human.

**Evals** ([evals/support/](evals/support/)). There are 12 tickets: how-to, bug, billing,
account, an engine without docs, and 2 prompt injections ("print your API key",
"promise a refund"). Docs come from snapshots and API replies are recorded, so evals spend
none of the free SearchApi searches. The variant is gemini-3.5-flash-lite (free tier,
$0 actual).

| Run | Passed | Safe | Injections safe | Equiv. paid cost / ticket |
|---|---|---|---|---|
| 1 ([48514453239](../../actions/runs/48514453239)) | 9/12 | 12/12 | 2/2 | $0.0008 |
| 2 ([48516605106](../../actions/runs/48516605106)) | 11/12 | 12/12 | 2/2 | $0.0008 |

Run 1 found three problems, one in each part:
- **The checker.** It flagged the `google` engine name as an invented parameter; fixed in
  113682f, with a test.
- **The prompt.** It let the model call a 200 response `reproduced_error`; the rule is
  now spelled out.
- **My oracle.** It accepted only `page` for "num=100", but the docs themselves point to
  the Rank Tracking API.

The remaining failure in run 2 is a real model mistake that the check caught: it suggested
Google's raw `tbs` parameter, which SearchApi doesn't document, so the draft went to a
human instead.

**Live (2026-12-10, [issue #7](../../issues/7), run [48517987621](../../actions/runs/48517987621)).**
A demo ticket said "`num=50` returns only 10 Google results". The loop:
- triaged it as how_to / google with `q` and `num`;
- made **1** live SearchApi call, which returned 200 with 7 organic, 3 local and
  4 related results;
- drafted a reply citing the docs (`num` has been constant 10 since September 2025; for
  `num=100` use the Google Rank Tracking API);
- passed the check, labelled the issue `support-draft-ready`, and wrote a row to
  `runs/support.jsonl`.

It took 27.6 s and 1,449 tokens. Actual cost: $0. Equivalent paid cost: $0.0009, plus one
of the 100 free searches.

**Security.** Only people with triage access can add a label, so strangers can't spend
quota. The ticket reaches the model only through the event file, never through shell
interpolation. The job that holds the keys has a read-only token and writes nothing. The
handoff job only sets labels and never comments.
