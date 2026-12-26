"""Azure OpenAI embedder, signed in with Entra ID (no API keys)."""

from __future__ import annotations

from collections.abc import Sequence

import openai
from azure.identity.aio import DefaultAzureCredential, get_bearer_token_provider

from rag_platform.adapters.azure.openai_chat import port_errors
from rag_platform.ports.embedder import EmbedderInfo

_SCOPE = "https://cognitiveservices.azure.com/.default"
_BATCH = 64
_TIMEOUT_S = 30.0


class AzureOpenAIEmbedder:
    def __init__(
        self, *, client: openai.AsyncOpenAI, deployment: str, model: str, dimension: int
    ) -> None:
        self._client = client
        self._deployment = deployment
        self._info = EmbedderInfo(
            provider="azure-openai",
            model=model,
            dimension=dimension,
            # A different model or size must never be mixed into an existing index.
            fingerprint=f"azure-openai:{model}:{dimension}",
        )

    @classmethod
    def with_entra_id(
        cls, *, endpoint: str, deployment: str, model: str, dimension: int
    ) -> AzureOpenAIEmbedder:
        token_provider = get_bearer_token_provider(DefaultAzureCredential(), _SCOPE)
        client = openai.AsyncOpenAI(
            base_url=f"{endpoint.rstrip('/')}/openai/v1/", api_key=token_provider
        )
        return cls(client=client, deployment=deployment, model=model, dimension=dimension)

    def info(self) -> EmbedderInfo:
        return self._info

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        client = self._client.with_options(timeout=_TIMEOUT_S, max_retries=2)
        vectors: list[list[float]] = []
        for start in range(0, len(texts), _BATCH):
            with port_errors():
                response = await client.embeddings.create(
                    model=self._deployment,
                    input=list(texts[start : start + _BATCH]),
                    dimensions=self._info.dimension,
                    encoding_format="float",
                )
            ordered = sorted(response.data, key=lambda item: item.index)
            vectors.extend(item.embedding for item in ordered)
        return vectors
