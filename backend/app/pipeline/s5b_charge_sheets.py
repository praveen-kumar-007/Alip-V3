"""Which charge sheets the files of a case hold, worked out from ALL the files together (D-49, the user's instruction of
10 December 2026: "upload multiple PDFs at a time, and all the main and supplementary should be auto done without any
intervention").

Page by page it cannot be decided: one FIR can have six charge sheets in six files, with the number left blank on some
forms, two charge sheets in one file, one charge sheet in two files, copies of another charge sheet's pages, and the FIR
of another case inside. So, after every file of the upload has been read and before any accused or witness is stored:

  1. DIGEST   the beginning of every page of the new files, and the whole text of the pages that look like a form, a
              covering report, a list of accused or of witnesses; with what the rules already saw (copies of pages).
  2. DECIDE   one reading by Claude at high effort: the charge sheets, the stretches of pages of each, the pages that
              belong to none, and for each number, date and FIR the page and the exact words.
  3. CHECK    exact rules: a number, a date or an FIR counts only when its words are on the cited page; a page belongs to
              one charge sheet; no page is lost (a page the model left out stays with the pages before it).
  4. MAIN     rules, not the model: within one FIR the earliest charge sheet is the MAIN one, every later one is
              SUPPLEMENTARY to it, whatever the order of the uploads and also when no paper says "supplementary".

A person's word always stands: a file for which a person said the charge sheets (D-48) is not decided here, only used as
context. When the model cannot answer, what the rules found stands, with an issue that says so; the files are read on.
Everything decided here can be corrected later at no cost (Reports > "Charge sheets in a file").
"""

from __future__ import annotations

import logging
import re
from typing import Any

from sqlalchemy import Connection

from app import llm
from app.config import get_settings
from app.db.session import execute, one, rows, unit_of_work
from app.domain.firs import fir_key, same_fir
from app.domain.text import ascii_digits, norm_for_compare, paper_text
from app.domain.values import find_dates, normalise_report_no
from app.pipeline.common import page_texts, raise_issue
from app.pipeline.s8b_llm import quote_on_page

log = logging.getLogger("alip.charge_sheets")
SIGNAL = "worked out from all the files together"

RULES = """You are given the pages of the charge sheet files of ONE Indian criminal case, newly uploaded together. Decide which
charge sheets (police reports under section 173 CrPC / 193 BNSS) they hold, and which pages belong to each.

What to know about such files:
- One FIR can lead to several charge sheets over the years, one each time another accused is arrested: a first one and
  later ones. Later ones are often NOT called supplementary on the paper.
- One charge sheet consists of its covering or forwarding report, its form (Final Report under section 173, with the
  columns for accused sent up, accused not sent up, sections, witnesses), its index, the complaint, statements,
  panchnamas, arrest and remand papers, letters and documents. All these pages belong to it, not only the form.
- One file can hold two or more charge sheets, one after the other. One charge sheet can lie in two or more files (its
  report in one file, its form in another). Its pages in one file can be broken into several stretches.
- The number on a form is often left blank, or typed wrongly (146/01 for 146/02). A charge sheet without a number is still
  a charge sheet. Tell charge sheets apart by: their date; who is SENT UP in each (a later charge sheet usually sends up a
  person whom the earlier ones list as absconding); a new numbering of the index or of the witnesses; a new form; a new
  covering report. Two forms with different accused sent up are two charge sheets.
- The accused sent up in an earlier charge sheet are listed again in later ones as charged earlier: that does not make the
  later one the same charge sheet.
- A file can hold loose copies of pages of another charge sheet: they belong to the charge sheet they are copies of.
- A file can hold papers of ANOTHER case (the FIR of another police station or another number): they belong to no charge
  sheet of this case; put them in `outside`. Use `outside` only for such papers, never for a page you are merely unsure of.
- A letter or summary that only speaks of charge sheets does not make a charge sheet: give one only when its own papers
  are in the files.

How to answer:
- charge_sheets: each charge sheet once, in the order of time. `ranges`: every stretch of its pages (book, first page, last
  page). Cover every page of every new file exactly once, with `ranges` or `outside`. A page that only continues belongs
  with the pages before it.
- same_as: the id of a charge sheet already in the case (given to you below) when the new pages are a further part of it;
  otherwise 0.
- number, date, fir: the value as written on the paper of THIS charge sheet (its form, covering report or dispatch entry)
  with book, page and the exact words copied character for character (at most 200 characters). Leave value and quote ""
  and book, page 0 when no page gives it: never take it from another charge sheet, never guess, never work it out.
  When the papers of ONE charge sheet bear two different numbers, one is a typing mistake: give the number whose year is the
  year of its date (a charge sheet dated 2002 is 146/02, not 146/01); if both fit, the one on the covering report. Say the
  other number in doubts.
  number_kind: charge_sheet when it is the charge sheet's number, court_case when the paper is known only by a court case
  number (CC 876/06), none when it has no number.
- court_case: the number the COURT gave the case of this charge sheet (C.C. No. 2121/02 for charge sheet 146/02), with its
  proof from any page. It is NEVER the number of the charge sheet, also where a paper loosely writes "charge sheet No.
  2121/02": a number that other pages call C.C. No. or court case number is the court's number.
- sent_up: only those THIS charge sheet sends for trial (arrested and sent up, or sent up on bail). Never those it names as
  absconding, not arrested, without evidence, or charged earlier, whatever the heading of the column over them says.
- titled: what the paper itself says: main, supplementary, further, or not_said.
- why: one short sentence: what tells this charge sheet from the others.
- outside: the stretches that belong to no charge sheet of this case, with the reason.
- doubts: places where you are not sure, with what you are not sure of (an empty list when there are none).
- Cite pages only by the book and page of their markers. Page numbers are those of the file (1 = its first page)."""

