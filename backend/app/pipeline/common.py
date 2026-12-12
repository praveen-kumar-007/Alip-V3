"""Helpers shared by the pipeline stages.

The module contract of architecture 7.1 applies to every stage:
  input      a book_id
  output     rows in the database only; a stage never hands data to the next stage directly
  idempotent running a stage twice gives the same rows; a stage rewrites only its OWN unconfirmed rows and
             never touches a row a person has confirmed
  loud       a failed check raises an issue; a stage never guesses
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from sqlalchemy import Connection

from app.db.session import one, rows, scalar

RULES_DIR = Path(__file__).resolve().parents[1] / "rules"


@dataclass
class StageResult:
    stage: str
    stats: dict[str, Any] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)


@lru_cache
def load_rules(name: str) -> dict[str, Any]:
    """Rule data lives in YAML (app/rules) so that a lawyer can read and change it without touching code."""
    with open(RULES_DIR / name, encoding="utf-8") as f:
        return yaml.safe_load(f)


def get_book(conn: Connection, book_id: int) -> dict[str, Any]:
    book = one(conn, "SELECT * FROM book WHERE id = :id", {"id": book_id})
    if book is None:
        raise LookupError(f"book {book_id} does not exist")
    return book


def raise_issue(conn: Connection, *, kind: str, description: str, dedupe_key: str, severity: str = "normal",
                case_id: int | None = None, book_id: int | None = None, page_id: int | None = None,
                span_id: int | None = None, charge_sheet_id: int | None = None,
                details: dict[str, Any] | None = None, created_by: str = "system") -> int:
    """Raise an issue once. The dedupe key makes re-running a stage harmless: the same finding is the
    same row, and a finding a person already resolved is not reopened."""
    row = one(conn, """
        INSERT INTO issue (kind, severity, page_id, span_id, description, case_id, book_id, charge_sheet_id,
                           details, dedupe_key, created_by)
        VALUES (:kind, :sev, :page, :span, :descr, :case, :book, :cs, CAST(:details AS jsonb), :key, :by)
        ON CONFLICT (dedupe_key) DO NOTHING RETURNING id""",
              {"kind": kind, "sev": severity, "page": page_id, "span": span_id, "descr": description,
               "case": case_id, "book": book_id, "cs": charge_sheet_id,
               "details": json.dumps(details or {}, ensure_ascii=False, default=str), "key": dedupe_key, "by": created_by})
    if row is not None:
        return int(row["id"])
    return int(scalar(conn, "SELECT id FROM issue WHERE dedupe_key = :k", {"k": dedupe_key}))


# The reading used as "the page text" by the rule stages. The text layer of a typed PDF comes first
# (the specification makes the typed copy the primary source, section 21 item 7), then engine 1, then 2.
READING_ORDER = ("pdftext", "tesseract", "paddle", "easyocr", "claude")


def page_texts(conn: Connection, book_id: int) -> dict[int, dict[str, Any]]:
    """file_page -> {page_id, text, engine, avg_confidence, printed_page} using the best available reading."""
    out: dict[int, dict[str, Any]] = {}
    data = rows(conn, """
        SELECT p.id AS page_id, p.file_page, p.printed_page, o.engine, o.text, o.avg_confidence
        FROM page p LEFT JOIN page_ocr o ON o.page_id = p.id
        WHERE p.book_id = :b ORDER BY p.file_page""", {"b": book_id})
    rank = {e: i for i, e in enumerate(READING_ORDER)}
    for r in data:
        cur = out.get(r["file_page"])
        cand = {"page_id": r["page_id"], "text": r["text"] or "", "engine": r["engine"],
                "avg_confidence": r["avg_confidence"], "printed_page": r["printed_page"]}
        if cur is None or (r["engine"] and (cur["engine"] is None or
                                            (rank.get(r["engine"], 99) < rank.get(cur["engine"], 99) and cand["text"].strip()))):
            out[r["file_page"]] = cand
    return out


_BLANK_RUN = re.compile(r"[ \t\u00a0\u1680\u2000-\u200b\u202f\u205f\u3000]{4,}")
MAX_LINE = 1000


def lines_of(text: str) -> list[str]:
    """The non-empty lines of a page, made SAFE for pattern matching: a run of blanks is cut to three and a line to
    1,000 characters. A crafted page (one line of thousands of spaces) made some patterns take seconds per line
    (security review H6); with these two limits every pattern here runs in bounded time."""
    out = []
    for ln in text.splitlines():
        ln = _BLANK_RUN.sub("   ", ln).strip()[:MAX_LINE]
        if ln:
            out.append(ln)
    return out


def pages_label(start: int, end: int, supplementary: bool) -> str:
    """The page wording of the register (Appendix D): 'file p. 7', 'file pp. 8-9', 'supplementary p. 1'."""
    word = "supplementary" if supplementary else "file"
    return f"{word} p. {start}" if start == end else f"{word} pp. {start}-{end}"
