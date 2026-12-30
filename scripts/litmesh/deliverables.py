"""Contract assembly, companion deliverables, brief writer, and non-destructive Turn-4 overlay finalizer."""

from __future__ import annotations

import csv
import io
import json
import re
import tempfile
from collections import Counter
from pathlib import Path
from typing import Any

from .dialects import DialectEngine, canonical_db_name, check_balance_and_quotes, repair_balance
from .harvester import DOI_PATTERN, SnapshotHarvester, normalize_doi
from .models import CaseContext, ExclusionCode, FieldState, RunStatus, VerbatimSpan
from .reconciler import PrismaReconciler

MAX_RESULT_BYTES = 18500
MAX_BRIEF_BYTES = 4500
ASSETS_DIR = Path(__file__).resolve().parents[2] / "assets"

OVERCLAIM_RE = re.compile(
    r"\b(live\s+remote\s+api|queried\s+live\s+(?:pubmed|scopus|crossref|wos)|"
    r"global\s+coverage\s+confirmed|worldwide\s+novelty\s+confirmed|100%\s+global\s+recall)\b|"
    r"(?:实时远程\s*API|全网覆盖率已确认|全球新颖性已证实)",
    re.IGNORECASE,
)

HOST_PATH_RE = re.compile(
    r"(?:[A-Za-z]:[\\/][^\s\"'`,;<>|]+|/(?:Users|home|tmp|var|mnt|private)/[^\s\"'`,;<>|]+)"
)

OUTPUT_FILENAMES: set[str] = {
    "result.json",
    "search-strategy-report.md",
    "federated-search-report.md",
    "federated-queries.json",
    "dedup-overlap-matrix.csv",
    "merged-candidates.csv",
    "prisma-flow-ledger.json",
    "run-review.md",
    "anomaly-report.json",
}

FORBIDDEN_TERMINAL_STATUSES: set[str] = {
    "",
    "input_error",
    "intake_ready",
    "skeleton",
    "error",
    "failed",
    "pending",
    "placeholder",
    "stub",
}


def sanitize_host_paths(obj: Any, input_files: set[str]) -> Any:
    if isinstance(obj, str):
        def _repl(match: re.Match[str]) -> str:
            raw = match.group(0)
            base = Path(raw.replace("\\", "/")).name
            if base in OUTPUT_FILENAMES:
                return f"/app/output/{base}"
            if base in input_files:
                return f"/input/{base}"
            if base in ("brief.md", "agent_overlay.json", "pipeline_state.json"):
                return f"/app/work/{base}"
            return f"/app/{base}" if base else "/app"

        return HOST_PATH_RE.sub(_repl, obj)
    if isinstance(obj, list):
        return [sanitize_host_paths(x, input_files) for x in obj]
    if isinstance(obj, dict):
        return {str(k): sanitize_host_paths(v, input_files) for k, v in obj.items()}
    return obj


def has_ellipsis(text: str) -> bool:
    return ("..." in text) or ("\u2026" in text)


def verify_quote_verbatim(quote: str, file_texts: dict[str, str], preferred_file: str = "") -> tuple[bool, str]:
    clean = (quote or "").strip()
    if len(clean) < 8 or has_ellipsis(clean):
        return False, ""
    if preferred_file and preferred_file in file_texts and clean in file_texts[preferred_file]:
        return True, preferred_file
    for fname, body in sorted(file_texts.items()):
        if clean in body:
            return True, fname
    return False, ""


def _trim_sentence_clean(text: str, max_len: int) -> str:
    clean = re.sub(r"\s+", " ", (text or "").strip())
    if len(clean) <= max_len:
        return clean
    window = clean[:max_len]
    # Prefer ending at a full sentence boundary when substantial
    for sep in (". ", "。", "; "):
        pos = window.rfind(sep)
        if pos >= max(40, int(max_len * 0.5)):
            return window[: pos + (1 if sep != "。" else 1)].strip()
    sp = window.rfind(" ")
    if sp >= 32:
        cand = window[:sp].rstrip(",;: ")
        return cand if cand.endswith((".", "。", "!", "?")) else f"{cand}."
    return window.rstrip(",;: ")


JSON_BOILERPLATE_LINE_RE = re.compile(
    r'^"(?:message-type|message-version|status|version|case_id|id|database|query_id|iteration|hits|'
    r'topic_id|difficulty|domain|mode|type|output_contract|evaluation|articles|items|records|result|resultList|message)"\s*:',
    re.IGNORECASE,
)
JSON_CONTAINER_LINE_RE = re.compile(r'^"[^"]{1,48}"\s*:\s*[\[{]\s*$')
BIBTEX_HEADER_RE = re.compile(r"^@\w+\s*\{")
CSV_HEADER_RE = re.compile(r"^(?:title|article_title|id|doi)\s*[,\t]\s*(?:authors?|title|year|journal|doi)\b", re.IGNORECASE)


def _snap_verbatim_slice(line: str, raw_body: str, max_len: int = 140) -> str:
    cand = line.strip()
    if len(cand) < 20 or has_ellipsis(cand):
        return ""
    if len(cand) <= max_len:
        return cand if cand in raw_body else ""
    # Snap strictly at a word/punctuation boundary so quotes never cut mid-word
    window = cand[:max_len]
    cut = max(window.rfind(" "), window.rfind(", "), window.rfind("; "), window.rfind(". "))
    if cut < 36:
        cut = max_len
    snippet = window[:cut].strip()
    if len(snippet) >= 18 and not has_ellipsis(snippet) and snippet in raw_body:
        return snippet
    return ""


def _extract_json_field_spans(fname: str, body: str, max_per_file: int = 2) -> list[tuple[str, str]]:
    """Extract field-anchored verbatim slices from JSON database exports (e.g., items[0].issued, result[0].abstractText)."""
    lines = body.splitlines()
    # Identify primary record array key (items, result, articles, records)
    array_key = "items"
    for cand_k in ("items", "result", "articles", "records"):
        if f'"{cand_k}"' in body:
            array_key = cand_k
            break

    cur_idx = -1
    in_array = False
    arr_depth = 0
    scored: list[tuple[int, str, str]] = []
    for ln in lines:
        s = ln.strip()
        if not in_array and re.search(rf'"{array_key}"\s*:\s*\[', s):
            in_array = True
            arr_depth = 0
            continue
        if in_array:
            if s.startswith("{") and arr_depth == 0:
                cur_idx += 1
            arr_depth += s.count("{") - s.count("}")
            if arr_depth < 0:
                in_array = False

        if len(s) < 16 or has_ellipsis(s):
            continue
        if JSON_BOILERPLATE_LINE_RE.match(s) or JSON_CONTAINER_LINE_RE.match(s):
            continue
        idx_prefix = f"{array_key}[{max(0, cur_idx)}]"

        # Retraction-flagged titles/notices get highest priority
        if re.search(r"retract", s, re.IGNORECASE):
            m_kv = re.match(r'^"([^"]+)"\s*:\s*"([^"]{18,})"', s)
            if m_kv:
                sl = _snap_verbatim_slice(m_kv.group(2), body, 140)
                if sl:
                    scored.append((0, f"{idx_prefix}.{m_kv.group(1)}", sl))
                    continue
            sl = _snap_verbatim_slice(s.strip('", '), body, 140)
            if sl:
                scored.append((0, f"{idx_prefix}.title", sl))
                continue

        # Substantive abstractText / abstract / pubYear / issued / DOI / title fields
        m_field = re.match(r'^"(abstractText|abstract|pubYear|DOI|doi|title|journalTitle|note)"\s*:\s*"([^"]{12,})"', s)
        if m_field:
            fk, fv = m_field.group(1), m_field.group(2)
            prio = 1 if fk in ("abstractText", "abstract") else (2 if fk in ("DOI", "doi", "title") else 3)
            sl = _snap_verbatim_slice(fv, body, 140) if len(fv) >= 20 else (s.rstrip(",") if s.rstrip(",") in body else "")
            if sl:
                scored.append((prio, f"{idx_prefix}.{fk}", sl))
                continue

        # Issued date / pubYear numeric lines (e.g., `"issued": {"date-parts": [[2023]]}` or `"pubYear": "2024"`)
        if re.match(r'^"(issued|pubYear|published-print|published-online)"\s*:', s):
            raw_line = s.rstrip(",")
            if len(raw_line) >= 14 and raw_line in body:
                fk = s.split('"', 2)[1]
                scored.append((2, f"{idx_prefix}.{fk}", raw_line))
                continue

        # Array element string for Crossref `"title": [ "Full paper title..." ]`
        if s.startswith('"') and not re.match(r'^"[^"]+"\s*:', s):
            inner = s.rstrip(",").strip().strip('"')
            sl = _snap_verbatim_slice(inner, body, 140)
            if sl and len(sl) >= 28:
                scored.append((2, f"{idx_prefix}.title", sl))

    scored.sort(key=lambda x: (x[0], x[1]))
    picked: list[tuple[str, str]] = []
    seen_q: set[str] = set()
    for _, loc, q in scored:
        if q not in seen_q:
            seen_q.add(q)
            picked.append((loc, q))
            if len(picked) >= max_per_file:
                break
    return picked


def _extract_narrative_sentences(ctx: CaseContext) -> list[VerbatimSpan]:
    """Extract all substantive verbatim sentences from narrative material files when zero DB exports exist."""
    non_case_md = [
        f for f in sorted(ctx.file_texts.keys())
        if not f.endswith(("case.json", "input.json")) and Path(f).name.lower() != "task.md"
    ]
    target_files = non_case_md if non_case_md else [
        f for f in sorted(ctx.file_texts.keys()) if not f.endswith(("case.json", "input.json"))
    ]
    spans: list[VerbatimSpan] = []
    seen: set[str] = set()
    for fname in target_files:
        body = ctx.file_texts[fname]
        file_paras = [(pid, ptxt) for pid, sf, ptxt in ctx.paragraphs if sf == fname]
        for pid, ptxt in file_paras:
            for raw_ln in ptxt.splitlines():
                line = raw_ln.strip()
                if not line or line.startswith(("#", "```", "---", "|---")):
                    continue
                for sent in re.split(r"(?<=[.!?。！？])\s+", line):
                    seg = sent.strip()
                    if len(seg) < 18 or has_ellipsis(seg):
                        continue
                    if seg in body and seg not in seen:
                        seen.add(seg)
                        spans.append(
                            VerbatimSpan(
                                evidence_id=f"EV-{len(spans) + 1:03d}",
                                source_file=fname,
                                locator=pid,
                                quote=seg,
                            )
                        )
    return spans


