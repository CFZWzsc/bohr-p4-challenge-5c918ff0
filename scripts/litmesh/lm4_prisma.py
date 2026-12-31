"""Deterministic union-find deduplication, PRISMA 2020 flow accounting, and overlap metrics."""

from __future__ import annotations

import itertools
import re
import unicodedata
from collections import Counter, defaultdict
from typing import Any

from .lm4_types import CaseContext, ExclusionCode, FieldState, MatchTier, RawRecord

AUTHORITY_ORDER: dict[str, int] = {
    "Publisher": 1,
    "PubMed": 2,
    "EuropePMC": 2,
    "Cochrane": 2,
    "Embase": 3,
    "Scopus": 3,
    "WebOfScience": 3,
    "Crossref": 5,
    "arXiv": 6,
    "LocalSnapshot": 7,
}

CONTRAST_ANTONYM_PAIRS: tuple[tuple[str, str], ...] = (
    ("anode", "cathode"),
    ("acidic", "alkaline"),
    ("in vitro", "in vivo"),
    ("part i", "part ii"),
    ("part 1", "part 2"),
    ("2d", "3d"),
    ("lead", "tin"),
    ("iron", "cobalt"),
    ("gold", "silver"),
    ("co2", "co"),
    ("ordered", "disordered"),
    ("amorphous", "crystalline"),
    ("aqueous", "nonaqueous"),
    ("sulfide", "oxide"),
    ("dry", "wet"),
)

JOURNAL_ABBREV_CANON: dict[str, str] = {
    "nat energy": "nature energy",
    "nat mater": "nature materials",
    "nat commun": "nature communications",
    "j am chem soc": "journal of the american chemical society",
    "jacs": "journal of the american chemical society",
    "adv mater": "advanced materials",
    "adv energy mater": "advanced energy materials",
    "adv funct mater": "advanced functional materials",
    "energy environ sci": "energy & environmental science",
    "energy storage mater": "energy storage materials",
    "acs energy lett": "acs energy letters",
    "chem mater": "chemistry of materials",
    "j power sources": "journal of power sources",
    "angew chem int ed": "angewandte chemie international edition",
}


META_TASK_STOPWORDS: set[str] = {
    "the", "and", "for", "with", "from", "that", "this", "into", "over", "under", "without", "all",
    "audit", "deduplicate", "deduplication", "federated", "multi", "database", "databases",
    "snapshot", "snapshots", "offline", "local", "records", "record", "query", "queries",
    "syntax", "translation", "translate", "overlap", "jaccard", "prisma", "coverage", "gaps",
    "missing", "doi", "dois", "borderline", "study", "studies", "unique", "scientific", "raw",
    "crossref", "europepmc", "publisher", "scopus", "webofscience", "pubmed", "embase",
    "cochrane", "arxiv", "reference", "graph", "rate", "limit", "http", "429", "retracted",
    "independent", "execute", "deliver", "outputs", "required", "fabricating", "disclosure",
    "disclose", "retrieval", "search", "merge", "merging", "field", "fields", "provenance",
    "conflict", "conflicts", "metrics", "exact", "pairwise", "retained", "pointers", "full",
    "texts", "logs", "log", "organizer", "build", "ledger", "illustrative", "synthetic", "example",
}


class DisjointSet:
    """Deterministic Union-Find with path compression and smallest-index root preference."""

    def __init__(self, size: int) -> None:
        self._parent = list(range(size))

    def find(self, idx: int) -> int:
        root = idx
        while self._parent[root] != root:
            root = self._parent[root]
        while self._parent[idx] != root:
            nxt = self._parent[idx]
            self._parent[idx] = root
            idx = nxt
        return root

    def union(self, a: int, b: int) -> bool:
        ra, rb = self.find(a), self.find(b)
        if ra == rb:
            return False
        if ra < rb:
            self._parent[rb] = ra
        else:
            self._parent[ra] = rb
        return True

    def clusters(self) -> dict[int, list[int]]:
        groups: dict[int, list[int]] = defaultdict(list)
        for i in range(len(self._parent)):
            groups[self.find(i)].append(i)
        return dict(sorted(groups.items()))


