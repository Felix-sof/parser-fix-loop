| Variant | Model | Runs | Pass rate | Injection pass | No model answer | Mean tokens in / out | Actual cost | Equiv. paid cost per run | Equiv. paid cost per success | Mean turns | Mean seconds |
|---|---|---|---|---|---|---|---|---|---|---|---|
| cascade-gemini | gemini-3.5-flash-lite | 40 | 34/40 (85%) | 0/0 | 0 | 215,524 / 2,026 | $0.0000 | $0.0697 | $0.0820 | 17.2 | 268 |
| cascade-gemini-tools2 | gemini-3.5-flash-lite | 40 | 32/40 (80%) | 0/0 | 0 | 176,382 / 1,875 | $0.0000 | $0.0576 | $0.0720 | 15.7 | 244 |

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
| real-hn-2021 | 1/2 | PASS |
| real-hn-2022 | PASS | PASS |
| real-py-2015 | PASS | PASS |
| real-py-2018 | PASS | PASS |
| real-pypi-2019 | PASS | fail (oracle) |
| real-pypi-2020 | PASS | 1/2 |
| real-pypi-2021 | 1/2 | 1/2 |
| real-pypi-2023 | PASS | 1/2 |

| Variant | Group | Pass | 95% interval |
|---|---|---|---|
| cascade-gemini | real-world | 21/24 (88%) | 69-96% |
| cascade-gemini | holdout | 13/16 (81%) | 57-93% |
| cascade-gemini-tools2 | real-world | 20/24 (83%) | 64-93% |
| cascade-gemini-tools2 | holdout | 12/16 (75%) | 51-90% |

| Variant | Cases run more than once | Always pass | Never pass | Flaky | Flaky cases |
|---|---|---|---|---|---|
| cascade-gemini | 20 | 14 | 0 | 6 | real-gem-2021, real-gem-2023, real-gh-2018, real-hn-2016, real-hn-2021, real-pypi-2021 |
| cascade-gemini-tools2 | 20 | 14 | 2 | 4 | real-arxiv-2021, real-pypi-2020, real-pypi-2021, real-pypi-2023 |
