import json
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from rag_platform.evaluation.policy import PolicyError, load_policy

REAL = Path(__file__).resolve().parents[2] / "eval" / "gate-policy.json"


def real() -> dict[str, Any]:
    return json.loads(REAL.read_text(encoding="utf-8"))


def write(tmp_path: Path, data: dict[str, Any]) -> Path:
    path = tmp_path / "policy.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def test_the_real_policy_loads_and_has_the_expected_shape() -> None:
    policy = load_policy(REAL)
    assert policy.policy_version == "1.0.0"
    assert policy.regression_margin == 0.02
    assert {"retrieval_visibility", "citation_validity"} <= set(policy.blocking_checks)
    assert "expected_outcome" not in policy.blocking_checks
    assert set(policy.regression_metrics) <= set(policy.required_metrics)
    assert policy.targets["context_precision"] == 0.75
    assert len(policy.digest()) == 64


def test_the_judge_waiver_covers_judge_metrics_until_its_expiry_date() -> None:
    policy = load_policy(REAL)
    for metric in ("faithfulness", "answer_relevance"):
        assert policy.waiver_for(metric, date(2026, 12, 21)) is not None
        assert policy.waiver_for(metric, date(2027, 3, 31)) is not None
        assert policy.waiver_for(metric, date(2027, 4, 1)) is None
    assert policy.waiver_for("recall_at_10", date(2026, 12, 21)) is None
    assert policy.expired_waivers(date(2026, 12, 21)) == []
    assert [w.id for w in policy.expired_waivers(date(2027, 4, 1))] == ["judge-uncalibrated"]


def test_the_digest_changes_when_a_rule_changes(tmp_path: Path) -> None:
    changed = real()
    changed["regression_margin"] = 0.05
    assert load_policy(REAL).digest() != load_policy(write(tmp_path, changed)).digest()


@pytest.mark.parametrize(
    ("edit", "message"),
    [
        (lambda d: d.update(regression_margin=0.5), "regression_margin"),
        (lambda d: d.update(regression_margin=-0.01), "regression_margin"),
        (lambda d: d["blocking_checks"].append("made_up_check"), "unknown checks"),
        (lambda d: d["blocking_checks"].remove("retrieval_visibility"), "leak checks"),
        (lambda d: d["blocking_checks"].remove("citation_validity"), "leak checks"),
        (lambda d: d["required_metrics"].append("made_up_metric"), "unknown metrics"),
        (lambda d: d["targets"].update(recall_at_10=1.5), "targets must be between"),
        (lambda d: d["required_metrics"].remove("recall_at_10"), "must also be required"),
        (lambda d: d["waivers"][0].update(reason="short"), "reason"),
        (lambda d: d["waivers"][0].update(approved_by=[]), "approved_by"),
        (lambda d: d["waivers"][0].update(expires="not a date"), "expires"),
        (lambda d: d["waivers"][0].update(metrics=["mrr"]), "non-required metrics"),
        (lambda d: d["waivers"].append(dict(d["waivers"][0])), "duplicate waiver ids"),
    ],
)
def test_an_invalid_policy_is_rejected(tmp_path: Path, edit: Any, message: str) -> None:
    data = real()
    edit(data)
    with pytest.raises(PolicyError, match=message):
        load_policy(write(tmp_path, data))


def test_a_missing_or_broken_file_is_reported_clearly(tmp_path: Path) -> None:
    with pytest.raises(PolicyError, match="not found"):
        load_policy(tmp_path / "nope.json")
    broken = tmp_path / "broken.json"
    broken.write_text("{not json", encoding="utf-8")
    with pytest.raises(PolicyError, match="invalid gate policy"):
        load_policy(broken)
