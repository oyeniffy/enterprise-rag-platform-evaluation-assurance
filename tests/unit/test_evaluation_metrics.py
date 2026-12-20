import math

import pytest

from rag_platform.evaluation.metrics import (
    bootstrap_interval,
    context_precision,
    ndcg_at_k,
    recall_at_k,
    reciprocal_rank,
)


def test_recall_is_the_share_of_supporting_passages_found_within_k() -> None:
    ranks = [1, 4, None]
    assert recall_at_k(ranks, 3) == pytest.approx(1 / 3)
    assert recall_at_k(ranks, 4) == pytest.approx(2 / 3)
    assert recall_at_k(ranks, 10) == pytest.approx(2 / 3)
    assert recall_at_k([None, None], 10) == 0.0
    assert recall_at_k([1], 1) == 1.0


def test_recall_rejects_bad_input() -> None:
    with pytest.raises(ValueError, match="at least one supporting passage"):
        recall_at_k([], 5)
    with pytest.raises(ValueError, match="k must be at least 1"):
        recall_at_k([1], 0)
    with pytest.raises(ValueError, match="1-based"):
        recall_at_k([0], 5)


def test_reciprocal_rank() -> None:
    assert reciprocal_rank([False, False, True]) == pytest.approx(1 / 3)
    assert reciprocal_rank([True, False]) == 1.0
    assert reciprocal_rank([False, False]) == 0.0
    assert reciprocal_rank([]) == 0.0


def test_context_precision_is_the_relevant_share_of_returned_chunks() -> None:
    relevance = [True, False, True, False]
    assert context_precision(relevance, 4) == 0.5
    assert context_precision(relevance, 2) == 0.5
    assert context_precision(relevance, 3) == pytest.approx(2 / 3)
    assert context_precision(relevance, 10) == 0.5
    assert context_precision([], 5) == 0.0


def test_ndcg_matches_the_hand_computed_value() -> None:
    # Relevant chunks at ranks 2 and 4, two supporting passages, k=4.
    # DCG  = 1/log2(3) + 1/log2(5) = 0.63093 + 0.43068 = 1.06161
    # IDCG = 1/log2(2) + 1/log2(3) = 1.00000 + 0.63093 = 1.63093
    # nDCG = 1.06161 / 1.63093 = 0.65092
    value = ndcg_at_k([False, True, False, True], ideal_count=2, k=4)
    assert value == pytest.approx(0.65092, abs=1e-5)
    expected = (1 / math.log2(3) + 1 / math.log2(5)) / (1 + 1 / math.log2(3))
    assert value == pytest.approx(expected)


def test_ndcg_is_one_for_a_perfect_ranking_and_zero_for_none() -> None:
    assert ndcg_at_k([True, True], ideal_count=2, k=10) == pytest.approx(1.0)
    assert ndcg_at_k([False, False], ideal_count=1, k=10) == 0.0
    assert ndcg_at_k([], ideal_count=1, k=10) == 0.0


def test_ndcg_ignores_chunks_beyond_k() -> None:
    assert ndcg_at_k([False, False, True], ideal_count=1, k=2) == 0.0
    # Relevant chunk at rank 3 with k=3: DCG = 1/log2(4) = 0.5, IDCG = 1, nDCG = 0.5.
    assert ndcg_at_k([False, False, True], ideal_count=1, k=3) == pytest.approx(0.5)


def test_ndcg_never_exceeds_one_when_chunks_overlap() -> None:
    # Three relevant chunks for one supporting passage (overlapping chunks).
    assert ndcg_at_k([True, True, True], ideal_count=1, k=3) == pytest.approx(1.0)


def test_ndcg_rejects_bad_input() -> None:
    with pytest.raises(ValueError, match="ideal_count must be at least 1"):
        ndcg_at_k([True], ideal_count=0, k=3)
    with pytest.raises(ValueError, match="k must be at least 1"):
        ndcg_at_k([True], ideal_count=1, k=0)


def test_bootstrap_of_a_constant_is_a_point() -> None:
    result = bootstrap_interval([0.5] * 10, resamples=500)
    assert (result.mean, result.lower, result.upper, result.n) == (0.5, 0.5, 0.5, 10)


def test_bootstrap_of_a_single_value() -> None:
    result = bootstrap_interval([0.8], resamples=200)
    assert result.lower == result.mean == result.upper == 0.8


def test_bootstrap_is_deterministic_for_a_seed() -> None:
    values = [0.0, 1.0, 0.0, 1.0, 1.0, 0.0, 1.0]
    assert bootstrap_interval(values, resamples=1000, seed=7) == bootstrap_interval(
        values, resamples=1000, seed=7
    )


def test_bootstrap_interval_brackets_the_mean_at_the_default_settings() -> None:
    result = bootstrap_interval([0.0, 1.0, 0.0, 1.0, 1.0, 0.0, 1.0, 1.0, 0.0, 1.0])
    assert result.mean == pytest.approx(0.6)
    assert result.lower <= result.mean <= result.upper
    assert result.lower < result.upper


def test_bootstrap_interval_narrows_with_more_data() -> None:
    small = bootstrap_interval([0.0, 1.0] * 5, resamples=2000)
    large = bootstrap_interval([0.0, 1.0] * 500, resamples=2000)
    assert (large.upper - large.lower) < (small.upper - small.lower)


def test_bootstrap_rejects_bad_input() -> None:
    with pytest.raises(ValueError, match="at least one value"):
        bootstrap_interval([])
    with pytest.raises(ValueError, match="resamples must be at least 1"):
        bootstrap_interval([1.0], resamples=0)
    with pytest.raises(ValueError, match="between 0 and 1"):
        bootstrap_interval([1.0], confidence=1.0)
