"""Core domain dataclasses and enumerations for LitMesh PRISMA Federator."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class RunStatus(str, Enum):
    ANSWERED = "answered"
    PARTIAL = "partial"
    INSUFFICIENT = "insufficient_evidence"
    INPUT_ERROR = "input_error"


class FieldState(str, Enum):
    REPORTED = "reported"
    NOT_REPORTED = "not_reported"
    UNKNOWN = "unknown"
    CONFLICT = "source_conflict"


class MatchTier(str, Enum):
    SINGLETON = "singleton"
    EXACT_DOI = "exact_doi"
    EXACT_PMID = "exact_pmid"
    EXACT_PMCID = "exact_pmcid"
    EXACT_ARXIV = "exact_arxiv"
    PREPRINT_PUBLISHED = "preprint_to_published"
    FUZZY_BIBLIO = "fuzzy_title_author_year"


class ExclusionCode(str, Enum):
    DUP = "E_DUP"
    RETRACTED = "E_RET"
    UNRESOLVABLE_META = "E_META"
    OUT_OF_SCOPE_POP = "E_POP"
    OUT_OF_SCOPE_INT = "E_INT"
    OUT_OF_SCOPE_OUT = "E_OUT"
    INELIGIBLE_DESIGN = "E_DES"
    OUTSIDE_WINDOW = "E_TIME"
    LANGUAGE_BARRIER = "E_LANG"


@dataclass(frozen=True, slots=True)
class VerbatimSpan:
    evidence_id: str
    source_file: str
    locator: str
    quote: str
    kind: str = "text"

    def to_record(self) -> dict[str, str]:
        return {
            "evidence_id": self.evidence_id,
            "source_file": self.source_file,
            "locator": self.locator,
            "paragraph_id": self.locator,
            "quote": self.quote,
        }


@dataclass(slots=True)
class RawRecord:
    raw_id: str
    database: str
    source_file: str
    locator: str
    title: str = ""
    authors: list[str] = field(default_factory=list)
    year: int | None = None
    journal: str = ""
    doi: str = ""
    pmid: str = ""
    pmcid: str = ""
    arxiv_id: str = ""
    abstract: str = ""
    doc_type: str = "article"
    volume: str = ""
    issue: str = ""
    pages: str = ""
    retracted: bool = False
    query_id: str = ""
    raw_snippet: str = ""
    extra_identifiers: dict[str, str] = field(default_factory=dict)


@dataclass(slots=True)
class QueryItem:
    query_id: str
    database: str
    query_string: str
    iteration: int = 1
    hits: int | None = None
    source_file: str = "case.json"
    locator: str = "queries"


@dataclass(slots=True)
class DbEvent:
    database: str
    status: str
    note: str
    source_file: str = "case.json"
    excluded_from_overlap: bool = True


@dataclass(slots=True)
class RefEdge:
    citing: str
    cited: str
    source_file: str = "case.json"


@dataclass(slots=True)
class ContractFieldSpec:
    name: str
    declared_type: str
    description: str
    semantic_slot: str
    path_target: str = ""


@dataclass(slots=True)
class CaseContext:
    case_id: str
    topic_title: str
    task_instruction: str
    case_path: str
    input_root: str
    allowed_statuses: tuple[str, ...]
    contract_specs: list[ContractFieldSpec]
    raw_contract: Any
    input_files: list[str]
    file_texts: dict[str, str]
    paragraphs: list[tuple[str, str, str]]  # (paragraph_id, source_file, text)
    raw_records: list[RawRecord]
    queries: list[QueryItem]
    db_events: list[DbEvent]
    ref_edges: list[RefEdge]
    encoding_notices: list[dict[str, str]]
    parse_warnings: list[dict[str, str]]
    case_missing: bool = False
    case_empty: bool = False
    discovered_dois: set[str] = field(default_factory=set)
