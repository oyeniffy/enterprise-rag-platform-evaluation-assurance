"""Command line: python -m rag_platform.evaluation

Runs a golden set through the local stack and writes a JSON and a Markdown report. With --gate
it also judges the run against the gate policy and the approved baseline.
Exit code: 0 the report was written (and the gate passed), 1 the gate failed or, with
--strict, a deterministic check failed, 2 the run or the gate could not be carried out.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import tempfile
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

from rag_platform.evaluation.baseline import BaselineError, load_baseline
from rag_platform.evaluation.dataset import DatasetError, load_dataset
from rag_platform.evaluation.gate import GateResult, evaluate_gate, render_gate_markdown
from rag_platform.evaluation.gitinfo import git_state
from rag_platform.evaluation.policy import PolicyError, load_policy
from rag_platform.evaluation.report import write_report
from rag_platform.evaluation.runner import RunError, run_evaluation

GATE_JSON = "gate-result.json"
_SUMMARY_HEADING = "## Summary\n"


def _write_gate(result: GateResult, out_dir: Path, markdown_path: Path) -> None:
    section = render_gate_markdown(result) + "\n"
    text = markdown_path.read_text(encoding="utf-8")
    if text.count(_SUMMARY_HEADING) == 1:
        text = text.replace(_SUMMARY_HEADING, section + _SUMMARY_HEADING)
    else:
        text += "\n" + section
    markdown_path.write_text(text, encoding="utf-8")
    payload = {
        "passed": result.passed,
        "policy_version": result.policy_version,
        "baseline_version": result.baseline_version,
        "evaluated_on": result.evaluated_on.isoformat(),
        "outcomes": [
            {"rule": o.rule, "status": o.status, "detail": o.detail} for o in result.outcomes
        ],
    }
    (out_dir / GATE_JSON).write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m rag_platform.evaluation", description=__doc__.splitlines()[0]
    )
    parser.add_argument("--dataset", type=Path, default=Path("eval/datasets/golden-v1"))
    parser.add_argument("--out", type=Path, default=Path("eval-report"))
    parser.add_argument("--git-sha", default=None, help="override the commit in the report")
    parser.add_argument(
        "--strict", action="store_true", help="exit 1 if any deterministic check fails"
    )
    parser.add_argument(
        "--gate", action="store_true", help="judge the run against the policy and baseline"
    )
    parser.add_argument("--policy", type=Path, default=Path("eval/gate-policy.json"))
    parser.add_argument("--baseline", type=Path, default=Path("eval/baseline.json"))
    args = parser.parse_args(argv)
    try:
        dataset = load_dataset(args.dataset)
    except DatasetError as exc:
        print(f"dataset error: {exc}", file=sys.stderr)
        return 2
    policy = None
    baseline = None
    if args.gate:
        try:
            policy = load_policy(args.policy)
            baseline = load_baseline(args.baseline)
        except (PolicyError, BaselineError) as exc:
            print(f"gate error: {exc}", file=sys.stderr)
            return 2
    sha, dirty = git_state()
    if args.git_sha:
        sha = args.git_sha
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as work:
        try:
            run = asyncio.run(
                run_evaluation(dataset, workdir=Path(work), git_sha=sha, git_dirty=dirty)
            )
        except RunError as exc:
            print(f"evaluation could not run: {exc}", file=sys.stderr)
            return 2
    json_path, markdown_path = write_report(run, args.out)
    failing = sum(1 for result in run.results if not result.checks_passed)
    print(f"{len(run.results)} cases, {failing} with a failed deterministic check")
    gate_failed = False
    if policy is not None and baseline is not None:
        gate = evaluate_gate(run, policy, baseline, datetime.now(UTC).date())
        _write_gate(gate, args.out, markdown_path)
        gate_failed = not gate.passed
        print(f"gate: {'PASS' if gate.passed else 'FAIL'}")
        for outcome in gate.with_status("fail"):
            print(f"  FAIL {outcome.rule}: {outcome.detail}")
        for outcome in gate.with_status("warn"):
            print(f"  warn {outcome.rule}: {outcome.detail}")
    print(f"report: {markdown_path}")
    print(f"data:   {json_path}")
    return 1 if gate_failed or (args.strict and failing) else 0


if __name__ == "__main__":
    raise SystemExit(main())