_VALUE: dict[str, Any] = {"type": "object", "additionalProperties": False, "required": ["value", "book", "page", "quote"],
                          "properties": {"value": {"type": "string"}, "book": {"type": "integer"}, "page": {"type": "integer"}, "quote": {"type": "string"}}}
_RANGE: dict[str, Any] = {"book": {"type": "integer"}, "first_page": {"type": "integer"}, "last_page": {"type": "integer"}}
SCHEMA: dict[str, Any] = {
    "type": "object", "additionalProperties": False, "required": ["charge_sheets", "outside", "doubts"],
    "properties": {
        "charge_sheets": {"type": "array", "items": {
            "type": "object", "additionalProperties": False, "required": ["same_as", "number", "number_kind", "court_case", "date", "fir", "titled", "sent_up", "ranges", "why"],
            "properties": {"same_as": {"type": "integer"}, "number": _VALUE, "number_kind": {"type": "string", "enum": ["charge_sheet", "court_case", "none"]},
                           "court_case": _VALUE, "date": _VALUE, "fir": _VALUE, "titled": {"type": "string", "enum": ["main", "supplementary", "further", "not_said"]},
                           "sent_up": {"type": "array", "items": {"type": "string"}},
                           "ranges": {"type": "array", "items": {"type": "object", "additionalProperties": False, "required": ["book", "first_page", "last_page"],
                                                                 "properties": _RANGE}},
                           "why": {"type": "string"}}}},
        "outside": {"type": "array", "items": {"type": "object", "additionalProperties": False, "required": ["book", "first_page", "last_page", "why"],
                                               "properties": {**_RANGE, "why": {"type": "string"}}}},
        "doubts": {"type": "array", "items": {"type": "object", "additionalProperties": False, "required": ["book", "page", "why"],
                                              "properties": {"book": {"type": "integer"}, "page": {"type": "integer"}, "why": {"type": "string"}}}},
    },
}

# a page that looks like the form, a covering report or one of its lists is given whole
_TELLING = re.compile(
    r"charge\s*-?\s*sheet|final\s+report|section\s*173|u/s\.?\s*173|forwarding|sent\s+(?:for\s+trial|up)|not\s+sent|list\s+of\s+(?:witness|accused|document)"
    r"|names?\s+of\s+(?:the\s+)?(?:accused|witness)|first\s+information|f\.?\s?i\.?\s?r\.?\s*no|i\s*-?\s*c\.?\s?r|further\s+investigation|supplementary|absconding"
    r"|^\s*index\b|c\.?\s?c\.?\s*no", re.IGNORECASE | re.MULTILINE)


