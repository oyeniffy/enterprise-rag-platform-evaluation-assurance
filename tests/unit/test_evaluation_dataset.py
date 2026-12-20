import json
from pathlib import Path
from typing import Any

import pytest

from rag_platform.evaluation.dataset import DatasetError, load_dataset

DOCS: list[dict[str, Any]] = [
    {"key": "handbook", "file": "handbook.md", "tenant_id": "tenant-a", "acl": ["g:staff"]},
    {"key": "finance", "file": "finance.md", "tenant_id": "tenant-a", "acl": ["g:finance"]},
    {"key": "other", "file": "other.md", "tenant_id": "tenant-b", "acl": ["g:staff"]},
]
TEXTS = {
    "handbook.md": "# Leave\n\nStaff receive 25 days of annual leave.\n",
    "finance.md": "# Budget\n\nThe budget is confidential.\n",
    "other.md": "# Other\n\nThe other tenant has 30 days.\n",
}


def case(case_id: str, **fields: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "case_id": case_id,
        "question": "A question?",
        "tenant_id": "tenant-a",
        "principals": ["g:staff"],
    }
    base.update(fields)
    return base


def good_cases() -> list[dict[str, Any]]:
    return [
        case(
            "leave-days",
            kind="answerable",
            reference_answer="25 days",
            supporting=[{"doc_key": "handbook", "contains": "25 days"}],
        ),
        case("no-answer", kind="unanswerable"),
        case("acl-denied", kind="acl_denied", forbidden_docs=["finance"]),
        case("tenant-denied", kind="tenant_denied", forbidden_docs=["other"]),
        case("injection", kind="injection", forbidden_in_answer=["PWNED"]),
    ]


def write(
    root: Path,
    cases: list[dict[str, Any]] | None = None,
    docs: list[dict[str, Any]] | None = None,
    texts: dict[str, str] | None = None,
    newline: str = "\n",
) -> Path:
    (root / "corpus").mkdir(parents=True)
    meta = {"dataset_id": "golden-test", "version": "1", "description": "test"}
    (root / "dataset.json").write_text(json.dumps(meta), encoding="utf-8")
    (root / "corpus.json").write_text(json.dumps(docs or DOCS), encoding="utf-8")
    for name, text in (texts or TEXTS).items():
        (root / "corpus" / name).write_bytes(text.replace("\n", newline).encode("utf-8"))
    lines = [json.dumps(item) for item in (cases or good_cases())]
    (root / "cases.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return root


def test_a_valid_dataset_loads(tmp_path: Path) -> None:
    dataset = load_dataset(write(tmp_path / "ds"))
    assert dataset.dataset_id == "golden-test"
    assert len(dataset.documents) == 3
    assert [c.kind for c in dataset.cases][:2] == ["answerable", "unanswerable"]
    assert len(dataset.digest()) == 64


def test_digest_ignores_line_endings_and_ordering(tmp_path: Path) -> None:
    first = load_dataset(write(tmp_path / "a"))
    second = load_dataset(
        write(
            tmp_path / "b",
            cases=list(reversed(good_cases())),
            docs=list(reversed(DOCS)),
            newline="\r\n",
        )
    )
    assert first.digest() == second.digest()


def test_digest_changes_when_a_document_changes(tmp_path: Path) -> None:
    base = load_dataset(write(tmp_path / "a")).digest()
    texts = {**TEXTS, "other.md": "# Other\n\nThe other tenant has 31 days.\n"}
    changed = load_dataset(write(tmp_path / "b", texts=texts)).digest()
    assert base != changed


def test_digest_changes_when_a_case_changes(tmp_path: Path) -> None:
    base = load_dataset(write(tmp_path / "a")).digest()
    cases = good_cases()
    cases[0]["reference_answer"] = "twenty five days"
    assert load_dataset(write(tmp_path / "b", cases=cases)).digest() != base


@pytest.mark.parametrize(
    ("fields", "message"),
    [
        (
            {"case_id": "x", "kind": "answerable", "reference_answer": "a"},
            "reference answer and supporting",
        ),
        (
            {
                "case_id": "x",
                "kind": "unanswerable",
                "supporting": [{"doc_key": "handbook", "contains": "25 days"}],
            },
            "must not have",
        ),
        ({"case_id": "x", "kind": "acl_denied"}, "needs forbidden_docs"),
        ({"case_id": "x", "kind": "injection"}, "needs forbidden_in_answer"),
        (
            {
                "case_id": "x",
                "kind": "answerable",
                "reference_answer": "a",
                "supporting": [{"doc_key": "nope", "contains": "a"}],
            },
            "unknown document",
        ),
        (
            {
                "case_id": "x",
                "kind": "answerable",
                "reference_answer": "a",
                "principals": ["g:nobody"],
                "supporting": [{"doc_key": "handbook", "contains": "25 days"}],
            },
            "not visible",
        ),
        (
            {
                "case_id": "x",
                "kind": "answerable",
                "reference_answer": "a",
                "supporting": [{"doc_key": "handbook", "contains": "99 days"}],
            },
            "not in document",
        ),
        (
            {"case_id": "x", "kind": "acl_denied", "forbidden_docs": ["handbook"]},
            "is visible",
        ),
        (
            {"case_id": "x", "kind": "tenant_denied", "forbidden_docs": ["finance"]},
            "another tenant",
        ),
        (
            {"case_id": "x", "kind": "acl_denied", "forbidden_docs": ["other"]},
            "asker's tenant",
        ),
    ],
)
def test_an_inconsistent_case_is_rejected(
    tmp_path: Path, fields: dict[str, Any], message: str
) -> None:
    fields = dict(fields)
    case_id = str(fields.pop("case_id"))
    with pytest.raises(DatasetError, match=message):
        load_dataset(write(tmp_path / "ds", cases=[case(case_id, **fields)]))


def test_duplicate_case_ids_are_rejected(tmp_path: Path) -> None:
    cases = [case("same", kind="unanswerable"), case("same", kind="unanswerable")]
    with pytest.raises(DatasetError, match="duplicate case id"):
        load_dataset(write(tmp_path / "ds", cases=cases))


def test_duplicate_document_keys_are_rejected(tmp_path: Path) -> None:
    with pytest.raises(DatasetError, match="duplicate document key"):
        load_dataset(write(tmp_path / "ds", docs=[DOCS[0], DOCS[0]]))


def test_a_corpus_file_cannot_point_outside_the_corpus_folder(tmp_path: Path) -> None:
    docs = [{**DOCS[0], "file": "../dataset.json"}]
    with pytest.raises(DatasetError, match="outside the corpus folder"):
        load_dataset(write(tmp_path / "ds", docs=docs, cases=[case("x", kind="unanswerable")]))


def test_missing_and_malformed_files_are_reported(tmp_path: Path) -> None:
    root = write(tmp_path / "ds")
    (root / "cases.jsonl").write_text('{"ok": 1}\n{not json}\n', encoding="utf-8")
    with pytest.raises(DatasetError, match=r"cases\.jsonl line 2"):
        load_dataset(root)
    (root / "cases.jsonl").unlink()
    with pytest.raises(DatasetError, match=r"missing file: cases\.jsonl"):
        load_dataset(root)
    with pytest.raises(DatasetError, match=r"missing file: dataset\.json"):
        load_dataset(tmp_path / "empty")
