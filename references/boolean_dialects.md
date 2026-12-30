# Multi-Database Boolean Dialect Translation & Syntax Audit

Systematic literature searches require database-native Boolean queries rather than copy-pasting a single query string across heterogeneous engines. `scripts/litmesh/dialects.py` parses each recorded query into a precedence-ordered Boolean AST (`NOT > PROX > AND > OR`), checks parenthesis balance and double-quote escaping, flags foreign dialect tokens, and synthesizes balanced target queries.

## Dialect Capability Matrix

| Database | Title/Abstract Field | Controlled Vocabulary | Proximity Operator | Publication Window Filter |
|---|---|---|---|---|
| **PubMed** | `"phrase"[tiab]` | `"Concept"[MeSH Terms]` | Degrades safely to `AND` | `YYYY:YYYY[dp]` |
| **Embase** | `"phrase":ti,ab` | `'concept'/exp` | `NEAR/n` | `[YYYY-YYYY]/py` |
| **Scopus** | `TITLE-ABS-KEY("phrase")` | `INDEXTERMS("concept")` | `W/n` | `PUBYEAR > Y0-1 AND PUBYEAR < Y1+1` |
| **Web of Science** | `TS=("phrase")` | Free-text `TS=` | `NEAR/n` | `PY=(YYYY-YYYY)` |
| **Cochrane / CENTRAL** | `"phrase":ti,ab,kw` | `"concept"[mh]` | `NEAR/n` | `PUBYEAR:YYYY-YYYY` |
| **arXiv** | `(ti:"phrase" OR abs:"phrase")` | Free-text `ti:`/`abs:` | Degrades safely to `AND` | `submittedDate:[YYYY01010000 TO YYYY12312359]` |
| **EuropePMC** | `TITLE_ABS:"phrase"` | `MESH:"concept"` | Degrades safely to `AND` | `PUB_YEAR:[YYYY TO YYYY]` |
| **Crossref** | Unqualified phrase query | Unqualified phrase | Degrades safely to `AND` | `[filter:from-pub-date:...,until-pub-date:...]` |

## Syntax Incompatibility Checks

1. **Parenthesis & Quote Integrity**: Tracks nested parentheses outside quoted literals and verifies escaped quotes (`\"`) so malformed strings are flagged and repaired before emission.
2. **Foreign Operator Leak Detection**: Flags `[MeSH Terms]` or `[tiab]` pasted into Crossref/Scopus/WoS/arXiv, `TITLE-ABS-KEY(` or `W/n` pasted into PubMed/EuropePMC/Crossref, and `TS=` or `/exp` pasted into non-native engines.
3. **Unparenthesized Mixed Operators**: Flags expressions mixing `AND` and `OR` without explicit grouping parentheses.
4. **Cross-Database Copy-Paste Audit**: Flags identical normalized query strings submitted verbatim to multiple distinct bibliographic platforms.
