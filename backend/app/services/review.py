"""A person's decisions on the breakdown: report boundaries, spans, statuses, issues, OCR readings.

Rules that hold for every function here:
  * the decision is attributed to the logged-in user and written to the audit log IN THE SAME TRANSACTION,
    with the value before and after;
  * the database has the last word. A status the schema refuses is refused, and the user is shown the
    database's own reason (prompts Step 13); nothing is "cleaned up" to make it fit;
  * machine rows are never silently changed: rejecting a suggestion removes the suggestion and records the
    rejection; correcting a confirmed span is an audited update.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import Connection
from sqlalchemy.exc import DBAPIError

from app.core.audit import audit
from app.core.security import User
from app.db.session import execute, one, rows
from app.services.books import Refused

REGIONS = ("full", "top", "bottom")


def _db(conn: Connection, sql: str, params: dict[str, Any]) -> dict[str, Any] | None:
    """Run a write; turn a constraint refusal into Refused carrying the database's own words."""
    try:
        with conn.begin_nested():
            return one(conn, sql, params)
    except DBAPIError as exc:
        diag = getattr(exc.orig, "diag", None)
        rule = getattr(diag, "constraint_name", None)
        raise Refused(str(exc.orig).split("\n")[0], rule) from exc


def _log(conn: Connection, user: User, action: str, entity: str, entity_id: Any, case_id: int, before: Any = None, after: Any = None) -> None:
    audit(conn, actor=user.username, actor_role=user.role, action=action, entity=entity, entity_id=entity_id, case_id=case_id, before=before, after=after)


# --------------------------------------------------------------------------- spans
def _span_in_case(conn: Connection, span_id: int, case_id: int) -> dict[str, Any]:
    span = one(conn, "SELECT s.* FROM segment_span s JOIN book b ON b.id = s.book_id WHERE s.id = :s AND b.case_id = :c", {"s": span_id, "c": case_id})
    if span is None:
        raise Refused("No such span in this case.", status=404)
    return span


def _check_span_fields(conn: Connection, case_id: int, book_id: int, code: str, start: int, end: int, region: str,
                       charge_sheet_id: int | None, parent_span_id: int | None) -> None:
    book = one(conn, "SELECT page_count FROM book WHERE id = :b AND case_id = :c", {"b": book_id, "c": case_id})
    if book is None:
        raise Refused("No such book in this case.", status=404)
    if region not in REGIONS:
        raise Refused("Region must be full, top or bottom.", status=422)
    if start < 1 or end > book["page_count"]:
        raise Refused(f"The pages must lie between 1 and {book['page_count']} (the book's last page).", "check_span_outside_book", 422)
    if not one(conn, "SELECT 1 AS x FROM segment_code WHERE code = :c", {"c": code}):
        raise Refused(f"“{code}” is not a segment code.", "segment_span_code_fkey", 422)
    if charge_sheet_id is not None and not one(
            conn, "SELECT 1 AS x FROM charge_sheet cs JOIN fir f ON f.id = cs.fir_id WHERE cs.id = :id AND f.case_id = :c", {"id": charge_sheet_id, "c": case_id}):
        raise Refused("The report does not belong to this case.", status=422)
    if parent_span_id is not None:
        parent = one(conn, "SELECT book_id, start_page, end_page FROM segment_span WHERE id = :p", {"p": parent_span_id})
        if parent is None or parent["book_id"] != book_id or not (parent["start_page"] <= start and end <= parent["end_page"]):
            raise Refused("A nested span must lie inside its parent span, in the same book.", status=422)


def create_span(conn: Connection, user: User, case_id: int, *, book_id: int, code: str, start_page: int, end_page: int,
                region: str = "full", charge_sheet_id: int | None = None, parent_span_id: int | None = None,
                note: str | None = None, confirm: bool = True) -> dict[str, Any]:
    _check_span_fields(conn, case_id, book_id, code, start_page, end_page, region, charge_sheet_id, parent_span_id)
    span = _db(conn, """
        INSERT INTO segment_span (charge_sheet_id, book_id, code, start_page, end_page, region, parent_span_id, suggested_by,
                                  confirmed_by, confirmed_at, note)
        VALUES (:cs, :b, :code, :s, :e, :r, :p, :by, :conf, CASE WHEN CAST(:conf AS text) IS NULL THEN NULL ELSE now() END, :note) RETURNING *""",
               {"cs": charge_sheet_id, "b": book_id, "code": code, "s": start_page, "e": end_page, "r": region, "p": parent_span_id,
                "by": user.username, "conf": user.username if confirm else None, "note": note})
    assert span is not None
    _log(conn, user, "span.create", "segment_span", span["id"], case_id, after=span)
    return span


