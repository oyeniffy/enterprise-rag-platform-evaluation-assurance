"""Rerank result type."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from rag_platform.domain.retrieval import SearchCandidate


class RankedCandidate(BaseModel):
    """A candidate with a rerank relevance score normalised to 0..1."""

    model_config = ConfigDict(frozen=True)

    candidate: SearchCandidate
    score: float = Field(ge=0.0, le=1.0)
