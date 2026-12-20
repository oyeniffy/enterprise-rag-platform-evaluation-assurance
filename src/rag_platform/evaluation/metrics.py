"""Retrieval metrics and bootstrap confidence intervals.

Pure functions, no I/O. A retrieval result is described by two things the runner works out
for each answerable case:

    ranked_relevance  one bool per returned chunk, in rank order: does the chunk contain any
                      supporting passage of the case?
    passage_ranks     one entry per supporting passage: the 1-based rank of the first chunk
                      that contains it, or None if no returned chunk does.

Relevance is binary. Chunks overlap, so two chunks can hold the same passage; nDCG therefore
treats every relevant chunk found as part of the ideal ranking, which keeps it within 0..1.
"""

from __future__ import annotations

import math
import random
from collections.abc import Sequence
from dataclasses import dataclass

DEFAULT_RESAMPLES = 10_000
DEFAULT_CONFIDENCE = 0.95


def _check_k(k: int) -> None:
    if k < 1:
        raise ValueError("k must be at least 1")


def recall_at_k(passage_ranks: Sequence[int | None], k: int) -> float:
    """Share of supporting passages found within the top k chunks."""
    _check_k(k)
    if not passage_ranks:
        raise ValueError("a case needs at least one supporting passage")
    if any(rank is not None and rank < 1 for rank in passage_ranks):
        raise ValueError("ranks are 1-based")
    found = sum(1 for rank in passage_ranks if rank is not None and rank <= k)
    return found / len(passage_ranks)


def reciprocal_rank(ranked_relevance: Sequence[bool]) -> float:
    """1 / rank of the first relevant chunk, or 0 when none is relevant."""
    for position, relevant in enumerate(ranked_relevance, start=1):
        if relevant:
            return 1 / position
    return 0.0


def context_precision(ranked_relevance: Sequence[bool], k: int) -> float:
    """Share of the returned chunks (up to k) that are relevant. 0 when nothing is returned."""
    _check_k(k)
    top = ranked_relevance[:k]
    if not top:
        return 0.0
    return sum(1 for relevant in top if relevant) / len(top)


def ndcg_at_k(ranked_relevance: Sequence[bool], ideal_count: int, k: int) -> float:
    """Normalised discounted cumulative gain with binary relevance.

    ideal_count is the number of supporting passages. The ideal ranking holds
    max(ideal_count, relevant chunks found) relevant chunks, capped at k."""
    _check_k(k)
    if ideal_count < 1:
        raise ValueError("ideal_count must be at least 1")
    gain = sum(
        1 / math.log2(position + 1)
        for position, relevant in enumerate(ranked_relevance[:k], start=1)
        if relevant
    )
    found = sum(1 for relevant in ranked_relevance if relevant)
    ideal_relevant = min(max(ideal_count, found), k)
    ideal = sum(1 / math.log2(position + 1) for position in range(1, ideal_relevant + 1))
    return gain / ideal


@dataclass(frozen=True)
class Interval:
    mean: float
    lower: float
    upper: float
    n: int


def bootstrap_interval(
    values: Sequence[float],
    *,
    resamples: int = DEFAULT_RESAMPLES,
    confidence: float = DEFAULT_CONFIDENCE,
    seed: int = 0,
) -> Interval:
    """Percentile bootstrap confidence interval for the mean. Deterministic for a given seed."""
    if not values:
        raise ValueError("at least one value is needed")
    if resamples < 1:
        raise ValueError("resamples must be at least 1")
    if not 0.0 < confidence < 1.0:
        raise ValueError("confidence must be between 0 and 1")
    # A seeded generator makes the interval reproducible. Nothing secret depends on it.
    rng = random.Random(seed)  # noqa: S311
    count = len(values)
    means = sorted(sum(rng.choices(values, k=count)) / count for _ in range(resamples))
    low = int((1 - confidence) / 2 * resamples)
    high = min(resamples - 1, int((1 + confidence) / 2 * resamples) - 1)
    return Interval(
        mean=sum(values) / count, lower=means[low], upper=means[max(low, high)], n=count
    )