def update_span(conn: Connection, user: User, case_id: int, span_id: int, changes: dict[str, Any]) -> dict[str, Any]:
    """Correct a span. The corrected span is confirmed by the person who corrected it."""
    before = _span_in_case(conn, span_id, case_id)
    new = {**before, **{k: v for k, v in changes.items() if k in ("code", "start_page", "end_page", "region", "charge_sheet_id", "parent_span_id", "note")}}
    _check_span_fields(conn, case_id, before["book_id"], new["code"], new["start_page"], new["end_page"], new["region"],
                       new["charge_sheet_id"], new["parent_span_id"])
    after = _db(conn, """
        UPDATE segment_span SET code = :code, start_page = :s, end_page = :e, region = :r, charge_sheet_id = :cs, parent_span_id = :p,
                                note = :note, confirmed_by = :u, confirmed_at = now() WHERE id = :id RETURNING *""",
                {"code": new["code"], "s": new["start_page"], "e": new["end_page"], "r": new["region"], "cs": new["charge_sheet_id"],
                 "p": new["parent_span_id"], "note": new["note"], "u": user.username, "id": span_id})
    execute(conn, "INSERT INTO review (span_id, reviewer, decision, note) VALUES (:s, :u, 'corrected', :n)",
            {"s": span_id, "u": user.username, "n": changes.get("note")})
    _log(conn, user, "span.correct", "segment_span", span_id, case_id, before=before, after=after)
    assert after is not None
    return after


def confirm_span(conn: Connection, user: User, case_id: int, span_id: int) -> dict[str, Any]:
    before = _span_in_case(conn, span_id, case_id)
    if before["code"] == "X99":
        raise Refused("X99 means “unclassified”. Give the pages a real code; an X99 span cannot be confirmed.", "check_x99_not_empty", 422)
    after = _db(conn, "UPDATE segment_span SET confirmed_by = :u, confirmed_at = now() WHERE id = :id RETURNING *", {"u": user.username, "id": span_id})
    execute(conn, "INSERT INTO review (span_id, reviewer, decision) VALUES (:s, :u, 'confirmed')", {"s": span_id, "u": user.username})
    _log(conn, user, "span.confirm", "segment_span", span_id, case_id, before=before, after=after)
    assert after is not None
    return after


def unconfirm_span(conn: Connection, user: User, case_id: int, span_id: int, reason: str) -> dict[str, Any]:
    """Reverse a confirmation. The reversal is itself an audit row; the earlier confirmation stays in the log."""
    before = _span_in_case(conn, span_id, case_id)
    after = _db(conn, "UPDATE segment_span SET confirmed_by = NULL, confirmed_at = NULL WHERE id = :id RETURNING *", {"id": span_id})
    _log(conn, user, "span.unconfirm", "segment_span", span_id, case_id, before=before, after={**(after or {}), "reason": reason})
    assert after is not None
    return after


def _drop_machine_values(conn: Connection, span_ids: list[int]) -> int:
    """Remove what a MACHINE read from these spans and nobody has touched: unconfirmed, uncorrected rule / model rows.
    The parts are read from suggested spans, so a suggestion a person rejects takes its machine-read values with it.
    A value a person entered, confirmed or corrected is never removed here; it keeps the span from being deleted."""
    from app.pipeline.s8_extract import EXTRACTION_TABLES

    machine = "span_id = ANY(:ids) AND confirmed_by IS NULL AND created_by ~ '^(rule|llm):'"
    n = 0
    for table in reversed(EXTRACTION_TABLES):                  # children before parents
        n += execute(conn, f"DELETE FROM {table} WHERE {machine} AND superseded_by IS NULL", {"ids": span_ids})
    return n + execute(conn, f"DELETE FROM fact_source WHERE {machine}", {"ids": span_ids})


def _drop_machine_handover(conn: Connection, span_id: int) -> int:
    """Remove the handed-over entry the MACHINE made for this span (one per paper, for the tally) and what the machine
    rested on it. Anything a person confirmed stays, and then keeps the span from going (D-57)."""
    items = [r["id"] for r in rows(conn, "SELECT id FROM handover_item WHERE span_id = :s AND confirmed_by IS NULL", {"s": span_id})]
    if not items:
        return 0
    for r in rows(conn, """SELECT c.conrelid::regclass::text AS t, a.attname AS col FROM pg_constraint c
                           JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = c.conkey[1]
                           WHERE c.contype = 'f' AND c.confrelid = 'handover_item'::regclass AND c.conrelid <> 'handover_item'::regclass"""):
        person = one(conn, "SELECT 1 AS x FROM information_schema.columns WHERE table_schema = current_schema() AND table_name = :t AND column_name = 'confirmed_by'",
                     {"t": r["t"].split(".")[-1]})
        execute(conn, f"DELETE FROM {r['t']} WHERE {r['col']} = ANY(:i)" + (" AND confirmed_by IS NULL" if person else ""), {"i": items})
    execute(conn, "UPDATE handover_item SET parent_item_id = NULL WHERE parent_item_id = ANY(:i)", {"i": items})
    return execute(conn, "DELETE FROM handover_item WHERE id = ANY(:i)", {"i": items})


