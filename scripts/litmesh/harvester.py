"""Multi-topology case discovery and offline multi-format bibliographic harvester."""

from __future__ import annotations

import csv
import io
import json
import re
import xml.etree.ElementTree as ET
import zlib
from pathlib import Path
from typing import Any

from .dialects import canonical_db_name
from .models import (
    CaseContext,
    ContractFieldSpec,
    DbEvent,
    QueryItem,
    RawRecord,
    RefEdge,
)

ASSETS_DIR = Path(__file__).resolve().parents[2] / "assets"

DOI_PATTERN = re.compile(r"\b(10\.\d{4,9}/[-._;()/:A-Za-z0-9]+)\b", re.IGNORECASE)
PMID_PATTERN = re.compile(r"\bPMID[:\s#]*(\d{6,9})\b", re.IGNORECASE)
PMCID_PATTERN = re.compile(r"\b(PMC\d{5,9})\b", re.IGNORECASE)
ARXIV_PATTERN = re.compile(r"\barXiv[:\s]*(\d{4}\.\d{4,5}(?:v\d+)?)\b", re.IGNORECASE)
RETRACTED_PATTERN = re.compile(r"\b(retracted|retraction\s+notice|withdrawn\s+by\s+publisher)\b", re.IGNORECASE)

IGNORED_DIRS = {"__pycache__", ".git", ".venv", "work", "output"}
TEMPLATE_FILE_MARKERS = ("overlay", "judgement", "judgment", "draft", "agent_tasks", ".example.")
SUPPORTED_SUFFIXES = {
    ".json", ".jsonl", ".ndjson", ".csv", ".tsv", ".bib", ".ris",
    ".xml", ".md", ".txt", ".pdf",
}


def normalize_doi(raw: str) -> str:
    s = (raw or "").strip()
    if not s:
        return ""
    s = re.sub(r"^https?://(?:dx\.)?doi\.org/", "", s, flags=re.IGNORECASE)
    s = re.sub(r"^doi:\s*", "", s, flags=re.IGNORECASE)
    s = s.strip().rstrip(".,;)]}>")
    m = DOI_PATTERN.search(s)
    return m.group(1).lower().rstrip(".,;)]}>") if m else ""


def normalize_arxiv(raw: str) -> str:
    s = (raw or "").strip()
    if not s:
        return ""
    s = re.sub(r"^https?://arxiv\.org/(?:abs|pdf)/", "", s, flags=re.IGNORECASE)
    s = re.sub(r"^arxiv:\s*", "", s, flags=re.IGNORECASE)
    s = re.sub(r"\.pdf$", "", s, flags=re.IGNORECASE)
    m = re.search(r"(\d{4}\.\d{4,5})(?:v\d+)?", s)
    return m.group(1) if m else ""


def parse_year(val: Any) -> int | None:
    if isinstance(val, int) and 1800 <= val <= 2100:
        return val
    if isinstance(val, str):
        m = re.search(r"\b(19\d{2}|20\d{2})\b", val)
        if m:
            return int(m.group(1))
    if isinstance(val, dict):
        dp = val.get("date-parts")
        if isinstance(dp, list) and dp and isinstance(dp[0], list) and dp[0]:
            return parse_year(dp[0][0])
    return None


def decode_bytes_safely(raw: bytes, rel_name: str, notices: list[dict[str, str]]) -> str:
    for enc in ("utf-8-sig", "utf-8", "gb18030", "latin-1"):
        try:
            text = raw.decode(enc)
            if enc not in ("utf-8-sig", "utf-8"):
                notices.append({"source_file": rel_name, "detected_encoding": enc, "detail": f"fallback decoded via {enc}"})
            return text
        except UnicodeDecodeError:
            continue
    notices.append({"source_file": rel_name, "detected_encoding": "utf-8-replace", "detail": "lossy decode applied"})
    return raw.decode("utf-8", errors="replace")


def extract_pdf_text_offline(path: Path, rel_name: str, warnings: list[dict[str, str]]) -> str:
    try:
        import fitz  # type: ignore  # noqa: PLC0415

        doc = fitz.open(str(path))
        chunks = [page.get_text("text") for page in doc]
        doc.close()
        text = "\n".join(c for c in chunks if c.strip())
        if text.strip():
            return text
    except ImportError:
        pass
    except OSError as exc:
        warnings.append({"source_file": rel_name, "kind": "pdf_read_error", "detail": str(exc)})

    try:
        import pypdf  # type: ignore  # noqa: PLC0415

        reader = pypdf.PdfReader(str(path))
        chunks = [(pg.extract_text() or "") for pg in reader.pages]
        text = "\n".join(c for c in chunks if c.strip())
        if text.strip():
            return text
    except ImportError:
        pass
    except OSError as exc:
        warnings.append({"source_file": rel_name, "kind": "pdf_read_error", "detail": str(exc)})

    # Pure stdlib fallback for uncompressed or FlateDecode text streams
    try:
        blob = path.read_bytes()
    except OSError as exc:
        warnings.append({"source_file": rel_name, "kind": "pdf_read_error", "detail": str(exc)})
        return ""

    extracted: list[str] = []
    for m in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", blob, flags=re.DOTALL):
        payload = m.group(1)
        try:
            decoded = zlib.decompress(payload)
        except zlib.error:
            decoded = payload
        for lit in re.findall(rb"\(([^()\\]{4,240})\)", decoded):
            seg = lit.decode("latin-1", errors="ignore").strip()
            if sum(ch.isalnum() for ch in seg) >= 4:
                extracted.append(seg)
    combined = "\n".join(extracted).strip()
    if not combined:
        warnings.append(
            {
                "source_file": rel_name,
                "kind": "pdf_no_text_layer",
                "detail": "PDF contains no extractable text layer offline; requires ocr-tool or pdf-render-tool",
            }
        )
    return combined


