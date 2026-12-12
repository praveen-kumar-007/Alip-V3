"""The index tally (step 4 of the work agreed on 1 December 2026, D-28): for every paper the charge sheet's own
index lists, was it found among the uploaded files, where, and on what ground?

The index is the police's statement of what they filed. It is NOT used to label pages (the user's instruction: a
charge sheet with no index must work the same). It is used the other way round: after the files have been read
by themselves, each index row is looked for in what was read.

How a row is looked for, by exact rules only (no model):
  * a row that names a seizure memo or panchnama by its number  -> the memo of that number;
  * a row that is a person's statement (or just a person's name, as the list of statements is written)
                                                              -> the statement of that person; the same date makes it FOUND;
  * a row that is an arrest form of a named person             -> the arrest record of that person;
  * any other row                                              -> a document of the same date whose title reads alike: PROBABLE only.
A row found on a certain ground is FOUND; on a likeness, PROBABLE (a person confirms); otherwise NOT_FOUND, which
means "not found in the files uploaded so far": a volume not yet uploaded shows up exactly here.

The police's own serial mark (2 December 2026). The person who types a copy records, at the head of a page, what is
written there by hand; among it the serial of the index line the paper belongs to ("[handwritten:] S. No 97",
"Sr. 107", "S-146"). A page that carries the serial of a line IS a page of that paper on the police's own showing:
FOUND. It is the ground that works where a name does not: the handwritten statements of the first real case are typed
with names that could not be read with certainty ("Vitthal Ramkrushna Hudke" for the index's "Hulke"), and each
carries its serial.

The sheet number written on a page is NOT a ground, and the page range and count of the index are not compared: on the
first real file the sheet numbers on the pages and the sheets the index counts in are two different numberings.
"""

from __future__ import annotations

import re
from typing import Any

from rapidfuzz import fuzz
from sqlalchemy import Connection

from app.db.session import execute, rows
from app.domain.text import norm_for_compare
from app.domain.values import find_report_numbers, first_date
from app.pipeline.common import StageResult, page_texts

_MEMO = re.compile(r"(?:seizure\s+memo|panchnama)\s*(?:no\b\.?)?\s*[-–:]?\s*[\[\(]?\s*([0-9]{1,3})\s*[\]\)]?", re.IGNORECASE)   # also "Seizure Memo No. - 1"
_HONORIFIC = re.compile(r"\b(?:shri|smt|sau|ku|kum|mr|mrs|ms|dr|late)\b\.?", re.IGNORECASE)
_STATEMENT = re.compile(r"^\s*(?:further\s+|supplementary\s+)?statement\s+(?:of|given\s+by)\s+(?:the\s+)?(.+?)(?:\s+to\s+the\b.*|\s+and\s+the\b.*|[.]?\s*$)", re.IGNORECASE)
_ARREST = re.compile(r"^(.+?),?\s+arrest\s+form\b", re.IGNORECASE)
_NOT_A_NAME = re.compile(r"\b(letter|copy|copies|memo|panchnama|report|form|notice|statement|application|certificate|register|list|"
                         r"bank|company|ltd|office|police|court|order|receipt|xerox|file|documents?|papers?)\b|[0-9]", re.IGNORECASE)


def person_key(name: str) -> str:
    """A name as it is compared: honorifics, initials' dots and case set aside, the words kept in order."""
    return re.sub(r"\s+", " ", re.sub(r"[^a-z ]", " ", _HONORIFIC.sub(" ", norm_for_compare(name)))).strip()


def same_person(a: str, b: str) -> bool:
    """Do two written names denote one person? The family name (last word) must agree closely and the whole names
    must read alike; "Bhaurao Vishwanath Aswar" and "B. V. Aswar" agree, two different first names with one family name do not."""
    ka, kb = person_key(a), person_key(b)
    if not ka or not kb:
        return False
    wa, wb = ka.split(), kb.split()
    if fuzz.ratio(wa[-1], wb[-1]) < 85:
        return False
    ga, gb = wa[:-1], wb[:-1]                               # the given names
    if not ga or not gb:
        return False                                        # a family name alone does not tell one person from a relative
    short, long_ = (ga, gb) if len(ga) <= len(gb) else (gb, ga)

    def agree(w: str, x: str) -> bool:                      # the same word, a spelling of it, or its initial
        return fuzz.ratio(w, x) >= 82 or (len(w) == 1 and x.startswith(w)) or (len(x) == 1 and w.startswith(x))

    return all(any(agree(w, x) for x in long_) for w in short)


