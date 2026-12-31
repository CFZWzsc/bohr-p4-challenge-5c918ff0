# Multi-Database Boolean Dialect Translation & Syntax Audit

Systematic literature searches require database-native Boolean queries rather than copy-pasting a single query string across heterogeneous platforms. `scripts/litmesh/lm4_dialects.py` parses each recorded query into a precedence-ordered Boolean AST (`NOT > PROX > AND > OR`), checks parenthesis balance and double-quote escaping, flags foreign dialect leaks and cross-DB copy-paste, and emits balanced target translations across 8 platforms.

## Dialect Capability Matrix

| Database | Title/Abstract Field | Controlled Vocabulary | Proximity Operator | Publication Window Filter |
|---|---|---|---|---|
| **PubMed** | `"phrase"[tiab]` | `"Concept"[MeSH Terms]` | Degrades cleanly to `AND` | `YYYY:YYYY[dp]` |
| **Embase** | `"phrase":ti,ab` | `'concept'/exp` | `NEAR/n` | `[YYYY-YYYY]/py` |
| **Scopus** | `TITLE-ABS-KEY("phrase")` | `INDEXTERMS("concept")` | `W/n` | `PUBYEAR > Y0-1 AND PUBYEAR < Y1+1` |
| **Web of Science** | `TS=("phrase")` | Free-text `TS=` | `NEAR/n` | `PY=(YYYY-YYYY)` |
| **Cochrane / CENTRAL** | `"phrase":ti,ab,kw` | `"concept"[mh]` | `NEAR/n` | `PUBYEAR:YYYY-YYYY` |
| **arXiv** | `(ti:"phrase" OR abs:"phrase")` | Free-text `ti:`/`abs:` | Degrades cleanly to `AND` | `submittedDate:[YYYY01010000 TO YYYY12312359]` |
| **EuropePMC** | `TITLE_ABS:"phrase"` | `MESH:"concept"` | Degrades cleanly to `AND` | `PUB_YEAR:[YYYY TO YYYY]` |
| **Crossref** | `query.bibliographic="terms"` | Unqualified REST query | Degrades cleanly to space-joined terms | `&filter=from-pub-date:...,until-pub-date:...` |

## Syntax Incompatibility Checks

1. **Parenthesis & Quote Integrity**: Tracks nested parentheses outside quoted literals and validates escaped quotes (`\"`) so unbalanced strings (e.g., missing closing parenthesis) are flagged and repaired before emission.
2. **Foreign Operator Leak Detection**: Flags `[MeSH Terms]`/`[tiab]` in Crossref/Scopus/WoS/arXiv, `TITLE-ABS-KEY(`/`W/n` in PubMed/EuropePMC/Crossref, and `TS=`/`/exp` in non-native engines.
3. **Unparenthesized Mixed Operators**: Flags expressions mixing `AND` and `OR` without explicit grouping parentheses.
4. **Cross-Database Copy-Paste Audit**: Flags identical normalized query strings submitted verbatim to multiple distinct bibliographic databases.
