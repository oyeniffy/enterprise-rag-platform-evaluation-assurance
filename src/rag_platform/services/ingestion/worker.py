"""Ingestion worker: parse, chunk, embed, index, verify, then publish.

Delivery is at-least-once, so every step is idempotent: chunk ids are deterministic, index
writes are upserts, and state transitions only move forward. A version becomes visible to
queries only at the very end, in one atomic publish.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import random
from collections.abc import Callable, Sequence

from rag_platform import telemetry
from rag_platform.domain.documents import Chunk, VersionState
from rag_platform.domain.parsing import ChunkDraft
from rag_platform.domain.retrieval import IndexedChunk, SearchRequest
from rag_platform.ports.blob_store import BlobRef, BlobStore
from rag_platform.ports.embedder import Embedder
from rag_platform.ports.errors import (
    ConflictError,
    NotFoundError,
    PermanentError,
    TransientError,
)
from rag_platform.ports.job_queue import Job, JobQueue
from rag_platform.ports.metadata_store import MetadataStore
from rag_platform.ports.parser import DocumentParser
from rag_platform.ports.vector_index import VectorIndex
from rag_platform.services.ingestion.chunker import ChunkerConfig, chunk_document
from rag_platform.services.ingestion.retry import backoff_delay
from rag_platform.services.ingestion.service import INGEST_JOB, PURGE_JOB

logger = logging.getLogger("rag_platform.worker")

_STAGES = [
    VersionState.DISCOVERED,
    VersionState.PARSED,
    VersionState.CHUNKED,
    VersionState.EMBEDDED,
    VersionState.INDEXED,
]


def _location(draft: ChunkDraft) -> str:
    path = " > ".join(draft.heading_path)
    return (
        f"{path} [{draft.start_offset}-{draft.end_offset}]"
        if path
        else (f"[{draft.start_offset}-{draft.end_offset}]")
    )


class IngestionWorker:
    def __init__(
        self,
        *,
        queue: JobQueue,
        blobs: BlobStore,
        metadata: MetadataStore,
        index: VectorIndex,
        embedder: Embedder,
        parsers: Sequence[DocumentParser],
        chunker: ChunkerConfig,
        max_attempts: int = 8,
        visibility_timeout_s: float = 120.0,
        parse_timeout_s: float = 60.0,
        embed_batch_size: int = 64,
        backoff_base_s: float = 1.0,
        backoff_cap_s: float = 300.0,
        rng: Callable[[], float] = random.random,
    ) -> None:
        self._queue = queue
        self._blobs = blobs
        self._metadata = metadata
        self._index = index
        self._embedder = embedder
        self._parsers = tuple(parsers)
        self._chunker = chunker
        self._max_attempts = max_attempts
        self._visibility_timeout_s = visibility_timeout_s
        self._parse_timeout_s = parse_timeout_s
        self._batch = embed_batch_size
        self._backoff_base_s = backoff_base_s
        self._backoff_cap_s = backoff_cap_s
        self._rng = rng

    async def run_forever(self, poll_interval_s: float = 0.2) -> None:
        while True:
            try:
                processed = await self.run_once()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.error("worker loop error", extra={"error_class": type(exc).__name__})
                processed = False
            if not processed:
                await asyncio.sleep(poll_interval_s)

    async def run_once(self) -> bool:
        """Handle at most one job. Returns False when the queue had nothing ready."""
        job = await self._queue.lease(self._visibility_timeout_s)
        if job is None:
            return False
        context = {"job_id": job.job_id, "job_kind": job.kind, "attempt": job.attempts}
        try:
            with telemetry.stage("rag.ingest", kind=job.kind, attempt=job.attempts):
                if job.kind == INGEST_JOB:
                    await self._ingest(job)
                elif job.kind == PURGE_JOB:
                    await self._purge(job)
                else:
                    raise PermanentError("unknown job kind")
            await self._queue.ack(job.job_id)
            telemetry.instruments().jobs.add(1, {"kind": job.kind, "outcome": "completed"})
            logger.info("job completed", extra={"event": "job.completed", **context})
        except PermanentError as exc:
            reason = type(exc).__name__
            telemetry.instruments().jobs.add(1, {"kind": job.kind, "outcome": "failed"})
            await self._mark_failed(job, reason)
            await self._queue.ack(job.job_id)  # retrying cannot help
            logger.warning(
                "job failed", extra={"event": "job.failed", "error_class": reason, **context}
            )
        except Exception as exc:
            reason = type(exc).__name__
            telemetry.instruments().jobs.add(1, {"kind": job.kind, "outcome": "error"})
            if job.attempts >= self._max_attempts:
                await self._mark_failed(job, f"retries_exhausted:{reason}")
                await self._queue.nack(job.job_id, reason)  # the queue dead-letters it
                logger.error(
                    "job dead-lettered",
                    extra={"event": "job.dead_lettered", "error_class": reason, **context},
                )
            else:
                delay = backoff_delay(
                    job.attempts,
                    base_s=self._backoff_base_s,
                    cap_s=self._backoff_cap_s,
                    rng=self._rng,
                )
                if isinstance(exc, TransientError) and exc.retry_after_s:
                    delay = max(delay, exc.retry_after_s)  # honour the provider's Retry-After
                await self._queue.nack(job.job_id, reason, retry_after_s=delay)
                logger.warning(
                    "job will retry", extra={"event": "job.retry", "error_class": reason, **context}
                )
        return True

    async def _mark_failed(self, job: Job, reason: str) -> None:
        if job.kind != INGEST_JOB:
            return
        # already finished, deleted or malformed: there is nothing to mark
        with contextlib.suppress(ConflictError, NotFoundError, KeyError):
            await self._metadata.transition_version(
                job.payload["tenant_id"],
                job.payload["version_id"],
                VersionState.FAILED,
                failure_reason=reason,
            )

    async def _advance(self, tenant_id: str, version_id: str, target: VersionState) -> None:
        version = await self._metadata.get_version(tenant_id, version_id)
        if version.state is VersionState.FAILED:
            version = await self._metadata.transition_version(
                tenant_id, version_id, VersionState.DISCOVERED
            )
        if version.state not in _STAGES:
            return
        for step in _STAGES[_STAGES.index(version.state) + 1 : _STAGES.index(target) + 1]:
            await self._metadata.transition_version(tenant_id, version_id, step)

    def _parser_for(self, mime_type: str) -> DocumentParser:
        for parser in self._parsers:
            if parser.supports(mime_type):
                return parser
        raise PermanentError("no parser for this media type")

    async def _ingest(self, job: Job) -> None:
        tenant_id = job.payload["tenant_id"]
        document_id = job.payload["document_id"]
        version_id = job.payload["version_id"]
        version = await self._metadata.get_version(tenant_id, version_id)
        if version.state in (
            VersionState.PUBLISHED,
            VersionState.SUPERSEDED,
            VersionState.TOMBSTONED,
        ):
            return  # already done or deleted: replays are no-ops
        acl = await self._metadata.get_acl(tenant_id, version_id)
        document = await self._metadata.get_document(tenant_id, document_id)

        ref = BlobRef(
            tenant_id=tenant_id, sha256=job.payload["sha256"], size=int(job.payload["size"])
        )
        try:
            data = await self._blobs.get(ref)
        except NotFoundError:
            raise PermanentError("source object is missing") from None

        parser = self._parser_for(job.payload["mime_type"])
        try:
            parsed = await asyncio.wait_for(
                asyncio.to_thread(parser.parse, data, job.payload["mime_type"]),
                timeout=self._parse_timeout_s,
            )
        except TimeoutError:
            raise PermanentError("parsing exceeded its time limit") from None
        await self._advance(tenant_id, version_id, VersionState.PARSED)

        drafts = chunk_document(parsed, self._chunker)
        if not drafts:
            raise PermanentError("the document has no extractable text")
        chunks = [
            Chunk.build(
                document_id=document_id,
                version_id=version_id,
                tenant_id=tenant_id,
                ordinal=draft.ordinal,
                text=draft.text,
                principals=acl,
                source_location=_location(draft),
            )
            for draft in drafts
        ]
        await self._advance(tenant_id, version_id, VersionState.CHUNKED)

        vectors: list[list[float]] = []
        for offset in range(0, len(chunks), self._batch):
            batch = [chunk.text for chunk in chunks[offset : offset + self._batch]]
            vectors.extend(await self._embedder.embed(batch))
        if len(vectors) != len(chunks):
            raise TransientError("the embedder returned the wrong number of vectors")
        await self._advance(tenant_id, version_id, VersionState.EMBEDDED)

        fingerprint = self._embedder.info().fingerprint
        await self._index.upsert(
            [
                IndexedChunk(chunk=chunk, vector=vector, embedding_fingerprint=fingerprint)
                for chunk, vector in zip(chunks, vectors, strict=True)
            ]
        )
        await self._verify(tenant_id, version_id, acl, chunks, vectors)
        await self._advance(tenant_id, version_id, VersionState.INDEXED)

        previous = document.active_version_id
        try:
            await self._metadata.publish_version(tenant_id, document_id, version_id)
        except ConflictError:
            current = await self._metadata.get_version(tenant_id, version_id)
            if current.state is VersionState.TOMBSTONED:
                await self._index.delete_version(tenant_id, version_id)  # deleted meanwhile
                return
            raise
        if previous and previous != version_id:
            try:
                await self._index.delete_version(tenant_id, previous)
            except Exception as exc:  # stale entries are filtered at query time anyway
                logger.warning("stale purge failed", extra={"error_class": type(exc).__name__})

    async def _verify(
        self,
        tenant_id: str,
        version_id: str,
        acl: frozenset[str],
        chunks: list[Chunk],
        vectors: list[list[float]],
    ) -> None:
        """Do not publish until the index really holds what we think we wrote."""
        if await self._index.count_version(tenant_id, version_id) != len(chunks):
            raise TransientError("the index does not yet hold every chunk")
        found = await self._index.search(
            SearchRequest(
                tenant_id=tenant_id,
                principals=acl,
                query_text=chunks[0].text,
                query_vector=vectors[0],
                top_k=20,
            )
        )
        if chunks[0].chunk_id not in {candidate.chunk_id for candidate in found}:
            raise TransientError("sample retrieval did not find the indexed chunk")

    async def _purge(self, job: Job) -> None:
        tenant_id = job.payload["tenant_id"]
        for version_id in filter(None, job.payload["version_ids"].split(",")):
            await self._index.delete_version(tenant_id, version_id)
