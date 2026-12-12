"""Which charge sheets a file holds, said by a PERSON (D-48, 10 December 2026).

The rules read a charge sheet's first page by its title and number. On a case like the one of the user's own schema paper
(one FIR, six charge sheets) that is not enough: the number is left blank on some forms, one file holds two charge sheets,
one charge sheet lies in two files, and a file can hold copies of another charge sheet's pages or papers of another case.
So the person who uploads says it: for each stretch of pages, the charge sheet (number or name, main or supplementary,
date, FIR). It can be said at upload, before anything is read, or afterwards: then every label and every value already
read is moved to the charge sheet its PAGE belongs to. Nothing is read again and no model is called.
"""

from __future__ import annotations

import re
from datetime import date
from typing import Any

from sqlalchemy import Connection
from sqlalchemy.exc import DBAPIError

from app.core.audit import audit
from app.core.security import User
from app.db.session import execute, one, rows
from app.domain.firs import fir_key, same_fir
from app.domain.values import normalise_report_no
from app.services.books import Refused

KINDS = ("original", "supplementary", "further")


def find_fir(conn: Connection, case_id: int, written: str) -> dict[str, Any] | None:
    """The FIR of the case that this number names, however it is written: "I-119/2002" = "I-C.R. No. 119/02"."""
    exact = one(conn, "SELECT * FROM fir WHERE case_id = :c AND fir_no = :n", {"c": case_id, "n": written.strip()})
    if exact:
        return exact
    key = fir_key(written)
    if key is None:
        return None
    same = [f for f in rows(conn, "SELECT * FROM fir WHERE case_id = :c ORDER BY id", {"c": case_id}) if same_fir(key, fir_key(f["fir_no"]))]
    return same[0] if len(same) == 1 else None


def _label(name: str) -> tuple[str, str | None, str | None]:
    """(label, number as written, number normalised): "146/02" -> "CS 146/02"; "CC 876/06" and "CS 2008" stay as given."""
    name = re.sub(r"\s+", " ", name).strip()
    m = re.search(r"\d{1,5}\s*/\s*(?:19|20)?\d{2}\b", name)
    number = re.sub(r"\s", "", m.group(0)) if m else None
    label = f"CS {name}" if re.fullmatch(r"\d[\d\s/]*", name) else name
    return label, number, normalise_report_no(number) if number else None


def find_sheet(conn: Connection, fir_id: int, label: str, norm: str | None) -> dict[str, Any] | None:
    """The charge sheet of this FIR already in the case under that name or number (a charge sheet lying in two files)."""
    for s in rows(conn, "SELECT * FROM charge_sheet WHERE fir_id = :f ORDER BY id", {"f": fir_id}):
        prefix = label.split(" ")[0].upper() if not label[:1].isdigit() else "CS"
        if s["label"].strip().lower() == label.lower() or (norm and s["report_no_norm"] == norm and s["label"].split(" ")[0].upper() == prefix):
            return s
    return None


def check(pieces: list[dict[str, Any]], page_count: int) -> tuple[list[dict[str, Any]], list[tuple[int, int]]]:
    """The pieces in page order, checked, and the stretches of pages that belong to none of them. Pure."""
    if not pieces:
        raise Refused("Give at least one charge sheet.", status=422)
    out = []
    for p in pieces:
        name = (p.get("name") or "").strip()
        if not name:
            raise Refused("Give each charge sheet its number, or a name when the paper has no number (for example “CS 2008”).", status=422)
        if p.get("kind") not in KINDS:
            raise Refused(f"Say for “{name}” whether it is the main charge sheet or a supplementary one.", status=422)
        first, last = int(p.get("start_page") or 1), int(p.get("end_page") or page_count)
        if not 1 <= first <= last <= page_count:
            raise Refused(f"“{name}”: the pages must run from 1 to {page_count}, the first before the last.", status=422)
        out.append({**p, "name": name, "start_page": first, "end_page": last})
    out.sort(key=lambda p: p["start_page"])
    gaps, at = [], 1
    for p in out:
        if p["start_page"] < at:
            raise Refused(f"Page {p['start_page']} is given to two charge sheets. Each page can belong to one only.", status=422)
        if p["start_page"] > at:
            gaps.append((at, p["start_page"] - 1))
        at = p["end_page"] + 1
    if at <= page_count:
        gaps.append((at, page_count))
    return out, gaps


