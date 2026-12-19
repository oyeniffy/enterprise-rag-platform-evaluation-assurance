import pytest

from rag_platform.adapters.local.lexical_reranker import LexicalReranker
from rag_platform.domain.retrieval import SearchCandidate
from rag_platform.ports.reranker import Reranker

RERANKERS = [LexicalReranker]


def make(chunk_id: str, text: str) -> SearchCandidate:
    return SearchCandidate(
        chunk_id=chunk_id, document_id="doc", version_id="v1", score=0.5, text=text
    )


CANDIDATES = [
    make("c1", "Cafeteria opening hours and menu"),
    make("c2", "Annual leave policy: employees receive 25 days of annual leave"),
    make("c3", "Leave requests must be approved by a manager"),
]


@pytest.mark.asyncio
@pytest.mark.parametrize("factory", RERANKERS)
async def test_contract(factory: type[Reranker]) -> None:
    reranker = factory()
    ranked = await reranker.rerank("annual leave policy", CANDIDATES, top_n=2)
    assert len(ranked) == 2
    assert {item.candidate.chunk_id for item in ranked} <= {c.chunk_id for c in CANDIDATES}
    scores = [item.score for item in ranked]
    assert scores == sorted(scores, reverse=True)
    assert all(0.0 <= score <= 1.0 for score in scores)
    assert await reranker.rerank("annual leave", [], top_n=5) == []


@pytest.mark.asyncio
async def test_most_relevant_passage_ranks_first() -> None:
    ranked = await LexicalReranker().rerank("annual leave policy", CANDIDATES, top_n=3)
    assert ranked[0].candidate.chunk_id == "c2"
    assert ranked[0].score == 1.0
    assert ranked[-1].candidate.chunk_id == "c1"
    assert ranked[-1].score == 0.0


@pytest.mark.asyncio
async def test_ties_keep_input_order() -> None:
    same = [make("a", "unrelated text"), make("b", "other words"), make("c", "more filler")]
    ranked = await LexicalReranker().rerank("leave policy", same, top_n=3)
    assert [item.candidate.chunk_id for item in ranked] == ["a", "b", "c"]


@pytest.mark.asyncio
async def test_plural_and_case_are_matched() -> None:
    ranked = await LexicalReranker().rerank(
        "Holidays", [make("a", "public holiday dates")], top_n=1
    )
    assert ranked[0].score == 1.0


@pytest.mark.asyncio
async def test_query_of_only_stopwords_scores_zero() -> None:
    ranked = await LexicalReranker().rerank("what is the", CANDIDATES, top_n=3)
    assert all(item.score == 0.0 for item in ranked)
