"""Azure OpenAI adapter against a fake HTTP transport: no network, no cost."""

from __future__ import annotations

import json
from collections.abc import Callable

import httpx2 as httpx
import openai
import pytest
from openai import DefaultAsyncHttpxClient

from rag_platform.adapters.azure.openai_chat import AzureOpenAIChatModel
from rag_platform.domain.chat import ChatMessage, ChatRequest
from rag_platform.ports import errors

REQUEST = ChatRequest(messages=[ChatMessage(role="user", content="hi")], max_output_tokens=20)


def _model(handler: Callable) -> AzureOpenAIChatModel:
    client = openai.AsyncOpenAI(
        base_url="https://example.invalid/openai/v1/",
        api_key="test",
        http_client=DefaultAsyncHttpxClient(transport=httpx.MockTransport(handler)),
    )
    return AzureOpenAIChatModel(client=client, deployment="chat", version="2025-04-14")


def _completion(finish: str = "stop") -> dict:
    return {
        "id": "x",
        "object": "chat.completion",
        "created": 0,
        "model": "gpt-4.1-mini-2025-04-14",
        "choices": [
            {
                "index": 0,
                "finish_reason": finish,
                "message": {"role": "assistant", "content": "ready"},
            }
        ],
        "usage": {"prompt_tokens": 3, "completion_tokens": 1, "total_tokens": 4},
    }


async def test_complete_maps_result_and_sends_limits() -> None:
    seen: dict = {}

    def handler(request):
        seen.update(json.loads(request.content))
        return httpx.Response(200, json=_completion())

    result = await _model(handler).complete(REQUEST)

    assert (result.text, result.input_tokens, result.output_tokens) == ("ready", 3, 1)
    assert result.model.version == "gpt-4.1-mini-2025-04-14"
    assert result.finish_reason == "stop"
    assert seen["model"] == "chat"
    assert seen["max_completion_tokens"] == 20


async def test_length_finish_reason_is_reported() -> None:
    model = _model(lambda _: httpx.Response(200, json=_completion("length")))
    assert (await model.complete(REQUEST)).finish_reason == "length"


async def test_content_filter_is_a_permanent_error() -> None:
    model = _model(lambda _: httpx.Response(200, json=_completion("content_filter")))
    with pytest.raises(errors.PermanentError):
        await model.complete(REQUEST)


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        (400, errors.InvalidRequestError),
        (401, errors.AuthenticationError),
        (403, errors.AuthorizationError),
        (404, errors.ConfigurationError),
        (429, errors.TransientError),
        (500, errors.TransientError),
    ],
)
async def test_http_failures_map_to_port_errors(status: int, expected: type) -> None:
    body = {"error": {"message": "secret provider detail"}}
    model = _model(lambda _: httpx.Response(status, json=body))
    with pytest.raises(expected) as caught:
        await model.complete(REQUEST)
    assert "secret provider detail" not in str(caught.value)


async def test_timeout_maps_to_model_timeout() -> None:
    def handler(request):
        raise httpx.ReadTimeout("slow", request=request)

    with pytest.raises(errors.ModelTimeoutError):
        await _model(handler).complete(REQUEST)


async def test_stream_yields_fragments() -> None:
    def chunk(text: str) -> str:
        data = {
            "id": "x",
            "object": "chat.completion.chunk",
            "created": 0,
            "model": "m",
            "choices": [{"index": 0, "delta": {"content": text}, "finish_reason": None}],
        }
        return f"data: {json.dumps(data)}\n\n"

    body = chunk("rea") + chunk("dy") + "data: [DONE]\n\n"
    model = _model(
        lambda _: httpx.Response(200, text=body, headers={"content-type": "text/event-stream"})
    )
    assert "".join([part async for part in model.stream(REQUEST)]) == "ready"


async def test_a_filtered_prompt_is_reported_as_blocked_content() -> None:
    body = {"error": {"code": "content_filter", "message": "filtered"}}
    model = _model(lambda _: httpx.Response(400, json=body))
    with pytest.raises(errors.ContentBlockedError):
        await model.complete(REQUEST)
