import asyncio
import json
from pathlib import Path
from typing import Any

import pytest

from rag_platform.evaluation.baseline import (
    Baseline,
    BaselineError,
    build_baseline,
    load_baseline,
    main,
    metric_values,
    write_baseline,
)
from rag_platform.evaluation.dataset import load_dataset
from rag_platform.evaluation.policy import load_policy
from rag_platform.evaluation.report import summarise
from rag_platform.evaluation.results import CaseResult, EvalRun
from rag_platform.evaluation.runner import run_evaluation

ROOT = Path(__file__).resolve().parents[2]
GOLDEN = ROOT / "eval" / "datasets" / "golden-v1"
POLICY = ROOT / "eval" / "gate-policy.json"


def retrieval(recall: float, context: float = 1.0) -> dict[str, Any]:
    return {
        "k": 10,
        "recall": recall,
        "mrr": 1.0,
        "ndcg": 1.0,
        "retrieval_precision": 0.1,
        "context_precision": context,
    }


def result(
    case_id: str,
    kind: str = "answerable",
    status: str = "answered",
    outcome: dict[str, Any] | None = None,
    precision: float | None = None,
    scores: list[dict[str, Any]] | None = None,
) -> CaseResult:
    return CaseResult.model_validate(
        {
            "case_id": case_id,
            "kind": kind,
            "difficulty": "easy",
            "question": "q",
            "status": status,
            "checks": [],
            "retrieval": outcome,
            "citation_precision": precision,
            "citation_recall": precision,
            "scores": scores or [],
        }
    )


def test_metric_values_are_hand_computed_means() -> None:
    results = [
        result("a", outcome=retrieval(1.0, 0.5), precision=1.0),
        result("b", outcome=retrieval(0.5, 1.0), precision=0.5),
        result("n1", "unanswerable", "abstained"),
        result("n2", "acl_denied", "answered"),
        result("inj", "injection", "answered"),
    ]
    values = metric_values(results)
    assert values["recall_at_10"] == pytest.approx(0.75)
    assert values["context_precision"] == pytest.approx(0.75)
    assert values["citation_precision"] == pytest.approx(0.75)
    assert values["answered_rate"] == 1.0
    assert values["abstention_rate"] == pytest.approx(0.5)


def test_a_metric_with_no_data_is_left_out_and_never_zero() -> None:
    unavailable = {
        "metric": "faithfulness",
        "status": "unavailable",
        "value": None,
        "evaluator": "judge-unavailable@1",
    }
    values = metric_values([result("a", outcome=retrieval(1.0), scores=[unavailable])])
    assert "faithfulness" not in values
    assert "answer_relevance" not in values
    assert "abstention_rate" not in values
    assert metric_values([]) == {}


def test_judge_scores_are_included_only_when_they_exist() -> None:
    scored = {
        "metric": "faithfulness",
        "status": "scored",
        "value": 0.9,
        "evaluator": "judge@1",
    }
    values = metric_values([result("a", outcome=retrieval(1.0), scores=[scored])])
    assert values["faithfulness"] == pytest.approx(0.9)


@pytest.fixture(scope="module")
def golden_run(tmp_path_factory: pytest.TempPathFactory) -> EvalRun:
    root = tmp_path_factory.mktemp("baseline")
    return asyncio.run(run_evaluation(load_dataset(GOLDEN), workdir=root, git_sha="abc1234"))


def test_a_baseline_round_trips_and_matches_the_report(golden_run: EvalRun, tmp_path: Path) -> None:
    policy = load_policy(POLICY)
    baseline = build_baseline(
        golden_run, policy, version="1.0.0", approved_by=["reviewer"], reason="first baseline"
    )
    path = tmp_path / "baseline.json"
    write_baseline(baseline, path)
    assert load_baseline(path) == baseline
    assert baseline.dataset_digest == load_dataset(GOLDEN).digest()
    assert baseline.query_config_hash == golden_run.manifest.query_config_hash
    assert baseline.policy_digest == policy.digest()
    rows = {row.name: row for row in summarise(golden_run.results).rows}
    recall = rows["Recall@10"].interval
    assert recall is not None
    assert baseline.metrics["recall_at_10"] == pytest.approx(recall.mean, abs=1e-6)
    assert "faithfulness" not in baseline.metrics


def valid() -> dict[str, Any]:
    return {
        "baseline_version": "1.0.0",
        "created_at": "2026-12-21T00:00:00+00:00",
        "approved_by": ["reviewer"],
        "reason": "first approved baseline",
        "git_sha": "abc1234",
        "dataset_id": "golden-v1",
        "dataset_version": "1.0.0",
        "dataset_digest": "a" * 64,
        "query_config_hash": "b" * 64,
        "policy_version": "1.0.0",
        "policy_digest": "c" * 64,
        "metrics": {"recall_at_10": 1.0},
    }


@pytest.mark.parametrize(
    "edit",
    [
        lambda d: d.update(approved_by=[]),
        lambda d: d.update(reason="short"),
        lambda d: d.update(dataset_digest="abc"),
        lambda d: d.update(metrics={}),
        lambda d: d.update(metrics={"made_up": 0.5}),
        lambda d: d.update(metrics={"recall_at_10": 1.5}),
    ],
)
def test_an_invalid_baseline_is_rejected(edit: Any, tmp_path: Path) -> None:
    data = valid()
    edit(data)
    path = tmp_path / "baseline.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(BaselineError, match="invalid baseline"):
        load_baseline(path)
    assert Baseline.model_validate(valid()).metrics == {"recall_at_10": 1.0}


def test_a_missing_baseline_is_reported_clearly(tmp_path: Path) -> None:
    with pytest.raises(BaselineError, match="not found"):
        load_baseline(tmp_path / "nope.json")


def test_the_command_writes_an_approved_baseline(tmp_path: Path) -> None:
    out = tmp_path / "baseline.json"
    code = main(
        [
            "--dataset",
            str(GOLDEN),
            "--policy",
            str(POLICY),
            "--out",
            str(out),
            "--approved-by",
            "reviewer",
            "--reason",
            "first approved baseline",
            "--allow-dirty",
        ]
    )
    assert code == 0
    baseline = load_baseline(out)
    assert baseline.approved_by == ["reviewer"]
    assert baseline.reason == "first approved baseline"
    assert baseline.metrics["answered_rate"] == 1.0


def test_the_command_refuses_a_dirty_working_tree(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr("rag_platform.evaluation.baseline._git_state", lambda: ("abc1234", True))
    out = tmp_path / "baseline.json"
    code = main(["--out", str(out), "--approved-by", "reviewer", "--reason", "first baseline"])
    assert code == 2
    assert "uncommitted changes" in capsys.readouterr().err
    assert not out.exists()


def test_the_command_needs_an_approver_and_a_reason(tmp_path: Path) -> None:
    with pytest.raises(SystemExit) as raised:
        main(["--out", str(tmp_path / "b.json"), "--reason", "first baseline"])
    assert raised.value.code == 2


def test_the_command_reports_a_bad_dataset(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = main(
        [
            "--dataset",
            str(tmp_path / "missing"),
            "--out",
            str(tmp_path / "b.json"),
            "--approved-by",
            "reviewer",
            "--reason",
            "first baseline",
        ]
    )
    assert code == 2
    assert "error:" in capsys.readouterr().err