def declare(conn: Connection, user: User, case_id: int, book_id: int, pieces: list[dict[str, Any]]) -> dict[str, Any]:
    """The person's word on which charge sheets this file holds. Replaces what the file was put under before."""
    book = one(conn, "SELECT * FROM book WHERE id = :b AND case_id = :c", {"b": book_id, "c": case_id})
    if book is None or book["kind"] != "chargesheet":
        raise Refused("No such charge sheet file in this case.", status=404)
    if book["state"] == "finished":
        raise Refused("This file is marked finished. An administrator must reopen it first.")
    read = one(conn, "SELECT 1 AS x FROM page p JOIN page_ocr o ON o.page_id = p.id WHERE p.book_id = :b LIMIT 1", {"b": book_id}) is not None
    if one(conn, "SELECT 1 AS x FROM job WHERE book_id = :b AND status = 'running'", {"b": book_id}) or (
            read and one(conn, "SELECT 1 AS x FROM job WHERE case_id = :c AND status = 'running'", {"c": case_id})):
        raise Refused("A job of this case is running. Wait for it to end, then say it again.")
    pieces, gaps = check(pieces, book["page_count"])
    before = rows(conn, """SELECT e.start_page, e.end_page, cs.id AS charge_sheet_id, cs.label, cs.report_type, f.fir_no FROM charge_sheet_extent e
                           JOIN charge_sheet cs ON cs.id = e.charge_sheet_id JOIN fir f ON f.id = cs.fir_id WHERE e.book_id = :b ORDER BY e.start_page""", {"b": book_id})
    execute(conn, "DELETE FROM charge_sheet_extent WHERE book_id = :b", {"b": book_id})
    made: list[dict[str, Any]] = []
    # the main charge sheet first, whatever its place in the file: the others are supplementary to it
    for p in sorted(pieces, key=lambda p: (p["kind"] != "original", p["start_page"])):
        cs = _sheet_for(conn, user, case_id, p)
        execute(conn, """INSERT INTO charge_sheet_extent (charge_sheet_id, book_id, start_page, end_page, start_signal, score, suggested_by, confirmed_by, confirmed_at)
                         VALUES (:cs, :b, :s, :e, 'said by the person who knows the file', 1, :u, :u, now())""",
                {"cs": cs["id"], "b": book_id, "s": p["start_page"], "e": p["end_page"], "u": user.username})
        made.append({"charge_sheet_id": cs["id"], "label": cs["label"], "report_type": cs["report_type"], "start_page": p["start_page"], "end_page": p["end_page"]})
    mark_outside(conn, book_id, gaps, user.username, person=True)
    moved = rehome(conn, case_id, book_id) if read else {}
    gone = drop_empty(conn, [b["charge_sheet_id"] for b in before])
    execute(conn, """DELETE FROM issue WHERE book_id = :b AND status = 'open' AND kind IN ('report_assumed_for_file', 'fir_number_not_read', 'supplement_without_original')""", {"b": book_id})
    out = {"book_id": book_id, "charge_sheets": sorted(made, key=lambda m: m["start_page"]), "pages_of_no_charge_sheet": gaps, "moved": moved, "reports_removed": gone}
    audit(conn, actor=user.username, actor_role=user.role, action="book.charge_sheets", entity="book", entity_id=book_id, case_id=case_id, before={"charge_sheets": before}, after=out)
    return out


def _sheet_for(conn: Connection, user: User, case_id: int, p: dict[str, Any]) -> dict[str, Any]:
    label, number, norm = _label(p["name"])
    written = (p.get("fir_no") or "").strip()
    if written:
        fir = find_fir(conn, case_id, written) or one(conn, "INSERT INTO fir (case_id, fir_no, created_by) VALUES (:c, :n, :u) RETURNING *",
                                                      {"c": case_id, "n": written, "u": user.username})
    else:
        known = rows(conn, "SELECT * FROM fir WHERE case_id = :c AND fir_no <> '[not stated]' ORDER BY id", {"c": case_id})
        if len(known) != 1:
            raise Refused(f"Give the FIR number for “{label}”: " + ("this case has none yet." if not known else "this case has more than one."), status=422)
        fir = known[0]
    assert fir is not None
    when: date | None = p.get("report_date")
    cs = find_sheet(conn, fir["id"], label, norm)
    # the main charge sheet a PERSON named comes first; one the machine only supposed never stands in a person's way
    main = one(conn, """SELECT id, label, confirmed_by FROM charge_sheet WHERE fir_id = :f AND report_type = 'original' AND id <> :me
                        ORDER BY (confirmed_by IS NULL), report_date NULLS LAST, id LIMIT 1""", {"f": fir["id"], "me": cs["id"] if cs else 0})
    kind, parent = p["kind"], None
    if kind != "original":
        if main is None:
            raise Refused(f"“{label}” is said to be supplementary, but the main charge sheet of FIR {fir['fir_no']} is not in the case yet. "
                          "Upload the main charge sheet first, or name it in this file too.", status=422)
        parent = main["id"]
    elif main is not None and main["confirmed_by"]:
        raise Refused(f"FIR {fir['fir_no']} already has a main charge sheet: {main['label']}. Choose supplementary for “{label}”.", status=422)
    if cs is None:
        cs = one(conn, """INSERT INTO charge_sheet (fir_id, label, report_no, report_no_norm, report_date, report_type, supplements_id, chain_seq, suggested_by, confirmed_by, confirmed_at)
                          VALUES (:f, :l, :no, :norm, :d, :t, :sup, (SELECT coalesce(max(chain_seq), 0) + 1 FROM charge_sheet WHERE fir_id = :f), :u, :u, now()) RETURNING *""",
                 {"f": fir["id"], "l": label, "no": number, "norm": norm, "d": when, "t": kind, "sup": parent, "u": user.username})
    else:
        cs = one(conn, """UPDATE charge_sheet SET label = :l, report_no = coalesce(:no, report_no), report_no_norm = coalesce(:norm, report_no_norm), report_date = coalesce(:d, report_date),
                                 report_type = :t, supplements_id = :sup, confirmed_by = :u, confirmed_at = now() WHERE id = :i RETURNING *""",
                 {"l": label, "no": number, "norm": norm, "d": when, "t": kind, "sup": parent, "u": user.username, "i": cs["id"]})
    assert cs is not None
    return cs


