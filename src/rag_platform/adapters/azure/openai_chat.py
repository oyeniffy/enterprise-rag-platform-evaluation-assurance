"""Azure OpenAI chat model, signed in with Entra ID (no API keys)."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Iterator
from contextlib import contextmanager
from typing import Any

import openai
from azure.core.exceptions import ClientAuthenticationError
from azure.identity.aio import DefaultAzureCredential, get_bearer_token_provider

from rag_platform.domain.chat import ChatRequest, ChatResult, ModelInfo
from rag_platform.ports.errors import (
    AuthenticationError,
    AuthorizationError,
    ConfigurationError,
    ContentBlockedError,
    InvalidRequestError,
    ModelTimeoutError,
    TransientError,
)

_SCOPE = "https://cognitiveservices.azure.com/.default"


@contextmanager
def _port_errors() -> Iterator[None]:
    """Map SDK failures onto port errors without copying provider messages."""
    try:
        yield
    except (TimeoutError, openai.APITimeoutError) as exc:
        raise ModelTimeoutError("model call exceeded its timeout") from exc
    except openai.RateLimitError as exc:
        header = exc.response.headers.get("retry-after", "")
        retry_after = float(header) if header.isdigit() else None
        raise TransientError("model is throttling requests", retry_after_s=retry_after) from exc
    except (openai.APIConnectionError, openai.InternalServerError) as exc:
        raise TransientError("model is temporarily unavailable") from exc
    except (ClientAuthenticationError, openai.AuthenticationError) as exc:
        raise AuthenticationError("could not sign in to the model service") from exc
    except openai.PermissionDeniedError as exc:
        raise AuthorizationError("not allowed to call the model") from exc
    except openai.NotFoundError as exc:
        raise ConfigurationError("model deployment or endpoint not found") from exc
    except openai.BadRequestError as exc:
        if exc.code == "content_filter":
            raise ContentBlockedError("the model's content filter blocked the prompt") from exc
        raise InvalidRequestError("the model rejected the request") from exc


class AzureOpenAIChatModel:
    def __init__(self, *, client: openai.AsyncOpenAI, deployment: str, version: str) -> None:
        self._client = client
        self._info = ModelInfo(provider="azure-openai", deployment=deployment, version=version)

    @classmethod
    def with_entra_id(cls, *, endpoint: str, deployment: str, version: str) -> AzureOpenAIChatModel:
        token_provider = get_bearer_token_provider(DefaultAzureCredential(), _SCOPE)
        client = openai.AsyncOpenAI(
            base_url=f"{endpoint.rstrip('/')}/openai/v1/", api_key=token_provider
        )
        return cls(client=client, deployment=deployment, version=version)

    def info(self) -> ModelInfo:
        return self._info

    def _arguments(self, request: ChatRequest) -> dict[str, Any]:
        return {
            "model": self._info.deployment,
            "messages": [{"role": m.role, "content": m.content} for m in request.messages],
            "max_completion_tokens": request.max_output_tokens,
            "temperature": request.temperature,
        }

    async def complete(self, request: ChatRequest) -> ChatResult:
        client = self._client.with_options(timeout=request.timeout_s, max_retries=0)
        with _port_errors():
            async with asyncio.timeout(request.timeout_s):
                response = await client.chat.completions.create(**self._arguments(request))
        choice = response.choices[0]
        if choice.finish_reason == "content_filter":
            raise ContentBlockedError("the model's content filter blocked the answer")
        usage = response.usage
        return ChatResult(
            text=choice.message.content or "",
            input_tokens=usage.prompt_tokens if usage else 0,
            output_tokens=usage.completion_tokens if usage else 0,
            model=self._info.model_copy(update={"version": response.model or self._info.version}),
            finish_reason="length" if choice.finish_reason == "length" else "stop",
        )

    async def stream(self, request: ChatRequest) -> AsyncIterator[str]:
        client = self._client.with_options(timeout=request.timeout_s, max_retries=0)
        with _port_errors():
            chunks = await client.chat.completions.create(**self._arguments(request), stream=True)
            async for chunk in chunks:
                if not chunk.choices:
                    continue
                if chunk.choices[0].finish_reason == "content_filter":
                    raise ContentBlockedError("the model's content filter blocked the answer")
                if text := chunk.choices[0].delta.content:
                    yield text
