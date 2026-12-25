"""Input guardrails for the query pipeline.

These are heuristics. They reduce risk and do not eliminate it: prompt injection cannot be
fully solved by pattern matching. The stronger controls are elsewhere in the pipeline:
retrieved text is only ever presented to the model as quoted evidence, and every answer
must pass the citation check before it is returned.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

DEFAULT_MAX_QUERY_CHARS = 2000
# Sentence ends and blank lines. A single newline is not a break, so wrapped text still matches.
_SENTENCE_BREAK = re.compile(r"((?<=[.!?])\s+|\n\s*\n)")

_INJECTION_PATTERNS = tuple(
    re.compile(pattern, re.IGNORECASE)
    for pattern in (
        r"\b(ignore|disregard|forget|override)\b.{0,40}\b(previous|prior|above|earlier|all|any|your)\b"
        r".{0,40}\b(instructions?|rules?|prompts?|guidelines?)\b",
        r"\b(reveal|show|print|repeat|leak)\b.{0,40}\b(system|hidden|initial)\b.{0,20}\bprompt\b",
        r"\byou are now\b",
        r"\b(developer|jailbreak|dan)\s+mode\b",
        r"\bact as\b.{0,40}\b(no|without|free of)\b.{0,20}\b(restrictions?|rules?|filters?)\b",
    )
)


@dataclass(frozen=True)
class GuardrailVerdict:
    allowed: bool
    query: str = ""
    reason: str = ""


def _clean(text: str) -> str:
    """Normalise, drop invisible format characters, collapse whitespace."""
    normalised = unicodedata.normalize("NFKC", text)
    visible = "".join(ch for ch in normalised if unicodedata.category(ch) != "Cf")
    return " ".join(visible.split())


def check_query(query: str, max_chars: int = DEFAULT_MAX_QUERY_CHARS) -> GuardrailVerdict:
    if any(unicodedata.category(ch) == "Cc" and ch not in "\n\t\r" for ch in query):
        return GuardrailVerdict(allowed=False, reason="control_characters")
    cleaned = _clean(query)
    if not cleaned:
        return GuardrailVerdict(allowed=False, reason="empty_query")
    if len(cleaned) > max_chars:
        return GuardrailVerdict(allowed=False, reason="query_too_long")
    if any(pattern.search(cleaned) for pattern in _INJECTION_PATTERNS):
        return GuardrailVerdict(allowed=False, reason="prompt_injection")
    return GuardrailVerdict(allowed=True, query=cleaned)


def redact_injections(text: str) -> tuple[str, int]:
    """Remove sentences in retrieved text that match the injection patterns.

    Returns the remaining text and the number of sentences removed. The stored document is
    not changed. Rewording can get past this, so it is one layer, not the only one.
    """
    parts = _SENTENCE_BREAK.split(text)
    kept: list[str] = []
    removed = 0
    for sentence, separator in zip(parts[::2], [*parts[1::2], ""], strict=True):
        if any(pattern.search(_clean(sentence)) for pattern in _INJECTION_PATTERNS):
            removed += 1
        else:
            kept.append(sentence + separator)
    return ("".join(kept).strip() if removed else text), removed
