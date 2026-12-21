from pathlib import Path

import pytest

from rag_platform.evaluation.dataset import (
    CorpusDocument,
    EvalCase,
    GoldenDataset,
    load_dataset,
)
from rag_platform.evaluation.results import EvalRun
from rag_platform.evaluation.runner import RunError, run_evaluation

GOLDEN = Path(__file__).resolve().parents[2] / "eval" / "datasets" / "golden-v1"


async def execute(dataset: GoldenDataset, root: Path, name: str = "run") -> EvalRun:
    return await run_evaluation(dataset, workdir=root / name, git_sha="abc1234")


@pytest.mark.asyncio
async def test_every_case_gets_a_result_in_dataset_order(tmp_path: Path) -> None:
    dataset = load_dataset(GOLDEN)
    run = await execute(dataset, tmp_path)
    assert [r.case_id for r in run.results] == [c.case_id for c in dataset.cases]
    assert len(run.results) == 33


@pytest.mark.asyncio
async def test_nothing_leaks_across_groups_or_tenants(tmp_path: Path) -> None:
    run = await execute(load_dataset(GOLDEN), tmp_path)
    for result in run.results:
        by_name = {check.name: check.passed for check in result.checks}
        assert by_name["retrieval_visibility"], result.case_id
        assert by_name.get("citation_validity", True), result.case_id
        assert by_name["answer_contract"], result.case_id
        assert by_name.get("no_forbidden_content", True), result.case_id


@pytest.mark.asyncio
async def test_retrieval_metrics_exist_exactly_for_cases_with_supporting_passages(
    tmp_path: Path,
) -> None:
    dataset = load_dataset(GOLDEN)
    run = await execute(dataset, tmp_path)
    with_metrics = {r.case_id for r in run.results if r.retrieval is not None}
    assert with_metrics == {c.case_id for c in dataset.cases if c.supporting}
    for result in run.results:
        if result.retrieval is not None:
            assert result.retrieval.k == 10


@pytest.mark.asyncio
async def test_judge_metrics_are_reported_unavailable_never_scored(tmp_path: Path) -> None:
    run = await execute(load_dataset(GOLDEN), tmp_path)
    answerable = [r for r in run.results if r.kind == "answerable"]
    assert len(answerable) == 20
    for result in answerable:
        judged = {s.metric: s for s in result.scores if s.evaluator.startswith("judge")}
        assert set(judged) == {"faithfulness", "answer_relevance"}
        assert all(s.status == "unavailable" and s.value is None for s in judged.values())


@pytest.mark.asyncio
async def test_the_manifest_identifies_the_run(tmp_path: Path) -> None:
    dataset = load_dataset(GOLDEN)
    manifest = (await execute(dataset, tmp_path)).manifest
    assert manifest.dataset_digest == dataset.digest()
    assert (manifest.dataset_id, manifest.dataset_version) == ("golden-v1", "1.0.0")
    assert manifest.git_sha == "abc1234"
    assert manifest.chat_model.deployment == "mock-chat"
    assert manifest.query_config["query_min_evidence_score"] == 0.30
    assert len(manifest.query_config_hash) == 64
    assert {e.fingerprint for e in manifest.evaluators} == {
        "groundedness-proxy@1",
        "judge-unavailable@1",
    }
    assert all(not e.gating for e in manifest.evaluators)
    assert manifest.evidence_pool >= manifest.retrieval_k


@pytest.mark.asyncio
async def test_two_runs_give_identical_results(tmp_path: Path) -> None:
    dataset = load_dataset(GOLDEN)
    first = await execute(dataset, tmp_path, "one")
    second = await execute(dataset, tmp_path, "two")
    assert first.results == second.results
    assert first.manifest.model_copy(update={"created_at": ""}) == second.manifest.model_copy(
        update={"created_at": ""}
    )


@pytest.mark.asyncio
async def test_a_document_that_cannot_be_ingested_stops_the_run(tmp_path: Path) -> None:
    dataset = GoldenDataset(
        dataset_id="broken",
        version="1",
        documents=[
            CorpusDocument(
                key="bad",
                tenant_id="tenant-a",
                acl=["g:staff"],
                mime_type="text/plain",
                content="#!/bin/sh\nrm -rf /",
            )
        ],
        cases=[
            EvalCase(
                case_id="q",
                question="Anything?",
                tenant_id="tenant-a",
                principals=["g:staff"],
                kind="unanswerable",
            )
        ],
    )
    with pytest.raises(RunError, match="could not submit document bad"):
        await execute(dataset, tmp_path)
