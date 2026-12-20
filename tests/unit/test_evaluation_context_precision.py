from pathlib import Path

import pytest

from rag_platform.evaluation.dataset import load_dataset
from rag_platform.evaluation.runner import run_evaluation

GOLDEN = Path(__file__).resolve().parents[2] / "eval" / "datasets" / "golden-v1"


@pytest.mark.asyncio
async def test_context_precision_is_measured_on_what_the_model_received(tmp_path: Path) -> None:
    dataset = load_dataset(GOLDEN)
    run = await run_evaluation(dataset, workdir=tmp_path / "run", git_sha="abc1234")
    max_passages = run.manifest.query_config["query_max_passages"]
    for result in run.results:
        assert len(result.context_chunk_ids) <= max_passages, result.case_id
        assert set(result.cited_chunk_ids) <= set(result.context_chunk_ids), result.case_id
        if result.reason in {"no_evidence", "context_budget"}:
            assert result.context_chunk_ids == [], result.case_id
        if result.status == "answered":
            assert result.context_chunk_ids, result.case_id
        if result.retrieval is not None:
            assert 0.0 <= result.retrieval.context_precision <= 1.0
            assert 0.0 <= result.retrieval.retrieval_precision <= 1.0
            if not result.context_chunk_ids:
                assert result.retrieval.context_precision == 0.0, result.case_id
