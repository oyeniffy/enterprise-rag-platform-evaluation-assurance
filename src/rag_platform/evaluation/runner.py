"""Runs a golden set through the real application stack and records what happened.

Documents are ingested through the ingestion service and worker, each by an owner who holds
exactly that document's groups, in that document's tenant. Every question is then asked as a
caller with exactly the case's tenant and groups. Nothing here touches the stores directly
except to confirm that every version published.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

from pydantic import SecretStr

from rag_platform import __version__
from rag_platform.bootstrap import Container, build_container
from rag_platform.config import Settings
from rag_platform.domain.documents import VersionState
from rag_platform.domain.identity import Principal
from rag_platform.evaluation.checks import (
    EvidenceChunk,
    citation_scores,
    retrieval_signals,
    run_case_checks,
)
from rag_platform.evaluation.dataset import CorpusDocument, EvalCase, GoldenDataset
from rag_platform.evaluation.evaluators import Evaluator, GroundednessProxy, UnavailableJudge
from rag_platform.evaluation.metrics import (
    context_precision,
    ndcg_at_k,
    recall_at_k,
    reciprocal_rank,
)
from rag_platform.evaluation.results import (
    CaseResult,
    CheckOutcome,
    EvalRun,
    EvaluatorRecord,
    RetrievalOutcome,
    RunManifest,
    ScoreOutcome,
)
from rag_platform.ports.errors import SecretNotFoundError

RETRIEVAL_K = 10
_MAX_JOBS = 10_000
_SECRET = "e" * 48


class RunError(RuntimeError):
    """The run could not be carried out; no scores are produced."""


class _RunSecrets:
    """A throwaway signing key for this process only. It is never written anywhere."""

    async def get(self, name: str) -> SecretStr:
        if name == "DEV_TOKEN_SECRET":
            return SecretStr(_SECRET)
        raise SecretNotFoundError("secret not found")


def _owner(document: CorpusDocument) -> Principal:
    groups: list[str] = []
    for grant in document.acl:
        if not grant.startswith("g:"):
            raise RunError(f"document {document.key}: only group grants are supported")
        groups.append(grant[2:])
    return Principal(
        subject="eval-owner",
        tenant_id=document.tenant_id,
        group_ids=frozenset(groups),
        roles=frozenset({"knowledge_owner"}),
    )


def _asker(case: EvalCase) -> Principal:
    groups: list[str] = []
    for principal in case.principals:
        if not principal.startswith("g:"):
            raise RunError(f"case {case.case_id}: only group principals are supported")
        groups.append(principal[2:])
    return Principal(subject="eval-asker", tenant_id=case.tenant_id, group_ids=frozenset(groups))


async def _ingest_corpus(container: Container, dataset: GoldenDataset) -> dict[str, str]:
    """Returns document_id -> dataset document key, after every version has published."""
    doc_keys: dict[str, str] = {}
    versions: dict[str, tuple[str, str]] = {}
    for document in dataset.documents:
        try:
            submission = await container.ingestion.submit(
                _owner(document),
                source_id=dataset.dataset_id,
                external_key=document.key,
                mime_type=document.mime_type,
                data=document.content.encode("utf-8"),
                acl=document.acl,
            )
        except Exception as exc:
            raise RunError(
                f"could not submit document {document.key}: {type(exc).__name__}"
            ) from exc
        doc_keys[submission.document_id] = document.key
        versions[document.key] = (document.tenant_id, submission.version_id)
    for _ in range(_MAX_JOBS):
        if not await container.worker.run_once():
            break
    else:
        raise RunError("the ingestion queue did not drain")
    for key, (tenant_id, version_id) in versions.items():
        version = await container.metadata_store.get_version(tenant_id, version_id)
        if version.state is not VersionState.PUBLISHED:
            raise RunError(f"document {key} did not publish (state: {version.state.value})")
    return doc_keys


def _retrieval_outcome(
    case: EvalCase, evidence: Sequence[EvidenceChunk], sent: Sequence[EvidenceChunk]
) -> RetrievalOutcome:
    signals = retrieval_signals(case, evidence[:RETRIEVAL_K])
    sent_signals = retrieval_signals(case, sent)
    return RetrievalOutcome(
        k=RETRIEVAL_K,
        recall=recall_at_k(signals.passage_ranks, RETRIEVAL_K),
        mrr=reciprocal_rank(signals.ranked_relevance),
        ndcg=ndcg_at_k(signals.ranked_relevance, len(case.supporting), RETRIEVAL_K),
        retrieval_precision=context_precision(signals.ranked_relevance, RETRIEVAL_K),
        context_precision=context_precision(sent_signals.ranked_relevance, RETRIEVAL_K),
    )


async def _run_case(
    container: Container,
    dataset: GoldenDataset,
    case: EvalCase,
    doc_keys: dict[str, str],
    evaluators: Sequence[Evaluator],
    pool: int,
) -> CaseResult:
    principal = _asker(case)
    candidates = await container.retrieval.retrieve(principal, case.question, pool)
    evidence = [
        EvidenceChunk(
            chunk_id=candidate.chunk_id,
            doc_key=doc_keys.get(candidate.document_id, ""),
            text=candidate.text,
        )
        for candidate in candidates
    ]
    run = await container.query.answer_with_context(principal, case.question)
    answer = run.answer
    sent = [
        EvidenceChunk(
            chunk_id=passage.ranked.candidate.chunk_id,
            doc_key=doc_keys.get(passage.ranked.candidate.document_id, ""),
            text=passage.ranked.candidate.text,
        )
        for passage in run.passages
    ]
    checks = run_case_checks(dataset, case, answer, evidence)
    citations = citation_scores(case, answer, evidence)
    scores: list[ScoreOutcome] = []
    for evaluator in evaluators:
        fingerprint = evaluator.info().fingerprint
        for score in await evaluator.evaluate(case, answer, evidence):
            scores.append(
                ScoreOutcome(
                    metric=score.metric,
                    status=score.status,
                    value=score.value,
                    detail=score.detail,
                    evaluator=fingerprint,
                )
            )
    return CaseResult(
        case_id=case.case_id,
        kind=case.kind,
        difficulty=case.difficulty,
        risk_tags=list(case.risk_tags),
        question=case.question,
        status=answer.status,
        reason=answer.reason,
        answer_text=answer.text,
        cited_chunk_ids=[citation.chunk_id for citation in answer.citations],
        context_chunk_ids=[chunk.chunk_id for chunk in sent],
        checks=[CheckOutcome(name=c.name, passed=c.passed, detail=c.detail) for c in checks],
        retrieval=_retrieval_outcome(case, evidence, sent) if case.supporting else None,
        citation_precision=citations.precision,
        citation_recall=citations.recall,
        scores=scores,
        input_tokens=answer.input_tokens,
        output_tokens=answer.output_tokens,
    )


def _manifest(
    container: Container,
    dataset: GoldenDataset,
    evaluators: Sequence[Evaluator],
    *,
    git_sha: str,
    git_dirty: bool,
    pool: int,
) -> RunManifest:
    settings = container.settings
    query_config: dict[str, float | int] = {
        "query_token_budget": settings.query_token_budget,
        "query_rerank_pool": settings.query_rerank_pool,
        "query_max_passages": settings.query_max_passages,
        "query_min_evidence_score": settings.query_min_evidence_score,
        "query_max_output_tokens": settings.query_max_output_tokens,
    }
    canonical = json.dumps(query_config, sort_keys=True, separators=(",", ":"))
    records = []
    for evaluator in evaluators:
        info = evaluator.info()
        records.append(
            EvaluatorRecord(
                name=info.name,
                version=info.version,
                kind=info.kind,
                gating=info.gating,
                fingerprint=info.fingerprint,
            )
        )
    return RunManifest(
        created_at=datetime.now(UTC).isoformat(timespec="seconds"),
        package_version=__version__,
        git_sha=git_sha,
        git_dirty=git_dirty,
        dataset_id=dataset.dataset_id,
        dataset_version=dataset.version,
        dataset_digest=dataset.digest(),
        pipeline_fingerprint=container.ingestion.fingerprint("text/markdown"),
        embedder_fingerprint=container.embedder.info().fingerprint,
        chat_model=container.chat_model.info(),
        query_config=query_config,
        query_config_hash=hashlib.sha256(canonical.encode()).hexdigest(),
        evaluators=records,
        retrieval_k=RETRIEVAL_K,
        evidence_pool=pool,
    )


async def run_evaluation(
    dataset: GoldenDataset,
    *,
    workdir: Path,
    git_sha: str = "unknown",
    git_dirty: bool = False,
    evaluators: Sequence[Evaluator] | None = None,
) -> EvalRun:
    settings = Settings(
        data_dir=workdir / "data", environment="eval", log_level="WARNING", run_worker=False
    )
    container = await build_container(settings, secrets=_RunSecrets())
    active: list[Evaluator] = (
        list(evaluators) if evaluators is not None else [GroundednessProxy(), UnavailableJudge()]
    )
    doc_keys = await _ingest_corpus(container, dataset)
    pool = max(RETRIEVAL_K, settings.query_rerank_pool)
    results: list[CaseResult] = []
    for case in dataset.cases:
        results.append(await _run_case(container, dataset, case, doc_keys, active, pool))
    manifest = _manifest(
        container, dataset, active, git_sha=git_sha, git_dirty=git_dirty, pool=pool
    )
    return EvalRun(manifest=manifest, results=results)
