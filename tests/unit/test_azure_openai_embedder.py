"""Azure embedder against a fake HTTP transport: no network, no cost."""

from __future__ import annotations

import json
from collections.abc import Callable

import httpx2 as httpx
import openai
import pytest
from openai import DefaultAsyncHttpxClient

from rag_platform.adapters.azure.openai_embedder import AzureOpenAIEmbedder
from rag_platform.ports import errors


def _embedder(handler: Callable) -> AzureOpenAIEmbedder:
    client = openai.AsyncOpenAI(
        base_url="https://example.invalid/openai/v1/",
        api_key="test",
        http_client=DefaultAsyncHttpxClient(transport=httpx.MockTransport(handler)),
    )
    return AzureOpenAIEmbedder(
        client=client, deployment="embedding", model="text-embedding-3-small", dimension=8
    )


async def test_texts_are_batched_and_kept_in_order() -> None:
    batches: list[int] = []

    def handler(request):
        body = json.loads(request.content)
        assert body["dimensions"] == 8
        batches.append(len(body["input"]))
        data = [
            {"object": "embedding", "index": i, "embedding": [float(text)] * 8}
            for i, text in enumerate(body["input"])
        ]
        usage = {"prompt_tokens": 1, "total_tokens": 1}
        return httpx.Response(
            200, json={"object": "list", "model": "m", "usage": usage, "data": data[::-1]}
        )

    vectors = await _embedder(handler).embed([str(i) for i in range(70)])

    assert batches == [64, 6]
    assert [v[0] for v in vectors] == [float(i) for i in range(70)]


async def test_no_texts_means_no_call() -> None:
    def handler(request):
        raise AssertionError("should not be called")

    assert await _embedder(handler).embed([]) == []


async def test_a_refusal_maps_to_a_port_error() -> None:
    embedder = _embedder(lambda _: httpx.Response(403, json={"error": {"message": "x"}}))
    with pytest.raises(errors.AuthorizationError):
        await embedder.embed(["a"])
