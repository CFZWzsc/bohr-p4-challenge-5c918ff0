"""Wave-4.5 Turn-1-Complete chunker and high-density manifest builder (<= 6,000 B chunk, <= 4,200 B manifest)."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Any

from .lm4_dialects import canonical_db_name
from .lm4_types import CaseContext

MAX_CHUNK_BYTES = 5800
MAX_MANIFEST_BYTES = 4150


def _split_oversized_text(header: str, body: str, limit_bytes: int) -> list[str]:
    """Split a single long block cleanly on newline or space boundaries without exceeding limit_bytes."""
    parts: list[str] = []
    prefix_bytes = len((header + "\n").encode("utf-8"))
    budget = max(512, limit_bytes - prefix_bytes - 48)
    lines = body.splitlines()
    buf_lines: list[str] = []
    buf_sz = 0
    part_no = 1

    def _flush() -> None:
        nonlocal buf_lines, buf_sz, part_no
        if not buf_lines:
            return
        tag = header if part_no == 1 else f"{header} (cont. {part_no})"
        parts.append(f"{tag}\n" + "\n".join(buf_lines))
        buf_lines = []
        buf_sz = 0
        part_no += 1

    for ln in lines:
        ln_bytes = len((ln + "\n").encode("utf-8"))
        if ln_bytes > budget:
            _flush()
            words = ln.split(" ")
            cur_w: list[str] = []
            cur_sz = 0
            for w in words:
                wb = len((w + " ").encode("utf-8"))
                if cur_w and cur_sz + wb > budget:
                    buf_lines.append(" ".join(cur_w))
                    _flush()
                    cur_w = [w]
                    cur_sz = wb
                else:
                    cur_w.append(w)
                    cur_sz += wb
            if cur_w:
                buf_lines.append(" ".join(cur_w))
                buf_sz = len((" ".join(cur_w) + "\n").encode("utf-8"))
            continue
        if buf_lines and buf_sz + ln_bytes > budget:
            _flush()
        buf_lines.append(ln)
        buf_sz += ln_bytes
    _flush()
    return parts


class ChunkPacker:
    """Packs 100% of extracted bibliographic, query, conflict, graph, and narrative data into <= 6 KB chunks."""

    def build_chunks_and_manifest(
        self,
        work_dir: Path,
        ctx: CaseContext,
        recon: dict[str, Any],
        dialect_audit: dict[str, Any],
        evidence_list: list[dict[str, str]],
        unexported_queried_dbs: list[tuple[str, str, int]],
        uncertainties: list[dict[str, str]] | None = None,
    ) -> dict[str, Any]:
        work_dir.mkdir(parents=True, exist_ok=True)
        for stale in work_dir.glob("lm4_chunk_*.md"):
            try:
                stale.unlink()
            except OSError:
                pass

        sections: list[tuple[str, str]] = []
        sections.extend(self._query_sections(ctx, dialect_audit))
        sections.extend(self._coverage_sections(ctx, recon, unexported_queried_dbs))
        sections.extend(self._candidate_sections(recon))
        sections.extend(self._arbitration_graph_evidence_sections(recon, evidence_list))
        sections.extend(self._narrative_sections(ctx))

        packed_chunks: list[tuple[list[str], str]] = []
        cur_labels: list[str] = []
        cur_blocks: list[str] = []
        cur_bytes = 0

        def _commit_chunk() -> None:
            nonlocal cur_labels, cur_blocks, cur_bytes
            if not cur_blocks:
                return
            packed_chunks.append((list(cur_labels), "\n\n".join(cur_blocks).strip() + "\n"))
            cur_labels = []
            cur_blocks = []
            cur_bytes = 0

        for label, block in sections:
            blk_text = block.strip()
            if not blk_text:
                continue
            blk_bytes = len(blk_text.encode("utf-8"))
            if blk_bytes > MAX_CHUNK_BYTES - 120:
                _commit_chunk()
                for sub_blk in _split_oversized_text(f"### {label}", blk_text, MAX_CHUNK_BYTES - 120):
                    packed_chunks.append(([label], sub_blk.strip() + "\n"))
                continue
            if cur_blocks and (cur_bytes + blk_bytes + 8 > MAX_CHUNK_BYTES - 100):
                _commit_chunk()
            cur_labels.append(label)
            cur_blocks.append(blk_text)
            cur_bytes += blk_bytes + 2

        _commit_chunk()
        if not packed_chunks:
            packed_chunks.append((["Empty Corpus"], "# Corpus Chunk 01\n\nNo structured records or narrative paragraphs found under `/input`.\n"))

        chunk_meta: list[dict[str, Any]] = []
        total_chunks = len(packed_chunks)
        for idx, (labels, body) in enumerate(packed_chunks, start=1):
            fname = f"lm4_chunk_{idx:02d}.md"
            hdr = f"# LitMesh Corpus Chunk {idx:02d}/{total_chunks:02d} ({ctx.case_id or 'local-case'})\n\n"
            content = hdr + body
            raw_b = content.encode("utf-8")
            if len(raw_b) > 6000:
                content = raw_b[:5960].decode("utf-8", errors="ignore").rstrip() + "\n"
            fpath = work_dir / fname
            fpath.write_text(content, encoding="utf-8")
            uniq_labels = list(dict.fromkeys(labels))
            chunk_meta.append(
                {
                    "path": f"/app/work/{fname}",
                    "filename": fname,
                    "bytes": fpath.stat().st_size,
                    "topics": uniq_labels[:6],
                }
            )

        manifest_path = work_dir / "lm4_manifest.md"
        manifest_bytes = self._write_manifest(
            manifest_path, ctx, recon, dialect_audit, chunk_meta, unexported_queried_dbs, evidence_list, uncertainties or []
        )
        return {
            "manifest_path": "/app/work/lm4_manifest.md",
            "manifest_bytes": manifest_bytes,
            "chunks": chunk_meta,
            "chunk_paths": [c["path"] for c in chunk_meta],
        }

    def _query_sections(self, ctx: CaseContext, dialect_audit: dict[str, Any]) -> list[tuple[str, str]]:
        parsed_by_db = Counter(r.database for r in ctx.raw_records)
        lines = ["## Section A: Recorded Queries & Syntax Audit"]
        for row in dialect_audit.get("audited_queries", []):
            db = row["database"]
            parsed_n = parsed_by_db.get(canonical_db_name(db), 0) if db != "InferredTemplate" else 0
            incompat = ", ".join(row["incompatibilities"]) if row["incompatibilities"] else "none"
            lines.append(
                f"- `{row['query_id']}` | DB=`{db}` | iter={row['iteration']} | reported_hits=`{row['hits']}` | "
                f"parsed_local=`{parsed_n}` | status=`{row['syntax_status']}` | issues=`{incompat}`\n"
                f"  - Original: `{row['original_query']}`\n"
                f"  - Remediated: `{row['remediated_query']}` (balanced={row['remediated_balanced']})"
            )
        lines.append("\n### Balanced 8-Dialect Translations")
        for db_nm, info in dialect_audit.get("dialect_translations", {}).items():
            lines.append(
                f"- **{db_nm}**: `{info['query']}` (balanced={info['parentheses_balanced'] and info['quotes_valid']}, "
                f"vocab={info.get('controlled_vocab') or 'free-text'}, prox={info.get('proximity_operator') or 'AND'})"
            )
        return [("Queries & Dialect Audit", "\n".join(lines))]

    def _coverage_sections(
        self,
        ctx: CaseContext,
        recon: dict[str, Any],
        unexported_queried_dbs: list[tuple[str, str, int]],
    ) -> list[tuple[str, str]]:
        pf = recon["prisma_flow"]
        ov = recon["overlap_summary"]
        lines = [
            "## Section B: PRISMA 2020 Flow, Database Coverage & Degradation Log",
            f"- PRISMA: identified={pf['identified_total']} ({json.dumps(pf['identified_by_database'], ensure_ascii=False)}) -> "
            f"duplicates={pf['duplicates_removed_total']} (intra={pf['intra_db_duplicates']}, cross={pf['cross_db_duplicates']}) -> "
            f"screened={pf['records_screened']} -> excluded={pf['records_excluded_screening']} "
            f"({json.dumps(pf['exclusion_reason_breakdown'], ensure_ascii=False)}) -> included={pf['studies_included']} "
            f"(arithmetic_closed={pf['arithmetic_closed']})",
            f"- Active DBs: {', '.join(ov['active_databases']) or 'none'}",
            f"- Excluded from Overlap Denominator: {', '.join(ov['excluded_from_overlap_denominator']) or 'none'}",
        ]
        for db, st in sorted(ov.get("per_database", {}).items()):
            lines.append(
                f"- DB `{db}`: raw={st['raw_records']}, canonical={st['canonical_records']}, unique_only={st['unique_only_records']}, "
                f"local_recall_share={st['local_recall_share']:.2%}, missing_doi={st['missing_doi_count']}/{st['raw_records']} "
                f"({st['missing_doi_rate']:.1%}), missing_abs={st['missing_abstract_count']}/{st['raw_records']} ({st['missing_abstract_rate']:.1%})"
            )
        for pw in ov.get("pairwise_overlap", []):
            lines.append(
                f"- Overlap `{pw['db_a']} x {pw['db_b']}`: shared={pw['shared_records']}, union={pw['union_records']}, "
                f"Jaccard={pw['jaccard_index']:.4f}, Szymkiewicz-Simpson={pw['overlap_coefficient']:.4f}, "
                f"local_Chapman={pw['conditional_local_chapman_est']}"
            )
        if ctx.db_events or unexported_queried_dbs:
            lines.append("### Degraded / Unexported Database Disclosures")
            for ev in ctx.db_events:
                lines.append(f"- `{ev.database}` [{ev.status}] (excluded_from_overlap={ev.excluded_from_overlap}): {ev.note}")
            for qdb, qid, qhits in unexported_queried_dbs:
                lines.append(f"- `{qdb}` ({qid}): reported hits={qhits}, parsed local export records=0")
        if ctx.encoding_notices or ctx.parse_warnings:
            lines.append("### Encoding & Parse Notices")
            for n in ctx.encoding_notices:
                lines.append(f"- Encoding `{n['source_file']}`: {n['detected_encoding']} ({n['detail']})")
            for w in ctx.parse_warnings:
                lines.append(f"- Warning `{w['source_file']}` [{w['kind']}]: {w['detail']}")
        return [("PRISMA, Overlap & Degradation", "\n".join(lines))]

    def _candidate_sections(self, recon: dict[str, Any]) -> list[tuple[str, str]]:
        cands = recon.get("candidates") or []
        if not cands:
            return [("Canonical Studies", "## Section C: Canonical Studies\n- Zero structured bibliographic records parsed from `/input`.")]
        out: list[tuple[str, str]] = []
        for c in cands:
            auth_str = "; ".join(c.get("authors") or []) or "not_reported"
            aliases = ", ".join(c.get("doi_aliases") or []) or "none"
            conf_str = json.dumps(c.get("field_conflicts") or [], ensure_ascii=False)
            prov_str = json.dumps(c.get("field_provenance") or {}, ensure_ascii=False)
            card = [
                f"### Study {c['canonical_id']} (Rank {c['rank']}, {c['prisma_disposition']}"
                + (f":{c['exclusion_code']}" if c.get("exclusion_code") else "")
                + f", retracted={c['retracted_flag']})",
                f"- **Title**: {c['title']}",
                f"- **Authors**: {auth_str} | **Year**: `{c['year']}` | **Journal**: {c['journal']} | **Type**: `{c['doc_type']}`",
                f"- **IDs**: DOI=`{c['doi']}` (aliases: `{aliases}`), PMID=`{c['pmid']}`, arXiv=`{c['arxiv_id']}`",
                f"- **Sources & Locators**: DBs={','.join(c['sources_found_in'])} | raw={','.join(c['raw_record_ids'])} | locs={'; '.join(c['source_locators'])}",
                f"- **Dedup & Ranking**: merge=`{c['merge_basis']}` (conf={c['merge_confidence']}), local_in_deg={c['local_citation_in_degree']}, rel_score={c['relevance_score']}",
                f"- **Field Provenance**: `{prov_str}`",
                f"- **Field Conflicts**: `{conf_str}`",
                f"- **Full Abstract**: {c.get('abstract_full') or 'not_reported'}",
            ]
            out.append((f"Study {c['canonical_id']}", "\n".join(card)))
        return out

    def _arbitration_graph_evidence_sections(
        self,
        recon: dict[str, Any],
        evidence_list: list[dict[str, str]],
    ) -> list[tuple[str, str]]:
        out: list[tuple[str, str]] = []
        arb = recon.get("manual_arbitration_queue") or []
        arb_lines = ["## Section D1: Manual Arbitration & Contrast Barrier Queue"]
        if not arb:
            arb_lines.append("- None flagged.")
        else:
            for a in arb:
                arb_lines.append(
                    f"- Pair `{a['pair']}` | reason=`{a['reason']}` | sim=`{a.get('title_similarity')}` | "
                    f"DBs={a.get('databases', [])} | titles={json.dumps(a.get('titles', []), ensure_ascii=False)} | "
                    f"action=`{a.get('resolution_needed')}`"
                )
        out.append(("Manual Arbitration Queue", "\n".join(arb_lines)))

        rg = recon.get("reference_graph") or {}
        rg_lines = [
            "## Section D2: Retained Local Reference Graph",
            f"- Total local edges: {rg.get('total_local_edges', 0)} (scope: `{rg.get('scope_note', 'retained_local_reference_graph_only')}`)",
            "### Intra-Corpus Citation Edges",
        ]
        for ie in rg.get("intra_corpus_edges") or []:
            rg_lines.append(f"- `{ie['citing_id']}` (`{ie['citing_doi']}`) -> `{ie['cited_id']}` (`{ie['cited_doi']}`)")
        if not rg.get("intra_corpus_edges"):
            rg_lines.append("- None.")
        rg_lines.append("### External Local Snowball Pointers (Full Text Not Provided)")
        for ep in rg.get("external_snowball_pointers") or []:
            rg_lines.append(
                f"- `{ep.get('citing_id', 'ext')}` (`{ep['citing']}`) -> `{ep['cited']}` "
                f"(local_cited_by_count={ep.get('local_cited_by_count', 1)}, status=`{ep['status']}`)"
            )
        if not rg.get("external_snowball_pointers"):
            rg_lines.append("- None.")
        out.append(("Local Reference Graph", "\n".join(rg_lines)))

        ev_lines = ["## Section E: Verified Verbatim Quote Candidates (Copy Exactly, ZERO Ellipsis)"]
        for ev in evidence_list:
            ev_lines.append(f"- `{ev['evidence_id']}` | `{ev['source_file']}#{ev['locator']}` | \"{ev['quote']}\"")
        if not evidence_list:
            ev_lines.append("- No verbatim spans extracted.")
        out.append(("Verbatim Evidence Anchors", "\n".join(ev_lines)))
        return out

    def _narrative_sections(self, ctx: CaseContext) -> list[tuple[str, str]]:
        out: list[tuple[str, str]] = []
        narrative_files = [
            f for f in sorted(ctx.file_texts.keys())
            if f.lower().endswith((".md", ".txt", ".pdf")) and Path(f).name.lower() not in ("case.json", "input.json")
        ]
        for nf in narrative_files:
            # Always include task.md and all narrative material files so LLM sees every constraint and note
            file_paras = [(pid, ptxt) for pid, sf, ptxt in ctx.paragraphs if sf == nf]
            if not file_paras:
                continue
            lines = [f"## Section F: Source Text — `{nf}`"]
            for pid, ptxt in file_paras:
                lines.append(f"- `{nf}#{pid}`:\n{ptxt}")
            out.append((f"Source Text {nf}", "\n".join(lines)))
        return out

    def _write_manifest(
        self,
        manifest_path: Path,
        ctx: CaseContext,
        recon: dict[str, Any],
        dialect_audit: dict[str, Any],
        chunk_meta: list[dict[str, Any]],
        unexported_queried_dbs: list[tuple[str, str, int]],
        evidence_list: list[dict[str, str]],
        uncertainties: list[dict[str, str]],
    ) -> int:
        pf = recon["prisma_flow"]
        ov = recon["overlap_summary"]
        rg = recon["reference_graph"]
        contract_summary = ", ".join(f"{s.name}:{s.declared_type}" for s in ctx.contract_specs) or "default-superset"
        instr_preview = " ".join(ctx.task_instruction.split())[:160]

        header_lines = [
            f"# LitMesh Turn-1 Complete Manifest ({ctx.case_id or 'local-case'})",
            f"- **Topic**: {ctx.topic_title or 'Multi-database federated search'}",
            f"- **Task**: {instr_preview or 'Offline multi-DB search reconciliation'}",
            f"- **Inputs ({len(ctx.input_files)})**: {', '.join(ctx.input_files[:10]) or 'none'}",
            f"- **Contract**: `{contract_summary}`",
            '- **Baseline Ready**: Complete `status="answered"` `/app/output/result.json` + all 9 companion files written.',
            "",
            "## 1. PRISMA 2020, Overlap, Conflicts & Degradation Digest",
            f"- **PRISMA**: id={pf['identified_total']} {json.dumps(pf['identified_by_database'], ensure_ascii=False)} -> dedup={pf['duplicates_removed_total']} (intra={pf['intra_db_duplicates']}, cross={pf['cross_db_duplicates']}) -> screened={pf['records_screened']} -> excl={pf['records_excluded_screening']} {json.dumps(pf['exclusion_reason_breakdown'], ensure_ascii=False)} -> incl={pf['studies_included']} (closed={pf['arithmetic_closed']})",
            f"- **DBs**: active=[{', '.join(ov['active_databases']) or 'none'}] | degraded/unexported=[{', '.join(ov['excluded_from_overlap_denominator']) or 'none'}]",
        ]

        # (a) Pairwise DB Overlap / Jaccard
        pw_parts: list[str] = []
        for pw in ov.get("pairwise_overlap") or []:
            if pw.get("union_records", 0) > 0:
                pw_parts.append(
                    f"{pw['db_a']} vs {pw['db_b']} shared={pw['shared_records']}, union={pw['union_records']}, "
                    f"Jaccard={pw['jaccard_index']:.2f}, overlap={pw['overlap_coefficient']:.2f}"
                )
        if pw_parts:
            header_lines.append("- **Overlap**: " + "; ".join(pw_parts[:4]))

        # (b) Field Conflicts
        cfl_parts: list[str] = []
        for item in (recon.get("field_conflicts_summary") or [])[:4]:
            cid_k = item.get("canonical_id", "")
            for c_row in (item.get("conflicts") or [])[:2]:
                vmap = c_row.get("values_by_db") or {}
                vtxt = " vs ".join(f"{db}={val}" for db, val in vmap.items())
                cfl_parts.append(f"{cid_k}: {c_row.get('field', 'field')} {vtxt}")
        if cfl_parts:
            header_lines.append("- **Field Conflicts**: " + "; ".join(cfl_parts[:4]))

        # (c) Degraded DB Notes
        deg_parts: list[str] = []
        for ev in ctx.db_events[:4]:
            note_short = " ".join(ev.note.split())[:80]
            deg_parts.append(f"{ev.database}: {ev.status} ({note_short})" if note_short else f"{ev.database}: {ev.status}")
        if unexported_queried_dbs:
            deg_parts.extend(f"{db}({qid}): unexported hits={h}" for db, qid, h in unexported_queried_dbs[:3])
        if deg_parts:
            header_lines.append("- **Degraded / Unexported DBs**: " + "; ".join(deg_parts))

        # (d) Turn-1 Existing Uncertainties
        if uncertainties:
            u_items = [f"{u.get('kind', 'note')}:{u.get('item', '')}" for u in uncertainties[:6]]
            header_lines.append(f"- **Baseline Uncertainties ({len(uncertainties)})**: " + ", ".join(u_items))

        header_lines.append(
            f"- **Queries & Graph**: audited={dialect_audit['summary']['total_queries_audited']}, "
            f"incompat={dialect_audit['summary']['incompatible_count']}, 8-dialect_balanced={dialect_audit['summary']['all_translations_balanced']} | "
            f"arbitration={len(recon['manual_arbitration_queue'])}, ref_edges={rg['total_local_edges']} "
            f"(intra={len(rg.get('intra_corpus_edges') or [])}, ext={len(rg.get('external_snowball_pointers') or [])})"
        )
        for qrow in dialect_audit.get("audited_queries", [])[:3]:
            iss = ",".join(qrow.get("incompatibilities") or []) or "ok"
            header_lines.append(f"- **Query `{qrow['query_id']}` ({qrow['database']})**: `{qrow['syntax_status']}` ({iss})")

        footer_lines = [
            "",
            "## Step 3 (ONE Write): Copy-Ready `/app/work/lm4_enrichment.json` (`<= 9,500 B`)",
            "- Turn-1 already verified all manifest quotes & contract keys; leave `\"evidence\": []` unless adding a NEW quote.",
            "```json",
            '{"executive_summary":"<=450 chars","summary":"<=200 chars","screening_decisions":[{"canonical_id":"LIT-001","decision":"include","exclusion_code":"","relevance_tier":"high","rationale":"<=100 chars"}],"arbitration_resolutions":[],"query_repair_commentary":{"DB":"<=120 chars"},"coverage_gap_assessment":["<=140 chars"],"synthesis_markdown":"### Synthesis\\nConcise review appended to both MD reports.","evidence":[],"uncertainties":[{"kind":"database_degradation","item":"DB","detail":"<=140 chars","resolution":"<=120 chars"}]}',
            "```",
            "## Step 4 (Finalize & Immediate Stop)",
            "```bash",
            "python3 -B -X utf8 /skills/weekly-skill/scripts/run_skill.py finalize --autofix --input /input --work /app/work --out /app/output",
            "```",
            'When `"next_action"` starts with `"DONE_STOP_NOW"`, STOP immediately with ZERO follow-up tool calls.',
        ]

        header_text = "\n".join(header_lines)
        footer_text = "\n".join(footer_lines) + "\n"
        fixed_bytes = len((header_text + "\n" + footer_text).encode("utf-8"))
        middle_budget = max(256, MAX_MANIFEST_BYTES - fixed_bytes - 16)

        middle_lines: list[str] = []
        used_bytes = 0

        def _try_add(line: str) -> bool:
            nonlocal used_bytes
            lb = len((line + "\n").encode("utf-8"))
            if used_bytes + lb > middle_budget:
                return False
            middle_lines.append(line)
            used_bytes += lb
            return True

        # For narrative / zero-record cases, embed key verbatim prose directly so LLM never opens /input/*
        if not ctx.raw_records:
            non_case_prose = [
                f for f in sorted(ctx.file_texts.keys())
                if f.lower().endswith((".md", ".txt", ".pdf"))
                and Path(f).name.lower() not in ("case.json", "input.json", "task.md")
            ]
            if not non_case_prose:
                non_case_prose = [
                    f for f in sorted(ctx.file_texts.keys())
                    if f.lower().endswith((".md", ".txt", ".pdf"))
                    and Path(f).name.lower() not in ("case.json", "input.json")
                ]
            excerpt_chunks: list[str] = []
            excerpt_chars = 0
            for nf in non_case_prose:
                body = ctx.file_texts.get(nf, "")
                for ln in body.splitlines():
                    s = ln.strip()
                    if not s or s.startswith(("```", "---", "|---")):
                        continue
                    if excerpt_chars + len(s) + 2 > 850:
                        rem = 850 - excerpt_chars
                        if rem >= 40:
                            excerpt_chunks.append(s[:rem].rsplit(" ", 1)[0])
                            excerpt_chars = 850
                        break
                    excerpt_chunks.append(s)
                    excerpt_chars += len(s) + 1
                if excerpt_chars >= 850:
                    break
            if excerpt_chunks and _try_add("\n## Narrative Excerpt"):
                for eln in excerpt_chunks:
                    if not _try_add(f"- {eln}"):
                        break

        # Top canonical studies & arbitration
        cands = recon.get("candidates") or []
        if cands and _try_add("\n## 2. Top Studies & Arbitration"):
            for c in cands[:8]:
                disp = c["prisma_disposition"] + (f":{c['exclusion_code']}" if c.get("exclusion_code") else "")
                cfl = f" cfl={len(c.get('field_conflicts') or [])}" if c.get("field_conflicts") else ""
                title_short = " ".join(str(c.get("title", "")).split())[:68]
                line = f"- `{c['canonical_id']}` [{disp}|{c.get('year')}|{','.join(c.get('sources_found_in') or [])}{cfl}] {title_short}"
                if not _try_add(line):
                    break
            for a in (recon.get("manual_arbitration_queue") or [])[:3]:
                _try_add(f"- Arb `{a['pair']}` reason=`{a['reason']}` sim={a.get('title_similarity')}")

        # Verified verbatim quotes already stored in Turn-1 baseline
        if evidence_list and _try_add("\n## 3. Verified Baseline Quotes (Already Included in result.json)"):
            for ev in evidence_list[:5]:
                _try_add(f"- `{ev['source_file']}#{ev['locator']}`: \"{ev['quote']}\"")

        text = header_text + ("\n" + "\n".join(middle_lines) if middle_lines else "") + "\n" + footer_text
        raw = text.encode("utf-8")
        if len(raw) > MAX_MANIFEST_BYTES:
            trimmed_hdr = header_text.encode("utf-8")[: max(256, MAX_MANIFEST_BYTES - len(footer_text.encode("utf-8")) - 16)].decode("utf-8", errors="ignore").rstrip()
            text = trimmed_hdr + "\n" + footer_text
        manifest_path.write_text(text, encoding="utf-8")
        return manifest_path.stat().st_size