def join_span(conn: Connection, user: User, case_id: int, span_id: int, note: str | None = None) -> dict[str, Any]:
    """Join a span to the paper just above it (the span ending on the page before): one paper, with the label and charge
    sheet of the paper above. What was read from the lower span moves with it; nothing on the pages is lost. The joined
    paper is confirmed by the person who joined it (D-57)."""
    from app.pipeline.s7_segments import suggest_statuses
    from app.pipeline.s7c_join_pages import _repoint

    low = _span_in_case(conn, span_id, case_id)
    if low["parent_span_id"] is not None:
        raise Refused("A span inside another span cannot be joined; correct it instead.", status=422)
    up = one(conn, """SELECT * FROM segment_span WHERE book_id = :b AND parent_span_id IS NULL AND end_page = :p AND id <> :i AND region = :r
                      ORDER BY start_page DESC, id DESC LIMIT 1""", {"b": low["book_id"], "p": low["start_page"] - 1, "i": span_id, "r": low["region"]})
    if up is None:
        raise Refused(f"No paper ends on file p. {low['start_page'] - 1}, just above this span: there is nothing to join it to.", status=422)
    try:
        with conn.begin_nested():
            _drop_machine_handover(conn, span_id)
            _repoint(conn, span_id, up["id"])
            execute(conn, "DELETE FROM segment_span WHERE id = :s", {"s": span_id})
            after = _db(conn, """UPDATE segment_span SET end_page = :e, confirmed_by = :u, confirmed_at = now(),
                                 note = left(coalesce(note || ' | ', '') || :n, 900) WHERE id = :id RETURNING *""",
                        {"e": max(low["end_page"], up["end_page"]), "u": user.username, "id": up["id"],
                         "n": f"file p. {low['start_page']}-{low['end_page']} ({low['code']}) joined to this paper by {user.username}" + (f": {note}" if note else "")})
            execute(conn, "UPDATE handover_item SET pages = :p, page_end = :e WHERE span_id = :s AND confirmed_by IS NULL",
                    {"p": f"file pp. {up['start_page']}-{max(low['end_page'], up['end_page'])}", "e": max(low["end_page"], up["end_page"]), "s": up["id"]})
    except DBAPIError as exc:
        raise Refused("Something a person confirmed rests on this span and cannot move. Correct the span instead.", "foreign_key") from exc
    execute(conn, "INSERT INTO review (span_id, reviewer, decision, note) VALUES (:s, :u, 'corrected', :n)",
            {"s": up["id"], "u": user.username, "n": f"joined file p. {low['start_page']}-{low['end_page']} to it"})
    _log(conn, user, "span.join", "segment_span", up["id"], case_id, before={"upper": up, "lower": low}, after=after)
    suggest_statuses(conn, case_id)
    assert after is not None
    return after


def reject_span(conn: Connection, user: User, case_id: int, span_id: int, reason: str | None) -> None:
    """Delete a span: it is removed from the working set, and what it was is kept in the audit log. Its pages are then
    unclassified unless another span covers them. Values and the handed-over entry a machine made from it go with it.
    A span that a person's values or seized items rest on cannot be deleted; correct it instead."""
    before = _span_in_case(conn, span_id, case_id)
    try:
        with conn.begin_nested():
            _drop_machine_handover(conn, span_id)
            _drop_machine_values(conn, [span_id])
            execute(conn, "UPDATE issue SET span_id = NULL WHERE span_id = :s", {"s": span_id})
            execute(conn, "DELETE FROM review WHERE span_id = :s", {"s": span_id})
            execute(conn, "DELETE FROM segment_span WHERE id = :s", {"s": span_id})
    except DBAPIError as exc:
        raise Refused("Records a person confirmed rest on this span (values, seized or supplied items, or nested spans). "
                      "Correct the span instead of deleting it, or join it to the paper above.", "foreign_key") from exc
    _log(conn, user, "span.reject", "segment_span", span_id, case_id, before=before, after={"rejected": True, "reason": reason})


