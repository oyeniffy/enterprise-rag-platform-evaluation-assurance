"""Azure AI Search index, signed in with Entra ID (no API keys).

Tenant and principal filters run inside the service, before ranking. Azure finds the
nearest vectors; the score is then blended with word overlap exactly as the in-memory
index does, so both can be judged by the same minimum evidence score.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
from collections.abc import Awaitable, Callable, Sequence
from typing import Any

import httpx2 as httpx
from azure.core.exceptions import ClientAuthenticationError
from azure.identity.aio import DefaultAzureCredential, get_bearer_token_provider

from rag_platform.adapters.local.hash_embedder import tokenize
from rag_platform.domain.retrieval import IndexedChunk, SearchCandidate, SearchRequest
from rag_platform.ports.errors import (
    AuthenticationError,
    AuthorizationError,
    ConfigurationError,
    EmbeddingMismatchError,
    InvalidRequestError,
    TransientError,
)

_SCOPE = "https://search.azure.com/.default"
_API_VERSION = "2024-07-01"
_VECTOR_WEIGHT = 0.7
_LEXICAL_WEIGHT = 0.3
_PAGE = 1000

TokenProvider = Callable[[], Awaitable[str]]


def _quote(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _key(tenant_id: str, chunk_id: str) -> str:
    return base64.urlsafe_b64encode(f"{tenant_id}|{chunk_id}".encode()).decode()


def _version_filter(tenant_id: str, version_id: str) -> str:
    return f"tenant_id eq {_quote(tenant_id)} and version_id eq {_quote(version_id)}"


class AzureSearchIndex:
    def __init__(
        self,
        *,
        client: httpx.AsyncClient,
        token_provider: TokenProvider,
        dimension: int,
        fingerprint: str,
        poll_interval_s: float = 0.5,
        poll_attempts: int = 20,
    ) -> None:
        self._client = client
        self._token = token_provider
        self._dimension = dimension
        self._fingerprint = fingerprint
        self._poll_interval_s = poll_interval_s
        self._poll_attempts = poll_attempts
        # One index per embedding, so vectors from different models never meet.
        self._name = "chunks-" + hashlib.sha256(fingerprint.encode()).hexdigest()[:10]
        self._ready = False
        self._lock = asyncio.Lock()

    @classmethod
    def with_entra_id(cls, *, endpoint: str, dimension: int, fingerprint: str) -> AzureSearchIndex:
        return cls(
            client=httpx.AsyncClient(base_url=endpoint.rstrip("/"), timeout=30.0),
            token_provider=get_bearer_token_provider(DefaultAzureCredential(), _SCOPE),
            dimension=dimension,
            fingerprint=fingerprint,
        )

    @property
    def dimension(self) -> int:
        return self._dimension

    @property
    def fingerprint(self) -> str:
        return self._fingerprint

    async def _call(self, method: str, path: str, body: dict[str, Any]) -> dict[str, Any]:
        """One request. Service messages are never copied into our errors."""
        try:
            token = await self._token()
            response = await self._client.request(
                method,
                path,
                params={"api-version": _API_VERSION},
                headers={"Authorization": f"Bearer {token}", "Prefer": "return=representation"},
                json=body,
            )
        except ClientAuthenticationError as exc:
            raise AuthenticationError("could not sign in to the search service") from exc
        except httpx.TransportError as exc:
            raise TransientError("search service is unreachable") from exc
        status = response.status_code
        if status == 401:
            raise AuthenticationError("could not sign in to the search service")
        if status == 403:
            raise AuthorizationError("not allowed to use the search service")
        if status == 404:
            raise ConfigurationError("search service or index not found")
        if status == 429 or status >= 500:
            raise TransientError("search service is temporarily unavailable")
        if status == 207:
            raise TransientError("the search service accepted only part of a batch")
        if status >= 400:
            raise InvalidRequestError("the search service rejected the request")
        return response.json() if response.content else {}

    async def _ensure_index(self) -> None:
        async with self._lock:
            if self._ready:
                return

            def field(name: str, kind: str = "Edm.String", **extra: Any) -> dict[str, Any]:
                return {"name": name, "type": kind, "searchable": False, **extra}

            await self._call(
                "PUT",
                f"/indexes/{self._name}",
                {
                    "name": self._name,
                    "fields": [
                        field("key", key=True, filterable=True),
                        field("tenant_id", filterable=True),
                        field("principals", "Collection(Edm.String)", filterable=True),
                        field("version_id", filterable=True),
                        field("document_id"),
                        field("chunk_id"),
                        field("text", searchable=True),
                        field("source_location"),
                        {
                            "name": "vector",
                            "type": "Collection(Edm.Single)",
                            "searchable": True,
                            "retrievable": True,
                            "dimensions": self._dimension,
                            "vectorSearchProfile": "default",
                        },
                    ],
                    "vectorSearch": {
                        "algorithms": [
                            {
                                "name": "exact",
                                "kind": "exhaustiveKnn",
                                "exhaustiveKnnParameters": {"metric": "cosine"},
                            }
                        ],
                        "profiles": [{"name": "default", "algorithm": "exact"}],
                    },
                },
            )
            self._ready = True

    async def _query(self, body: dict[str, Any]) -> dict[str, Any]:
        await self._ensure_index()
        return await self._call("POST", f"/indexes/{self._name}/docs/search", body)

    async def _write(self, actions: list[dict[str, Any]]) -> None:
        await self._ensure_index()
        for start in range(0, len(actions), _PAGE):
            batch = actions[start : start + _PAGE]
            await self._call("POST", f"/indexes/{self._name}/docs/index", {"value": batch})

    async def _count(self, where: str) -> int:
        result = await self._query({"search": "*", "filter": where, "count": True, "top": 0})
        return int(result["@odata.count"])

    async def _wait_for(self, where: str, expected: int) -> None:
        """Writes become visible shortly after they are accepted."""
        for _ in range(self._poll_attempts):
            if await self._count(where) == expected:
                return
            await asyncio.sleep(self._poll_interval_s)
        raise TransientError("the search index has not caught up yet")

    async def upsert(self, chunks: Sequence[IndexedChunk]) -> None:
        for item in chunks:
            if len(item.vector) != self._dimension:
                raise EmbeddingMismatchError("vector dimension does not match the index")
            if item.embedding_fingerprint != self._fingerprint:
                raise EmbeddingMismatchError("embedding fingerprint does not match the index")
        if not chunks:
            return
        actions: list[dict[str, Any]] = [
            {
                "@search.action": "mergeOrUpload",
                "key": _key(item.chunk.tenant_id, item.chunk.chunk_id),
                "tenant_id": item.chunk.tenant_id,
                "principals": sorted(item.chunk.principals),
                "version_id": item.chunk.version_id,
                "document_id": item.chunk.document_id,
                "chunk_id": item.chunk.chunk_id,
                "text": item.chunk.text,
                "source_location": item.chunk.source_location,
                "vector": item.vector,
            }
            for item in chunks
        ]
        await self._write(actions)
        keys = sorted({action["key"] for action in actions})
        await self._wait_for(f"search.in(key, {_quote(','.join(keys))}, ',')", len(keys))

    async def search(self, request: SearchRequest) -> list[SearchCandidate]:
        if len(request.query_vector) != self._dimension:
            raise EmbeddingMismatchError("query vector dimension does not match the index")
        allowed = " or ".join(f"p eq {_quote(p)}" for p in sorted(request.principals))
        result = await self._query(
            {
                "filter": f"tenant_id eq {_quote(request.tenant_id)} "
                f"and principals/any(p: {allowed})",
                "vectorFilterMode": "preFilter",
                "vectorQueries": [
                    {
                        "kind": "vector",
                        "vector": request.query_vector,
                        "fields": "vector",
                        "k": request.top_k,
                    }
                ],
                "select": "chunk_id,document_id,version_id,text,source_location",
                "top": request.top_k,
            }
        )
        words = set(tokenize(request.query_text))
        candidates = []
        for found in result["value"]:
            cosine = 2.0 - 1.0 / found["@search.score"]  # Azure reports 1 / (2 - cosine)
            overlap = len(words & set(tokenize(found["text"]))) / len(words) if words else 0.0
            candidates.append(
                SearchCandidate(
                    chunk_id=found["chunk_id"],
                    document_id=found["document_id"],
                    version_id=found["version_id"],
                    score=_VECTOR_WEIGHT * cosine + _LEXICAL_WEIGHT * overlap,
                    text=found["text"],
                    source_location=found["source_location"] or "",
                )
            )
        candidates.sort(key=lambda c: (-c.score, c.chunk_id))
        return candidates[: request.top_k]

    async def count_version(self, tenant_id: str, version_id: str) -> int:
        return await self._count(_version_filter(tenant_id, version_id))

    async def delete_version(self, tenant_id: str, version_id: str) -> int:
        where = _version_filter(tenant_id, version_id)
        removed = 0
        while True:
            found = await self._query(
                {"search": "*", "filter": where, "select": "key", "top": _PAGE}
            )
            keys = [item["key"] for item in found["value"]]
            if not keys:
                return removed
            await self._write([{"@search.action": "delete", "key": key} for key in keys])
            removed += len(keys)
            await self._wait_for(f"search.in(key, {_quote(','.join(keys))}, ',')", 0)
