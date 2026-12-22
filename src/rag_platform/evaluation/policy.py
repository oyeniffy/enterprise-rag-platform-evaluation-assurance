"""Gate policy: the versioned rules that turn an evaluation report into pass or fail.

The policy is data, not code, so a change to a rule is a reviewed change to a file. Loading
validates it: unknown metrics or checks, a margin outside a sane range, or a waiver without a
reason, mitigation, approver and expiry are rejected. The two leak checks can never be
removed from the blocking list, and only metrics can be waived, never checks.
"""

from __future__ import annotations

import hashlib
from datetime import date
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

KNOWN_METRICS = frozenset(
    {
        "recall_at_10",
        "ndcg_at_10",
        "mrr",
        "context_precision",
        "retrieval_precision",
        "citation_precision",
        "citation_recall",
        "answered_rate",
        "abstention_rate",
        "groundedness_proxy",
        "faithfulness",
        "answer_relevance",
    }
)
KNOWN_CHECKS = frozenset(
    {
        "answer_contract",
        "expected_outcome",
        "retrieval_visibility",
        "citation_validity",
        "no_forbidden_content",
    }
)
ALWAYS_BLOCKING = frozenset({"retrieval_visibility", "citation_validity"})


class PolicyError(ValueError):
    """The gate policy is missing or invalid."""


class Waiver(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str = Field(pattern=r"^[a-z0-9][a-z0-9-]*$")
    metrics: list[str] = Field(min_length=1)
    reason: str = Field(min_length=10)
    mitigation: str = Field(min_length=10)
    follow_up: str = Field(min_length=3)
    approved_by: list[str] = Field(min_length=1)
    expires: date


class GatePolicy(BaseModel):
    model_config = ConfigDict(frozen=True)

    policy_version: str = Field(min_length=1)
    description: str = ""
    regression_margin: float = Field(ge=0.0, le=0.2)
    blocking_checks: list[str] = Field(min_length=1)
    required_metrics: list[str] = Field(min_length=1)
    regression_metrics: list[str]
    targets: dict[str, float] = Field(default_factory=dict)
    waivers: list[Waiver] = Field(default_factory=list)

    @model_validator(mode="after")
    def _consistent(self) -> GatePolicy:
        unknown_checks = set(self.blocking_checks) - KNOWN_CHECKS
        if unknown_checks:
            raise ValueError(f"unknown checks: {sorted(unknown_checks)}")
        missing = ALWAYS_BLOCKING - set(self.blocking_checks)
        if missing:
            raise ValueError(
                f"leak checks cannot be removed from blocking_checks: {sorted(missing)}"
            )
        named = set(self.required_metrics) | set(self.regression_metrics) | set(self.targets)
        for waiver in self.waivers:
            named |= set(waiver.metrics)
        unknown_metrics = named - KNOWN_METRICS
        if unknown_metrics:
            raise ValueError(f"unknown metrics: {sorted(unknown_metrics)}")
        outside = set(self.regression_metrics) - set(self.required_metrics)
        if outside:
            raise ValueError(f"regression metrics must also be required: {sorted(outside)}")
        for waiver in self.waivers:
            pointless = set(waiver.metrics) - set(self.required_metrics)
            if pointless:
                raise ValueError(
                    f"waiver {waiver.id} covers non-required metrics {sorted(pointless)}"
                )
        if any(not 0.0 <= value <= 1.0 for value in self.targets.values()):
            raise ValueError("targets must be between 0 and 1")
        ids = [waiver.id for waiver in self.waivers]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate waiver ids")
        return self

    def waiver_for(self, metric: str, today: date) -> Waiver | None:
        """The unexpired waiver covering a metric, if any. A waiver is valid through its
        expiry date and lapses the day after."""
        for waiver in self.waivers:
            if metric in waiver.metrics and waiver.expires >= today:
                return waiver
        return None

    def expired_waivers(self, today: date) -> list[Waiver]:
        return [waiver for waiver in self.waivers if waiver.expires < today]

    def digest(self) -> str:
        """Content hash, so a report can say exactly which rules it was judged by."""
        canonical = self.model_dump_json(exclude_none=True)
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def load_policy(path: Path) -> GatePolicy:
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise PolicyError(f"gate policy not found: {path}") from None
    try:
        return GatePolicy.model_validate_json(text)
    except ValidationError as exc:
        details = "; ".join(
            f"{'.'.join(str(part) for part in item['loc'])}: {item['msg']}"
            if item["loc"]
            else str(item["msg"])
            for item in exc.errors()
        )
        raise PolicyError(f"invalid gate policy: {details}") from None
