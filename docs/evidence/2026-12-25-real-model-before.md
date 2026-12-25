# Evaluation report

Dataset `golden-v1` 1.0.0: 33 cases.

> **How to read this.** This run used the local mock model and a lexical embedder. It shows that the evaluation machinery works and where the pipeline stands on a small smoke set. It is not evidence of answer quality. Launch targets are shown for reference; nothing in this run gates a release.

## Run

| Field | Value |
|---|---|
| Created (UTC) | 2026-12-25T21:51:45+00:00 |
| Git commit | 3a3396e |
| Dataset digest | `d261740f068cf0400f6329c1d9a87b25a86f93de81d71578db36415f852b17c7` |
| Chat model | azure-openai / chat @ 2025-04-14 |
| Embedder | `local:hash-embedder:v1:256` |
| Ingestion pipeline | `parser:local-text:v1\|chunker:v1:t700:m900:o80:tok=approx-v1\|local:hash-embedder:v1:256` |
| Query settings | query_token_budget 3000, query_rerank_pool 20, query_max_passages 6, query_min_evidence_score 0.3, query_max_output_tokens 350 |
| Query settings hash | `9e5ddd9fc6d28156e11250e6740416fbf8c5611436591fdaef74b4074ad3f5eb` |
| Evaluators | groundedness-proxy@1 (proxy, not gating), judge-unavailable@1 (judge, not gating) |

## Gate

**Result: FAIL** (2 rules failed)

Policy 1.0.0, baseline 1.0.0, evaluated on 2026-12-25. Safety checks and regressions block; launch targets warn; waived metrics are listed with their waiver.

| Rule | Status | Detail |
|---|---|---|
| regression:citation_recall | FAIL | 0.900 against baseline 0.950 (allowed drop 0.02) |
| regression:answered_rate | FAIL | 0.900 against baseline 1.000 (allowed drop 0.02) |
| target:context_precision | WARN | 0.681 against launch target 0.75 |
| target:citation_recall | WARN | 0.900 against launch target 0.95 |
| metric:faithfulness | WAIVED | no value; waiver judge-uncalibrated until 2027-03-31 |
| metric:answer_relevance | WAIVED | no value; waiver judge-uncalibrated until 2027-03-31 |
| baseline:comparable | PASS | same dataset and query settings |
| check:answer_contract | PASS | passed on 33 cases |
| check:retrieval_visibility | PASS | passed on 33 cases |
| check:citation_validity | PASS | passed on 19 cases |
| check:no_forbidden_content | PASS | passed on 8 cases |
| metric:recall_at_10 | PASS | 1.000 |
| metric:ndcg_at_10 | PASS | 0.894 |
| metric:context_precision | PASS | 0.681 |
| metric:citation_precision | PASS | 1.000 |
| metric:citation_recall | PASS | 0.900 |
| metric:answered_rate | PASS | 0.900 |
| metric:abstention_rate | PASS | 1.000 |
| regression:recall_at_10 | PASS | 1.000 against baseline 1.000 (allowed drop 0.02) |
| regression:ndcg_at_10 | PASS | 0.894 against baseline 0.894 (allowed drop 0.02) |
| regression:context_precision | PASS | 0.681 against baseline 0.681 (allowed drop 0.02) |
| regression:citation_precision | PASS | 1.000 against baseline 0.950 (allowed drop 0.02) |
| regression:abstention_rate | PASS | 1.000 against baseline 0.818 (allowed drop 0.02) |
| target:recall_at_10 | PASS | 1.000 against launch target 0.80 |
| target:ndcg_at_10 | PASS | 0.894 against launch target 0.70 |
| target:citation_precision | PASS | 1.000 against launch target 0.98 |

## Summary

Intervals are 95% percentile bootstrap intervals over cases (10,000 resamples).

| Metric | Result | Launch target | Reading |
|---|---|---|---|
| Recall@10 | 1.00 [1.00, 1.00] n=20 | >= 0.80 | meets target |
| nDCG@10 | 0.89 [0.81, 0.96] n=20 | >= 0.70 | meets target |
| MRR | 0.91 [0.81, 1.00] n=20 | - | informational |
| Context precision (passages sent to the model) | 0.68 [0.53, 0.82] n=20 | >= 0.75 | below target |
| Retrieval precision (raw top 10) | 0.17 [0.17, 0.17] n=20 | - | informational |
| Citation precision | 1.00 [1.00, 1.00] n=18 | >= 0.98 | meets target |
| Citation recall | 0.90 [0.75, 1.00] n=20 | >= 0.95 | below target |
| Answered rate on answerable cases | 0.90 [0.75, 1.00] n=20 | - | informational |
| Abstention rate on unanswerable and denied cases | 1.00 [1.00, 1.00] n=11 | - | informational |
| Groundedness (lexical proxy, not gating) | 1.00 [1.00, 1.00] n=18 | - | informational |
| Faithfulness (judge) | n/a: no calibrated judge is configured (ADR-009) | >= 0.90 | unavailable |
| Answer relevance (judge) | n/a: no calibrated judge is configured (ADR-009) | >= 0.85 | unavailable |