# --------------------------------------------------------------------------- 1. the digest
def digest(conn: Connection, books: list[dict[str, Any]], budget: int) -> tuple[str, dict[int, dict[int, str]]]:
    """The pages of the new files for one reading, within `budget` characters: when the files are long, the beginnings are
    made shorter, never a page left out. Also the full text of each page, for the checks."""
    texts = {b["id"]: {fp: t["text"] or "" for fp, t in page_texts(conn, b["id"]).items()} for b in books}
    copies: dict[tuple[int, int], str] = {}
    for r in rows(conn, """SELECT p.book_id, p.file_page, o.book_id AS of_book, o.file_page AS of_page FROM page_duplicate d JOIN page p ON p.id = d.page_id
                           JOIN page o ON o.id = d.original_page_id WHERE p.book_id = ANY(:b)""", {"b": [b["id"] for b in books]}):
        copies.setdefault((r["book_id"], r["file_page"]), f"book {r['of_book']} page {r['of_page']}")

    def build(short: int, long: int) -> str:
        out = []
        for b in books:
            out.append(f"==== FILE: book {b['id']} | {b['file_name']} | {b['page_count']} pages ====")
            for fp in range(1, b["page_count"] + 1):
                flat = "\n".join(ln.strip() for ln in paper_text(texts[b["id"]].get(fp, "")).splitlines() if ln.strip())
                body = flat[:long] if _TELLING.search(flat[:1500]) else flat[:short]
                copy = copies.get((b["id"], fp))
                out.append(f"[[book {b['id']} page {fp}{' | copy of ' + copy if copy else ''}]]\n{body or '(no text)'}" + (" ..." if len(flat) > len(body) else ""))
        return "\n".join(out)

    text = ""
    for short, long in ((450, 3500), (300, 2500), (200, 1800), (120, 1200), (60, 700), (0, 350)):
        text = build(short, long)
        if len(text) <= budget:
            break
    return text, texts


def known_block(known: list[dict[str, Any]]) -> str:
    if not known:
        return "CHARGE SHEETS ALREADY IN THE CASE: none."
    return "CHARGE SHEETS ALREADY IN THE CASE (their files are not given again):\n" + "\n".join(
        f"- id {k['id']}: {k['label']}, date {k['report_date'] or 'not known'}, FIR {k['fir_no']}; sends up: {k['sent_up'] or 'not read yet'}; lies in {k['files']}" for k in known)


# --------------------------------------------------------------------------- 3. the checks (pure)
def _flat(s: str) -> str:
    return re.sub(r"[^0-9a-z]", "", norm_for_compare(ascii_digits(s)))


def proved(v: dict[str, Any], texts: dict[int, dict[int, str]]) -> bool:
    """The exact words are on the cited page, and the value is in the words. Pure."""
    text = texts.get(v["book"], {}).get(v["page"])
    if not v["value"].strip() or not text or not quote_on_page(v["quote"], text):
        return False
    return bool(_flat(v["value"])) and _flat(v["value"]) in _flat(v["quote"])


_COURT_NO = re.compile(r"(?:\bc\s?\.?\s?c\b\.?|\bcourt\s+case\b)\s*(?:no|number)?\s*\.?\s*(?:is\b)?\s*[:.]?\s*(\d{1,5}\s*/\s*(?:19|20)?\d{2})\b", re.IGNORECASE)
_SHEET_NO = re.compile(r"(?:charge\s*-?\s*sheet|indictment)\s*(?:no|number)?(?:ed)?\s*[.:(,]*\s*(?:no|number|numbered)?\s*[.:]*\s*(?:is\b)?\s*(?:I\s*[-–]?\s*)?(\d{1,5}\s*/\s*(?:19|20)?\d{2})\b", re.IGNORECASE)


def number_uses(texts: dict[int, dict[int, str]]) -> dict[str, dict[str, list[tuple[int, int, str]]]]:
    """normalised number -> {"sheet": [...], "court": [...]}: the places where the papers call it a charge sheet's number,
    and where they call it the court's number of the case (C.C. No.). One paper in error does not decide: all count. Pure."""
    out: dict[str, dict[str, list[tuple[int, int, str]]]] = {}
    for b, pages in texts.items():
        for fp, text in pages.items():
            flat = re.sub(r"\s+", " ", ascii_digits(text or ""))
            for what, pattern in (("court", _COURT_NO), ("sheet", _SHEET_NO)):
                for m in pattern.finditer(flat):
                    norm = normalise_report_no(re.sub(r"\s", "", m.group(1)))
                    if norm:
                        out.setdefault(norm, {"sheet": [], "court": []})[what].append((b, fp, m.group(0).strip()))
    return out


def is_court_no(norm: str | None, uses: dict[str, dict[str, list[tuple[int, int, str]]]]) -> bool:
    """The papers call this number the court's more often than a charge sheet's. Pure."""
    u = uses.get(norm or "")
    return u is not None and len(u["court"]) > len(u["sheet"])


