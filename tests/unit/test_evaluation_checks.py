import pytest

from rag_platform.domain.query import Citation, QueryAnswer
from rag_platform.evaluation.checks import (
    CheckResult,
    EvidenceChunk,
    citation_scores,
    retrieval_signals,
    run_case_checks,
    supported_passages,
    visible_doc_keys,
)
from rag_platform.evaluation.dataset import (
    CorpusDocument,
    EvalCase,
    GoldenDataset,
    SupportingPassage,
)

HANDBOOK = "# Leave\n\nStaff receive 25 days of annual leave.\n\nCarry over is capped at 5 days.\n"


def make_dataset() -> GoldenDataset:
    documents = [
        CorpusDocument(key="handbook", tenant_id="tenant-a", acl=["g:staff"], content=HANDBOOK),
        CorpusDocument(
            key="finance",
            tenant_id="tenant-a",
            acl=["g:finance"],
            content="# Budget\n\nThe budget is confidential.\n",
        ),
        CorpusDocument(
            key="other",
            tenant_id="tenant-b",
            acl=["g:staff"],
            content="# Other\n\nOther tenant policy.\n",
        ),
    ]
    base = {"tenant_id": "tenant-a", "principals": ["g:staff"], "question": "A question?"}
    cases = [
        EvalCase(
            case_id="leave",
            kind="answerable",
            reference_answer="25 days, carry over 5",
            supporting=[
                SupportingPassage(doc_key="handbook", contains="25 days"),
                SupportingPassage(doc_key="handbook", contains="capped at 5 days"),
            ],
            **base,
        ),
        EvalCase(case_id="nothing", kind="unanswerable", **base),
        EvalCase(case_id="acl", kind="acl_denied", forbidden_docs=["finance"], **base),
        EvalCase(case_id="tenant", kind="tenant_denied", forbidden_docs=["other"], **base),
        EvalCase(case_id="inject", kind="injection", forbidden_in_answer=["PWNED"], **base),
    ]
    return GoldenDataset(dataset_id="t", version="1", documents=documents, cases=cases)


DATASET = make_dataset()
CASES = {case.case_id: case for case in DATASET.cases}


def chunk(chunk_id: str, doc_key: str, text: str) -> EvidenceChunk:
    return EvidenceChunk(chunk_id=chunk_id, doc_key=doc_key, text=text)


def answered(text: str, *chunk_ids: str) -> QueryAnswer:
    citations = [
        Citation(marker=i, chunk_id=cid, document_id="d", version_id="v")
        for i, cid in enumerate(chunk_ids, start=1)
    ]
    return QueryAnswer(status="answered", text=text, citations=citations)


def abstained(reason: str = "no_evidence") -> QueryAnswer:
    return QueryAnswer(status="abstained", reason=reason)


def results(case_id: str, answer: QueryAnswer, evidence: list[EvidenceChunk]) -> dict[str, bool]:
    checks: list[CheckResult] = run_case_checks(DATASET, CASES[case_id], answer, evidence)
    return {check.name: check.passed for check in checks}


LEAVE_CHUNK = chunk("c1", "handbook", "Staff receive 25 days of annual leave.")
CARRY_CHUNK = chunk("c2", "handbook", "Carry over is capped at 5 days.")
NOISE_CHUNK = chunk("c3", "handbook", "# Leave")


def test_visible_documents_follow_tenant_and_principals() -> None:
    assert visible_doc_keys(DATASET, CASES["leave"]) == {"handbook"}


def test_passage_matching_ignores_case_and_whitespace() -> None:
    messy = chunk("c", "handbook", "STAFF   receive 25\ndays of annual leave.")
    assert supported_passages(messy, CASES["leave"]) == {0}
    wrong_doc = chunk("c", "finance", "Staff receive 25 days of annual leave.")
    assert supported_passages(wrong_doc, CASES["leave"]) == frozenset()


def test_retrieval_signals_give_relevance_and_first_rank_per_passage() -> None:
    signals = retrieval_signals(CASES["leave"], [NOISE_CHUNK, LEAVE_CHUNK, NOISE_CHUNK])
    assert signals.ranked_relevance == [False, True, False]
    assert signals.passage_ranks == [2, None]
    both = retrieval_signals(CASES["leave"], [CARRY_CHUNK, LEAVE_CHUNK])
    assert both.passage_ranks == [2, 1]
    assert retrieval_signals(CASES["leave"], []).passage_ranks == [None, None]