def classify_row(particulars: str) -> tuple[str, str | None]:
    """What kind of row of the index this is, and the name or number it turns on. Pure."""
    text = " ".join(particulars.split())
    m = _MEMO.search(text)
    if m:
        return "memo", m.group(1)
    m = _ARREST.match(text)
    if m:
        return "arrest", m.group(1).strip()
    m = _STATEMENT.match(text)
    if m:
        return "statement", m.group(1).strip(" ,.")
    words = text.strip(" .").split()
    if 2 <= len(words) <= 6 and not _NOT_A_NAME.search(text) and all(w[:1].isupper() or w.lower() in ("alias", "s/o", "d/o", "w/o") for w in words):
        return "statement", text.strip(" .")             # the list of statements gives each witness by name alone
    return "document", None


# The police's own marks, as the person who typed the copy recorded them at the head of a page:
#   "[handwritten:] S. No 97"   "[handwritten:] Sr. 107 [as read]"   the serial of the index line the paper belongs to
#   "[handwritten sheet no.:] 267"                                   the sheet number the index counts in
# Only a mark inside such a typist's note is taken: "Sr. No." is also the heading of half the tables in a charge sheet.
_SERIAL_MARK = re.compile(r"\[hand-?\s?written[^\]]{0,40}\]\s*(?:S\.?\s*No\.?|Sr\.?(?:\s*No\.?)?)\s*([0-9]{1,3})\b", re.IGNORECASE)
# "[handwritten:] S-146", or the mark one note further on: "[handwritten:] [handwritten sheet no.:] 458 / S-146".
# A run of specimen marks ("S-1 to S-6") is not a serial.
_SERIAL_DASH = re.compile(r"\[hand-?\s?written[^\]]{0,40}\][\s\S]{0,130}?(?<![A-Za-z0-9-])(?<!to )S\s?-\s?([0-9]{1,3})\b(?!\s*(?:to\b|-|,))", re.IGNORECASE)


