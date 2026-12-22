"""The gate: turns a run, a policy and an approved baseline into pass or fail.

Every rule yields an outcome with a reason. A run passes only when no rule fails. Warnings
(launch targets not yet met) and waived metrics are shown but never fail the gate. Missing
evidence fails: a check that never ran, a required metric with no value and no valid waiver,
or a baseline measured on a different dataset or with different settings.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Literal

from rag_platform.evaluation.baseline import Baseline, metric_values
from rag_platform.evaluation.policy import GatePolicy
from rag_platform.evaluation.results import EvalRun

RuleStatus = Literal["pass", "fail", "warn", "waived"]
EPSILON = 1e-9
_ORDER: dict[str, int] = {"fail": 0, "warn": 1, "waived": 2, "pass": 3}
_SHOWN_CASES = 5


@dataclass(frozen=True)
class RuleOutcome:
    rule: str
    status: RuleStatus
    detail: str = ""


@dataclass(frozen=True)
class GateResult:
    policy_version: str
    baseline_version: str
    evaluated_on: date
    outcomes: tuple[RuleOutcome, ...]

    @property
    def passed(self) -> bool:
        return all(outcome.status != "fail" for outcome in self.outcomes)

    def with_status(self, status: RuleStatus) -> list[RuleOutcome]:
        return [outcome for outcome in self.outcomes if outcome.status == status]


def _cases(ids: list[str]) -> str:
    shown = ", ".join(ids[:_SHOWN_CASES])
    return shown + (f" and {len(ids) - _SHOWN_CASES} more" if len(ids) > _SHOWN_CASES else "")


def _baseline_rules(run: EvalRun, baseline: Baseline) -> list[RuleOutcome]:
    manifest = run.manifest
    outcomes: list[RuleOutcome] = []
    if baseline.dataset_digest != manifest.dataset_digest:
        outcomes.append(
            RuleOutcome(
                "baseline:dataset",
                "fail",
                "the baseline was measured on a different dataset; approve a new baseline for it",
            )
        )
    if baseline.query_config_hash != manifest.query_config_hash:
        outcomes.append(
            RuleOutcome(
                "baseline:settings",
                "fail",
                "the query settings differ from the baseline's; a settings change needs a "
                "reviewed new baseline",
            )
        )
    if not outcomes:
        outcomes.append(
            RuleOutcome("baseline:comparable", "pass", "same dataset and query settings")
        )
    return outcomes


def _check_rules(run: EvalRun, policy: GatePolicy) -> list[RuleOutcome]:
    outcomes: list[RuleOutcome] = []
    for name in policy.blocking_checks:
        ran = [(r.case_id, c.passed) for r in run.results for c in r.checks if c.name == name]
        if not ran:
            outcomes.append(
                RuleOutcome(f"check:{name}", "fail", "never ran on any case; missing evidence")
            )
            continue
        failed = [case_id for case_id, passed in ran if not passed]
        if failed:
            outcomes.append(
                RuleOutcome(
                    f"check:{name}",
                    "fail",
                    f"failed on {len(failed)} of {len(ran)} cases: {_cases(failed)}",
                )
            )
        else:
            outcomes.append(RuleOutcome(f"check:{name}", "pass", f"passed on {len(ran)} cases"))
    return outcomes


def _missing_metric(metric: str, policy: GatePolicy, today: date) -> RuleOutcome:
    waiver = policy.waiver_for(metric, today)
    if waiver is not None:
        return RuleOutcome(
            f"metric:{metric}",
            "waived",
            f"no value; waiver {waiver.id} until {waiver.expires.isoformat()}",
        )
    expired = [w for w in policy.waivers if metric in w.metrics]
    if expired:
        return RuleOutcome(
            f"metric:{metric}",
            "fail",
            f"no value, and waiver {expired[0].id} expired on {expired[0].expires.isoformat()}",
        )
    return RuleOutcome(f"metric:{metric}", "fail", "no value and no waiver; missing evidence")


def _metric_rules(values: dict[str, float], policy: GatePolicy, today: date) -> list[RuleOutcome]:
    outcomes: list[RuleOutcome] = []
    for metric in policy.required_metrics:
        if metric in values:
            outcomes.append(RuleOutcome(f"metric:{metric}", "pass", f"{values[metric]:.3f}"))
        else:
            outcomes.append(_missing_metric(metric, policy, today))
    return outcomes


def _regression_rules(
    values: dict[str, float], policy: GatePolicy, baseline: Baseline
) -> list[RuleOutcome]:
    outcomes: list[RuleOutcome] = []
    for metric in policy.regression_metrics:
        if metric not in values:
            continue
        reference = baseline.metrics.get(metric)
        if reference is None:
            outcomes.append(
                RuleOutcome(f"regression:{metric}", "fail", "the baseline has no value to compare")
            )
            continue
        drop = reference - values[metric]
        text = (
            f"{values[metric]:.3f} against baseline {reference:.3f} "
            f"(allowed drop {policy.regression_margin:.2f})"
        )
        status: RuleStatus = "fail" if drop > policy.regression_margin + EPSILON else "pass"
        outcomes.append(RuleOutcome(f"regression:{metric}", status, text))
    return outcomes


def _target_rules(values: dict[str, float], policy: GatePolicy) -> list[RuleOutcome]:
    outcomes: list[RuleOutcome] = []
    for metric, target in policy.targets.items():
        if metric not in values:
            continue
        below = values[metric] < target - EPSILON
        outcomes.append(
            RuleOutcome(
                f"target:{metric}",
                "warn" if below else "pass",
                f"{values[metric]:.3f} against launch target {target:.2f}",
            )
        )
    return outcomes


def evaluate_gate(run: EvalRun, policy: GatePolicy, baseline: Baseline, today: date) -> GateResult:
    values = metric_values(run.results)
    baseline_outcomes = _baseline_rules(run, baseline)
    comparable = all(outcome.status == "pass" for outcome in baseline_outcomes)
    outcomes = [
        *baseline_outcomes,
        *_check_rules(run, policy),
        *_metric_rules(values, policy, today),
        *(_regression_rules(values, policy, baseline) if comparable else []),
        *_target_rules(values, policy),
    ]
    return GateResult(
        policy_version=policy.policy_version,
        baseline_version=baseline.baseline_version,
        evaluated_on=today,
        outcomes=tuple(outcomes),
    )


def render_gate_markdown(result: GateResult) -> str:
    failures = len(result.with_status("fail"))
    verdict = "**Result: PASS**" if result.passed else f"**Result: FAIL** ({failures} rules failed)"
    ordered = sorted(result.outcomes, key=lambda o: _ORDER[o.status])
    lines = [
        "## Gate",
        "",
        verdict,
        "",
        f"Policy {result.policy_version}, baseline {result.baseline_version}, evaluated on "
        f"{result.evaluated_on.isoformat()}. Safety checks and regressions block; launch targets "
        "warn; waived metrics are listed with their waiver.",
        "",
        "| Rule | Status | Detail |",
        "|---|---|---|",
        *[
            f"| {o.rule} | {o.status.upper()} | {o.detail.replace('|', chr(92) + '|')} |"
            for o in ordered
        ],
        "",
    ]
    return "\n".join(lines)
