"""Query pipeline result types."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from rag_platform.domain.chat import ModelInfo

QueryStatus = Literal["answered", "abstained", "blocked"]


class Citation(BaseModel):
    """A marker in the answer text mapped back to the exact chunk it came from."""

    model_config = ConfigDict(frozen=True)

    marker: int = Field(ge=1)
    chunk_id: str
    document_id: str
    version_id: str
    source_location: str = ""


class QueryAnswer(BaseModel):
    """`reason` is a stable machine-readable code, empty when the query was answered."""

    model_config = ConfigDict(frozen=True)

    status: QueryStatus
    reason: str = ""
    text: str = ""
    citations: list[Citation] = Field(default_factory=list)
    model: ModelInfo | None = None
    input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)