def letter_i(norm: str | None, uses: dict[str, dict[str, list[tuple[int, int, str]]]]) -> tuple[str, tuple[int, int, str]] | None:
    """"I 79/03" typed as "179/03": the letter I before the number (Part I of the register) read as a 1. Only when the papers
    write the number with the letter I apart, and call the charge sheet by the shorter number more often. Pure."""
    if not norm or not re.match(r"1\d{1,4}/", norm):
        return None
    shorter = uses.get(norm[1:], {"sheet": []})["sheet"]
    apart = next((p for p in shorter if re.search(rf"\bI\s*[-–]?\s*{norm[1:].split('/')[0]}\s*/", p[2])), None)
    if apart is None or len(shorter) <= len(uses.get(norm, {"sheet": []})["sheet"]):
        return None
    serial, year = norm[1:].split("/")
    return f"I {serial}/{int(year) % 100:02d}", apart


def settle(answer: dict[str, Any], books: dict[int, int], texts: dict[int, dict[int, str]],
           known_ids: set[int]) -> tuple[list[dict[str, Any]], dict[int, list[tuple[int, int]]], list[str]]:
    """The model's answer after the checks: the charge sheets with their proved values and their stretches, the pages of
    no charge sheet for each file, and what was put right. `books`: id -> number of pages. Every page ends in exactly one
    place. Pure."""
    uses = number_uses(texts)
    owner: dict[tuple[int, int], int] = {}                    # page -> index of its charge sheet; -1: of none
    notes: list[str] = []
    sheets: list[dict[str, Any]] = []
    for cs in answer.get("charge_sheets", []):
        i, mine = len(sheets), 0
        for r in cs["ranges"]:
            for fp in range(max(1, r["first_page"]), min(books.get(r["book"], 0), r["last_page"]) + 1):
                if (r["book"], fp) in owner:
                    notes.append(f"book {r['book']} page {fp} was given to two charge sheets: it stays with the first")
                    continue
                owner[(r["book"], fp)] = i
                mine += 1
        if not mine:
            continue
        sheet: dict[str, Any] = {"same_as": cs["same_as"] if cs["same_as"] in known_ids else None, "titled": cs["titled"], "why": cs["why"][:300],
                                 "sent_up": cs["sent_up"][:40], "pieces": []}
        for what in ("number", "date", "fir"):
            v = cs[what]
            ok = proved(v, texts)
            if v["value"].strip() and not ok:
                notes.append(f"the {what} “{v['value']}” is not proved by the words on book {v['book']} page {v['page']}: it is left out")
            sheet[what] = v["value"].strip() if ok else None
            sheet[f"{what}_at"] = (v["book"], v["page"], v["quote"][:300]) if ok else None
        dates = find_dates(ascii_digits(sheet["date"])) if sheet["date"] else []
        sheet["date"] = dates[0].value if dates else None
        _right_number(sheet, cs, texts, uses, notes)
        sheets.append(sheet)
    if not sheets:
        return [], {}, ["no charge sheet was given"]
    for r in answer.get("outside", []):
        for fp in range(max(1, r["first_page"]), min(books.get(r["book"], 0), r["last_page"]) + 1):
            owner.setdefault((r["book"], fp), -1)
    outside: dict[int, list[tuple[int, int]]] = {}
    for b, n in books.items():
        left = [fp for fp in range(1, n + 1) if (b, fp) not in owner]
        if left:
            notes.append(f"{len(left)} pages of book {b} were not placed (first: page {left[0]}): they stay with the pages before them")
        at = next((owner[(b, fp)] for fp in range(1, n + 1) if owner.get((b, fp), -1) >= 0), 0)
        for fp in range(1, n + 1):
            if (b, fp) not in owner:
                owner[(b, fp)] = at
            elif owner[(b, fp)] >= 0:
                at = owner[(b, fp)]
        start = 1
        for fp in range(1, n + 1):
            here = owner[(b, fp)]
            if fp == n or owner[(b, fp + 1)] != here:
                if here == -1:
                    outside.setdefault(b, []).append((start, fp))
                else:
                    sheets[here]["pieces"].append((b, start, fp))
                start = fp + 1
    return [s for s in sheets if s["pieces"]], outside, notes