# --------------------------------------------------------------------------- report boundaries
def confirm_boundary(conn: Connection, user: User, case_id: int, extent_id: int, start_page: int | None = None,
                     end_page: int | None = None) -> dict[str, Any]:
    before = one(conn, """SELECT e.* FROM charge_sheet_extent e JOIN book b ON b.id = e.book_id WHERE e.id = :e AND b.case_id = :c""",
                 {"e": extent_id, "c": case_id})
    if before is None:
        raise Refused("No such report boundary in this case.", status=404)
    s, e = start_page or before["start_page"], end_page or before["end_page"]
    pages = one(conn, "SELECT page_count FROM book WHERE id = :b", {"b": before["book_id"]})
    assert pages is not None
    if not 1 <= s <= e <= pages["page_count"]:
        raise Refused(f"The pages must run from 1 to {pages['page_count']}, start before end.", status=422)
    after = _db(conn, "UPDATE charge_sheet_extent SET start_page = :s, end_page = :e, confirmed_by = :u, confirmed_at = now() WHERE id = :id RETURNING *",
                {"s": s, "e": e, "u": user.username, "id": extent_id})
    execute(conn, "UPDATE charge_sheet SET confirmed_by = :u, confirmed_at = now() WHERE id = :cs AND confirmed_by IS NULL",
            {"u": user.username, "cs": before["charge_sheet_id"]})
    execute(conn, "INSERT INTO review (entity, entity_id, reviewer, decision) VALUES ('charge_sheet_extent', :id, :u, :d)",
            {"id": str(extent_id), "u": user.username, "d": "confirmed" if (s, e) == (before["start_page"], before["end_page"]) else "corrected"})
    _log(conn, user, "boundary.confirm", "charge_sheet_extent", extent_id, case_id, before=before, after=after)
    assert after is not None
    return after


def reject_boundary(conn: Connection, user: User, case_id: int, extent_id: int, reason: str | None) -> None:
    """Reject a suggested report. The report row goes too if nothing else refers to it."""
    before = one(conn, """SELECT e.* FROM charge_sheet_extent e JOIN book b ON b.id = e.book_id WHERE e.id = :e AND b.case_id = :c""",
                 {"e": extent_id, "c": case_id})
    if before is None:
        raise Refused("No such report boundary in this case.", status=404)
    execute(conn, "DELETE FROM charge_sheet_extent WHERE id = :e", {"e": extent_id})
    cs = before["charge_sheet_id"]
    if not one(conn, "SELECT 1 AS x FROM charge_sheet_extent WHERE charge_sheet_id = :cs", {"cs": cs}):
        try:
            with conn.begin_nested():
                unconfirmed = [r["id"] for r in rows(conn, "SELECT id FROM segment_span WHERE charge_sheet_id = :cs AND confirmed_by IS NULL", {"cs": cs})]
                _drop_machine_values(conn, unconfirmed)
                execute(conn, "UPDATE issue SET span_id = NULL WHERE span_id = ANY(:ids)", {"ids": unconfirmed})
                execute(conn, "DELETE FROM review WHERE span_id = ANY(:ids)", {"ids": unconfirmed})
                execute(conn, "DELETE FROM segment_status WHERE charge_sheet_id = :cs AND confirmed_by IS NULL", {"cs": cs})
                execute(conn, "DELETE FROM segment_span WHERE charge_sheet_id = :cs AND confirmed_by IS NULL", {"cs": cs})
                execute(conn, "DELETE FROM charge_sheet_number_variant WHERE charge_sheet_id = :cs", {"cs": cs})
                execute(conn, "UPDATE issue SET charge_sheet_id = NULL WHERE charge_sheet_id = :cs", {"cs": cs})
                execute(conn, "DELETE FROM charge_sheet WHERE id = :cs AND confirmed_by IS NULL", {"cs": cs})
        except DBAPIError:
            pass                                               # confirmed work rests on the report: it stays, without this extent
    _log(conn, user, "boundary.reject", "charge_sheet_extent", extent_id, case_id, before=before, after={"rejected": True, "reason": reason})


