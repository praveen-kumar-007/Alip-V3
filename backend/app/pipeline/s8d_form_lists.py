"""The two lists a lawyer reads first, checked against the form itself (D-50, 10 December 2026). Rules only, no model call.

ACCUSED. Which accused a charge sheet sends for trial was decided when the charge sheets were worked out from all the files
together (D-49; `charge_sheet_note`, kind sent_up). The rows read from the form must say the same:
  * a row "sent up" of a person this charge sheet does not send up becomes "not sent up" (on the first Valsad form the
    absconding accused stood under the heading "Released on Bail", and 17 of them came out as sent for trial);
  * the person it does send up has a row "sent up"; a second row of the same paper saying "not sent up" goes;
  * a person it sends up for whom no row was read gets one from the form's own line, or an issue says so.

WITNESSES. The list of a charge sheet is numbered. Where the pages go on with the next number after the last one stored,
or hold a number missing between two stored ones, that line is added, quoted from its page. Never a line out of sequence.

A row a person confirmed or entered is never touched.
"""

from __future__ import annotations

import re
from typing import Any

from sqlalchemy import Connection

from app.db.session import execute, one, rows
from app.domain.text import ascii_digits, norm_for_compare
from app.pipeline.common import StageResult, get_book, page_texts, raise_issue
from app.pipeline.s7c_join_pages import content, same_name

RULE = "rule:form_lists"
NO_REASON = "[reason not read: enter from the page]"
_WITNESS = re.compile(r"^(?:(?:witness|panch)\s*[-:]?\s*)?[(\[]?(\d{1,3})\s*[.):\]]\s*(\S.*)$", re.IGNORECASE)
_ROLE = re.compile(r"^(panch\s*\d*|witness|punch)\s*[-:]\s*", re.IGNORECASE)
_END = re.compile(r"muddamal|malmudda|muddemal|goods items|received\s+information|date of (?:delivery|sending)|dispatch date|charge\s*-?\s*sheet sent|^sd\s*/", re.IGNORECASE)


def numbered_lines(pages: list[tuple[int, str]]) -> list[tuple[int, int, str]]:
    """(number, file page, the entry with the lines it runs over) for every numbered line, in order. Pure."""
    out: list[tuple[int, int, str]] = []
    for fp, text in pages:
        for ln in content(text):
            m = _WITNESS.match(ln)
            if m:
                out.append((int(m.group(1)), fp, ln))
            elif out and out[-1][1] == fp and not _END.search(ln):
                out[-1] = (out[-1][0], fp, f"{out[-1][2]} {ln}")
    return out


def missing_witnesses(stored: set[int], at: dict[int, int], lines: list[tuple[int, int, str]]) -> list[tuple[int, int, str]]:
    """The entries the stored list lacks. `at`: number -> its page. Between two stored numbers, and after the last one as long
    as each next line carries the next number; the entries of the form that follow the list ("7. Received Muddamal") carry
    a number out of sequence and end it. Pure."""
    if not stored:
        return []
    out: list[tuple[int, int, str]] = []
    first, last = min(stored), max(stored)
    for n in range(first + 1, last):
        if n in stored:
            continue
        low = max((at[k] for k in stored if k < n), default=0)
        high = min((at[k] for k in stored if k > n), default=0)
        hit = next((x for x in lines if x[0] == n and low <= x[1] <= high), None)
        if hit:
            out.append(hit)
    here = next((i for i in range(len(lines) - 1, -1, -1) if lines[i][0] == last and lines[i][1] == at[last]), None)
    if here is not None:
        want = last + 1
        for n, fp, ln in lines[here + 1:]:
            if n != want or _END.search(ln.split(",")[0]):
                break
            out.append((n, fp, ln))
            want += 1
    return out


