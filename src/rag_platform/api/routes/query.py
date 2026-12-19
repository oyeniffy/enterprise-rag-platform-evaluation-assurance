"""Grounded question answering: a JSON endpoint and a server-sent-events endpoint.

Streamed tokens are provisional. The final `verdict` event is the authoritative answer: it is
only produced after the citation check, and an ungrounded answer is withheld there.
"""

from __future__ import annotations

import json
import logging
from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from rag_platform.api.deps import get_container, get_principal
from rag_platform.bootstrap import Container
from rag_platform.domain.identity import Principal
from rag_platform.domain.query import QueryAnswer
from rag_platform.ports.errors import ModelTimeoutError
from rag_platform.services.query.service import QueryEvent, TokenEvent

router = APIRouter(prefix="/v1", tags=["query"])
logger = logging.getLogger("rag_platform.query")

_SSE_HEADERS = {
    "cache-control": "no-store",
    "x-content-type-options": "nosniff",
    "x-accel-buffering": "no",
}


class QueryBody(BaseModel):
    query: str = Field(min_length=1, max_length=2000)


def _sse(event: str, data: object) -> bytes:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n".encode()


def _frame(event: QueryEvent) -> bytes:
    if isinstance(event, TokenEvent):
        return _sse("token", {"text": event.text})
    return _sse("verdict", event.answer.model_dump(mode="json"))


@router.post("/query", response_model=QueryAnswer)
async def query(
    body: QueryBody,
    principal: Annotated[Principal, Depends(get_principal)],
    container: Annotated[Container, Depends(get_container)],
) -> QueryAnswer:
    return await container.query.answer(principal, body.query)


@router.post("/query/stream")
async def query_stream(
    body: QueryBody,
    principal: Annotated[Principal, Depends(get_principal)],
    container: Annotated[Container, Depends(get_container)],
) -> StreamingResponse:
    events = container.query.stream(principal, body.query)
    # Run the pipeline up to its first event before the response starts, so a retrieval
    # failure is a proper HTTP error and not a broken stream.
    first = await anext(events)
    model = container.chat_model.info().model_dump(mode="json")

    async def frames() -> AsyncIterator[bytes]:
        yield _sse("meta", {"model": model})
        try:
            current: QueryEvent | None = first
            while current is not None:
                yield _frame(current)
                current = await anext(events, None)
        except ModelTimeoutError:
            yield _sse("error", {"code": "upstream_timeout"})
        except Exception:
            logger.error("query stream failed", exc_info=True)
            yield _sse("error", {"code": "internal_error"})

    return StreamingResponse(frames(), media_type="text/event-stream", headers=_SSE_HEADERS)
