"""Telemetry records what happened without recording what was asked."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import InMemoryMetricReader
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from rag_platform import telemetry
from rag_platform.adapters.local.lexical_reranker import LexicalReranker
from rag_platform.adapters.local.mock_chat import MockChatModel
from rag_platform.domain.identity import Principal
from rag_platform.domain.retrieval import SearchCandidate
from rag_platform.services.query.service import QueryService

SECRET = "zanzibar"
USER = Principal(subject="u", tenant_id="t", group_ids=frozenset({"staff"}))


class _Retriever:
    async def retrieve(
        self, principal: Principal, query: str, top_k: int = 8
    ) -> list[SearchCandidate]:
        text = f"The {SECRET} allowance is 25 days."
        return [
            SearchCandidate(chunk_id="c", document_id="d", version_id="v", score=1.0, text=text)
        ]


@pytest.fixture
def collected() -> Iterator[tuple[InMemorySpanExporter, InMemoryMetricReader]]:
    spans, reader = InMemorySpanExporter(), InMemoryMetricReader()
    tracers = TracerProvider()
    tracers.add_span_processor(SimpleSpanProcessor(spans))
    telemetry.use_providers(tracers, MeterProvider(metric_readers=[reader]))
    yield spans, reader
    telemetry.use_providers(None, None)


async def test_a_query_is_traced_and_counted_without_its_content(collected) -> None:
    spans, reader = collected
    service = QueryService(
        retrieval=_Retriever(), reranker=LexicalReranker(), chat_model=MockChatModel()
    )

    await service.answer(USER, f"What is the {SECRET} allowance?")

    names = {span.name for span in spans.get_finished_spans()}
    assert names == {"rag.query", "rag.retrieve", "rag.rerank", "rag.model"}
    data = reader.get_metrics_data()
    assert data is not None
    recorded = data.to_json()
    assert "rag.query.outcomes" in recorded and "answered" in recorded
    assert SECRET not in recorded
    assert all(SECRET not in span.to_json() for span in spans.get_finished_spans())


def test_a_failed_stage_keeps_only_the_error_type(collected) -> None:
    spans, _ = collected
    with pytest.raises(ValueError), telemetry.stage("rag.model"):
        raise ValueError(SECRET)
    (span,) = spans.get_finished_spans()
    assert span.status.description == "ValueError"
    assert SECRET not in span.to_json()


def test_fast_stages_are_told_apart(collected) -> None:
    _, reader = collected
    with telemetry.stage("rag.rerank"):
        pass
    data = reader.get_metrics_data()
    assert data is not None
    (metric,) = data.resource_metrics[0].scope_metrics[0].metrics
    assert min(metric.data.data_points[0].explicit_bounds) == 0.001