def _right_number(sheet: dict[str, Any], cs: dict[str, Any], texts: dict[int, dict[int, str]], uses: dict[str, dict[str, list[tuple[int, int, str]]]], notes: list[str]) -> None:
    """Two slips every such file has: the court's case number taken for the number of the charge sheet, and a form on which
    the year of the number was typed wrongly (146/01 on a form of 11/11/2002 that other papers call 146/02)."""
    court = cs.get("court_case") or {"value": "", "book": 0, "page": 0, "quote": ""}
    sheet["court_case_no"], sheet["court_case_at"] = (court["value"].strip(), (court["book"], court["page"], court["quote"][:300])) if proved(court, texts) else (None, None)
    norm = normalise_report_no(sheet["number"] or "")
    if sheet["number"] and (cs["number_kind"] == "court_case" or is_court_no(norm, uses)):
        notes.append(f"{sheet['number']} is the court's case number, not the number of the charge sheet")
        sheet["court_case_no"], sheet["court_case_at"] = sheet["court_case_no"] or sheet["number"], sheet["court_case_at"] or sheet["number_at"]
        sheet["number"] = sheet["number_at"] = None
    elif (one_is_i := letter_i(norm, uses)) is not None:
        notes.append(f"{sheet['number']} is {one_is_i[0]}: the letter I was typed as a 1 (other papers write “{one_is_i[1][2]}”)")
        sheet["number"], sheet["number_at"] = one_is_i
    elif norm and sheet["date"] and "/" in norm:
        serial, year = norm.split("/", 1)
        places = uses.get(f"{serial}/{sheet['date'].year}", {"sheet": []})["sheet"]
        if year != str(sheet["date"].year) and len({p[:2] for p in places}) >= 2:
            right = f"{serial}/{sheet['date'].year % 100:02d}"
            notes.append(f"the form bears {sheet['number']}, but its date is {sheet['date']:%d-%m-%Y} and {len(places)} other places call it {right}: {right} is taken")
            sheet["number"], sheet["number_at"] = right, places[0]


def label_of(sheet: dict[str, Any]) -> str:
    """The name of a charge sheet: its number, or, when no paper gives one, its date (never an invented number, never the
    court's case number). Pure."""
    if sheet["number"]:
        m = re.search(r"\d{1,5}\s*/\s*(?:19|20)?\d{2}\b", ascii_digits(sheet["number"]))
        if m:
            part = re.match(r"\s*(I+)\s*[-–]?\s*\d", sheet["number"])
            return "CS " + (f"{part.group(1)} " if part and " " in sheet["number"].strip() else "") + re.sub(r"\s", "", m.group(0))
        return f"CS {sheet['number'][:40]}"
    if sheet["date"]:
        return f"CS of {sheet['date']:%d-%m-%Y} (no number on the paper)"
    b, s, _e = sheet["pieces"][0]
    return f"CS at book {b} p. {s} (no number or date on the paper)"


# --------------------------------------------------------------------------- 4. main and supplementary (rules)
def relink(conn: Connection, case_id: int, hint: int | None = None) -> list[str]:
    """Within each FIR: the earliest charge sheet is the main one, every later one is supplementary to it. What a PERSON
    said stands. `hint`: the one the model took for the first, used only where the dates do not decide."""
    changed: list[str] = []
    for f in rows(conn, "SELECT id FROM fir WHERE case_id = :c ORDER BY id", {"c": case_id}):
        sheets = rows(conn, """SELECT cs.*, EXISTS (SELECT 1 FROM charge_sheet_extent e WHERE e.charge_sheet_id = cs.id AND e.start_signal ~* 'title “(supplementary|further)|paper calls it (supplementary|further)') AS titled
                               FROM charge_sheet cs WHERE cs.fir_id = :f AND NOT cs.known_from_summary_only AND cs.report_type IN ('original', 'supplementary', 'further', 'other')
                                 AND EXISTS (SELECT 1 FROM charge_sheet_extent e WHERE e.charge_sheet_id = cs.id)
                               ORDER BY cs.report_date NULLS LAST, cs.chain_seq, cs.id""", {"f": f["id"]})
        said = [s for s in sheets if s["confirmed_by"] and s["report_type"] == "original"]
        free = [s for s in sheets if not s["titled"] and not s["confirmed_by"]]
        if said:
            main = said[0]
        elif free:
            main = free[0]                                   # the earliest by date; without dates, by the order they were found
            hinted = next((s for s in free if s["id"] == hint), None)
            if hinted is not None and (hinted["report_date"] is None or main["report_date"] is None or hinted["report_date"] <= main["report_date"]):
                main = hinted
        else:
            continue                                         # only papers titled supplementary: the main one is not in the case yet
        if main["report_type"] != "original":
            execute(conn, "UPDATE charge_sheet SET report_type = 'original', supplements_id = NULL WHERE id = :i", {"i": main["id"]})
            changed.append(f"{main['label']}: main")
        for s in sheets:
            if s["id"] == main["id"] or s["confirmed_by"]:
                continue
            kind = "further" if s["report_type"] == "further" else "supplementary"
            if s["report_type"] != kind or s["supplements_id"] != main["id"]:
                execute(conn, "UPDATE charge_sheet SET report_type = :k, supplements_id = :m WHERE id = :i", {"k": kind, "m": main["id"], "i": s["id"]})
                changed.append(f"{s['label']}: {kind}")
        execute(conn, """DELETE FROM issue WHERE status = 'open' AND kind = 'supplement_without_original'
                         AND charge_sheet_id IN (SELECT id FROM charge_sheet WHERE fir_id = :f AND supplements_id IS NOT NULL)""", {"f": f["id"]})
    return changed


