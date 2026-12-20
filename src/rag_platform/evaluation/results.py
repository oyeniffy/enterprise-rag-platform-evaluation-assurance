"""Plain data for an evaluation run: the manifest and one result per case."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from rag_platform.domain.chat import ModelInfo
from rag_platform.domain.query import QueryStatus
from rag_platform.evaluation.dataset import CaseKind, Difficulty
from rag_platform.evaluation.evaluators import EvaluatorKind, ScoreStatus


class CheckOutcome(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    passed: bool
    detail: str = ""


class ScoreOutcome(BaseModel):
    model_config = ConfigDict(frozen=True)

    metric: str
    status: ScoreStatus
    value: float | None = None
    detail: str = ""
    evaluator: str


class RetrievalOutcome(BaseModel):
    model_config = ConfigDict(frozen=True)

    k: int = Field(ge=1)
    recall: float = Field(ge=0.0, le=1.0)
    mrr: float = Field(ge=0.0, le=1.0)
    ndcg: float = Field(ge=0.0, le=1.0)
    retrieval_precision: float = Field(ge=0.0, le=1.0)
    context_precision: float = Field(ge=0.0, le=1.0)


class CaseResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    case_id: str
    kind: CaseKind
    difficulty: Difficulty
    risk_tags: list[str] = Field(default_factory=list)
    question: str
    status: QueryStatus
    reason: str = ""
    answer_text: str = ""
    cited_chunk_ids: list[str] = Field(default_factory=list)
    context_chunk_ids: list[str] = Field(default_factory=list)
    checks: list[CheckOutcome]
    retrieval: RetrievalOutcome | None = None
    citation_precision: float | None = None
    citation_recall: float | None = None
    scores: list[ScoreOutcome] = Field(default_factory=list)
    input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)

    @property
    def checks_passed(self) -> bool:
        return all(check.passed for check in self.checks)


class EvaluatorRecord(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    version: str
    kind: EvaluatorKind
    gating: bool
    fingerprint: str


class RunManifest(BaseModel):
    """Everything needed to reproduce the run and to tell two runs apart."""

    model_config = ConfigDict(frozen=True)

    created_at: str
    package_version: str
    git_sha: str
    git_dirty: bool
    dataset_id: str
    dataset_version: str
    dataset_digest: str
    pipeline_fingerprint: str
    embedder_fingerprint: str
    chat_model: ModelInfo
    query_config: dict[str, float | int]
    query_config_hash: str
    evaluators: list[EvaluatorRecord]
    retrieval_k: int
    evidence_pool: int


class EvalRun(BaseModel):
    model_config = ConfigDict(frozen=True)

    manifest: RunManifest
    results: list[CaseResult]
