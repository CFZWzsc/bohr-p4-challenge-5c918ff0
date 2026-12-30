"""Multi-database Boolean query AST parser, validator, and dialect translator."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .models import QueryItem

ASSETS_DIR = Path(__file__).resolve().parents[2] / "assets"

TARGET_DIALECTS: tuple[str, ...] = (
    "PubMed",
    "Embase",
    "Scopus",
    "WebOfScience",
    "Cochrane",
    "arXiv",
    "Crossref",
    "EuropePMC",
)

DB_ALIAS_LOOKUP: dict[str, str] = {
    "pubmed": "PubMed",
    "medline": "PubMed",
    "ncbi": "PubMed",
    "embase": "Embase",
    "ovid": "Embase",
    "scopus": "Scopus",
    "wos": "WebOfScience",
    "webofscience": "WebOfScience",
    "web of science": "WebOfScience",
    "web_of_science": "WebOfScience",
    "clarivate": "WebOfScience",
    "cochrane": "Cochrane",
    "central": "Cochrane",
    "cochrane/central": "Cochrane",
    "cochrane_central": "Cochrane",
    "arxiv": "arXiv",
    "crossref": "Crossref",
    "europepmc": "EuropePMC",
    "epmc": "EuropePMC",
    "europe_pmc": "EuropePMC",
    "europe pmc": "EuropePMC",
    "publisher": "Publisher",
    "ieee": "Publisher",
    "springer": "Publisher",
    "elsevier": "Publisher",
    "nature": "Publisher",
    "acs": "Publisher",
    "wiley": "Publisher",
}


@dataclass(frozen=True, slots=True)
class TermNode:
    text: str
    quoted: bool = False
    is_mesh: bool = False
    field_hint: str = ""


@dataclass(frozen=True, slots=True)
class UnaryNotNode:
    child: ExprNode


@dataclass(frozen=True, slots=True)
class BinaryOpNode:
    op: str  # AND | OR | PROX
    left: ExprNode
    right: ExprNode
    distance: int = 0


ExprNode = TermNode | UnaryNotNode | BinaryOpNode


TOKEN_SPEC = re.compile(
    r"""
    (?P<LPAREN>\() |
    (?P<RPAREN>\)) |
    (?P<PROX>\b(?:NEAR|W|ADJ)/\d+\b) |
    (?P<BOOL>\b(?:AND|OR|NOT)\b) |
    (?P<QUOTED>"(?:\\.|[^"\\])*"(?:\[[^\]]+\]|:[a-z,]+|/exp)?) |
    (?P<PREFIX>\b(?:TITLE-ABS-KEY|TITLE-ABS|TITLE_ABS|INDEXTERMS|MESH|TITLE|ABS|KEY|ALL|AUTH|TS|TI|AB|AU|PY|PUB_YEAR|submittedDate|ti|abs)(?:\s*[:=]\s*|(?=\s*\())) |
    (?P<WORD>[^\s()"]+)
    """,
    re.VERBOSE | re.IGNORECASE,
)


def _extract_plain_terms(node: ExprNode) -> list[str]:
    terms: list[str] = []

    def _walk(cur: ExprNode) -> None:
        match cur:
            case TermNode(text=t):
                cleaned = re.sub(r"\s+", " ", t.replace('"', "").strip())
                if cleaned and cleaned.lower() not in {x.lower() for x in terms}:
                    terms.append(cleaned)
            case UnaryNotNode():
                return
            case BinaryOpNode(left=lhs, right=rhs):
                _walk(lhs)
                _walk(rhs)

    _walk(node)
    return terms


def _mark_mesh_recursive(node: ExprNode) -> ExprNode:
    match node:
        case TermNode(text=t, quoted=q, field_hint=fh):
            return TermNode(text=t, quoted=q, is_mesh=True, field_hint=fh or "MESH")
        case UnaryNotNode(child=sub):
            return UnaryNotNode(_mark_mesh_recursive(sub))
        case BinaryOpNode(op=op, left=lhs, right=rhs, distance=dist):
            return BinaryOpNode(op=op, left=_mark_mesh_recursive(lhs), right=_mark_mesh_recursive(rhs), distance=dist)
        case _:
            return node


def canonical_db_name(raw_name: str) -> str:
    cleaned = re.sub(r"\s+", " ", (raw_name or "").strip())
    low = cleaned.lower()
    if low in DB_ALIAS_LOOKUP:
        return DB_ALIAS_LOOKUP[low]
    for alias, canon in DB_ALIAS_LOOKUP.items():
        if alias in low:
            return canon
    return cleaned if cleaned else "LocalSnapshot"


def escape_query_phrase(raw: str) -> str:
    inner = raw.strip().strip('"').strip("'")
    inner = re.sub(r'\\+"', '"', inner)
    inner = inner.replace('"', '\\"')
    inner = re.sub(r"\s+", " ", inner).strip()
    return f'"{inner}"'


def check_balance_and_quotes(query_str: str) -> tuple[bool, bool, list[str]]:
    issues: list[str] = []
    depth = 0
    in_quote = False
    escaped = False
    for ch in query_str:
        if escaped:
            escaped = False
            continue
        if ch == "\\":
            escaped = True
            continue
        if ch == '"':
            in_quote = not in_quote
            continue
        if not in_quote:
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
                if depth < 0:
                    issues.append("unbalanced_closing_parenthesis")
                    depth = 0
    if depth != 0:
        issues.append(f"unbalanced_open_parentheses:{depth}")
    if in_quote:
        issues.append("unterminated_double_quote")
    return (depth == 0 and "unbalanced_closing_parenthesis" not in issues), (not in_quote), issues


def repair_balance(query_str: str) -> str:
    fixed = query_str.strip()
    in_quote = False
    escaped = False
    out_chars: list[str] = []
    depth = 0
    for ch in fixed:
        if escaped:
            out_chars.append(ch)
            escaped = False
            continue
        if ch == "\\":
            out_chars.append(ch)
            escaped = True
            continue
        if ch == '"':
            in_quote = not in_quote
            out_chars.append(ch)
            continue
        if not in_quote:
            if ch == "(":
                depth += 1
                out_chars.append(ch)
            elif ch == ")":
                if depth > 0:
                    depth -= 1
                    out_chars.append(ch)
            else:
                out_chars.append(ch)
        else:
            out_chars.append(ch)
    if in_quote:
        out_chars.append('"')
    if depth > 0:
        out_chars.append(")" * depth)
    return "".join(out_chars)


class _BoolParser:
    """Precedence-aware recursive-descent parser: NOT > PROX > AND > OR."""

    def __init__(self, tokens: list[tuple[str, str]]) -> None:
        self._toks = tokens
        self._pos = 0

    def _peek(self) -> tuple[str, str] | None:
        return self._toks[self._pos] if self._pos < len(self._toks) else None

    def _take(self) -> tuple[str, str]:
        tok = self._toks[self._pos]
        self._pos += 1
        return tok

    def parse(self) -> ExprNode | None:
        if not self._toks:
            return None
        node = self._parse_or()
        while self._peek() is not None:
            nxt = self._peek()
            if nxt and nxt[0] == "RPAREN":
                self._take()
                continue
            rhs = self._parse_or()
            if rhs is not None and node is not None:
                node = BinaryOpNode("AND", node, rhs)
            elif rhs is not None:
                node = rhs
            else:
                break
        return node

    def _parse_or(self) -> ExprNode | None:
        left = self._parse_and()
        while (tok := self._peek()) is not None and tok[0] == "BOOL" and tok[1].upper() == "OR":
            self._take()
            right = self._parse_and()
            if left is not None and right is not None:
                left = BinaryOpNode("OR", left, right)
            elif right is not None:
                left = right
        return left

    def _parse_and(self) -> ExprNode | None:
        left = self._parse_prox()
        while (tok := self._peek()) is not None:
            if tok[0] == "BOOL" and tok[1].upper() == "AND":
                self._take()
                right = self._parse_prox()
                if left is not None and right is not None:
                    left = BinaryOpNode("AND", left, right)
            elif tok[0] in ("LPAREN", "QUOTED", "WORD", "PREFIX") or (tok[0] == "BOOL" and tok[1].upper() == "NOT"):
                right = self._parse_prox()
                if left is not None and right is not None:
                    left = BinaryOpNode("AND", left, right)
                else:
                    break
            else:
                break
        return left

    def _parse_prox(self) -> ExprNode | None:
        left = self._parse_not()
        while (tok := self._peek()) is not None and tok[0] == "PROX":
            self._take()
            m_dist = re.search(r"/(\d+)", tok[1])
            dist = int(m_dist.group(1)) if m_dist else 3
            right = self._parse_not()
            if left is not None and right is not None:
                left = BinaryOpNode("PROX", left, right, distance=dist)
        return left

    def _parse_not(self) -> ExprNode | None:
        tok = self._peek()
        if tok is not None and tok[0] == "BOOL" and tok[1].upper() == "NOT":
            self._take()
            child = self._parse_not()
            return UnaryNotNode(child) if child is not None else None
        return self._parse_atom()

    def _parse_atom(self) -> ExprNode | None:
        tok = self._peek()
        if tok is None:
            return None
        kind, val = tok
        match kind:
            case "PREFIX":
                self._take()
                hint = val.strip().rstrip(":=").upper()
                sub = self._parse_atom()
                if sub is None:
                    return None
                if hint in ("MESH", "INDEXTERMS"):
                    return _mark_mesh_recursive(sub)
                if isinstance(sub, TermNode):
                    return TermNode(
                        text=sub.text,
                        quoted=sub.quoted,
                        is_mesh=sub.is_mesh,
                        field_hint=hint,
                    )
                return sub
            case "LPAREN":
                self._take()
                inner = self._parse_or()
                if (nxt := self._peek()) is not None and nxt[0] == "RPAREN":
                    self._take()
                return inner
            case "QUOTED" | "WORD":
                self._take()
                return _build_term_node(val)
            case _:
                self._take()
                return None


def _build_term_node(raw_tok: str) -> TermNode:
    is_mesh = False
    field_hint = ""
    body = raw_tok.strip()
    if re.search(r"\[MeSH Terms\]|\[mh\]|/exp$", body, re.IGNORECASE):
        is_mesh = True
        body = re.sub(r"(\[MeSH Terms\]|\[mh\]|/exp)$", "", body, flags=re.IGNORECASE)
    elif re.search(r"(\[tiab\]|\[tw\]|:ti,ab,kw|:ti,ab)$", body, re.IGNORECASE):
        field_hint = "TIAB"
        body = re.sub(r"(\[tiab\]|\[tw\]|:ti,ab,kw|:ti,ab)$", "", body, flags=re.IGNORECASE)
    quoted = body.startswith('"') and body.endswith('"') and len(body) >= 2
    cleaned = body[1:-1] if quoted else body
    cleaned = re.sub(r'\\+"', '"', cleaned).strip()
    return TermNode(text=cleaned, quoted=quoted or (" " in cleaned), is_mesh=is_mesh, field_hint=field_hint)


class DialectEngine:
    """Declarative Boolean AST auditor and multi-database translator."""

    def __init__(self) -> None:
        reg_path = ASSETS_DIR / "dialect_registry.json"
        if reg_path.is_file():
            self._registry: dict[str, Any] = json.loads(reg_path.read_text(encoding="utf-8"))
        else:
            self._registry = {"databases": {}}
        self._db_specs: dict[str, dict[str, Any]] = self._registry.get("databases", {})

    def _tokenize(self, query_str: str) -> list[tuple[str, str]]:
        # Strip explicit year range blocks so core Boolean facets translate cleanly
        stripped = re.sub(
            r"\b(?:AND\s+)?(?:PUB_YEAR|PY|PUBYEAR|submittedDate)\s*(?:>=|<=|>|<|[:=])\s*(?:\[[^\]]+\]|\([^)]+\)|\d{4}\s*[-–]\s*\d{4}|\d{4})",
            " ",
            query_str,
            flags=re.IGNORECASE,
        )
        return [(m.lastgroup or "WORD", m.group(0)) for m in TOKEN_SPEC.finditer(stripped)]

    def parse_ast(self, query_str: str) -> ExprNode | None:
        repaired = repair_balance(query_str)
        return _BoolParser(self._tokenize(repaired)).parse()

    def _extract_year_window(self, query_str: str) -> tuple[int, int] | None:
        patterns = (
            r"PUB_YEAR:\[(\d{4})\s+TO\s+(\d{4})\]",
            r"PY=\((\d{4})-(\d{4})\)",
            r"(\d{4}):(\d{4})\[dp\]",
            r"\[(\d{4})-(\d{4})\]/py",
            r"\b(19\d{2}|20\d{2})\s*[-–]\s*(19\d{2}|20\d{2})\b",
        )
        for pat in patterns:
            m = re.search(pat, query_str, re.IGNORECASE)
            if m:
                y1, y2 = int(m.group(1)), int(m.group(2))
                return (min(y1, y2), max(y1, y2))
        return None

    def render_node(self, node: ExprNode, target_db: str) -> str:
        match node:
            case TermNode(text=txt, quoted=is_q, is_mesh=mesh_flag):
                core = escape_query_phrase(txt) if (is_q or " " in txt) else txt
                match target_db:
                    case "PubMed":
                        tag = "[MeSH Terms]" if mesh_flag else "[tiab]"
                        return f"{core}{tag}"
                    case "Embase":
                        if mesh_flag:
                            return f"'{txt.lower()}'/exp"
                        return f"{core}:ti,ab"
                    case "Scopus":
                        fn = "INDEXTERMS" if mesh_flag else "TITLE-ABS-KEY"
                        return f"{fn}({core})"
                    case "WebOfScience":
                        return f"TS=({core})"
                    case "Cochrane":
                        if mesh_flag:
                            return f"[{txt} mh]" if not is_q else f"{core}[mh]"
                        return f"{core}:ti,ab,kw"
                    case "arXiv":
                        return f"(ti:{core} OR abs:{core})"
                    case "EuropePMC":
                        prefix = "MESH:" if mesh_flag else "TITLE_ABS:"
                        return f"{prefix}{core}"
                    case "Crossref":
                        return core
                    case _:
                        return core
            case UnaryNotNode(child=sub):
                rendered = self.render_node(sub, target_db)
                op = "AND NOT" if target_db in ("Scopus", "arXiv") else "NOT"
                return f"({op} {rendered})"
            case BinaryOpNode(op="PROX", left=lhs, right=rhs, distance=dist):
                l_txt = self.render_node(lhs, target_db)
                r_txt = self.render_node(rhs, target_db)
                n = max(1, dist)
                match target_db:
                    case "Scopus":
                        return f"({l_txt} W/{n} {r_txt})"
                    case "WebOfScience" | "Embase" | "Cochrane":
                        return f"({l_txt} NEAR/{n} {r_txt})"
                    case _:
                        return f"({l_txt} AND {r_txt})"
            case BinaryOpNode(op=op_kind, left=lhs, right=rhs):
                l_txt = self.render_node(lhs, target_db)
                r_txt = self.render_node(rhs, target_db)
                return f"({l_txt} {op_kind} {r_txt})"
            case _:
                return ""

    def translate_query(self, query_str: str, target_db: str) -> str:
        ast_node = self.parse_ast(query_str)
        if ast_node is None:
            fallback_terms = [w for w in re.findall(r"[A-Za-z0-9\u4e00-\u9fff-]{3,}", query_str)][:4]
            if not fallback_terms:
                return ""
            ast_node = TermNode(" ".join(fallback_terms), quoted=True)
        years = self._extract_year_window(query_str)
        if target_db == "Crossref":
            plain_terms = _extract_plain_terms(ast_node)
            joined = " ".join(plain_terms) if plain_terms else re.sub(r"\s+", " ", query_str).strip()
            body = f"query.bibliographic={escape_query_phrase(joined)}"
            if years is not None:
                y0, y1 = years
                body = f"{body}&filter=from-pub-date:{y0}-01-01,until-pub-date:{y1}-12-31"
            return repair_balance(body)
        body = self.render_node(ast_node, target_db)
        if years is not None:
            y0, y1 = years
            match target_db:
                case "PubMed":
                    body = f"({body}) AND ({y0}:{y1}[dp])"
                case "Embase":
                    body = f"({body}) AND ([{y0}-{y1}]/py)"
                case "Scopus":
                    body = f"({body}) AND (PUBYEAR > {y0 - 1} AND PUBYEAR < {y1 + 1})"
                case "WebOfScience":
                    body = f"({body}) AND (PY=({y0}-{y1}))"
                case "Cochrane":
                    body = f"({body}) AND (PUBYEAR:{y0}-{y1})"
                case "arXiv":
                    body = f"({body}) AND (submittedDate:[{y0}01010000 TO {y1}12312359])"
                case "EuropePMC":
                    body = f"({body}) AND (PUB_YEAR:[{y0} TO {y1}])"
        return repair_balance(body)

    def audit_queries(self, queries: list[QueryItem], topic_fallback: str = "") -> dict[str, Any]:
        audited_rows: list[dict[str, Any]] = []
        seen_strings: dict[str, list[str]] = {}
        for q in queries:
            norm_q = re.sub(r"\s+", " ", q.query_string.strip()).lower()
            seen_strings.setdefault(norm_q, []).append(canonical_db_name(q.database))

        for q in queries:
            if q.database == "InferredTemplate" or q.query_id == "Q-TEMPLATE-01":
                repaired_target = repair_balance(q.query_string)
                bal_ok, quote_ok, _ = check_balance_and_quotes(repaired_target)
                audited_rows.append(
                    {
                        "query_id": q.query_id,
                        "database": "InferredTemplate",
                        "iteration": q.iteration,
                        "hits": None,
                        "original_query": q.query_string,
                        "syntax_status": "template_not_executed",
                        "parentheses_balanced": bal_ok,
                        "quotes_valid": quote_ok,
                        "incompatibilities": [],
                        "remediated_query": repaired_target,
                        "remediated_balanced": bal_ok and quote_ok,
                        "source_file": q.source_file,
                    }
                )
                continue
            db = canonical_db_name(q.database)
            spec = self._db_specs.get(db, {})
            incompat: list[str] = []
            bal_ok, quote_ok, structural_issues = check_balance_and_quotes(q.query_string)
            incompat.extend(structural_issues)

            for bad_tok in spec.get("forbidden_foreign_tokens", []):
                if bad_tok.lower() in q.query_string.lower():
                    incompat.append(f"unsupported_syntax_for_{db}:{bad_tok}")

            if re.search(r"\bAND\b.*\bOR\b|\bOR\b.*\bAND\b", q.query_string) and "(" not in q.query_string:
                incompat.append("unparenthesized_mixed_boolean_precedence")

            norm_q = re.sub(r"\s+", " ", q.query_string.strip()).lower()
            shared_dbs = sorted(set(seen_strings.get(norm_q, [])))
            if len(shared_dbs) > 1:
                incompat.append(f"verbatim_copy_paste_across_databases:{','.join(shared_dbs)}")

            repaired_target = self.translate_query(q.query_string, db) if incompat else repair_balance(q.query_string)
            rep_bal, rep_quote, _ = check_balance_and_quotes(repaired_target)
            status_lbl = "incompatible" if incompat else "compatible"
            audited_rows.append(
                {
                    "query_id": q.query_id,
                    "database": db,
                    "iteration": q.iteration,
                    "hits": q.hits,
                    "original_query": q.query_string,
                    "syntax_status": status_lbl,
                    "parentheses_balanced": bal_ok,
                    "quotes_valid": quote_ok,
                    "incompatibilities": sorted(set(incompat)),
                    "remediated_query": repaired_target,
                    "remediated_balanced": rep_bal and rep_quote,
                    "source_file": q.source_file,
                }
            )

        seed_query = queries[0].query_string if queries else topic_fallback
        translations: dict[str, dict[str, Any]] = {}
        if seed_query.strip():
            for tgt in TARGET_DIALECTS:
                tr_q = self.translate_query(seed_query, tgt)
                t_bal, t_q, _ = check_balance_and_quotes(tr_q)
                translations[tgt] = {
                    "query": tr_q,
                    "parentheses_balanced": t_bal,
                    "quotes_valid": t_q,
                    "controlled_vocab": self._db_specs.get(tgt, {}).get("controlled_vocab_tag"),
                    "proximity_operator": self._db_specs.get(tgt, {}).get("proximity_syntax"),
                }

        incompatible_count = sum(1 for r in audited_rows if r["syntax_status"] == "incompatible")
        compatible_count = sum(1 for r in audited_rows if r["syntax_status"] == "compatible")
        return {
            "audited_queries": audited_rows,
            "dialect_translations": translations,
            "summary": {
                "total_queries_audited": len(audited_rows),
                "compatible_count": compatible_count,
                "incompatible_count": incompatible_count,
                "template_only_count": sum(1 for r in audited_rows if r["syntax_status"] == "template_not_executed"),
                "target_dialects_generated": list(translations.keys()),
                "all_translations_balanced": all(
                    v["parentheses_balanced"] and v["quotes_valid"] for v in translations.values()
                ),
            },
        }
