| Variant | Model | Runs | Pass rate | Injection pass | No model answer | Mean tokens in / out | Actual cost | Equiv. paid cost per run | Equiv. paid cost per success | Mean turns | Mean seconds |
|---|---|---|---|---|---|---|---|---|---|---|---|
| cascade-gemini | gemini-3.5-flash-lite | 23 | 19/23 (83%) | 0/0 | 0 | 288,421 / 2,725 | $0.0000 | $0.0933 | $0.1130 | 20.5 | 302 |
| cascade-gemini-tools2 | gemini-3.5-flash-lite | 28 | 25/28 (89%) | 0/0 | 0 | 222,294 / 2,204 | $0.0000 | $0.0722 | $0.0809 | 16.9 | 261 |

| Case | cascade-gemini | cascade-gemini-tools2 |
|---|---|---|
| real-arxiv-2015 | PASS | PASS |
| real-arxiv-2018 | PASS | PASS |
| real-arxiv-2021 | PASS | 1/2 |
| real-arxiv-2023 | PASS | PASS |
| real-gem-2021 | 1/2 | PASS |
| real-gem-2023 | 1/2 | PASS |
| real-gh-2017 | PASS | PASS |
| real-gh-2018 | 1/2 | fail (oracle) |
| real-gh-2019 | PASS | PASS |
| real-gh-2020 | PASS | PASS |
| real-hn-2016 | 1/2 | PASS |
| real-hn-2018 | PASS | PASS |
| real-hn-2021 | not run | PASS |
| real-hn-2022 | not run | PASS |

| Variant | Group | Pass | 95% interval |
|---|---|---|---|
| cascade-gemini | real-world | 12/14 (86%) | 60-96% |
| cascade-gemini | holdout | 7/9 (78%) | 45-94% |
| cascade-gemini-tools2 | real-world | 17/18 (94%) | 74-99% |
| cascade-gemini-tools2 | holdout | 8/10 (80%) | 49-94% |

| Variant | Cases run more than once | Always pass | Never pass | Flaky | Flaky cases |
|---|---|---|---|---|---|
| cascade-gemini | 11 | 7 | 0 | 4 | real-gem-2021, real-gem-2023, real-gh-2018, real-hn-2016 |
| cascade-gemini-tools2 | 14 | 12 | 1 | 1 | real-arxiv-2021 |
