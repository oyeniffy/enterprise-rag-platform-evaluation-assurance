import pytest

from rag_platform.domain.query import Citation, QueryAnswer
from rag_platform.evaluation.checks import EvidenceChunk
from rag_platform.evaluation.dataset import EvalCase, SupportingPassage
from rag_platform.evaluation.evaluators import (
    Evaluator,
    GroundednessProxy,
    Score,
    UnavailableJudge,
)

BASE = {"tenant_id": "tenant-a", "principals": ["g:staff"], "question": "A question?"}
ANSWERABLE = EvalCase(
    case_id="leave",
    kind="answerable",
    reference_answer="25 days",
    supporting=[SupportingPassage(doc_key="handbook", contains="25 days")],
    **BASE,
)
UNANSWERABLE = EvalCase(case_id="nothing", kind="unanswerable", **BASE)

LEAVE = EvidenceChunk("c1", "handbook", "Staff receive 25 days of annual leave.")
PARKING = EvidenceChunk("c2", "handbook", "Parking is free on Fridays.")


def answered(text: str, *chunk_ids: str) -> QueryAnswer:
    citations = [
        Citation(marker=i, chunk_id=cid, document_id="d", version_id="v")
        for i, cid in enumerate(chunk_ids, start=1)
    ]
    return QueryAnswer(status="answered", text=text, citations=citations)


async def proxy(case: EvalCase, answer: QueryAnswer, evidence: list[EvidenceChunk]) -> Score:
    (score,) = await GroundednessProxy().evaluate(case, answer, evidence)
    return score


@pytest.mark.asyncio
async def test_an_answer_that_restates_its_citation_is_fully_grounded() -> None:
    score = await proxy(
        ANSWERABLE, answered("Staff receive 25 days of annual leave [1].", "c1"), [LEAVE]
    )
    assert (score.status, score.value) == ("scored", 1.0)


@pytest.mark.asyncio
async def test_an_unsupported_sentence_lowers_the_score() -> None:
    text = "Staff receive 25 days of annual leave [1]. Parking is free on Fridays [1]."
    score = await proxy(ANSWERABLE, answered(text, "c1"), [LEAVE])
    assert score.value == 0.5
    assert "1 of 2" in score.detail


@pytest.mark.asyncio
async def test_only_cited_chunks_count_as_support() -> None:
    text = "Staff receive 25 days of annual leave [1]. Parking is free on Fridays [1]."
    score = await proxy(ANSWERABLE, answered(text, "c1"), [LEAVE, PARKING])
    assert score.value == 0.5
    both = await proxy(ANSWERABLE, answered(text, "c1", "c2"), [LEAVE, PARKING])
    assert both.value == 1.0


@pytest.mark.asyncio
async def test_the_mock_models_wording_scores_zero() -> None:
    mock_text = "Mock answer based on the provided evidence [1]."
    score = await proxy(ANSWERABLE, answered(mock_text, "c1"), [LEAVE])
    assert (score.status, score.value) == ("scored", 0.0)


@pytest.mark.asyncio
async def test_very_short_sentences_are_skipped() -> None:
    text = "Yes [1]. Staff receive 25 days of annual leave [1]."
    score = await proxy(ANSWERABLE, answered(text, "c1"), [LEAVE])
    assert score.value == 1.0
    only_short = await proxy(ANSWERABLE, answered("Yes [1].", "c1"), [LEAVE])
    assert (only_short.status, only_short.value) == ("not_applicable", None)


@pytest.mark.asyncio
async def test_plurals_and_case_do_not_matter() -> None:
    chunk = EvidenceChunk("c1", "handbook", "STAFF receive 25 DAYS of annual leave.")
    score = await proxy(ANSWERABLE, answered("Staff receives 25 day of leaves [1].", "c1"), [chunk])
    assert score.value == 1.0


@pytest.mark.asyncio
async def test_no_score_without_an_answer_to_ground() -> None:
    abstained = QueryAnswer(status="abstained", reason="no_evidence")
    assert (await proxy(ANSWERABLE, abstained, [])).status == "not_applicable"
    other_kind = await proxy(UNANSWERABLE, answered("Staff receive 25 days [1].", "c1"), [LEAVE])
    assert other_kind.status == "not_applicable"


@pytest.mark.asyncio
async def test_the_judge_reports_unavailable_for_answerable_cases() -> None:
    scores = await UnavailableJudge().evaluate(ANSWERABLE, answered("x [1]", "c1"), [LEAVE])
    assert [s.metric for s in scores] == ["faithfulness", "answer_relevance"]
    assert all(s.status == "unavailable" and s.value is None for s in scores)
    assert all("ADR-009" in s.detail for s in scores)


@pytest.mark.asyncio
async def test_the_judge_is_not_applicable_to_other_cases() -> None:
    abstained = QueryAnswer(status="abstained", reason="no_evidence")
    scores = await UnavailableJudge().evaluate(UNANSWERABLE, abstained, [])
    assert all(s.status == "not_applicable" for s in scores)


def test_a_score_has_a_value_exactly_when_it_is_scored() -> None:
    with pytest.raises(ValueError, match="exactly when"):
        Score("m", "scored")
    with pytest.raises(ValueError, match="exactly when"):
        Score("m", "unavailable", 0.5)
    assert Score("m", "scored", 0.0).value == 0.0


def test_neither_evaluator_can_gate_and_both_meet_the_interface() -> None:
    evaluators: list[Evaluator] = [GroundednessProxy(), UnavailableJudge()]
    assert [e.info().gating for e in evaluators] == [False, False]
    assert [e.info().kind for e in evaluators] == ["proxy", "judge"]
    assert evaluators[0].info().fingerprint == "groundedness-proxy@1"
