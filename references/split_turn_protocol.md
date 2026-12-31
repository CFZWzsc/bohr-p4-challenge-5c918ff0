# Wave-4 Split-Turn Protocol, Schema Reference & Runtime Contract Binding

LitMesh PRISMA Federator (`v4.1`) implements a deterministic four-turn Split-Turn protocol (`scripts/litmesh/lm4_chunks.py` and `scripts/litmesh/lm4_assembler.py`) engineered to complete in `<= 7` turns with zero byte-trimming loops and full schema verification.

## Four-Turn Lifecycle

1. **Turn 1 — Deterministic Extraction (`extract`)**:
   `python3 -B -X utf8 /skills/weekly-skill/scripts/run_skill.py extract --input /input --work /app/work --out /app/output`
   - Discovers input across `/input/case.json`, `/input/input.json`, nested `environment/cases/*/input.json`, or `--case <file>`.
   - Writes `/app/work/lm4_manifest.md` (`<= 4,500 B`), compact source chunks `/app/work/lm4_chunk_01.md`, ... (each `<= 6,000 B`), checkpoint `/app/work/lm4_pipeline_ctx.json`, baseline companion files, and an intermediate safety-net `/app/output/result.json` (`status="partial"`).
2. **Turn 2 — Batch Evidence Reading (`read_file`)**:
   Batch-read `/app/work/lm4_manifest.md` and every `/app/work/lm4_chunk_*.md` file. Do not inspect raw `/input/*`, `scripts/*.py`, `SUBMISSION.md`, `/app/work/lm4_pipeline_ctx.json`, or `/app/output/result.json`.
3. **Turn 3A — Split Two-File Structured JSON (`<= 5,500 B` & `<= 5,000 B`, One-Shot)**:
   - `/app/work/lm4_screening_analysis.json` (`<= 5,500 B`): `executive_summary` (`<= 450` chars), `summary` (`<= 180` chars), `screening_decisions` (`canonical_id`, `decision`, `exclusion_code`, `relevance_tier`, `rationale <= 100` chars), `arbitration_resolutions` (`pair`, `verdict`, `rationale`), `query_repair_commentary`, `coverage_gap_assessment`.
   - `/app/work/lm4_evidence_notes.json` (`<= 5,000 B`): `evidence` (4–6 exact verbatim zero-ellipsis quotes `<= 160` chars each), `uncertainties` (3–5 concise four-field objects `kind`, `item`, `detail <= 140` chars, `resolution`), `contract_refinements` (`{}`).
   - Backwards compatibility: if an agent places all fields inside `lm4_screening_analysis.json`, Turn 4 still merges them seamlessly.
4. **Turn 3B — Academic Synthesis Report (`/app/work/lm4_synthesis_review.md`, `5,000–7,500 B`, hard max `< 9,000 B`)**:
   Write a complete 6-section systematic-search review in one direct `write_file` call (Turn 4 also auto-stitches `lm4_synthesis_review_part*.md` if ever split).
5. **Turn 4 — Non-Blocking Finalization (`finalize`)**:
   `python3 -B -X utf8 /skills/weekly-skill/scripts/run_skill.py finalize --input /input --work /app/work --out /app/output`
   - Merges `lm4_screening_analysis.json`, `lm4_evidence_notes.json`, and `lm4_synthesis_review.md` with Turn-1 deterministic ledgers.
   - Verifies verbatim zero-ellipsis quotes, blocks unseen DOIs and remote-API overclaims, recomputes PRISMA 2020 closure, sanitizes host paths, and guarantees minified `/app/output/result.json` (`100..19,000 B`) with 100% declared `output_contract` keys non-null.
   - Upgrades any valid case with source materials (including degraded/rate-limited/unexported DBs transparently disclosed in `coverage_gaps` & `uncertainties`) to terminal `status="answered"`, emits all updated companion deliverables, and prints `{"ok":true,"status":"answered","next_action":"DONE_STOP_NOW"}`.

## Companion Deliverables Under `/app/output/`

| File | Format | Verified Content |
|---|---|---|
| `result.json` | Minified JSON (`100..19,000 B`) | Terminal `status="answered"`, Byte-0 declared `output_contract` keys (100% non-null), PRISMA flow, overlap, queries, candidates, reference graph, verbatim evidence, uncertainties |
| `federated-search-report.md` | Markdown | PRISMA 2020 tables, per-DB coverage & Jaccard overlap, provenance ledger, arbitration verdicts, reference graph, and full Turn-3B academic synthesis |
| `search-strategy-report.md` | Markdown | Recorded query AST audit table, balanced 8-dialect translation matrix, query-to-export reconciliation, Turn-3A query commentary, and degradation log |
| `merged-candidates.csv` | UTF-8 CSV | Full canonical study table with `prisma_disposition`, `exclusion_code`, `relevance_tier`, `screening_rationale`, provenance, and conflicts |
| `dedup-overlap-matrix.csv` | UTF-8 CSV | Per-database recall/missingness and pairwise Jaccard / Szymkiewicz-Simpson / conditional local Chapman metrics |
| `federated-queries.json` & `prisma-flow-ledger.json` | JSON | Machine-verifiable query AST translations, PRISMA 2020 ledger, arbitration queue, and reference graph |
| `run-review.md` & `anomaly-report.json` | MD / JSON | Verbatim evidence index, encoding notices, parse warnings, field conflicts, retractions, and degraded DB disclosures |

## Offline Verification Command

Run the built-in self-test outside live evaluations:
```bash
python3 -B -X utf8 scripts/run_skill.py --selftest
```
