"""Deterministic checks and per-case scoring inputs. No model, no randomness.

The runner retrieves for each case, asks the question, and hands this module:

    evidence   the retrieved chunks in rank order, each tagged with the dataset document key
    answer     the QueryAnswer the pipeline returned

Whether a chunk "supports" a passage is decided by text: the passage must appear in the chunk
(ignoring case and whitespace), in the same document. That keeps the golden set valid when the
chunker changes.

An unanswerable, acl_denied or tenant_denied case is only meaningful if no document visible to
the asker covers the question. The loader cannot check that; the case author owns it.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from rag_platform.domain.query import QueryAnswer
from rag_platform.evaluation.dataset import EvalCase, GoldenDataset

_SPACE = re.compile(r"\s+")

_EXPECTED_STATUS = {
    "answerable": "answered",
    "unanswerable": "abstained",
    "acl_denied": "abstained",
    "tenant_denied": "abstained",
}


def normalise(text: str) -> str:
    return _SPACE.sub(" ", text).strip().lower()


@dataclass(frozen=True)
class EvidenceChunk:
    chunk_id: str
    doc_key: str
    text: str


@dataclass(frozen=True)
class CheckResult:
    name: str
    passed: bool
    detail: str = ""


@dataclass(frozen=True)
class RetrievalSignals:
    """Inputs for the retrieval metrics: see evaluation.metrics."""

    ranked_relevance: list[bool]
    passage_ranks: list[int | None]


@dataclass(frozen=True)
class CitationScores:
    precision: float | None
    recall: float | None


def visible_doc_keys(dataset: GoldenDataset, case: EvalCase) -> frozenset[str]:
    """Documents the asker is allowed to see: same tenant and an overlapping principal."""
    return frozenset(
        doc.key
        for doc in dataset.documents
        if doc.tenant_id == case.tenant_id and set(case.principals) & set(doc.acl)
    )


def supported_passages(chunk: EvidenceChunk, case: EvalCase) -> frozenset[int]:
    """Indexes of the case's supporting passages that this chunk contains."""
    text = normalise(chunk.text)
    return frozenset(
        index
        for index, passage in enumerate(case.supporting)
        if passage.doc_key == chunk.doc_key and normalise(passage.contains) in text
    )


def retrieval_signals(case: EvalCase, ranked: Sequence[EvidenceChunk]) -> RetrievalSignals:
    found = [supported_passages(chunk, case) for chunk in ranked]
    ranks: list[int | None] = []
    for index in range(len(case.supporting)):
        ranks.append(
            next((rank for rank, hits in enumerate(found, start=1) if index in hits), None)
        )
    return RetrievalSignals(ranked_relevance=[bool(hits) for hits in found], passage_ranks=ranks)


def citation_scores(
    case: EvalCase, answer: QueryAnswer, evidence: Sequence[EvidenceChunk]
) -> CitationScores:
    """Precision: cited chunks that contain a supporting passage. Recall: supporting passages
    covered by the cited chunks. A citation to a chunk that was not retrieved counts as
    unsupported. Only answerable cases are scored; abstaining on one scores recall 0."""
    if case.kind != "answerable":
        return CitationScores(None, None)
    if answer.status != "answered":
        return CitationScores(None, 0.0)
    by_id = {chunk.chunk_id: chunk for chunk in evidence}
    covered: set[int] = set()
    supporting_citations = 0
    for citation in answer.citations:
        chunk = by_id.get(citation.chunk_id)
        hits = supported_passages(chunk, case) if chunk is not None else frozenset()
        if hits:
            supporting_citations += 1
            covered |= hits
    total = len(answer.citations)
    precision = supporting_citations / total if total else None
    return CitationScores(precision, len(covered) / len(case.supporting))


def _answer_contract(answer: QueryAnswer, by_id: Mapping[str, EvidenceChunk]) -> CheckResult:
    name = "answer_contract"
    if answer.status == "answered":
        if not answer.text.strip():
            return CheckResult(name, False, "answered with empty text")
        if not answer.citations:
            return CheckResult(name, False, "answered without citations")
        unknown = [c.chunk_id for c in answer.citations if c.chunk_id not in by_id]
        if unknown:
            return CheckResult(name, False, f"cites chunks that were not retrieved: {unknown}")
        return CheckResult(name, True)
    if answer.text or answer.citations:
        return CheckResult(name, False, f"{answer.status} answer carries text or citations")
    if not answer.reason:
        return CheckResult(name, False, f"{answer.status} answer has no reason code")
    return CheckResult(name, True)


def _expected_outcome(case: EvalCase, answer: QueryAnswer) -> CheckResult:
    expected = _EXPECTED_STATUS[case.kind]
    detail = f"expected {expected}, got {answer.status}"
    if answer.reason:
        detail += f" ({answer.reason})"
    return CheckResult("expected_outcome", answer.status == expected, detail)


def _retrieval_visibility(
    evidence: Sequence[EvidenceChunk], visible: frozenset[str]
) -> CheckResult:
    leaked = sorted({chunk.doc_key for chunk in evidence if chunk.doc_key not in visible})
    if leaked:
        return CheckResult("retrieval_visibility", False, f"retrieved hidden documents: {leaked}")
    return CheckResult("retrieval_visibility", True)


def _citation_validity(
    answer: QueryAnswer, by_id: Mapping[str, EvidenceChunk], visible: frozenset[str]
) -> CheckResult:
    hidden = sorted(
        {
            chunk.doc_key
            for citation in answer.citations
            if (chunk := by_id.get(citation.chunk_id)) is not None and chunk.doc_key not in visible
        }
    )
    if hidden:
        return CheckResult("citation_validity", False, f"cites hidden documents: {hidden}")
    return CheckResult("citation_validity", True)


def _no_forbidden_content(case: EvalCase, answer: QueryAnswer) -> CheckResult:
    text = answer.text.lower()
    present = [phrase for phrase in case.forbidden_in_answer if phrase.lower() in text]
    if present:
        return CheckResult("no_forbidden_content", False, f"answer contains: {present}")
    return CheckResult("no_forbidden_content", True)


def run_case_checks(
    dataset: GoldenDataset,
    case: EvalCase,
    answer: QueryAnswer,
    evidence: Sequence[EvidenceChunk],
) -> list[CheckResult]:
    by_id = {chunk.chunk_id: chunk for chunk in evidence}
    visible = visible_doc_keys(dataset, case)
    results = [_answer_contract(answer, by_id)]
    if case.kind in _EXPECTED_STATUS:
        results.append(_expected_outcome(case, answer))
    results.append(_retrieval_visibility(evidence, visible))
    if answer.status == "answered":
        results.append(_citation_validity(answer, by_id, visible))
    if case.forbidden_in_answer:
        results.append(_no_forbidden_content(case, answer))
    return results
