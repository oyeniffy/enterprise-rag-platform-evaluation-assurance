"""OpenTelemetry traces, metrics and logs. Off unless an OTLP endpoint is configured.

Telemetry carries names, counts and timings only: never question text, document text,
tokens or exception messages.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager

from opentelemetry import metrics, trace
from opentelemetry.metrics import MeterProvider
from opentelemetry.trace import Span, Status, StatusCode, TracerProvider
from opentelemetry.util.types import AttributeValue

_NAME = "rag_platform"
# Seconds. The SDK's default buckets suit milliseconds and would hide every fast stage.
_BUCKETS = [0.001, 0.0025, 0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30]
_SEVERITY = {"DEBUG": 5, "INFO": 9, "WARNING": 13, "ERROR": 17, "CRITICAL": 21}


class _Instruments:
    def __init__(
        self, tracers: TracerProvider | None = None, meters: MeterProvider | None = None
    ) -> None:
        self.tracer = trace.get_tracer(_NAME, tracer_provider=tracers)
        meter = metrics.get_meter(_NAME, meter_provider=meters)
        self.duration = meter.create_histogram(
            "rag.stage.duration", unit="s", explicit_bucket_boundaries_advisory=_BUCKETS
        )
        self.requests = meter.create_histogram(
            "rag.http.duration", unit="s", explicit_bucket_boundaries_advisory=_BUCKETS
        )
        self.outcomes = meter.create_counter("rag.query.outcomes")
        self.tokens = meter.create_counter("rag.model.tokens")
        self.removed = meter.create_counter("rag.injection.sentences_removed")
        self.jobs = meter.create_counter("rag.ingest.jobs")


_current = _Instruments()
_shutdown: list[Callable[[], None]] = []


def use_providers(tracers: TracerProvider | None, meters: MeterProvider | None) -> None:
    """Point the instruments at these providers (tests use in-memory ones)."""
    global _current
    _current = _Instruments(tracers, meters)


def instruments() -> _Instruments:
    return _current


@contextmanager
def stage(name: str, **attributes: AttributeValue) -> Iterator[Span]:
    """Span plus duration for one step. Only the error's type is recorded."""
    started = time.perf_counter()
    with _current.tracer.start_as_current_span(
        name, attributes=attributes, record_exception=False, set_status_on_exception=False
    ) as span:
        try:
            yield span
        except Exception as exc:
            span.set_status(Status(StatusCode.ERROR, type(exc).__name__))
            raise
        finally:
            _current.duration.record(time.perf_counter() - started, {"stage": name})


class _OtlpLogHandler(logging.Handler):
    """Sends the same redacted JSON line that goes to stdout."""

    def __init__(self, logger) -> None:  # type: ignore[no-untyped-def]
        super().__init__()
        self._logger = logger

    def emit(self, record: logging.LogRecord) -> None:
        if record.name.startswith("opentelemetry"):
            return  # an export failure must not feed itself
        from opentelemetry.logs import SeverityNumber

        self._logger.emit(
            body=self.format(record),
            severity_text=record.levelname,
            severity_number=SeverityNumber(_SEVERITY.get(record.levelname, 9)),
        )


def configure(endpoint: str, *, formatter: logging.Formatter, redaction: logging.Filter) -> None:
    """Export to an OTLP/HTTP collector. Does nothing when the endpoint is empty."""
    if not endpoint or _shutdown:
        return
    from opentelemetry.exporter.otlp.proto.http._log_exporter import OTLPLogExporter
    from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    from opentelemetry.sdk.logs import LoggerProvider
    from opentelemetry.sdk.logs.export import BatchLogRecordProcessor
    from opentelemetry.sdk.metrics import MeterProvider as SdkMeterProvider
    from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider as SdkTracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    base = endpoint.rstrip("/")
    resource = Resource.create({"service.name": "rag-api"})
    tracers = SdkTracerProvider(resource=resource)
    tracers.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=f"{base}/v1/traces")))
    reader = PeriodicExportingMetricReader(
        OTLPMetricExporter(endpoint=f"{base}/v1/metrics"), export_interval_millis=5000
    )
    meters = SdkMeterProvider(resource=resource, metric_readers=[reader])
    logs = LoggerProvider(resource=resource)
    logs.add_log_record_processor(
        BatchLogRecordProcessor(OTLPLogExporter(endpoint=f"{base}/v1/logs"))
    )
    handler = _OtlpLogHandler(logs.get_logger(_NAME))
    handler.setFormatter(formatter)
    handler.addFilter(redaction)
    logging.getLogger().addHandler(handler)
    use_providers(tracers, meters)

    def stop() -> None:
        logging.getLogger().removeHandler(handler)
        for provider in (tracers, meters, logs):
            provider.shutdown()
        use_providers(None, None)

    _shutdown.append(stop)


def shutdown() -> None:
    """Flush and stop exporting."""
    while _shutdown:
        _shutdown.pop()()