def add_report(conn: Connection, user: User, case_id: int, *, book_id: int, start_page: int, end_page: int, label: str, fir_no: str,
               report_type: str, report_no: str | None, report_date: Any, supplements_id: int | None,
               known_from_summary_only: bool = False) -> dict[str, Any]:
    """A person adds a report by hand (the rules found none, or missed one). Confirmed by that person."""
    book = one(conn, "SELECT page_count FROM book WHERE id = :b AND case_id = :c", {"b": book_id, "c": case_id})
    if book is None:
        raise Refused("No such book in this case.", status=404)
    if not 1 <= start_page <= end_page <= book["page_count"]:
        raise Refused(f"The pages must run from 1 to {book['page_count']}, start before end.", status=422)
    if supplements_id is not None and not one(
            conn, "SELECT 1 AS x FROM charge_sheet cs JOIN fir f ON f.id = cs.fir_id WHERE cs.id = :id AND f.case_id = :c",
            {"id": supplements_id, "c": case_id}):
        raise Refused("The report it supplements does not belong to this case.", status=422)
    fir = one(conn, "SELECT id FROM fir WHERE case_id = :c AND fir_no = :n", {"c": case_id, "n": fir_no.strip()})
    if fir is None:
        fir = _db(conn, "INSERT INTO fir (case_id, fir_no, created_by) VALUES (:c, :n, :u) RETURNING id", {"c": case_id, "n": fir_no.strip(), "u": user.username})
    assert fir is not None
    from app.domain.values import normalise_report_no

    cs = _db(conn, """
        INSERT INTO charge_sheet (fir_id, label, report_no, report_no_norm, report_date, report_type, supplements_id, chain_seq,
                                  known_from_summary_only, suggested_by, confirmed_by, confirmed_at)
        VALUES (:f, :l, :no, :norm, :d, :t, :sup, (SELECT coalesce(max(chain_seq), 0) + 1 FROM charge_sheet WHERE fir_id = :f),
                :summary, :u, :u, now()) RETURNING *""",
             {"f": fir["id"], "l": label.strip(), "no": report_no, "norm": normalise_report_no(report_no or ""), "d": report_date,
              "t": report_type, "sup": supplements_id, "summary": known_from_summary_only, "u": user.username})
    assert cs is not None
    ext = _db(conn, """INSERT INTO charge_sheet_extent (charge_sheet_id, book_id, start_page, end_page, start_signal, suggested_by, confirmed_by, confirmed_at)
                       VALUES (:cs, :b, :s, :e, 'entered by a person', :u, :u, now()) RETURNING *""",
              {"cs": cs["id"], "b": book_id, "s": start_page, "e": end_page, "u": user.username})
    _log(conn, user, "report.add", "charge_sheet", cs["id"], case_id, after={"report": cs, "extent": ext})
    return {**cs, "extent": ext}