# --------------------------------------------------------------------------- the stage
def waiting_books(conn: Connection, case_id: int) -> list[dict[str, Any]]:
    """The charge sheet files that were read and whose values were not: they wait for this stage."""
    return rows(conn, """SELECT b.*, EXISTS (SELECT 1 FROM charge_sheet_extent e WHERE e.book_id = b.id AND e.confirmed_by IS NOT NULL) AS said FROM book b
                         WHERE b.case_id = :c AND b.kind = 'chargesheet' AND b.state NOT IN ('finished', 'failed')
                           AND EXISTS (SELECT 1 FROM page p JOIN page_ocr o ON o.page_id = p.id WHERE p.book_id = b.id)
                           AND NOT EXISTS (SELECT 1 FROM job j WHERE j.book_id = b.id AND j.kind = 'pipeline' AND (j.payload ->> 'phase') = '2')
                         ORDER BY b.id""", {"c": case_id})


def run(case_id: int) -> dict[str, Any]:
    """Decide the charge sheets of every waiting file of the case. Returns the numbers for the log."""
    s = get_settings()
    with unit_of_work("system:charge_sheets") as conn:
        waiting = waiting_books(conn, case_id)
        new = [b for b in waiting if not b["said"]]
        if not new:
            return {"files": len(waiting), "decided": 0, "note": "a person said the charge sheets of every file" if waiting else "no file waits",
                    "main_and_supplementary": relink(conn, case_id)}
        known = rows(conn, """SELECT cs.id, cs.label, cs.report_date, f.fir_no,
                                     (SELECT string_agg(DISTINCT a.name, '; ') FROM charge_sheet_accused a
                                      WHERE a.charge_sheet_id = cs.id AND a.list = 'SENT_UP' AND a.superseded_by IS NULL) AS sent_up,
                                     (SELECT string_agg(DISTINCT b.file_name, '; ') FROM charge_sheet_extent e JOIN book b ON b.id = e.book_id WHERE e.charge_sheet_id = cs.id) AS files
                              FROM charge_sheet cs JOIN fir f ON f.id = cs.fir_id
                              WHERE f.case_id = :c AND EXISTS (SELECT 1 FROM charge_sheet_extent e WHERE e.charge_sheet_id = cs.id AND NOT (e.book_id = ANY(:n)))
                              ORDER BY cs.id""", {"c": case_id, "n": [b["id"] for b in new]})
        text, texts = digest(conn, new, s.charge_sheets_digest_chars)
    content = [{"type": "text", "text": known_block(known)}, {"type": "text", "text": text}]
    books = {b["id"]: int(b["page_count"]) for b in new}
    stats: dict[str, Any] = {"files": len(waiting), "pages": sum(books.values()), "model": llm.model_name()}
    sheets: list[dict[str, Any]] = []
    outside: dict[int, list[tuple[int, int]]] = {}
    notes: list[str] = []
    for attempt in (1, 2):                                   # once more when the answer failed or gave nothing
        res = llm.complete_json(content, SCHEMA, effort=s.llm_effort_charge_sheets, max_tokens=64000, stable=RULES)
        with unit_of_work("system:charge_sheets") as conn:
            execute(conn, """INSERT INTO llm_call (case_id, purpose, model, input_tokens, output_tokens, stop_reason, rows_returned, rows_kept, error,
                                                  cache_read_tokens, cache_write_tokens)
                             VALUES (:c, 'charge_sheets', :m, :i, :o, :st, :r, 0, :e, :cr, :cw)""",
                    {"c": case_id, "m": res.model, "i": res.input_tokens, "o": res.output_tokens, "st": res.stop_reason,
                     "r": len((res.data or {}).get("charge_sheets", [])), "e": res.error, "cr": res.cache_read_tokens, "cw": res.cache_write_tokens})
        stats["attempts"] = attempt
        if res.data is not None:
            sheets, outside, notes = settle(res.data, books, texts, {k["id"] for k in known})
        if sheets:
            break
    with unit_of_work("system:charge_sheets") as conn:
        if not sheets:
            for b in new:
                raise_issue(conn, kind="report_assumed_for_file", severity="high", case_id=case_id, book_id=b["id"],
                            description=f"The charge sheets of this file could not be worked out from all the files together ({res.error or 'no usable answer'}). What the rules "
                                        "read from its own first page stands. Check it under Reports > “Charge sheets in a file”.", dedupe_key=f"sheets-not-decided:{b['id']}")
            return {**stats, "decided": 0, "note": "the model gave no usable answer: the rules' reading stands", "main_and_supplementary": relink(conn, case_id)}
        made = _apply(conn, case_id, new, sheets, outside, f"llm:{res.model}")
        for d in (res.data or {}).get("doubts", [])[:20]:
            if d["book"] in books and 1 <= d["page"] <= books[d["book"]]:
                raise_issue(conn, kind="charge_sheet_doubt", severity="normal", case_id=case_id, book_id=d["book"],
                            description=f"File page {d['page']}: {d['why'][:400]} (noted when the charge sheets were worked out; they were decided all the same).",
                            dedupe_key=f"sheet-doubt:{d['book']}:{d['page']}")
        changed = relink(conn, case_id, made[0]["charge_sheet_id"] if made and not known else None)
    from app.pipeline import s7b_heading_check, s7c_join_pages, s8b_llm

    for b in new:                                            # pages that stood outside every report had no label yet: they get one now
        with unit_of_work("system:llm_segments") as conn:
            s8b_llm.classify_pages(conn, b["id"])
        with unit_of_work("system:heading_check") as conn:
            s7b_heading_check.run(conn, b["id"])
            stats["pages_joined"] = stats.get("pages_joined", 0) + int(s7c_join_pages.run(conn, b["id"]).stats.get("joined", 0))
    with unit_of_work("system:charge_sheets") as conn:
        stats["statements_of_the_accused"] = len(s7c_join_pages.accused_statements(conn, case_id))
    return {**stats, "decided": len(made), "charge_sheets": made, "outside": {str(k): v for k, v in outside.items()}, "put_right": notes[:20], "main_and_supplementary": changed}


