"""Evaluators behind one interface.

Deterministic checks live in `checks.py` and never depend on a model. This module holds the
scoring that would normally need a model:

* `GroundednessProxy` is a cheap lexical estimate of how much of an answer's wording is found
  in the passages it cites. It is a proxy, it never gates, and it says nothing about meaning.
* `UnavailableJudge` stands in for the calibrated model judge. Until a judge has been
  calibrated (ADR-009: 300 human-labelled cases, kappa >= 0.70) its metrics are reported as
  unavailable. A gate must treat unavailable as a failure, never as a pass.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal, Protocol

from rag_platform.domain.query import QueryAnswer
from rag_platform.evaluation.checks import EvidenceChunk
from rag_platform.evaluation.dataset import EvalCase

ScoreStatus = Literal["scored", "not_applicable", "unavailable"]
EvaluatorKind = Literal["proxy", "judge"]

SUPPORT_THRESHOLD = 0.6
MIN_CONTENT_TERMS = 2

_WORD = re.compile(r"\w+")
_MARKERS = re.compile(r"\s*\[\d+(?:\s*,\s*\d+)*\]")
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")
_STOPWORDS = frozenset(
    {
        "a", "an", "and", "are", "as", "at", "be", "by", "can", "do", "does", "for", "from",
        "has", "have", "how", "i", "in", "is", "it", "of", "on", "or", "our", "so", "that",
        "the", "their", "there", "this", "to", "was", "we", "what", "when", "where", "which",
        "who", "why", "will", "with", "you", "your",
    }
)  # fmt: skip


@dataclass(frozen=True)
class EvaluatorInfo:
    name: str
    version: str
    kind: EvaluatorKind
    gating: bool

    @property
    def fingerprint(self) -> str:
        return f"{self.name}@{self.version}"


@dataclass(frozen=True)
class Score:
    metric: str
    status: ScoreStatus
    value: float | None = None
    detail: str = ""

    def __post_init__(self) -> None:
        if (self.status == "scored") != (self.value is not None):
            raise ValueError("a score has a value exactly when its status is scored")


class Evaluator(Protocol):
    def info(self) -> EvaluatorInfo: ...

    async def evaluate(
        self, case: EvalCase, answer: QueryAnswer, evidence: Sequence[EvidenceChunk]
    ) -> list[Score]: ...


def _terms(text: str) -> frozenset[str]:
    words = (word.lower() for word in _WORD.findall(text))
    stems = (word[:-1] if len(word) > 3 and word.endswith("s") else word for word in words)
    return frozenset(stem for stem in stems if stem not in _STOPWORDS and len(stem) > 1)


def _sentences(text: str) -> list[str]:
    stripped = _MARKERS.sub("", text)
    return [part.strip() for part in _SENTENCE_END.split(stripped) if part.strip()]


class GroundednessProxy:
    metric = "groundedness_proxy"

    def info(self) -> EvaluatorInfo:
        return EvaluatorInfo(name="groundedness-proxy", version="1", kind="proxy", gating=False)

    async def evaluate(
        self, case: EvalCase, answer: QueryAnswer, evidence: Sequence[EvidenceChunk]
    ) -> list[Score]:
        if case.kind != "answerable" or answer.status != "answered":
            return [Score(self.metric, "not_applicable", detail="no answer to ground")]
        cited = {citation.chunk_id for citation in answer.citations}
        support: set[str] = set()
        for chunk in evidence:
            if chunk.chunk_id in cited:
                support |= _terms(chunk.text)
        sentences = [s for s in _sentences(answer.text) if len(_terms(s)) >= MIN_CONTENT_TERMS]
        if not sentences:
            return [Score(self.metric, "not_applicable", detail="no sentence with enough words")]
        supported = sum(
            1
            for sentence in sentences
            if len(_terms(sentence) & support) / len(_terms(sentence)) >= SUPPORT_THRESHOLD
        )
        return [
            Score(
                self.metric,
                "scored",
                supported / len(sentences),
                f"{supported} of {len(sentences)} sentences supported by the cited passages",
            )
        ]


class UnavailableJudge:
    metrics = ("faithfulness", "answer_relevance")
    reason = (
        "no calibrated judge is configured; ADR-009 requires 300 human-labelled cases "
        "and Cohen's kappa >= 0.70 before a judge score can gate"
    )

    def info(self) -> EvaluatorInfo:
        return EvaluatorInfo(name="judge-unavailable", version="1", kind="judge", gating=False)

    async def evaluate(
        self, case: EvalCase, answer: QueryAnswer, evidence: Sequence[EvidenceChunk]
    ) -> list[Score]:
        if case.kind != "answerable":
            return [Score(metric, "not_applicable") for metric in self.metrics]
        return [Score(metric, "unavailable", detail=self.reason) for metric in self.metrics]