def merge_reports(conn: Connection, user: User, case_id: int, keep_id: int, merge_ids: list[int], confirm: bool = True) -> dict[str, Any]:
    """Several "reports" that are in truth the pieces of ONE report become one (seen on the first real case, 5 December
    2026: the boundary rule took the index, the form and the property list of one charge sheet for three reports, and
    the upload screen then offered three reports to choose from).

    Everything that hangs on a merged piece is moved to the report kept: labels, extracted values, header readings,
    seizure memos, issues, index lines, search chunks, additional uploads. The pieces' boundaries in each file become one
    boundary from the first page of the earliest to the last page of the latest. The status board of the report kept is
    worked out afresh from the labels (a status a person confirmed is kept). Nothing that was read from the papers is
    deleted; the merged report rows themselves go, and what they were is kept in the audit log.

    Refused when another report's pages lie between the pieces, or when two pieces carry a status a person confirmed
    for the same part and the two differ."""
    merge_ids = sorted(set(merge_ids) - {keep_id})
    ids = [keep_id, *merge_ids]
    reps = rows(conn, "SELECT cs.* FROM charge_sheet cs JOIN fir f ON f.id = cs.fir_id WHERE f.case_id = :c AND cs.id = ANY(:ids) ORDER BY cs.id", {"c": case_id, "ids": ids})
    if not merge_ids or len(reps) != len(ids):
        raise Refused("Name the report to keep and at least one other report of the same case to merge into it.", status=422)
    extents = rows(conn, "SELECT * FROM charge_sheet_extent WHERE charge_sheet_id = ANY(:ids) ORDER BY book_id, start_page", {"ids": ids})
    spans_by_book: dict[int, tuple[int, int]] = {}
    for e in extents:
        lo, hi = spans_by_book.get(e["book_id"], (e["start_page"], e["end_page"]))
        spans_by_book[e["book_id"]] = (min(lo, e["start_page"]), max(hi, e["end_page"]))
    for book_id, (lo, hi) in spans_by_book.items():
        between = one(conn, """SELECT cs.label FROM charge_sheet_extent e JOIN charge_sheet cs ON cs.id = e.charge_sheet_id
                               WHERE e.book_id = :b AND NOT (e.charge_sheet_id = ANY(:ids)) AND e.start_page <= :hi AND e.end_page >= :lo LIMIT 1""",
                      {"b": book_id, "ids": ids, "lo": lo, "hi": hi})
        if between:
            raise Refused(f"The pages of another report (“{between['label']}”) lie between the pieces: they are not one report.", status=422)
    clash = one(conn, """SELECT a.code FROM segment_status a JOIN segment_status b ON b.code = a.code AND b.charge_sheet_id <> a.charge_sheet_id
                         WHERE a.charge_sheet_id = ANY(:ids) AND b.charge_sheet_id = ANY(:ids) AND a.confirmed_by IS NOT NULL AND b.confirmed_by IS NOT NULL
                           AND a.status <> b.status LIMIT 1""", {"ids": ids})
    if clash:
        raise Refused(f"Two of the pieces carry different statuses for {clash['code']}, each confirmed by a person. Settle that first.", status=422)
    before = {"reports": reps, "boundaries": extents}
    k, m = {"k": keep_id}, {"k": keep_id, "m": merge_ids}
    try:
        with conn.begin_nested():
            # the status board: what a person confirmed is kept (once per part); the machine's suggestions are made afresh below
            execute(conn, "DELETE FROM segment_status WHERE (charge_sheet_id = ANY(:ids) OR other_charge_sheet_id = ANY(:ids)) AND confirmed_by IS NULL", {"ids": ids})
            execute(conn, """DELETE FROM segment_status a USING segment_status b WHERE a.charge_sheet_id = ANY(:m) AND b.code = a.code
                             AND (b.charge_sheet_id = :k OR (b.charge_sheet_id = ANY(:m) AND b.charge_sheet_id < a.charge_sheet_id))""", m)
            execute(conn, "UPDATE segment_status SET charge_sheet_id = :k WHERE charge_sheet_id = ANY(:m)", m)
            execute(conn, "UPDATE segment_status SET other_charge_sheet_id = :k WHERE other_charge_sheet_id = ANY(:m)", m)
            # the seizure memos filed with the pieces
            execute(conn, """INSERT INTO charge_sheet_seizure (charge_sheet_id, seizure_id, relation)
                             SELECT :k, seizure_id, min(relation) FROM charge_sheet_seizure WHERE charge_sheet_id = ANY(:m) GROUP BY seizure_id
                             ON CONFLICT DO NOTHING""", m)
            execute(conn, "DELETE FROM charge_sheet_seizure WHERE charge_sheet_id = ANY(:m)", m)
            # the written forms of the report's number: one accepted form per kind stays accepted
            execute(conn, """UPDATE charge_sheet_number_variant v SET accepted = false WHERE v.charge_sheet_id = ANY(:m) AND v.accepted
                             AND EXISTS (SELECT 1 FROM charge_sheet_number_variant o WHERE o.kind = v.kind AND o.accepted
                                         AND (o.charge_sheet_id = :k OR (o.charge_sheet_id = ANY(:m) AND o.id < v.id)))""", m)
            execute(conn, "UPDATE charge_sheet_number_variant SET charge_sheet_id = :k WHERE charge_sheet_id = ANY(:m)", m)
            # the readings of the header fields: one reading on one page is kept once
            execute(conn, """DELETE FROM fact_source a USING fact_source b
                             WHERE a.entity = 'charge_sheet' AND a.entity_id = ANY(:m) AND b.entity = 'charge_sheet' AND b.id <> a.id
                               AND (b.entity_id = :k OR (b.entity_id = ANY(:m) AND b.id < a.id))
                               AND (b.field, b.book_id, b.page_ref, b.value_as_written) = (a.field, a.book_id, a.page_ref, a.value_as_written)""", m)
            execute(conn, "UPDATE fact_source SET entity_id = :k WHERE entity = 'charge_sheet' AND entity_id = ANY(:m)", m)
            # everything else that names its report: found from the schema, so that a table added later is not forgotten
            for ref in rows(conn, """SELECT c.conrelid::regclass::text AS tbl, a.attname AS col FROM pg_constraint c
                                     JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = ANY(c.conkey)
                                     WHERE c.contype = 'f' AND c.confrelid = 'alip.charge_sheet'::regclass"""):
                table = ref["tbl"].split(".")[-1]
                if table in ("charge_sheet", "segment_status", "charge_sheet_seizure", "charge_sheet_number_variant", "charge_sheet_extent"):
                    continue
                execute(conn, f'UPDATE {table} SET "{ref["col"]}" = :k WHERE "{ref["col"]}" = ANY(:m)', m)
            execute(conn, "UPDATE charge_sheet SET supplements_id = :k WHERE supplements_id = ANY(:m) AND id <> :k", m)
            # one boundary per file, from the first page of the earliest piece to the last page of the latest
            execute(conn, "DELETE FROM charge_sheet_extent WHERE charge_sheet_id = ANY(:ids)", {"ids": ids})
            for book_id, (lo, hi) in sorted(spans_by_book.items()):
                execute(conn, """INSERT INTO charge_sheet_extent (charge_sheet_id, book_id, start_page, end_page, start_signal, score, suggested_by, confirmed_by, confirmed_at)
                                 VALUES (:k, :b, :lo, :hi, :sig, 1, :by, :conf, CASE WHEN CAST(:conf AS text) IS NULL THEN NULL ELSE now() END)""",
                        {**k, "b": book_id, "lo": lo, "hi": hi, "by": user.username, "conf": user.username if confirm else None,
                         "sig": f"{len(ids)} pieces of one report merged: " + "; ".join(f"“{r['label']}”" for r in reps)})
            # the police station was read on one of the pieces: it is the report's
            execute(conn, """UPDATE charge_sheet c SET ps_name = coalesce(c.ps_name, (SELECT o.ps_name FROM charge_sheet o
                                 WHERE o.id = ANY(:m) AND o.ps_name IS NOT NULL ORDER BY o.id DESC LIMIT 1)) WHERE c.id = :k""", m)
            execute(conn, "DELETE FROM charge_sheet WHERE id = ANY(:m)", m)
            # What the machine said about the pieces and is no longer true: that a piece has no FIR number of its own, that
            # a file was assumed to belong to a piece, and the field conflicts counted piece by piece (made afresh below).
            execute(conn, """DELETE FROM issue WHERE case_id = :c AND status = 'open'
                             AND kind IN ('fir_number_not_read', 'report_assumed_for_file', 'header_field_conflict')""", {"c": case_id})
    except DBAPIError as exc:
        raise Refused("The reports could not be merged: " + str(exc.orig).split("\n")[0], status=409) from exc
    from app.pipeline.s7_segments import suggest_statuses
    from app.pipeline.s8_extract import _raise_header_conflicts

    statuses = suggest_statuses(conn, case_id)
    first_book = one(conn, "SELECT * FROM book WHERE case_id = :c ORDER BY id LIMIT 1", {"c": case_id})
    conflicts = _raise_header_conflicts(conn, first_book) if first_book else 0
    after = {"report": one(conn, "SELECT * FROM charge_sheet WHERE id = :k", k),
             "boundaries": rows(conn, "SELECT book_id, start_page, end_page, confirmed_by FROM charge_sheet_extent WHERE charge_sheet_id = :k ORDER BY book_id", k),
             "merged_report_ids": merge_ids, "statuses_suggested": statuses, "header_conflicts_now": conflicts}
    _log(conn, user, "report.merge", "charge_sheet", keep_id, case_id, before=before, after=after)
    return after


