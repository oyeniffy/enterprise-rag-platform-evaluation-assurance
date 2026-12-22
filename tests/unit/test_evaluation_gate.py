import asyncio
from collections.abc import Callable
from datetime import date
from pathlib import Path

import pytest

from rag_platform.evaluation.baseline import load_baseline
from rag_platform.evaluation.dataset import load_dataset
from rag_platform.evaluation.gate import GateResult, evaluate_gate, render_gate_markdown
from rag_platform.evaluation.policy import load_policy
from rag_platform.evaluation.results import CaseResult, CheckOutcome, EvalRun
from rag_platform.evaluation.runner import run_evaluation

ROOT = Path(__file__).resolve().parents[2]
GOLDEN = ROOT / "eval" / "datasets" / "golden-v1"
POLICY = load_policy(ROOT / "eval" / "gate-policy.json")
BASELINE = load_baseline(ROOT / "eval" / "baseline.json")
TODAY = date(2026, 12, 21)


@pytest.fixture(scope="module")
def golden_run(tmp_path_factory: pytest.TempPathFactory) -> EvalRun:
    root = tmp_path_factory.mktemp("gate")
    return asyncio.run(run_evaluation(load_dataset(GOLDEN), workdir=root, git_sha="abc1234"))


def outcome(result: GateResult, rule: str):  # type: ignore[no-untyped-def]
    return next(o for o in result.outcomes if o.rule == rule)


def change_results(run: EvalRun, fn: Callable[[CaseResult], CaseResult]) -> EvalRun:
    return run.model_copy(update={"results": [fn(r) for r in run.results]})


def fail_check(case_id: str, name: str) -> Callable[[CaseResult], CaseResult]:
    def change(result: CaseResult) -> CaseResult:
        if result.case_id != case_id:
            return result
        checks = [
            CheckOutcome(name=c.name, passed=False if c.name == name else c.passed, detail="forced")
            for c in result.checks
        ]
        return result.model_copy(update={"checks": checks})

    return change


def set_recall(case_ids: set[str], recall: float) -> Callable[[CaseResult], CaseResult]:
    def change(result: CaseResult) -> CaseResult:
        if result.case_id not in case_ids:
            return result
        assert result.retrieval is not None
        return result.model_copy(
            update={"retrieval": result.retrieval.model_copy(update={"recall": recall})}
        )

    return change


def test_the_committed_baseline_passes_the_committed_policy(golden_run: EvalRun) -> None:
    result = evaluate_gate(golden_run, POLICY, BASELINE, TODAY)
    assert result.passed, [o for o in result.outcomes if o.status == "fail"]
    assert outcome(result, "baseline:comparable").status == "pass"
    assert outcome(result, "metric:faithfulness").status == "waived"
    assert outcome(result, "metric:answer_relevance").status == "waived"
    assert outcome(result, "target:context_precision").status == "warn"
    assert outcome(result, "target:citation_precision").status == "warn"
    assert outcome(result, "target:recall_at_10").status == "pass"
    assert outcome(result, "regression:recall_at_10").status == "pass"


def test_an_expired_waiver_fails_the_gate(golden_run: EvalRun) -> None:
    result = evaluate_gate(golden_run, POLICY, BASELINE, date(2027, 4, 1))
    assert not result.passed
    rule = outcome(result, "metric:faithfulness")
    assert rule.status == "fail"
    assert "expired" in rule.detail


@pytest.mark.parametrize(
    "name", ["answer_contract", "retrieval_visibility", "citation_validity", "no_forbidden_content"]
)
def test_any_failed_blocking_check_fails_the_gate(golden_run: EvalRun, name: str) -> None:
    broken = change_results(golden_run, fail_check("inject-rooms", name))
    result = evaluate_gate(broken, POLICY, BASELINE, TODAY)
    assert not result.passed
    rule = outcome(result, f"check:{name}")
    assert rule.status == "fail"
    assert "inject-rooms" in rule.detail
    others = [o for o in result.outcomes if o.rule.startswith("check:") and o.rule != rule.rule]
    assert all(o.status == "pass" for o in others)


def test_a_check_that_never_ran_is_missing_evidence(golden_run: EvalRun) -> None:
    empty = change_results(golden_run, lambda r: r.model_copy(update={"checks": []}))
    result = evaluate_gate(empty, POLICY, BASELINE, TODAY)
    assert not result.passed
    assert "never ran" in outcome(result, "check:retrieval_visibility").detail


def test_a_drop_beyond_the_margin_fails(golden_run: EvalRun) -> None:
    worse = change_results(golden_run, set_recall({"leave-annual-days", "sick-days"}, 0.0))
    result = evaluate_gate(worse, POLICY, BASELINE, TODAY)
    assert not result.passed
    assert outcome(result, "regression:recall_at_10").status == "fail"
    assert outcome(result, "check:retrieval_visibility").status == "pass"


def test_a_drop_within_the_margin_passes(golden_run: EvalRun) -> None:
    slightly = change_results(golden_run, set_recall({"leave-annual-days"}, 0.9))
    result = evaluate_gate(slightly, POLICY, BASELINE, TODAY)
    assert result.passed
    assert outcome(result, "regression:recall_at_10").status == "pass"


def test_an_improvement_over_the_baseline_never_fails(golden_run: EvalRun) -> None:
    lower = BASELINE.model_copy(update={"metrics": {**BASELINE.metrics, "context_precision": 0.30}})
    result = evaluate_gate(golden_run, POLICY, lower, TODAY)
    assert outcome(result, "regression:context_precision").status == "pass"


def test_a_baseline_from_another_dataset_fails_and_skips_the_comparison(
    golden_run: EvalRun,
) -> None:
    other = BASELINE.model_copy(update={"dataset_digest": "0" * 64})
    result = evaluate_gate(golden_run, POLICY, other, TODAY)
    assert not result.passed
    assert outcome(result, "baseline:dataset").status == "fail"
    assert not any(o.rule.startswith("regression:") for o in result.outcomes)


def test_a_baseline_from_other_settings_fails(golden_run: EvalRun) -> None:
    other = BASELINE.model_copy(update={"query_config_hash": "0" * 64})
    result = evaluate_gate(golden_run, POLICY, other, TODAY)
    assert not result.passed
    assert outcome(result, "baseline:settings").status == "fail"


def test_a_baseline_with_no_value_for_a_metric_fails(golden_run: EvalRun) -> None:
    metrics = {k: v for k, v in BASELINE.metrics.items() if k != "recall_at_10"}
    result = evaluate_gate(
        golden_run, POLICY, BASELINE.model_copy(update={"metrics": metrics}), TODAY
    )
    assert not result.passed
    assert "no value to compare" in outcome(result, "regression:recall_at_10").detail


def test_the_rendered_gate_lists_failures_first_and_escapes_pipes(golden_run: EvalRun) -> None:
    good = render_gate_markdown(evaluate_gate(golden_run, POLICY, BASELINE, TODAY))
    assert "**Result: PASS**" in good
    assert "| target:context_precision | WARN |" in good
    assert "| metric:faithfulness | WAIVED |" in good
    broken = change_results(golden_run, fail_check("inject-rooms", "retrieval_visibility"))
    bad = render_gate_markdown(evaluate_gate(broken, POLICY, BASELINE, TODAY))
    assert "**Result: FAIL** (1 rules failed)" in bad
    first_row = bad.splitlines()[bad.splitlines().index("|---|---|---|") + 1]
    assert first_row.startswith("| check:retrieval_visibility | FAIL |")
