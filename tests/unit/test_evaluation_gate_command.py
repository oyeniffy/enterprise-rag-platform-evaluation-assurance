import json
from pathlib import Path

import pytest

from rag_platform.evaluation.__main__ import GATE_JSON, main
from rag_platform.evaluation.report import MARKDOWN_NAME

ROOT = Path(__file__).resolve().parents[2]
GOLDEN = ROOT / "eval" / "datasets" / "golden-v1"
POLICY = ROOT / "eval" / "gate-policy.json"
BASELINE = ROOT / "eval" / "baseline.json"


def run(out: Path, *extra: str) -> int:
    return main(["--dataset", str(GOLDEN), "--out", str(out), "--git-sha", "abc1234", *extra])


def gate_args(baseline: Path = BASELINE, policy: Path = POLICY) -> list[str]:
    return ["--gate", "--policy", str(policy), "--baseline", str(baseline)]


def test_without_the_flag_there_is_no_gate(tmp_path: Path) -> None:
    assert run(tmp_path / "out") == 0
    assert "## Gate" not in (tmp_path / "out" / MARKDOWN_NAME).read_text(encoding="utf-8")
    assert not (tmp_path / "out" / GATE_JSON).exists()


def test_the_committed_baseline_passes_the_gate(tmp_path: Path) -> None:
    out = tmp_path / "out"
    assert run(out, *gate_args()) == 0
    text = (out / MARKDOWN_NAME).read_text(encoding="utf-8")
    assert "**Result: PASS**" in text
    assert text.index("## Gate") < text.index("## Summary")
    payload = json.loads((out / GATE_JSON).read_text(encoding="utf-8"))
    assert payload["passed"] is True
    statuses = {o["rule"]: o["status"] for o in payload["outcomes"]}
    assert statuses["metric:faithfulness"] == "waived"
    assert statuses["target:context_precision"] == "warn"


def test_a_baseline_from_another_dataset_fails_the_gate_but_still_writes_the_report(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    data = json.loads(BASELINE.read_text(encoding="utf-8"))
    data["dataset_digest"] = "0" * 64
    other = tmp_path / "other-baseline.json"
    other.write_text(json.dumps(data), encoding="utf-8")
    out = tmp_path / "out"
    assert run(out, *gate_args(other)) == 1
    assert "**Result: FAIL**" in (out / MARKDOWN_NAME).read_text(encoding="utf-8")
    assert json.loads((out / GATE_JSON).read_text(encoding="utf-8"))["passed"] is False
    assert "FAIL baseline:dataset" in capsys.readouterr().out


def test_a_missing_baseline_fails_closed(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "out"
    assert run(out, *gate_args(tmp_path / "nope.json")) == 2
    assert "gate error" in capsys.readouterr().err
    assert not (out / MARKDOWN_NAME).exists()


def test_an_invalid_policy_fails_closed(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    broken = tmp_path / "policy.json"
    broken.write_text('{"policy_version": "1"}', encoding="utf-8")
    assert run(tmp_path / "out", *gate_args(policy=broken)) == 2
    assert "gate error" in capsys.readouterr().err
