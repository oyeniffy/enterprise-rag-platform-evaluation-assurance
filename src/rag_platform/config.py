"""Runtime settings. Secrets are never settings: they come from a SecretProvider."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="RAG_", extra="ignore")

    profile: Literal["local", "azure"] = "local"
    environment: str = "dev"
    # e.g. http://localhost:4318. Empty means no telemetry leaves the process.
    otlp_endpoint: str = ""
    # The mock is the default so tests and CI never call, or pay for, a real model.
    chat_provider: Literal["mock", "azure-openai"] = "mock"
    embedding_provider: Literal["hash", "azure-openai"] = "hash"
    index_provider: Literal["memory", "azure-search"] = "memory"
    azure_search_endpoint: str = ""
    azure_openai_endpoint: str = ""
    azure_openai_embedding_deployment: str = "embedding"
    azure_openai_embedding_model: str = "text-embedding-3-small"
    azure_openai_deployment: str = "chat"
    azure_openai_model_version: str = "2025-04-14"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    data_dir: Path = Path("data")
    embedding_dimension: int = Field(default=256, ge=8, le=4096)
    auth_issuer: str = "rag-platform-dev"
    auth_audience: str = "rag-platform-api"
    run_worker: bool = True
    worker_poll_interval_s: float = Field(default=0.2, gt=0)
    ingest_max_document_bytes: int = Field(default=10_000_000, ge=1, le=100_000_000)
    max_request_bytes: int = Field(default=20_000_000, ge=1024)
    # "retrieval" ranks by the search score; set query_min_evidence_score to suit it.
    query_reranker: Literal["lexical", "retrieval"] = "lexical"
    query_token_budget: int = Field(default=3000, ge=200, le=100_000)
    query_rerank_pool: int = Field(default=20, ge=1, le=200)
    query_max_passages: int = Field(default=6, ge=1, le=20)
    query_min_evidence_score: float = Field(default=0.30, ge=0.0, le=1.0)
    query_max_output_tokens: int = Field(default=350, ge=1, le=4096)