def consistent_marks(marks: list[dict[str, Any]], reach: int = 15, tolerance: int = 15) -> list[dict[str, Any]]:
    """The serial marks that agree with their neighbours. The papers of a charge sheet lie in the order of its index,
    so the serials on neighbouring pages are close to one another. A mark far from those around it is something else
    written at the head of a page (a specimen sheet marked "S-1" among papers of the 130s) and is dropped. A mark with
    fewer than two marked pages near it cannot be judged and is kept. Pure."""
    out = []
    for m in marks:
        if m["serial"] is None:
            continue
        near = sorted(o["serial"] for o in marks if o is not m and o["serial"] is not None and o["book_id"] == m["book_id"]
                      and abs(o["page"] - m["page"]) <= reach)
        if len(near) >= 2 and abs(m["serial"] - near[len(near) // 2]) > tolerance:
            continue
        out.append(m)
    return out
_SHEET_MARK = re.compile(r"\[hand-?\s?written\s+sheet\s+no\.?\s*:?\s*\]\s*([0-9]{1,4})\b", re.IGNORECASE)
HEAD_CHARS = 700


def page_marks(text: str) -> tuple[int | None, int | None]:
    """(index serial, police sheet number) written by hand at the head of a page, as the typed copy records them. Pure.
    The serial is written in three ways on the first real file: "S. No 97", "Sr. 107" and "S-146"."""
    head = text[:HEAD_CHARS]
    serial, sheet = _SERIAL_MARK.search(head) or _SERIAL_DASH.search(head), _SHEET_MARK.search(head)
    return (int(serial.group(1)) if serial else None, int(sheet.group(1)) if sheet else None)


def find_by_marks(row: dict[str, Any], marks: list[dict[str, Any]]) -> dict[str, Any] | None:
    """An index line located by the police's own mark on a page: the SERIAL of the line, written by hand at the head of
    the paper. Pure. None when no page carries it.

    The sheet number written on a page is NOT used. On the first real file the page marked "S. No 97" carries sheet
    267 while the index gives line 97 the sheet 381, and the statements carry sheets 442-480 where the index gives
    707-738: the two count differently, so a sheet number proves nothing about which line a page belongs to (a first
    version of this rule, of 2 December 2026, used it and placed a statement under a line of bank letters)."""
    serial = int(row["serial_no"]) if str(row.get("serial_no") or "").isdigit() else None
    hits = [m for m in marks if serial is not None and m["serial"] == serial]
    if not hits:
        return None
    book = max({m["book_id"] for m in hits}, key=lambda b: len([m for m in hits if m["book_id"] == b]))
    every = sorted(m["page"] for m in hits if m["book_id"] == book)
    # Pages that follow one another are one place. The same serial at two places apart is not one paper on the face of
    # it (a specimen sheet marked "S-3" is not line 3 of the index): then the first place is proposed, not asserted.
    places: list[list[int]] = []
    for p in every:
        if places and p - places[-1][-1] <= 3:
            places[-1].append(p)
        else:
            places.append([p])
    pages = places[0]
    elsewhere = "; the same mark also stands at file " + ", ".join(f"p. {r[0]}" if r[0] == r[-1] else f"pp. {r[0]}-{r[-1]}" for r in places[1:4]) + ", so check" \
        if len(places) > 1 else ""
    return {"result": "PROBABLE" if len(places) > 1 or len({m["book_id"] for m in hits}) > 1 else "FOUND", "book_id": book, "page": pages[0], "page_end": pages[-1],
            "how": f"the page carries the index serial number {serial} in handwriting" + elsewhere}

_FORM = re.compile(r"^\s*charge\s*-?\s*sheet\b", re.IGNORECASE)
_FIR = re.compile(r"^\s*(?:first\s+information\s+report|f\.?\s?i\.?\s?r\.?)\b", re.IGNORECASE)
_COMPLAINT = re.compile(r"^\s*complaint\b.{0,40}?\bby\s+(.+?)\s*[.]?\s*$", re.IGNORECASE)


def find_named_part(row: dict[str, Any], parts: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The papers the index names by their own number or by their maker: the charge-sheet form and an FIR by number,
    a complaint by the person who lodged it. Pure. `parts` are the labelled papers of those parts, each with the
    report numbers written on its first page (`numbers`) or the person named for it (`person`)."""
    text = " ".join((row.get("particulars") or "").split())
    wanted = {n for _w, n, _p in find_report_numbers(text)}
    for pattern, code, what in ((_FORM, "M02", "charge-sheet form"), (_FIR, "M03", "first information report")):
        if pattern.match(text) and wanted:
            hit = next((p for p in parts if p["code"] == code and wanted & p["numbers"]), None)
            if hit:
                return {"result": "FOUND", "book_id": hit["book_id"], "page": hit["page"], "page_end": hit["page_end"],
                        "how": f"the {what} that carries the same number ({sorted(wanted & hit['numbers'])[0]})"}
    m = _COMPLAINT.match(text)
    if m:
        hit = next((p for p in parts if p["code"] == "M11" and p.get("person") and same_person(m.group(1), p["person"])), None)
        if hit:
            return {"result": "FOUND", "book_id": hit["book_id"], "page": hit["page"], "page_end": hit["page_end"],
                    "how": f"the written complaint of the same person ({hit['person']})"}
    return None


def find_row(row: dict[str, Any], memos: list[dict[str, Any]], statements: list[dict[str, Any]], arrests: list[dict[str, Any]],
             documents: list[dict[str, Any]], marks: list[dict[str, Any]] | None = None, parts: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Where one index row was found: {'result', 'book_id', 'page', 'page_end', 'how'}. Pure.
    The police's own marks on the pages come first (`marks`); then the grounds read from the papers themselves."""
    # In order of strength: what the paper itself shows for certain (its memo number, its maker and date, its own
    # number); then the police's serial mark on the page; then what only reads alike.
    named = find_named_part(row, parts) if parts else None
    if named:
        return named
    found = _find_by_content(row, memos, statements, arrests, documents)
    if found["result"] == "FOUND":
        return found
    by_mark = find_by_marks(row, marks) if marks else None
    return by_mark or found


def _find_by_content(row: dict[str, Any], memos: list[dict[str, Any]], statements: list[dict[str, Any]], arrests: list[dict[str, Any]],
                     documents: list[dict[str, Any]]) -> dict[str, Any]:
    kind, key = classify_row(row["particulars"] or "")
    written = first_date(row.get("doc_date_as_written") or "")
    on = written.value if written else None
    none = {"result": "NOT_FOUND", "book_id": None, "page": None, "page_end": None, "how": "not found in the files uploaded so far"}
    if kind == "memo":
        hit = next((m for m in memos if m["memo_no"] == key), None)
        if hit:
            return {"result": "FOUND", "book_id": hit["book_id"], "page": hit["start_page"], "page_end": hit["end_page"],
                    "how": f"seizure memo / panchnama of the same number ({key})"}
        return {**none, "how": f"no memo numbered {key} was read in the files uploaded so far"}
    if kind in ("statement", "arrest") and key:
        pool = statements if kind == "statement" else arrests
        what = "statement" if kind == "statement" else "arrest record"
        named = [s for s in pool if same_person(key, s["person"] or "")]
        dated = [s for s in named if on is not None and s["on"] == on]
        if dated:
            s = dated[0]
            return {"result": "FOUND", "book_id": s["book_id"], "page": s["page"], "page_end": s["page_end"],
                    "how": f"{what} of the same person ({s['person']}), same date"}
        if named:
            s = named[0]
            why = "the date was not read" if s["on"] is None or on is None else f"its date is {s['on'].strftime('%d/%m/%Y')}"
            return {"result": "PROBABLE", "book_id": s["book_id"], "page": s["page"], "page_end": s["page_end"],
                    "how": f"{what} of the same person ({s['person']}); {why}"}
        return {**none, "how": f"no {what} of this person was read in the files uploaded so far"}
    # any other paper: the same date and a title that reads alike, proposed only
    wanted = norm_for_compare(row["particulars"] or "")
    best: tuple[float, dict[str, Any]] | None = None
    for d in documents:
        if on is not None and d["on"] != on:
            continue
        score = fuzz.token_set_ratio(wanted, norm_for_compare(d["title"] or ""))
        if score >= (60 if on is not None else 85) and (best is None or score > best[0]):
            best = (score, d)
    if best:
        d = best[1]
        return {"result": "PROBABLE", "book_id": d["book_id"], "page": d["page"], "page_end": d["page_end"],
                "how": ("same date and a title that reads alike" if on is not None else "a title that reads alike") + f": “{(d['title'] or '')[:120]}”"}
    return none


def run(conn: Connection, case_id: int) -> StageResult:
    items = rows(conn, """SELECT i.id, i.particulars, i.doc_date_as_written, i.serial_no, i.printed_page, i.printed_page_to, i.found_how AS how_before
                          FROM document_index_item i JOIN book b ON b.id = i.book_id
                          WHERE b.case_id = :c AND i.confirmed_by IS NULL ORDER BY i.id""", {"c": case_id})
    if not items:
        return StageResult("index_tally", {"index_rows": 0, "note": "no index was read in this case; nothing depends on one"})
    memos = rows(conn, "SELECT memo_no, book_id, start_page, end_page FROM seizure WHERE case_id = :c AND start_page IS NOT NULL", {"c": case_id})
    statements = rows(conn, """SELECT maker AS person, recorded_on AS "on", book_id, coalesce(start_page, page_ref) AS page, end_page AS page_end
                               FROM statement WHERE case_id = :c AND superseded_by IS NULL AND maker NOT LIKE '[%' ORDER BY book_id, page_ref""", {"c": case_id})
    arrests = rows(conn, """SELECT person_name AS person, event_date AS "on", book_id, page_ref AS page, NULL::int AS page_end
                            FROM custody_event WHERE case_id = :c AND superseded_by IS NULL AND person_name NOT LIKE '[%' ORDER BY book_id, page_ref""", {"c": case_id})
    documents = rows(conn, """SELECT title, doc_date AS "on", book_id, coalesce(start_page, page_ref) AS page, end_page AS page_end
                              FROM annexure_document WHERE case_id = :c AND superseded_by IS NULL ORDER BY book_id, page_ref""", {"c": case_id})
    # the police's own serial and sheet numbers, where the typed copy records them at the head of a page
    marks: list[dict[str, Any]] = []
    index_pages = {(r["book_id"], r["index_file_page"]) for r in rows(conn, """SELECT DISTINCT i.book_id, i.index_file_page FROM document_index_item i
                                                                           JOIN book b ON b.id = i.book_id WHERE b.case_id = :c""", {"c": case_id})}
    parts: list[dict[str, Any]] = []
    for b in rows(conn, "SELECT id FROM book WHERE case_id = :c ORDER BY id", {"c": case_id}):
        texts = page_texts(conn, b["id"])
        for fp, t in texts.items():
            serial, sheet = page_marks(t["text"])
            if (serial is not None or sheet is not None) and (b["id"], fp) not in index_pages:
                marks.append({"book_id": b["id"], "page": fp, "serial": serial, "sheet": sheet})
        # the charge-sheet form and the FIRs, each with the report numbers written on its first page
        for s in rows(conn, """SELECT code, start_page, end_page FROM segment_span WHERE book_id = :b AND parent_span_id IS NULL
                               AND code IN ('M02', 'M03') ORDER BY start_page, id""", {"b": b["id"]}):
            head = texts.get(s["start_page"], {}).get("text", "")[:2500]
            parts.append({"code": s["code"], "book_id": b["id"], "page": s["start_page"], "page_end": s["end_page"],
                          "numbers": {n for _w, n, _p in find_report_numbers(head)}})
    for r in rows(conn, """SELECT c.person_name, c.book_id, coalesce(s.start_page, c.page_ref) AS page, s.end_page AS page_end
                           FROM complainant c LEFT JOIN segment_span s ON s.id = c.span_id AND s.code = 'M11'
                           WHERE c.case_id = :c AND c.superseded_by IS NULL AND c.person_name NOT LIKE '[%' ORDER BY (s.id IS NULL), c.book_id, c.page_ref""",
                  {"c": case_id}):
        parts.append({"code": "M11", "book_id": r["book_id"], "page": r["page"], "page_end": r["page_end"], "numbers": set(), "person": r["person_name"]})
    marks = consistent_marks(marks)
    counts = {"FOUND": 0, "PROBABLE": 0, "NOT_FOUND": 0}
    by_marks = kept_from_model = 0
    for it in items:
        got = find_row(it, memos, statements, arrests, documents, marks, parts)
        by_marks += "index serial number" in got["how"]
        before = it["how_before"] or ""
        if got["result"] == "NOT_FOUND" and ("placed by the language model" in before or "could not place it either" in before):
            # Where no rule finds the line, what the language model said about it stands (its placing, or that it could not
            # place it): it was paid for, and asking again while nothing has changed would give the same answer.
            kept_from_model += "placed by the language model" in before
            counts["PROBABLE" if "placed by the language model" in before else "NOT_FOUND"] += 1
            continue
        counts[got["result"]] += 1
        execute(conn, """UPDATE document_index_item SET found_result = :r, found_book_id = :b, found_page = :p, found_page_end = :pe, found_how = :how
                         WHERE id = :id""", {"r": got["result"], "b": got["book_id"], "p": got["page"], "pe": got["page_end"], "how": got["how"], "id": it["id"]})
    return StageResult("index_tally", {"index_rows": len(items), "found": counts["FOUND"], "probable": counts["PROBABLE"],
                                       "not_found_in_the_uploaded_files": counts["NOT_FOUND"],
                                       "located_by_the_police_marks_on_the_pages": by_marks, "pages_carrying_a_mark": len(marks),
                                       "placings_of_the_language_model_kept": kept_from_model,
                                       "looked_in": {"memos": len(memos), "statements": len(statements), "arrest_records": len(arrests), "documents": len(documents)}})
