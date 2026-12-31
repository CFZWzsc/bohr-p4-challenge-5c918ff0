---
name: litmesh-prisma-federator
description: Offline Split-Turn multi-database systematic literature search and PRISMA 2020 reconciliation workbench. Extracts bibliographic exports into <=6 KB chunks, audits 8 Boolean dialects, performs union-find deduplication, guides one-shot LLM screening and synthesis, and finalizes verbatim-grounded deliverables with terminal status="answered".
---

# LitMesh PRISMA Federator (`v4.1` Split-Turn)

Offline systematic search workbench uniting deterministic parsing, 8-dialect Boolean AST translation, union-find deduplication, and PRISMA 2020 closure with bounded LLM screening and synthesis.

## LIVE EXECUTION DISCIPLINE (`<= 7` TURNS TOTAL — STRICT)

- **Turn 1 IMMEDIATELY**: Run `extract` right after reading this file.
- **FORBIDDEN READS/CMDS**: NEVER run `ls`, `wc`, `sed`, `head`, `tail`, or read raw `/input/*`, `scripts/*`, `references/*`, `examples/*`, `SUBMISSION.md`, `/app/work/lm4_pipeline_ctx.json`, or `/app/output/result.json`.
- **HARD ANTI-LOOP RULE**: NEVER write helper `.py` scripts (e.g., `build_analysis.py`) and NEVER loop checking or trimming JSON bytes.
- **ONE-SHOT WRITES**: Write each Turn-3 file compactly in ONE direct `write_file` call, then immediately run Turn 4 `finalize`.
- **Offline epistemic rule**: Report ONLY `/input` files; never claim live APIs, global recall, or unseen DOIs. Degraded (`429`/offline) or unexported DBs go in `coverage_gaps` & `uncertainties`; Turn 4 still delivers `status="answered"`.

## Four-Turn Execution Protocol

### Turn 1 — Deterministic Extraction (`extract`)
```bash
python3 -B -X utf8 /skills/weekly-skill/scripts/run_skill.py extract --input /input --work /app/work --out /app/output
```
Ingests all `/input` files (JSON/JSONL/CSV/TSV/BibTeX/RIS/XML/MD/TXT/guarded PDF), audits 8 Boolean dialects, runs union-find deduplication & PRISMA 2020 closure, and emits:
- `/app/work/lm4_manifest.md` (`<= 4.5 KB`)
- `/app/work/lm4_chunk_01.md`.. (`<= 6 KB` each; 100% of records, abstracts, queries, conflicts, arbitration pairs, graph edges, and verbatim quote anchors)
- Intermediate safety-net `/app/output/result.json` (`status="partial"`)

### Turn 2 — Batch-Read Manifest & Chunks (`read_file`)
Batch-read `/app/work/lm4_manifest.md` and every `/app/work/lm4_chunk_*.md` listed in Turn 1 stdout in parallel. Do not inspect raw `/input/*`.

### Turn 3A — Split Into 2 Compact One-Shot JSON Files (`write_file`)
Keep both JSON files compact and direct (save rich prose for Turn 3B):

1. **`/app/work/lm4_screening_analysis.json` (compact JSON, `<= 5,500 B`)**:
```json
{
  "executive_summary": "<=450 chars offline synthesis across DBs, PRISMA & findings",
  "summary": "<=180 chars complete 1-2 sentence bottom line",
  "screening_decisions": [
    {"canonical_id": "LIT-001", "decision": "include", "exclusion_code": "", "relevance_tier": "high", "rationale": "<=100 chars"}
  ],
  "arbitration_resolutions": [
    {"pair": ["RAW-0005", "RAW-0012"], "verdict": "keep_separate", "rationale": "<=120 chars"}
  ],
  "query_repair_commentary": {"Crossref": "<=120 chars syntax repair note"},
  "coverage_gap_assessment": ["<=140 chars degraded/unexported DB impact"]
}
```
2. **`/app/work/lm4_evidence_notes.json` (compact JSON, `<= 5,000 B`)**:
```json
{
  "evidence": [
    {"source_file": "file.json", "locator": "result[0].abstractText", "quote": "Exact verbatim <=160 chars, ZERO ellipsis"}
  ],
  "uncertainties": [
    {"kind": "database_degradation", "item": "Scopus", "detail": "<=140 chars", "resolution": "<=120 chars"}
  ],
  "contract_refinements": {}
}
```
- Include 4–6 exact zero-ellipsis quotes copied verbatim from Section E or chunks.
- Include 3–5 concise uncertainties; cite ONLY DOIs observed in `/input`.

