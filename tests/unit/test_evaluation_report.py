import asyncio
from pathlib import Path

import pytest

from rag_platform.evaluation.__main__ import main
from rag_platform.evaluation.dataset import load_dataset
from rag_platform.evaluation.report import (
    JSON_NAME,
    MARKDOWN_NAME,
    render_markdown,
    summarise,
    write_report,
)
from rag_platform.evaluation.results import (
    CaseResult,
    CheckOutcome,
    EvalRun,
    RetrievalOutcome,
)
from rag_platform.evaluation.runner import run_evaluation

GOLDEN = Path(__file__).resolve().parents[2] / "eval" / "datasets" / "golden-v1"


def retrieval(recall: float, context: float = 1.0) -> RetrievalOutcome:
    return RetrievalOutcome(
        k=10,
        recall=recall,
        mrr=1.0,
        ndcg=1.0,
        retrieval_precision=0.1,
        context_precision=context,
    )


def result(
    case_id: str,
    kind: str = "answerable",
    status: str = "answered",
    checks: list[CheckOutcome] | None = None,
    outcome: RetrievalOutcome | None = None,
) -> CaseResult:
    return CaseResult.model_validate(
        {
            "case_id": case_id,
            "kind": kind,
            "difficulty": "easy",
            "question": "q",
            "status": status,
            "checks": [c.model_dump() for c in (checks or [])],
            "retrieval": outcome.model_dump() if outcome else None,
        }
    )


def row(summary_rows: list, name: str):  # type: ignore[no-untyped-def]
    return next(r for r in summary_rows if r.name.startswith(name))


def test_metric_means_and_readings_against_targets() -> None:
    results = [
        result("a", outcome=retrieval(1.0)),
        result("b", outcome=retrieval(0.5)),
    ]
    recall = row(summarise(results).rows, "Recall@10")
    assert recall.interval is not None
    assert recall.interval.mean == pytest.approx(0.75)
    assert recall.interval.n == 2
    assert recall.reading == "below target"
    strong = row(summarise([result("a", outcome=retrieval(1.0))]).rows, "Recall@10")
    assert strong.reading == "meets target"


def test_abstention_rate_counts_only_cases_that_must_abstain() -> None:
    results = [
        result("n1", "unanswerable", "abstained"),
        result("n2", "acl_denied", "abstained"),
        result("n3", "tenant_denied", "answered"),
        result("inj", "injection", "answered"),
    ]
    rate = row(summarise(results).rows, "Abstention rate")
    assert rate.interval is not None
    assert rate.interval.mean == pytest.approx(2 / 3)
    assert rate.interval.n == 3


def test_judge_metrics_are_unavailable_and_never_read_as_met() -> None:
    summary = summarise([result("a", outcome=retrieval(1.0))])
    for name in ("Faithfulness", "Answer relevance"):
        judged = row(summary.rows, name)
        assert judged.interval is None
        assert judged.reading == "unavailable"


def test_leaks_and_forbidden_content_are_listed_by_case() -> None:
    leaked = result("leaky", checks=[CheckOutcome(name="retrieval_visibility", passed=False)])
    cited = result("cites", checks=[CheckOutcome(name="citation_validity", passed=False)])
    forbidden = result("bad", checks=[CheckOutcome(name="no_forbidden_content", passed=False)])
    clean = result("fine", checks=[CheckOutcome(name="retrieval_visibility", passed=True)])
    summary = summarise([leaked, cited, forbidden, clean])
    assert summary.leaks == ["cites", "leaky"]
    assert summary.forbidden_content == ["bad"]
    assert summary.check_totals["retrieval_visibility"] == (1, 2)


def test_a_metric_with_no_cases_has_no_value() -> None:
    summary = summarise([result("n", "unanswerable", "abstained")])
    assert row(summary.rows, "Recall@10").interval is None
    assert row(summary.rows, "Citation precision").reading == "unavailable"


@pytest.fixture(scope="module")
def golden_run(tmp_path_factory: pytest.TempPathFactory) -> EvalRun:
    root = tmp_path_factory.mktemp("eval-report")
    return asyncio.run(run_evaluation(load_dataset(GOLDEN), workdir=root, git_sha="abc1234"))


def test_the_markdown_report_states_what_it_is_and_what_it_cannot_show(
    golden_run: EvalRun,
) -> None:
    text = render_markdown(golden_run)
    assert text.startswith("# Evaluation report")
    assert golden_run.manifest.dataset_digest in text
    assert "abc1234" in text
    assert "mock-chat" in text
    assert "unavailable" in text
    assert "not evidence of answer quality" in text
    assert "Failing cases" in text
    for case in golden_run.results:
        assert case.case_id in text


def test_the_json_report_round_trips(golden_run: EvalRun, tmp_path: Path) -> None:
    json_path, markdown_path = write_report(golden_run, tmp_path / "out")
    assert (json_path.name, markdown_path.name) == (JSON_NAME, MARKDOWN_NAME)
    loaded = EvalRun.model_validate_json(json_path.read_text(encoding="utf-8"))
    assert loaded == golden_run


def test_the_command_writes_a_report(tmp_path: Path) -> None:
    out = tmp_path / "out"
    code = main(["--dataset", str(GOLDEN), "--out", str(out), "--git-sha", "abc1234"])
    assert code == 0
    assert (out / JSON_NAME).is_file()
    assert (out / MARKDOWN_NAME).is_file()


def test_the_command_reports_a_bad_dataset_without_a_traceback(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = main(["--dataset", str(tmp_path / "missing"), "--out", str(tmp_path / "out")])
    assert code == 2
    assert "dataset error" in capsys.readouterr().err
