# Deterministic Union-Find Deduplication & PRISMA 2020 Reconciliation

`scripts/litmesh/reconciler.py` reconciles multi-database snapshots into a single verifiable canonical study ledger using a deterministic disjoint-set (union-find) algorithm paired with conflict-preserving field merging.

## Three-Tier Deduplication with Safety Barriers

1. **Tier 1 — Exact Strong Identifiers**: Matches normalized DOI, PMID, PMCID, and arXiv ID (version suffix stripped). Two safety barriers prevent false collapse:
   - *Title Sanity Barrier*: Records sharing an identifier whose normalized title token Dice similarity falls below `0.40` are routed to `manual_arbitration_queue`.
   - *Non-Transitive Published-DOI Barrier*: Two clusters carrying distinct published (non-preprint) DOIs are kept separate and logged for manual verification.
2. **Tier 2 — Preprint-to-Published Linking**: Links arXiv/bioRxiv/chemRxiv preprints to journal articles when normalized title Dice `>= 0.88`, first-author surname agrees (when present), and publication year delta `<= 2`. The published journal DOI becomes primary while the preprint identifier is preserved in `doi_aliases` / `arxiv_id`.
3. **Tier 3 — Normalized Bibliographic Fuzzy Match**: Merges records when NFKC-normalized title Dice `>= 0.86`, first-author surname agrees, year delta `<= 1`, and no scientific contrast barrier triggers (`anode/cathode`, `acidic/alkaline`, `in vitro/in vivo`, `2d/3d`, `part i/part ii`, `lead/tin`, `iron/cobalt`, `gold/silver`, `co2/co`). Gray-zone pairs (`0.72 <= Dice < 0.86`) enter `manual_arbitration_queue`.

## Four-State Field Precedence & Conflict Preservation

- States: `reported`, `not_reported` (absent in source), `unknown`, and `source_conflict`.
- Precedence hierarchy: `Publisher > PubMed = EuropePMC = Cochrane > Embase = Scopus = WebOfScience > Crossref > arXiv > LocalSnapshot`.
- Conflicting year, journal (after abbreviation normalization such as `Nat Energy` == `Nature Energy`), or DOI values are recorded side-by-side in `field_conflicts` without silent overwriting.

## PRISMA 2020 Flow Ledger & Coverage Accounting

Every run guarantees strict arithmetic closure:
- `identified_total == duplicates_removed_total + records_screened`
- `duplicates_removed_total == intra_db_duplicates + cross_db_duplicates`
- `records_screened == records_excluded_screening + studies_included`
- Screening exclusions carry structured codes (`E_DUP`, `E_RET`, `E_META`, `E_POP`, `E_INT`, `E_OUT`, `E_DES`, `E_TIME`, `E_LANG`).
- Rate-limited, timed-out, or unexported databases are isolated in `excluded_from_overlap_denominator` so pairwise Jaccard, Szymkiewicz-Simpson overlap coefficients, and conditional local Chapman indicators remain denominator-clean. All metrics strictly describe local `/input` files.