OUTSIDE = "belongs to no charge sheet of this case"


def mark_outside(conn: Connection, book_id: int, gaps: list[tuple[int, int]], by: str, *, person: bool) -> None:
    """Pages left out of every charge sheet (papers of another case): labelled "Other papers" (X01), confirmed only when a
    PERSON said it; a machine's word is never stored as a person's. They are kept, read and searchable; nothing on them enters the tables of a charge sheet."""
    execute(conn, "DELETE FROM segment_span s WHERE s.book_id = :b AND s.note = :n AND NOT EXISTS (SELECT 1 FROM chunk k WHERE k.span_id = s.id)", {"b": book_id, "n": OUTSIDE})
    for first, last in gaps:
        execute(conn, """UPDATE segment_span SET code = 'X01', charge_sheet_id = NULL, note = :n, suggested_by = :by, confirmed_by = :u, confirmed_at = CASE WHEN CAST(:u AS text) IS NULL THEN NULL ELSE now() END
                         WHERE book_id = :b AND parent_span_id IS NULL AND start_page BETWEEN :s AND :e""", {"b": book_id, "s": first, "e": last, "n": OUTSIDE, "by": by, "u": by if person else None})
        execute(conn, """UPDATE segment_span c SET code = 'X01', charge_sheet_id = NULL WHERE c.book_id = :b AND c.parent_span_id IS NOT NULL AND c.start_page BETWEEN :s AND :e""",
                {"b": book_id, "s": first, "e": last})
        execute(conn, """INSERT INTO segment_span (charge_sheet_id, book_id, code, start_page, end_page, suggested_by, confirmed_by, confirmed_at, note)
                         SELECT NULL, p.book_id, 'X01', p.file_page, p.file_page, :by, :u, CASE WHEN CAST(:u AS text) IS NULL THEN NULL ELSE now() END, :n FROM page p
                         WHERE p.book_id = :b AND p.file_page BETWEEN :s AND :e AND NOT EXISTS
                           (SELECT 1 FROM segment_span s WHERE s.book_id = p.book_id AND p.file_page BETWEEN s.start_page AND s.end_page)""",
                {"b": book_id, "s": first, "e": last, "by": by, "u": by if person else None, "n": OUTSIDE})


