"""Hybrid search over the leaf chunks: the ALIP v2 retrieval design (retrieval/search.py, context.py).

  1. the case is mandatory: there is no cross-case search, and the case filter is applied in SQL;
  2. hard filters (book, report, segment code) are applied BEFORE scoring;
  3. dense search: pgvector cosine over leaf vectors (HNSW index), top `candidates`;
  4. keyword search: BM25 (k1 = 1.2, b = 0.75) over chunk_term, top `candidates`;
  5. fusion: reciprocal rank fusion, score += 1 / (60 + rank), dense and keyword weighted equally;
  6. exact boost: +1.0 for a leaf that contains a quoted phrase, a number/year reference or a long number
     taken from the question, so an exact identifier always outranks a merely similar text;
  7. keep the top `keep` leaves; each hit can bring its section (parent expansion).

Every hit returns the words and its citation built from the leaf's OWN book and FILE page:
(file name, p. N). The score parts are returned too, because the screen must always show why a semantic
hit was returned (architecture 18.3). Text from the papers is data: nothing here executes or obeys it.
"""

from __future__ import annotations

import math
import re
from typing import Any

from sqlalchemy import Connection

from app.db.session import rows, vector_literal
from app.domain.text import keyword_tokens, norm_for_compare
from app.rag.embeddings import get_embedder

RRF_K, CANDIDATES, KEEP, EXACT_BOOST = 60, 50, 12, 1.0
K1, B = 1.2, 0.75
SHORT_SECTION_TOKENS = 3000

_CURRENT = "EXISTS (SELECT 1 FROM chunk_version v WHERE v.book_id = c.book_id AND v.current_version = c.ingest_version)"


