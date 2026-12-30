# Runtime Contract Binding & Four-Turn Overlay Lifecycle

LitMesh PRISMA Federator implements a deterministic four-turn execution architecture engineered for bounded reasoning-token budgets while guaranteeing complete, schema-aligned deliverables on Turn 1.

## Four-Turn Execution Sequence

1. **Turn 1 — Standalone Complete CLI (`run`)**:
   `python3 -B -X utf8 /skills/weekly-skill/scripts/run_skill.py run --input /input --work /app/work --out /app/output`
   Discovers input across `/input/case.json`, `/input/input.json`, nested `environment/cases/*/input.json`, or `--case <file>`; emits minified `/app/output/result.json` (`<= 18,500 B`, positive terminal `status="answered"` on valid input, 100% declared `output_contract` root keys at Byte-0 plus full anchor superset), all companion reports/CSVs/JSON ledgers (plus any contract `type=="path"` files), and concise `/app/work/brief.md` (`<= 4,500 B`).
2. **Turn 2 — Inspect Brief**:
   Read `/app/work/brief.md` via `read_file` to review PRISMA counts, query incompatibilities, conflict flags, and verified verbatim quotes.
3. **Turn 3 (Optional) — Compact Domain Overlay**:
   Write one compact UTF-8 JSON file at `/app/work/agent_overlay.json` (`<= 2,500 B`) with targeted expert synthesis, screening refinements, or adjudication notes:
   - `executive_summary` / `summary`: concise domain synthesis (bounded strictly to local `/input` evidence).
   - `domain_commentary`: rich expert analysis written verbatim to `search-strategy-report.md` and `federated-search-report.md`.
   - `screening_refinements`: `[{"canonical_id","decision":"include|exclude","exclusion_code","rationale"}]`.
   - `evidence`: `[{"source_file","locator","quote"}]` — exact contiguous substrings from `/input`, free of `...` or `…`.
   - `uncertainties`: `[{"kind","item","detail","resolution"}]` — appended non-destructively to Turn-1 uncertainties.
   - `query_notes`: `{database: balanced_query_string}` with cleanly escaped quotes.
   - `contract_overrides`: type-compatible refinements only; structured dict/list slots are protected against string overwrites.
4. **Turn 4 — Non-Destructive Finalization (`finalize --autofix`)**:
   `python3 -B -X utf8 /skills/weekly-skill/scripts/run_skill.py finalize --autofix --input /input --work /app/work --out /app/output`
   Safely merges `/app/work/agent_overlay.json` if valid, preserves Turn-1 `result.json` and companions intact when overlay is absent/empty/malformed, blocks unseen DOIs and remote-API overclaims, rewrites any host path to `/app/...` or `/input/...`, enforces zero-ellipsis verbatim quotes, and guarantees minified `result.json <= 18,500 B`.
