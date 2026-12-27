"""Query pipeline: guard, retrieve, rerank, budget the context, abstain or answer, verify.

The model is only called when relevant evidence fits the context. Every answer is checked
against the context it was given; an answer that fails the check is withheld.
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Protocol

from rag_platform import telemetry
from rag_platform.domain.chat import ChatRequest
from rag_platform.domain.identity import Principal
from rag_platform.domain.query import QueryAnswer
from rag_platform.domain.ranking import RankedCandidate
from rag_platform.domain.retrieval import SearchCandidate
from rag_platform.ports.chat_model import ChatModel
from rag_platform.ports.errors import ContentBlockedError
from rag_platform.ports.reranker import Reranker
from rag_platform.services.ingestion.tokens import count_tokens
from rag_platform.services.query.citations import check_citations
from rag_platform.services.query.context import (
    BuiltContext,
    ContextPassage,
    build_context,
    build_messages,
)
from rag_platform.services.query.guardrails import (
    DEFAULT_MAX_QUERY_CHARS,
    check_query,
    redact_injections,
)

_LOG = logging.getLogger(__name__)


class Retriever(Protocol):
    async def retrieve(
        self, principal: Principal, query: str, top_k: int = 8
    ) -> list[SearchCandidate]: ...


@dataclass(frozen=True)
class QueryConfig:
    token_budget: int = 3000
    rerank_pool: int = 20
    max_passages: int = 6
    min_evidence_score: float = 0.30
    max_output_tokens: int = 350
    timeout_s: float = 30.0
    max_query_chars: int = DEFAULT_MAX_QUERY_CHARS


@dataclass(frozen=True)
class TokenEvent:
    text: str


@dataclass(frozen=True)
class VerdictEvent:
    """Final event of a stream. It, not the streamed tokens, is the authoritative result."""

    answer: QueryAnswer


QueryEvent = TokenEvent | VerdictEvent


@dataclass(frozen=True)
class QueryRun:
    """An answer together with the passages actually sent to the model. The evaluation
    uses it to measure context precision. The passages are empty when the model was never
    called."""

    answer: QueryAnswer
    passages: tuple[ContextPassage, ...] = ()


@dataclass(frozen=True)
class _Prepared:
    request: ChatRequest
    context: BuiltContext


def _screen(items: list[RankedCandidate]) -> list[RankedCandidate]:
    """Strip instruction-like sentences from evidence before the model sees it."""
    screened: list[RankedCandidate] = []
    for item in items:
        text, removed = redact_injections(item.candidate.text)
        if removed:
            telemetry.instruments().removed.add(removed)
            _LOG.warning(
                "removed %d suspected injection sentence(s) from chunk %s",
                removed,
                item.candidate.chunk_id,
            )
            candidate = item.candidate.model_copy(update={"text": text})
            item = item.model_copy(update={"candidate": candidate})
        if text:
            screened.append(item)
    return screened


class QueryService:
    def __init__(
        self,
        *,
        retrieval: Retriever,
        reranker: Reranker,
        chat_model: ChatModel,
        config: QueryConfig | None = None,
    ) -> None:
        self._retrieval = retrieval
        self._reranker = reranker
        self._chat = chat_model
        self._config = config if config is not None else QueryConfig()

    async def _prepare(self, principal: Principal, query: str) -> QueryAnswer | _Prepared:
        config = self._config
        verdict = check_query(query, config.max_query_chars)
        if not verdict.allowed:
            return QueryAnswer(status="blocked", reason=verdict.reason)
        with telemetry.stage("rag.retrieve") as span:
            candidates = await self._retrieval.retrieve(
                principal, verdict.query, config.rerank_pool
            )
            span.set_attribute("candidates", len(candidates))
        with telemetry.stage("rag.rerank"):
            ranked = await self._reranker.rerank(verdict.query, candidates, config.rerank_pool)
        relevant = [item for item in ranked if item.score >= config.min_evidence_score]
        if not relevant:
            return QueryAnswer(status="abstained", reason="no_evidence")
        safe = _screen(relevant)
        if not safe:
            return QueryAnswer(status="abstained", reason="no_evidence")
        context = build_context(
            safe, token_budget=config.token_budget, max_passages=config.max_passages
        )
        if context.is_empty:
            return QueryAnswer(status="abstained", reason="context_budget")
        request = ChatRequest(
            messages=build_messages(verdict.query, context),
            max_output_tokens=config.max_output_tokens,
            timeout_s=config.timeout_s,
        )
        return _Prepared(request=request, context=context)

    def _finish(
        self, text: str, context: BuiltContext, input_tokens: int, output_tokens: int
    ) -> QueryAnswer:
        checked = check_citations(text, context.citations())
        if not checked.ok:
            return QueryAnswer(
                status="abstained",
                reason=checked.reason,
                model=self._chat.info(),
                input_tokens=input_tokens,
                output_tokens=output_tokens,
            )
        return QueryAnswer(
            status="answered",
            text=text,
            citations=list(checked.citations),
            model=self._chat.info(),
            input_tokens=input_tokens,
            output_tokens=output_tokens,
        )

    def _filtered(self) -> QueryAnswer:
        return QueryAnswer(status="blocked", reason="content_filter", model=self._chat.info())

    @staticmethod
    def _record(answer: QueryAnswer) -> QueryAnswer:
        instruments = telemetry.instruments()
        instruments.outcomes.add(1, {"status": answer.status, "reason": answer.reason or "cited"})
        if answer.input_tokens:
            instruments.tokens.add(answer.input_tokens, {"direction": "input"})
        if answer.output_tokens:
            instruments.tokens.add(answer.output_tokens, {"direction": "output"})
        return answer

    async def answer(self, principal: Principal, query: str) -> QueryAnswer:
        with telemetry.stage("rag.query"):
            return self._record(await self._answer(principal, query))

    async def _answer(self, principal: Principal, query: str) -> QueryAnswer:
        prepared = await self._prepare(principal, query)
        if isinstance(prepared, QueryAnswer):
            return prepared
        try:
            with telemetry.stage("rag.model"):
                result = await self._chat.complete(prepared.request)
        except ContentBlockedError:
            return self._filtered()
        return self._finish(
            result.text, prepared.context, result.input_tokens, result.output_tokens
        )

    async def answer_with_context(self, principal: Principal, query: str) -> QueryRun:
        with telemetry.stage("rag.query"):
            run = await self._answer_with_context(principal, query)
            self._record(run.answer)
            return run

    async def _answer_with_context(self, principal: Principal, query: str) -> QueryRun:
        prepared = await self._prepare(principal, query)
        if isinstance(prepared, QueryAnswer):
            return QueryRun(answer=prepared)
        try:
            with telemetry.stage("rag.model"):
                result = await self._chat.complete(prepared.request)
        except ContentBlockedError:
            return QueryRun(answer=self._filtered(), passages=prepared.context.passages)
        answer = self._finish(
            result.text, prepared.context, result.input_tokens, result.output_tokens
        )
        return QueryRun(answer=answer, passages=prepared.context.passages)

    async def stream(self, principal: Principal, query: str) -> AsyncIterator[QueryEvent]:
        prepared = await self._prepare(principal, query)
        if isinstance(prepared, QueryAnswer):
            yield VerdictEvent(self._record(prepared))
            return
        parts: list[str] = []
        try:
            async for fragment in self._chat.stream(prepared.request):
                parts.append(fragment)
                yield TokenEvent(fragment)
        except ContentBlockedError:
            yield VerdictEvent(self._record(self._filtered()))
            return
        text = "".join(parts)
        input_tokens = sum(count_tokens(message.content) for message in prepared.request.messages)
        answer = self._finish(text, prepared.context, input_tokens, count_tokens(text))
        yield VerdictEvent(self._record(answer))