def rehome(conn: Connection, case_id: int, book_id: int) -> dict[str, int]:
    """Everything already read from this file goes to the charge sheet its PAGE belongs to."""
    from app.pipeline.s7_segments import suggest_statuses
    from app.pipeline.s8_extract import EXTRACTION_TABLES

    at = "(SELECT e.charge_sheet_id FROM charge_sheet_extent e WHERE e.book_id = t.book_id AND {p} BETWEEN e.start_page AND e.end_page)"
    out: dict[str, int] = {}
    b = {"b": book_id}
    # a label of a part of the charge sheet (M...) goes to the charge sheet of its first page; the others carry none
    out["labels"] = execute(conn, f"UPDATE segment_span t SET charge_sheet_id = {at.format(p='t.start_page')} WHERE t.book_id = :b AND t.charge_sheet_id IS NOT NULL "
                                  f"AND t.charge_sheet_id IS DISTINCT FROM {at.format(p='t.start_page')}", b)
    n = 0
    for table in EXTRACTION_TABLES:
        here = at.format(p="t.page_ref")
        n += execute(conn, f"UPDATE {table} t SET charge_sheet_id = {here} WHERE t.book_id = :b AND t.charge_sheet_id IS DISTINCT FROM {here}", b)
    out["values"] = n
    out["search_pieces"] = execute(conn, f"UPDATE chunk t SET charge_sheet_id = {at.format(p='t.page_start')} WHERE t.book_id = :b AND t.page_start IS NOT NULL "
                                         f"AND t.charge_sheet_id IS DISTINCT FROM {at.format(p='t.page_start')}", b)
    execute(conn, "DELETE FROM charge_sheet_seizure z USING seizure t WHERE z.seizure_id = t.id AND t.book_id = :b", b)
    out["seizure_memos"] = execute(conn, """INSERT INTO charge_sheet_seizure (charge_sheet_id, seizure_id, relation)
        SELECT e.charge_sheet_id, t.id, 'FILED_HERE' FROM seizure t JOIN charge_sheet_extent e ON e.book_id = t.book_id
          AND coalesce(t.start_page, t.page_ref) BETWEEN e.start_page AND e.end_page WHERE t.book_id = :b ON CONFLICT DO NOTHING""", b)
    execute(conn, f"""UPDATE fact_source t SET entity_id = {at.format(p='t.page_ref')} WHERE t.book_id = :b AND t.entity = 'charge_sheet'
                      AND {at.format(p='t.page_ref')} IS NOT NULL""", b)
    execute(conn, f"""UPDATE charge_sheet_number_variant t SET charge_sheet_id = {at.format(p='t.file_page')}, accepted = false
                      WHERE t.book_id = :b AND {at.format(p='t.file_page')} IS DISTINCT FROM t.charge_sheet_id AND {at.format(p='t.file_page')} IS NOT NULL""", b)
    execute(conn, """UPDATE issue t SET charge_sheet_id = (SELECT e.charge_sheet_id FROM charge_sheet_extent e JOIN page p ON p.book_id = e.book_id
                         WHERE p.id = t.page_id AND p.file_page BETWEEN e.start_page AND e.end_page)
                     WHERE t.book_id = :b AND t.page_id IS NOT NULL AND t.charge_sheet_id IS NOT NULL""", b)
    execute(conn, """DELETE FROM segment_status WHERE confirmed_by IS NULL AND charge_sheet_id IN
                       (SELECT cs.id FROM charge_sheet cs JOIN fir f ON f.id = cs.fir_id WHERE f.case_id = :c)""", {"c": case_id})
    out["statuses"] = suggest_statuses(conn, case_id)
    return out


def drop_empty(conn: Connection, ids: list[int]) -> list[str]:
    """A charge sheet row the machine made for this file, and that no page and no paper belongs to any more, goes."""
    gone: list[str] = []
    left = list(dict.fromkeys(ids))
    while left:                                              # one can hold another back (a supplementary one its main one): again, until none more goes
        before = len(gone)
        left = [i for i in left if not _drop_one(conn, i, gone)]
        if len(gone) == before:
            break
    return gone


def _drop_one(conn: Connection, i: int, gone: list[str]) -> bool:
    """True when nothing is left to do for this one."""
    cs = one(conn, "SELECT * FROM charge_sheet WHERE id = :i", {"i": i})
    if cs is None or one(conn, "SELECT 1 AS x FROM charge_sheet_extent WHERE charge_sheet_id = :i", {"i": i}):
        return True
    try:
        with conn.begin_nested():
            execute(conn, """UPDATE charge_sheet s SET supplements_id = (SELECT m.id FROM charge_sheet m WHERE m.fir_id = s.fir_id AND m.report_type = 'original'
                                 AND m.id NOT IN (:i, s.id) ORDER BY (m.confirmed_by IS NULL), m.report_date NULLS LAST, m.id LIMIT 1) WHERE s.supplements_id = :i""", {"i": i})
            execute(conn, "UPDATE segment_status SET other_charge_sheet_id = NULL WHERE other_charge_sheet_id = :i AND confirmed_by IS NULL", {"i": i})
            execute(conn, "DELETE FROM segment_status WHERE charge_sheet_id = :i AND confirmed_by IS NULL", {"i": i})
            execute(conn, "DELETE FROM charge_sheet_number_variant WHERE charge_sheet_id = :i", {"i": i})
            execute(conn, "UPDATE issue SET charge_sheet_id = NULL WHERE charge_sheet_id = :i", {"i": i})
            execute(conn, "DELETE FROM issue WHERE status = 'open' AND (dedupe_key = :k OR dedupe_key LIKE :k || ':%')", {"k": f"variants:{i}"})
            execute(conn, "DELETE FROM charge_sheet WHERE id = :i", {"i": i})
            execute(conn, "DELETE FROM fir f WHERE f.id = :f AND f.confirmed_by IS NULL AND NOT EXISTS (SELECT 1 FROM charge_sheet WHERE fir_id = f.id)", {"f": cs["fir_id"]})
        gone.append(cs["label"])
        return True
    except DBAPIError:
        return False                                         # something still rests on it
