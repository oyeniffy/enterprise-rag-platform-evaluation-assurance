"""Application factory."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress

from fastapi import FastAPI

from rag_platform import __version__, telemetry
from rag_platform.api.errors import install_error_handlers
from rag_platform.api.logging_setup import JsonFormatter, RedactionFilter, configure_logging
from rag_platform.api.middleware import BodyLimitMiddleware, RequestContextMiddleware
from rag_platform.api.routes import documents, health, identity, query, search
from rag_platform.bootstrap import Container, build_container
from rag_platform.config import Settings


def create_app(settings: Settings | None = None, container: Container | None = None) -> FastAPI:
    settings = settings or Settings()
    configure_logging(settings.log_level)
    telemetry.configure(
        settings.otlp_endpoint, formatter=JsonFormatter(), redaction=RedactionFilter()
    )
    production = settings.environment == "prod"

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        if container is None:
            app.state.container = await build_container(settings)
        worker_task = None
        if settings.run_worker:
            worker_task = asyncio.create_task(
                app.state.container.worker.run_forever(settings.worker_poll_interval_s),
                name="ingestion-worker",
            )
        try:
            yield
        finally:
            if worker_task is not None:
                worker_task.cancel()
                with suppress(asyncio.CancelledError):
                    await worker_task
            telemetry.shutdown()

    app = FastAPI(
        title="Enterprise RAG Platform",
        version=__version__,
        lifespan=lifespan,
        docs_url=None if production else "/docs",
        redoc_url=None,
        openapi_url=None if production else "/openapi.json",
    )
    if container is not None:
        app.state.container = container
    app.add_middleware(BodyLimitMiddleware, max_bytes=settings.max_request_bytes)
    app.add_middleware(RequestContextMiddleware)
    install_error_handlers(app)
    app.include_router(health.router)
    app.include_router(identity.router)
    app.include_router(documents.router)
    app.include_router(search.router)
    app.include_router(query.router)
    return app
