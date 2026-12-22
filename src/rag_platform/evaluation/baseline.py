"""Approved baseline: the scores a change is compared against.

A baseline is a reviewed record, not a build output. It names who approved it and why, the
dataset it was measured on and the query settings it was measured with. The gate refuses to
compare against a baseline from a different dataset or settings, because the numbers would
not be comparable.

    python -m rag_platform.evaluation.baseline --approved-by NAME --reason "why"
"""

from __future__ import annotations

import argparse
import asyncio
import sys
import tempfile
from collections.abc import Sequence
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from rag_platform.evaluation.dataset import DatasetError, load_dataset
from rag_platform.evaluation.gitinfo import git_state as _git_state
from rag_platform.evaluation.policy import KNOWN_METRICS, GatePolicy, PolicyError, load_policy
from rag_platform.evaluation.report import ABSTAIN_KINDS
from rag_platform.evaluation.results import CaseResult, EvalRun
from rag_platform.evaluation.runner import RunError, run_evaluation


class BaselineError(ValueError):
    """The baseline is missing or invalid."""


class Baseline(BaseModel):
    model_config = ConfigDict(frozen=True)

    baseline_version: str = Field(min_length=1)
    created_at: str = Field(min_length=1)
    approved_by: list[str] = Field(min_length=1)
    reason: str = Field(min_length=10)
    git_sha: str = Field(min_length=1)
    dataset_id: str = Field(min_length=1)
    dataset_version: str = Field(min_length=1)
    dataset_digest: str = Field(min_length=64, max_length=64)
    query_config_hash: str = Field(min_length=64, max_length=64)
    policy_version: str = Field(min_length=1)
    policy_digest: str = Field(min_length=64, max_length=64)
    metrics: dict[str, float] = Field(min_length=1)

    @field_validator("metrics")
    @classmethod
    def _valid_metrics(cls, value: dict[str, float]) -> dict[str, float]:
        unknown = set(value) - KNOWN_METRICS
        if unknown:
            raise ValueError(f"unknown metrics: {sorted(unknown)}")
        if any(not 0.0 <= number <= 1.0 for number in value.values()):
            raise ValueError("metric values must be between 0 and 1")
        return value


def _mean(values: Sequence[float]) -> float | None:
    return sum(values) / len(values) if values else None


def metric_values(results: Sequence[CaseResult]) -> dict[str, float]:
    """One number per metric that has data. A metric with no data is left out, never zero."""
    answerable = [r for r in results if r.kind == "answerable"]
    retrieval = [r.retrieval for r in answerable if r.retrieval is not None]
    must_abstain = [r for r in results if r.kind in ABSTAIN_KINDS]
    scored: dict[str, list[float]] = {}
    for result in results:
        for score in result.scores:
            if score.value is not None:
                scored.setdefault(score.metric, []).append(score.value)
    candidates: dict[str, float | None] = {
        "recall_at_10": _mean([x.recall for x in retrieval]),
        "ndcg_at_10": _mean([x.ndcg for x in retrieval]),
        "mrr": _mean([x.mrr for x in retrieval]),
        "context_precision": _mean([x.context_precision for x in retrieval]),
        "retrieval_precision": _mean([x.retrieval_precision for x in retrieval]),
        "citation_precision": _mean(
            [r.citation_precision for r in answerable if r.citation_precision is not None]
        ),
        "citation_recall": _mean(
            [r.citation_recall for r in answerable if r.citation_recall is not None]
        ),
        "answered_rate": _mean([1.0 if r.status == "answered" else 0.0 for r in answerable]),
        "abstention_rate": _mean([1.0 if r.status == "abstained" else 0.0 for r in must_abstain]),
        "groundedness_proxy": _mean(scored.get("groundedness_proxy", [])),
        "faithfulness": _mean(scored.get("faithfulness", [])),
        "answer_relevance": _mean(scored.get("answer_relevance", [])),
    }
    return {name: round(value, 6) for name, value in candidates.items() if value is not None}


def build_baseline(
    run: EvalRun,
    policy: GatePolicy,
    *,
    version: str,
    approved_by: Sequence[str],
    reason: str,
) -> Baseline:
    manifest = run.manifest
    return Baseline(
        baseline_version=version,
        created_at=manifest.created_at,
        approved_by=list(approved_by),
        reason=reason,
        git_sha=manifest.git_sha,
        dataset_id=manifest.dataset_id,
        dataset_version=manifest.dataset_version,
        dataset_digest=manifest.dataset_digest,
        query_config_hash=manifest.query_config_hash,
        policy_version=policy.policy_version,
        policy_digest=policy.digest(),
        metrics=metric_values(run.results),
    )


def write_baseline(baseline: Baseline, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(baseline.model_dump_json(indent=2) + "\n", encoding="utf-8")


def load_baseline(path: Path) -> Baseline:
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise BaselineError(f"baseline not found: {path}") from None
    try:
        return Baseline.model_validate_json(text)
    except ValidationError as exc:
        details = "; ".join(
            f"{'.'.join(str(part) for part in item['loc'])}: {item['msg']}"
            if item["loc"]
            else str(item["msg"])
            for item in exc.errors()
        )
        raise BaselineError(f"invalid baseline: {details}") from None


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m rag_platform.evaluation.baseline",
        description="Record the current evaluation scores as an approved baseline.",
    )
    parser.add_argument("--dataset", type=Path, default=Path("eval/datasets/golden-v1"))
    parser.add_argument("--policy", type=Path, default=Path("eval/gate-policy.json"))
    parser.add_argument("--out", type=Path, default=Path("eval/baseline.json"))
    parser.add_argument("--baseline-version", default="1.0.0")
    parser.add_argument("--approved-by", action="append", required=True)
    parser.add_argument("--reason", required=True)
    parser.add_argument("--allow-dirty", action="store_true")
    args = parser.parse_args(argv)
    try:
        dataset = load_dataset(args.dataset)
        policy = load_policy(args.policy)
    except (DatasetError, PolicyError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    sha, dirty = _git_state()
    if dirty and not args.allow_dirty:
        print(
            "error: the working tree has uncommitted changes; commit first or pass --allow-dirty",
            file=sys.stderr,
        )
        return 2
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as work:
        try:
            run = asyncio.run(
                run_evaluation(dataset, workdir=Path(work), git_sha=sha, git_dirty=dirty)
            )
        except RunError as exc:
            print(f"evaluation could not run: {exc}", file=sys.stderr)
            return 2
    try:
        baseline = build_baseline(
            run,
            policy,
            version=args.baseline_version,
            approved_by=args.approved_by,
            reason=args.reason,
        )
    except ValidationError as exc:
        print(f"could not build a baseline: {exc.error_count()} invalid fields", file=sys.stderr)
        return 2
    write_baseline(baseline, args.out)
    print(f"baseline {baseline.baseline_version} written to {args.out}")
    for name, value in sorted(baseline.metrics.items()):
        print(f"  {name}: {value:.4f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