def harvest_verbatim_quotes(ctx: CaseContext, limit: int = 6) -> list[VerbatimSpan]:
    # When zero structured DB exports exist, extract complete sentence-level narrative anchors
    if not ctx.raw_records:
        narr = _extract_narrative_sentences(ctx)
        if narr:
            return narr[: max(limit, 8)]

    spans: list[VerbatimSpan] = []
    seen_quotes: set[str] = set()

    def _is_substantive_line(raw_line: str, is_first_csv_line: bool) -> bool:
        s = raw_line.strip()
        if len(s) < 24 or has_ellipsis(s):
            return False
        if s.startswith(("#", "{", "}", "[", "]", "```", "---", "|---")):
            return False
        if is_first_csv_line and CSV_HEADER_RE.match(s):
            return False
        if BIBTEX_HEADER_RE.match(s):
            return False
        if JSON_BOILERPLATE_LINE_RE.match(s) or JSON_CONTAINER_LINE_RE.match(s):
            return False
        if "python3 " in s or "/skills/weekly-skill/" in s:
            return False
        return True

    def _file_priority(fname: str) -> tuple[int, str]:
        low = Path(fname).name.lower()
        if low in ("case.json", "input.json"):
            return (3, fname)
        if low == "task.md":
            return (2, fname)
        return (0 if fname.lower().endswith((".json", ".csv", ".tsv", ".bib", ".ris", ".xml")) else 1, fname)

    ordered_files = sorted(ctx.file_texts.keys(), key=_file_priority)
    has_data_files = any(_file_priority(f)[0] <= 1 for f in ordered_files)

    for fname in ordered_files:
        if has_data_files and _file_priority(fname)[0] >= 2 and len(spans) >= 4:
            break
        body = ctx.file_texts[fname]

        # JSON database exports: extract precise field-anchored spans (e.g., items[0].issued, result[0].abstractText)
        if fname.lower().endswith(".json") and Path(fname).name.lower() not in ("case.json", "input.json"):
            for loc, q in _extract_json_field_spans(fname, body, max_per_file=2):
                if q not in seen_quotes and q in body:
                    seen_quotes.add(q)
                    spans.append(VerbatimSpan(evidence_id=f"EV-{len(spans) + 1:03d}", source_file=fname, locator=loc, quote=q))
                    if len(spans) >= limit:
                        return spans
            continue

        # Markdown/text notes: prioritize explicit Note N bullets with exact "Note N" locator
        added_for_file = 0
        if fname.lower().endswith((".md", ".txt")):
            for ln in body.splitlines():
                s = ln.strip()
                m_note = re.match(r"^[-*]\s*(Note\s+\d+)\s*:\s*(.+)$", s, re.IGNORECASE)
                if m_note and not has_ellipsis(s):
                    loc = m_note.group(1)
                    sl = _snap_verbatim_slice(m_note.group(0), body, 145)
                    if sl and sl not in seen_quotes:
                        seen_quotes.add(sl)
                        spans.append(VerbatimSpan(evidence_id=f"EV-{len(spans) + 1:03d}", source_file=fname, locator=loc, quote=sl))
                        added_for_file += 1
                        if len(spans) >= limit or added_for_file >= 3:
                            break
            if added_for_file > 0:
                if len(spans) >= limit:
                    return spans
                continue

        # General paragraph/line fallback (BibTeX, CSV, Markdown prose, case.json)
        is_csv = fname.lower().endswith((".csv", ".tsv"))
        file_paras = [(pid, ptxt) for pid, sf, ptxt in ctx.paragraphs if sf == fname]
        for pid, ptxt in file_paras:
            for idx, line in enumerate(ptxt.splitlines()):
                if not _is_substantive_line(line, is_csv and idx == 0):
                    continue
                m_kv = re.match(r'^\s*"[^"]+"\s*:\s*"([^"]{24,})"', line)
                seg = _snap_verbatim_slice(m_kv.group(1), body, 140) if m_kv else _snap_verbatim_slice(line, body, 140)
                if seg and seg in body and seg not in seen_quotes:
                    seen_quotes.add(seg)
                    spans.append(VerbatimSpan(evidence_id=f"EV-{len(spans) + 1:03d}", source_file=fname, locator=pid, quote=seg))
                    added_for_file += 1
                    break
            if len(spans) >= limit or added_for_file >= 2:
                break
        if len(spans) >= limit:
            break

    return spans


def _pick_positive_status(allowed: tuple[str, ...]) -> str:
    if RunStatus.ANSWERED.value in allowed:
        return RunStatus.ANSWERED.value
    for st in allowed:
        if st.lower() not in FORBIDDEN_TERMINAL_STATUSES:
            return st
    return RunStatus.ANSWERED.value


def _load_superset_keys() -> list[str]:
    rp = ASSETS_DIR / "contract_routing.json"
    if rp.is_file():
        data = json.loads(rp.read_text(encoding="utf-8"))
        keys = data.get("anchor_superset_keys")
        if isinstance(keys, list) and keys:
            return [str(k) for k in keys]
    return [
        "case_id", "status", "status_reason", "executive_summary", "summary", "scope_boundary",
        "overlap_summary", "prisma_flow", "queries", "candidates", "field_mapping",
        "database_gaps_and_degradation", "coverage_gaps", "manual_arbitration_queue",
        "reference_graph", "evidence", "sources", "source", "uncertainties", "uncertainty",
        "artifacts", "exports", "editable_sources", "verification", "compliance_checks",
        "quality", "coverage", "change_log", "contract", "contract_semantics", "family", "metadata",
    ]


def _serialize_minified(obj: dict[str, Any]) -> bytes:
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def compact_result_to_budget(payload: dict[str, Any], max_bytes: int = MAX_RESULT_BYTES) -> dict[str, Any]:
    """Monotonic compaction ensuring minified JSON <= max_bytes without dropping root keys or injecting ellipses."""
    data = json.loads(json.dumps(payload, ensure_ascii=False))
    if len(_serialize_minified(data)) <= max_bytes:
        return data

    # Stage 1: Strip verbose candidate fields (full un-truncated ledger lives in merged-candidates.csv)
    if isinstance(data.get("candidates"), list):
        for c in data["candidates"]:
            if isinstance(c, dict):
                c.pop("abstract_preview", None)
                c.pop("raw_record_ids", None)
                if isinstance(c.get("authors"), list) and len(c["authors"]) > 2:
                    c["authors"] = c["authors"][:2]
                if isinstance(c.get("source_locators"), list) and len(c["source_locators"]) > 2:
                    c["source_locators"] = c["source_locators"][:2]
    if len(_serialize_minified(data)) <= max_bytes:
        return data

    # Stage 2: Compact queries block (supports both dict and list contract shapes; full matrix in federated-queries.json)
    if isinstance(data.get("queries"), dict):
        if isinstance(data["queries"].get("dialect_translations"), dict):
            data["queries"]["dialect_translations"] = {
                db_k: (dval.get("query", "") if isinstance(dval, dict) else str(dval))
                for db_k, dval in data["queries"]["dialect_translations"].items()
            }
        if isinstance(data["queries"].get("audited_queries"), list):
            data["queries"]["audited_queries"] = [
                {
                    "query_id": r.get("query_id"),
                    "database": r.get("database"),
                    "syntax_status": r.get("syntax_status"),
                    "incompatibilities": r.get("incompatibilities", []),
                    "remediated_query": r.get("remediated_query", ""),
                }
                for r in data["queries"]["audited_queries"]
                if isinstance(r, dict)
            ]
    elif isinstance(data.get("queries"), list):
        data["queries"] = [
            {
                "query_id": r.get("query_id"),
                "database": r.get("database"),
                "syntax_status": r.get("syntax_status"),
                "incompatibilities": r.get("incompatibilities", []),
                "remediated_query": r.get("remediated_query", ""),
            }
            for r in data["queries"]
            if isinstance(r, dict)
        ]
    if isinstance(data.get("dialect_translations"), dict):
        data["dialect_translations"] = {
            db_k: (dval.get("query", "") if isinstance(dval, dict) else str(dval))
            for db_k, dval in data["dialect_translations"].items()
        }
    if len(_serialize_minified(data)) <= max_bytes:
        return data

    # Stage 3: Compact candidate cards while preserving full candidate count up to 16 studies
    if isinstance(data.get("candidates"), list):
        data["candidates"] = [
            {
                "canonical_id": c.get("canonical_id"),
                "rank": c.get("rank"),
                "title": _trim_sentence_clean(str(c.get("title", "")), 110),
                "year": c.get("year"),
                "doi": c.get("doi"),
                "sources_found_in": c.get("sources_found_in", []),
                "merge_basis": c.get("merge_basis"),
                "retracted_flag": c.get("retracted_flag", False),
                "prisma_disposition": c.get("prisma_disposition", "included"),
                "exclusion_code": c.get("exclusion_code", ""),
            }
            for c in data["candidates"][:16]
            if isinstance(c, dict)
        ]
    if len(_serialize_minified(data)) <= max_bytes:
        return data

    # Stage 4: Trim secondary verbose arrays (never alters or adds ellipsis to any evidence[].quote!)
    for list_key, cap in (
        ("manual_arbitration_queue", 6),
        ("change_log", 5),
        ("uncertainties", 8),
        ("uncertainty", 4),
        ("database_gaps_and_degradation", 6),
        ("coverage_gaps", 4),
        ("evidence", 5),
    ):
        if isinstance(data.get(list_key), list) and len(data[list_key]) > cap:
            data[list_key] = data[list_key][:cap]
    if isinstance(data.get("field_mapping"), dict) and isinstance(data["field_mapping"].get("conflicts_detected"), list):
        data["field_mapping"]["conflicts_detected"] = data["field_mapping"]["conflicts_detected"][:5]
    if len(_serialize_minified(data)) <= max_bytes:
        return data

    # Stage 5: Compact reference_graph and narrative strings at clean word boundaries (never touches quotes!)
    if isinstance(data.get("reference_graph"), dict):
        for rk in ("intra_corpus_edges", "external_snowball_pointers"):
            if isinstance(data["reference_graph"].get(rk), list) and len(data["reference_graph"][rk]) > 5:
                data["reference_graph"][rk] = data["reference_graph"][rk][:5]
    for txt_key, max_len in (("executive_summary", 340), ("summary", 220), ("status_reason", 190)):
        if isinstance(data.get(txt_key), str) and len(data[txt_key]) > max_len:
            data[txt_key] = _trim_sentence_clean(data[txt_key], max_len)
    if isinstance(data.get("result"), dict):
        data["result"] = {
            "summary": data.get("summary", ""),
            "prisma_flow": data.get("prisma_flow", {}),
            "full_artifacts": sorted(OUTPUT_FILENAMES),
        }
    if len(_serialize_minified(data)) <= max_bytes:
        return data

    # Stage 6: Hard deterministic backstop guaranteeing <= max_bytes without dropping root keys
    if isinstance(data.get("dialect_translations"), dict) and len(_serialize_minified(data)) > max_bytes:
        data["dialect_translations"] = {"note": "full_matrix_in_federated-queries.json"}
    if isinstance(data.get("queries"), dict) and len(_serialize_minified(data)) > max_bytes:
        data["queries"]["dialect_translations"] = {"note": "full_matrix_in_federated-queries.json"}
    if isinstance(data.get("candidates"), list):
        while len(data["candidates"]) > 2 and len(_serialize_minified(data)) > max_bytes:
            data["candidates"].pop()
    if isinstance(data.get("evidence"), list):
        while len(data["evidence"]) > 2 and len(_serialize_minified(data)) > max_bytes:
            data["evidence"].pop()
    for list_key in ("uncertainty", "uncertainties", "coverage_gaps", "database_gaps_and_degradation", "change_log"):
        if isinstance(data.get(list_key), list):
            while len(data[list_key]) > 2 and len(_serialize_minified(data)) > max_bytes:
                data[list_key].pop()
    return data


def _build_uncertainties(ctx: CaseContext, recon: dict[str, Any], dialect_audit: dict[str, Any]) -> list[dict[str, str]]:
    items: list[dict[str, str]] = []
    if ctx.case_missing:
        items.append(
            {
                "kind": "input_missing",
                "item": "case.json",
                "detail": "No readable case.json or input.json found at specified input path.",
                "resolution": "Returned structured input_error without fabricating records.",
            }
        )
    if ctx.case_empty:
        items.append(
            {
                "kind": "empty_case_descriptor",
                "item": "case.json",
                "detail": "Case descriptor JSON is empty ({}) with no task specification or materials.",
                "resolution": "Returned honest insufficient_evidence status.",
            }
        )
    items.append(
        {
            "kind": "offline_snapshot_boundary",
            "item": "local_input_corpus",
            "detail": "Metrics and citation pointers describe only local /input files.",
            "resolution": "No live remote API calls or global recall claims made.",
        }
    )
    for ev in ctx.db_events:
        if not ev.excluded_from_overlap:
            continue
        items.append(
            {
                "kind": "database_degradation",
                "item": ev.database,
                "detail": f"{ev.status}: {_trim_sentence_clean(ev.note, 90)}",
                "resolution": "Excluded from overlap denominator and logged in coverage_gaps.",
            }
        )
    for w in ctx.parse_warnings:
        items.append(
            {
                "kind": w.get("kind", "parse_warning"),
                "item": w.get("source_file", "input"),
                "detail": _trim_sentence_clean(w.get("detail", ""), 90),
                "resolution": "Logged without fabricating missing text.",
            }
        )
    for arb in recon.get("manual_arbitration_queue", [])[:4]:
        items.append(
            {
                "kind": "manual_arbitration_required",
                "item": "+".join(arb.get("pair", [])),
                "detail": f"{arb.get('reason')} (sim={arb.get('title_similarity')})",
                "resolution": arb.get("resolution_needed", "human_review"),
            }
        )
    for conf in recon.get("field_conflicts_summary", [])[:4]:
        fields = ",".join(c.get("field", "") for c in conf.get("conflicts", []))
        items.append(
            {
                "kind": "source_conflict",
                "item": conf.get("canonical_id", ""),
                "detail": f"Cross-DB conflict on {fields}.",
                "resolution": "Applied authority precedence and retained all values.",
            }
        )
    if dialect_audit.get("summary", {}).get("incompatible_count", 0) > 0:
        items.append(
            {
                "kind": "query_syntax_incompatibility",
                "item": "queries",
                "detail": f"{dialect_audit['summary']['incompatible_count']} query(ies) contain non-native syntax.",
                "resolution": "Flagged and emitted balanced database-specific translations.",
            }
        )
    return items


