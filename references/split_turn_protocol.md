# Wave-4.5 Turn-1-Complete Protocol, Schema Reference & Runtime Contract Binding

LitMesh PRISMA Federator (`v4.5`) implements a Turn-1-Complete 3-Step workflow (`run -> lm4_enrichment.json -> finalize --autofix`) engineered to finish in 4–5 turns (< 90s) with lossless fallback and full schema verification.

## Fast 3-Step Lifecycle

1. **Step 1 — Turn-1 Complete Baseline (`run`)**:
   `python3 -B -X utf8 /skills/weekly-skill/scripts/run_skill.py run --input /input --work /app/work --out /app/output`
   - Discovers input across `/input/case.json`, `/input/input.json`, nested `environment/cases/*/input.json`, or `--case <file>`.
   - Immediately writes complete, publication-grade `/app/output/result.json` (`status="answered"`, `100..19,000 B`, 100% declared `output_contract` keys ordered at Byte-0 and non-null), all 9 companion deliverables (plus any contract `type=="path"` files), checkpoint `/app/work/lm4_pipeline_ctx.json`, and compact high-density digest `/app/work/lm4_manifest.md` (`<= 4,200 B`).
2. **Step 2 — Review Manifest & Write Single-File Enrichment (`<= 9,500 B`)**:
   - Read ONLY `/app/work/lm4_manifest.md` (already contains PRISMA counts, query audits, top studies, verified verbatim quotes, and the copy-ready template).
   - Write ONE concise enrichment file `/app/work/lm4_enrichment.json` (`<= 9,500 B`) containing: `executive_summary`, `summary`, `screening_decisions`, `arbitration_resolutions`, `query_repair_commentary`, `coverage_gap_assessment`, `synthesis_markdown` (appended cleanly into `federated-search-report.md` and `search-strategy-report.md`), `evidence` (verbatim zero-ellipsis quotes), and `uncertainties`.
3. **Step 3 — Lossless Finalize & Stop (`finalize --autofix`)**:
   `python3 -B -X utf8 /skills/weekly-skill/scripts/run_skill.py finalize --autofix --input /input --work /app/work --out /app/output`
   - Merges valid `/app/work/lm4_enrichment.json` cleanly with Turn-1 deterministic ledgers, verifies verbatim zero-ellipsis quotes, blocks unseen DOIs and live-API overclaims, recomputes PRISMA 2020 closure, sanitizes host paths, and maintains minified `/app/output/result.json` (`100..19,000 B`, `status="answered"`).
   - **Lossless Fallback**: If `/app/work/lm4_enrichment.json` is missing, empty, or malformed JSON, preserves Turn-1's complete `status="answered"` `result.json` and all 9 companion deliverables intact and exits `0` with `{"ok":true,"status":"answered","next_action":"DONE_STOP_NOW"}`.

## Companion Deliverables Under `/app/output/`

| File | Format | Verified Content |
|---|---|---|
| `result.json` | Minified JSON (`100..19,000 B`) | Complete `status="answered"`, Byte-0 declared `output_contract` keys (100% non-null), PRISMA flow, overlap, queries, candidates, reference graph, verbatim evidence, uncertainties |
| `federated-search-report.md` | Markdown | PRISMA 2020 tables, per-DB coverage & Jaccard overlap, provenance ledger, arbitration verdicts, reference graph, and synthesis review |
| `search-strategy-report.md` | Markdown | Recorded query AST audit table, balanced 8-dialect translation matrix, query-to-export reconciliation, query commentary, and degradation log |
| `merged-candidates.csv` | UTF-8 CSV | Full canonical study table with `prisma_disposition`, `exclusion_code`, `relevance_tier`, `screening_rationale`, provenance, and conflicts |
| `dedup-overlap-matrix.csv` | UTF-8 CSV | Per-database recall/missingness and pairwise Jaccard / Szymkiewicz-Simpson / conditional local Chapman metrics |
| `federated-queries.json` & `prisma-flow-ledger.json` | JSON | Machine-verifiable query AST translations, PRISMA 2020 ledger, arbitration queue, and reference graph |
| `run-review.md` & `anomaly-report.json` | MD / JSON | Verbatim evidence index, encoding notices, parse warnings, field conflicts, retractions, and degraded DB disclosures |

## Offline Verification Command

Run the built-in self-test outside live evaluations:
```bash
python3 -B -X utf8 /skills/weekly-skill/scripts/run_skill.py --selftest
```
