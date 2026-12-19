# The query pipeline

How a question becomes a cited answer, and what each step does and does not prove.

    guard input -> retrieve -> rerank -> relevance floor -> budgeted context -> model -> citation check

| Step | Behaviour |
|---|---|
| Guard input | Normalises the query, rejects empty, oversized and control-character input, and blocks common prompt-injection phrasing. |
| Retrieve | The existing safe retrieval: filtered by tenant and group inside the index, then rechecked against the metadata store. |
| Rerank | A `Reranker` port. The local adapter scores the share of query terms found in each passage. |
| Relevance floor | Passages scoring below `RAG_QUERY_MIN_EVIDENCE_SCORE` are dropped. If none remain, the model is not called. |
| Budgeted context | Whole passages only, numbered `[1]`, `[2]`... in rank order, within `RAG_QUERY_TOKEN_BUDGET` tokens. |
| Model | The `ChatModel` port. Retrieved text is presented as untrusted quoted evidence. |
| Citation check | The answer must cite at least one passage, and every marker must exist in the context that was sent. |

## Endpoints

- `POST /v1/query` returns JSON. `status` is `answered`, `abstained` or `blocked`, with a stable
  `reason` code: `no_evidence`, `context_budget`, `no_citations`, `invalid_citation`,
  `prompt_injection`, `empty_query`, `query_too_long` or `control_characters`.
  Authentication failures, validation errors and model timeouts use the standard error envelope.
- `POST /v1/query/stream` sends server-sent events: `meta`, then `token` events, then one
  `verdict` event, or an `error` event if the stream fails part way.

## Settings

| Variable | Default |
|---|---|
| `RAG_QUERY_TOKEN_BUDGET` | 3000 |
| `RAG_QUERY_RERANK_POOL` | 20 |
| `RAG_QUERY_MAX_PASSAGES` | 6 |
| `RAG_QUERY_MIN_EVIDENCE_SCORE` | 0.15 |
| `RAG_QUERY_MAX_OUTPUT_TOKENS` | 350 |

## Limits, stated plainly

- **Streamed tokens are provisional.** The citation check can only run once the text is
  complete, so the `verdict` event is the authoritative answer. A client must show the verdict
  text and citations, and treat the streamed tokens as a preview. An ungrounded answer is
  withheld in the verdict.
- **Injection filtering is heuristic.** Pattern matching reduces risk and cannot eliminate it.
  The stronger controls are structural: evidence is wrapped as untrusted, marker-like text and
  angle brackets inside documents are neutralised, access control runs before the model sees
  anything, and an answer that fails the citation check is never returned.
- **The citation check proves traceability, not support.** It shows a citation points at a
  passage the model was given. Whether that passage backs the claim is measured by the
  evaluation pipeline, not enforced here.
- **The mock model proves the wiring only.** It always cites the first marker, so failure paths
  are covered by unit tests with a scripted model. Answer quality is not demonstrated until a
  real model and the evaluation pipeline exist.