def _load_routing_rules() -> list[tuple[list[str], str]]:
    rp = ASSETS_DIR / "contract_routing.json"
    if not rp.is_file():
        return []
    data = json.loads(rp.read_text(encoding="utf-8"))
    return [(item["patterns"], item["slot"]) for item in data.get("ordered_rules", [])]


def resolve_semantic_slot(key_name: str, rules: list[tuple[list[str], str]]) -> str:
    low = key_name.strip().lower()
    for pats, slot in rules:
        if any(p in low for p in pats):
            return slot
    return "generic_structured"


def _extract_path_target(spec_val: Any) -> str:
    if isinstance(spec_val, dict):
        t = str(spec_val.get("type") or "").lower()
        p = str(spec_val.get("path") or spec_val.get("file") or spec_val.get("target") or "").strip()
        if t == "path" or p:
            return p or f"/app/output/{spec_val.get('name', 'deliverable.md')}"
    if isinstance(spec_val, str):
        m = re.search(r"(/app/output/[A-Za-z0-9_.\-/]+)", spec_val)
        if m:
            return m.group(1)
    return ""


def parse_output_contract(raw_contract: Any) -> tuple[list[ContractFieldSpec], tuple[str, ...]]:
    rules = _load_routing_rules()
    specs: list[ContractFieldSpec] = []
    allowed_statuses: list[str] = []

    def _register_status_hint(val: Any) -> None:
        if isinstance(val, dict):
            enum_vals = val.get("enum") or val.get("allowed") or []
            if isinstance(enum_vals, list):
                for ev in enum_vals:
                    s = str(ev).strip()
                    if s and s not in allowed_statuses:
                        allowed_statuses.append(s)
            desc = str(val.get("description") or "")
        else:
            desc = str(val or "")
        if "|" in desc:
            for part in desc.split("|"):
                tok = re.sub(r"[^a-zA-Z0-9_]", "", part.strip())
                if tok and len(tok) <= 32 and tok not in allowed_statuses:
                    allowed_statuses.append(tok)

    match raw_contract:
        case {"properties": dict() as props}:
            for k, v in props.items():
                if not isinstance(k, str) or not k.strip():
                    continue
                if k.lower() == "status":
                    _register_status_hint(v)
                dtype = str(v.get("type") or "any") if isinstance(v, dict) else str(v)
                desc = str(v.get("description") or dtype) if isinstance(v, dict) else str(v)
                specs.append(
                    ContractFieldSpec(
                        name=k,
                        declared_type=dtype,
                        description=desc,
                        semantic_slot=resolve_semantic_slot(k, rules),
                        path_target=_extract_path_target(v),
                    )
                )
        case dict() as mapping:
            for k, v in mapping.items():
                if not isinstance(k, str) or not k.strip():
                    continue
                if k.lower() == "status":
                    _register_status_hint(v)
                dtype = str(v.get("type") or "object") if isinstance(v, dict) else str(v)
                desc = str(v.get("description") or json.dumps(v, ensure_ascii=False)) if isinstance(v, dict) else str(v)
                specs.append(
                    ContractFieldSpec(
                        name=k,
                        declared_type=dtype,
                        description=desc,
                        semantic_slot=resolve_semantic_slot(k, rules),
                        path_target=_extract_path_target(v),
                    )
                )
        case list() as items:
            for it in items:
                if isinstance(it, str) and it.strip():
                    specs.append(
                        ContractFieldSpec(
                            name=it.strip(),
                            declared_type="any",
                            description=it.strip(),
                            semantic_slot=resolve_semantic_slot(it.strip(), rules),
                        )
                    )
                elif isinstance(it, dict):
                    nm = str(it.get("name") or it.get("key") or it.get("field") or "").strip()
                    if not nm:
                        continue
                    if nm.lower() == "status":
                        _register_status_hint(it)
                    specs.append(
                        ContractFieldSpec(
                            name=nm,
                            declared_type=str(it.get("type") or "any"),
                            description=str(it.get("description") or ""),
                            semantic_slot=resolve_semantic_slot(nm, rules),
                            path_target=_extract_path_target(it),
                        )
                    )

    if not allowed_statuses:
        allowed_statuses = ["answered", "partial", "insufficient_evidence", "input_error"]
    return specs, tuple(allowed_statuses)