### Turn 3B — Academic Synthesis Report (`write_file`, `5,000–7,500 B`, max `< 9,000 B`)
Write `/app/work/lm4_synthesis_review.md` in ONE direct `write_file` call (put deep domain prose here). Cover six concise sections:
1. **Research Scope & Offline Corpus Profile** (supplied DBs, record counts, local boundary).
2. **Boolean Query Audit & 8-Dialect Remediation** (syntax leaks, unbalanced parens, copy-paste).
3. **Deduplication, Field Conflicts & Arbitration** (DOI/preprint/fuzzy tiers, year/journal/DOI conflicts, contrast barriers).
4. **PRISMA 2020 Disposition & Thematic Findings** (closed counts, `E_RET` quarantine, abstract takeaways).
5. **Coverage, Unique Recall, Reference Graph & Degradation** (Jaccard/overlap, external snowball DOIs, `429`/unexported risk).
6. **Actionable Next-Step Search Protocol** (remediated native queries for degraded/unexported DBs).

### Turn 4 — Finalize & Upgrade to `status="answered"` (`finalize`)
```bash
python3 -B -X utf8 /skills/weekly-skill/scripts/run_skill.py finalize --input /input --work /app/work --out /app/output
```
Non-blocking (`try/except -> exit 0`). Merges `lm4_screening_analysis.json`, `lm4_evidence_notes.json`, and `lm4_synthesis_review.md` with Turn-1 ledgers, verifies quotes/DOIs/PRISMA closure, upgrades `/app/output/result.json` to terminal **`status="answered"`** (`100..19,000 B`, 100% non-null contract keys), updates all companion deliverables, and prints `{"ok":true,"status":"answered","next_action":"DONE_STOP_NOW"}`. **STOP IMMEDIATELY once `DONE_STOP_NOW` is returned.**

## Core Deterministic Engines

- **Boolean AST (`scripts/litmesh/lm4_dialects.py`)**: `NOT > PROX > AND > OR`; repairs parens/quotes; flags foreign syntax & copy-paste; translates across PubMed, Embase, Scopus, WebOfScience, Cochrane, arXiv, Crossref (`query.bibliographic=`), and EuropePMC.
- **Union-Find & PRISMA (`scripts/litmesh/lm4_prisma.py`)**: Exact ID, preprint-to-published (`>= 0.88`), and fuzzy (`>= 0.86`) merging with title-sanity (`>= 0.40`), non-transitive DOI, and contrast barriers (`anode/cathode`, `acidic/alkaline`, `lead/tin`, `ordered/disordered`, `sulfide/oxide`, `2d/3d`, `part i/ii`). Enforces non-preprint precedence, four-state conflicts, PRISMA closure (`E_DUP`/`E_RET`/`E_META`/`E_POP`), and degraded-DB denominator isolation.
- **Chunker & Finalizer (`scripts/litmesh/lm4_chunks.py`, `scripts/litmesh/lm4_assembler.py`)**: Enforces `<= 6 KB` chunks, `100..19,000 B` `result.json`, zero ellipses in quotes, host-path sanitization, and `input_error`/`insufficient_evidence` only when `/input` truly lacks data.

## Contract Routing & Offline Assets

| Contract Slot | Key Patterns | Guarantee |
|---|---|---|
| `prisma_flow` / `overlap_summary` | `prisma*`, `overlap*`, `recall*` | Closed math; degraded DBs outside denominator |
| `queries` / `candidates` | `quer*`, `syntax*`, `candidat*` | Honors `array`/`object` type; quarantines `E_RET` |
| `coverage_gaps` / `reference_graph` | `coverage*`, `database_gap*`, `reference_graph*` | Discloses `429`/unexported; intra vs snowball |
| `evidence` / `uncertainties` | `evidence*`, `claim*`, `uncertaint*` | Verbatim zero-ellipsis quotes; additive merge |

- **Assets/Docs** (skip live): `assets/dialect_registry.json`, `assets/contract_routing.json`, `references/boolean_dialects.md`, `references/prisma_reconciliation.md`, `references/split_turn_protocol.md`.
