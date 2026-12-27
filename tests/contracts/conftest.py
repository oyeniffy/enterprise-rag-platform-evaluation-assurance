"""Adapter factories for the contract suites.

To run the contracts against a new adapter, add its name to the `params` list of the
matching fixture and return a factory that builds it. The test modules do not change.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import jwt
import pytest
from pydantic import SecretStr

from rag_platform.adapters.local.dev_tokens import DevTokenValidator
from rag_platform.adapters.local.env_secrets import EnvSecretProvider
from rag_platform.adapters.local.filesystem_blob import FilesystemBlobStore
from rag_platform.adapters.local.hash_embedder import HashEmbedder
from rag_platform.adapters.local.memory_index import InMemoryVectorIndex
from rag_platform.adapters.local.memory_metadata import InMemoryMetadataStore
from rag_platform.adapters.local.memory_queue import InMemoryJobQueue
from rag_platform.adapters.local.mock_chat import MockChatModel
from rag_platform.adapters.local.text_parser import TextParser
from rag_platform.ports.auth import TokenValidator
from rag_platform.ports.blob_store import BlobStore
from rag_platform.ports.chat_model import ChatModel
from rag_platform.ports.embedder import Embedder
from rag_platform.ports.job_queue import JobQueue
from rag_platform.ports.metadata_store import MetadataStore
from rag_platform.ports.parser import DocumentParser
from rag_platform.ports.secrets import SecretProvider
from rag_platform.ports.vector_index import VectorIndex
from tests.fake_search import fake_azure_search_index

DEV_SECRET = "d" * 48
ISSUER = "contract-issuer"
AUDIENCE = "contract-audience"


class FakeClock:
    def __init__(self, start: float = 1000.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture(params=["local-hash"])
def make_embedder(request: pytest.FixtureRequest) -> Callable[[int], Embedder]:
    return lambda dimension=64: HashEmbedder(dimension)


@pytest.fixture(params=["local-mock"])
def make_chat_model(request: pytest.FixtureRequest) -> Callable[..., ChatModel]:
    return lambda delay_s=0.0: MockChatModel(delay_s=delay_s)


@pytest.fixture(params=["memory", "azure-search"])
def make_index(request: pytest.FixtureRequest) -> Callable[..., VectorIndex]:
    if request.param == "azure-search":
        return fake_azure_search_index
    return lambda dimension=64, fingerprint="fp-1": InMemoryVectorIndex(
        dimension=dimension, fingerprint=fingerprint
    )


@pytest.fixture(params=["local-text"])
def make_parser(request: pytest.FixtureRequest) -> Callable[[], DocumentParser]:
    return TextParser


@pytest.fixture(params=["filesystem"])
def make_blob_store(request: pytest.FixtureRequest, tmp_path: Path) -> Callable[[], BlobStore]:
    return lambda: FilesystemBlobStore(tmp_path / "blobs")


@pytest.fixture(params=["memory"])
def make_metadata_store(request: pytest.FixtureRequest) -> Callable[[], MetadataStore]:
    return InMemoryMetadataStore


@pytest.fixture(params=["memory"])
def make_queue(request: pytest.FixtureRequest, clock: FakeClock) -> Callable[..., JobQueue]:
    return lambda max_attempts=3: InMemoryJobQueue(max_attempts=max_attempts, clock=clock)


@pytest.fixture(params=["env"])
def make_secrets(request: pytest.FixtureRequest) -> Callable[[dict[str, str]], SecretProvider]:
    return lambda values: EnvSecretProvider(env=values)


@pytest.fixture(params=["dev-hs256"])
def auth(request: pytest.FixtureRequest) -> tuple[TokenValidator, Callable[..., str]]:
    """A validator plus a function that issues tokens for it.

    `issue(**overrides)` builds a valid token; an override of None removes that claim.
    """
    validator = DevTokenValidator(
        secret=SecretStr(DEV_SECRET), issuer=ISSUER, audience=AUDIENCE, profile="local"
    )

    def issue(**overrides: Any) -> str:
        now = int(time.time())
        claims: dict[str, Any] = {
            "sub": "user-1",
            "tid": "tenant-a",
            "iss": ISSUER,
            "aud": AUDIENCE,
            "iat": now,
            "exp": now + 3600,
            "groups": ["g1", "g2"],
            "roles": ["reader"],
        }
        claims.update(overrides)
        claims = {key: value for key, value in claims.items() if value is not None}
        return jwt.encode(claims, DEV_SECRET, algorithm="HS256")

    return validator, issue