def _apply(conn: Connection, case_id: int, new: list[dict[str, Any]], sheets: list[dict[str, Any]], outside: dict[int, list[tuple[int, int]]], by: str) -> list[dict[str, Any]]:
    """Store what was decided, and move what was read from the files to it. `confirmed_by` stays empty: no person said it."""
    from app.services import charge_sheets as service

    ids = [b["id"] for b in new]
    before = [r["charge_sheet_id"] for r in rows(conn, "SELECT DISTINCT charge_sheet_id FROM charge_sheet_extent WHERE book_id = ANY(:b)", {"b": ids})]
    execute(conn, "DELETE FROM charge_sheet_extent WHERE book_id = ANY(:b)", {"b": ids})
    fir = _fir_of_case(conn, case_id, sheets, by)
    made = []
    for order, s in enumerate(sheets, start=1):
        label, norm = label_of(s), normalise_report_no(s["number"] or "")
        number = re.sub(r"^C[SC] ", "", label) if s["number"] else None
        own = service.find_fir(conn, case_id, s["fir"]) if s["fir"] else None
        fir_id = own["id"] if own else fir["id"]
        if s["same_as"]:
            row = one(conn, "SELECT * FROM charge_sheet WHERE id = :i", {"i": s["same_as"]})
        else:
            row = service.find_sheet(conn, fir_id, label, norm)
            if row is not None and not row["confirmed_by"]:
                execute(conn, """UPDATE charge_sheet SET label = :l, report_no = :no, report_no_norm = :norm, report_date = :d, chain_seq = :seq, suggested_by = :by WHERE id = :i""",
                        {"l": label, "no": number, "norm": norm, "d": s["date"], "seq": order, "by": by, "i": row["id"]})
        if row is None:
            row = one(conn, """INSERT INTO charge_sheet (fir_id, label, report_no, report_no_norm, report_date, report_type, chain_seq, suggested_by)
                               VALUES (:f, :l, :no, :norm, :d, 'other', :seq, :by) RETURNING *""",
                      {"f": fir_id, "l": label, "no": number, "norm": norm, "d": s["date"], "seq": order, "by": by})
        assert row is not None
        _note(conn, row["id"], "court_case_no", [(s["court_case_no"], s["court_case_at"])] if s["court_case_no"] else [], by)
        _note(conn, row["id"], "sent_up", [(n.strip()[:200], None) for n in s["sent_up"] if n.strip()], by, replace=not s["same_as"])
        signal = SIGNAL + (f"; the paper calls it {s['titled']}" if s["titled"] in ("supplementary", "further") else "")
        proof = s["number_at"] or s["date_at"] or s["fir_at"]
        for b, first, last in s["pieces"]:
            here = proof if proof and proof[0] == b and first <= proof[1] <= last else None
            execute(conn, """INSERT INTO charge_sheet_extent (charge_sheet_id, book_id, start_page, end_page, start_signal, start_evidence_page, start_evidence_text, score, suggested_by)
                             VALUES (:cs, :b, :s, :e, :sig, :ep, :et, 0.8, :by)""",
                    {"cs": row["id"], "b": b, "s": first, "e": last, "sig": f"{signal}: {s['why']}"[:500], "ep": here[1] if here else None, "et": here[2] if here else None, "by": by})
        made.append({"charge_sheet_id": row["id"], "label": row["label"] if s["same_as"] else label, "date": str(s["date"]) if s["date"] else None,
                     "pages": [f"book {b} pp. {a}-{z}" for b, a, z in s["pieces"]], "sent_up": s["sent_up"], "why": s["why"]})
    for b in new:
        service.mark_outside(conn, b["id"], outside.get(b["id"], []), by, person=False)
        service.rehome(conn, case_id, b["id"])
        execute(conn, """DELETE FROM issue WHERE book_id = :b AND status = 'open'
                         AND kind IN ('report_assumed_for_file', 'fir_number_not_read', 'supplement_without_original')""", {"b": b["id"]})
    service.drop_empty(conn, before)
    return made


