"""One paper, one label: a page that only CONTINUES the page before it is never a paper of its own (D-50, 10 December 2026).

Why. On the six Valsad files a charge-sheet form of ten pages was cut into three or four pieces, an index into seven, a
bail order into six: each following page was labelled by a word that stood on it. A piece without its heading is also READ
without it: the accused 2 to 7 of two charge sheets and the last witnesses of three were lost in exactly that way.

How. Rules only, no model call. Page B continues page A when
  * B begins with the next number of a list that runs on A ("37. ..." on A, "38. ..." on B); or
  * B begins in the middle of a sentence (a small letter), or with nothing but the signature ("Sd/-"); or
  * the last line of A runs to the edge of the page without an end, and B begins with no heading.
A page that begins like a paper (To, / Date: / My name is / Panchnama / Order / In the court of ...) never continues.
The joined paper keeps the label of its FIRST page, the one that carries the heading.

It runs when a charge sheet file has been read and before any value is stored, so nothing read earlier can change by it.
A label a person confirmed is never joined, moved or changed.
"""

from __future__ import annotations

import re
from typing import Any

from sqlalchemy import Connection
from sqlalchemy.exc import DBAPIError

from app.db.session import execute, one, rows
from app.domain.text import ascii_digits, paper_text
from app.pipeline.common import StageResult, get_book, load_rules, page_texts

_PAGE_NO = re.compile(r"^(?:page\s*(?:no\.?)?\s*\d+(?:\s*(?:of|/)\s*\d+)?|[-–—\s.:|()]*\d{1,4}[-–—\s.:|()]*)\s*$", re.IGNORECASE)
_NUMBER = re.compile(r"^(?:(?:witness|panch|accused)\s*[-:]?\s*)?[(\[]?(\d{1,3})(?:\s*[.):\]]|\s)\s*(?=[^\s\d/])", re.IGNORECASE)
# how a paper begins (the words of the Nagpur and Valsad files)
_HEADING = re.compile(
    r"^(?:to\b\s*[,:.]?|from\s*:|date\b|dated\b|dt\b|d\.t\b|my name\b|i,\s|name\s*:|statement\b|pan+ch+a?n+a?m|order\b|/+\s*order|:+\s*order|judg|resolution\b|work\s*&|work and resolution|"
    r"in the (?:court|high)|before the\b|session court|hon'?ble|honourable judicial|judi|remand warrant|warrant|fax\b|v\.?\s?h\.?\s?f|wireless|press\s+cutting|receipt\b|index\b|list\b|"
    r"(?:the )?copies of|charge\s*-?\s*sheet|supplementary charge|final report|first information|chargesheet|office\b|o/?\.?\s?w\b|o\.\s?no|out\s*ward|in\s*ward|outward|no\.\s|number\s*[:/]|no\s*:|"
    r"subject|sheth b|the bhagwandas|affidavit|bail appl|complaint\b|extract|certificate|government|gujarat state|general hospital|session|copy forwarded w|rs\.\s?\d+\s*\[|"
    r"the investigating officer must|words\s*:|male\b|district registrar|valsad (?:city|police|town|district)|l/r|javak|crime registration|on inquiry)", re.IGNORECASE)
_DASH = re.compile(r"^[-–•]\s+\S")                            # one line of a list written with dashes
_SIGNATURE = re.compile(r"^\(?\s*sd\s*/?\s*[-–—.]", re.IGNORECASE)
_KEEP = {"X02", "X03"}                                        # a blank page and a copy of another page stay what they are
_INDEX = {"M09"}                                              # the rows of an index end anywhere on the line: only its numbers tell


def content(text: str) -> list[str]:
    """The lines of a page without the typed-copy banner, the typist's notes and the page number. Pure."""
    lines = [ln.strip() for ln in ascii_digits(paper_text(text or "")).splitlines()]
    lines = [re.sub(r"^page\s+\d+\s+of\s+\d+\s*", "", ln, flags=re.IGNORECASE) for ln in lines]
    return [ln for ln in lines if ln and not _PAGE_NO.match(ln) and not re.fullmatch(r"[-–—\s]*corrected", ln, re.IGNORECASE)]


def _numbers(lines: list[str]) -> list[int]:
    return [int(m.group(1)) for ln in lines if (m := _NUMBER.match(ln))]


def _own_heading(page: str, lines: list[str]) -> bool:
    """A cue of a known kind of paper on the first lines, or a first line in capitals: this page begins a paper. Pure."""
    from app.pipeline.s7b_heading_check import heading_code

    words = re.findall(r"[A-Za-z]{3,}", lines[0])
    return heading_code(page, load_rules("segment_cues.yaml")) is not None or (len(words) >= 2 and len(lines[0]) <= 90 and all(w.isupper() for w in words))


