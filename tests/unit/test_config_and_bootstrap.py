from __future__ import annotations

from pathlib import Path

import pytest

from rag_platform.adapters.local.env_secrets import EnvSecretProvider
from rag_platform.bootstrap import build_container, check_readiness
from rag_platform.config import Settings
from rag_platform.ports.errors import ConfigurationError

GOOD_ENV = {"RAG_SECRET_DEV_TOKEN_SECRET": "k" * 48}


def test_settings_defaults() -> None:
    settings = Settings()
    assert settings.profile == "local"
    assert settings.environment == "dev"
    assert settings.embedding_dimension == 256


def test_settings_come_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RAG_ENVIRONMENT", "prod")
    monkeypatch.setenv("RAG_EMBEDDING_DIMENSION", "64")
    settings = Settings()
    assert settings.environment == "prod"
    assert settings.embedding_dimension == 64


async def test_the_azure_profile_is_not_available_yet(tmp_path: Path) -> None:
    settings = Settings(profile="azure", data_dir=tmp_path)
    with pytest.raises(ConfigurationError, match="azure"):
        await build_container(settings, secrets=EnvSecretProvider(env=GOOD_ENV))


async def test_a_missing_token_secret_fails_at_startup_with_instructions(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    with pytest.raises(ConfigurationError, match="RAG_SECRET_DEV_TOKEN_SECRET"):
        await build_container(settings, secrets=EnvSecretProvider(env={}))


async def test_a_too_short_token_secret_fails_at_startup(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    secrets = EnvSecretProvider(env={"RAG_SECRET_DEV_TOKEN_SECRET": "short"})
    with pytest.raises(ConfigurationError):
        await build_container(settings, secrets=secrets)


async def test_the_local_container_is_ready_and_creates_its_data_directory(
    tmp_path: Path,
) -> None:
    settings = Settings(data_dir=tmp_path / "new" / "data")
    container = await build_container(settings, secrets=EnvSecretProvider(env=GOOD_ENV))
    assert settings.data_dir.is_dir()
    assert set((await check_readiness(container)).values()) == {"ok"}


async def test_the_azure_model_needs_an_endpoint(tmp_path: Path) -> None:
    settings = Settings(chat_provider="azure-openai", azure_openai_endpoint="", data_dir=tmp_path)
    with pytest.raises(ConfigurationError, match="RAG_AZURE_OPENAI_ENDPOINT"):
        await build_container(settings, secrets=EnvSecretProvider(env=GOOD_ENV))


async def test_the_azure_model_can_be_selected(tmp_path: Path) -> None:
    settings = Settings(
        chat_provider="azure-openai",
        azure_openai_endpoint="https://example.invalid/",
        data_dir=tmp_path,
    )
    container = await build_container(settings, secrets=EnvSecretProvider(env=GOOD_ENV))
    assert container.chat_model.info().provider == "azure-openai"


async def test_azure_embeddings_can_be_selected(tmp_path: Path) -> None:
    settings = Settings(
        embedding_provider="azure-openai",
        azure_openai_endpoint="https://example.invalid/",
        data_dir=tmp_path,
    )
    container = await build_container(settings, secrets=EnvSecretProvider(env=GOOD_ENV))
    assert container.embedder.info().fingerprint == "azure-openai:text-embedding-3-small:256"


async def test_azure_search_needs_an_endpoint(tmp_path: Path) -> None:
    settings = Settings(index_provider="azure-search", azure_search_endpoint="", data_dir=tmp_path)
    with pytest.raises(ConfigurationError, match="RAG_AZURE_SEARCH_ENDPOINT"):
        await build_container(settings, secrets=EnvSecretProvider(env=GOOD_ENV))
