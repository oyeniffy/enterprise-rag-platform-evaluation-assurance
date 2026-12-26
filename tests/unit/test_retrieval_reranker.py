"""The search-score reranker honours the reranker contract."""

from __future__ import annotations

from rag_platform.adapters.local.retrieval_reranker import RetrievalScoreReranker
from rag_platform.domain.retrieval import SearchCandidate


def _candidate(name: str, score: float) -> SearchCandidate:
    return SearchCandidate(chunk_id=name, document_id=name, version_id="v", score=score, text=name)


async def test_orders_by_score_and_keeps_it_within_bounds() -> None:
    items = [_candidate("low", -0.2), _candidate("high", 1.4), _candidate("mid", 0.5)]
    ranked = await RetrievalScoreReranker().rerank("q", items, top_n=3)
    assert [(r.candidate.chunk_id, r.score) for r in ranked] == [
        ("high", 1.0),
        ("mid", 0.5),
        ("low", 0.0),
    ]


async def test_returns_at_most_top_n_and_nothing_for_nothing() -> None:
    reranker = RetrievalScoreReranker()
    items = [_candidate("a", 0.2), _candidate("b", 0.1)]
    assert len(await reranker.rerank("q", items, top_n=1)) == 1
    assert await reranker.rerank("q", [], top_n=3) == []
