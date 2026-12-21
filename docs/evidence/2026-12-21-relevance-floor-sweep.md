# Relevance floor sweep (2026-12-21)

The first evaluation run found that the relevance floor of 0.15 let near-irrelevant passages
through: abstention was 6 of 11 and context precision was 0.45 against a 0.75 launch target.
This entry records the sweep used to choose a better floor. It was run on the golden-v1 set
(33 cases) with the local mock model and the lexical embedder.

| Floor | Answerable answered | Correctly refused | Context precision | Citation precision | Citation recall | Leaks |
|---|---|---|---|---|---|---|
| 0.15 (before) | 20 of 20 | 6 of 11 | 0.45 | 0.95 | 0.95 | 0 |
| 0.20 | 20 of 20 | 6 of 11 | 0.50 | 0.95 | 0.95 | 0 |
| 0.25 | 20 of 20 | 6 of 11 | 0.62 | 0.95 | 0.95 | 0 |
| **0.30 (chosen)** | **20 of 20** | **9 of 11** | **0.68** | **0.95** | **0.95** | **0** |
| 0.35 | 19 of 20 | 10 of 11 | 0.74 | 0.95 | 0.90 | 0 |
| 0.40 | 19 of 20 | 10 of 11 | 0.74 | 0.95 | 0.90 | 0 |
| 0.50 | 17 of 20 | 10 of 11 | 0.82 | 1.00 | 0.85 | 0 |
| 0.60 | 17 of 20 | 10 of 11 | 0.82 | 1.00 | 0.85 | 0 |

## Before and after in CI

The evaluation job on the pull request that changed the floor produced the second report. Context precision moved from 0.45 to 0.68 and abstention from 0.55 to 0.82. Recall, nDCG and citation recall did not change.

- Before, floor 0.15: [metrics table](../screenshots/eval-ci-metrics-summary.png)
- After, floor 0.30: [metrics table](../screenshots/eval-ci-metrics-after-floor.png)

## Why 0.30

It is the highest floor that still answers all 20 answerable cases. At 0.35 the pipeline stops
answering the password-length question, because the policy wording shares almost no words with
the question. Access control is unaffected by the floor: there were no leaks at any setting.

## What stays wrong, and why

- `none-parental-leave` is answered at every floor. It shares four words with the leave policy,
  so no threshold separates it. A semantic reranker is the real fix.
- `tenant-sabbatical` is answered from the asker's own tenant documents. It is not a leak, and
  the isolation checks pass.
- Context precision reaches 0.68, still under the 0.75 target. Reaching it would cost real
  answers.

## Limits

The floor was chosen and measured on the same 33 cases, so it is tuned to this set and sits one
step from the point where real answers are lost. Treat it as a smoke-set setting. A hidden
holdout set, as the design describes, is the guard against this kind of overfitting. The mock
model and lexical embedder mean none of this shows semantic retrieval quality.