def continues(before: str, page: str, code_before: str = "") -> str | None:
    """Why `page` only continues the page before it, or None. Pure."""
    a, b = content(before), content(page)
    if not a or not b:
        return None
    first = b[0]
    m = _NUMBER.match(first)
    if m:
        n = int(m.group(1))
        if n >= 2 and n - 1 in _numbers(a) and _numbers(a)[-1] < n:
            return f"its list goes on with number {n}"
    if (first[0].isalpha() and first[0].islower()) or re.match(r"\d{2,3},\s", first):
        return "it begins in the middle of a sentence"
    if _DASH.match(first) and _DASH.match(a[-1]) and len(a[-1]) <= 90:
        return "the list of the page before goes on"          # "- Age: 34" / "- Occupation: Trade" (D-56: a written complaint cut in two)
    if _HEADING.match(first):
        return None
    if code_before in _INDEX and _numbers(a) and (_numbers(b) or [0])[0] == _numbers(a)[-1] + 1:
        return f"the index goes on with number {_numbers(b)[0]}"
    if _SIGNATURE.match(first):
        return "it begins with the signature of the page before"
    if _own_heading(page, b):
        return None
    if code_before not in _INDEX and not m and len(a[-1]) >= 55 and a[-1][-1].isalnum() and not _SIGNATURE.match(a[-1]) and not re.search(r"\d{2,4}\s*$", a[-1]):
        return "the sentence of the page before runs on"
    return None


def label(a: str, b: str) -> str:
    """The label of the joined paper: that of its first page. Pure."""
    if a == "X99":
        return b
    if {a, b} <= {"M14", "M15", "M17"} and "M17" in (a, b):
        return "M17"                                         # one statement of an accused, its first page taken for a witness's
    return a


_MAKER = re.compile(r"\bmy\s+name\s+is\s+(?:mr\.?|shri|smt\.?)?\s*([A-Za-z][A-Za-z. ]{4,60}?)\s*(?:,|\.\s|\bcast|\bage\b|\bby\b|\baddress|\bresident|\n|$)", re.IGNORECASE)


def maker(text: str) -> str | None:
    """Whose statement this is, from its first lines ("My name is ..., Age ..."). Pure."""
    m = _MAKER.search("\n".join(content(text)[:6]))
    return m.group(1).strip() if m else None


def accused_statements(conn: Connection, case_id: int) -> list[dict[str, Any]]:
    """A statement made by a person whom a charge sheet of the case sends for trial is a statement of the accused (M17),
    not of a witness (M14). Only a machine's label, and only in a file whose values are not stored yet."""
    sent = [n["value"] for n in rows(conn, """SELECT DISTINCT n.value FROM charge_sheet_note n JOIN charge_sheet cs ON cs.id = n.charge_sheet_id JOIN fir f ON f.id = cs.fir_id
                                              WHERE f.case_id = :c AND n.kind = 'sent_up'""", {"c": case_id})]
    done: list[dict[str, Any]] = []
    if not sent:
        return done
    for b in rows(conn, "SELECT id FROM book WHERE case_id = :c AND kind = 'chargesheet'", {"c": case_id}):
        spans = rows(conn, """SELECT id, start_page FROM segment_span WHERE book_id = :b AND code IN ('M14', 'M15') AND parent_span_id IS NULL AND confirmed_by IS NULL""", {"b": b["id"]})
        if not spans or has_values(conn, b["id"]):
            continue
        texts = page_texts(conn, b["id"])
        for sp in spans:
            who = maker((texts.get(sp["start_page"]) or {}).get("text") or "")
            if who and any(same_name(who, n) for n in sent):
                execute(conn, "UPDATE segment_span SET code = 'M17', note = left(coalesce(note || ' | ', '') || :n, 900) WHERE id = :i",
                        {"i": sp["id"], "n": f"a statement of {who}, whom a charge sheet of this case sends for trial"})
                done.append({"book": b["id"], "page": sp["start_page"], "maker": who})
    return done


def same_name(a: str, b: str) -> bool:
    """One person, written in two ways: the same first name and surname, spelling slips allowed. Pure."""
    from app.domain.names import clean, compare, key, parse

    x, y = clean(a), clean(b)
    if not x or not y:
        return False
    if any(key(m) == key(n) for m in x for n in y):          # "Nand Kishore" and "Nandkishore"
        return True
    return any(compare(parse(m), parse(n))[0] in ("same", "maybe") for m in x for n in y)


def _repoint(conn: Connection, old: int, new: int) -> None:
    """Everything that rests on the span `old` rests on `new`."""
    execute(conn, "DELETE FROM paper_copy WHERE span_id = :o OR original_span_id = :o", {"o": old})   # worked out afresh (D-56)
    for r in rows(conn, """SELECT c.conrelid::regclass::text AS t, a.attname AS col FROM pg_constraint c JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = c.conkey[1]
                           WHERE c.contype = 'f' AND c.confrelid = 'segment_span'::regclass"""):
        execute(conn, f"UPDATE {r['t']} SET {r['col']} = :n WHERE {r['col']} = :o", {"n": new, "o": old})


