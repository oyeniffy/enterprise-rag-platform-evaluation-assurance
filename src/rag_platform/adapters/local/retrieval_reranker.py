"""Keeps the search score (vector similarity blended with word overlap) as the relevance.

Use it with a semantic embedder, so that a passage found by meaning is not then dropped for
sharing few words with the question. Scores differ by embedding model, so the minimum
evidence score has to be set for each one.
"""

from __future__ import annotations

from collections.abc import Sequence

from rag_platform.domain.ranking import RankedCandidate
from rag_platform.domain.retrieval import SearchCandidate


class RetrievalScoreReranker:
    async def rerank(
        self, query: str, candidates: Sequence[SearchCandidate], top_n: int
    ) -> list[RankedCandidate]:
        ranked = [
            RankedCandidate(candidate=item, score=min(max(item.score, 0.0), 1.0))
            for item in candidates
        ]
        ranked.sort(key=lambda item: -item.score)  # stable: ties keep input order
        return ranked[: max(top_n, 0)]