class SnapshotHarvester:
    """Discovers case descriptor across 4 input topologies and harvests offline bibliographic exports."""

    @staticmethod
    def locate_case_file(input_dir: Path | None, explicit_case: Path | None) -> tuple[Path | None, Path]:
        if explicit_case is not None:
            if explicit_case.is_file():
                return explicit_case, explicit_case.parent
            return None, explicit_case.parent

        if input_dir is None or not input_dir.exists():
            return None, (input_dir if input_dir is not None else Path("/input"))

        if input_dir.is_file():
            return input_dir, input_dir.parent

        # Topology 1 & 2: direct case.json or input.json
        for direct_name in ("case.json", "input.json"):
            cand = input_dir / direct_name
            if cand.is_file():
                return cand, input_dir

        # Topology 3: nested environment/cases/C01/input.json or cases/*/case.json
        nested_patterns = (
            "environment/cases/*/input.json",
            "environment/cases/*/case.json",
            "cases/*/input.json",
            "cases/*/case.json",
            "*/input.json",
            "*/case.json",
        )
        for pat in nested_patterns:
            hits = sorted(input_dir.glob(pat))
            if hits:
                return hits[0], hits[0].parent

        # Last check: any case.json or input.json deeper in tree
        for fname in ("case.json", "input.json"):
            deep = sorted(p for p in input_dir.rglob(fname) if p.is_file())
            if deep:
                return deep[0], deep[0].parent

        return None, input_dir

    def harvest(self, input_dir: Path | None, explicit_case: Path | None = None) -> CaseContext:
        case_file, scan_root = self.locate_case_file(input_dir, explicit_case)
        notices: list[dict[str, str]] = []
        warnings: list[dict[str, str]] = []
        file_texts: dict[str, str] = {}
        paragraphs: list[tuple[str, str, str]] = []
        raw_records: list[RawRecord] = []
        queries: list[QueryItem] = []
        db_events: list[DbEvent] = []
        ref_edges: list[RefEdge] = []
        discovered_dois: set[str] = set()

        case_obj: dict[str, Any] = {}
        case_missing = False
        case_empty = False

        if case_file is None or not case_file.is_file():
            case_missing = True
        else:
            raw_text = decode_bytes_safely(case_file.read_bytes(), case_file.name, notices)
            file_texts[case_file.name] = raw_text
            try:
                loaded = json.loads(raw_text)
                if isinstance(loaded, dict):
                    case_obj = loaded
                else:
                    case_missing = True
                    warnings.append({"source_file": case_file.name, "kind": "invalid_case_root", "detail": "case JSON root is not an object"})
            except json.JSONDecodeError as exc:
                case_missing = True
                warnings.append({"source_file": case_file.name, "kind": "json_decode_error", "detail": str(exc)})

        if not case_missing and len(case_obj) == 0:
            case_empty = True

        case_id = str(case_obj.get("case_id") or case_obj.get("id") or "").strip()
        topic_title = str(case_obj.get("topic_title") or case_obj.get("title") or "").strip()
        task_instruction = str(
            case_obj.get("task_instruction") or case_obj.get("instruction") or case_obj.get("prompt") or ""
        ).strip()
        raw_contract = case_obj.get("output_contract")
        contract_specs, allowed_statuses = parse_output_contract(raw_contract)

        # Harvest embedded metadata in case.json (queries, db_status, reference_graph, inline records)
        self._harvest_case_embedded(case_obj, case_file.name if case_file else "case.json", raw_records, queries, db_events, ref_edges)

        # Scan all sibling & nested material files under scan_root
        scanned_files: list[str] = []
        if scan_root.is_dir():
            for fp in sorted(scan_root.rglob("*")):
                if not fp.is_file():
                    continue
                if any(part in IGNORED_DIRS for part in fp.relative_to(scan_root).parts):
                    continue
                if fp.suffix.lower() not in SUPPORTED_SUFFIXES:
                    continue
                if any(skip in fp.name.lower() for skip in TEMPLATE_FILE_MARKERS):
                    continue
                rel_name = fp.relative_to(scan_root).as_posix()
                scanned_files.append(rel_name)
                if case_file is not None and fp.resolve() == case_file.resolve():
                    self._index_paragraphs(rel_name, file_texts.get(case_file.name, ""), paragraphs)
                    continue
                self._harvest_file(
                    fp, rel_name, file_texts, paragraphs, raw_records, queries, db_events, ref_edges, notices, warnings
                )

        # Deduplicate reference graph edges preserving first occurrence
        dedup_edges: list[RefEdge] = []
        seen_edge_keys: set[tuple[str, str]] = set()
        for edge in ref_edges:
            ekey = (edge.citing.lower(), edge.cited.lower())
            if edge.citing and edge.cited and ekey not in seen_edge_keys:
                seen_edge_keys.add(ekey)
                dedup_edges.append(edge)
        ref_edges = dedup_edges

        # Collect all DOIs present anywhere in input files for anti-fabrication checks
        for txt in file_texts.values():
            for m in DOI_PATTERN.finditer(txt):
                d = normalize_doi(m.group(1))
                if d:
                    discovered_dois.add(d)
        for rec in raw_records:
            if rec.doi:
                discovered_dois.add(rec.doi)

        # Synthesize non-executed template query when no queries were supplied under /input
        if not queries and (topic_title or task_instruction):
            seed = topic_title or task_instruction[:120]
            queries.append(
                QueryItem(
                    query_id="Q-TEMPLATE-01",
                    database="InferredTemplate",
                    query_string=seed,
                    iteration=1,
                    hits=None,
                    source_file=case_file.name if case_file else "case.json",
                    locator="topic_title",
                )
            )

        return CaseContext(
            case_id=case_id,
            topic_title=topic_title,
            task_instruction=task_instruction,
            case_path=case_file.name if case_file else "",
            input_root=scan_root.name if scan_root else "input",
            allowed_statuses=allowed_statuses,
            contract_specs=contract_specs,
            raw_contract=raw_contract,
            input_files=scanned_files,
            file_texts=file_texts,
            paragraphs=paragraphs,
            raw_records=raw_records,
            queries=queries,
            db_events=db_events,
            ref_edges=ref_edges,
            encoding_notices=notices,
            parse_warnings=warnings,
            case_missing=case_missing,
            case_empty=case_empty,
            discovered_dois=discovered_dois,
        )

    def _index_paragraphs(self, rel_name: str, text: str, paragraphs: list[tuple[str, str, str]]) -> None:
        blocks = re.split(r"\r?\n\s*\r?\n", text)
        for blk in blocks:
            clean = blk.strip()
            if len(clean) >= 16:
                pid = f"P{len(paragraphs) + 1:03d}"
                paragraphs.append((pid, rel_name, clean))

    def _harvest_case_embedded(
        self,
        case_obj: dict[str, Any],
        src_name: str,
        raw_records: list[RawRecord],
        queries: list[QueryItem],
        db_events: list[DbEvent],
        ref_edges: list[RefEdge],
    ) -> None:
        for idx, q in enumerate(case_obj.get("queries") or [], start=1):
            if isinstance(q, dict) and str(q.get("query_string") or q.get("query") or "").strip():
                queries.append(
                    QueryItem(
                        query_id=str(q.get("query_id") or f"Q-{idx:02d}"),
                        database=canonical_db_name(str(q.get("database") or q.get("db") or "LocalSnapshot")),
                        query_string=str(q.get("query_string") or q.get("query") or "").strip(),
                        iteration=int(q.get("iteration") or 1),
                        hits=int(q["hits"]) if isinstance(q.get("hits"), int) else None,
                        source_file=src_name,
                        locator=f"queries[{idx - 1}]",
                    )
                )

        for ev in (case_obj.get("db_status") or case_obj.get("database_events") or case_obj.get("database_status") or []):
            if isinstance(ev, dict) and ev.get("database"):
                st = str(ev.get("status") or "degraded").strip()
                excl = st.lower() not in ("ok", "complete", "completed", "success", "exported")
                db_events.append(
                    DbEvent(
                        database=canonical_db_name(str(ev["database"])),
                        status=st,
                        note=str(ev.get("note") or ev.get("detail") or ev.get("reason") or st),
                        source_file=src_name,
                        excluded_from_overlap=excl,
                    )
                )

        for edge in (case_obj.get("reference_graph") or case_obj.get("citations") or []):
            if isinstance(edge, dict) and edge.get("citing") and edge.get("cited"):
                ref_edges.append(
                    RefEdge(
                        citing=normalize_doi(str(edge["citing"])) or str(edge["citing"]).strip(),
                        cited=normalize_doi(str(edge["cited"])) or str(edge["cited"]).strip(),
                        source_file=src_name,
                    )
                )

        # Inline records inside case.json / input.json if provided
        for list_key in ("records", "items", "documents", "papers", "results", "studies"):
            val = case_obj.get(list_key)
            if isinstance(val, list) and val and isinstance(val[0], dict):
                self._extract_json_record_list(val, src_name, "LocalSnapshot", raw_records, ref_edges)

    def _harvest_file(
        self,
        fp: Path,
        rel_name: str,
        file_texts: dict[str, str],
        paragraphs: list[tuple[str, str, str]],
        raw_records: list[RawRecord],
        queries: list[QueryItem],
        db_events: list[DbEvent],
        ref_edges: list[RefEdge],
        notices: list[dict[str, str]],
        warnings: list[dict[str, str]],
    ) -> None:
        # Skip example overlay / judgement template files BEFORE reading into file_texts or indexing paragraphs
        low_name = fp.name.lower()
        if any(skip in low_name for skip in TEMPLATE_FILE_MARKERS):
            return

        ext = fp.suffix.lower()
        if ext == ".pdf":
            txt = extract_pdf_text_offline(fp, rel_name, warnings)
            if txt:
                file_texts[rel_name] = txt
                self._index_paragraphs(rel_name, txt, paragraphs)
                self._extract_text_records(txt, rel_name, raw_records, queries, db_events, ref_edges)
            return

        txt = decode_bytes_safely(fp.read_bytes(), rel_name, notices)
        file_texts[rel_name] = txt
        self._index_paragraphs(rel_name, txt, paragraphs)

        db_hint = self._infer_db_from_filename(rel_name)
        match ext:
            case ".json":
                self._parse_json_file(txt, rel_name, db_hint, raw_records, queries, db_events, ref_edges, warnings)
            case ".jsonl" | ".ndjson":
                self._parse_jsonl_file(txt, rel_name, db_hint, raw_records, ref_edges, warnings)
            case ".csv" | ".tsv":
                self._parse_tabular_file(txt, rel_name, db_hint, ext == ".tsv", raw_records)
            case ".bib":
                self._parse_bibtex_file(txt, rel_name, db_hint, raw_records)
            case ".ris":
                self._parse_ris_file(txt, rel_name, db_hint, raw_records)
            case ".xml":
                self._parse_xml_file(txt, rel_name, db_hint, raw_records, warnings)
            case ".md" | ".txt":
                self._extract_text_records(txt, rel_name, raw_records, queries, db_events, ref_edges)

    @staticmethod
    def _infer_db_from_filename(rel_name: str) -> str:
        low = rel_name.lower()
        for hint, db in (
            ("crossref", "Crossref"),
            ("europepmc", "EuropePMC"),
            ("epmc", "EuropePMC"),
            ("pubmed", "PubMed"),
            ("medline", "PubMed"),
            ("embase", "Embase"),
            ("scopus", "Scopus"),
            ("wos", "WebOfScience"),
            ("webofscience", "WebOfScience"),
            ("cochrane", "Cochrane"),
            ("central", "Cochrane"),
            ("arxiv", "arXiv"),
            ("publisher", "Publisher"),
        ):
            if hint in low:
                return db
        return "LocalSnapshot"

    def _parse_json_file(
        self,
        txt: str,
        rel_name: str,
        db_hint: str,
        raw_records: list[RawRecord],
        queries: list[QueryItem],
        db_events: list[DbEvent],
        ref_edges: list[RefEdge],
        warnings: list[dict[str, str]],
    ) -> None:
        try:
            obj = json.loads(txt)
        except json.JSONDecodeError as exc:
            warnings.append({"source_file": rel_name, "kind": "json_decode_error", "detail": str(exc)})
            return

        match obj:
            case {"message": {"items": list() as items}}:
                self._extract_json_record_list(items, rel_name, "Crossref", raw_records, ref_edges)
            case {"resultList": {"result": list() as items}}:
                self._extract_json_record_list(items, rel_name, "EuropePMC", raw_records, ref_edges)
            case {"esummaryresult": list() as items} | {"articles": list() as items} | {"pubmed_articles": list() as items}:
                self._extract_json_record_list(items, rel_name, "PubMed" if db_hint == "LocalSnapshot" else db_hint, raw_records, ref_edges)
            case dict() as d:
                if "queries" in d or "db_status" in d or "reference_graph" in d:
                    self._harvest_case_embedded(d, rel_name, raw_records, queries, db_events, ref_edges)
                for lk in ("records", "items", "results", "entries", "documents", "papers", "studies"):
                    if isinstance(d.get(lk), list):
                        db_override = canonical_db_name(str(d.get("database") or db_hint))
                        self._extract_json_record_list(d[lk], rel_name, db_override, raw_records, ref_edges)
            case list() as arr:
                self._extract_json_record_list(arr, rel_name, db_hint, raw_records, ref_edges)

    def _parse_jsonl_file(
        self,
        txt: str,
        rel_name: str,
        db_hint: str,
        raw_records: list[RawRecord],
        ref_edges: list[RefEdge],
        warnings: list[dict[str, str]],
    ) -> None:
        items: list[dict[str, Any]] = []
        for idx, line in enumerate(txt.splitlines(), start=1):
            if not line.strip():
                continue
            try:
                obj = json.loads(line)
                if isinstance(obj, dict):
                    items.append(obj)
            except json.JSONDecodeError as exc:
                warnings.append({"source_file": rel_name, "kind": "jsonl_line_error", "detail": f"line {idx}: {exc}"})
        self._extract_json_record_list(items, rel_name, db_hint, raw_records, ref_edges)

    def _extract_json_record_list(
        self,
        items: list[Any],
        rel_name: str,
        default_db: str,
        raw_records: list[RawRecord],
        ref_edges: list[RefEdge] | None = None,
    ) -> None:
        for idx, it in enumerate(items):
            if not isinstance(it, dict):
                continue
            title_val = it.get("title") or it.get("article_title") or it.get("TI") or ""
            if isinstance(title_val, list):
                title = " ".join(str(x) for x in title_val if x).strip()
            else:
                title = str(title_val).strip()

            db_raw = str(it.get("database") or it.get("source_db") or it.get("source") or default_db)
            db = canonical_db_name(db_raw)

            # Authors parsing across Crossref, EuropePMC, PubMed, generic formats
            authors: list[str] = []
            raw_auth = it.get("author") or it.get("authors") or it.get("authorString") or it.get("AU") or ""
            if isinstance(raw_auth, list):
                for a in raw_auth:
                    if isinstance(a, dict):
                        fam = str(a.get("family") or a.get("lastName") or a.get("surname") or "").strip()
                        giv = str(a.get("given") or a.get("initials") or a.get("firstName") or "").strip()
                        full = f"{fam}, {giv}".strip(", ") if fam else str(a.get("fullName") or a.get("name") or "").strip()
                        if full:
                            authors.append(full)
                    elif isinstance(a, str) and a.strip():
                        authors.append(a.strip())
            elif isinstance(raw_auth, str) and raw_auth.strip():
                authors = [p.strip() for p in re.split(r";|\band\b|,(?=\s*[A-Z][a-z]+)", raw_auth) if p.strip()]

            # Year extraction (handles Crossref issued/published-print/published-online)
            year = (
                parse_year(it.get("year"))
                or parse_year(it.get("pubYear"))
                or parse_year(it.get("publication_year"))
                or parse_year(it.get("published-print"))
                or parse_year(it.get("issued"))
                or parse_year(it.get("published-online"))
                or parse_year(it.get("created"))
                or parse_year(it.get("date"))
            )

            journal_val = it.get("journal") or it.get("journalTitle") or it.get("container-title") or it.get("venue") or ""
            journal = str(journal_val[0]).strip() if isinstance(journal_val, list) and journal_val else str(journal_val).strip()

            doi = normalize_doi(str(it.get("DOI") or it.get("doi") or ""))
            pmid = re.sub(r"\D", "", str(it.get("pmid") or it.get("PMID") or ""))
            pmcid = str(it.get("pmcid") or it.get("PMCID") or "").strip().upper()
            arxiv_id = normalize_arxiv(str(it.get("arxiv") or it.get("arxiv_id") or it.get("eprint") or ""))
            if not arxiv_id and "arxiv" in doi:
                arxiv_id = normalize_arxiv(doi)

            abstract = re.sub(r"<[^>]+>", " ", str(it.get("abstract") or it.get("abstractText") or "")).strip()
            abstract = re.sub(r"\s+", " ", abstract)

            doc_type = str(it.get("type") or it.get("pubType") or it.get("doc_type") or "article").strip().lower()
            blob_check = f"{title} {abstract} {it.get('update-to', '')} {it.get('status', '')} {it.get('retracted', '')}"
            retracted = bool(it.get("retracted") or it.get("is_retracted") or RETRACTED_PATTERN.search(blob_check))

            if not (title or doi or pmid or arxiv_id):
                continue

            # Harvest embedded Crossref / bibliographic citation edges (item["reference"] / item["references"])
            if ref_edges is not None and doi:
                raw_refs = it.get("reference") or it.get("references") or []
                if isinstance(raw_refs, list):
                    for r_ent in raw_refs:
                        if isinstance(r_ent, dict):
                            cited_doi = normalize_doi(str(r_ent.get("DOI") or r_ent.get("doi") or ""))
                        elif isinstance(r_ent, str):
                            cited_doi = normalize_doi(r_ent)
                        else:
                            cited_doi = ""
                        if cited_doi and cited_doi != doi:
                            ref_edges.append(RefEdge(citing=doi, cited=cited_doi, source_file=rel_name))

            raw_records.append(
                RawRecord(
                    raw_id=f"RAW-{len(raw_records) + 1:04d}",
                    database=db,
                    source_file=rel_name,
                    locator=f"item:{idx}",
                    title=title,
                    authors=authors,
                    year=year,
                    journal=journal,
                    doi=doi,
                    pmid=pmid,
                    pmcid=pmcid,
                    arxiv_id=arxiv_id,
                    abstract=abstract,
                    doc_type=doc_type,
                    volume=str(it.get("volume") or ""),
                    issue=str(it.get("issue") or ""),
                    pages=str(it.get("page") or it.get("pages") or ""),
                    retracted=retracted,
                    query_id=str(it.get("query_id") or ""),
                    raw_snippet=(title or doi or pmid)[:140],
                )
            )

    def _parse_tabular_file(
        self,
        txt: str,
        rel_name: str,
        db_hint: str,
        is_tsv: bool,
        raw_records: list[RawRecord],
    ) -> None:
        delim = "\t" if is_tsv else ","
        reader = csv.DictReader(io.StringIO(txt), delimiter=delim)
        if not reader.fieldnames:
            return
        for row_idx, row in enumerate(reader, start=2):
            norm_row = {re.sub(r"[^a-z0-9]+", "_", (k or "").strip().lower()).strip("_"): (v or "").strip() for k, v in row.items()}
            title = norm_row.get("title") or norm_row.get("article_title") or norm_row.get("document_title") or norm_row.get("ti") or ""
            doi = normalize_doi(norm_row.get("doi") or norm_row.get("di") or "")
            pmid = re.sub(r"\D", "", norm_row.get("pmid") or norm_row.get("pubmed_id") or "")
            pmcid = (norm_row.get("pmcid") or "").upper()
            arxiv_id = normalize_arxiv(norm_row.get("arxiv") or norm_row.get("arxiv_id") or "")
            if not (title or doi or pmid or arxiv_id):
                continue
            auth_raw = norm_row.get("authors") or norm_row.get("author") or norm_row.get("au") or ""
            authors = [a.strip() for a in re.split(r";|\band\b", auth_raw) if a.strip()]
            year = parse_year(norm_row.get("year") or norm_row.get("pub_year") or norm_row.get("publication_year") or norm_row.get("py"))
            journal = norm_row.get("journal") or norm_row.get("source_title") or norm_row.get("venue") or norm_row.get("so") or ""
            abstract = norm_row.get("abstract") or norm_row.get("ab") or ""
            db = canonical_db_name(norm_row.get("database") or norm_row.get("source_db") or norm_row.get("source") or db_hint)
            retracted = norm_row.get("retracted", "").lower() in ("true", "1", "yes") or bool(RETRACTED_PATTERN.search(f"{title} {abstract}"))
            raw_records.append(
                RawRecord(
                    raw_id=f"RAW-{len(raw_records) + 1:04d}",
                    database=db,
                    source_file=rel_name,
                    locator=f"row:{row_idx}",
                    title=title,
                    authors=authors,
                    year=year,
                    journal=journal,
                    doi=doi,
                    pmid=pmid,
                    pmcid=pmcid,
                    arxiv_id=arxiv_id,
                    abstract=abstract,
                    doc_type=(norm_row.get("doc_type") or norm_row.get("document_type") or "article").lower(),
                    retracted=retracted,
                    raw_snippet=(title or doi)[:140],
                )
            )

    def _parse_bibtex_file(self, txt: str, rel_name: str, db_hint: str, raw_records: list[RawRecord]) -> None:
        entries = re.split(r"(?=@\w+\s*\{)", txt)
        for idx, blk in enumerate(entries):
            m_head = re.match(r"@(\w+)\s*\{\s*([^,]+)\s*,", blk)
            if not m_head:
                continue
            entry_type = m_head.group(1).lower()
            cite_key = m_head.group(2).strip()
            fields: dict[str, str] = {}
            for fm in re.finditer(r"(\w+)\s*=\s*(?:\{((?:[^{}]|\{[^{}]*\})*)\}|\"([^\"]*)\"|(\d{4}))", blk, flags=re.DOTALL):
                fkey = fm.group(1).lower()
                fval = (fm.group(2) or fm.group(3) or fm.group(4) or "").strip()
                fval = re.sub(r"\s+", " ", fval).replace("{", "").replace("}", "")
                fields[fkey] = fval

            title = fields.get("title", "")
            doi = normalize_doi(fields.get("doi", ""))
            arxiv_id = normalize_arxiv(fields.get("eprint", "") or fields.get("arxiv", "") or fields.get("url", ""))
            if not (title or doi or arxiv_id):
                continue
            db = "arXiv" if (arxiv_id and db_hint == "LocalSnapshot") else (
                "Publisher" if db_hint == "LocalSnapshot" else db_hint
            )
            authors = [a.strip() for a in re.split(r"\s+and\s+", fields.get("author", "")) if a.strip()]
            retracted = bool(RETRACTED_PATTERN.search(f"{title} {fields.get('note', '')} {fields.get('abstract', '')}"))
            raw_records.append(
                RawRecord(
                    raw_id=f"RAW-{len(raw_records) + 1:04d}",
                    database=db,
                    source_file=rel_name,
                    locator=f"bib:{cite_key or idx}",
                    title=title,
                    authors=authors,
                    year=parse_year(fields.get("year")),
                    journal=fields.get("journal") or fields.get("booktitle") or ("arXiv preprint" if arxiv_id else ""),
                    doi=doi,
                    pmid=re.sub(r"\D", "", fields.get("pmid", "")),
                    arxiv_id=arxiv_id,
                    abstract=fields.get("abstract", ""),
                    doc_type="preprint" if (arxiv_id or entry_type in ("misc", "unpublished")) else entry_type,
                    volume=fields.get("volume", ""),
                    pages=fields.get("pages", ""),
                    retracted=retracted,
                    raw_snippet=(title or doi or cite_key)[:140],
                )
            )

    def _parse_ris_file(self, txt: str, rel_name: str, db_hint: str, raw_records: list[RawRecord]) -> None:
        current: dict[str, list[str]] = {}
        rec_no = 0
        for line in txt.splitlines():
            m = re.match(r"^([A-Z0-9]{2})\s*-\s*(.*)$", line.strip())
            if not m:
                continue
            tag, val = m.group(1), m.group(2).strip()
            if tag == "ER":
                rec_no += 1
                title = " ".join(current.get("TI", []) or current.get("T1", [])).strip()
                doi = normalize_doi(" ".join(current.get("DO", [])))
                if title or doi:
                    raw_records.append(
                        RawRecord(
                            raw_id=f"RAW-{len(raw_records) + 1:04d}",
                            database=canonical_db_name(" ".join(current.get("DB", [])) or db_hint),
                            source_file=rel_name,
                            locator=f"ris:{rec_no}",
                            title=title,
                            authors=current.get("AU", []) or current.get("A1", []),
                            year=parse_year(" ".join(current.get("PY", []) or current.get("Y1", []))),
                            journal=" ".join(current.get("JO", []) or current.get("T2", [])).strip(),
                            doi=doi,
                            abstract=" ".join(current.get("AB", [])).strip(),
                            retracted=bool(RETRACTED_PATTERN.search(title)),
                            raw_snippet=(title or doi)[:140],
                        )
                    )
                current = {}
            else:
                current.setdefault(tag, []).append(val)

    def _parse_xml_file(
        self,
        txt: str,
        rel_name: str,
        db_hint: str,
        raw_records: list[RawRecord],
        warnings: list[dict[str, str]],
    ) -> None:
        try:
            root = ET.fromstring(txt)
        except ET.ParseError as exc:
            warnings.append({"source_file": rel_name, "kind": "xml_parse_error", "detail": str(exc)})
            return
        articles = root.findall(".//PubmedArticle") or root.findall(".//article") or root.findall(".//record")
        for idx, art in enumerate(articles):
            title = "".join(art.findtext(".//ArticleTitle") or art.findtext(".//title") or "").strip()
            pmid = re.sub(r"\D", "", art.findtext(".//PMID") or "")
            doi = ""
            for aid in art.findall(".//ArticleId"):
                if (aid.attrib.get("IdType") or "").lower() == "doi" and aid.text:
                    doi = normalize_doi(aid.text)
            year = parse_year(art.findtext(".//PubDate/Year") or art.findtext(".//year"))
            journal = (art.findtext(".//Journal/Title") or art.findtext(".//journal") or "").strip()
            abstract = " ".join((el.text or "").strip() for el in art.findall(".//AbstractText") if el.text).strip()
            authors: list[str] = []
            for au in art.findall(".//Author"):
                ln = (au.findtext("LastName") or "").strip()
                ini = (au.findtext("Initials") or "").strip()
                if ln:
                    authors.append(f"{ln}, {ini}".strip(", "))
            if title or doi or pmid:
                raw_records.append(
                    RawRecord(
                        raw_id=f"RAW-{len(raw_records) + 1:04d}",
                        database="PubMed" if db_hint == "LocalSnapshot" else db_hint,
                        source_file=rel_name,
                        locator=f"xml:{idx}",
                        title=title,
                        authors=authors,
                        year=year,
                        journal=journal,
                        doi=doi,
                        pmid=pmid,
                        abstract=abstract,
                        retracted=bool(RETRACTED_PATTERN.search(f"{title} {abstract}")),
                        raw_snippet=(title or doi or pmid)[:140],
                    )
                )

    def _extract_text_records(
        self,
        txt: str,
        rel_name: str,
        raw_records: list[RawRecord],
        queries: list[QueryItem],
        db_events: list[DbEvent],
        ref_edges: list[RefEdge],
    ) -> None:
        # Extract embedded BibTeX blocks inside markdown
        if "@" in txt and "title" in txt.lower():
            self._parse_bibtex_file(txt, rel_name, self._infer_db_from_filename(rel_name), raw_records)

        # Extract embedded JSON fenced blocks if present
        for jm in re.finditer(r"```json\s*([\s\S]*?)```", txt, flags=re.IGNORECASE):
            try:
                sub = json.loads(jm.group(1))
                if isinstance(sub, dict):
                    self._harvest_case_embedded(sub, rel_name, raw_records, queries, db_events, ref_edges)
                elif isinstance(sub, list):
                    self._extract_json_record_list(sub, rel_name, self._infer_db_from_filename(rel_name), raw_records, ref_edges)
            except json.JSONDecodeError:
                pass

        # Extract markdown/text bibliographic bullet lines mentioning DOI + Title
        db_default = self._infer_db_from_filename(rel_name)
        for ln_no, line in enumerate(txt.splitlines(), start=1):
            stripped = line.strip()
            if not stripped:
                continue
            # Citation edge syntax: DOI_A -> DOI_B
            m_edge = re.search(r"(10\.\d{4,9}/\S+)\s*(?:->|→|cites)\s*(10\.\d{4,9}/\S+)", stripped, flags=re.IGNORECASE)
            if m_edge:
                ref_edges.append(
                    RefEdge(
                        citing=normalize_doi(m_edge.group(1)),
                        cited=normalize_doi(m_edge.group(2)),
                        source_file=rel_name,
                    )
                )
                continue
            # Rate limit / degradation disclosure lines
            if re.search(r"\b(rate[\s_-]?limit|429|quota\s+exhausted|unavailable|timeout|omitted\s+due\s+to)\b", stripped, re.IGNORECASE):
                for db_kw in ("Scopus", "WebOfScience", "Embase", "PubMed", "Crossref", "EuropePMC", "Cochrane", "arXiv"):
                    if db_kw.lower() in stripped.lower():
                        if not any(e.database == db_kw for e in db_events):
                            db_events.append(
                                DbEvent(
                                    database=db_kw,
                                    status="rate_limited_or_unavailable",
                                    note=stripped[:200],
                                    source_file=rel_name,
                                    excluded_from_overlap=True,
                                )
                            )
            # Markdown record line containing explicit Title + DOI (not already captured by BibTeX/JSON)
            if re.search(r"\bDOI\s*[:=]\s*10\.\d{4,9}/", stripped, re.IGNORECASE) and not stripped.startswith(("doi", "{", '"')):
                doi = normalize_doi(stripped)
                if doi and not any(r.doi == doi and r.source_file == rel_name for r in raw_records):
                    m_title = re.search(r"(?:\*\*|\"|Title\s*[:=]\s*)([^\"*|]{12,180})(?:\*\*|\"|\|)", stripped, re.IGNORECASE)
                    title = m_title.group(1).strip() if m_title else re.sub(r"DOI\s*[:=]\s*\S+", "", stripped, flags=re.IGNORECASE).strip(" -*•|")
                    raw_records.append(
                        RawRecord(
                            raw_id=f"RAW-{len(raw_records) + 1:04d}",
                            database=db_default,
                            source_file=rel_name,
                            locator=f"line:{ln_no}",
                            title=title[:200],
                            year=parse_year(stripped),
                            doi=doi,
                            pmid=(PMID_PATTERN.search(stripped).group(1) if PMID_PATTERN.search(stripped) else ""),
                            pmcid=(PMCID_PATTERN.search(stripped).group(1).upper() if PMCID_PATTERN.search(stripped) else ""),
                            arxiv_id=(normalize_arxiv(ARXIV_PATTERN.search(stripped).group(1)) if ARXIV_PATTERN.search(stripped) else ""),
                            retracted=bool(RETRACTED_PATTERN.search(stripped)),
                            raw_snippet=stripped[:140],
                        )
                    )