def _note(conn: Connection, cs_id: int, kind: str, values: list[tuple[str, tuple[int, int, str] | None]], by: str, replace: bool = True) -> None:
    if replace and values:
        execute(conn, "DELETE FROM charge_sheet_note WHERE charge_sheet_id = :i AND kind = :k", {"i": cs_id, "k": kind})
    for value, at in values:
        execute(conn, """INSERT INTO charge_sheet_note (charge_sheet_id, kind, value, book_id, file_page, quote, created_by)
                         VALUES (:i, :k, :v, :b, :p, :q, :by) ON CONFLICT (charge_sheet_id, kind, value) DO NOTHING""",
                {"i": cs_id, "k": kind, "v": value, "b": at[0] if at else None, "p": at[1] if at else None, "q": at[2] if at else None, "by": by})


def _fir_of_case(conn: Connection, case_id: int, sheets: list[dict[str, Any]], by: str) -> dict[str, Any]:
    """The FIR of a charge sheet whose own paper gives none: the one most of the new charge sheets name, else the one the
    case already has. A number of another case does not come here: its papers are outside."""
    from app.services.charge_sheets import find_fir

    said = [s["fir"] for s in sheets if s["fir"] and fir_key(s["fir"])]
    for written in dict.fromkeys(said):                       # every FIR a charge sheet proves is in the case, once
        if find_fir(conn, case_id, written) is None:
            execute(conn, "INSERT INTO fir (case_id, fir_no, created_by) VALUES (:c, :n, :by)", {"c": case_id, "n": written, "by": by})
    votes = sorted(said, key=lambda w: -sum(same_fir(fir_key(w), fir_key(o)) for o in said))
    found = find_fir(conn, case_id, votes[0]) if votes else None
    if found is None:
        found = one(conn, """SELECT f.* FROM fir f ORDER BY (f.case_id <> :c), (f.fir_no = '[not stated]'),
                               (NOT EXISTS (SELECT 1 FROM charge_sheet cs JOIN charge_sheet_extent e ON e.charge_sheet_id = cs.id WHERE cs.fir_id = f.id)), f.id LIMIT 1""", {"c": case_id})
        if found is None or found["case_id"] != case_id:
            found = one(conn, "INSERT INTO fir (case_id, fir_no, created_by) VALUES (:c, '[not stated]', :by) RETURNING *", {"c": case_id, "by": by})
    assert found is not None
    return found
