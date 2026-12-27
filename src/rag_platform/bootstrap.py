"""Composition root: the only place that picks adapters for a profile."""

from __future__ import annotations

from dataclasses import dataclass

from rag_platform.adapters.azure.openai_chat import AzureOpenAIChatModel
from rag_platform.adapters.azure.openai_embedder import AzureOpenAIEmbedder
from rag_platform.adapters.azure.search_index import AzureSearchIndex
from rag_platform.adapters.local.dev_tokens import DevTokenValidator
from rag_platform.adapters.local.env_secrets import EnvSecretProvider
from rag_platform.adapters.local.filesystem_blob import FilesystemBlobStore
from rag_platform.adapters.local.hash_embedder import HashEmbedder
from rag_platform.adapters.local.lexical_reranker import LexicalReranker
from rag_platform.adapters.local.memory_index import InMemoryVectorIndex
from rag_platform.adapters.local.memory_metadata import InMemoryMetadataStore
from rag_platform.adapters.local.memory_queue import InMemoryJobQueue
from rag_platform.adapters.local.mock_chat import MockChatModel
from rag_platform.adapters.local.retrieval_reranker import RetrievalScoreReranker
from rag_platform.adapters.local.text_parser import TextParser
from rag_platform.config import Settings
from rag_platform.ports.auth import TokenValidator
from rag_platform.ports.blob_store import BlobStore
from rag_platform.ports.chat_model import ChatModel
from rag_platform.ports.embedder import Embedder
from rag_platform.ports.errors import ConfigurationError, SecretNotFoundError
from rag_platform.ports.job_queue import JobQueue
from rag_platform.ports.metadata_store import MetadataStore
from rag_platform.ports.secrets import SecretProvider
from rag_platform.ports.vector_index import VectorIndex
from rag_platform.services.ingestion.chunker import ChunkerConfig
from rag_platform.services.ingestion.service import IngestionService
from rag_platform.services.ingestion.validation import IngestionLimits
from rag_platform.services.ingestion.worker import IngestionWorker
from rag_platform.services.query.service import QueryConfig, QueryService
from rag_platform.services.retrieval import RetrievalService

_PROBE_TENANT = "readiness-probe"
_MAX_ATTEMPTS = 8  # design: dead-letter after 8 attempts


@dataclass(frozen=True)
class Container:
    settings: Settings
    chat_model: ChatModel
    embedder: Embedder
    vector_index: VectorIndex
    blob_store: BlobStore
    metadata_store: MetadataStore
    job_queue: JobQueue
    secrets: SecretProvider
    token_validator: TokenValidator
    ingestion: IngestionService
    retrieval: RetrievalService
    worker: IngestionWorker
    query: QueryService


def _chat_model(settings: Settings) -> ChatModel:
    if settings.chat_provider == "mock":
        return MockChatModel()
    if not settings.azure_openai_endpoint:
        raise ConfigurationError("set RAG_AZURE_OPENAI_ENDPOINT to use the azure-openai model")
    return AzureOpenAIChatModel.with_entra_id(
        endpoint=settings.azure_openai_endpoint,
        deployment=settings.azure_openai_deployment,
        version=settings.azure_openai_model_version,
    )


def _embedder(settings: Settings) -> Embedder:
    if settings.embedding_provider == "hash":
        return HashEmbedder(settings.embedding_dimension)
    if not settings.azure_openai_endpoint:
        raise ConfigurationError("set RAG_AZURE_OPENAI_ENDPOINT to use azure-openai embeddings")
    return AzureOpenAIEmbedder.with_entra_id(
        endpoint=settings.azure_openai_endpoint,
        deployment=settings.azure_openai_embedding_deployment,
        model=settings.azure_openai_embedding_model,
        dimension=settings.embedding_dimension,
    )


def _index(settings: Settings, dimension: int, fingerprint: str) -> VectorIndex:
    if settings.index_provider == "memory":
        return InMemoryVectorIndex(dimension=dimension, fingerprint=fingerprint)
    if not settings.azure_search_endpoint:
        raise ConfigurationError("set RAG_AZURE_SEARCH_ENDPOINT to use the azure-search index")
    return AzureSearchIndex.with_entra_id(
        endpoint=settings.azure_search_endpoint, dimension=dimension, fingerprint=fingerprint
    )


async def build_container(settings: Settings, secrets: SecretProvider | None = None) -> Container:
    if settings.profile != "local":
        raise ConfigurationError("the azure profile arrives with the Azure adapters milestone")
    provider = secrets if secrets is not None else EnvSecretProvider()
    try:
        token_secret = await provider.get("DEV_TOKEN_SECRET")
    except SecretNotFoundError:
        raise ConfigurationError(
            "RAG_SECRET_DEV_TOKEN_SECRET is not set. 'make up' creates a .env file with one."
        ) from None
    embedder = _embedder(settings)
    info = embedder.info()
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    vector_index = _index(settings, info.dimension, info.fingerprint)
    blob_store = FilesystemBlobStore(settings.data_dir / "blobs")
    metadata_store = InMemoryMetadataStore()
    job_queue = InMemoryJobQueue(max_attempts=_MAX_ATTEMPTS)
    parsers = [TextParser()]
    chunker = ChunkerConfig()
    chat_model = _chat_model(settings)
    retrieval = RetrievalService(embedder=embedder, index=vector_index, metadata=metadata_store)
    query = QueryService(
        retrieval=retrieval,
        reranker=LexicalReranker()
        if settings.query_reranker == "lexical"
        else RetrievalScoreReranker(),
        chat_model=chat_model,
        config=QueryConfig(
            token_budget=settings.query_token_budget,
            rerank_pool=settings.query_rerank_pool,
            max_passages=settings.query_max_passages,
            min_evidence_score=settings.query_min_evidence_score,
            max_output_tokens=settings.query_max_output_tokens,
        ),
    )
    return Container(
        settings=settings,
        chat_model=chat_model,
        embedder=embedder,
        vector_index=vector_index,
        blob_store=blob_store,
        metadata_store=metadata_store,
        job_queue=job_queue,
        secrets=provider,
        token_validator=DevTokenValidator(
            secret=token_secret,
            issuer=settings.auth_issuer,
            audience=settings.auth_audience,
            profile=settings.profile,
        ),
        ingestion=IngestionService(
            blobs=blob_store,
            metadata=metadata_store,
            queue=job_queue,
            parsers=parsers,
            embedder=embedder,
            chunker=chunker,
            limits=IngestionLimits(max_document_bytes=settings.ingest_max_document_bytes),
        ),
        retrieval=retrieval,
        query=query,
        worker=IngestionWorker(
            queue=job_queue,
            blobs=blob_store,
            metadata=metadata_store,
            index=vector_index,
            embedder=embedder,
            parsers=parsers,
            chunker=chunker,
            max_attempts=_MAX_ATTEMPTS,
        ),
    )


async def check_readiness(container: Container) -> dict[str, str]:
    """Cheap checks only. Failure detail is never returned to callers."""
    checks: dict[str, str] = {}
    info = container.embedder.info()
    index = container.vector_index
    matches = info.dimension == index.dimension and info.fingerprint == index.fingerprint
    checks["embedder_matches_index"] = "ok" if matches else "error"
    try:
        ref = await container.blob_store.put(_PROBE_TENANT, b"ok")
        checks["blob_store"] = "ok" if await container.blob_store.exists(ref) else "error"
    except Exception:
        checks["blob_store"] = "error"
    try:
        await container.job_queue.dead_letters()
        checks["job_queue"] = "ok"
    except Exception:
        checks["job_queue"] = "error"
    return checks
