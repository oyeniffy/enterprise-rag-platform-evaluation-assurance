import pytest

from rag_platform.domain.query import Citation
from rag_platform.services.query.citations import check_citations, extract_markers

ALLOWED = {
    1: Citation(marker=1, chunk_id="a", document_id="d1", version_id="v1"),
    2: Citation(marker=2, chunk_id="b", document_id="d2", version_id="v1"),
}


def test_valid_citation_is_accepted_and_mapped_to_its_chunk() -> None:
    result = check_citations("Staff get 25 days of leave [1].", ALLOWED)
    assert result.ok
    assert [c.chunk_id for c in result.citations] == ["a"]
    assert result.reason == ""


def test_citations_are_in_order_of_first_appearance_without_duplicates() -> None:
    result = check_citations("Second fact [2]. First fact [1]. Again [2].", ALLOWED)
    assert result.ok
    assert [c.marker for c in result.citations] == [2, 1]


def test_comma_separated_markers_are_read() -> None:
    assert extract_markers("Both agree [1, 2].") == [1, 2]
    assert check_citations("Both agree [1, 2].", ALLOWED).ok


def test_answer_without_citations_is_rejected() -> None:
    result = check_citations("Staff get 25 days of leave.", ALLOWED)
    assert not result.ok
    assert result.reason == "no_citations"


@pytest.mark.parametrize("text", ["Made up [3].", "Zero [0].", "Mixed [1] and [9]."])
def test_marker_outside_the_context_is_rejected(text: str) -> None:
    result = check_citations(text, ALLOWED)
    assert not result.ok
    assert result.reason == "invalid_citation"
    assert result.citations == ()


@pytest.mark.parametrize("text", ["see (1)", "list item 1.", "array[i]", "[a]", "[]"])
def test_non_marker_text_is_not_treated_as_a_citation(text: str) -> None:
    assert extract_markers(text) == []


def test_empty_context_rejects_everything() -> None:
    assert check_citations("Anything [1].", {}).reason == "invalid_citation"
    assert check_citations("Anything.", {}).reason == "no_citations"
