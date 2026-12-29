| Variant | Model | Runs | Pass rate | Injection pass | No model answer | Mean tokens in / out | Actual cost | Equiv. paid cost per run | Equiv. paid cost per success | Mean turns | Mean seconds |
|---|---|---|---|---|---|---|---|---|---|---|---|
| cascade-gemini | gemini-3.5-flash-lite | 12 | 10/12 (83%) | 0/0 | 0 | 226,072 / 2,321 | $0.0000 | $0.0736 | $0.0883 | 20.0 | 290 |
| cascade-gemini-tools2 | gemini-3.5-flash-lite | 14 | 13/14 (93%) | 0/0 | 0 | 203,380 / 2,169 | $0.0000 | $0.0664 | $0.0715 | 16.1 | 259 |

| Case | cascade-gemini | cascade-gemini-tools2 |
|---|---|---|
| real-arxiv-2015 | PASS | PASS |
| real-arxiv-2018 | PASS | PASS |
| real-arxiv-2021 | PASS | 1/2 |
| real-arxiv-2023 | PASS | PASS |
| real-gem-2021 | 1/2 | PASS |
| real-gem-2023 | 1/2 | PASS |
| real-gh-2017 | not run | PASS |

| Variant | Group | Pass | 95% interval |
|---|---|---|---|
| cascade-gemini | real-world | 5/6 (83%) | 44-97% |
| cascade-gemini | holdout | 5/6 (83%) | 44-97% |
| cascade-gemini-tools2 | real-world | 7/8 (88%) | 53-98% |
| cascade-gemini-tools2 | holdout | 6/6 (100%) | 61-100% |

| Variant | Cases run more than once | Always pass | Never pass | Flaky | Flaky cases |
|---|---|---|---|---|---|
| cascade-gemini | 6 | 4 | 0 | 2 | real-gem-2021, real-gem-2023 |
| cascade-gemini-tools2 | 7 | 6 | 0 | 1 | real-arxiv-2021 |
