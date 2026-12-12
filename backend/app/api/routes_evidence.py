"""Evidence routes: the seizure list, the supply register, the tally, identifier conflicts, the export."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import Connection

from app.api.deps import case_of, db, open_case, reader, reviewer
from app.core.audit import audit
from app.core.security import User
from app.db.session import execute, one, rows
from app.pipeline import runner
from app.services import canonical, evidence, export, master, seizure_check, tally_export
from app.services.books import Refused

router = APIRouter(tags=["evidence"])


class TallyDecision(BaseModel):
    handover_item_id: int | None = None
    note: str | None = Field(default=None, max_length=1000)


class PartialIn(BaseModel):
    missing_pages: str = Field(min_length=1, max_length=500)


class ConflictIn(BaseModel):
    side: str = Field(default="seized", pattern="^(seized|supplied)$")
    id_kind: str = Field(max_length=30)
    value_norm: str = Field(min_length=1, max_length=120)
    decision: str = Field(max_length=40)
    note: str | None = Field(default=None, max_length=1000)


@router.get("/cases/{case_id}/seizures")
def seizures(case_id: int, user: User = Depends(reader), conn: Connection = Depends(db)) -> list[dict[str, Any]]:
    """The seizure list as read from the charge sheet: memos, and each item exactly as written with its page."""
    open_case(conn, user, case_id)
    # Each memo also carries the pages of its paper and what the Panchnamas part read from the same paper (its number,
    # place, from whom): many memos do not write their number where the seizure reader looks, and the screen shows the
    # number read there, saying so, instead of "[not stated]". In the order of the papers: file, then page.
    memos = rows(conn, """
        SELECT sz.id, sz.case_id, sz.memo_no, sz.memo_date, sz.memo_date_as_written, sz.place, sz.by_other_agency, sz.seized_from_as_written,
               sz.io_name, sz.source_code, sz.book_id, sz.page_ref, sz.span_id, sz.evidence_text, sz.created_by, sz.confirmed_by,
               sz.memo_type, sz.number_source, sz.pages_note, b.file_name,
               coalesce(sz.start_page, sp.start_page) AS start_page, coalesce(sz.end_page, sp.end_page) AS end_page,
               (SELECT row_to_json(x) FROM (SELECT pn.memo_no, pn.place, pn.source_person, pn.memo_date, pn.memo_date_time_as_written,
                                                   pn.created_by, pn.page_ref
                                            FROM panchnama pn
                                            WHERE pn.book_id = sz.book_id AND pn.superseded_by IS NULL
                                              AND pn.page_ref BETWEEN coalesce(sz.start_page, sp.start_page) AND coalesce(sz.end_page, sp.end_page)
                                            ORDER BY (pn.place IS NULL AND pn.source_person IS NULL), (pn.created_by NOT LIKE 'llm:%'), pn.page_ref, pn.id
                                            LIMIT 1) x) AS read_in_parts
        FROM seizure sz LEFT JOIN book b ON b.id = sz.book_id LEFT JOIN segment_span sp ON sp.id = sz.span_id
        WHERE sz.case_id = :c ORDER BY sz.book_id NULLS LAST, coalesce(sz.start_page, sp.start_page, sz.page_ref), sz.id""", {"c": case_id})
    items = rows(conn, """
        SELECT si.id, si.seizure_id, si.item_no_as_written, si.description, si.item_kind, c.name AS kind_name, si.copy_kind,
               si.copy_kind_evidence, si.quantity, si.item_date, si.amount, si.pages_stated, si.book_id, si.page_ref, si.span_id,
               si.is_not_specified, si.created_by, si.confirmed_by, si.parent_item_id, si.details,
               (SELECT json_agg(json_build_object('kind', d.id_kind, 'as_written', d.value_as_written, 'normalised', d.value_norm))
                  FROM doc_identifier d WHERE d.seized_item_id = si.id) AS identifiers,
               (SELECT row_to_json(ph) FROM item_physical ph WHERE ph.seized_item_id = si.id LIMIT 1) AS physical
        FROM seized_item si JOIN seizure sz ON sz.id = si.seizure_id JOIN thing_kind c ON c.kind = si.item_kind
        WHERE sz.case_id = :c ORDER BY si.seizure_id, si.id""", {"c": case_id})
    relations = rows(conn, """SELECT cs2.seizure_id, cs2.relation, cs.label FROM charge_sheet_seizure cs2 JOIN charge_sheet cs ON cs.id = cs2.charge_sheet_id
                              JOIN seizure sz ON sz.id = cs2.seizure_id WHERE sz.case_id = :c""", {"c": case_id})
    canonical.attach(conn, "seizure", memos, key="canonical")      # the corrected place and person, beside the words as written (D-37)
    for m in memos:
        m["items"] = [i for i in items if i["seizure_id"] == m["id"]]
        m["reports"] = [r for r in relations if r["seizure_id"] == m["id"]]
    return memos


POSITION = {"SUPPLIED": {"IN CHARGE SHEET BUNDLE": "in the charge sheet", "IN SUPPLEMENTARY": "supplied later (M33)",
                         "IN BOTH PLACES": "in the charge sheet and supplied later"},
            "PARTLY SUPPLIED": "partly supplied", "PROBABLE": "likely match, to be confirmed", "NOT SUPPLIED": "NOT SUPPLIED",
            "NOT YET TALLIED": "not yet compared"}


@router.get("/cases/{case_id}/reconciliation")
def reconciliation(case_id: int, user: User = Depends(reader), conn: Connection = Depends(db)) -> dict[str, Any]:
    """The three lists side by side (D-26): for every article of every seizure memo, whether it is in the charge sheet,
    was handed over later (M33), or is not supplied; a summary per memo; and the police handovers received so far.
    A likeness nobody has confirmed is shown as that, never as supplied."""
    open_case(conn, user, case_id)
    items = rows(conn, """
        SELECT r.seizure_id, r.seized_item_id, r.item_no, r.written_in_list, r.listed_book_id, r.listed_page, r.supply_position, r.where_found,
               r.tally_id, r.tally_status, r.matched_on, r.confirmed_by, r.refs, k.name AS kind_name, r.listed_copy_kind, si.created_by AS read_by,
               si.confirmed_by AS article_confirmed_by
        FROM v_register_detail r JOIN seized_item si ON si.id = r.seized_item_id JOIN thing_kind k ON k.kind = si.item_kind
        WHERE r.case_id = :c AND si.parent_item_id IS NULL
        ORDER BY r.seizure_id, r.listed_page, CASE WHEN r.item_no ~ '^[0-9]+$' THEN r.item_no::int END NULLS LAST, r.seized_item_id""", {"c": case_id})
    names = {b["id"]: b["file_name"] for b in rows(conn, "SELECT id, file_name FROM book WHERE case_id = :c", {"c": case_id})}
    for it in items:
        where = POSITION.get(it["supply_position"], it["supply_position"])
        it["position"] = where.get(it["where_found"], "supplied") if isinstance(where, dict) else where
        it["listed_file"] = names.get(it["listed_book_id"])          # the proof of the article: the file and page of the memo line
        for ref in it.get("refs") or []:
            ref["file_name"] = names.get(ref.get("book_id"))
    # each memo with its own proof: the file, its pages, and the words of its heading as they stand on the first page
    memos = rows(conn, """SELECT sz.id AS seizure_id, sz.memo_no, sz.memo_type, sz.memo_date, sz.memo_date_as_written, sz.place,
                                 sz.seized_from_as_written, sz.book_id, b.file_name, sz.evidence_text, sz.pages_note,
                                 coalesce(sz.start_page, sz.page_ref) AS start_page, sz.end_page,
                                 (SELECT row_to_json(x) FROM (SELECT pn.place, pn.source_person, pn.memo_date FROM panchnama pn
                                    WHERE pn.book_id = sz.book_id AND pn.superseded_by IS NULL AND pn.page_ref BETWEEN sz.start_page AND sz.end_page
                                    ORDER BY (pn.place IS NULL AND pn.source_person IS NULL), (pn.created_by NOT LIKE 'llm:%'), pn.page_ref, pn.id LIMIT 1) x) AS read_in_parts
                          FROM seizure sz LEFT JOIN book b ON b.id = sz.book_id WHERE sz.case_id = :c
                          ORDER BY sz.book_id NULLS LAST, coalesce(sz.start_page, sz.page_ref), sz.id""", {"c": case_id})
    keys = ("listed", "in_charge_sheet", "supplied_later", "partly", "probable", "not_supplied")
    totals = dict.fromkeys(keys, 0)
    for m in memos:
        mine = [i for i in items if i["seizure_id"] == m["seizure_id"]]
        m["items"] = mine
        m["listed"] = len(mine)
        m["in_charge_sheet"] = len([i for i in mine if i["supply_position"] == "SUPPLIED" and i["where_found"] in ("IN CHARGE SHEET BUNDLE", "IN BOTH PLACES")])
        m["supplied_later"] = len([i for i in mine if i["supply_position"] == "SUPPLIED" and i["where_found"] == "IN SUPPLEMENTARY"])
        m["partly"] = len([i for i in mine if i["supply_position"] == "PARTLY SUPPLIED"])
        m["probable"] = len([i for i in mine if i["supply_position"] == "PROBABLE"])
        m["not_supplied"] = len([i for i in mine if i["supply_position"] in ("NOT SUPPLIED", "NOT YET TALLIED")])
        for k in keys:
            totals[k] += m[k]
    handovers = rows(conn, """
        SELECT e.id, e.mode, e.handed_on, e.handed_by, e.covering_letter, e.receipt, b.id AS book_id, b.file_name, b.received_on, b.page_count,
               cs.label AS for_report, count(hi.id) AS items,
               count(hi.id) FILTER (WHERE hi.item_kind IN ('object', 'vehicle')) AS physical_objects,
               count(hi.id) FILTER (WHERE EXISTS (SELECT 1 FROM tally t WHERE t.handover_item_id = hi.id AND t.status = 'UNLISTED')) AS not_in_any_seizure_list
        FROM handover_event e JOIN book b ON b.id = e.book_id LEFT JOIN charge_sheet cs ON cs.id = b.for_charge_sheet_id
        LEFT JOIN handover_item hi ON hi.event_id = e.id
        WHERE e.case_id = :c AND e.mode <> 'in_chargesheet_bundle' GROUP BY e.id, b.id, cs.label ORDER BY b.received_on NULLS LAST, e.id""", {"c": case_id})
    in_sheet = rows(conn, """SELECT count(hi.id) AS documents FROM handover_event e JOIN handover_item hi ON hi.event_id = e.id
                             WHERE e.case_id = :c AND e.mode = 'in_chargesheet_bundle'""", {"c": case_id})
    m33 = rows(conn, """SELECT cs.label AS report, st.status, st.note, st.suggested_by, st.confirmed_by FROM segment_status st
                        JOIN charge_sheet cs ON cs.id = st.charge_sheet_id JOIN fir f ON f.id = cs.fir_id
                        WHERE f.case_id = :c AND st.code = 'M33' ORDER BY cs.id""", {"c": case_id})
    return {"memos": memos, "totals": totals, "handovers": handovers, "documents_in_charge_sheet": in_sheet[0]["documents"] if in_sheet else 0,
            "m33": m33, "note": "A likely match is a proposal by a machine. It counts as supplied only after a person confirms it."}


@router.get("/cases/{case_id}/documents-vs-seizure")
def documents_vs_seizure(case_id: int, user: User = Depends(reader), conn: Connection = Depends(db)) -> dict[str, Any]:
    """The tally read the OTHER way (user's instruction of 2 December 2026): for every paper filed in the charge sheet
    (the documentary evidence, M28, and the complainant's papers, M12 / M13) and every paper handed over later (M33),
    is it in a seizure memo, and in which one? Each row carries both proofs: the page of the paper itself, and the page
    of the memo line that lists it. A likeness nobody confirmed is shown as that, never as listed."""
    open_case(conn, user, case_id)
    docs = rows(conn, """
        SELECT hi.id, hi.description, k.name AS kind_name, hi.copy_kind, hi.book_id, b.file_name, hi.page_start, hi.page_end,
               sp.code AS part_code, (e.mode <> 'in_chargesheet_bundle') AS handed_over_later, b.received_on,
               (SELECT json_agg(json_build_object(
                          'seized_item_id', si.id, 'tally_id', t.id, 'memo_no', sz.memo_no, 'memo_type', sz.memo_type, 'item_no', si.item_no_as_written,
                          'written', si.description, 'memo_book_id', si.book_id, 'memo_page', si.page_ref, 'memo_file', mb.file_name,
                          'result', tr.result, 'matched_on', tr.matched_on, 'similarity', tr.similarity, 'confirmed_by', t.confirmed_by)
                        ORDER BY (tr.result <> 'MATCHED'), tr.similarity DESC NULLS LAST, si.id)
                  FROM tally_reference tr JOIN tally t ON t.id = tr.tally_id JOIN seized_item si ON si.id = t.seized_item_id
                  JOIN seizure sz ON sz.id = si.seizure_id LEFT JOIN book mb ON mb.id = si.book_id
                 WHERE tr.handover_item_id = hi.id AND tr.result IS DISTINCT FROM 'REJECTED' AND t.status IN ('MATCHED', 'PARTIAL', 'PROBABLE')) AS listed_in
        FROM handover_item hi JOIN handover_event e ON e.id = hi.event_id JOIN thing_kind k ON k.kind = hi.item_kind
        LEFT JOIN book b ON b.id = hi.book_id LEFT JOIN segment_span sp ON sp.id = hi.span_id
        WHERE e.case_id = :c ORDER BY (e.mode <> 'in_chargesheet_bundle'), b.received_on NULLS FIRST, hi.book_id, hi.page_start, hi.id""", {"c": case_id})
    totals = {"papers": len(docs), "in_a_seizure_memo": 0, "likely": 0, "in_no_seizure_memo": 0}
    for d in docs:
        d["listed_in"] = d["listed_in"] or []
        if any(r["result"] == "MATCHED" for r in d["listed_in"]):
            d["position"], key = "listed in a seizure memo", "in_a_seizure_memo"
        elif d["listed_in"]:
            d["position"], key = "likely listed, to be confirmed", "likely"
        else:
            d["position"], key = "in no seizure memo", "in_no_seizure_memo"
        totals[key] += 1
    return {"documents": docs, "totals": totals,
            "note": "A likely match is a proposal by a machine. Open both pages and compare before relying on it."}


@router.get("/cases/{case_id}/supplied")
def supplied(case_id: int, user: User = Depends(reader), conn: Connection = Depends(db)) -> list[dict[str, Any]]:
    """What the police supplied: items inside the charge sheet bundle and in every supplementary book."""
    open_case(conn, user, case_id)
    return rows(conn, """
        SELECT hi.id, hi.item_kind, c.name AS kind_name, hi.copy_kind, hi.copy_kind_evidence, hi.description, hi.pages, hi.book_id,
               b.file_name, hi.page_start, hi.page_end, hi.span_id, hi.extra_fields, e.mode, e.handed_on, b.received_on, e.to_accused_id,
               (SELECT json_agg(json_build_object('kind', d.id_kind, 'as_written', d.value_as_written, 'normalised', d.value_norm))
                  FROM doc_identifier d WHERE d.handover_item_id = hi.id) AS identifiers,
               EXISTS (SELECT 1 FROM tally t WHERE t.handover_item_id = hi.id AND t.status = 'UNLISTED') AS unlisted
        FROM handover_item hi JOIN handover_event e ON e.id = hi.event_id JOIN thing_kind c ON c.kind = hi.item_kind
        LEFT JOIN book b ON b.id = hi.book_id
        WHERE e.case_id = :c ORDER BY (e.mode <> 'in_chargesheet_bundle'), b.received_on NULLS FIRST, hi.book_id, hi.page_start""", {"c": case_id})


@router.get("/cases/{case_id}/register")
def register(case_id: int, position: str | None = Query(default=None, max_length=30), user: User = Depends(reader),
             conn: Connection = Depends(db)) -> dict[str, Any]:
    """The supply register: what is written, what was supplied, where (bundle, supplementary, both, not yet),
    with page and original/xerox for each reference, and for a PROBABLE line the score and both texts."""
    open_case(conn, user, case_id)
    items = rows(conn, """SELECT r.*, b.file_name AS listed_file FROM v_register_detail r LEFT JOIN book b ON b.id = r.listed_book_id
                          WHERE r.case_id = :c AND (CAST(:p AS text) IS NULL OR r.supply_position = :p)
                          ORDER BY r.memo_no, r.seized_item_id""", {"c": case_id, "p": position})
    # two files of one case both have a "page 207": every reference says which file its page is in
    names = {b["id"]: b["file_name"] for b in rows(conn, "SELECT id, file_name FROM book WHERE case_id = :c", {"c": case_id})}
    for it in items:
        for ref in it.get("refs") or []:
            ref["file_name"] = names.get(ref.get("book_id"))
    return {"items": items,
            "summary": rows(conn, "SELECT * FROM v_seizure_supply_summary WHERE case_id = :c ORDER BY memo_no", {"c": case_id}),
            "supplied_not_listed": rows(conn, """
                SELECT v.id, v.item_kind, v.description, v.pages, hi.book_id, b.file_name, hi.page_start, hi.copy_kind
                FROM v_supplied_not_listed v JOIN handover_item hi ON hi.id = v.id JOIN handover_event e ON e.id = hi.event_id
                LEFT JOIN book b ON b.id = hi.book_id WHERE e.case_id = :c ORDER BY hi.book_id, hi.page_start""", {"c": case_id}),
            "retally_queue": rows(conn, """SELECT q.* FROM v_retally_queue q JOIN seized_item si ON si.id = q.seized_item_id
                                           JOIN seizure sz ON sz.id = si.seizure_id WHERE sz.case_id = :c ORDER BY q.seized_item_id""", {"c": case_id}),
            "note": "A thing found in both places is not an error: both references are shown and it is counted once."}


@router.get("/cases/{case_id}/not-supplied-per-accused")
def not_supplied_per_accused(case_id: int, user: User = Depends(reader), conn: Connection = Depends(db)) -> dict[str, Any]:
    open_case(conn, user, case_id)
    return {"items": rows(conn, "SELECT * FROM v_not_supplied_per_accused WHERE case_id = :c ORDER BY accused, memo_no, seized_item_id", {"c": case_id}),
            "open_decision": "Section 23.4, decision 4: confirm on real cases whether the police gave different sets to different "
                             "accused. Until an accused is linked to a canonical person and a handover is addressed to them, this list "
                             "treats the charge sheet bundle and unaddressed handovers as given to every accused."}


@router.post("/cases/{case_id}/retally", status_code=202)
def retally(case_id: int, user: User = Depends(reviewer), conn: Connection = Depends(db)) -> dict[str, Any]:
    """Queue the tally again for the open items of the case (items already supplied are not re-decided)."""
    open_case(conn, user, case_id)
    if one(conn, "SELECT 1 AS x FROM job WHERE case_id = :c AND kind = 'retally' AND status IN ('queued','running')", {"c": case_id}):
        raise Refused("The tally is already queued or running for this case.")
    job_id = runner.enqueue(conn, kind="retally", case_id=case_id, created_by=user.username)
    audit(conn, actor=user.username, actor_role=user.role, action="tally.rerun", entity="court_case", entity_id=case_id, case_id=case_id, after={"job_id": job_id})
    return {"job_id": job_id}


class SeizureCheckIn(BaseModel):
    seizure_id: int | None = None          # None: every seizure memo of the case
    method: Literal["gathered", "full_read"] = "gathered"          # D-46 (the default) or D-45


@router.post("/cases/{case_id}/seizure-check", status_code=202)
def start_seizure_check(case_id: int, body: SeizureCheckIn, user: User = Depends(reviewer), conn: Connection = Depends(db)) -> dict[str, Any]:
    """Check again, by rules R1-R9, every article that is not found (not supplied, rejected, likely, never tallied):
    the whole case, or one seizure memo. `gathered` (D-46): ALIP gathers the pages by its loose rules and the model
    decides, five articles at a time; `full_read` (D-45): the model reads every page of the case."""
    open_case(conn, user, case_id)
    return seizure_check.start(conn, user, case_id, body.seizure_id, body.method)


@router.get("/cases/{case_id}/seizure-check/estimate")
def seizure_check_estimate(case_id: int, seizure_id: int | None = Query(default=None), method: Literal["gathered", "full_read"] = Query(default="gathered"),
                           user: User = Depends(reader), conn: Connection = Depends(db)) -> dict[str, Any]:
    """What a check of the whole case or of one memo would read, and roughly cost: shown before a person starts it."""
    open_case(conn, user, case_id)
    return seizure_check.estimate(conn, case_id, seizure_id, method)


@router.get("/cases/{case_id}/seizure-check")
def seizure_check_report(case_id: int, user: User = Depends(reader), conn: Connection = Depends(db)) -> dict[str, Any]:
    """Every article's position under rules R1-R9, the runs, and the summary of rule R9."""
    open_case(conn, user, case_id)
    return seizure_check.report(conn, case_id)


class NearMissDecision(BaseModel):
    check_id: int
    index: int = Field(ge=0)
    accept: bool
    note: str | None = Field(default=None, max_length=1000)


@router.get("/cases/{case_id}/near-misses")
def near_misses(case_id: int, user: User = Depends(reader), conn: Connection = Depends(db)) -> dict[str, Any]:
    """Every near miss of the check by the rules: the paper that came closest to an article and why it was not counted."""
    open_case(conn, user, case_id)
    return seizure_check.near_misses(conn, case_id)


@router.post("/cases/{case_id}/near-misses/decide")
def decide_near_miss(case_id: int, body: NearMissDecision, user: User = Depends(reviewer), conn: Connection = Depends(db)) -> dict[str, Any]:
    """A person accepts a near miss (the article is found, in their name) or sets it aside."""
    open_case(conn, user, case_id)
    return seizure_check.decide_near_miss(conn, user, case_id, body.check_id, body.index, body.accept, body.note)


@router.post("/tally/{tally_id}/confirm")
def confirm_match(tally_id: int, body: TallyDecision, user: User = Depends(reviewer), conn: Connection = Depends(db)) -> dict[str, Any]:
    """A person confirms a PROBABLE match. Only this makes a semantic proposal MATCHED."""
    return evidence.confirm_match(conn, user, case_of(conn, user, "tally", tally_id), tally_id, body.handover_item_id)


@router.post("/tally/{tally_id}/reject")
def reject_match(tally_id: int, body: TallyDecision, user: User = Depends(reviewer), conn: Connection = Depends(db)) -> dict[str, Any]:
    return evidence.reject_match(conn, user, case_of(conn, user, "tally", tally_id), tally_id, body.handover_item_id, body.note)


@router.post("/tally/{tally_id}/partial")
def set_partial(tally_id: int, body: PartialIn, user: User = Depends(reviewer), conn: Connection = Depends(db)) -> dict[str, Any]:
    return evidence.set_partial(conn, user, case_of(conn, user, "tally", tally_id), tally_id, body.missing_pages)


@router.get("/cases/{case_id}/conflicts")
def conflicts(case_id: int, user: User = Depends(reader), conn: Connection = Depends(db)) -> dict[str, Any]:
    """The same identifier on two or more articles, with every memo, item, page and original/xerox mark.
    Never merged, never deleted: a person records one of four decisions."""
    open_case(conn, user, case_id)
    seized = rows(conn, "SELECT * FROM v_identifier_conflict_case WHERE case_id = :c ORDER BY (decision_recorded IS NOT NULL), id_kind, value_norm", {"c": case_id})
    detail = rows(conn, """SELECT d.*, b.file_name FROM v_identifier_conflict_detail d LEFT JOIN book b ON b.id = d.book_id
                           WHERE d.case_id = :c ORDER BY d.memo_no, d.seized_item_id""", {"c": case_id})
    for s in seized:
        s["articles_detail"] = [d for d in detail if (d["id_kind"], d["value_norm"]) == (s["id_kind"], s["value_norm"])]
    return {"seized": seized,
            "supplied": rows(conn, "SELECT * FROM v_identifier_conflict_supplied WHERE case_id = :c ORDER BY id_kind, value_norm", {"c": case_id}),
            "decisions": list(evidence.DECISIONS),
            "severity_rule": {"LOW": "exactly one original and the rest xerox", "HIGH": "two originals, or two copies with no original",
                              "REVIEW": "the original/xerox mark of an article is not known"}}


@router.post("/cases/{case_id}/conflicts/decision")
def decide_conflict(case_id: int, body: ConflictIn, user: User = Depends(reviewer), conn: Connection = Depends(db)) -> dict[str, Any]:
    open_case(conn, user, case_id)
    return evidence.decide_conflict(conn, user, case_id, body.side, body.id_kind, body.value_norm, body.decision, body.note)


class PeopleDecisionIn(BaseModel):
    suggestion_id: int
    decision: str = Field(pattern="^(same_person|different_people)$")


@router.get("/cases/{case_id}/people")
def people(case_id: int, user: User = Depends(reader), conn: Connection = Depends(db)) -> dict[str, Any]:
    """Every person of the case with every way the papers write the name, each with its file and page (D-35), and the
    names that MAY be one person, for a person to decide."""
    open_case(conn, user, case_id)
    persons = rows(conn, "SELECT id, canonical_name, notes, created_by FROM person WHERE case_id = :c ORDER BY canonical_name", {"c": case_id})
    variants = rows(conn, """SELECT v.person_id, v.written_name, v.book_id, v.page_ref, v.role_hint, b.file_name FROM person_name_variant v
                             JOIN person p ON p.id = v.person_id LEFT JOIN book b ON b.id = v.book_id
                             WHERE p.case_id = :c ORDER BY v.book_id, v.page_ref, v.id""", {"c": case_id})
    for p in persons:
        p["variants"] = [v for v in variants if v["person_id"] == p["id"]]
        p["roles"] = sorted({v["role_hint"] for v in p["variants"] if v["role_hint"]})
        p["spellings"] = sorted({v["written_name"] for v in p["variants"]})
    suggestions = rows(conn, """SELECT s.id, s.person_a, a.canonical_name AS name_a, s.person_b, b.canonical_name AS name_b, s.reason, s.decision
                                FROM person_merge_suggestion s JOIN person a ON a.id = s.person_a JOIN person b ON b.id = s.person_b
                                WHERE a.case_id = :c AND s.decision IS NULL ORDER BY a.canonical_name, b.canonical_name""", {"c": case_id})
    decided = rows(conn, "SELECT name_a, name_b, decision, decided_by, decided_at FROM person_name_decision WHERE case_id = :c ORDER BY decided_at", {"c": case_id})
    return {"people": persons, "may_be_same": suggestions, "decided": decided}


@router.post("/cases/{case_id}/people/decision")
def decide_people(case_id: int, body: PeopleDecisionIn, user: User = Depends(reviewer), conn: Connection = Depends(db)) -> dict[str, Any]:
    """A person decides whether two names the rules could not tell apart are one person. The decision is kept by the two
    names and obeyed on every later grouping; the people of the case are grouped again at once (no model call)."""
    from app.pipeline import s9c_people

    open_case(conn, user, case_id)
    s = one(conn, """SELECT s.id, a.canonical_name AS name_a, b.canonical_name AS name_b FROM person_merge_suggestion s
                     JOIN person a ON a.id = s.person_a JOIN person b ON b.id = s.person_b WHERE s.id = :s AND a.case_id = :c""",
            {"s": body.suggestion_id, "c": case_id})
    if not s:
        raise Refused("That suggestion is not open in this case any more. Reload the page.", status=404)
    a, b = sorted((s["name_a"], s["name_b"]))
    conn.exec_driver_sql("""INSERT INTO alip.person_name_decision (case_id, name_a, name_b, decision, decided_by) VALUES (%s, %s, %s, %s, %s)
                            ON CONFLICT (case_id, name_a, name_b) DO UPDATE SET decision = EXCLUDED.decision, decided_by = EXCLUDED.decided_by,
                                                                             decided_at = now()""", (case_id, a, b, body.decision, user.username))
    audit(conn, actor=user.username, actor_role=user.role, action="people.decision", entity="person_name_decision", entity_id=body.suggestion_id,
          case_id=case_id, after={"name_a": a, "name_b": b, "decision": body.decision})
    stats = s9c_people.run(conn, case_id).stats
    return {"name_a": a, "name_b": b, "decision": body.decision, "grouped_again": stats}


class PersonNameIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    reason: str | None = Field(default=None, max_length=500)


@router.post("/cases/{case_id}/people/{person_id}/name")
def choose_person_name(case_id: int, person_id: int, body: PersonNameIn, user: User = Depends(reviewer),
                       conn: Connection = Depends(db)) -> dict[str, Any]:
    """A person of the office corrects how a person's name is spelt (D-42: "ketan seth to ketan sheth"). Every screen,
    Ask ALIP and /mcp then write the person by that name; the papers' own words stay as written beside it. The choice is
    kept by the person's written names, so it holds on every later grouping (no model call)."""
    from app.pipeline import s9c_people

    open_case(conn, user, case_id)
    person = one(conn, "SELECT id, canonical_name FROM person WHERE id = :p AND case_id = :c", {"p": person_id, "c": case_id})
    if not person:
        raise Refused("That person is not in this case any more. Reload the page.", status=404)
    name = " ".join(body.name.split())
    if name == person["canonical_name"]:
        return {"person_id": person_id, "name": name, "changed": False}
    written = sorted({person["canonical_name"]} | {r["written_name"] for r in rows(conn, "SELECT DISTINCT written_name FROM person_name_variant WHERE person_id = :p",
                                                                                  {"p": person_id})})
    for w in written:
        conn.exec_driver_sql("""INSERT INTO alip.person_name_choice (case_id, written_name, chosen_name, reason, decided_by) VALUES (%s, %s, %s, %s, %s)
                                ON CONFLICT (case_id, written_name) DO UPDATE SET chosen_name = EXCLUDED.chosen_name, reason = EXCLUDED.reason,
                                                                                 decided_by = EXCLUDED.decided_by, decided_at = now()""",
                             (case_id, w, name, body.reason, user.username))
    execute(conn, "UPDATE person SET canonical_name = :n WHERE id = :p", {"n": name, "p": person_id})   # the same row keeps its id
    audit(conn, actor=user.username, actor_role=user.role, action="person.name_chosen", entity="person", entity_id=person_id, case_id=case_id,
          before={"name": person["canonical_name"]}, after={"name": name, "reason": body.reason, "kept_by_written_names": written})
    stats = s9c_people.run(conn, case_id).stats
    now = one(conn, "SELECT id, canonical_name FROM person WHERE case_id = :c AND canonical_name = :n", {"c": case_id, "n": name})
    return {"person_id": now["id"] if now else person_id, "name": name, "changed": True, "grouped_again": stats}


class EntityDecisionIn(BaseModel):
    suggestion_id: int
    decision: str = Field(pattern="^(same_entity|different_entities)$")


@router.get("/cases/{case_id}/entities")
def entities(case_id: int, user: User = Depends(reader), conn: Connection = Depends(db)) -> dict[str, Any]:
    """Every place, police station, court, bank, branch, office and company of the case with every way the rows write it,
    each with its table, file and page (D-37), and the pairs that MAY be one, for a person to decide."""
    open_case(conn, user, case_id)
    found = rows(conn, "SELECT id, kind, canonical_name, notes, created_by FROM entity WHERE case_id = :c ORDER BY kind, canonical_name", {"c": case_id})
    variants = rows(conn, """SELECT v.entity_id, v.written_name, v.tbl, v.row_id, v.col, v.book_id, v.page_ref, b.file_name FROM entity_variant v
                             JOIN entity e ON e.id = v.entity_id LEFT JOIN book b ON b.id = v.book_id
                             WHERE e.case_id = :c ORDER BY v.book_id NULLS LAST, v.page_ref, v.id""", {"c": case_id})
    by_entity: dict[int, list[dict[str, Any]]] = {}
    for v in variants:
        by_entity.setdefault(v["entity_id"], []).append(v)
    for e in found:
        e["variants"] = by_entity.get(e["id"], [])
        e["spellings"] = sorted({v["written_name"] for v in e["variants"]})
    suggestions = rows(conn, """SELECT s.id, a.kind, s.entity_a, a.canonical_name AS name_a, s.entity_b, b.canonical_name AS name_b, s.reason
                                FROM entity_merge_suggestion s JOIN entity a ON a.id = s.entity_a JOIN entity b ON b.id = s.entity_b
                                WHERE a.case_id = :c ORDER BY a.kind, a.canonical_name, b.canonical_name""", {"c": case_id})
    decided = rows(conn, "SELECT kind, name_a, name_b, decision, decided_by, decided_at FROM entity_name_decision WHERE case_id = :c ORDER BY decided_at",
                   {"c": case_id})
    conflicts = rows(conn, """SELECT id, description, status, details FROM issue WHERE case_id = :c AND kind = 'entity_value_conflict'
                              ORDER BY status, id""", {"c": case_id})
    return {"entities": found, "may_be_same": suggestions, "decided": decided, "conflicts": conflicts}


@router.post("/cases/{case_id}/entities/decision")
def decide_entities(case_id: int, body: EntityDecisionIn, user: User = Depends(reviewer), conn: Connection = Depends(db)) -> dict[str, Any]:
    """A person decides whether two places, banks, courts, offices or companies the rules could not tell apart are one.
    The decision is kept by kind and the two names and obeyed on every later grouping; the grouping runs again at once
    (no model call)."""
    from app.pipeline import s9d_entities

    open_case(conn, user, case_id)
    s = one(conn, """SELECT s.id, a.kind, a.canonical_name AS name_a, b.canonical_name AS name_b FROM entity_merge_suggestion s
                     JOIN entity a ON a.id = s.entity_a JOIN entity b ON b.id = s.entity_b WHERE s.id = :s AND a.case_id = :c""",
            {"s": body.suggestion_id, "c": case_id})
    if not s:
        raise Refused("That suggestion is not open in this case any more. Reload the page.", status=404)
    a, b = sorted((s["name_a"], s["name_b"]))
    conn.exec_driver_sql("""INSERT INTO alip.entity_name_decision (case_id, kind, name_a, name_b, decision, decided_by) VALUES (%s, %s, %s, %s, %s, %s)
                            ON CONFLICT (case_id, kind, name_a, name_b) DO UPDATE SET decision = EXCLUDED.decision, decided_by = EXCLUDED.decided_by,
                                                                                   decided_at = now()""",
                         (case_id, s["kind"], a, b, body.decision, user.username))
    audit(conn, actor=user.username, actor_role=user.role, action="entities.decision", entity="entity_name_decision", entity_id=body.suggestion_id,
          case_id=case_id, after={"kind": s["kind"], "name_a": a, "name_b": b, "decision": body.decision})
    stats = s9d_entities.run(conn, case_id).stats
    return {"kind": s["kind"], "name_a": a, "name_b": b, "decision": body.decision, "grouped_again": stats}


@router.get("/cases/{case_id}/export/not-supplied.{fmt}")
def export_not_supplied(case_id: int, fmt: str, user: User = Depends(reader), conn: Connection = Depends(db)) -> Response:
    """The list "written but not supplied" as Word (.docx) or PDF, for the application for copies."""
    open_case(conn, user, case_id)
    if fmt == "docx":
        data, media = export.to_docx(conn, case_id), "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    elif fmt == "pdf":
        data, media = export.to_pdf(conn, case_id), "application/pdf"
    else:
        raise Refused("The export is available as docx or pdf.", status=404)
    audit(conn, actor=user.username, actor_role=user.role, action="export.not_supplied", entity="court_case", entity_id=case_id,
          case_id=case_id, after={"format": fmt, "bytes": len(data)})
    return Response(content=data, media_type=media, headers={"Content-Disposition": f'attachment; filename="not-supplied-case-{case_id}.{fmt}"'})


class TallyExportIn(BaseModel):
    seized_item_ids: list[int] = Field(max_length=10000)
    selection: str = Field(default="", max_length=500)       # the filters of the screen, in words, printed on the file


@router.post("/cases/{case_id}/export/tally.{fmt}")
def export_tally(case_id: int, fmt: str, body: TallyExportIn, user: User = Depends(reader), conn: Connection = Depends(db)) -> Response:
    """The articles selected on the tally screen (Found, Not found, Mention only, a memo ...), as PDF or CSV, to keep."""
    open_case(conn, user, case_id)
    if fmt not in ("pdf", "csv"):
        raise Refused("The tally can be exported as pdf or csv.", status=404)
    lines = tally_export.gather(conn, case_id, body.seized_item_ids)
    if fmt == "csv":
        data, media = tally_export.to_csv(lines), "text/csv; charset=utf-8"
    else:
        data, media = tally_export.to_pdf(conn, case_id, lines, body.selection), "application/pdf"
    audit(conn, actor=user.username, actor_role=user.role, action="export.tally", entity="court_case", entity_id=case_id, case_id=case_id,
          after={"format": fmt, "articles": len(lines), "selection": body.selection, "bytes": len(data)})
    stamp = datetime.now(UTC).strftime("%Y-%m-%d")
    return Response(content=data, media_type=media, headers={"Content-Disposition": f'attachment; filename="tally-case-{case_id}-{stamp}.{fmt}"'})


# --------------------------------------------------------------------------- the merged charge sheet tables (D-47)
class MasterExportIn(BaseModel):
    part: str = Field(max_length=20)
    fir_id: int | None = None
    keys: list[str] | None = Field(default=None, max_length=10000)      # the lines shown on the screen; None: all
    selection: str = Field(default="", max_length=500)


@router.get("/cases/{case_id}/master/{part}")
def master_table(case_id: int, part: str, fir_id: int | None = None, user: User = Depends(reader), conn: Connection = Depends(db)) -> dict[str, Any]:
    """The main charge sheet and every supplementary charge sheet of one FIR merged: one line for each accused, witness,
    section, document or seizure, with the charge sheets that name it and the file and page in each. Reads only."""
    open_case(conn, user, case_id)
    return master.table(conn, case_id, part, fir_id)


@router.post("/cases/{case_id}/export/master.{fmt}")
def export_master(case_id: int, fmt: str, body: MasterExportIn, user: User = Depends(reader), conn: Connection = Depends(db)) -> Response:
    """The lines of a merged table as shown on the screen, as PDF or CSV, to keep."""
    open_case(conn, user, case_id)
    if fmt not in ("pdf", "csv"):
        raise Refused("The merged table can be exported as pdf or csv.", status=404)
    t, head, data = master.gather(conn, case_id, body.part, body.fir_id, body.keys)
    if fmt == "csv":
        out, media = master.to_csv(head, data), "text/csv; charset=utf-8"
    else:
        out, media = master.to_pdf(conn, case_id, t, head, data, body.selection), "application/pdf"
    audit(conn, actor=user.username, actor_role=user.role, action="export.master", entity="court_case", entity_id=case_id, case_id=case_id,
          after={"format": fmt, "part": body.part, "lines": len(data), "selection": body.selection, "bytes": len(out)})
    stamp = datetime.now(UTC).strftime("%Y-%m-%d")
    return Response(content=out, media_type=media, headers={"Content-Disposition": f'attachment; filename="merged-{body.part}-case-{case_id}-{stamp}.{fmt}"'})


# --------------------------------------------------------------------------- every value read once more (D-55)
class VerifyIn(BaseModel):
    scope: Literal["new", "all"] = "all"


@router.get("/cases/{case_id}/verify")
def verify_report(case_id: int, user: User = Depends(reader), conn: Connection = Depends(db)) -> dict[str, Any]:
    from app.pipeline import s14_verify

    open_case(conn, user, case_id)
    return s14_verify.report(conn, case_id)


@router.get("/cases/{case_id}/verify/estimate")
def verify_estimate(case_id: int, user: User = Depends(reader), conn: Connection = Depends(db)) -> dict[str, Any]:
    from app.pipeline import s14_verify

    open_case(conn, user, case_id)
    return s14_verify.estimate(conn, case_id)


@router.post("/cases/{case_id}/verify", status_code=202)
def start_verify(case_id: int, body: VerifyIn, user: User = Depends(reviewer), conn: Connection = Depends(db)) -> dict[str, Any]:
    from app import llm
    from app.pipeline import s14_verify

    open_case(conn, user, case_id)
    if not llm.enabled():
        raise Refused("The language model is switched off on this server.", status=409)
    if one(conn, "SELECT 1 AS x FROM job WHERE case_id = :c AND status IN ('queued', 'running')", {"c": case_id}):
        raise Refused("A job of this case is still waiting or running. Start the check when it has ended.", status=409)
    run_id = s14_verify.start(conn, case_id, user.username, body.scope)
    if run_id is None:
        raise Refused("No file has been read since the last check.", status=409)
    audit(conn, actor=user.username, actor_role=user.role, action="verify.start", entity="court_case", entity_id=case_id, case_id=case_id, before={}, after={"run_id": run_id, "scope": body.scope})
    return {"run_id": run_id}


@router.post("/verifications/{verification_id}/undo")
def undo_verification(verification_id: int, user: User = Depends(reviewer), conn: Connection = Depends(db)) -> dict[str, Any]:
    from app.pipeline import s14_verify

    v = one(conn, "SELECT case_id FROM verification WHERE id = :i", {"i": verification_id})
    if v is None:
        raise Refused("No such change.", status=404)
    open_case(conn, user, v["case_id"])
    out = s14_verify.undo(conn, verification_id, user.username)
    audit(conn, actor=user.username, actor_role=user.role, action="verify.undo", entity="verification", entity_id=verification_id, case_id=v["case_id"], before={}, after=out)
    return out

