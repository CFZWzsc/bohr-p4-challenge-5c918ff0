### 1. Research Scope & Offline Corpus Profile
This illustrative offline synthesis evaluates 8 synthetic bibliographic records spanning PubMed (`3` records), Scopus (`3` records), and arXiv (`2` preprints) on perovskite-silicon tandem solar cell moisture barrier encapsulation. All counts and citation links remain strictly bounded to local files.

### 2. Cross-Database Boolean Query Audit & Dialect Remediation
Query `Q-PM-01` introduced Scopus (`TITLE-ABS-KEY`) and proximity (`NEAR/3`) operators into PubMed; the AST auditor flagged both foreign tokens and emitted balanced native translations across all eight platforms while keeping `Q-SC-01` and `Q-AX-01` compatible.

### 3. Deduplication Provenance, Field Conflicts & Contrast Arbitration
Deterministic union-find merged the Nature Energy study (`10.1038/s41560-024-88101-2`) across PubMed, Scopus, and arXiv preprint `2402.88101`, preserving the 2024 vs 2025 year conflict under `field_conflicts` and normalizing `Nat Energy` to `Nature Energy`. The tin-oxide (`10.1002/aenm.202388102`) and lead-oxide barrier studies were intentionally kept separate by the `lead_vs_tin` scientific contrast barrier.

### 4. PRISMA 2020 Screening Disposition & Retraction Quarantine
PRISMA flow closes arithmetically (`8 identified - 2 duplicates = 6 screened = 5 included + 1 excluded [E_RET]`). The retracted silane study (`10.1016/j.solmat.2022.88103`) was quarantined from inclusion while retained for audit traceability.

### 5. Coverage, Single-DB Recall & Snowballing Pointers
Unique-only records appeared in Scopus (POE lamination and PbOx barrier) and arXiv (glass-frit hermetic sealing), underscoring multi-platform complementarity. The retained reference graph links `10.1038/s41560-024-88101-2` internally to `10.1002/aenm.202388102` and externally to `10.1126/science.synthetic88099` (local pointer only).

### 6. Actionable Next-Step Search Protocol
Re-execute the remediated PubMed query using `[tiab]` and `[MeSH Terms]`, extend exports to Web of Science and Embase using the emitted balanced translations, and verify full-text eligibility for the external snowball pointer during the next retrieval wave.