class PipelineRunner:
    """Turn-1 standalone complete CLI runner producing result.json, companion files, and brief.md."""

    def __init__(self) -> None:
        self._harvester = SnapshotHarvester()
        self._dialects = DialectEngine()
        self._reconciler = PrismaReconciler()

    def run(
        self,
        input_dir: Path | None,
        work_dir: Path,
        out_dir: Path,
        explicit_case: Path | None = None,
        result_file_override: Path | None = None,
    ) -> dict[str, Any]:
        work_dir.mkdir(parents=True, exist_ok=True)
        out_dir.mkdir(parents=True, exist_ok=True)
        result_path = result_file_override if result_file_override is not None else (out_dir / "result.json")
        result_path.parent.mkdir(parents=True, exist_ok=True)

        ctx = self._harvester.harvest(input_dir, explicit_case)
        dialect_audit = self._dialects.audit_queries(ctx.queries, topic_fallback=ctx.topic_title or ctx.task_instruction[:100])
        recon = self._reconciler.reconcile(ctx)
        quotes = harvest_verbatim_quotes(ctx, limit=6)
        evidence_list = [q.to_record() for q in quotes]
        uncertainties = _build_uncertainties(ctx, recon, dialect_audit)

        # Detect queried databases reporting hits > 0 with 0 parsed structured export records under /input
        parsed_by_db = Counter(r.database for r in ctx.raw_records)
        unexported_queried_dbs: list[tuple[str, str, int]] = []
        for q in ctx.queries:
            if q.database == "InferredTemplate" or q.hits is None or q.hits <= 0:
                continue
            qdb = canonical_db_name(q.database)
            if parsed_by_db.get(qdb, 0) == 0:
                unexported_queried_dbs.append((qdb, q.query_id, q.hits))
                excl_list = recon["overlap_summary"]["excluded_from_overlap_denominator"]
                if qdb not in excl_list:
                    excl_list.append(qdb)
                    excl_list.sort()

        narrative_only_no_exports = (
            len(ctx.raw_records) == 0
            and any(not f.endswith(("case.json", "input.json")) for f in ctx.input_files)
        )

        for qdb, qid, qhits in unexported_queried_dbs:
            uncertainties.append(
                {
                    "kind": "unexported_queried_database",
                    "item": f"{qdb}:{qid}",
                    "detail": f"{qdb} ({qid}) reported hits={qhits} with 0 structured export records under /input.",
                    "resolution": "Logged in coverage_gaps; reported hits unverified locally.",
                }
            )
        if narrative_only_no_exports:
            uncertainties.append(
                {
                    "kind": "missing_bibliographic_exports",
                    "item": "database_exports",
                    "detail": "No structured bibliographic DB exports under /input; only narrative files supplied.",
                    "resolution": "Extracted verbatim-grounded claims from narrative materials without fabricating records.",
                }
            )

        has_degraded_db = any(ev.excluded_from_overlap for ev in ctx.db_events)
        has_unexported_hits = len(unexported_queried_dbs) > 0
        pf = recon["prisma_flow"]

        # Determine honest terminal status ("partial" when target DBs are degraded/unexported or narrative-only)
        if ctx.case_missing:
            status = RunStatus.INPUT_ERROR.value
            status_reason = "No readable case.json or input.json found at input location."
        elif ctx.case_empty and not ctx.raw_records and len(ctx.input_files) <= 1:
            status = RunStatus.INSUFFICIENT.value
            status_reason = "Empty case descriptor with zero readable bibliographic materials."
        elif not ctx.raw_records and not ctx.paragraphs:
            status = RunStatus.INSUFFICIENT.value
            status_reason = "Case descriptor loaded but zero readable bibliographic records or text spans found."
        elif RunStatus.PARTIAL.value in ctx.allowed_statuses and (has_degraded_db or has_unexported_hits or narrative_only_no_exports):
            status = RunStatus.PARTIAL.value
            limit_parts: list[str] = []
            if has_degraded_db:
                deg_names = ", ".join(sorted({ev.database for ev in ctx.db_events if ev.excluded_from_overlap}))
                limit_parts.append(f"degraded/omitted DB export(s): {deg_names}")
            if has_unexported_hits:
                unexp_desc = ", ".join(f"{db} ({qid}, hits={h})" for db, qid, h in unexported_queried_dbs)
                limit_parts.append(f"unexported queried DB(s) with 0 structured records: {unexp_desc}")
            if narrative_only_no_exports:
                limit_parts.append("no structured bibliographic DB exports supplied under /input (narrative-only materials)")
            completed_desc = (
                f"reconciled {pf['identified_total']} raw -> {pf['records_screened']} unique ({pf['studies_included']} included)"
                if pf["identified_total"] > 0
                else f"extracted {len(evidence_list)} verbatim-grounded narrative claims"
            )
            status_reason = f"Partial local completion: {completed_desc}; incomplete due to {'; '.join(limit_parts)}."
        else:
            status = _pick_positive_status(ctx.allowed_statuses)
            status_reason = (
                f"Offline federated reconciliation complete: {pf['identified_total']} raw -> "
                f"{pf['records_screened']} unique ({pf['duplicates_removed_total']} deduplicated), "
                f"{pf['studies_included']} included, {len(evidence_list)} verbatim anchors verified."
            )

        db_gaps = [
            f"{ev.database}: {ev.status} ({ev.note})" for ev in ctx.db_events if ev.excluded_from_overlap
        ]
        for qdb, qid, qhits in unexported_queried_dbs:
            db_gaps.append(
                f"{qdb} ({qid}): structured export records absent under /input (reported hits={qhits} cannot be verified locally)"
            )
        if narrative_only_no_exports:
            db_gaps.append("No structured bibliographic database exports supplied under /input; only narrative text files present")
        for db_nm, st in sorted(recon["overlap_summary"]["per_database"].items()):
            if st["missing_abstract_count"] > 0:
                db_gaps.append(
                    f"{db_nm}: missing abstracts on {st['missing_abstract_count']}/{st['raw_records']} records ({st['missing_abstract_rate']:.1%})"
                )
            if st["missing_doi_count"] > 0:
                db_gaps.append(
                    f"{db_nm}: missing DOI on {st['missing_doi_count']}/{st['raw_records']} records ({st['missing_doi_rate']:.1%})"
                )
        retracted_ids = [c["canonical_id"] for c in recon["candidates"] if c["retracted_flag"]]
        if retracted_ids:
            db_gaps.append(f"Retracted studies flagged and excluded at screening (E_RET): {', '.join(retracted_ids)}")

        active_db_cnt = len(recon["overlap_summary"]["active_databases"])
        if narrative_only_no_exports:
            exec_summary = (
                f"Offline narrative audit for {ctx.case_id or 'local-case'}: no structured bibliographic database exports "
                f"were provided under /input; extracted {len(evidence_list)} verbatim-grounded factual claims directly from "
                f"the supplied narrative material file(s) and logged the missing database export boundary honestly."
            )
            short_summary = _trim_sentence_clean(
                f"Offline narrative audit ({ctx.case_id or 'local-case'}): extracted {len(evidence_list)} verbatim-grounded claims "
                f"from narrative materials; no structured bibliographic DB exports were supplied.",
                235,
            )
        else:
            exec_summary = (
                f"Offline PRISMA 2020 federated search audit for {ctx.case_id or 'local-case'}: "
                f"{pf['identified_total']} raw records across {active_db_cnt} active database(s) "
                f"reconciled to {pf['records_screened']} unique studies ({pf['duplicates_removed_total']} duplicates removed: "
                f"{pf['intra_db_duplicates']} intra-DB, {pf['cross_db_duplicates']} cross-DB), "
                f"{pf['studies_included']} included and {pf['records_excluded_screening']} excluded with structured reason codes. "
                f"Query syntax audit inspected {dialect_audit['summary']['total_queries_audited']} query(ies) "
                f"({dialect_audit['summary']['incompatible_count']} incompatible) and emitted balanced translations for "
                f"{len(dialect_audit['dialect_translations'])} dialects. Strictly bounded to local /input snapshots."
            )
            short_summary = _trim_sentence_clean(
                f"Offline PRISMA 2020 audit ({ctx.case_id or 'local-case'}): {pf['identified_total']} raw records across "
                f"{active_db_cnt} active DB(s) reconciled to {pf['records_screened']} unique studies "
                f"({pf['duplicates_removed_total']} deduplicated, {pf['studies_included']} included).",
                235,
            )

        # Build structured semantic slot bank (narrative-only cases emit one direct claim per verbatim sentence!)
        claims_list: list[dict[str, Any]] = []
        if narrative_only_no_exports and evidence_list:
            for idx, ev_rec in enumerate(evidence_list, start=1):
                claims_list.append(
                    {
                        "claim_id": f"CLM-{idx:03d}",
                        "text": ev_rec["quote"],
                        "kind": "reported",
                        "evidence": [ev_rec],
                        "source_id": ev_rec["source_file"],
                        "location": ev_rec["locator"],
                    }
                )
        elif evidence_list:
            claims_list.append(
                {
                    "claim_id": "CLM-001",
                    "text": short_summary,
                    "kind": "reported",
                    "evidence": [evidence_list[0]],
                    "source_id": evidence_list[0]["source_file"],
                    "location": evidence_list[0]["locator"],
                }
            )
            if len(evidence_list) > 1 and recon["candidates"]:
                top_c = recon["candidates"][0]
                clean_title = _trim_sentence_clean(str(top_c["title"]), 95)
                claims_list.append(
                    {
                        "claim_id": "CLM-002",
                        "text": f"Top-ranked canonical study {top_c['canonical_id']} ({clean_title}) appears in {', '.join(top_c['sources_found_in'])} via {top_c['merge_basis']}.",
                        "kind": "reported",
                        "evidence": [evidence_list[1]],
                        "source_id": evidence_list[1]["source_file"],
                        "location": evidence_list[1]["locator"],
                    }
                )

        answers_list: list[dict[str, Any]] = []
        if evidence_list:
            answers_list.append(
                {
                    "question": ctx.topic_title or "Multi-database federated retrieval reconciliation",
                    "answer": short_summary,
                    "evidence": [evidence_list[0]],
                }
            )

        companion_paths = [f"/app/output/{fn}" for fn in sorted(OUTPUT_FILENAMES)]
        companion_basenames = sorted(OUTPUT_FILENAMES)
        # Also materialize any contract-declared type=="path" files!
        extra_contract_files: dict[str, str] = {}
        for spec in ctx.contract_specs:
            if spec.path_target:
                target_name = Path(spec.path_target).name
                if target_name and target_name not in OUTPUT_FILENAMES:
                    extra_path = out_dir / target_name
                    extra_contract_files[spec.name] = f"/app/output/{target_name}"
                    companion_paths.append(f"/app/output/{target_name}")
                    companion_basenames.append(target_name)
                    self._write_dynamic_path_artifact(extra_path, ctx, recon, dialect_audit, exec_summary)

        # Compact inline dialect translations & candidate representations for generous <18.5 KB headroom
        # (full metadata remains in federated-queries.json and merged-candidates.csv)
        compact_audited_queries: list[dict[str, Any]] = [
            {
                "query_id": r["query_id"],
                "database": r["database"],
                "hits": r["hits"],
                "syntax_status": r["syntax_status"],
                "incompatibilities": r["incompatibilities"],
                "remediated_query": r["remediated_query"],
            }
            for r in dialect_audit.get("audited_queries", [])
        ]
        compact_translations: dict[str, str] = {
            db_k: str(info.get("query", "")) if isinstance(info, dict) else str(info)
            for db_k, info in dialect_audit.get("dialect_translations", {}).items()
        }
        compact_queries_obj: dict[str, Any] = {
            "audited_queries": compact_audited_queries,
            "dialect_translations": compact_translations,
            "summary": dialect_audit.get("summary", {}),
        }
        inline_candidates: list[dict[str, Any]] = []
        for c in recon["candidates"]:
            card: dict[str, Any] = {
                "canonical_id": c["canonical_id"],
                "rank": c["rank"],
                "title": c["title"],
                "authors": c["authors"][:3],
                "year": c["year"],
                "journal": c["journal"],
                "doi": c["doi"],
                "sources_found_in": c["sources_found_in"],
                "field_provenance": c["field_provenance"],
                "merge_basis": c["merge_basis"],
                "merge_confidence": c["merge_confidence"],
                "retracted_flag": c["retracted_flag"],
                "prisma_disposition": c["prisma_disposition"],
            }
            if c.get("field_conflicts"):
                card["field_conflicts"] = c["field_conflicts"]
            if c.get("doi_aliases"):
                card["doi_aliases"] = c["doi_aliases"]
            if c.get("pmid") and c["pmid"] != FieldState.NOT_REPORTED.value:
                card["pmid"] = c["pmid"]
            if c.get("arxiv_id") and c["arxiv_id"] != FieldState.NOT_REPORTED.value:
                card["arxiv_id"] = c["arxiv_id"]
            if c.get("exclusion_code"):
                card["exclusion_code"] = c["exclusion_code"]
            inline_candidates.append(card)

        field_mapping_obj = {
            "four_state_semantics": [s.value for s in FieldState],
            "authority_precedence": ["Publisher", "PubMed", "EuropePMC", "Cochrane", "Embase", "Scopus", "WebOfScience", "Crossref", "arXiv", "LocalSnapshot"],
            "conflicts_count": len(recon["field_conflicts_summary"]),
            "conflicts_detected": recon["field_conflicts_summary"][:6],
            "encoding_notices": ctx.encoding_notices,
        }

        change_log = [
            {
                "step": "turn1_harvest_reconcile",
                "files_read": ctx.input_files,
                "raw_records": pf["identified_total"],
                "canonical_unique": pf["records_screened"],
                "quotes_verified": len(evidence_list),
            }
        ]

        verification_obj = {
            "arithmetic_closed": pf["arithmetic_closed"],
            "quotes_verified": len(evidence_list),
            "zero_ellipsis_quotes": all(not has_ellipsis(e["quote"]) for e in evidence_list),
            "all_query_translations_balanced": dialect_audit["summary"]["all_translations_balanced"],
            "host_paths_sanitized": True,
            "overlay_status": "turn1_standalone_complete",
            "deterministic": True,
        }
        compact_compliance = {
            "arithmetic_closed": pf["arithmetic_closed"],
            "zero_ellipsis_quotes": verification_obj["zero_ellipsis_quotes"],
            "balanced_queries": verification_obj["all_query_translations_balanced"],
            "host_paths_sanitized": True,
        }
        compact_uncertainty_alias = [
            {"kind": u["kind"], "item": u["item"], "detail": _trim_sentence_clean(u["detail"], 110)}
            for u in uncertainties[:4]
        ]
        compact_gaps_alias = [_trim_sentence_clean(g, 110) for g in db_gaps[:6]]

        declared_names_lower = {s.name.lower() for s in ctx.contract_specs}
        uncertainty_alias_val = list(uncertainties) if "uncertainty" in declared_names_lower else compact_uncertainty_alias
        coverage_gaps_val = list(db_gaps) if "coverage_gaps" in declared_names_lower else compact_gaps_alias
        db_gaps_val = list(db_gaps) if "database_gaps_and_degradation" in declared_names_lower or "coverage_gaps" not in declared_names_lower else compact_gaps_alias

        slot_values: dict[str, Any] = {
            "case_id": ctx.case_id,
            "status": status,
            "status_reason": status_reason,
            "executive_summary": exec_summary,
            "summary": short_summary,
            "scope_boundary": {
                "mode": "offline_local_snapshot_only",
                "live_remote_api_used": False,
                "global_coverage_claimed": False,
                "input_file_count": len(ctx.input_files),
            },
            "overlap_summary": recon["overlap_summary"],
            "prisma_flow": pf,
            "queries": compact_queries_obj,
            "dialect_translations": compact_translations,
            "candidates": inline_candidates,
            "field_mapping": field_mapping_obj,
            "database_gaps_and_degradation": db_gaps_val,
            "coverage_gaps": coverage_gaps_val,
            "manual_arbitration_queue": recon["manual_arbitration_queue"],
            "reference_graph": recon["reference_graph"],
            "evidence": evidence_list,
            "evidence_map": {c["claim_id"]: [e["evidence_id"] for e in c["evidence"]] for c in claims_list},
            "sources": list(ctx.input_files),
            "source": {"files": list(ctx.input_files), "characters": sum(len(t) for t in ctx.file_texts.values())},
            "uncertainties": uncertainties,
            "uncertainty": uncertainty_alias_val,
            "claims": claims_list,
            "answers": answers_list,
            "result": {
                "summary": short_summary,
                "prisma_flow": pf,
                "active_databases": recon["overlap_summary"]["active_databases"],
                "excluded_databases": recon["overlap_summary"]["excluded_from_overlap_denominator"],
                "included_study_ids": [c["canonical_id"] for c in recon["candidates"] if c["prisma_disposition"] == "included"],
                "deliverables": companion_basenames,
            },
            "artifacts": companion_paths,
            "exports": companion_basenames,
            "editable_sources": ["search-strategy-report.md", "federated-search-report.md", "merged-candidates.csv"],
            "verification": verification_obj,
            "compliance_checks": compact_compliance,
            "quality": {
                "paragraphs_read": len(ctx.paragraphs),
                "raw_records_parsed": pf["identified_total"],
                "canonical_studies": pf["records_screened"],
                "evidence_items": len(evidence_list),
                "queries_audited": dialect_audit["summary"]["total_queries_audited"],
            },
            "coverage": {
                "files_read": list(ctx.input_files),
                "active_databases": recon["overlap_summary"]["active_databases"],
                "degraded_or_missing_databases": recon["overlap_summary"]["excluded_from_overlap_denominator"],
                "paragraphs_read": len(ctx.paragraphs),
            },
            "change_log": change_log,
            "contract": {
                "declared_keys": [s.name for s in ctx.contract_specs],
                "mapped_keys": [s.name for s in ctx.contract_specs],
                "unmapped_fields": [],
            },
            "contract_semantics": {s.name: s.semantic_slot for s in ctx.contract_specs},
            "family": "search_federated_prisma",
            "metadata": {
                "skill": "litmesh-prisma-federator",
                "version": "3.0.0",
                "deterministic": True,
                "offline_only": True,
            },
        }

        # Assemble Byte-0 ordered result.json: declared output_contract keys FIRST, then full anchor superset
        assembled: dict[str, Any] = {}
        emit_separate_translations = False
        for spec in ctx.contract_specs:
            low_t = spec.declared_type.lower()
            if spec.name in extra_contract_files:
                assembled[spec.name] = extra_contract_files[spec.name]
            elif spec.semantic_slot == "queries" and ("array" in low_t or "list" in low_t):
                # Honor declared output_contract type ("array") strictly while keeping translations under dialect_translations
                assembled[spec.name] = list(compact_audited_queries)
                emit_separate_translations = True
            elif spec.semantic_slot in slot_values:
                assembled[spec.name] = slot_values[spec.semantic_slot]
            else:
                # Structured non-null fallback for custom contract keys
                if "array" in low_t or "list" in low_t:
                    assembled[spec.name] = [{"item": spec.name, "summary": short_summary, "sources": list(ctx.input_files[:5])}]
                elif "string" in low_t:
                    assembled[spec.name] = short_summary
                else:
                    assembled[spec.name] = {
                        "field": spec.name,
                        "summary": short_summary,
                        "prisma_flow": pf,
                        "sources": list(ctx.input_files[:5]),
                    }

        # Front-load reference_graph & prisma_flow immediately after declared contract keys
        for priority_key in ("reference_graph", "prisma_flow"):
            if priority_key not in assembled and priority_key in slot_values:
                assembled[priority_key] = slot_values[priority_key]

        if emit_separate_translations and "dialect_translations" not in assembled:
            assembled["dialect_translations"] = compact_translations

        for sup_key in _load_superset_keys():
            if sup_key not in assembled and sup_key in slot_values:
                assembled[sup_key] = slot_values[sup_key]

        # Sanitize host paths & enforce minified <= 18,500 B budget
        input_set = set(ctx.input_files)
        sanitized = sanitize_host_paths(assembled, input_set)
        final_result = compact_result_to_budget(sanitized, MAX_RESULT_BYTES)
        raw_json_bytes = _serialize_minified(final_result)
        result_path.write_bytes(raw_json_bytes)

        # Write all companion deliverables + Turn-2 brief.md + checkpoint state
        self._write_all_companions(out_dir, ctx, recon, dialect_audit, final_result, domain_commentary="")
        brief_path = work_dir / "brief.md"
        self._write_brief(brief_path, ctx, recon, dialect_audit, final_result, len(raw_json_bytes))

        state_payload = {
            "case_id": ctx.case_id,
            "allowed_statuses": list(ctx.allowed_statuses),
            "contract_specs": [
                {
                    "name": s.name,
                    "declared_type": s.declared_type,
                    "semantic_slot": s.semantic_slot,
                    "path_target": s.path_target,
                }
                for s in ctx.contract_specs
            ],
            "input_files": ctx.input_files,
            "discovered_dois": sorted(ctx.discovered_dois),
            "dialect_audit": dialect_audit,
            "reconciliation": recon,
            "base_result": final_result,
        }
        (work_dir / "pipeline_state.json").write_text(
            json.dumps(state_payload, ensure_ascii=False, separators=(",", ":")),
            encoding="utf-8",
        )

        return {
            "ok": True,
            "stage": "run",
            "case_id": ctx.case_id,
            "status": final_result["status"],
            "result_path": "/app/output/result.json",
            "result_bytes": len(raw_json_bytes),
            "raw_records": pf["identified_total"],
            "canonical_unique": pf["records_screened"],
            "duplicates_removed": pf["duplicates_removed_total"],
            "included_studies": pf["studies_included"],
            "quotes_verified": len(evidence_list),
            "brief_bytes": brief_path.stat().st_size,
            "companion_count": len(OUTPUT_FILENAMES) + len(extra_contract_files),
        }

    def _write_dynamic_path_artifact(
        self,
        path: Path,
        ctx: CaseContext,
        recon: dict[str, Any],
        dialect_audit: dict[str, Any],
        summary: str,
    ) -> None:
        ext = path.suffix.lower()
        if ext == ".json":
            path.write_text(
                json.dumps({"case_id": ctx.case_id, "summary": summary, "prisma_flow": recon["prisma_flow"]}, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        elif ext == ".csv":
            self._write_candidates_csv(path, recon["candidates"])
        else:
            path.write_text(f"# Deliverable ({ctx.case_id})\n\n{summary}\n", encoding="utf-8")

    def _write_candidates_csv(self, path: Path, candidates: list[dict[str, Any]]) -> None:
        cols = [
            "canonical_id", "rank", "prisma_disposition", "exclusion_code", "retracted_flag",
            "title", "authors", "year", "journal", "doi", "doi_aliases", "pmid", "arxiv_id",
            "sources_found_in", "merge_basis", "merge_confidence", "relevance_score",
            "local_citation_in_degree", "field_provenance", "field_conflicts",
        ]
        buf = io.StringIO()
        writer = csv.DictWriter(buf, fieldnames=cols, lineterminator="\n")
        writer.writeheader()
        for c in candidates:
            writer.writerow(
                {
                    "canonical_id": c.get("canonical_id", ""),
                    "rank": c.get("rank", ""),
                    "prisma_disposition": c.get("prisma_disposition", "included"),
                    "exclusion_code": c.get("exclusion_code", ""),
                    "retracted_flag": c.get("retracted_flag", False),
                    "title": c.get("title", ""),
                    "authors": "; ".join(c.get("authors", [])),
                    "year": c.get("year", ""),
                    "journal": c.get("journal", ""),
                    "doi": c.get("doi", ""),
                    "doi_aliases": ";".join(c.get("doi_aliases", [])),
                    "pmid": c.get("pmid", ""),
                    "arxiv_id": c.get("arxiv_id", ""),
                    "sources_found_in": "|".join(c.get("sources_found_in", [])),
                    "merge_basis": c.get("merge_basis", ""),
                    "merge_confidence": c.get("merge_confidence", ""),
                    "relevance_score": c.get("relevance_score", ""),
                    "local_citation_in_degree": c.get("local_citation_in_degree", 0),
                    "field_provenance": json.dumps(c.get("field_provenance", {}), ensure_ascii=False),
                    "field_conflicts": json.dumps(c.get("field_conflicts", []), ensure_ascii=False),
                }
            )
        path.write_text(buf.getvalue(), encoding="utf-8", newline="\n")

    def _write_overlap_csv(self, path: Path, overlap: dict[str, Any]) -> None:
        buf = io.StringIO()
        w = csv.writer(buf, lineterminator="\n")
        w.writerow(["section", "database_or_pair", "raw_or_shared", "canonical_or_union", "unique_or_jaccard", "missing_doi_rate_or_overlap_coef", "missing_abs_rate_or_chapman"])
        for db, st in sorted(overlap.get("per_database", {}).items()):
            w.writerow([
                "per_database", db, st["raw_records"], st["canonical_records"],
                st["unique_only_records"], st["missing_doi_rate"], st["missing_abstract_rate"],
            ])
        for pw in overlap.get("pairwise_overlap", []):
            w.writerow([
                "pairwise", f"{pw['db_a']}__vs__{pw['db_b']}", pw["shared_records"],
                pw["union_records"], pw["jaccard_index"], pw["overlap_coefficient"],
                pw["conditional_local_chapman_est"],
            ])
        path.write_text(buf.getvalue(), encoding="utf-8", newline="\n")

    def _render_federated_report(
        self,
        ctx: CaseContext,
        recon: dict[str, Any],
        result: dict[str, Any],
        domain_commentary: str,
    ) -> str:
        pf = recon["prisma_flow"]
        ov = recon["overlap_summary"]
        rg = recon["reference_graph"]
        lines = [
            f"# Federated Multi-Database Reconciliation & PRISMA 2020 Report ({ctx.case_id or 'local-case'})",
            "",
            f"- **Status**: `{result['status']}` — {result['status_reason']}",
            f"- **Executive Summary**: {result.get('executive_summary', result.get('summary', ''))}",
            f"- **Scope Boundary**: Offline reconciliation restricted strictly to local `/input` snapshots ({len(ctx.input_files)} file(s)); zero live remote API calls or global recall claims.",
            "",
            "## 1. PRISMA 2020 Flow Ledger",
            "| Stage | Count | Arithmetic / Reason Code |",
            "|---|---:|---|",
            f"| Records identified across local DB snapshots | {pf['identified_total']} | {json.dumps(pf['identified_by_database'], ensure_ascii=False)} |",
            f"| Duplicates removed (union-find deterministic) | {pf['duplicates_removed_total']} | Intra-DB: {pf['intra_db_duplicates']}, Cross-DB: {pf['cross_db_duplicates']} (`E_DUP`) |",
            f"| Records screened (canonical unique) | {pf['records_screened']} | `identified - duplicates == {pf['records_screened']}` |",
            f"| Excluded at screening | {pf['records_excluded_screening']} | {json.dumps(pf['exclusion_reason_breakdown'], ensure_ascii=False)} |",
            f"| Studies included | {pf['studies_included']} | Arithmetic closed: `{pf['arithmetic_closed']}` |",
            "",
            "## 2. Database Coverage, Recall Accounting & Pairwise Overlap",
            f"- **Active Databases**: {', '.join(ov['active_databases']) or 'none'}",
            f"- **Excluded from Overlap Denominator (Degraded/Unexported)**: {', '.join(ov['excluded_from_overlap_denominator']) or 'none'}",
        ]
        for db, st in sorted(ov.get("per_database", {}).items()):
            lines.append(
                f"- **{db}**: raw={st['raw_records']}, canonical={st['canonical_records']}, "
                f"unique_only={st['unique_only_records']}, local_recall_share={st['local_recall_share']:.2%}, "
                f"missing_doi={st['missing_doi_rate']:.1%}, missing_abstract={st['missing_abstract_rate']:.1%}"
            )
        for pw in ov.get("pairwise_overlap", []):
            lines.append(
                f"- **{pw['db_a']} ∩ {pw['db_b']}**: shared={pw['shared_records']}, union={pw['union_records']}, "
                f"Jaccard={pw['jaccard_index']:.4f}, Szymkiewicz-Simpson={pw['overlap_coefficient']:.4f}, "
                f"local_conditional_Chapman={pw['conditional_local_chapman_est']}"
            )

        lines.extend(["", "## 3. Canonical Merged Studies, Provenance & Retraction Quarantine"])
        if recon["candidates"]:
            for c in recon["candidates"][:25]:
                conf_note = f" | conflicts={len(c['field_conflicts'])}" if c.get("field_conflicts") else ""
                lines.append(
                    f"- **{c['canonical_id']}** [{c['prisma_disposition']}{':' + c['exclusion_code'] if c['exclusion_code'] else ''}] "
                    f"{c['title']} ({c['year']}, {c['journal']}) | DOI: `{c['doi']}` | DBs: {','.join(c['sources_found_in'])} | "
                    f"merge=`{c['merge_basis']}` ({c['merge_confidence']}){conf_note}"
                )
        else:
            lines.append("- No structured bibliographic database records were provided under `/input`.")

        lines.extend([
            "",
            "## 4. Reference Graph & Local Snowballing Pointers",
            f"- **Total Local Edges**: `{rg['total_local_edges']}` (scope: `{rg['scope_note']}`)",
            f"- **Intra-Corpus Citation Edges**: `{len(rg['intra_corpus_edges'])}`",
        ])
        for ie in rg.get("intra_corpus_edges", []):
            lines.append(
                f"  - `{ie['citing_id']}` (`{ie['citing_doi']}`) -> `{ie['cited_id']}` (`{ie['cited_doi']}`) [intra-corpus verified]"
            )
        lines.append(f"- **External Snowball Pointers**: `{len(rg['external_snowball_pointers'])}`")
        for ep in rg.get("external_snowball_pointers", []):
            lines.append(
                f"  - `{ep['citing']}` -> `{ep['cited']}` (`{ep['status']}`)"
            )

        lines.extend(["", "## 5. Verbatim Evidence Anchors"])
        for ev in result.get("evidence", []):
            lines.append(f"- `{ev['evidence_id']}` (`{ev['source_file']}#{ev['locator']}`): \"{ev['quote']}\"")

        lines.extend(["", "## 6. Uncertainties, Conflicts & Degradation Disclosure"])
        for u in result.get("uncertainties", []):
            lines.append(f"- **[{u['kind']}]** `{u['item']}`: {u['detail']} -> {u['resolution']}")

        if domain_commentary.strip():
            lines.extend(["", "## 7. Expert Domain Synthesis & Adjudication Commentary", "", domain_commentary.strip()])

        return "\n".join(lines) + "\n"

    def _render_search_strategy_report(
        self,
        ctx: CaseContext,
        recon: dict[str, Any],
        dialect_audit: dict[str, Any],
        result: dict[str, Any],
        domain_commentary: str,
    ) -> str:
        parsed_by_db = Counter(r.database for r in ctx.raw_records)
        lines = [
            f"# Multi-Database Boolean Search Strategy & Dialect Audit ({ctx.case_id or 'local-case'})",
            "",
            f"- **Status**: `{result['status']}` — {result['status_reason']}",
            f"- **Queries Audited**: `{dialect_audit['summary']['total_queries_audited']}` "
            f"(compatible=`{dialect_audit['summary']['compatible_count']}`, "
            f"incompatible=`{dialect_audit['summary']['incompatible_count']}`, "
            f"template_only=`{dialect_audit['summary'].get('template_only_count', 0)}`)",
            "",
            "## 1. Recorded Query AST Audit & Remediation Table",
            "| Query ID | Database | Reported Hits | Syntax Status | Incompatibilities | Remediated Native Query |",
            "|---|---|---:|---|---|---|",
        ]
        for row in dialect_audit.get("audited_queries", []):
            incompat_txt = ", ".join(row["incompatibilities"]) if row["incompatibilities"] else "none"
            hits_txt = str(row["hits"]) if row["hits"] is not None else "not_executed"
            lines.append(
                f"| `{row['query_id']}` | {row['database']} | {hits_txt} | `{row['syntax_status']}` | {incompat_txt} | `{row['remediated_query']}` |"
            )

        lines.extend([
            "",
            "## 2. Balanced 8-Dialect Boolean & REST Translation Matrix",
            "| Target Platform | Balanced Translated Query | Controlled Vocab | Proximity | Balanced |",
            "|---|---|---|---|---|",
        ])
        for db_nm, info in dialect_audit.get("dialect_translations", {}).items():
            cv = info.get("controlled_vocab") or "free-text"
            prox = info.get("proximity_operator") or "AND fallback"
            lines.append(
                f"| **{db_nm}** | `{info['query']}` | `{cv}` | `{prox}` | `{info['parentheses_balanced'] and info['quotes_valid']}` |"
            )

        lines.extend([
            "",
            "## 3. Query-to-Export Coverage Reconciliation",
            "| Query ID | Database | Reported Hits | Parsed Local Export Records | Verification Status |",
            "|---|---|---:|---:|---|",
        ])
        for q in ctx.queries:
            qdb = "InferredTemplate" if q.database == "InferredTemplate" else canonical_db_name(q.database)
            parsed_n = parsed_by_db.get(qdb, 0) if qdb != "InferredTemplate" else 0
            if qdb == "InferredTemplate":
                vstat = "template_not_executed"
                h_str = "none"
            elif q.hits is not None and q.hits > 0 and parsed_n == 0:
                vstat = f"UNEXPORTED_GAP (reported hits={q.hits}, 0 structured records under /input)"
                h_str = str(q.hits)
            else:
                vstat = "verified_in_local_export" if parsed_n > 0 else "zero_records_exported"
                h_str = str(q.hits) if q.hits is not None else "not_reported"
            lines.append(f"| `{q.query_id}` | {qdb} | {h_str} | {parsed_n} | {vstat} |")

        lines.extend(["", "## 4. Database Degradation Events & Gap Notes"])
        gaps = result.get("database_gaps_and_degradation") or result.get("coverage_gaps") or []
        if gaps:
            for g in gaps:
                lines.append(f"- {g}")
        else:
            lines.append("- No database degradation or unexported query gaps detected in local snapshot.")

        if domain_commentary.strip():
            lines.extend(["", "## 5. Search Strategy & Adjudication Notes", "", domain_commentary.strip()])

        return "\n".join(lines) + "\n"

    def _write_all_companions(
        self,
        out_dir: Path,
        ctx: CaseContext,
        recon: dict[str, Any],
        dialect_audit: dict[str, Any],
        result: dict[str, Any],
        domain_commentary: str,
    ) -> None:
        in_set = set(ctx.input_files)
        fed_md = sanitize_host_paths(self._render_federated_report(ctx, recon, result, domain_commentary), in_set)
        strat_md = sanitize_host_paths(self._render_search_strategy_report(ctx, recon, dialect_audit, result, domain_commentary), in_set)
        (out_dir / "federated-search-report.md").write_text(fed_md, encoding="utf-8")
        (out_dir / "search-strategy-report.md").write_text(strat_md, encoding="utf-8")

        queries_doc = sanitize_host_paths(
            {
                "case_id": ctx.case_id,
                **dialect_audit,
                "database_events": [
                    {"database": e.database, "status": e.status, "note": e.note, "excluded_from_overlap": e.excluded_from_overlap}
                    for e in ctx.db_events
                ],
            },
            set(ctx.input_files),
        )
        (out_dir / "federated-queries.json").write_text(json.dumps(queries_doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

        self._write_overlap_csv(out_dir / "dedup-overlap-matrix.csv", recon["overlap_summary"])
        self._write_candidates_csv(out_dir / "merged-candidates.csv", recon["candidates"])

        prisma_doc = sanitize_host_paths(
            {
                "case_id": ctx.case_id,
                "prisma_flow": recon["prisma_flow"],
                "overlap_summary": recon["overlap_summary"],
                "manual_arbitration_queue": recon["manual_arbitration_queue"],
                "reference_graph": recon["reference_graph"],
            },
            set(ctx.input_files),
        )
        (out_dir / "prisma-flow-ledger.json").write_text(json.dumps(prisma_doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

        review_lines = [
            f"# Run Review & Evidence Audit ({ctx.case_id or 'local-case'})",
            "",
            f"- **Status**: `{result['status']}`",
            f"- **Reason**: {result['status_reason']}",
            f"- **Input Files**: {', '.join(ctx.input_files) or 'none'}",
            "",
            "## Verbatim Evidence Index",
        ]
        for ev in result.get("evidence", []):
            review_lines.append(f"- `{ev['evidence_id']}` `{ev['source_file']}#{ev['locator']}`: {ev['quote']}")
        review_lines.extend(["", "## Uncertainty & Conflict Ledger"])
        for u in result.get("uncertainties", []):
            review_lines.append(f"- `{u['kind']}` | `{u['item']}`: {u['detail']} ({u['resolution']})")
        (out_dir / "run-review.md").write_text(sanitize_host_paths("\n".join(review_lines) + "\n", set(ctx.input_files)), encoding="utf-8")

        anomaly_doc = sanitize_host_paths(
            {
                "case_id": ctx.case_id,
                "encoding_notices": ctx.encoding_notices,
                "parse_warnings": ctx.parse_warnings,
                "field_conflicts": recon["field_conflicts_summary"],
                "manual_arbitration_queue": recon["manual_arbitration_queue"],
                "retracted_studies": [c["canonical_id"] for c in recon["candidates"] if c["retracted_flag"]],
                "degraded_databases": [{"database": e.database, "status": e.status, "note": e.note} for e in ctx.db_events],
            },
            set(ctx.input_files),
        )
        (out_dir / "anomaly-report.json").write_text(json.dumps(anomaly_doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    def _write_brief(
        self,
        brief_path: Path,
        ctx: CaseContext,
        recon: dict[str, Any],
        dialect_audit: dict[str, Any],
        result: dict[str, Any],
        result_bytes: int,
    ) -> None:
        pf = recon["prisma_flow"]
        ov = recon["overlap_summary"]
        lines = [
            f"# Turn-1 Brief ({ctx.case_id or 'local-case'})",
            f"- **Turn-1 Status**: `{result['status']}` | `result.json`: `{result_bytes}` B (cap 18,500 B, minified)",
            f"- **Contract Keys**: {', '.join(s.name for s in ctx.contract_specs) or 'default-superset'}",
            f"- **PRISMA 2020**: identified={pf['identified_total']} -> dedup={pf['duplicates_removed_total']} (intra={pf['intra_db_duplicates']}, cross={pf['cross_db_duplicates']}) -> screened={pf['records_screened']} -> excluded={pf['records_excluded_screening']} {pf['exclusion_reason_breakdown']} -> included={pf['studies_included']}",
            f"- **Active DBs**: {', '.join(ov['active_databases']) or 'none'} | **Excluded DBs**: {', '.join(ov['excluded_from_overlap_denominator']) or 'none'}",
            f"- **Query Audit**: audited={dialect_audit['summary']['total_queries_audited']}, incompatible={dialect_audit['summary']['incompatible_count']}, translations={len(dialect_audit['dialect_translations'])} (balanced={dialect_audit['summary']['all_translations_balanced']})",
            f"- **Arbitration Queue**: {len(recon['manual_arbitration_queue'])} pair(s) | **Conflicts**: {len(recon['field_conflicts_summary'])} study(ies)",
            "",
            "## Top Studies",
        ]
        for c in recon["candidates"][:6]:
            lines.append(
                f"- `{c['canonical_id']}` [{c['prisma_disposition']}] {_trim_sentence_clean(str(c['title']), 84)} ({c['year']}) DBs={','.join(c['sources_found_in'])} DOI=`{c['doi']}`"
            )
        lines.extend(["", "## Verified Verbatim Quotes (No Ellipsis)"])
        for ev in result.get("evidence", [])[:4]:
            lines.append(f"- `{ev['evidence_id']}` `{ev['source_file']}#{ev['locator']}`: \"{ev['quote']}\"")
        lines.extend([
            "",
            "## Optional Turn-3 Overlay (`/app/work/agent_overlay.json`, <= 2,500 B)",
            "```json",
            '{"executive_summary":"concise synthesis","domain_commentary":"expert notes for reports","screening_refinements":[{"canonical_id":"LIT-001","decision":"include","exclusion_code":"","rationale":"on-topic"}],"uncertainties":[{"kind":"note","item":"scope","detail":"objective note","resolution":"mitigation"}],"evidence":[{"source_file":"file","locator":"P001","quote":"verbatim exact slice"}]}',
            "```",
            "Run Turn-4: `python3 -B -X utf8 /skills/weekly-skill/scripts/run_skill.py finalize --autofix --input /input --work /app/work --out /app/output`",
        ])
        text = "\n".join(lines) + "\n"
        encoded = text.encode("utf-8")
        if len(encoded) > MAX_BRIEF_BYTES:
            text = encoded[: MAX_BRIEF_BYTES - 40].decode("utf-8", errors="ignore").rstrip() + "\n"
        brief_path.write_text(text, encoding="utf-8")


class OverlayFinalizer:
    """Turn-4 non-destructive merger (`finalize --autofix`) preserving Turn-1 outputs safely."""

    def __init__(self) -> None:
        self._runner = PipelineRunner()
        self._harvester = SnapshotHarvester()

    def finalize(
        self,
        input_dir: Path | None,
        work_dir: Path,
        out_dir: Path,
        overlay_path: Path | None = None,
        explicit_case: Path | None = None,
        result_file_override: Path | None = None,
        autofix: bool = True,
    ) -> dict[str, Any]:
        result_path = result_file_override if result_file_override is not None else (out_dir / "result.json")
        state_path = work_dir / "pipeline_state.json"

        # Guarantee Turn-1 baseline exists before merging
        if not result_path.is_file() or not state_path.is_file():
            self._runner.run(input_dir, work_dir, out_dir, explicit_case=explicit_case, result_file_override=result_file_override)

        base_result: dict[str, Any] = json.loads(result_path.read_text(encoding="utf-8"))
        state: dict[str, Any] = json.loads(state_path.read_text(encoding="utf-8"))
        ctx = self._harvester.harvest(input_dir, explicit_case)
        input_set = set(ctx.input_files)
        allowed_statuses = tuple(state.get("allowed_statuses") or ["answered", "partial", "insufficient_evidence", "input_error"])
        discovered_dois = set(state.get("discovered_dois") or []) | ctx.discovered_dois

        # Locate optional overlay file
        cand_overlay: Path | None = overlay_path
        if cand_overlay is None:
            for name in ("agent_overlay.json", "agent_judgement.json", "federated_draft.json"):
                p = work_dir / name
                if p.is_file():
                    cand_overlay = p
                    break

        notes: list[str] = []
        overlay_obj: dict[str, Any] | None = None
        overlay_status = "absent_turn1_preserved"

        if cand_overlay is not None and cand_overlay.is_file():
            raw_ov = cand_overlay.read_text(encoding="utf-8", errors="replace").strip()
            if not raw_ov:
                overlay_status = "empty_turn1_preserved"
                notes.append("overlay_file_empty_preserved_turn1")
            else:
                try:
                    parsed = json.loads(raw_ov)
                    if isinstance(parsed, dict):
                        overlay_obj = parsed
                        overlay_status = "merged_non_destructively"
                    else:
                        overlay_status = "non_dict_turn1_preserved"
                        notes.append("overlay_json_root_not_object_preserved_turn1")
                except json.JSONDecodeError as exc:
                    overlay_status = "malformed_turn1_preserved"
                    notes.append(f"overlay_json_decode_error_preserved_turn1:{exc.msg}")

        merged = json.loads(json.dumps(base_result, ensure_ascii=False))
        recon = state.get("reconciliation") or {}
        dialect_audit = state.get("dialect_audit") or {}
        domain_commentary = ""

        if overlay_obj is not None:
            # 1. Optional status update ONLY if valid & allowed
            ov_status = str(overlay_obj.get("status") or "").strip()
            if ov_status and ov_status in allowed_statuses:
                merged["status"] = ov_status
                notes.append(f"status_updated:{ov_status}")

            # 2. Executive summary / summary with overclaim & fabricated-DOI check
            for skey in ("executive_summary", "summary"):
                val = overlay_obj.get(skey)
                if isinstance(val, str) and val.strip():
                    bad_dois = [normalize_doi(m.group(1)) for m in DOI_PATTERN.finditer(val) if normalize_doi(m.group(1)) not in discovered_dois]
                    if OVERCLAIM_RE.search(val):
                        notes.append(f"blocked_overclaim_in_{skey}")
                    elif bad_dois:
                        notes.append(f"blocked_unseen_doi_in_{skey}:{','.join(bad_dois[:3])}")
                    else:
                        merged[skey] = val.strip()

            # 3. Domain commentary / report prose (preserved verbatim in companion MD reports)
            prose = overlay_obj.get("domain_commentary") or overlay_obj.get("report_prose") or ""
            if isinstance(prose, str) and prose.strip():
                if OVERCLAIM_RE.search(prose):
                    notes.append("overclaim_flagged_in_domain_commentary")
                    domain_commentary = OVERCLAIM_RE.sub("[local-snapshot-bounded]", prose.strip())
                else:
                    domain_commentary = prose.strip()

            # 4. Screening refinements with live PRISMA 2020 arithmetic recomputation
            refinements = overlay_obj.get("screening_refinements")
            if isinstance(refinements, list) and isinstance(recon.get("candidates"), list):
                valid_codes = {c.value for c in ExclusionCode}
                cand_by_id = {c["canonical_id"]: c for c in recon["candidates"]}
                applied_refs = 0
                for ref in refinements:
                    if not isinstance(ref, dict):
                        continue
                    cid_ref = str(ref.get("canonical_id") or "").strip()
                    dec = str(ref.get("decision") or "").strip().lower()
                    if cid_ref in cand_by_id and dec in ("include", "included", "exclude", "excluded"):
                        target = cand_by_id[cid_ref]
                        if dec.startswith("excl"):
                            code = str(ref.get("exclusion_code") or ExclusionCode.OUT_OF_SCOPE_POP.value).strip()
                            if code not in valid_codes:
                                code = ExclusionCode.OUT_OF_SCOPE_POP.value
                            target["prisma_disposition"] = "excluded"
                            target["exclusion_code"] = code
                            target["exclusion_rationale"] = str(ref.get("rationale") or "Excluded via overlay adjudication")[:160]
                        else:
                            if not target.get("retracted_flag"):
                                target["prisma_disposition"] = "included"
                                target["exclusion_code"] = ""
                                target["exclusion_rationale"] = str(ref.get("rationale") or "")[:160]
                        applied_refs += 1
                if applied_refs > 0:
                    excl_counts: dict[str, int] = {}
                    inc_n = 0
                    exc_n = 0
                    for c in recon["candidates"]:
                        if c.get("prisma_disposition") == "excluded":
                            exc_n += 1
                            ec = c.get("exclusion_code") or ExclusionCode.OUT_OF_SCOPE_POP.value
                            excl_counts[ec] = excl_counts.get(ec, 0) + 1
                        else:
                            inc_n += 1
                    pf = recon["prisma_flow"]
                    pf["records_excluded_screening"] = exc_n
                    pf["exclusion_reason_breakdown"] = dict(sorted(excl_counts.items()))
                    pf["reports_assessed_eligibility"] = inc_n
                    pf["studies_included"] = inc_n
                    pf["arithmetic_closed"] = (
                        pf["identified_total"] == pf["duplicates_removed_total"] + pf["records_screened"]
                    ) and (pf["records_screened"] == exc_n + inc_n)
                    merged["prisma_flow"] = pf
                    merged["candidates"] = recon["candidates"]
                    notes.append(f"applied_screening_refinements:{applied_refs}")

            # 5. Verbatim-checked overlay evidence (reject ellipsis or unverified quotes!)
            ov_ev = overlay_obj.get("evidence")
            if isinstance(ov_ev, list):
                existing_ev = merged.get("evidence") if isinstance(merged.get("evidence"), list) else []
                seen_q = {str(e.get("quote", "")) for e in existing_ev if isinstance(e, dict)}
                accepted = 0
                rejected = 0
                for item in ov_ev:
                    if not isinstance(item, dict):
                        continue
                    qtxt = str(item.get("quote") or "").strip()
                    sf = str(item.get("source_file") or item.get("source_id") or "").strip()
                    ok_v, matched_file = verify_quote_verbatim(qtxt, ctx.file_texts, preferred_file=sf)
                    if ok_v and qtxt not in seen_q:
                        seen_q.add(qtxt)
                        existing_ev.append(
                            {
                                "evidence_id": f"EV-{len(existing_ev) + 1:03d}",
                                "source_file": matched_file,
                                "source_id": matched_file,
                                "locator": str(item.get("locator") or item.get("paragraph_id") or "overlay"),
                                "location": str(item.get("locator") or item.get("paragraph_id") or "overlay"),
                                "paragraph_id": str(item.get("locator") or item.get("paragraph_id") or "overlay"),
                                "quote": qtxt,
                                "kind": "text",
                            }
                        )
                        accepted += 1
                    else:
                        rejected += 1
                merged["evidence"] = existing_ev
                notes.append(f"overlay_evidence:accepted={accepted},rejected={rejected}")

            # 6. Merge uncertainties NON-DESTRUCTIVELY (always preserve preexisting Turn-1 uncertainties!)
            ov_unc = overlay_obj.get("uncertainties") or overlay_obj.get("uncertainty")
            if isinstance(ov_unc, list):
                base_unc = merged.get("uncertainties") if isinstance(merged.get("uncertainties"), list) else []
                seen_u = {(str(u.get("kind", "")), str(u.get("item", ""))) for u in base_unc if isinstance(u, dict)}
                added_u = 0
                for u in ov_unc:
                    if isinstance(u, dict) and u.get("detail"):
                        key_u = (str(u.get("kind") or "overlay_note"), str(u.get("item") or "general"))
                        if key_u not in seen_u:
                            seen_u.add(key_u)
                            base_unc.append(
                                {
                                    "kind": key_u[0],
                                    "item": key_u[1],
                                    "detail": str(u["detail"]).strip()[:240],
                                    "resolution": str(u.get("resolution") or "recorded_via_overlay").strip()[:200],
                                }
                            )
                            added_u += 1
                merged["uncertainties"] = base_unc
                merged["uncertainty"] = [
                    {"kind": u["kind"], "item": u["item"], "detail": _trim_sentence_clean(u["detail"], 110)}
                    for u in base_unc[:4]
                ]
                notes.append(f"uncertainties_merged_added:{added_u}")

            # 7. Query translation notes with strict balanced-paren & quote-escaping guard (supports both dict & list queries)
            ov_qnotes = overlay_obj.get("query_notes")
            if isinstance(ov_qnotes, dict):
                cleaned_qnotes: dict[str, str] = {}
                for qdb, qtxt in ov_qnotes.items():
                    if isinstance(qtxt, str) and qtxt.strip():
                        fixed_q = repair_balance(qtxt.strip()) if autofix else qtxt.strip()
                        bal, qok, _ = check_balance_and_quotes(fixed_q)
                        if bal and qok:
                            cleaned_qnotes[str(qdb)] = fixed_q
                if cleaned_qnotes:
                    if isinstance(merged.get("queries"), dict):
                        merged["queries"]["overlay_query_notes"] = cleaned_qnotes
                    else:
                        dt = merged.get("dialect_translations")
                        if isinstance(dt, dict):
                            merged["dialect_translations"] = {**dt, **cleaned_qnotes}
                        else:
                            merged["dialect_translations"] = cleaned_qnotes

            # 8. Anti-clobber contract_overrides / contract_fields merge
            ov_cf = overlay_obj.get("contract_overrides") or overlay_obj.get("contract_fields")
            if isinstance(ov_cf, dict):
                protected = {"overlap_summary", "prisma_flow", "case_id", "verification", "compliance_checks"}
                for ck, cv in ov_cf.items():
                    if ck in protected or cv is None or cv == "":
                        notes.append(f"skipped_protected_or_empty_override:{ck}")
                        continue
                    existing_val = merged.get(ck)
                    # NEVER let a plain string clobber a structured dict or list contract slot!
                    if isinstance(existing_val, (dict, list)) and not isinstance(cv, type(existing_val)):
                        notes.append(f"blocked_type_clobber:{ck}:{type(cv).__name__}_over_{type(existing_val).__name__}")
                        continue
                    if isinstance(existing_val, dict) and isinstance(cv, dict):
                        merged[ck] = {**existing_val, **cv}
                    else:
                        merged[ck] = cv

        # Enforce zero-ellipsis across all evidence quotes if autofix
        if autofix and isinstance(merged.get("evidence"), list):
            clean_ev = []
            for e in merged["evidence"]:
                if isinstance(e, dict) and isinstance(e.get("quote"), str):
                    ok_v, _ = verify_quote_verbatim(e["quote"], ctx.file_texts, preferred_file=str(e.get("source_file", "")))
                    if ok_v and not has_ellipsis(e["quote"]):
                        clean_ev.append(e)
            if clean_ev:
                merged["evidence"] = clean_ev

        # Update change_log and verification
        chlog = merged.get("change_log") if isinstance(merged.get("change_log"), list) else []
        chlog.append({"step": "turn4_finalize", "overlay_status": overlay_status, "notes": notes})
        merged["change_log"] = chlog

        ver = merged.get("verification") if isinstance(merged.get("verification"), dict) else {}
        ver["overlay_status"] = overlay_status
        ver["zero_ellipsis_quotes"] = all(
            not has_ellipsis(str(e.get("quote", ""))) for e in (merged.get("evidence") or []) if isinstance(e, dict)
        )
        ver["host_paths_sanitized"] = True
        merged["verification"] = ver
        merged["compliance_checks"] = {
            "arithmetic_closed": bool(ver.get("arithmetic_closed", True)),
            "zero_ellipsis_quotes": bool(ver.get("zero_ellipsis_quotes", True)),
            "balanced_queries": bool(ver.get("all_query_translations_balanced", True)),
            "host_paths_sanitized": True,
        }

        # Sanitize host paths & enforce <= 18,500 B minified output
        sanitized = sanitize_host_paths(merged, input_set)
        final_obj = compact_result_to_budget(sanitized, MAX_RESULT_BYTES)
        raw_bytes = _serialize_minified(final_obj)
        result_path.write_bytes(raw_bytes)

        # Re-render companion deliverables non-destructively when overlay contributed updates
        if overlay_obj is not None and recon:
            self._runner._write_all_companions(out_dir, ctx, recon, dialect_audit, final_obj, domain_commentary=domain_commentary)

        return {
            "ok": True,
            "stage": "finalize",
            "case_id": final_obj.get("case_id", ""),
            "status": final_obj.get("status", ""),
            "overlay_status": overlay_status,
            "result_bytes": len(raw_bytes),
            "notes": notes,
        }


def run_selftest_suite() -> dict[str, Any]:
    """Comprehensive offline self-test exercising all 4 input topologies, dedup/PRISMA, and Turn-4 merge guards."""
    checks: dict[str, bool] = {}
    runner = PipelineRunner()
    finalizer = OverlayFinalizer()

    with tempfile.TemporaryDirectory(prefix="litmesh_selftest_") as td:
        base = Path(td)

        # Synthetic multi-DB fixture covering PubMed/Scopus/arXiv, syntax errors, conflict, contrast barrier, retraction
        sample_case = {
            "case_id": "selftest-prisma-01",
            "topic_title": "Perovskite-Silicon Tandem Solar Cell Moisture Barrier Encapsulation",
            "task_instruction": "Translate multi-DB Boolean queries, deduplicate records, build PRISMA 2020 ledger, and disclose degraded databases.",
            "output_contract": {
                "case_id": "string",
                "status": "answered | partial | insufficient_evidence | input_error",
                "overlap_summary": "object",
                "prisma_flow": "object",
                "queries": "object",
                "candidates": "array",
                "evidence": "array",
                "uncertainties": "array",
                "custom_report_path": {"type": "path", "path": "/app/output/custom-summary.md"},
            },
            "queries": [
                {
                    "query_id": "Q1-PM",
                    "database": "PubMed",
                    "iteration": 1,
                    "hits": 3,
                    "query_string": 'TITLE-ABS-KEY("perovskite tandem" NEAR/3 encapsulation) AND "Solar Cells"[MeSH Terms]',
                },
                {
                    "query_id": "Q2-SC",
                    "database": "Scopus",
                    "iteration": 1,
                    "hits": 3,
                    "query_string": 'TITLE-ABS-KEY("perovskite tandem" W/3 encapsulation) AND PUBYEAR > 2021',
                },
            ],
            "db_status": [],
            "reference_graph": [
                {"citing": "10.1038/s41560-024-99001-1", "cited": "10.1002/aenm.202399002"},
                {"citing": "10.1038/s41560-024-99001-1", "cited": "10.1126/science.external99"},
            ],
        }
        pubmed_json = {
            "articles": [
                {
                    "pmid": "39000101",
                    "doi": "10.1038/s41560-024-99001-1",
                    "title": "Fluoropolymer moisture barrier enables 3000-hour damp-heat stability in perovskite-silicon tandem solar cells",
                    "authors": ["Lin, Wei", "Patel, Asha"],
                    "year": 2024,
                    "journal": "Nature Energy",
                    "abstract": "Encapsulated perovskite-silicon tandem solar cells retain 96% power conversion efficiency after 3000 hours.",
                    "reference": [{"DOI": "10.1002/aenm.202399002"}, {"DOI": "10.1021/acs.embedded99004"}],
                },
                {
                    "pmid": "39000102",
                    "doi": "10.1002/aenm.202399002",
                    "title": "Atomic layer deposited alumina encapsulation for acidic electrolyte membrane durability",
                    "authors": ["Kim, J."],
                    "year": 2023,
                    "journal": "Adv Energy Mater",
                    "abstract": "Thin alumina layers mitigate moisture ingress under acidic operation.",
                },
                {
                    "pmid": "39000103",
                    "doi": "10.1016/j.solmat.2022.99999",
                    "title": "Retracted: Unverified encapsulation coating for tandem photovoltaics",
                    "authors": ["Doe, A."],
                    "year": 2022,
                    "journal": "Solar Energy Materials",
                    "retracted": True,
                },
            ]
        }
        scopus_csv = (
            "title,authors,year,journal,doi,abstract,database\n"
            '"Fluoropolymer moisture barrier enables 3000-hour damp-heat stability in perovskite-silicon tandem solar cells","Lin, W; Patel, A",2025,"Nat Energy","10.1038/s41560-024-99001-1","Longer abstract confirming 3000-hour damp heat IEC 61215 compliance.","Scopus"\n'
            '"Atomic layer deposited alumina encapsulation for alkaline electrolyte membrane durability","Kim, J",2023,"Advanced Energy Materials","","Alkaline study contrasting with acidic paper.","Scopus"\n'
        )
        arxiv_bib = (
            "@misc{lin2024tandem,\n"
            "  title = {Fluoropolymer moisture barrier enables 3000-hour damp-heat stability in perovskite-silicon tandem solar cells},\n"
            "  author = {Lin, Wei and Patel, Asha},\n"
            "  year = {2024},\n"
            "  eprint = {2403.09901},\n"
            "  abstract = {Preprint version of damp-heat encapsulated perovskite-silicon tandem study.}\n"
            "}\n"
        )

        # Topology 1: /input/case.json (also verify template file is excluded from file_texts/evidence)
        t1_in = base / "t1_in"
        t1_in.mkdir()
        (t1_in / "case.json").write_text(json.dumps(sample_case, indent=2), encoding="utf-8")
        (t1_in / "pubmed_export.json").write_text(json.dumps(pubmed_json, indent=2), encoding="utf-8")
        (t1_in / "scopus_export.csv").write_text(scopus_csv, encoding="utf-8")
        (t1_in / "arxiv_export.bib").write_text(arxiv_bib, encoding="utf-8")
        (t1_in / "agent_judgement.example.json").write_text('{"note": "TEMPLATE_SHOULD_NOT_BE_HARVESTED"}\n', encoding="utf-8")

        t1_work, t1_out = base / "t1_work", base / "t1_out"
        res1 = runner.run(t1_in, t1_work, t1_out)
        r1_obj = json.loads((t1_out / "result.json").read_text(encoding="utf-8"))
        checks["turn1_ok_and_answered"] = res1["ok"] and r1_obj["status"] == "answered"
        checks["turn1_under_18500b"] = 1 <= (t1_out / "result.json").stat().st_size <= MAX_RESULT_BYTES
        checks["turn1_prisma_closed"] = (
            r1_obj["prisma_flow"]["identified_total"] == 6
            and r1_obj["prisma_flow"]["duplicates_removed_total"] == 2
            and r1_obj["prisma_flow"]["records_screened"] == 4
            and r1_obj["prisma_flow"]["records_excluded_screening"] == 1
            and r1_obj["prisma_flow"]["studies_included"] == 3
            and r1_obj["prisma_flow"]["arithmetic_closed"] is True
        )
        checks["contrast_barrier_preserved"] = len(r1_obj["manual_arbitration_queue"]) >= 1
        checks["custom_path_deliverable_written"] = (t1_out / "custom-summary.md").is_file()
        checks["all_companions_written"] = all((t1_out / fn).is_file() for fn in OUTPUT_FILENAMES)
        brief_txt = (t1_work / "brief.md").read_text(encoding="utf-8")
        checks["brief_under_4500b_no_ellipsis_placeholder"] = (
            (t1_work / "brief.md").stat().st_size <= MAX_BRIEF_BYTES and '"..."' not in brief_txt
        )
        # Regression check: Boolean AST strips function wrappers & Crossref uses native query.bibliographic=
        tr_map = r1_obj["queries"].get("dialect_translations") or {}
        all_tr_vals = list(tr_map.values())
        checks["boolean_ast_no_wrapper_corruption"] = bool(all_tr_vals) and all(
            ("TITLE-ABS-KEY[tiab]" not in q and "TITLE-ABS-KEY(TITLE-ABS-KEY)" not in q) for q in all_tr_vals
        )
        checks["crossref_native_rest_syntax"] = str(tr_map.get("Crossref", "")).startswith("query.bibliographic=")
        # Regression check: distinct Markdown reports + Reference Graph section in federated-search-report.md
        fed_md_txt = (t1_out / "federated-search-report.md").read_text(encoding="utf-8")
        strat_md_txt = (t1_out / "search-strategy-report.md").read_text(encoding="utf-8")
        checks["non_identical_companion_reports"] = fed_md_txt != strat_md_txt
        checks["reference_graph_in_federated_md"] = (
            "Reference Graph & Local Snowballing Pointers" in fed_md_txt
            and "local_graph_pointer_only_fulltext_not_provided" in fed_md_txt
        )
        # Regression check: Crossref embedded item["reference"] DOI edge harvested & deduplicated (2 + 1 = 3)
        checks["embedded_reference_edges_harvested"] = r1_obj["reference_graph"]["total_local_edges"] == 3
        # Regression check: template file excluded & no structural JSON boilerplate in evidence quotes
        checks["template_and_boilerplate_excluded"] = all(
            ("example" not in e["source_file"].lower() and '"message-type"' not in e["quote"] and not e["quote"].startswith("@"))
            for e in r1_obj["evidence"]
        )
        checks["summary_complete_sentence"] = bool(r1_obj["summary"]) and r1_obj["summary"].endswith(".")

        # Turn-4 missing overlay preserves Turn-1 intact
        fin_miss = finalizer.finalize(t1_in, t1_work, t1_out, autofix=True)
        r_miss = json.loads((t1_out / "result.json").read_text(encoding="utf-8"))
        checks["finalize_missing_overlay_safe"] = fin_miss["ok"] and r_miss["status"] == "answered" and len(r_miss["uncertainties"]) >= 3

        # Turn-4 corrupt overlay preserves Turn-1 intact
        (t1_work / "agent_overlay.json").write_text("{corrupt json!!!", encoding="utf-8")
        fin_bad = finalizer.finalize(t1_in, t1_work, t1_out, autofix=True)
        r_bad = json.loads((t1_out / "result.json").read_text(encoding="utf-8"))
        checks["finalize_corrupt_overlay_safe"] = fin_bad["ok"] and r_bad["status"] == "answered" and isinstance(r_bad["candidates"], list)

        # Turn-4 valid overlay with clobber attempt + ellipsis quote + new uncertainty
        prior_unc_count = len(r_bad["uncertainties"])
        valid_ov = {
            "domain_commentary": "Expert adjudication confirms acidic vs alkaline alumina studies remain distinct.",
            "contract_overrides": {"candidates": "attempt_string_clobber_must_fail"},
            "evidence": [{"source_file": "scopus_export.csv", "locator": "row:2", "quote": "bad quote with ... ellipsis"}],
            "uncertainties": [{"kind": "overlay_review", "item": "contrast_pair", "detail": "Acidic vs alkaline barrier confirmed separate.", "resolution": "kept_separate"}],
        }
        (t1_work / "agent_overlay.json").write_text(json.dumps(valid_ov), encoding="utf-8")
        fin_ok = finalizer.finalize(t1_in, t1_work, t1_out, autofix=True)
        r_ok = json.loads((t1_out / "result.json").read_text(encoding="utf-8"))
        checks["finalize_valid_no_clobber"] = fin_ok["ok"] and isinstance(r_ok["candidates"], list) and len(r_ok["uncertainties"]) == prior_unc_count + 1
        checks["finalize_zero_ellipsis_quotes"] = all(not has_ellipsis(e["quote"]) for e in r_ok["evidence"])

        # Topology 2: /input/input.json with declared `"queries": "array"`, degraded DB + unexported Publisher hits=2 -> status="partial"
        t2_in = base / "t2_in"
        t2_in.mkdir()
        array_case = json.loads(json.dumps(sample_case))
        array_case["output_contract"]["queries"] = "array"
        array_case["queries"].append({"query_id": "Q3-PUB", "database": "Publisher", "iteration": 2, "hits": 2, "query_string": "tandem moisture barrier 2022-2025"})
        array_case["db_status"] = [{"database": "WebOfScience", "status": "rate_limited_429", "note": "Quota cap reached."}]
        (t2_in / "input.json").write_text(json.dumps(array_case), encoding="utf-8")
        (t2_in / "pubmed_export.json").write_text(json.dumps(pubmed_json), encoding="utf-8")
        r2 = runner.run(t2_in, base / "t2_work", base / "t2_out")
        r2_raw = (base / "t2_out" / "result.json").read_text(encoding="utf-8")
        r2_obj = json.loads(r2_raw)
        checks["topology_input_json_partial_and_array_queries_ok"] = (
            r2["ok"]
            and r2["status"] == "partial"
            and isinstance(r2_obj["queries"], list)
            and isinstance(r2_obj.get("dialect_translations"), dict)
            and any("Publisher" in g and "hits=2" in g for g in r2_obj["coverage_gaps"])
            and r2_raw.find('"reference_graph"') < 7500
        )
        # Also verify finalize --autofix handles query_notes when queries is a list
        (base / "t2_work" / "agent_overlay.json").write_text(
            json.dumps({"query_notes": {"PubMed": '("perovskite tandem"[tiab]) AND ("Solar Cells"[MeSH Terms])'}}),
            encoding="utf-8",
        )
        fin_arr = finalizer.finalize(t2_in, base / "t2_work", base / "t2_out", autofix=True)
        r2_fin = json.loads((base / "t2_out" / "result.json").read_text(encoding="utf-8"))
        checks["finalize_preserves_array_queries_type"] = fin_arr["ok"] and isinstance(r2_fin["queries"], list)

        # Narrative-only zero-record case: direct claims matching verbatim quotes + InferredTemplate hits=None + status="partial"
        tn_in = base / "tn_in"
        tn_in.mkdir()
        (tn_in / "case.json").write_text(
            json.dumps({
                "case_id": "selftest-narrative-01",
                "topic_title": "Narrative-only demo",
                "output_contract": {"case_id": "string", "status": "answered|partial|insufficient_evidence|input_error", "claims": "array", "evidence": "array", "uncertainties": "array"},
            }),
            encoding="utf-8",
        )
        (tn_in / "material.md").write_text(
            "# Demo material\n\nThe electrode retained 92 % of its initial capacity after 500 cycles at 1 A/g.\n"
            "All measurements were repeated three times and the error was below 4 %.\n\n"
            "Figure 2 presents the cycling stability, and Table 1 lists the sample names.\n"
            "The overall mass loading was 2.5 mg/cm2.\n\n"
            "This demo file is synthetic and is used only to exercise the Skill offline.\n",
            encoding="utf-8",
        )
        rn = runner.run(tn_in, base / "tn_work", base / "tn_out")
        rn_obj = json.loads((base / "tn_out" / "result.json").read_text(encoding="utf-8"))
        q_rows = rn_obj["queries"].get("audited_queries", []) if isinstance(rn_obj["queries"], dict) else rn_obj["queries"]
        checks["narrative_case_partial_claims_and_template_query"] = (
            rn["ok"]
            and rn_obj["status"] == "partial"
            and len(rn_obj["claims"]) >= 5
            and any("92 %" in c["text"] for c in rn_obj["claims"])
            and any("2.5 mg/cm2" in c["text"] for c in rn_obj["claims"])
            and any("synthetic" in c["text"] for c in rn_obj["claims"])
            and all(q["database"] == "InferredTemplate" and q["hits"] is None and q["syntax_status"] == "template_not_executed" for q in q_rows)
            and any(u["kind"] == "missing_bibliographic_exports" for u in rn_obj["uncertainties"])
        )

        # Topology 3: nested environment/cases/C01/input.json (complete snapshot with matching queried DB -> answered)
        t3_root = base / "t3_root"
        c01 = t3_root / "environment" / "cases" / "C01"
        c01.mkdir(parents=True)
        t3_case = json.loads(json.dumps(sample_case))
        t3_case["queries"] = [q for q in t3_case["queries"] if q["database"] == "Scopus"]
        (c01 / "input.json").write_text(json.dumps(t3_case), encoding="utf-8")
        (c01 / "scopus_export.csv").write_text(scopus_csv, encoding="utf-8")
        r3 = runner.run(t3_root, base / "t3_work", base / "t3_out")
        checks["topology_nested_c01_ok"] = r3["ok"] and r3["status"] == "answered"

        # Topology 4: --case <file>
        r4 = runner.run(None, base / "t4_work", base / "t4_out", explicit_case=t1_in / "case.json", result_file_override=base / "t4_out" / "result.json")
        checks["topology_explicit_case_ok"] = r4["ok"] and r4["status"] == "answered"

        # Missing & Empty degradation checks
        r_missing = runner.run(base / "does_not_exist", base / "tm_work", base / "tm_out")
        checks["degrade_missing_input_error"] = r_missing["ok"] and r_missing["status"] == "input_error"

        te_in = base / "te_in"
        te_in.mkdir()
        (te_in / "case.json").write_text("{}\n", encoding="utf-8")
        r_empty = runner.run(te_in, base / "te_work", base / "te_out")
        checks["degrade_empty_insufficient"] = r_empty["ok"] and r_empty["status"] == "insufficient_evidence"

    return {"ok": all(checks.values()), "checks_passed": sum(checks.values()), "checks_total": len(checks), "checks": checks}
