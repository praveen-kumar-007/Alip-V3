"""A person's decisions on the evidence side: tally lines, identifier conflicts, and extracted values.

The order of power (CLAUDE.md): exact rules decide, machine learning only suggests, a person confirms.
A semantic (pass 4) proposal becomes MATCHED only here, with the person's name; the database refuses it
any other way (core CHECK tally_check3). Conflicts are never merged or deleted: a person records one of
four decisions. Every action is audited with the value before and after.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import Connection

from app.core.audit import audit
from app.core.security import User
from app.db.session import execute, one, rows
from app.pipeline.s8_extract import EXTRACTION_TABLES
from app.services.books import Refused
from app.services.review import _db

DECISIONS = ("same_item", "two_items", "ocr_error", "genuine_irregularity")
PROOF_COLUMNS = {"id", "case_id", "charge_sheet_id", "span_id", "book_id", "page_ref", "region", "value_as_written", "value_normalised",
                 "confidence", "created_by", "confirmed_by", "confirmed_at", "superseded_by", "created_at"}


# Every *_id field an extracted row may carry, and the query that proves the linked row belongs to the case.
_PERSON = "SELECT 1 AS x FROM person WHERE id = :id AND case_id = :c"
LINKED_ROWS = {
    "person_id": _PERSON, "maker_person_id": _PERSON, "accused_person_id": _PERSON,
    "fir_id": "SELECT 1 AS x FROM fir WHERE id = :id AND case_id = :c",
    "statement_id": "SELECT 1 AS x FROM statement WHERE id = :id AND case_id = :c",
    "expert_report_id": "SELECT 1 AS x FROM expert_report WHERE id = :id AND case_id = :c",
    "panchnama_id": "SELECT 1 AS x FROM panchnama WHERE id = :id AND case_id = :c",
    "parade_id": "SELECT 1 AS x FROM identification_parade WHERE id = :id AND case_id = :c",
    "order_event_id": "SELECT 1 AS x FROM custody_event WHERE id = :id AND case_id = :c",
    "seizure_id": "SELECT 1 AS x FROM seizure WHERE id = :id AND case_id = :c",
    "seized_item_id": "SELECT 1 AS x FROM seized_item si JOIN seizure sz ON sz.id = si.seizure_id WHERE si.id = :id AND sz.case_id = :c",
}


def _tally_in_case(conn: Connection, tally_id: int, case_id: int) -> dict[str, Any]:
    t = one(conn, """SELECT t.* FROM tally t JOIN seized_item si ON si.id = t.seized_item_id JOIN seizure sz ON sz.id = si.seizure_id
                     WHERE t.id = :t AND sz.case_id = :c""", {"t": tally_id, "c": case_id})
    if t is None:
        raise Refused("No such tally line in this case.", status=404)
    return t


def _log(conn: Connection, user: User, action: str, entity: str, entity_id: Any, case_id: int, before: Any, after: Any) -> None:
    audit(conn, actor=user.username, actor_role=user.role, action=action, entity=entity, entity_id=entity_id, case_id=case_id, before=before, after=after)


def confirm_match(conn: Connection, user: User, case_id: int, tally_id: int, handover_item_id: int | None = None) -> dict[str, Any]:
    """A person confirms a PROBABLE match (or one particular proposed reference). It becomes MATCHED in their name."""
    before = _tally_in_case(conn, tally_id, case_id)
    if before["status"] not in ("PROBABLE", "PARTIAL", "MATCHED"):
        raise Refused(f"A {before['status']} line has no proposed match to confirm.", status=422)
    target = handover_item_id or before["handover_item_id"]
    ref = one(conn, "SELECT * FROM tally_reference WHERE tally_id = :t AND handover_item_id = :h", {"t": tally_id, "h": target})
    if ref is None:
        raise Refused("That supplied item is not a proposed match of this line.", status=422)
    execute(conn, "UPDATE tally_reference SET result = 'MATCHED' WHERE id = :r", {"r": ref["id"]})
    after = _db(conn, """UPDATE tally SET status = 'MATCHED', handover_item_id = :h, pass_no = coalesce(CAST(:p AS int), pass_no), similarity = coalesce(CAST(:s AS numeric), similarity),
                                          missing_pages = NULL, confirmed_by = :u, decided_at = now() WHERE id = :t RETURNING *""",
                {"h": target, "p": ref["pass_no"], "s": ref["similarity"], "u": user.username, "t": tally_id})
    execute(conn, "INSERT INTO review (entity, entity_id, reviewer, decision) VALUES ('tally', :t, :u, 'confirmed')", {"t": str(tally_id), "u": user.username})
    _log(conn, user, "tally.confirm", "tally", tally_id, case_id, before, after)
    assert after is not None
    return after


def reject_match(conn: Connection, user: User, case_id: int, tally_id: int, handover_item_id: int | None, note: str | None) -> dict[str, Any]:
    """A person says a proposed match is wrong. The pair is remembered and never proposed again."""
    before = _tally_in_case(conn, tally_id, case_id)
    target = handover_item_id or before["handover_item_id"]
    if target is None or not one(conn, "SELECT 1 AS x FROM tally_reference WHERE tally_id = :t AND handover_item_id = :h", {"t": tally_id, "h": target}):
        raise Refused("That supplied item is not a proposed match of this line.", status=422)
    execute(conn, "UPDATE tally_reference SET result = 'REJECTED' WHERE tally_id = :t AND handover_item_id = :h", {"t": tally_id, "h": target})
    if before["status"] == "MATCHED" and before["confirmed_by"] and target != before["handover_item_id"]:
        # a person already confirmed where this item was supplied; turning down ANOTHER proposal leaves that decision alone
        _log(conn, user, "tally.reject", "tally", tally_id, case_id, before, {**before, "rejected_handover_item_id": target, "note": note})
        return before
    left = rows(conn, """SELECT handover_item_id, pass_no, similarity, matched_on, result FROM tally_reference
                         WHERE tally_id = :t AND result IS DISTINCT FROM 'REJECTED'
                         ORDER BY (result = 'MATCHED') DESC, pass_no NULLS LAST, id""", {"t": tally_id})
    if left:                                                    # other places still stand: the line follows the best of them
        best = left[0]
        status = "MATCHED" if best["result"] in ("MATCHED", None) else best["result"]
        if status == "MATCHED" and best["pass_no"] == 4:
            status = "PROBABLE"                                 # a semantic hit nobody confirmed stays a proposal
        after = _db(conn, """UPDATE tally SET status = :st, handover_item_id = :h, pass_no = :p, similarity = :s, matched_on = :on,
                                              missing_pages = CASE WHEN CAST(:st AS text) = 'PARTIAL' THEN missing_pages END,
                                              confirmed_by = CASE WHEN CAST(:st AS text) = 'MATCHED' THEN confirmed_by END, decided_at = now()
                             WHERE id = :t RETURNING *""",
                    {"st": status, "h": best["handover_item_id"], "p": best["pass_no"], "s": best["similarity"], "on": best["matched_on"], "t": tally_id})
    else:
        after = _db(conn, """UPDATE tally SET status = 'REJECTED', handover_item_id = :h, missing_pages = NULL, confirmed_by = :u, decided_at = now()
                             WHERE id = :t RETURNING *""", {"h": target, "u": user.username, "t": tally_id})
    execute(conn, "INSERT INTO review (entity, entity_id, reviewer, decision, note) VALUES ('tally', :t, :u, 'rejected', :n)",
            {"t": str(tally_id), "u": user.username, "n": note})
    _log(conn, user, "tally.reject", "tally", tally_id, case_id, before, {**(after or {}), "rejected_handover_item_id": target, "note": note})
    assert after is not None
    return after


def set_partial(conn: Connection, user: User, case_id: int, tally_id: int, missing_pages: str) -> dict[str, Any]:
    """A person records that only part was supplied, and what is missing ('5 of 9 contract notes')."""
    before = _tally_in_case(conn, tally_id, case_id)
    if before["handover_item_id"] is None:
        raise Refused("Nothing has been found for this item, so it cannot be partly supplied.", "tally_check2", 422)
    if not missing_pages.strip():
        raise Refused("Say what is missing.", "tally_check4", 422)
    after = _db(conn, "UPDATE tally SET status = 'PARTIAL', missing_pages = :m, confirmed_by = :u, decided_at = now() WHERE id = :t RETURNING *",
                {"m": missing_pages.strip()[:500], "u": user.username, "t": tally_id})
    _log(conn, user, "tally.set_partial", "tally", tally_id, case_id, before, after)
    assert after is not None
    return after


def decide_conflict(conn: Connection, user: User, case_id: int, side: str, id_kind: str, value_norm: str, decision: str,
                    note: str | None) -> dict[str, Any]:
    if decision not in DECISIONS:
        raise Refused("The decision must be one of: " + ", ".join(DECISIONS) + ".", "conflict_decision_decision_check", 422)
    view = "v_identifier_conflict_case" if side == "seized" else "v_identifier_conflict_supplied"
    if side not in ("seized", "supplied") or not one(
            conn, f"SELECT 1 AS x FROM {view} WHERE case_id = :c AND id_kind = :k AND value_norm = :v", {"c": case_id, "k": id_kind, "v": value_norm}):
        raise Refused("No such conflict in this case.", status=404)
    before = one(conn, "SELECT * FROM conflict_decision WHERE case_id = :c AND side = :s AND id_kind = :k AND value_norm = :v",
                 {"c": case_id, "s": side, "k": id_kind, "v": value_norm})
    after = _db(conn, """
        INSERT INTO conflict_decision (case_id, side, id_kind, value_norm, decision, decided_by, note)
        VALUES (:c, :s, :k, :v, :d, :u, :n)
        ON CONFLICT (case_id, side, id_kind, value_norm) DO UPDATE SET decision = :d, decided_by = :u, decided_at = now(), note = :n
        RETURNING *""", {"c": case_id, "s": side, "k": id_kind, "v": value_norm, "d": decision, "u": user.username, "n": note})
    _log(conn, user, "conflict.decide", "conflict_decision", f"{side}:{id_kind}:{value_norm}", case_id, before, after)
    assert after is not None
    return after


# --------------------------------------------------------------------------- extracted values (the 23 parts)
def fact_columns(conn: Connection, table: str) -> list[dict[str, Any]]:
    if table not in EXTRACTION_TABLES:
        raise Refused("Not an extraction table.", status=404)
    return rows(conn, """SELECT column_name AS name, data_type AS type, is_nullable = 'YES' AS nullable
                         FROM information_schema.columns WHERE table_schema = 'alip' AND table_name = :t ORDER BY ordinal_position""", {"t": table})


def add_fact(conn: Connection, user: User, case_id: int, table: str, *, span_id: int, page_ref: int, value_as_written: str,
             values: dict[str, Any], supersedes: int | None = None) -> dict[str, Any]:
    """A person enters or corrects an extracted value. It must cite a span and a page of that span, and
    carry the exact words. A correction is a NEW row; the old row is kept and marked superseded."""
    cols = {c["name"] for c in fact_columns(conn, table)} - PROOF_COLUMNS
    unknown = set(values) - cols
    if unknown:
        raise Refused(f"Unknown field(s) for {table}: {', '.join(sorted(unknown))}.", status=422)
    for name, value in values.items():                           # a linked row must be a row of THIS case (security review H4)
        if name.endswith("_id") and value is not None:
            where = LINKED_ROWS.get(name)
            if where is None or not isinstance(value, int) or not one(conn, where, {"id": value, "c": case_id}):
                raise Refused(f"{name}: no such row in this case.", status=422)
    span = one(conn, "SELECT s.* FROM segment_span s JOIN book b ON b.id = s.book_id WHERE s.id = :s AND b.case_id = :c", {"s": span_id, "c": case_id})
    if span is None:
        raise Refused("No such span in this case.", status=404)
    if not span["start_page"] <= page_ref <= span["end_page"]:
        raise Refused(f"File page {page_ref} is outside the span (pages {span['start_page']}-{span['end_page']}).",
                      "check_fact_page_outside_span", 422)
    data = {**values, "case_id": case_id, "charge_sheet_id": span["charge_sheet_id"], "span_id": span_id, "book_id": span["book_id"],
            "page_ref": page_ref, "region": span["region"], "value_as_written": value_as_written, "confidence": 1,
            "created_by": user.username, "confirmed_by": user.username}
    names = ", ".join(data)                                     # names are checked against the catalogue above
    row = _db(conn, f"INSERT INTO {table} ({names}, confirmed_at) VALUES ({', '.join(':' + k for k in data)}, now()) RETURNING *", data)
    assert row is not None
    if supersedes is not None:
        n = execute(conn, f"UPDATE {table} SET superseded_by = :new WHERE id = :old AND case_id = :c AND superseded_by IS NULL",
                    {"new": row["id"], "old": supersedes, "c": case_id})
        if not n:
            raise Refused("The value to correct does not exist in this case, or was already corrected.", status=404)
    _log(conn, user, "fact.add" if supersedes is None else "fact.correct", table, row["id"], case_id,
         {"superseded": supersedes} if supersedes else None, row)
    return row


def confirm_fact(conn: Connection, user: User, case_id: int, table: str, fact_id: int) -> dict[str, Any]:
    if table not in EXTRACTION_TABLES:
        raise Refused("Not an extraction table.", status=404)
    before = one(conn, f"SELECT * FROM {table} WHERE id = :i AND case_id = :c", {"i": fact_id, "c": case_id})
    if before is None:
        raise Refused("No such value in this case.", status=404)
    after = _db(conn, f"UPDATE {table} SET confirmed_by = :u, confirmed_at = now() WHERE id = :i RETURNING *", {"u": user.username, "i": fact_id})
    _log(conn, user, "fact.confirm", table, fact_id, case_id, before, after)
    assert after is not None
    return after
