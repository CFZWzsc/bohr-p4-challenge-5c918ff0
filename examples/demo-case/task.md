# Illustrative Synthetic Task: Multi-Database Systematic Search on Perovskite-Silicon Tandem Encapsulation

Note: This directory is a synthetic offline demonstration fixture illustrating interface contracts and workflow mechanics; it is not an official competition benchmark case.

## Scope & Review Objectives
1. Audit recorded queries across PubMed, Scopus, and arXiv for foreign dialect operators, parenthesis balance, and quote escaping, then translate into balanced database-native Boolean syntax.
2. Deduplicate records deterministically across strong identifiers (DOI, PMID, arXiv) and normalized title/author/year fields while preserving cross-database year/journal conflicts.
3. Build a closed PRISMA 2020 flow ledger (identified, deduplicated, screened, excluded with structured reason codes, included) and compute denominator-clean pairwise database overlap.
4. Disclose Embase quota degradation and retracted records without fabricating missing exports or live API coverage.