def witness_fields(line: str) -> dict[str, str | None]:
    """lw_no, name, role, address_or_post of one entry of the list. Pure."""
    m = _WITNESS.match(line)
    assert m is not None
    rest = m.group(2).strip()
    role = _ROLE.match(rest) or _ROLE.match(line)
    rest = _ROLE.sub("", rest)
    name, _, post = rest.partition(",")
    return {"lw_no": m.group(1), "name": name.strip()[:200], "role": role.group(1) if role else None, "address_or_post": post.strip()[:500] or None}


def form_pages(conn: Connection, cs_id: int, book_id: int) -> list[int]:
    return sorted({fp for s in rows(conn, "SELECT start_page, end_page FROM segment_span WHERE charge_sheet_id = :c AND book_id = :b AND code = 'M02' AND parent_span_id IS NULL",
                                    {"c": cs_id, "b": book_id}) for fp in range(s["start_page"], s["end_page"] + 1)})


def run(conn: Connection, book_id: int) -> StageResult:
    book = get_book(conn, book_id)
    if book["kind"] != "chargesheet":
        return StageResult("form_lists", {"skipped": "only a charge sheet file"})
    texts = {fp: t["text"] or "" for fp, t in page_texts(conn, book_id).items()}
    stats = {"accused_put_right": 0, "accused_added": 0, "accused_rows_removed": 0, "witnesses_added": 0, "not_found": 0}
    for cs in rows(conn, "SELECT DISTINCT cs.* FROM charge_sheet cs JOIN charge_sheet_extent e ON e.charge_sheet_id = cs.id WHERE e.book_id = :b ORDER BY cs.id", {"b": book_id}):
        pages = form_pages(conn, cs["id"], book_id)
        if not pages:
            continue
        _accused(conn, book, cs, pages, texts, stats)
        _witnesses(conn, book, cs, pages, texts, stats)
    from app.pipeline.s7_segments import suggest_statuses

    stats["statuses"] = suggest_statuses(conn, book["case_id"])
    return StageResult("form_lists", stats)


def _accused(conn: Connection, book: dict[str, Any], cs: dict[str, Any], pages: list[int], texts: dict[int, str], stats: dict[str, int]) -> None:
    sent = [n["value"] for n in rows(conn, "SELECT value FROM charge_sheet_note WHERE charge_sheet_id = :i AND kind = 'sent_up' ORDER BY id", {"i": cs["id"]})]
    if not sent:
        return
    mine = rows(conn, """SELECT * FROM charge_sheet_accused WHERE charge_sheet_id = :i AND book_id = :b AND confirmed_by IS NULL AND superseded_by IS NULL
                          AND (created_by LIKE 'rule:%' OR created_by LIKE 'llm:%') ORDER BY page_ref, id""", {"i": cs["id"], "b": book["id"]})
    for r in mine:
        is_sent = any(same_name(r["name"], n) for n in sent)
        if r["list"] == "SENT_UP" and not is_sent:
            execute(conn, "UPDATE charge_sheet_accused SET list = 'NOT_SENT_UP', reason = coalesce(reason, :r) WHERE id = :i", {"r": NO_REASON, "i": r["id"]})
            stats["accused_put_right"] += 1
        elif r["list"] == "NOT_SENT_UP" and is_sent:
            if any(o["list"] == "SENT_UP" and o["id"] != r["id"] and same_name(o["name"], r["name"]) for o in mine):
                execute(conn, "DELETE FROM charge_sheet_accused WHERE id = :i", {"i": r["id"]})
                stats["accused_rows_removed"] += 1
            else:
                execute(conn, "UPDATE charge_sheet_accused SET list = 'SENT_UP', reason = NULL WHERE id = :i", {"i": r["id"]})
                r["list"] = "SENT_UP"
                stats["accused_put_right"] += 1
    for name in sent:
        if any(same_name(r["name"], name) for r in rows(conn, "SELECT name FROM charge_sheet_accused WHERE charge_sheet_id = :i AND list = 'SENT_UP' AND superseded_by IS NULL", {"i": cs["id"]})):
            continue
        hit = next(((fp, ln) for fp in pages for ln in content(texts.get(fp, "")) if norm_for_compare(ascii_digits(name)) in norm_for_compare(ln)), None)
        span = one(conn, """SELECT id, region FROM segment_span WHERE book_id = :b AND charge_sheet_id = :c AND code = 'M02' AND parent_span_id IS NULL AND :p BETWEEN start_page AND end_page
                            ORDER BY id LIMIT 1""", {"b": book["id"], "c": cs["id"], "p": hit[0]}) if hit else None
        if hit is None or span is None:
            raise_issue(conn, kind="accused_not_in_list", severity="high", case_id=book["case_id"], book_id=book["id"], charge_sheet_id=cs["id"],
                        description=f"{cs['label']} sends {name} for trial, but no line of its form with that name was read. Look at the accused column of the form and enter the name.",
                        dedupe_key=f"sent-up-no-row:{cs['id']}:{norm_for_compare(name)}")
            stats["not_found"] += 1
            continue
        execute(conn, """INSERT INTO charge_sheet_accused (case_id, charge_sheet_id, list, name, span_id, book_id, page_ref, region, value_as_written, confidence, created_by)
                         VALUES (:c, :cs, 'SENT_UP', :n, :s, :b, :p, :rg, :w, 0.6, :by)""",
                {"c": book["case_id"], "cs": cs["id"], "n": name[:200], "s": span["id"], "b": book["id"], "p": hit[0], "rg": span["region"], "w": hit[1][:2000], "by": RULE})
        stats["accused_added"] += 1