# --------------------------------------------------------------------------- statuses
def set_status(conn: Connection, user: User, case_id: int, charge_sheet_id: int, code: str, status: str,
               other_charge_sheet_id: int | None, note: str | None) -> dict[str, Any]:
    """Set one cell of the status board. The nine statuses and their rules are the database's: a MISFILED
    without the other report, or a tenth status, is refused there and the reason is passed on."""
    if not one(conn, "SELECT 1 AS x FROM charge_sheet cs JOIN fir f ON f.id = cs.fir_id WHERE cs.id = :id AND f.case_id = :c", {"id": charge_sheet_id, "c": case_id}):
        raise Refused("No such report in this case.", status=404)
    if not one(conn, "SELECT 1 AS x FROM segment_code WHERE code = :c AND is_required", {"c": code}):
        raise Refused(f"“{code}” is not one of the 34 required codes; only those carry a status.", status=422)
    if other_charge_sheet_id is not None and not one(
            conn, "SELECT 1 AS x FROM charge_sheet cs JOIN fir f ON f.id = cs.fir_id WHERE cs.id = :id AND f.case_id = :c",
            {"id": other_charge_sheet_id, "c": case_id}):
        raise Refused("The other report does not belong to this case.", status=422)
    rule = one(conn, "SELECT needs_span FROM status_value WHERE status = :s", {"s": status})
    has_span = one(conn, "SELECT 1 AS x FROM segment_span WHERE charge_sheet_id = :cs AND code = :c", {"cs": charge_sheet_id, "c": code})
    if code == "M33" and not has_span:
        # the police handover lies in an additional upload made for this report, not among the charge sheet's pages
        has_span = one(conn, "SELECT 1 AS x FROM book WHERE kind = 'supplementary' AND for_charge_sheet_id = :cs", {"cs": charge_sheet_id})
    form_col = one(conn, "SELECT in_form_column FROM segment_code WHERE code = :c", {"c": code})
    if rule and form_col:
        # the two view-level rules of section 3.5, checked before writing so the board never shows a contradiction
        if rule["needs_span"] == "yes" and not has_span and not form_col["in_form_column"]:
            raise Refused(f"{status} needs at least one span of {code} for this report. Add the span first, or choose MISSING / NA.",
                          "check_status_without_span", 422)
        if rule["needs_span"] == "no" and has_span:
            raise Refused(f"{status} must have no span, but a span of {code} exists for this report. If those pages are only a "
                          "covering letter or a list, re-code them X01 / X04 first (architecture, section 21 item 18).",
                          "check_span_contradicts_status", 422)
    before = one(conn, "SELECT * FROM segment_status WHERE charge_sheet_id = :cs AND code = :c", {"cs": charge_sheet_id, "c": code})
    after = _db(conn, """
        INSERT INTO segment_status (charge_sheet_id, code, status, other_charge_sheet_id, note, suggested_by, confirmed_by, confirmed_at)
        VALUES (:cs, :c, :st, :o, :n, :u, :u, now())
        ON CONFLICT (charge_sheet_id, code) DO UPDATE SET status = :st, other_charge_sheet_id = :o, note = :n,
               confirmed_by = :u, confirmed_at = now(), updated_at = now() RETURNING *""",
                {"cs": charge_sheet_id, "c": code, "st": status, "o": other_charge_sheet_id, "n": note, "u": user.username})
    if status == "ERROR":                                       # section 3.5: ERROR "needs a span, and an issue is raised"
        from app.pipeline.common import raise_issue

        raise_issue(conn, kind="status_error", severity="high", case_id=case_id, charge_sheet_id=charge_sheet_id,
                    description=f"{code} is marked ERROR for this report: {note or 'no note given'}. A factual error to resolve.",
                    dedupe_key=f"status-error:{charge_sheet_id}:{code}", created_by=user.username)
    _log(conn, user, "status.set", "segment_status", f"{charge_sheet_id}:{code}", case_id, before=before, after=after)
    assert after is not None
    return after


