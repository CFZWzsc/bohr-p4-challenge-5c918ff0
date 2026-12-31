# Deterministic Union-Find Deduplication & PRISMA 2020 Reconciliation

`scripts/litmesh/lm4_prisma.py` reconciles multi-database local snapshots into a verifiable canonical study ledger using deterministic union-find paired with non-preprint field precedence and parallel conflict retention.

## Three-Tier Deduplication with Scientific Safety Barriers

1. **Tier 1 — Exact Strong Identifiers**: Matches normalized DOI, PMID, PMCID, and arXiv ID (version suffix stripped). Protected by two safety barriers:
   - *Title Sanity Barrier*: Records sharing an identifier whose normalized title token Dice similarity is `< 0.40` are routed to `manual_arbitration_queue`.
   - *Non-Transitive Published-DOI Barrier*: Clusters carrying distinct published (non-preprint) DOIs are kept separate and routed for verification.
2. **Tier 2 — Preprint-to-Published Linking**: Links arXiv/bioRxiv/chemRxiv preprints (including `10.48550/arXiv.*` DOIs) to published journal records when normalized title Dice `>= 0.88`, first-author surname agrees (when present), and year delta `<= 2`. Published journal records strictly take precedence over preprints for primary `journal`, `doi`, `year`, and `doc_type` while preserving preprint IDs in `doi_aliases` / `arxiv_id`.
3. **Tier 3 — Normalized Bibliographic Fuzzy Match**: Merges records when NFKC-normalized title Dice `>= 0.86`, first-author surname agrees, year delta `<= 1`, and no scientific contrast barrier triggers (`anode/cathode`, `acidic/alkaline`, `in vitro/in vivo`, `2d/3d`, `part i/part ii`, `lead/tin`, `iron/cobalt`, `gold/silver`, `co2/co`, `ordered/disordered`, `amorphous/crystalline`, `aqueous/nonaqueous`, `sulfide/oxide`, `dry/wet`). Pairs with scientific contrasts (`Dice >= 0.58`) or gray-zone overlap (`0.62 <= Dice < 0.86`) enter `manual_arbitration_queue`.

## Four-State Field Precedence & PRISMA 2020 Closure

- States: `reported`, `not_reported`, `unknown`, and `source_conflict`.
- Non-preprint authority order: `Publisher > PubMed = EuropePMC = Cochrane > Embase = Scopus = WebOfScience > Crossref > arXiv > LocalSnapshot`.
- Arithmetic closure: `identified_total == duplicates_removed_total + records_screened`, `duplicates_removed_total == intra_db_duplicates + cross_db_duplicates`, and `records_screened == records_excluded_screening + studies_included`, with exclusion codes `E_DUP`, `E_RET`, `E_META`, `E_POP`, `E_INT`, `E_OUT`, `E_DES`, `E_TIME`, `E_LANG`.
- Degraded (`429`/offline) or unexported queried databases are excluded from pairwise Jaccard/Szymkiewicz-Simpson/Chapman denominators and documented transparently in `coverage_gaps` and `uncertainties`.
