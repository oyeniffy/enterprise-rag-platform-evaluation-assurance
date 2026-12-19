"""Citation check: an answer is only returned if it is grounded in the context it was given.

Rules: the answer cites at least one passage, and every marker it cites exists in the
context that was sent to the model. This proves the citations are real and traceable to
retrieved chunks. It does not prove the cited passage supports the claim; that is measured by
the evaluation harness, not enforced here.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field

from rag_platform.domain.query import Citation

_MARKER_GROUP = re.compile(r"\[(\d+(?:\s*,\s*\d+)*)\]")


@dataclass(frozen=True)
class CitationCheck:
    ok: bool
    citations: tuple[Citation, ...] = field(default_factory=tuple)
    reason: str = ""


def extract_markers(text: str) -> list[int]:
    """Distinct markers in order of first appearance, including forms like [1, 2]."""
    found: list[int] = []
    for group in _MARKER_GROUP.findall(text):
        for raw in group.split(","):
            marker = int(raw)
            if marker not in found:
                found.append(marker)
    return found


def check_citations(answer_text: str, allowed: Mapping[int, Citation]) -> CitationCheck:
    markers = extract_markers(answer_text)
    if not markers:
        return CitationCheck(ok=False, reason="no_citations")
    if any(marker not in allowed for marker in markers):
        return CitationCheck(ok=False, reason="invalid_citation")
    return CitationCheck(ok=True, citations=tuple(allowed[marker] for marker in markers))
