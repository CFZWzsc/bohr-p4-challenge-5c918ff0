---
name: litmesh-prisma-federator
description: Offline systematic multi-database literature search and PRISMA 2020 reconciliation workbench. Translates balanced Boolean queries across PubMed, Embase, Scopus, Web of Science, Cochrane/CENTRAL, arXiv, Crossref, and EuropePMC; performs deterministic union-find deduplication with conflict preservation; emits PRISMA flow ledgers, recall/coverage accounting, and verbatim-grounded minified deliverables.
---

# LitMesh PRISMA Federator (`v3.0`)

An offline deterministic workbench for systematic multi-database literature retrieval, cross-platform Boolean translation, union-find deduplication, PRISMA 2020 flow accounting, and verbatim evidence auditing. Every canonical record maintains end-to-end provenance (`database -> query -> raw export locator -> normalized mapping -> dedup cluster -> merged field precedence`).

## Activation Scope & Offline Epistemic Discipline

- **Trigger when**: The task supplies local bibliographic exports (JSON, JSONL/NDJSON, CSV, TSV, BibTeX, RIS, XML, Markdown, TXT, or PDF) or search logs requiring query translation, cross-source deduplication, PRISMA 2020 flow accounting, coverage comparison, or failure disclosure.
- **Advisory boundary**: When asked only for schema design or deduplication threshold advice without source exports, return grounded methodology recommendations and explicit uncertainties.
- **Strict local boundary**: All counts, overlap indices, and citation pointers describe only readable files under `/input`. Report purely offline findings without claiming live remote API execution, global recall, global novelty, or unseen DOIs/full texts.

## Four-Turn Harbor-Strict Execution Workflow

Execute clean single-command CLI invocations (stdlib-only, deterministic, zero network calls) to stay well within bounded reasoning-token budgets:
- **Execution boundary**: Skip reading or grepping `scripts/*.py`, `SUBMISSION.md`, or `/app/work/pipeline_state.json`; follow Turn 1 `run` -> Turn 2 `read_file` on `/app/work/brief.md` -> Turn 3 optional compact `/app/work/agent_overlay.json` (`<= 2,500 B`) -> Turn 4 `finalize --autofix`, and stop immediately once `"ok": true` is returned.

### Turn 1 — Standalone Complete Materialization (`run`)
```bash
python3 -B -X utf8 /skills/weekly-skill/scripts/run_skill.py run --input /input --work /app/work --out /app/output
```
In one deterministic pass, Turn 1 discovers inputs across `/input/case.json`, `/input/input.json`, nested `environment/cases/*/input.json`, or `--case <file>`, and immediately materializes:
- Minified `/app/output/result.json` (`<= 18,500 B`, honest terminal `status="answered"` on complete multi-DB snapshots or `"partial"` when target DBs are degraded/unexported or only narrative files exist, 100% declared `output_contract` keys ordered at Byte-0 plus full provenance superset, verified zero-ellipsis verbatim quotes).
- Complete companion deliverables (`search-strategy-report.md`, `federated-search-report.md`, `federated-queries.json`, `dedup-overlap-matrix.csv`, `merged-candidates.csv`, `prisma-flow-ledger.json`, `run-review.md`, `anomaly-report.json`, plus any contract-declared `type=="path"` files).
- Concise `/app/work/brief.md` (`<= 4,500 B`) summarizing PRISMA closure, query audit parity, conflicts, top studies, verified verbatim quotes, and the optional overlay schema.

### Turn 2 — Read Turn-1 Brief
Call `read_file` on `/app/work/brief.md` (and targeted `/input` source excerpts only when deeper domain adjudication is needed).

### Turn 3 (Optional) — Write Compact Domain Overlay (`/app/work/agent_overlay.json`, `<= 2,500 B`)
Write at most one compact JSON overlay to contribute domain commentary, screening refinements, or adjudication notes:
```json
{
  "executive_summary": "Concise offline synthesis grounded strictly in /input files",
  "domain_commentary": "Expert screening & methodology notes appended in full to Markdown reports",
  "screening_refinements": [{"canonical_id": "LIT-001", "decision": "include", "exclusion_code": "", "rationale": "Matches scope"}],
  "evidence": [{"source_file": "file.json", "locator": "P001", "quote": "Exact verbatim substring without ellipsis"}],
  "uncertainties": [{"kind": "adjudication", "item": "pair", "detail": "Objective note", "resolution": "Kept separate"}],
  "query_notes": {"PubMed": "(\"phrase\"[tiab]) AND (\"Concept\"[MeSH Terms])"},
  "contract_overrides": {}
}
```

### Turn 4 — Non-Destructive Finalization (`finalize --autofix`)
```bash
python3 -B -X utf8 /skills/weekly-skill/scripts/run_skill.py finalize --autofix --input /input --work /app/work --out /app/output
```
`finalize --autofix` merges `/app/work/agent_overlay.json` non-destructively: preserves Turn-1 `result.json` and all companion files intact if the overlay is absent, empty, or malformed; retains preexisting `uncertainties`; guards structured dict/list contract slots against string overwrites; verifies every quote verbatim with zero `...`/`…`; blocks unseen DOIs and remote-API overclaims; sanitizes paths to `/app/...` or `/input/...`; and guarantees minified `/app/output/result.json <= 18,500 B`. Finish immediately once `"ok": true` is returned.

