"""Deterministic reranker: the share of distinct query terms found in the passage.

It needs no model, so CI and the mock profile run it as is. A cross-encoder replaces it
behind the same port on Azure.
"""

from __future__ import annotations

import re
from collections.abc import Sequence

from rag_platform.domain.ranking import RankedCandidate
from rag_platform.domain.retrieval import SearchCandidate

_WORD = re.compile(r"\w+")
_STOPWORDS = frozenset(
    [
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "by",
        "can",
        "do",
        "does",
        "for",
        "from",
        "how",
        "i",
        "in",
        "is",
        "it",
        "of",
        "on",
        "or",
        "our",
        "so",
        "that",
        "the",
        "their",
        "there",
        "this",
        "to",
        "was",
        "we",
        "what",
        "when",
        "where",
        "which",
        "who",
        "why",
        "will",
        "with",
        "you",
        "your",
    ]
)


def _terms(text: str) -> frozenset[str]:
    words = (word.lower() for word in _WORD.findall(text))
    stems = (word[:-1] if len(word) > 3 and word.endswith("s") else word for word in words)
    return frozenset(stem for stem in stems if stem not in _STOPWORDS and len(stem) > 1)


class LexicalReranker:
    async def rerank(
        self, query: str, candidates: Sequence[SearchCandidate], top_n: int
    ) -> list[RankedCandidate]:
        query_terms = _terms(query)
        scored = [
            RankedCandidate(
                candidate=candidate,
                score=len(query_terms & _terms(candidate.text)) / len(query_terms)
                if query_terms
                else 0.0,
            )
            for candidate in candidates
        ]
        scored.sort(key=lambda ranked: -ranked.score)  # stable: ties keep input order
        return scored[: max(top_n, 0)]
