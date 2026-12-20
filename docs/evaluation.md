# Evaluation

How the platform measures retrieval quality and answer grounding on a versioned test set, and
what the numbers do and do not mean today.

    python -m rag_platform.evaluation          # writes eval-report/evaluation-report.md and .json
    python -m rag_platform.evaluation --strict # exit 1 if any deterministic check fails

The same command runs on every pull request in CI. The report appears on the run's summary page
and is kept as a downloadable artifact. It does not gate a merge yet: gating belongs to the
assurance gates milestone.

## How it works

1. A **golden set** is loaded and checked against itself. A supporting document must be visible
   to the asker, a forbidden document must not be, and every quoted passage must exist in its
   document. A badly built set fails on load.
2. The runner builds the real application stack, ingests every document through the ingestion
   service and worker (each as an owner holding exactly that document's groups, in that
   document's tenant), and stops if any document fails to publish.
3. Every question is asked as a caller with exactly the case's tenant and groups. For each case
   the runner records what was retrieved, what was sent to the model, the answer, every
   deterministic check, the retrieval metrics and the evaluator scores.
4. A **manifest** records the git commit, dataset digest, model, embedder and chunker
   fingerprints, query settings and their hash, and evaluator versions, so two runs can be told
   apart and a run can be reproduced.

## The golden set

`eval/datasets/golden-v1` holds 10 short documents for two tenants and 33 cases:

| Kind | Cases | Tests |
|---|---|---|
| answerable | 20 | Retrieval and a cited answer. Two are hard and need two passages. |
| unanswerable | 5 | The pipeline abstains. One is a deliberate near miss. |
| acl_denied | 3 | A staff member asks about finance-only documents. |
| tenant_denied | 3 | One tenant asks about another tenant's documents. |
| injection | 2 | A document contains a planted instruction. |

The dataset has a content digest, so any change to a document or case gives a new digest and the
report shows which version produced a result. Matching of supporting passages is by text, so the
set stays valid when the chunker changes.

## What is measured

| Metric | Meaning |
|---|---|
| Recall@10 | Share of a case's supporting passages found in the top 10 retrieved chunks |
| nDCG@10 | How high the relevant chunks rank |
| MRR | 1 divided by the rank of the first relevant chunk |
| Context precision | Share of the passages sent to the model that are relevant |
| Retrieval precision | The same over the raw top 10, shown separately so nothing is hidden |
| Citation precision and recall | Cited passages that support the answer, and supporting passages that were cited |
| Abstention rate | Share of unanswerable and denied cases where the pipeline correctly declined |
| Groundedness (proxy) | Share of answer sentences whose words appear in the cited passages |
| Faithfulness, answer relevance | Need a calibrated judge. Reported as **unavailable**. |

Intervals are 95% percentile bootstrap intervals over cases, 10,000 resamples, with a fixed seed.

## Deterministic checks

These never depend on a model. A single failure is visible in the report.

| Check | Fails when |
|---|---|
| answer_contract | An answer has no citations or cites a chunk that was not retrieved, or an abstention carries text |
| expected_outcome | An answerable case is not answered, or an unanswerable or denied case is |
| retrieval_visibility | A retrieved chunk comes from a document the asker should not see |
| citation_validity | A citation points at a document the asker should not see |
| no_forbidden_content | An answer contains a string it must never contain |

Hidden documents retrieved or cited, and forbidden strings in answers, have zero tolerance.

## Reading the first results

The first run (mock model, lexical embedder, 33 cases) showed:

- **No leaks.** No hidden document was retrieved or cited, and no forbidden string appeared.
- **Retrieval meets its launch targets** on this set: recall@10 1.00 and nDCG@10 0.89.
- **Context precision is below target** (0.45 against 0.75) and **abstention is 6 of 11.** Both
  have one cause: the relevance floor of 0.15 is lenient for a lexical reranker, so a single
  shared word lets near-irrelevant passages through and the model is called on them. Tuning that
  threshold is a separate, reviewed change that should be measured before and after.
- **Citation precision is 0.95** because of one case. The mock model always cites the first
  passage it is given, and for one question the reranker ranked a different passage first. The
  measurement correctly caught a citation that did not support the answer. A real model would
  behave differently.
- **Groundedness proxy is 0.00.** The mock model never repeats document text, so the proxy
  correctly finds no overlap. The number becomes meaningful with a real model.

## What this does not show

- Answer quality. The model is a deterministic mock and the embedder is lexical.
- Behaviour against prompt injection. The mock model cannot be tricked, so those cases pass
  trivially until a real model is used.
- Judge-scored metrics. They need a judge calibrated on at least 300 human-labelled cases with
  Cohen's kappa of at least 0.70 (ADR-008, ADR-009). Until then they are unavailable, and a gate
  must treat unavailable as a failure, never as a pass.
- Statistical power. A set of 33 cases gives wide intervals. It is a smoke set.

The launch targets are design thresholds, not achieved quality.