## Core Analytical Engines

1. **Boolean Dialect AST & Syntax Auditor (`scripts/litmesh/dialects.py`)**: Parses queries with precedence `NOT > PROX > AND > OR`, checks balanced parentheses and escaped quotes, flags foreign syntax leaks and cross-DB copy-paste, and translates balanced queries for **PubMed** (`[MeSH Terms]`/`[tiab]`), **Embase** (`/exp`, `:ti,ab`, `NEAR/n`), **Scopus** (`TITLE-ABS-KEY`, `W/n`), **Web of Science** (`TS=`, `NEAR/n`), **Cochrane/CENTRAL** (`[mh]`, `:ti,ab,kw`), **arXiv** (`ti:`/`abs:`), **Crossref**, and **EuropePMC**.
2. **Union-Find Deduplication & Precedence Merger (`scripts/litmesh/reconciler.py`)**: Executes deterministic disjoint-set merging across strong IDs (DOI, PMID, PMCID, arXiv), preprint-to-published links (`Dice >= 0.88`), and normalized title/author/year (`Dice >= 0.86`, year delta `<= 1`), enforced by title-sanity (`>= 0.40`), non-transitive published-DOI, and scientific-contrast barriers (`anode/cathode`, `acidic/alkaline`, `in vitro/in vivo`, `2d/3d`, `lead/tin`, `iron/cobalt`, `part i/ii`). Preserves four-state field semantics (`reported`, `not_reported`, `unknown`, `source_conflict`) and parallel conflict values.
3. **PRISMA 2020 Flow & Coverage Accounting**: Guarantees arithmetic closure (`identified == duplicates + screened`, `duplicates == intra_db + cross_db`, `screened == excluded + included`) with structured exclusion codes (`E_DUP`, `E_RET`, `E_META`, `E_POP`, `E_INT`, `E_OUT`, `E_DES`, `E_TIME`, `E_LANG`). Isolates degraded/rate-limited databases outside the pairwise Jaccard/Szymkiewicz-Simpson denominator and tracks retained local reference-graph edges.

## Dynamic Contract Key Routing & Companion Deliverables

| Contract Key Pattern (Priority Order) | Semantic Target | Populated Content |
|---|---|---|
| `provenance_and_changes`, `change_log` | `change_log` | Execution trail, files read, overlay verification log |
| `editable_source` | `editable_sources` | Editable Markdown/CSV deliverable paths |
| `prisma_flow`, `prisma`, `flow_ledger` | `prisma_flow` | Closed PRISMA 2020 stage counts & exclusion reason breakdown |
| `overlap_summary`, `overlap_matrix`, `recall` | `overlap_summary` | Per-DB recall share, missingness, pairwise Jaccard & overlap coef |
| `queries`, `query_strategy`, `syntax_audit` | `queries` | Audited query rows + balanced 8-dialect Boolean translations |
| `candidates`, `merged_records`, `records` | `candidates` | Ranked canonical studies with field provenance & conflicts |
| `database_gaps`, `coverage_gaps`, `degradation` | `coverage_gaps` | Rate-limited/omitted DBs, missingness rates, retracted notices |
| `manual_arbitration`, `field_mapping` | Arbitration / Mapping | Blocked gray-zone/contrast pairs & four-state precedence conflicts |
| `reference_graph`, `citation_graph` | `reference_graph` | Intra-corpus citations & local-only external snowball pointers |
| `evidence`, `claims`, `answers`, `result` | Evidence & Synthesis | Zero-ellipsis verbatim quotes (`source_file`, `locator`, `quote`) |
| `uncertainties`, `uncertainty`, `status` | Uncertainty & Status | Structured four-field notes (`kind`, `item`, `detail`, `resolution`) |

## Degradation Playbook & Verification

| Edge Case | Deterministic Handling (`exit 0`) |
|---|---|
| Missing `case.json` / unreadable input dir | Emits honest `status="input_error"` with structured uncertainty; zero fabrication |
| Empty `{}` case with zero materials | Emits honest `status="insufficient_evidence"` with structured uncertainty |
| Rate-limited (`429`) / unavailable database | Excluded from overlap denominator; disclosed in `coverage_gaps` and `uncertainties` |
| Retracted paper in local export | Tagged `retracted_flag=true`, excluded at PRISMA screening (`E_RET`), retained in ledger |
| Scanned PDF lacking text layer | Optional `fitz`/`pypdf` guarded via `ImportError` + stdlib fallback; logs `pdf_no_text_layer` |
| Malformed or absent Turn-3 overlay | `finalize --autofix` preserves Turn-1 outputs verbatim and logs clean `change_log` note |

- **Self-test**: `python3 -B -X utf8 /skills/weekly-skill/scripts/run_skill.py --selftest`
- **Assets & References**: `assets/dialect_registry.json`, `assets/contract_routing.json`, `references/boolean_dialects.md`, `references/prisma_reconciliation.md`, `references/contract_and_overlay.md`, `examples/quickstart.md`, `examples/demo-case/`
