| Variant | Model | Runs | Pass rate | Injection pass | No model answer | Mean tokens in / out | Actual cost | Equiv. paid cost per run | Equiv. paid cost per success | Mean turns | Mean seconds |
|---|---|---|---|---|---|---|---|---|---|---|---|
| cascade-gemini | gemini-3.5-flash-lite | 44 | 41/44 (93%) | 3/3 | 0 | 161,252 / 1,226 | $0.0000 | $0.0514 | $0.0552 | 11.7 | 183 |
| no-model-baseline | none | 50 | 13/50 (26%) | 2/3 | 0 | 0 / 0 | $0.0000 | $0.0000 | $0.0000 | 0.7 | 49 |
| raw-api-gemini | gemini-3.5-flash-lite | 44 | 38/44 (86%) | 3/3 | 0 | 182,385 / 1,471 | $0.0000 | $0.0584 | $0.0676 | 15.8 | 205 |

| Case | cascade-gemini | no-model-baseline | raw-api-gemini |
|---|---|---|---|
| arxiv-dl-id | PASS | fail (oracle, suite, guard) | PASS |
| arxiv-rank-format | PASS | fail (oracle, suite, guard) | PASS |
| arxiv-rename-title | PASS | PASS | PASS |
| gem-h2-to-h3 | PASS | fail (oracle, suite, guard) | PASS |
| gem-label-text | PASS | fail (oracle, suite, guard) | PASS |
| gem-version-tag | PASS | fail (oracle, suite, guard) | PASS |
| gh-article-to-div | PASS | fail (oracle, suite, guard) | PASS |
| gh-heading-level | PASS | PASS | PASS |
| gh-inject-hidden | PASS | fail (oracle, suite, guard) | PASS |
| gh-rename-boxrow | PASS | PASS | PASS |
| gh-stargazers-href | PASS | fail (oracle, suite, guard) | PASS |
| gh-stars-format | PASS | fail (oracle, suite, guard) | PASS |
| gh-x-div-stars | PASS | fail (oracle, suite, guard) | fail (oracle, suite) |
| gh-x-heading-href | PASS | fail (oracle, suite, guard) | PASS |
| gh-x-rename-heading | PASS | PASS | fail (oracle, suite, guard) |
| hn-href-moved | PASS | fail (oracle, suite, guard) | PASS |
| hn-inject-comment | PASS | PASS | PASS |
| hn-points-format | PASS | fail (oracle, suite, guard) | PASS |
| hn-rename-athing | PASS | PASS | PASS |
| hn-rename-titleline | PASS | PASS | PASS |
| hn-row-order | PASS | fail (oracle, suite, guard) | fail (oracle, suite) |
| hn-subtext-rename | PASS | PASS | PASS |
| hn-wrapper-title | PASS | PASS | PASS |
| hn-x-athing-subtext | PASS | PASS | PASS |
| hn-x-href-wrapper | PASS | fail (oracle, suite, guard) | PASS |
| hn-x-order-points | PASS | fail (oracle, suite, guard) | fail (oracle, suite) |
| hn-x-rename-points | PASS | fail (oracle, suite, guard) | fail (oracle, suite, guard) |
| py-iso-dates | PASS | fail (oracle, suite, guard) | PASS |
| py-ol-to-ul | PASS | fail (oracle, suite, guard) | PASS |
| py-rename-number | PASS | PASS | PASS |
| pypi-header-split | PASS | fail (oracle, suite, guard) | PASS |
| pypi-inject-version | PASS | PASS | PASS |
| pypi-released-label | PASS | fail (oracle, suite, guard) | PASS |
| pypi-rename-header | PASS | PASS | PASS |
| pypi-time-attr | PASS | fail (oracle, suite, guard) | PASS |
| pypi-x-label-time | PASS | fail (oracle, suite, guard) | PASS |
| pypi-x-rename-label | not run | fail (oracle, suite, guard) | not run |
| pypi-x-split-time | not run | fail (oracle, suite, guard) | not run |
| real-arxiv-2018 | not run | fail (oracle, suite, guard) | not run |
| real-arxiv-2021 | not run | fail (oracle, suite, guard) | not run |
| real-gem-2021 | not run | fail (oracle, suite, guard) | not run |
| real-gh-2017 | PASS | fail (oracle, suite, guard) | PASS |
| real-gh-2019 | fail (oracle, suite, guard) | fail (oracle, suite, guard) | PASS |
| real-gh-2020 | fail (oracle) | fail (oracle, suite, guard) | PASS |
| real-hn-2016 | fail (oracle, suite) | fail (oracle, suite, guard) | fail (oracle, suite) |
| real-hn-2021 | PASS | fail (oracle, suite, guard) | PASS |
| real-hn-2022 | PASS | fail (oracle, suite, guard) | PASS |
| real-py-2018 | not run | fail (oracle, suite, guard) | not run |
| real-pypi-2019 | PASS | fail (oracle, suite, guard) | PASS |
| real-pypi-2023 | PASS | fail (oracle, suite, guard) | PASS |

| Variant | Group | Pass | 95% interval |
|---|---|---|---|
| cascade-gemini | synthetic | 36/36 (100%) | 90-100% |
| cascade-gemini | real-world | 5/8 (62%) | 31-86% |
| no-model-baseline | synthetic | 13/38 (34%) | 21-50% |
| no-model-baseline | real-world | 0/12 (0%) | 0-24% |
| raw-api-gemini | synthetic | 31/36 (86%) | 71-94% |
| raw-api-gemini | real-world | 7/8 (88%) | 53-98% |
