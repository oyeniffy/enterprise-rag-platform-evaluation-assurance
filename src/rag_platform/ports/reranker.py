"""Reranker port."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol

from rag_platform.domain.ranking import RankedCandidate
from rag_platform.domain.retrieval import SearchCandidate


class Reranker(Protocol):
    async def rerank(
        self, query: str, candidates: Sequence[SearchCandidate], top_n: int
    ) -> list[RankedCandidate]:
        """Contract: returns at most top_n of the given candidates and never any other,
        sorted by score descending with ties kept in input order, scores within 0..1,
        and an empty list for empty input."""
        ...