def _witnesses(conn: Connection, book: dict[str, Any], cs: dict[str, Any], pages: list[int], texts: dict[int, str], stats: dict[str, int]) -> None:
    # two copies of one form in one file are two lists: pages that follow one another are one
    runs: list[list[int]] = []
    for fp in pages:
        if runs and runs[-1][-1] == fp - 1:
            runs[-1].append(fp)
        else:
            runs.append([fp])
    for run_ in runs:
        have = rows(conn, """SELECT lw_no, page_ref, span_id, region FROM charge_sheet_witness WHERE charge_sheet_id = :i AND book_id = :b AND page_ref BETWEEN :a AND :z AND superseded_by IS NULL
                             ORDER BY id""", {"i": cs["id"], "b": book["id"], "a": run_[0], "z": run_[-1]})
        at = {int(m.group(0)): h["page_ref"] for h in have if (m := re.search(r"\d+", h["lw_no"] or ""))}
        # the pages after the form too: its last page may carry another label
        near = [fp for fp in range(run_[0], run_[-1] + 3) if fp in texts and _own_page(conn, cs["id"], book["id"], fp)]
        for _n, fp, line in missing_witnesses(set(at), at, numbered_lines([(fp, texts[fp]) for fp in near])):
            f = witness_fields(line)
            if not f["name"]:
                continue
            execute(conn, """INSERT INTO charge_sheet_witness (case_id, charge_sheet_id, lw_no, name, role, address_or_post, span_id, book_id, page_ref, region, value_as_written, confidence, created_by)
                             VALUES (:c, :cs, :no, :n, :r, :a, :s, :b, :p, :rg, :w, 0.6, :by)""",
                    {"c": book["case_id"], "cs": cs["id"], "no": f["lw_no"], "n": f["name"], "r": f["role"], "a": f["address_or_post"], "s": have[-1]["span_id"], "b": book["id"],
                     "p": fp, "rg": have[-1]["region"], "w": line[:2000], "by": RULE})
            stats["witnesses_added"] += 1


def _own_page(conn: Connection, cs_id: int, book_id: int, fp: int) -> bool:
    return one(conn, "SELECT 1 AS x FROM charge_sheet_extent WHERE charge_sheet_id = :c AND book_id = :b AND :p BETWEEN start_page AND end_page", {"c": cs_id, "b": book_id, "p": fp}) is not None
