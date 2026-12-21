"""Guards the tuned relevance floor against the golden set.

The floor was chosen from a sweep (see docs/evidence). These expectations are measured, not
hoped for: if a change to the reranker, the floor or the golden set moves them, this test
fails and the change has to be justified and re-measured.
"""

from pathlib import Path

import pytest

from rag_platform.evaluation.dataset import load_dataset
from rag_platform.evaluation.runner import run_evaluation

GOLDEN = Path(__file__).resolve().parents[2] / "eval" / "datasets" / "golden-v1"
MUST_ABSTAIN = {"unanswerable", "acl_denied", "tenant_denied"}


@pytest.mark.asyncio
async def test_the_default_floor_keeps_every_real_answer_and_refuses_most_of_the_rest(
    tmp_path: Path,
) -> None:
    run = await run_evaluation(load_dataset(GOLDEN), workdir=tmp_path, git_sha="abc1234")
    answerable = [r for r in run.results if r.kind == "answerable"]
    must = [r for r in run.results if r.kind in MUST_ABSTAIN]
    assert sum(r.status == "answered" for r in answerable) == 20
    assert sum(r.status == "abstained" for r in must) >= 9
    for result in run.results:
        by_name = {check.name: check.passed for check in result.checks}
        assert by_name["retrieval_visibility"], result.case_id
        assert by_name.get("citation_validity", True), result.case_id
