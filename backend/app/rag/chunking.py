"""Three-layer chunking, the same design as ALIP v2 (retrieval/structure.py + chunker.py), on v3 data.

  L1 document  one per book
  L2 section   one per stretch of pages that share a segment span (so a section knows its segment code
               and its report)
  L3 leaf      one structural unit of text: a numbered paragraph, a table row, a heading, a block of prose

The v2 numbers are kept (config/retrieval.yaml of v2):
  a unit above 600 estimated tokens is cut at sentence ends into parts of about 400 tokens;
  each later part carries about the last 15 % of the previous part in `overlap_text` (NOT in `text`, so the
  leaves of a page still tile the page text exactly);
  consecutive small prose units (under 40 tokens each, 150 together) are merged; numbered paragraphs and
  table rows are never merged;
  tokens are estimated as max(words * 1.3, characters / 4).
`index_text` = context header + overlap + text is what gets embedded and keyword-indexed.

One deliberate difference from v2: a leaf never crosses a page, so every leaf cites exactly one FILE page.

Zero-loss check (v2 verify.py): for every page, the leaf texts joined in order equal the page's lines;
leaves = vectors = keyword documents (view check_chunk_parity). build_book() raises if a page does not tile.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import Connection

from app.db.session import execute, one, rows, vector_literal
from app.domain.text import estimate_tokens, keyword_tokens, norm_for_compare, script_of, sentences
from app.pipeline import progress
from app.pipeline.common import StageResult, get_book, page_texts
from app.rag.embeddings import get_embedder

SPLIT_ABOVE, TARGET_MAX, OVERLAP, MERGE_BELOW, MERGED_MAX = 600, 400, 0.15, 40, 150
_NUMBERED = re.compile(r"^\s*\(?([0-9०-९૦-૯]{1,3}(?:\.[0-9]{1,2})*)\s*[.):\]]\s+\S")
_TABLE = re.compile(r"\S\s{3,}\S.*\s{3,}\S|\|.*\|")


def detect_units(text: str) -> list[dict[str, Any]]:
    """Structural units of one page, in order. Joining their texts with newlines gives back the page's
    non-empty lines exactly."""
    units: list[dict[str, Any]] = []
    for raw in text.splitlines():
        line = raw.rstrip()
        if not line.strip():
            if units:
                units[-1]["closed"] = True                       # a blank line ends a prose block
            continue
        m = _NUMBERED.match(line) if len(line) <= 2000 else None      # an absurdly long line is prose, never matched
        if m:
            units.append({"type": "para", "para_no": m.group(1), "lines": [line], "closed": False})
        elif len(line) <= 2000 and _TABLE.search(line):
            units.append({"type": "table_row", "para_no": None, "lines": [line], "closed": True})
        elif len(line.strip()) <= 70 and line.strip().isupper():
            units.append({"type": "heading", "para_no": None, "lines": [line], "closed": True})
        elif units and not units[-1]["closed"] and units[-1]["type"] in ("para", "unstructured"):
            units[-1]["lines"].append(line)                       # continues the open paragraph
        else:
            units.append({"type": "unstructured", "para_no": None, "lines": [line], "closed": False})
    for u in units:
        u["text"] = "\n".join(u["lines"])
    return units


def split_unit(text: str) -> list[str]:
    """Cut a long unit at sentence ends into parts of at most ~TARGET_MAX tokens. The parts joined by a
    single space give back the text with its whitespace normalised."""
    if estimate_tokens(text) <= SPLIT_ABOVE:
        return [text]
    parts, cur = [], ""
    pieces = sentences(text) or [text]
    for piece in pieces:
        if cur and estimate_tokens(cur + " " + piece) > TARGET_MAX:
            parts.append(cur)
            cur = piece
        else:
            cur = f"{cur} {piece}".strip()
        while estimate_tokens(cur) > SPLIT_ABOVE:                 # one sentence longer than the limit: cut at a space
            cut = cur.rfind(" ", 0, TARGET_MAX * 4)
            cut = cut if cut > 0 else TARGET_MAX * 4
            parts.append(cur[:cut])
            cur = cur[cut:].strip()
    if cur:
        parts.append(cur)
    return parts


def overlap_tail(previous: str) -> str:
    n = int(len(previous) * OVERLAP)
    tail = previous[-n:] if n else ""
    cut = tail.find(" ")
    return tail[cut + 1:] if cut >= 0 else tail


def merge_small(units: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for u in units:
        prev = out[-1] if out else None
        if (prev and u["type"] == "unstructured" and prev["type"] == "unstructured"
                and estimate_tokens(u["text"]) < MERGE_BELOW and estimate_tokens(prev["text"]) < MERGE_BELOW
                and estimate_tokens(prev["text"] + "\n" + u["text"]) <= MERGED_MAX):
            prev["text"] += "\n" + u["text"]
            prev["merged"] = prev.get("merged", 1) + 1
        else:
            out.append(dict(u))
    return out


def _cid(book_id: int, version: str, level: int, seq: int) -> str:
    return "c_" + hashlib.sha256(f"{book_id}|{version}|{level}|{seq}".encode()).hexdigest()[:20]


def build_book(conn: Connection, book_id: int) -> StageResult:
    """(Re)build the chunk index of one book as a new version, then make it the searched version."""
    book = get_book(conn, book_id)
    case = one(conn, "SELECT label FROM court_case WHERE id = :c", {"c": book["case_id"]})
    assert case is not None
    texts = page_texts(conn, book_id)
    version = "v3-" + datetime.now(UTC).strftime("%Y%m%d-%H%M%S-%f")
    embedder = get_embedder()
    # the span that names each page: a person's confirmed span first, then the earliest suggestion; X99 last
    span_rows = rows(conn, """
        SELECT s.id, s.code, s.charge_sheet_id, s.start_page, s.end_page, c.name AS code_name, cs.label AS report_label
        FROM segment_span s JOIN segment_code c ON c.code = s.code LEFT JOIN charge_sheet cs ON cs.id = s.charge_sheet_id
        WHERE s.book_id = :b AND s.parent_span_id IS NULL
        ORDER BY (s.code = 'X99'), (s.confirmed_by IS NULL), s.id""", {"b": book_id})
    page_span: dict[int, dict[str, Any]] = {}
    for sp in span_rows:
        for fp in range(sp["start_page"], sp["end_page"] + 1):
            page_span.setdefault(fp, sp)

    l1 = _cid(book_id, version, 1, 0)
    all_text = "\n\n".join(texts[fp]["text"] for fp in sorted(texts))
    _insert(conn, {"chunk_id": l1, "parent_id": None, "level": 1, "seq": 0, "section_type": "document", "text": all_text or "[no text]",
                   "page_start": 1, "page_end": book["page_count"], "meta": {"file_name": book["file_name"], "tokens": estimate_tokens(all_text)}},
            book, version, None)
    seq2 = seq3 = 0
    section: dict[str, Any] | None = None
    leaves = 0
    for n, fp in enumerate(sorted(texts)):
        progress.tick(n, len(texts))
        here = page_span.get(fp)
        key = here["id"] if here else None
        if section is None or section["key"] != key:
            seq2 += 1
            section = {"key": key, "id": _cid(book_id, version, 2, seq2), "span": here, "start": fp}
            _insert(conn, {"chunk_id": section["id"], "parent_id": l1, "level": 2, "seq": seq2,
                           "section_type": here["code"] if here else "unassigned", "text": f"[section starting at file page {fp}]",
                           "page_start": fp, "page_end": fp}, book, version, here)
        execute(conn, "UPDATE chunk SET page_end = :p WHERE chunk_id = :id", {"p": fp, "id": section["id"]})
        info = texts[fp]
        units = merge_small(detect_units(info["text"]))
        page_lines = [ln.rstrip() for ln in info["text"].splitlines() if ln.strip()]
        rebuilt: list[str] = []
        for unit in units:
            parts = split_unit(unit["text"])
            group = _cid(book_id, version, 9, seq3) if len(parts) > 1 else None
            for i, part in enumerate(parts):
                seq3 += 1
                overlap = overlap_tail(parts[i - 1]) if i else None
                header = "[" + " | ".join(x for x in (case["label"], book["file_name"], here["report_label"] if here else None,
                                                     f"{here['code']} {here['code_name']}" if here else None, f"p.{fp}") if x) + "]"
                index_text = "\n".join(x for x in (header, overlap, part) if x)
                tokens = keyword_tokens(index_text)
                cid = _cid(book_id, version, 3, seq3)
                _insert(conn, {"chunk_id": cid, "parent_id": section["id"], "level": 3, "seq": seq3, "section_type": here["code"] if here else "unassigned",
                               "unit_type": unit["type"], "para_no": unit.get("para_no"), "page_start": fp, "page_end": fp, "text": part,
                               "overlap_text": overlap, "header": header, "index_text": index_text, "norm_text": norm_for_compare(index_text),
                               "split_group_id": group, "split_part": i + 1 if group else None, "split_total": len(parts) if group else None,
                               "merged_from": unit.get("merged"), "language": None, "script": script_of(part),
                               "ocr_engine": info["engine"], "ocr_confidence": info["avg_confidence"],
                               "ocr_uncertain": info["avg_confidence"] is not None and float(info["avg_confidence"]) < 60,
                               "kw_len": len(tokens), "embedding": vector_literal(embedder.embed(index_text)), "embedder": embedder.name},
                        book, version, here)
                if tokens:
                    conn.exec_driver_sql("INSERT INTO chunk_term (case_id, term, chunk_id, tf) VALUES (%s, %s, %s, %s)",
                                         [(book["case_id"], t[:200], cid, n) for t, n in Counter(tokens).items()])
                leaves += 1
            rebuilt.append(unit["text"])
        # zero-loss: the leaves of the page, joined, are the page's lines (split parts only normalise spacing)
        if norm_for_compare("\n".join(rebuilt)) != norm_for_compare("\n".join(page_lines)):
            raise RuntimeError(f"chunking lost text on book {book_id} file page {fp}")
    counts = one(conn, """SELECT count(*) FILTER (WHERE level = 3) AS leaves, count(*) FILTER (WHERE level = 3 AND embedding IS NOT NULL) AS vectors
                          FROM chunk WHERE book_id = :b AND ingest_version = :v""", {"b": book_id, "v": version})
    kw = one(conn, """SELECT count(DISTINCT t.chunk_id) AS n FROM chunk_term t JOIN chunk c ON c.chunk_id = t.chunk_id
                      WHERE c.book_id = :b AND c.ingest_version = :v""", {"b": book_id, "v": version})
    assert counts is not None and kw is not None
    if counts["leaves"] != counts["vectors"]:
        raise RuntimeError(f"chunk parity failed for book {book_id}: {counts['leaves']} leaves, {counts['vectors']} vectors")
    execute(conn, """INSERT INTO chunk_version (book_id, current_version, leaves, vectors, keyword_docs) VALUES (:b, :v, :l, :vec, :kw)
                     ON CONFLICT (book_id) DO UPDATE SET current_version = :v, leaves = :l, vectors = :vec, keyword_docs = :kw, built_at = now()""",
            {"b": book_id, "v": version, "l": counts["leaves"], "vec": counts["vectors"], "kw": kw["n"]})
    execute(conn, "DELETE FROM chunk WHERE book_id = :b AND ingest_version <> :v", {"b": book_id, "v": version})
    return StageResult("chunks", {"version": version, "sections": seq2, "leaves": leaves, "vectors": counts["vectors"],
                                  "keyword_docs": kw["n"], "embedder": embedder.name, "semantic": embedder.semantic})


def _insert(conn: Connection, c: dict[str, Any], book: dict[str, Any], version: str, span: dict[str, Any] | None) -> None:
    row = {"parent_id": None, "unit_type": None, "para_no": None, "overlap_text": None, "header": None, "index_text": None,
           "norm_text": None, "split_group_id": None, "split_part": None, "split_total": None, "merged_from": None,
           "language": None, "script": None, "ocr_engine": None, "ocr_confidence": None, "ocr_uncertain": False,
           "kw_len": 0, "embedding": None, "embedder": None, "meta": {}, **c}
    row.update({"case_id": book["case_id"], "book_id": book["id"], "ingest_version": version,
                "span_id": span["id"] if span else None, "charge_sheet_id": span["charge_sheet_id"] if span else None,
                "segment_code": span["code"] if span else None, "sha256": hashlib.sha256(c["text"].encode("utf-8")).hexdigest(),
                "meta": json.dumps(row["meta"], ensure_ascii=False),
                "merged_from": json.dumps(row["merged_from"]) if row["merged_from"] is not None else None})
    execute(conn, """
        INSERT INTO chunk (chunk_id, parent_id, case_id, book_id, ingest_version, level, seq, span_id, charge_sheet_id, segment_code,
                           section_type, unit_type, para_no, page_start, page_end, text, overlap_text, header, index_text, norm_text,
                           split_group_id, split_part, split_total, merged_from, language, script, ocr_engine, ocr_confidence,
                           ocr_uncertain, sha256, kw_len, meta, embedding, embedder)
        VALUES (:chunk_id, :parent_id, :case_id, :book_id, :ingest_version, :level, :seq, :span_id, :charge_sheet_id, :segment_code,
                :section_type, :unit_type, :para_no, :page_start, :page_end, :text, :overlap_text, :header, :index_text, :norm_text,
                :split_group_id, :split_part, :split_total, CAST(:merged_from AS jsonb), :language, :script, :ocr_engine, :ocr_confidence,
                :ocr_uncertain, :sha256, :kw_len, CAST(:meta AS jsonb), CAST(:embedding AS vector), :embedder)""", row)