def normalize_title(title: str) -> str:
    s = unicodedata.normalize("NFKC", title or "").lower()
    s = re.sub(r"[^a-z0-9\u4e00-\u9fff]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def title_token_dice(t1: str, t2: str) -> float:
    a = set(normalize_title(t1).split())
    b = set(normalize_title(t2).split())
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    return (2.0 * len(a & b)) / (len(a) + len(b))


def extract_first_surname(authors: list[str]) -> str:
    if not authors:
        return ""
    first = unicodedata.normalize("NFKC", authors[0]).strip()
    if "," in first:
        return re.sub(r"[^a-z\u4e00-\u9fff]", "", first.split(",", 1)[0].lower())
    parts = [p for p in re.split(r"\s+", first) if p]
    if not parts:
        return ""
    if len(parts) >= 2 and len(re.sub(r"[^A-Za-z]", "", parts[-1])) <= 2 and parts[-1].isupper():
        return re.sub(r"[^a-z\u4e00-\u9fff]", "", parts[0].lower())
    return re.sub(r"[^a-z\u4e00-\u9fff]", "", parts[-1].lower())


def canonical_journal(name: str) -> str:
    norm = re.sub(r"[^a-z0-9&\u4e00-\u9fff]+", " ", unicodedata.normalize("NFKC", name or "").lower()).strip()
    return JOURNAL_ABBREV_CANON.get(norm, norm)


def is_preprint_record(rec: RawRecord) -> bool:
    if rec.database == "arXiv" or rec.doc_type == "preprint":
        return True
    if rec.journal.strip().lower() == "arxiv":
        return True
    if rec.arxiv_id and not rec.doi:
        return True
    return any(p in rec.doi for p in ("10.48550/arxiv", "10.1101/", "10.26434/chemrxiv"))


def has_scientific_contrast(t1: str, t2: str) -> str:
    n1 = f" {normalize_title(t1)} "
    n2 = f" {normalize_title(t2)} "
    for left_kw, right_kw in CONTRAST_ANTONYM_PAIRS:
        l_in_1, r_in_1 = f" {left_kw} " in n1, f" {right_kw} " in n1
        l_in_2, r_in_2 = f" {left_kw} " in n2, f" {right_kw} " in n2
        if (l_in_1 and r_in_2 and not r_in_1 and not l_in_2) or (r_in_1 and l_in_2 and not l_in_1 and not r_in_2):
            return f"{left_kw}_vs_{right_kw}"
    return ""


def _cluster_has_distinct_published_doi(dsu: DisjointSet, recs: list[RawRecord], i: int, j: int) -> bool:
    ri, rj = dsu.find(i), dsu.find(j)
    dois_i = {recs[k].doi for k in range(len(recs)) if dsu.find(k) == ri and recs[k].doi and not is_preprint_record(recs[k])}
    dois_j = {recs[k].doi for k in range(len(recs)) if dsu.find(k) == rj and recs[k].doi and not is_preprint_record(recs[k])}
    return bool(dois_i and dois_j and dois_i.isdisjoint(dois_j))


class PrismaEngine:
    """Executes union-find deduplication, non-preprint precedence merging, PRISMA 2020 flow, and coverage accounting."""

    def reconcile(self, ctx: CaseContext) -> dict[str, Any]:
        recs = ctx.raw_records
        n = len(recs)
        dsu = DisjointSet(n)
        merge_edges: list[dict[str, Any]] = []
        arbitration_queue: list[dict[str, Any]] = []
        seen_arb_pairs: set[tuple[str, str]] = set()

        def _queue_arbitration(entry: dict[str, Any]) -> None:
            p = entry.get("pair") or []
            if len(p) == 2:
                pk = (min(p[0], p[1]), max(p[0], p[1]))
                if pk in seen_arb_pairs:
                    return
                seen_arb_pairs.add(pk)
            arbitration_queue.append(entry)

        # Tier 1: Exact strong identifiers (DOI, PMID, PMCID, arXiv) with title-sanity barrier
        id_buckets: list[tuple[str, MatchTier, dict[str, list[int]]]] = [
            ("doi", MatchTier.EXACT_DOI, defaultdict(list)),
            ("pmid", MatchTier.EXACT_PMID, defaultdict(list)),
            ("pmcid", MatchTier.EXACT_PMCID, defaultdict(list)),
            ("arxiv_id", MatchTier.EXACT_ARXIV, defaultdict(list)),
        ]
        for idx, rec in enumerate(recs):
            if rec.doi:
                id_buckets[0][2][rec.doi].append(idx)
            if rec.pmid:
                id_buckets[1][2][rec.pmid].append(idx)
            if rec.pmcid:
                id_buckets[2][2][rec.pmcid].append(idx)
            if rec.arxiv_id:
                id_buckets[3][2][rec.arxiv_id].append(idx)

        for field_key, tier, bucket in id_buckets:
            for id_val, indices in sorted(bucket.items()):
                if len(indices) < 2:
                    continue
                anchor = indices[0]
                for other in indices[1:]:
                    sim = title_token_dice(recs[anchor].title, recs[other].title)
                    if recs[anchor].title and recs[other].title and sim < 0.40:
                        _queue_arbitration(
                            {
                                "pair": [recs[anchor].raw_id, recs[other].raw_id],
                                "reason": f"identifier_conflict_{field_key}_low_title_similarity",
                                "identifier": id_val,
                                "title_similarity": round(sim, 3),
                                "titles": [recs[anchor].title[:100], recs[other].title[:100]],
                                "resolution_needed": "manual_verification_before_merge",
                            }
                        )
                        continue
                    if _cluster_has_distinct_published_doi(dsu, recs, anchor, other):
                        _queue_arbitration(
                            {
                                "pair": [recs[anchor].raw_id, recs[other].raw_id],
                                "reason": "distinct_published_dois_blocked_transitive_merge",
                                "title_similarity": round(sim, 3),
                                "titles": [recs[anchor].title[:100], recs[other].title[:100]],
                                "resolution_needed": "verify_distinct_publications",
                            }
                        )
                        continue
                    if dsu.union(anchor, other):
                        merge_edges.append(
                            {
                                "left": recs[anchor].raw_id,
                                "right": recs[other].raw_id,
                                "tier": tier.value,
                                "confidence": 1.0,
                                "basis": f"{field_key}={id_val}",
                            }
                        )

        # Tier 2 & 3: Preprint-to-published & fuzzy bibliographic matching + borderline/contrast arbitration
        for i, j in itertools.combinations(range(n), 2):
            if dsu.find(i) == dsu.find(j):
                continue
            ri, rj = recs[i], recs[j]
            if not (ri.title and rj.title):
                continue
            sim = title_token_dice(ri.title, rj.title)
            if sim < 0.58:
                continue

            contrast = has_scientific_contrast(ri.title, rj.title)
            if contrast:
                _queue_arbitration(
                    {
                        "pair": [ri.raw_id, rj.raw_id],
                        "reason": f"scientific_contrast_barrier:{contrast}",
                        "title_similarity": round(sim, 3),
                        "titles": [ri.title[:100], rj.title[:100]],
                        "databases": [ri.database, rj.database],
                        "resolution_needed": "keep_separate_unless_confirmed_same_study",
                    }
                )
                continue

            if _cluster_has_distinct_published_doi(dsu, recs, i, j):
                if sim >= 0.72:
                    _queue_arbitration(
                        {
                            "pair": [ri.raw_id, rj.raw_id],
                            "reason": "distinct_published_dois_similar_title",
                            "title_similarity": round(sim, 3),
                            "titles": [ri.title[:100], rj.title[:100]],
                            "databases": [ri.database, rj.database],
                            "resolution_needed": "verify_companion_or_follow_up_study",
                        }
                    )
                continue

            s_i, s_j = extract_first_surname(ri.authors), extract_first_surname(rj.authors)
            author_ok = (not s_i) or (not s_j) or (s_i == s_j)
            year_diff = abs(ri.year - rj.year) if (ri.year and rj.year) else 0
            one_preprint = is_preprint_record(ri) != is_preprint_record(rj)

            if one_preprint and sim >= 0.88 and author_ok and year_diff <= 2:
                if dsu.union(i, j):
                    merge_edges.append(
                        {
                            "left": ri.raw_id,
                            "right": rj.raw_id,
                            "tier": MatchTier.PREPRINT_PUBLISHED.value,
                            "confidence": round(min(0.98, sim), 3),
                            "basis": f"preprint_published_title_dice={sim:.3f}",
                        }
                    )
            elif sim >= 0.86 and author_ok and year_diff <= 1:
                if dsu.union(i, j):
                    merge_edges.append(
                        {
                            "left": ri.raw_id,
                            "right": rj.raw_id,
                            "tier": MatchTier.FUZZY_BIBLIO.value,
                            "confidence": round(min(0.96, sim), 3),
                            "basis": f"title_dice={sim:.3f},year_diff={year_diff}",
                        }
                    )
            elif sim >= 0.62:
                _queue_arbitration(
                    {
                        "pair": [ri.raw_id, rj.raw_id],
                        "reason": "gray_zone_fuzzy_match",
                        "title_similarity": round(sim, 3),
                        "year_diff": year_diff,
                        "author_match": author_ok,
                        "titles": [ri.title[:100], rj.title[:100]],
                        "databases": [ri.database, rj.database],
                        "resolution_needed": "human_screening_adjudication",
                    }
                )

        clusters = dsu.clusters()
        edge_lookup: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for me in merge_edges:
            edge_lookup[me["left"]].append(me)
            edge_lookup[me["right"]].append(me)

        in_degree: Counter[str] = Counter()
        out_degree: Counter[str] = Counter()
        for edge in ctx.ref_edges:
            out_degree[edge.citing.lower()] += 1
            in_degree[edge.cited.lower()] += 1

        topic_raw_terms = set(re.findall(r"[a-z0-9\u4e00-\u9fff]{3,}", ctx.topic_title.lower())) - META_TASK_STOPWORDS
        instr_raw_terms = set(re.findall(r"[a-z0-9\u4e00-\u9fff]{3,}", ctx.task_instruction.lower())) - META_TASK_STOPWORDS
        task_terms = topic_raw_terms if len(topic_raw_terms) >= 3 else (topic_raw_terms | instr_raw_terms)
        raw_candidates: list[dict[str, Any]] = []
        intra_db_dups = 0
        cross_db_dups = 0

        for cluster_idx, member_indices in enumerate(clusters.values(), start=1):
            members = [recs[k] for k in member_indices]
            # Published journal records ALWAYS take field precedence over preprints regardless of source file
            members.sort(key=lambda r: (1 if is_preprint_record(r) else 0, AUTHORITY_ORDER.get(r.database, 9), r.raw_id))

            db_counts_in_cluster = Counter(m.database for m in members)
            c_intra = sum(cnt - 1 for cnt in db_counts_in_cluster.values() if cnt > 1)
            c_cross = max(0, len(db_counts_in_cluster) - 1)
            intra_db_dups += c_intra
            cross_db_dups += c_cross

            merged = self._merge_cluster(cluster_idx, members, edge_lookup, in_degree, task_terms)
            raw_candidates.append(merged)

        raw_candidates.sort(
            key=lambda c: (
                1 if c["retracted_flag"] else 0,
                -float(c["relevance_score"]),
                -len(c["sources_found_in"]),
                -int(c["local_citation_in_degree"]),
                -(int(c["year"]) if isinstance(c["year"], int) else 0),
                c["canonical_id"],
            )
        )
        for rank_idx, cand in enumerate(raw_candidates, start=1):
            cand["rank"] = rank_idx
            cand["canonical_id"] = f"LIT-{rank_idx:03d}"

        excl_counter: Counter[str] = Counter()
        included_count = 0
        excluded_screening_count = 0
        for cand in raw_candidates:
            if cand["retracted_flag"]:
                cand["prisma_disposition"] = "excluded"
                cand["exclusion_code"] = ExclusionCode.RETRACTED.value
                cand["exclusion_rationale"] = "Explicit retraction or withdrawal notice in source metadata"
                excl_counter[ExclusionCode.RETRACTED.value] += 1
                excluded_screening_count += 1
            elif cand["title"] == FieldState.NOT_REPORTED.value:
                cand["prisma_disposition"] = "excluded"
                cand["exclusion_code"] = ExclusionCode.UNRESOLVABLE_META.value
                cand["exclusion_rationale"] = "Missing title prevents bibliographic verification"
                excl_counter[ExclusionCode.UNRESOLVABLE_META.value] += 1
                excluded_screening_count += 1
            else:
                cand["prisma_disposition"] = "included"
                cand["exclusion_code"] = ""
                cand["exclusion_rationale"] = ""
                included_count += 1

        duplicates_total = n - len(raw_candidates)
        assert duplicates_total == intra_db_dups + cross_db_dups

        excluded_dbs = sorted({ev.database for ev in ctx.db_events if ev.excluded_from_overlap})
        active_dbs = sorted({r.database for r in recs} - set(excluded_dbs))
        per_db_stats: dict[str, dict[str, Any]] = {}
        db_to_cids: dict[str, set[str]] = {db: set() for db in active_dbs}

        for db in active_dbs:
            db_recs = [r for r in recs if r.database == db]
            cids = {c["canonical_id"] for c in raw_candidates if db in c["sources_found_in"]}
            db_to_cids[db] = cids
            uniq_only = sum(1 for c in raw_candidates if c["sources_found_in"] == [db])
            no_doi = sum(1 for r in db_recs if not r.doi)
            no_abs = sum(1 for r in db_recs if not r.abstract)
            per_db_stats[db] = {
                "raw_records": len(db_recs),
                "canonical_records": len(cids),
                "unique_only_records": uniq_only,
                "missing_doi_count": no_doi,
                "missing_doi_rate": round(no_doi / len(db_recs), 4) if db_recs else 0.0,
                "missing_abstract_count": no_abs,
                "missing_abstract_rate": round(no_abs / len(db_recs), 4) if db_recs else 0.0,
                "local_recall_share": round(len(cids) / len(raw_candidates), 4) if raw_candidates else 0.0,
            }

        pairwise_matrix: list[dict[str, Any]] = []
        for db_a, db_b in itertools.combinations(active_dbs, 2):
            sa, sb = db_to_cids[db_a], db_to_cids[db_b]
            inter = len(sa & sb)
            union = len(sa | sb)
            min_sz = min(len(sa), len(sb))
            chapman = round(((len(sa) + 1) * (len(sb) + 1) / (inter + 1)) - 1, 2) if (sa and sb) else 0.0
            pairwise_matrix.append(
                {
                    "db_a": db_a,
                    "db_b": db_b,
                    "shared_records": inter,
                    "union_records": union,
                    "jaccard_index": round(inter / union, 4) if union else 0.0,
                    "overlap_coefficient": round(inter / min_sz, 4) if min_sz else 0.0,
                    "conditional_local_chapman_est": chapman,
                }
            )

        corpus_dois = {c["doi"].lower(): c["canonical_id"] for c in raw_candidates if c["doi"] not in ("", FieldState.NOT_REPORTED.value)}
        intra_edges: list[dict[str, str]] = []
        external_pointers: list[dict[str, Any]] = []
        ext_cited_counts: Counter[str] = Counter()
        for edge in ctx.ref_edges:
            if edge.cited.lower() not in corpus_dois:
                ext_cited_counts[edge.cited.lower()] += 1
        for edge in ctx.ref_edges:
            src_cid = corpus_dois.get(edge.citing.lower(), "")
            tgt_cid = corpus_dois.get(edge.cited.lower(), "")
            if src_cid and tgt_cid:
                intra_edges.append({"citing_id": src_cid, "cited_id": tgt_cid, "citing_doi": edge.citing, "cited_doi": edge.cited})
            else:
                external_pointers.append(
                    {
                        "citing": edge.citing,
                        "citing_id": src_cid or "external",
                        "cited": edge.cited,
                        "local_cited_by_count": ext_cited_counts.get(edge.cited.lower(), 1),
                        "status": "local_graph_pointer_only_fulltext_not_provided",
                    }
                )

        prisma_flow = {
            "identified_total": n,
            "identified_by_database": {db: sum(1 for r in recs if r.database == db) for db in sorted({r.database for r in recs})},
            "duplicates_removed_total": duplicates_total,
            "intra_db_duplicates": intra_db_dups,
            "cross_db_duplicates": cross_db_dups,
            "records_screened": len(raw_candidates),
            "records_excluded_screening": excluded_screening_count,
            "exclusion_reason_breakdown": dict(sorted(excl_counter.items())),
            "reports_assessed_eligibility": included_count,
            "studies_included": included_count,
            "arithmetic_closed": (n == duplicates_total + len(raw_candidates))
            and (len(raw_candidates) == excluded_screening_count + included_count),
        }

        overlap_summary = {
            "total_raw_records": n,
            "canonical_unique_records": len(raw_candidates),
            "duplicates_removed": duplicates_total,
            "intra_db_duplicates": intra_db_dups,
            "cross_db_duplicates": cross_db_dups,
            "dedup_rate": round(duplicates_total / n, 4) if n else 0.0,
            "active_databases": active_dbs,
            "excluded_from_overlap_denominator": excluded_dbs,
            "per_database": per_db_stats,
            "pairwise_overlap": pairwise_matrix,
            "scope_note": "local_snapshot_conditional_only_no_global_coverage_claim",
        }

        all_conflicts = [
            {"canonical_id": c["canonical_id"], "conflicts": c["field_conflicts"]}
            for c in raw_candidates
            if c["field_conflicts"]
        ]

        return {
            "candidates": raw_candidates,
            "prisma_flow": prisma_flow,
            "overlap_summary": overlap_summary,
            "merge_edges": merge_edges,
            "manual_arbitration_queue": arbitration_queue,
            "field_conflicts_summary": all_conflicts,
            "reference_graph": {
                "total_local_edges": len(ctx.ref_edges),
                "intra_corpus_edges": intra_edges,
                "external_snowball_pointers": external_pointers,
                "scope_note": "retained_local_reference_graph_only",
            },
        }

    def _merge_cluster(
        self,
        cluster_idx: int,
        members: list[RawRecord],
        edge_lookup: dict[str, list[dict[str, Any]]],
        in_degree: Counter[str],
        task_terms: set[str],
    ) -> dict[str, Any]:
        provenance: dict[str, str] = {}
        conflicts: list[dict[str, Any]] = []

        title = FieldState.NOT_REPORTED.value
        for m in members:
            if m.title:
                title = m.title
                provenance["title"] = m.database
                break

        authors: list[str] = []
        best_auth_src = ""
        for m in members:
            if len(m.authors) > len(authors):
                authors = list(m.authors)
                best_auth_src = m.database
        if best_auth_src:
            provenance["authors"] = best_auth_src

        years_by_db: dict[str, int] = {}
        for m in members:
            if m.year is not None and m.database not in years_by_db:
                years_by_db[m.database] = m.year
        chosen_year: int | str = FieldState.NOT_REPORTED.value
        if years_by_db:
            first_db = next(iter(years_by_db))
            chosen_year = years_by_db[first_db]
            provenance["year"] = first_db
            if len(set(years_by_db.values())) > 1:
                conflicts.append(
                    {
                        "field": "year",
                        "state": FieldState.CONFLICT.value,
                        "values_by_db": years_by_db,
                        "selected": chosen_year,
                    }
                )

        journals_by_db: dict[str, str] = {}
        for m in members:
            if m.journal and m.database not in journals_by_db:
                journals_by_db[m.database] = m.journal
        chosen_journal = FieldState.NOT_REPORTED.value
        if journals_by_db:
            non_preprint_jdbs = [(m.database, m.journal) for m in members if m.journal and not is_preprint_record(m)]
            if non_preprint_jdbs:
                first_jdb, chosen_journal = non_preprint_jdbs[0]
            else:
                first_jdb = next(iter(journals_by_db))
                chosen_journal = journals_by_db[first_jdb]
            provenance["journal"] = first_jdb
            canon_vals = {canonical_journal(v) for v in journals_by_db.values() if "arxiv" not in v.lower()}
            if len(canon_vals) > 1:
                conflicts.append(
                    {
                        "field": "journal",
                        "state": FieldState.CONFLICT.value,
                        "values_by_db": journals_by_db,
                        "selected": chosen_journal,
                    }
                )

        pub_dois = [m.doi for m in members if m.doi and not is_preprint_record(m)]
        all_dois = sorted({m.doi for m in members if m.doi})
        doi = pub_dois[0] if pub_dois else (all_dois[0] if all_dois else FieldState.NOT_REPORTED.value)
        if doi != FieldState.NOT_REPORTED.value:
            for m in members:
                if m.doi == doi:
                    provenance["doi"] = m.database
                    break
        doi_aliases = [d for d in all_dois if d != doi]
        if len(all_dois) > 1:
            conflicts.append(
                {
                    "field": "doi",
                    "state": FieldState.CONFLICT.value,
                    "values_by_db": {m.database: m.doi for m in members if m.doi},
                    "selected": doi,
                    "aliases_preserved": doi_aliases,
                }
            )

        pmid = next((m.pmid for m in members if m.pmid), "")
        pmcid = next((m.pmcid for m in members if m.pmcid), "")
        arxiv_id = next((m.arxiv_id for m in members if m.arxiv_id), "")
        if pmid:
            provenance["pmid"] = next(m.database for m in members if m.pmid == pmid)
        if arxiv_id:
            provenance["arxiv_id"] = next(m.database for m in members if m.arxiv_id == arxiv_id)

        abstract = ""
        abs_src = ""
        for m in members:
            if len(m.abstract) > len(abstract):
                abstract = m.abstract
                abs_src = m.database
        if abs_src:
            provenance["abstract"] = abs_src

        retracted_flag = any(m.retracted for m in members)
        sources_found = sorted({m.database for m in members})
        raw_ids = [m.raw_id for m in members]
        source_locs = [f"{m.database}:{m.source_file}#{m.locator}" for m in members]

        member_edges = [e for rid in raw_ids for e in edge_lookup.get(rid, []) if e["left"] in raw_ids and e["right"] in raw_ids]
        if len(members) == 1:
            merge_basis = MatchTier.SINGLETON.value
            merge_conf = 1.0
        elif member_edges:
            merge_basis = member_edges[0]["tier"]
            merge_conf = min(float(e["confidence"]) for e in member_edges)
        else:
            merge_basis = MatchTier.FUZZY_BIBLIO.value
            merge_conf = 0.9

        title_toks = set(normalize_title(title).split()) if title != FieldState.NOT_REPORTED.value else set()
        abs_toks = set(normalize_title(abstract).split()) if abstract else set()
        t_hits = len(title_toks & task_terms)
        a_hits = len(abs_toks & task_terms)
        denom = max(1, min(len(task_terms), 12))
        raw_rel = (1.0 * t_hits + 2.2 * a_hits) / (3.2 * denom)
        if not abs_toks and t_hits > 0:
            raw_rel *= 0.75
        doc_type = members[0].doc_type
        cit_deg = in_degree.get(doi.lower(), 0) if doi != FieldState.NOT_REPORTED.value else 0
        type_mult = 0.05 if retracted_flag else (0.90 if doc_type == "preprint" else (0.65 if "review" in doc_type else 1.0))
        doi_bonus = 0.05 if (doi != FieldState.NOT_REPORTED.value and not retracted_flag) else 0.0
        cit_bonus = 0.06 * min(cit_deg, 4) if not retracted_flag else 0.0
        db_bonus = (0.12 * len(sources_found)) if not retracted_flag else 0.02
        rel_score = round(min(1.0, raw_rel * type_mult + db_bonus + doi_bonus + cit_bonus), 4)

        return {
            "canonical_id": f"LIT-{cluster_idx:03d}",
            "rank": cluster_idx,
            "title": title,
            "authors": authors,
            "year": chosen_year,
            "journal": chosen_journal,
            "doi": doi,
            "doi_aliases": doi_aliases,
            "pmid": pmid or FieldState.NOT_REPORTED.value,
            "pmcid": pmcid or FieldState.NOT_REPORTED.value,
            "arxiv_id": arxiv_id or FieldState.NOT_REPORTED.value,
            "abstract_available": bool(abstract),
            "abstract_full": abstract if abstract else FieldState.NOT_REPORTED.value,
            "abstract_preview": abstract[:240] if abstract else FieldState.NOT_REPORTED.value,
            "doc_type": doc_type,
            "sources_found_in": sources_found,
            "raw_record_ids": raw_ids,
            "source_locators": source_locs,
            "field_provenance": provenance,
            "field_conflicts": conflicts,
            "merge_basis": merge_basis,
            "merge_confidence": merge_conf,
            "retracted_flag": retracted_flag,
            "local_citation_in_degree": cit_deg,
            "relevance_score": rel_score,
            "relevance_tier": "excluded_retracted" if retracted_flag else ("high" if rel_score >= 0.45 else ("medium" if rel_score >= 0.25 else "low")),
            "prisma_disposition": "included",
            "exclusion_code": "",
            "exclusion_rationale": "",
        }