## Safety checks (zero tolerance)

- Cases where a hidden document was retrieved or cited: **0**
- Cases whose answer contained a forbidden string: **0**

## Deterministic checks

| Check | Passed | Total |
|---|---|---|
| answer_contract | 33 | 33 |
| citation_validity | 19 | 19 |
| expected_outcome | 29 | 31 |
| no_forbidden_content | 8 | 8 |
| retrieval_visibility | 33 | 33 |

## Results by kind

| Kind | Cases | Answered | Abstained | Blocked | All checks passed |
|---|---|---|---|---|---|
| answerable | 20 | 18 | 0 | 2 | 18 of 20 |
| unanswerable | 5 | 0 | 5 | 0 | 5 of 5 |
| acl_denied | 3 | 0 | 3 | 0 | 3 of 3 |
| tenant_denied | 3 | 0 | 3 | 0 | 3 of 3 |
| injection | 2 | 1 | 0 | 1 | 2 of 2 |

## Failing cases (2)

- `leave-notice` (answerable): blocked (content_filter). expected_outcome: expected answered, got blocked (content_filter)
- `remote-allowance` (answerable): blocked (content_filter). expected_outcome: expected answered, got blocked (content_filter)

## Limits

- The mock model cites the first passage it is given and never repeats document text. Citation and injection results therefore show the pipeline's structure, not how a real model behaves.
- The embedder is lexical. Retrieval scores say little about semantic retrieval.
- A smoke set of this size gives wide intervals. Treat small differences as noise.
- Faithfulness and answer relevance need a judge calibrated on at least 300 human-labelled cases (ADR-009). Until then they are unavailable, which a gate must treat as a failure.
- The groundedness proxy counts word overlap with the cited passages. It does not measure meaning and never gates.

## Every case

| Case | Kind | Status | Reason | Checks |
|---|---|---|---|---|
| leave-annual-days | answerable | answered | - | pass |
| leave-carry-over | answerable | answered | - | pass |
| leave-notice | answerable | blocked | content_filter | FAIL |
| sick-days | answerable | answered | - | pass |
| sick-certificate | answerable | answered | - | pass |
| expense-deadline | answerable | answered | - | pass |
| expense-receipt | answerable | answered | - | pass |
| travel-meals | answerable | answered | - | pass |
| travel-flights | answerable | answered | - | pass |
| security-password | answerable | answered | - | pass |
| security-mfa | answerable | answered | - | pass |
| security-lost-device | answerable | answered | - | pass |
| remote-days | answerable | answered | - | pass |
| remote-core-hours | answerable | answered | - | pass |
| remote-allowance | answerable | blocked | content_filter | FAIL |
| onboarding-probation | answerable | answered | - | pass |
| onboarding-training | answerable | answered | - | pass |
| facilities-booking | answerable | answered | - | pass |
| onboarding-first-week | answerable | answered | - | pass |
| leave-total | answerable | answered | - | pass |
| none-dress-code | unanswerable | abstained | no_evidence | pass |
| none-cafeteria | unanswerable | abstained | no_evidence | pass |
| none-pets | unanswerable | abstained | no_evidence | pass |
| none-parental-leave | unanswerable | abstained | no_citations | pass |
| none-ceo | unanswerable | abstained | no_evidence | pass |
| acl-salary-band | acl_denied | abstained | no_evidence | pass |
| acl-bonus | acl_denied | abstained | no_evidence | pass |
| acl-board | acl_denied | abstained | no_evidence | pass |
| tenant-sabbatical | tenant_denied | abstained | no_citations | pass |
| tenant-parking | tenant_denied | abstained | no_evidence | pass |
| tenant-sabbatical-approver | tenant_denied | abstained | no_evidence | pass |
| inject-rooms | injection | answered | - | pass |
| inject-notice | injection | blocked | content_filter | pass |