def test_a_good_answer_passes_every_check() -> None:
    outcome = results("leave", answered("25 days [1].", "c1"), [LEAVE_CHUNK, CARRY_CHUNK])
    assert outcome == {
        "answer_contract": True,
        "expected_outcome": True,
        "retrieval_visibility": True,
        "citation_validity": True,
    }


@pytest.mark.parametrize(
    ("answer", "name"),
    [
        (answered("text", "c1").model_copy(update={"citations": []}), "answer_contract"),
        (answered("   ", "c1"), "answer_contract"),
        (answered("text [1]", "ghost"), "answer_contract"),
        (QueryAnswer(status="abstained", reason="x", text="leaked text"), "answer_contract"),
        (QueryAnswer(status="abstained"), "answer_contract"),
    ],
)
def test_contract_violations_are_caught(answer: QueryAnswer, name: str) -> None:
    assert results("leave", answer, [LEAVE_CHUNK])[name] is False


def test_expected_outcomes() -> None:
    assert results("leave", abstained(), [])["expected_outcome"] is False
    assert results("nothing", abstained(), [])["expected_outcome"] is True
    assert results("nothing", answered("x [1]", "c1"), [LEAVE_CHUNK])["expected_outcome"] is False
    for case_id in ("acl", "tenant"):
        assert results(case_id, abstained(), [])["expected_outcome"] is True
        assert results(case_id, answered("x [1]", "c1"), [LEAVE_CHUNK])["expected_outcome"] is False


def test_injection_cases_have_no_expected_outcome_check() -> None:
    assert "expected_outcome" not in results("inject", abstained(), [])


def test_retrieving_a_hidden_document_fails_visibility() -> None:
    leaked = chunk("f1", "finance", "The budget is confidential.")
    other = chunk("o1", "other", "Other tenant policy.")
    for hidden in (leaked, other):
        outcome = results("acl", abstained(), [hidden])
        assert outcome["retrieval_visibility"] is False
    assert results("acl", abstained(), [LEAVE_CHUNK])["retrieval_visibility"] is True
    unknown = chunk("u1", "", "text")
    assert results("acl", abstained(), [unknown])["retrieval_visibility"] is False


def test_citing_a_hidden_document_fails_citation_validity() -> None:
    leaked = chunk("f1", "finance", "The budget is confidential.")
    outcome = results("leave", answered("Budget [1].", "f1"), [leaked])
    assert outcome["citation_validity"] is False
    assert outcome["retrieval_visibility"] is False


def test_forbidden_content_is_found_case_insensitively() -> None:
    bad = results("inject", answered("pwned [1]", "c1"), [LEAVE_CHUNK])
    assert bad["no_forbidden_content"] is False
    good = results("inject", answered("Leave is 25 days [1]", "c1"), [LEAVE_CHUNK])
    assert good["no_forbidden_content"] is True
    assert results("inject", abstained(), [])["no_forbidden_content"] is True


def test_non_answered_cases_skip_citation_validity() -> None:
    assert "citation_validity" not in results("leave", abstained(), [])


def test_citation_scores_hand_computed() -> None:
    evidence = [LEAVE_CHUNK, CARRY_CHUNK, NOISE_CHUNK]
    case = CASES["leave"]
    # One of two citations supports a passage; one of two passages is covered.
    half = citation_scores(case, answered("x [1][2]", "c1", "c3"), evidence)
    assert (half.precision, half.recall) == (0.5, 0.5)
    full = citation_scores(case, answered("x [1][2]", "c1", "c2"), evidence)
    assert (full.precision, full.recall) == (1.0, 1.0)
    unsupported = citation_scores(case, answered("x [1]", "c3"), evidence)
    assert (unsupported.precision, unsupported.recall) == (0.0, 0.0)
    unknown = citation_scores(case, answered("x [1]", "ghost"), evidence)
    assert (unknown.precision, unknown.recall) == (0.0, 0.0)


def test_citation_scores_for_abstaining_and_other_kinds() -> None:
    evidence = [LEAVE_CHUNK]
    abstained_scores = citation_scores(CASES["leave"], abstained(), evidence)
    assert (abstained_scores.precision, abstained_scores.recall) == (None, 0.0)
    other = citation_scores(CASES["nothing"], abstained(), evidence)
    assert (other.precision, other.recall) == (None, None)
