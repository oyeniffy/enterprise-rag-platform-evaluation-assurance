"""A small stand-in for the Azure AI Search REST API, enough to run the index contract.

It understands only the filters the adapter sends. A real run is still needed to show the
service accepts them.
"""

from __future__ import annotations

import json
import math
import re
from typing import Any

import httpx2 as httpx

from rag_platform.adapters.azure.search_index import AzureSearchIndex

_EQUALS = re.compile(r"(tenant_id|version_id) eq '((?:[^']|'')*)'")
_PRINCIPAL = re.compile(r"p eq '((?:[^']|'')*)'")
_KEYS = re.compile(r"search\.in\(key, '([^']*)', ','\)")


def _matches(document: dict[str, Any], where: str) -> bool:
    keys = _KEYS.search(where)
    if keys:
        return document["key"] in keys[1].split(",")
    for name, value in _EQUALS.findall(where):
        if document[name] != value.replace("''", "'"):
            return False
    if "principals/any" in where:
        allowed = {value.replace("''", "'") for value in _PRINCIPAL.findall(where)}
        return bool(allowed & set(document["principals"]))
    return True


def _score(left: list[float], right: list[float]) -> float:
    norm = math.sqrt(sum(a * a for a in left) * sum(b * b for b in right))
    cosine = sum(a * b for a, b in zip(left, right, strict=True)) / norm if norm else 0.0
    return 1.0 / (2.0 - cosine)


def fake_azure_search_index(dimension: int = 64, fingerprint: str = "fp-1") -> AzureSearchIndex:
    documents: dict[str, dict[str, Any]] = {}

    def handle(request: httpx.Request) -> httpx.Response:
        assert request.headers["authorization"] == "Bearer test"
        body = json.loads(request.content)
        if request.method == "PUT":
            return httpx.Response(201, json=body)
        if request.url.path.endswith("/docs/index"):
            for action in body["value"]:
                kind = action.pop("@search.action")
                if kind == "delete":
                    documents.pop(action["key"], None)
                else:
                    documents[action["key"]] = action
            return httpx.Response(200, json={"value": []})
        found = [d for d in documents.values() if _matches(d, body.get("filter", ""))]
        if "vectorQueries" in body:
            vector = body["vectorQueries"][0]["vector"]
            found = [{**d, "@search.score": _score(vector, d["vector"])} for d in found]
            found.sort(key=lambda d: -d["@search.score"])
        return httpx.Response(200, json={"@odata.count": len(found), "value": found[: body["top"]]})

    async def token() -> str:
        return "test"

    return AzureSearchIndex(
        client=httpx.AsyncClient(
            base_url="https://example.invalid", transport=httpx.MockTransport(handle)
        ),
        token_provider=token,
        dimension=dimension,
        fingerprint=fingerprint,
        poll_interval_s=0,
    )