def _filters(f: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    sql, params = "", {}
    for key, column in (("book_id", "c.book_id"), ("charge_sheet_id", "c.charge_sheet_id"), ("segment_code", "c.segment_code")):
        if f.get(key) is not None:
            sql += f" AND {column} = :f_{key}"
            params[f"f_{key}"] = f[key]
    return sql, params


def exact_terms(question: str) -> list[str]:
    """Things in the question that must match literally: "quoted phrases", 116/02-style references, long numbers."""
    q = norm_for_compare(question)
    terms = [m.strip() for m in re.findall(r'["“]([^"”]{3,80})["”]', question)]
    terms += re.findall(r"\b[0-9]{1,5}/[0-9]{2,4}\b", q)
    terms += re.findall(r"\b[0-9]{4,}\b", q)
    return list(dict.fromkeys(norm_for_compare(t) for t in terms if t.strip()))


def search(conn: Connection, case_id: int, question: str, mode: str = "hybrid", filters: dict[str, Any] | None = None,
           keep: int = KEEP) -> dict[str, Any]:
    fsql, fparams = _filters(filters or {})
    base = {"case": case_id, **fparams}
    embedder = get_embedder()
    scores: dict[str, dict[str, Any]] = {}

    def note(chunk_id: str, part: str, rank: int, raw: float) -> None:
        entry = scores.setdefault(chunk_id, {"fused": 0.0, "parts": {}})
        entry["fused"] += 1.0 / (RRF_K + rank)
        entry["parts"][part] = {"rank": rank, "score": round(raw, 4)}

    if mode in ("hybrid", "semantic"):
        dense = rows(conn, f"""
            SELECT c.chunk_id, 1 - (c.embedding <=> CAST(:vec AS vector)) AS score FROM chunk c
            WHERE c.case_id = :case AND c.level = 3 AND c.embedding IS NOT NULL AND c.embedder = :emb AND {_CURRENT}{fsql}
            ORDER BY c.embedding <=> CAST(:vec AS vector) LIMIT :lim""",
                     {**base, "vec": vector_literal(embedder.embed(question)), "emb": embedder.name, "lim": CANDIDATES})
        for rank, r in enumerate(dense, start=1):
            note(r["chunk_id"], "dense", rank, float(r["score"]))

    terms = list(dict.fromkeys(keyword_tokens(question)))
    if mode in ("hybrid", "exact") and terms:
        stats = rows(conn, f"SELECT count(*) AS n, coalesce(avg(c.kw_len), 0) AS avgdl FROM chunk c WHERE c.case_id = :case AND c.level = 3 AND {_CURRENT}{fsql}", base)[0]
        n_docs, avgdl = int(stats["n"]), float(stats["avgdl"]) or 1.0
        postings = rows(conn, f"""
            SELECT t.term, t.chunk_id, t.tf, c.kw_len FROM chunk_term t JOIN chunk c ON c.chunk_id = t.chunk_id
            WHERE t.case_id = :case AND t.term = ANY(:terms) AND c.level = 3 AND {_CURRENT}{fsql}""", {**base, "terms": terms})
        df: dict[str, int] = {}
        for p in postings:
            df[p["term"]] = df.get(p["term"], 0) + 1
        bm25: dict[str, float] = {}
        for p in postings:
            idf = math.log(1 + (n_docs - df[p["term"]] + 0.5) / (df[p["term"]] + 0.5))
            tf = p["tf"]
            bm25[p["chunk_id"]] = bm25.get(p["chunk_id"], 0.0) + idf * tf * (K1 + 1) / (tf + K1 * (1 - B + B * p["kw_len"] / avgdl))
        for rank, (cid, sc) in enumerate(sorted(bm25.items(), key=lambda kv: -kv[1])[:CANDIDATES], start=1):
            note(cid, "keyword", rank, sc)

    exact = exact_terms(question)
    if exact:                                                   # literal matches, found in SQL so none is missed by ranking
        literal = rows(conn, f"""
            SELECT c.chunk_id, c.norm_text FROM chunk c
            WHERE c.case_id = :case AND c.level = 3 AND {_CURRENT}{fsql}
              AND c.norm_text LIKE ANY(:pats) LIMIT 200""",
                       {**base, "pats": ["%" + t.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%" for t in exact]})
        for r in literal:
            entry = scores.setdefault(r["chunk_id"], {"fused": 0.0, "parts": {}})
            hit = [t for t in exact if t in (r["norm_text"] or "")]
            entry["fused"] += EXACT_BOOST
            entry["parts"]["exact"] = {"matched": hit}
    if mode == "exact":                                         # exact mode returns only literal or keyword matches
        scores = {k: v for k, v in scores.items() if "exact" in v["parts"] or "keyword" in v["parts"]}

    top = sorted(scores.items(), key=lambda kv: -kv[1]["fused"])[:keep]
    if not top:
        return {"question": question, "mode": mode, "embedder": embedder.name, "semantic": embedder.semantic, "hits": [],
                "searched": {"keyword_terms": terms, "exact_terms": exact, "filters": filters or {}}}
    detail = {r["chunk_id"]: r for r in rows(conn, """
        SELECT c.chunk_id, c.parent_id, c.book_id, c.page_start, c.page_end, c.text, c.header, c.segment_code, c.charge_sheet_id,
               c.unit_type, c.para_no, c.span_id, c.ocr_engine, c.ocr_confidence, c.ocr_uncertain, b.file_name, b.kind AS book_kind,
               sc.name AS segment_name, cs.label AS report_label
        FROM chunk c JOIN book b ON b.id = c.book_id LEFT JOIN segment_code sc ON sc.code = c.segment_code
        LEFT JOIN charge_sheet cs ON cs.id = c.charge_sheet_id
        WHERE c.chunk_id = ANY(:ids) AND c.case_id = :case""", {"ids": [cid for cid, _ in top], "case": case_id})}
    hits = []
    for cid, entry in top:
        d = detail.get(cid)
        if d is None:
            continue
        hits.append({**d, "score": round(entry["fused"], 5), "score_parts": entry["parts"],
                     "citation": f"({d['file_name']}, p. {d['page_start']})"})
    return {"question": question, "mode": mode, "embedder": embedder.name, "semantic": embedder.semantic, "hits": hits,
            "searched": {"keyword_terms": terms, "exact_terms": exact, "filters": filters or {}}}


def expand(conn: Connection, case_id: int, chunk_ids: list[str]) -> list[dict[str, Any]]:
    """Parent expansion (v2 context.assemble): each hit brings the leaves of its section when the section is
    short, otherwise its two neighbours. Always returned leaf by leaf, so every citation resolves to a leaf."""
    if not chunk_ids:
        return []
    return rows(conn, f"""
        WITH hit AS (SELECT c.chunk_id, c.parent_id, c.seq, c.book_id FROM chunk c WHERE c.chunk_id = ANY(:ids) AND c.case_id = :case),
        sec AS (SELECT h.parent_id, sum(length(c.text)) / 4 AS tokens FROM hit h JOIN chunk c ON c.parent_id = h.parent_id GROUP BY h.parent_id)
        SELECT DISTINCT c.chunk_id, c.book_id, c.page_start, c.text, c.segment_code, c.seq, b.file_name,
               (c.chunk_id = ANY(:ids)) AS is_hit
        FROM hit h JOIN sec s ON s.parent_id = h.parent_id
        JOIN chunk c ON c.level = 3 AND c.case_id = :case AND c.book_id = h.book_id
             AND ((s.tokens <= {SHORT_SECTION_TOKENS} AND c.parent_id = h.parent_id) OR (c.parent_id = h.parent_id AND abs(c.seq - h.seq) <= 1))
        JOIN book b ON b.id = c.book_id
        ORDER BY c.book_id, c.page_start, c.seq""", {"ids": chunk_ids, "case": case_id})