# --------------------------------------------------------------------------- issues and OCR readings
def resolve_issue(conn: Connection, user: User, case_id: int, issue_id: int, decision: str, note: str | None) -> dict[str, Any]:
    before = one(conn, "SELECT * FROM issue WHERE id = :i AND case_id = :c", {"i": issue_id, "c": case_id})
    if before is None:
        raise Refused("No such issue in this case.", status=404)
    if decision not in ("resolved", "rejected", "open"):
        raise Refused("Decision must be resolved, rejected or open.", status=422)
    after = _db(conn, """UPDATE issue SET status = :d, resolved_by = CASE WHEN CAST(:d AS text) = 'open' THEN NULL ELSE :u END,
                                          resolved_at = CASE WHEN CAST(:d AS text) = 'open' THEN NULL ELSE now() END, resolution_note = :n
                         WHERE id = :i RETURNING *""", {"d": decision, "u": user.username, "n": note, "i": issue_id})
    if decision != "open":
        execute(conn, "INSERT INTO review (issue_id, reviewer, decision, note) VALUES (:i, :u, :d, :n)",
                {"i": issue_id, "u": user.username, "d": "confirmed" if decision == "resolved" else "rejected", "n": note})
    _log(conn, user, f"issue.{decision}", "issue", issue_id, case_id, before=before, after=after)
    assert after is not None
    return after


def choose_reading(conn: Connection, user: User, case_id: int, disagreement_id: int, chosen: str) -> dict[str, Any]:
    """A person says what the page really shows. The two machine readings and the OCR rows are NOT changed:
    the choice is stored beside them, and the linked issue is closed."""
    before = one(conn, """SELECT d.* FROM ocr_disagreement d JOIN page p ON p.id = d.page_id JOIN book b ON b.id = p.book_id
                          WHERE d.id = :d AND b.case_id = :c""", {"d": disagreement_id, "c": case_id})
    if before is None:
        raise Refused("No such disagreement in this case.", status=404)
    chosen = chosen.strip()
    if not chosen or len(chosen) > 200:
        raise Refused("Type the reading as it appears on the page (1 to 200 characters).", status=422)
    after = _db(conn, "UPDATE ocr_disagreement SET chosen_reading = :r, resolved_by = :u, resolved_at = now() WHERE id = :d RETURNING *",
                {"r": chosen, "u": user.username, "d": disagreement_id})
    if before["issue_id"]:
        execute(conn, """UPDATE issue SET status = 'resolved', resolved_by = :u, resolved_at = now(),
                         resolution_note = :n WHERE id = :i AND status = 'open'""",
                {"u": user.username, "n": f"reading chosen: {chosen}", "i": before["issue_id"]})
    _log(conn, user, "ocr.choose_reading", "ocr_disagreement", disagreement_id, case_id, before=before, after=after)
    assert after is not None
    return after


def set_printed_page(conn: Connection, user: User, case_id: int, page_id: int, printed_page: int | None) -> dict[str, Any]:
    before = one(conn, "SELECT p.* FROM page p JOIN book b ON b.id = p.book_id WHERE p.id = :p AND b.case_id = :c", {"p": page_id, "c": case_id})
    if before is None:
        raise Refused("No such page in this case.", status=404)
    after = _db(conn, "UPDATE page SET printed_page = :n, printed_page_source = 'person', printed_page_confidence = 1 WHERE id = :p RETURNING *",
                {"n": printed_page, "p": page_id})
    _log(conn, user, "page.set_printed_number", "page", page_id, case_id,
         before={"printed_page": before["printed_page"], "source": before["printed_page_source"]}, after={"printed_page": printed_page, "source": "person"})
    assert after is not None
    return after
