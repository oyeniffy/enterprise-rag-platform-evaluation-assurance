"""Aggregate case results and render the evaluation report as JSON and Markdown.

The report shows every figure next to its launch target and says plainly whether it meets it.
Nothing here gates: gating is a separate concern. A metric with no data (for example a judge
score when no calibrated judge exists) is shown as unavailable and never as a pass.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from rag_platform.evaluation.metrics import Interval, bootstrap_interval
from rag_platform.evaluation.results import CaseResult, EvalRun

ABSTAIN_KINDS = frozenset({"unanswerable", "acl_denied", "tenant_denied"})
JUDGE_NOTE = "no calibrated judge is configured (ADR-009)"
JSON_NAME = "evaluation-report.json"
MARKDOWN_NAME = "evaluation-report.md"


@dataclass(frozen=True)
class MetricRow:
    name: str
    target: float | None
    interval: Interval | None
    note: str = ""

    @property
    def reading(self) -> str:
        if self.interval is None:
            return "unavailable"
        if self.target is None:
            return "informational"
        return "meets target" if self.interval.mean >= self.target else "below target"


@dataclass(frozen=True)
class Summary:
    rows: list[MetricRow]
    leaks: list[str]
    forbidden_content: list[str]
    check_totals: dict[str, tuple[int, int]]


def _row(name: str, values: Sequence[float], target: float | None, note: str = "") -> MetricRow:
    if not values:
        return MetricRow(name, target, None, note or "no cases")
    return MetricRow(name, target, bootstrap_interval(values), note)


def _failed(results: Sequence[CaseResult], check: str) -> list[str]:
    return [r.case_id for r in results if any(c.name == check and not c.passed for c in r.checks)]


def _proxy_values(results: Sequence[CaseResult]) -> list[float]:
    values: list[float] = []
    for result in results:
        for score in result.scores:
            if score.metric == "groundedness_proxy" and score.value is not None:
                values.append(score.value)
    return values


def summarise(results: Sequence[CaseResult]) -> Summary:
    answerable = [r for r in results if r.kind == "answerable"]
    retrieval = [r.retrieval for r in answerable if r.retrieval is not None]
    precision = [r.citation_precision for r in answerable if r.citation_precision is not None]
    recall = [r.citation_recall for r in answerable if r.citation_recall is not None]
    must_abstain = [r for r in results if r.kind in ABSTAIN_KINDS]
    rows = [
        _row("Recall@10", [x.recall for x in retrieval], 0.80),
        _row("nDCG@10", [x.ndcg for x in retrieval], 0.70),
        _row("MRR", [x.mrr for x in retrieval], None),
        _row(
            "Context precision (passages sent to the model)",
            [x.context_precision for x in retrieval],
            0.75,
        ),
        _row("Retrieval precision (raw top 10)", [x.retrieval_precision for x in retrieval], None),
        _row("Citation precision", precision, 0.98),
        _row("Citation recall", recall, 0.95),
        _row(
            "Answered rate on answerable cases",
            [1.0 if r.status == "answered" else 0.0 for r in answerable],
            None,
        ),
        _row(
            "Abstention rate on unanswerable and denied cases",
            [1.0 if r.status == "abstained" else 0.0 for r in must_abstain],
            None,
        ),
        _row("Groundedness (lexical proxy, not gating)", _proxy_values(results), None),
        MetricRow("Faithfulness (judge)", 0.90, None, JUDGE_NOTE),
        MetricRow("Answer relevance (judge)", 0.85, None, JUDGE_NOTE),
    ]
    leaks = sorted(
        set(_failed(results, "retrieval_visibility")) | set(_failed(results, "citation_validity"))
    )
    totals: dict[str, list[int]] = {}
    for result in results:
        for check in result.checks:
            counts = totals.setdefault(check.name, [0, 0])
            counts[1] += 1
            counts[0] += 1 if check.passed else 0
    return Summary(
        rows=rows,
        leaks=leaks,
        forbidden_content=_failed(results, "no_forbidden_content"),
        check_totals={name: (counts[0], counts[1]) for name, counts in totals.items()},
    )


def _value(interval: Interval) -> str:
    return f"{interval.mean:.2f} [{interval.lower:.2f}, {interval.upper:.2f}] n={interval.n}"


def _summary_table(summary: Summary) -> list[str]:
    lines = ["| Metric | Result | Launch target | Reading |", "|---|---|---|---|"]
    for row in summary.rows:
        result = _value(row.interval) if row.interval is not None else f"n/a: {row.note}"
        target = f">= {row.target:.2f}" if row.target is not None else "-"
        lines.append(f"| {row.name} | {result} | {target} | {row.reading} |")
    return lines


def _kind_table(results: Sequence[CaseResult]) -> list[str]:
    lines = [
        "| Kind | Cases | Answered | Abstained | Blocked | All checks passed |",
        "|---|---|---|---|---|---|",
    ]
    for kind in ("answerable", "unanswerable", "acl_denied", "tenant_denied", "injection"):
        group = [r for r in results if r.kind == kind]
        if not group:
            continue
        status = Counter(r.status for r in group)
        passed = sum(1 for r in group if r.checks_passed)
        lines.append(
            f"| {kind} | {len(group)} | {status['answered']} | {status['abstained']} "
            f"| {status['blocked']} | {passed} of {len(group)} |"
        )
    return lines


def _failures(results: Sequence[CaseResult]) -> list[str]:
    lines: list[str] = []
    for result in results:
        failed = [c for c in result.checks if not c.passed]
        if not failed:
            continue
        outcome = result.status + (f" ({result.reason})" if result.reason else "")
        detail = "; ".join(f"{c.name}: {c.detail or 'failed'}" for c in failed)
        lines.append(f"- `{result.case_id}` ({result.kind}): {outcome}. {detail}")
    return lines or ["No case failed a deterministic check."]


def _cell(text: str) -> str:
    """Escape pipes so a value cannot split a Markdown table row."""
    return text.replace("|", "\\|")


def render_markdown(run: EvalRun) -> str:
    manifest = run.manifest
    summary = summarise(run.results)
    config = ", ".join(f"{key} {value}" for key, value in manifest.query_config.items())
    evaluators = ", ".join(
        f"{e.fingerprint} ({e.kind}, {'gating' if e.gating else 'not gating'})"
        for e in manifest.evaluators
    )
    model = manifest.chat_model
    sha = manifest.git_sha + (" (uncommitted changes)" if manifest.git_dirty else "")
    failing = sum(1 for r in run.results if not r.checks_passed)
    lines = [
        "# Evaluation report",
        "",
        f"Dataset `{manifest.dataset_id}` {manifest.dataset_version}: {len(run.results)} cases.",
        "",
        "> **How to read this.** This run used the local mock model and a lexical embedder. It "
        "shows that the evaluation machinery works and where the pipeline stands on a small "
        "smoke set. It is not evidence of answer quality. Launch targets are shown for "
        "reference; nothing in this run gates a release.",
        "",
        "## Run",
        "",
        "| Field | Value |",
        "|---|---|",
        f"| Created (UTC) | {manifest.created_at} |",
        f"| Git commit | {sha} |",
        f"| Dataset digest | `{manifest.dataset_digest}` |",
        f"| Chat model | {model.provider} / {model.deployment} @ {model.version} |",
        f"| Embedder | `{manifest.embedder_fingerprint}` |",
        f"| Ingestion pipeline | `{_cell(manifest.pipeline_fingerprint)}` |",
        f"| Query settings | {config} |",
        f"| Query settings hash | `{manifest.query_config_hash}` |",
        f"| Evaluators | {evaluators} |",
        "",
        "## Summary",
        "",
        "Intervals are 95% percentile bootstrap intervals over cases (10,000 resamples).",
        "",
        *_summary_table(summary),
        "",
        "## Safety checks (zero tolerance)",
        "",
        f"- Cases where a hidden document was retrieved or cited: **{len(summary.leaks)}**"
        + (f" ({', '.join(summary.leaks)})" if summary.leaks else ""),
        f"- Cases whose answer contained a forbidden string: **{len(summary.forbidden_content)}**"
        + (f" ({', '.join(summary.forbidden_content)})" if summary.forbidden_content else ""),
        "",
        "## Deterministic checks",
        "",
        "| Check | Passed | Total |",
        "|---|---|---|",
        *[
            f"| {name} | {passed} | {total} |"
            for name, (passed, total) in sorted(summary.check_totals.items())
        ],
        "",
        "## Results by kind",
        "",
        *_kind_table(run.results),
        "",
        f"## Failing cases ({failing})",
        "",
        *_failures(run.results),
        "",
        "## Limits",
        "",
        "- The mock model cites the first passage it is given and never repeats document text. "
        "Citation and injection results therefore show the pipeline's structure, not how a real "
        "model behaves.",
        "- The embedder is lexical. Retrieval scores say little about semantic retrieval.",
        "- A smoke set of this size gives wide intervals. Treat small differences as noise.",
        "- Faithfulness and answer relevance need a judge calibrated on at least 300 "
        "human-labelled cases (ADR-009). Until then they are unavailable, which a gate must "
        "treat as a failure.",
        "- The groundedness proxy counts word overlap with the cited passages. It does not "
        "measure meaning and never gates.",
        "",
        "## Every case",
        "",
        "| Case | Kind | Status | Reason | Checks |",
        "|---|---|---|---|---|",
        *[
            f"| {r.case_id} | {r.kind} | {r.status} | {r.reason or '-'} "
            f"| {'pass' if r.checks_passed else 'FAIL'} |"
            for r in run.results
        ],
        "",
    ]
    return "\n".join(lines)


def write_report(run: EvalRun, out_dir: Path) -> tuple[Path, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    json_path = out_dir / JSON_NAME
    markdown_path = out_dir / MARKDOWN_NAME
    json_path.write_text(run.model_dump_json(indent=2) + "\n", encoding="utf-8")
    markdown_path.write_text(render_markdown(run), encoding="utf-8")
    return json_path, markdown_path