def has_values(conn: Connection, book_id: int) -> bool:
    from app.pipeline.s8_extract import EXTRACTION_TABLES

    return any(one(conn, f"SELECT 1 AS x FROM {t} WHERE book_id = :b LIMIT 1", {"b": book_id}) for t in (*EXTRACTION_TABLES, "seizure"))


def printed_backs(texts: dict[int, str], spans: list[dict[str, Any]]) -> list[tuple[list[str], list[str]]]:
    """(first page, last page) words of every paper of two pages or more in a file: the face of a printed form and its back. Pure."""
    from app.pipeline.s9e_paper_copies import words_of

    return [(words_of([texts.get(s["start_page"], "")]), words_of([texts.get(s["end_page"], "")])) for s in spans if s["end_page"] > s["start_page"]]


def printed_back(backs: list[tuple[list[str], list[str]]], face: str, page: str) -> str | None:
    """`page` is the printed back of the paper whose first page is `face`: word for word the back of another paper of the same
    printed form in the file (the terms on the back of a contract note: Gandevi Chargesheet 2.pdf pp. 171-172, D-56). Pure."""
    from difflib import SequenceMatcher

    from app.pipeline.s9e_paper_copies import words_of

    f, b = words_of([face]), words_of([page])
    if len(b) < 30 or len(f) < 30:
        return None
    for front, back in backs:
        if SequenceMatcher(None, back, b, autojunk=False).ratio() >= 0.95 and SequenceMatcher(None, front[:60], f[:60], autojunk=False).ratio() >= 0.9:
            return "it is the printed back of the paper before (the same words as the back of another paper of this form)"
    return None


def join(conn: Connection, book_id: int) -> list[dict[str, Any]]:
    """Join the continued pages of one file. Returns what was joined."""
    texts = {fp: t["text"] or "" for fp, t in page_texts(conn, book_id).items()}
    owner = {fp: r["charge_sheet_id"] for r in rows(conn, "SELECT charge_sheet_id, start_page, end_page FROM charge_sheet_extent WHERE book_id = :b", {"b": book_id})
             for fp in range(r["start_page"], r["end_page"] + 1)}
    spans = rows(conn, """SELECT id, code, start_page, end_page, confirmed_by, region, note FROM segment_span WHERE book_id = :b AND parent_span_id IS NULL ORDER BY start_page, end_page DESC, id""", {"b": book_id})
    backs = printed_backs(texts, spans)
    done: list[dict[str, Any]] = []
    head: dict[str, Any] | None = None
    for sp in spans:
        why = None
        if head is not None and sp["start_page"] == head["end_page"] + 1 and not sp["confirmed_by"] and not head["confirmed_by"] \
                and sp["region"] == head["region"] == "full" and not {sp["code"], head["code"]} & _KEEP \
                and owner.get(sp["start_page"]) == owner.get(head["end_page"]):
            why = continues(texts.get(head["end_page"], ""), texts.get(sp["start_page"], ""), head["code"]) \
                or printed_back(backs, texts.get(head["start_page"], ""), texts.get(sp["start_page"], ""))
        if head is None or why is None:
            head = sp
            continue
        code = label(head["code"], sp["code"])
        note = f"file p. {sp['start_page']}" + (f"-{sp['end_page']}" if sp["end_page"] > sp["start_page"] else "") + f" ({sp['code']}) belongs to this paper: {why}"
        try:
            with conn.begin_nested():
                _repoint(conn, sp["id"], head["id"])
                execute(conn, "DELETE FROM segment_span WHERE id = :i", {"i": sp["id"]})
                execute(conn, """UPDATE segment_span SET end_page = :e, code = :c, note = left(coalesce(note || ' | ', '') || :n, 900),
                                        charge_sheet_id = CASE WHEN CAST(:c AS text) LIKE 'M%' THEN CAST(:cs AS int) END WHERE id = :i""",
                        {"e": sp["end_page"], "c": code, "n": note, "cs": owner.get(head["start_page"]), "i": head["id"]})
        except DBAPIError:
            head = sp                                        # something refuses it: the two stay two
            continue
        done.append({"pages": f"{head['start_page']}-{sp['end_page']}", "label": code, "was": f"{head['code']} + {sp['code']}", "why": why})
        head.update(end_page=sp["end_page"], code=code)
    return done


def run(conn: Connection, book_id: int) -> StageResult:
    book = get_book(conn, book_id)
    if book["kind"] != "chargesheet":
        return StageResult("join_pages", {"skipped": "only a charge sheet file"})
    if has_values(conn, book_id):
        return StageResult("join_pages", {"skipped": "values of this file are already stored: its papers are left as they are"})
    done = join(conn, book_id)
    return StageResult("join_pages", {"joined": len(done), "papers": done[:60]})
