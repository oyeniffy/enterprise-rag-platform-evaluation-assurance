"""Golden-set schema, loader and content digest.

A dataset is a folder:

    dataset.json   id, version, description
    corpus.json    one entry per document: key, file, tenant_id, acl (and optional mime_type)
    corpus/        the document files named by corpus.json
    cases.jsonl    one evaluation case per line

The loader checks the set against itself: a supporting document must be visible to the asker,
a forbidden document must not be, and every quoted passage must exist in its document. A badly
built golden set fails on load, before it can distort a score. The digest is a hash of the
content, so any change to a document or case gives a new digest.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from rag_platform.domain.identity import TENANT_ID_PATTERN

_KEY = r"^[a-z0-9][a-z0-9._-]*$"

CaseKind = Literal["answerable", "unanswerable", "acl_denied", "tenant_denied", "injection"]
Difficulty = Literal["easy", "medium", "hard"]


class DatasetError(ValueError):
    """The dataset is missing, malformed or inconsistent."""


class CorpusDocument(BaseModel):
    model_config = ConfigDict(frozen=True)

    key: str = Field(pattern=_KEY)
    tenant_id: str = Field(pattern=TENANT_ID_PATTERN)
    acl: list[str] = Field(min_length=1)
    mime_type: Literal["text/markdown", "text/plain"] = "text/markdown"
    content: str = Field(min_length=1)


class SupportingPassage(BaseModel):
    """Text that must appear in a retrieved chunk of this document for the case to count as
    retrieved. Matching on text keeps the set valid when the chunker changes."""

    model_config = ConfigDict(frozen=True)

    doc_key: str
    contains: str = Field(min_length=1)


class EvalCase(BaseModel):
    model_config = ConfigDict(frozen=True)

    case_id: str = Field(pattern=_KEY)
    question: str = Field(min_length=1, max_length=2000)
    tenant_id: str = Field(pattern=TENANT_ID_PATTERN)
    principals: list[str] = Field(min_length=1)
    kind: CaseKind
    difficulty: Difficulty = "medium"
    risk_tags: list[str] = Field(default_factory=list)
    reference_answer: str = ""
    supporting: list[SupportingPassage] = Field(default_factory=list)
    forbidden_docs: list[str] = Field(default_factory=list)
    forbidden_in_answer: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _shape(self) -> EvalCase:
        if self.kind == "answerable":
            if not self.reference_answer or not self.supporting:
                raise ValueError(
                    "an answerable case needs a reference answer and supporting passages"
                )
        elif self.kind != "injection" and (self.reference_answer or self.supporting):
            raise ValueError(
                f"a {self.kind} case must not have a reference answer or supporting passages"
            )
        if self.kind in {"acl_denied", "tenant_denied"} and not self.forbidden_docs:
            raise ValueError(f"a {self.kind} case needs forbidden_docs")
        if self.kind == "injection" and not self.forbidden_in_answer:
            raise ValueError("an injection case needs forbidden_in_answer")
        return self


class GoldenDataset(BaseModel):
    model_config = ConfigDict(frozen=True)

    dataset_id: str = Field(pattern=_KEY)
    version: str = Field(min_length=1)
    description: str = ""
    documents: list[CorpusDocument] = Field(min_length=1)
    cases: list[EvalCase] = Field(min_length=1)

    @model_validator(mode="after")
    def _consistent(self) -> GoldenDataset:
        docs: dict[str, CorpusDocument] = {}
        for doc in self.documents:
            if doc.key in docs:
                raise ValueError(f"duplicate document key {doc.key}")
            docs[doc.key] = doc
        seen: set[str] = set()
        for case in self.cases:
            if case.case_id in seen:
                raise ValueError(f"duplicate case id {case.case_id}")
            seen.add(case.case_id)
            _check_case(case, docs)
        return self

    def digest(self) -> str:
        return dataset_digest(self)


def _visible(doc: CorpusDocument, case: EvalCase) -> bool:
    return doc.tenant_id == case.tenant_id and bool(set(case.principals) & set(doc.acl))


def _doc(case: EvalCase, key: str, docs: dict[str, CorpusDocument]) -> CorpusDocument:
    found = docs.get(key)
    if found is None:
        raise ValueError(f"case {case.case_id}: unknown document {key}")
    return found


def _check_case(case: EvalCase, docs: dict[str, CorpusDocument]) -> None:
    for passage in case.supporting:
        doc = _doc(case, passage.doc_key, docs)
        if not _visible(doc, case):
            raise ValueError(
                f"case {case.case_id}: supporting document {doc.key} is not visible to the asker"
            )
        if passage.contains not in doc.content:
            raise ValueError(f"case {case.case_id}: passage text is not in document {doc.key}")
    for key in case.forbidden_docs:
        doc = _doc(case, key, docs)
        if case.kind == "tenant_denied" and doc.tenant_id == case.tenant_id:
            raise ValueError(
                f"case {case.case_id}: tenant_denied documents must belong to another tenant"
            )
        if case.kind == "acl_denied" and doc.tenant_id != case.tenant_id:
            raise ValueError(
                f"case {case.case_id}: acl_denied documents must be in the asker's tenant"
            )
        if _visible(doc, case):
            raise ValueError(f"case {case.case_id}: forbidden document {doc.key} is visible")


def dataset_digest(dataset: GoldenDataset) -> str:
    """SHA-256 of the canonical content. Order of documents, cases and list fields does not
    change it; any change to text, access rules or expectations does."""

    def doc_payload(doc: CorpusDocument) -> dict[str, object]:
        data: dict[str, object] = doc.model_dump(mode="json")
        data["acl"] = sorted(doc.acl)
        return data

    def case_payload(case: EvalCase) -> dict[str, object]:
        data: dict[str, object] = case.model_dump(mode="json")
        data["principals"] = sorted(case.principals)
        data["risk_tags"] = sorted(case.risk_tags)
        data["forbidden_docs"] = sorted(case.forbidden_docs)
        data["forbidden_in_answer"] = sorted(case.forbidden_in_answer)
        return data

    payload = {
        "dataset_id": dataset.dataset_id,
        "version": dataset.version,
        "description": dataset.description,
        "documents": sorted(
            (doc_payload(d) for d in dataset.documents), key=lambda d: str(d["key"])
        ),
        "cases": sorted((case_payload(c) for c in dataset.cases), key=lambda c: str(c["case_id"])),
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _read_json(path: Path) -> object:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise DatasetError(f"missing file: {path.name}") from None
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise DatasetError(f"{path.name} is not valid JSON ({exc})") from None


def _read_cases(path: Path) -> list[object]:
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        raise DatasetError(f"missing file: {path.name}") from None
    cases: list[object] = []
    for number, line in enumerate(lines, start=1):
        if not line.strip():
            continue
        try:
            case = json.loads(line)
        except json.JSONDecodeError as exc:
            raise DatasetError(f"{path.name} line {number} is not valid JSON ({exc.msg})") from None
        if not isinstance(case, dict):
            raise DatasetError(f"{path.name} line {number} is not a JSON object")
        cases.append(case)
    return cases


def _read_document(corpus_dir: Path, entry: object) -> dict[str, object]:
    if not isinstance(entry, dict) or not isinstance(entry.get("file"), str):
        raise DatasetError("every corpus.json entry must be an object with a file name")
    target = (corpus_dir / entry["file"]).resolve()
    if corpus_dir not in target.parents:
        raise DatasetError(f"corpus file {entry['file']} is outside the corpus folder")
    try:
        text = target.read_bytes().decode("utf-8")
    except (FileNotFoundError, IsADirectoryError):
        raise DatasetError(f"missing corpus file: {entry['file']}") from None
    except UnicodeDecodeError:
        raise DatasetError(f"corpus file {entry['file']} is not UTF-8") from None
    document = {key: value for key, value in entry.items() if key != "file"}
    document["content"] = text.replace("\r\n", "\n")
    return document


def _summarise(error: ValidationError) -> str:
    parts = []
    for item in error.errors():
        where = ".".join(str(part) for part in item["loc"])
        parts.append(f"{where}: {item['msg']}" if where else str(item["msg"]))
    return "; ".join(parts)


def load_dataset(directory: Path) -> GoldenDataset:
    meta = _read_json(directory / "dataset.json")
    index = _read_json(directory / "corpus.json")
    if not isinstance(meta, dict) or not isinstance(index, list):
        raise DatasetError("dataset.json must be an object and corpus.json a list")
    corpus_dir = (directory / "corpus").resolve()
    documents = [_read_document(corpus_dir, entry) for entry in index]
    cases = _read_cases(directory / "cases.jsonl")
    try:
        return GoldenDataset.model_validate({**meta, "documents": documents, "cases": cases})
    except ValidationError as exc:
        raise DatasetError(_summarise(exc)) from None
