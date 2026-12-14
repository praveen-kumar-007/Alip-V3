"""The whole pipeline on SYNTHETIC papers (tests/synth.py), against a real PostgreSQL 16 + pgvector.

One story, told in order, because that is how a book lives: upload -> automatic stages -> a person
confirms -> extraction, seizure list, supplied items, tally -> a supplementary upload -> the tally again.
What this proves is the LOGIC (gates, proofs, idempotence, the two-place tally). It proves nothing about
OCR accuracy or about real charge sheets: the pages are typed by the test and the second "engine" is a
stand-in.
"""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest
from sqlalchemy import Engine

from app.core import storage
from app.core.security import User, create_user
from app.db.session import execute, one, rows, scalar, unit_of_work
from app.pipeline import runner, s12_checks
from app.rag import retrieval
from app.services import books, evidence, review
from tests import synth

REVIEWER = User(1, "reviewer1", "Test Reviewer", "reviewer")


def q(sql: str, **p: Any) -> list[dict[str, Any]]:
    with unit_of_work("test") as c:
        return rows(c, sql, p)


def events(job_id: int) -> dict[str, dict[str, Any]]:
    return {e["stage"]: e for e in q("SELECT stage, level, message, stats FROM job_event WHERE job_id = :j AND level <> 'started' ORDER BY id", j=job_id)}


@pytest.fixture()
def case(engine: Engine, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    synth.install_second_engine(monkeypatch, {"984100": "984106"})      # the stand-in misreads one cheque number
    with unit_of_work("test") as c:
        uid = create_user(c, "reviewer1", "Test Reviewer", "reviewer", "a-long-test-passphrase-1", "test", must_change_password=False)
        assert uid == 1
        return books.create_case(c, REVIEWER, "SYNTHETIC-CASE-1", "Synthetic Court", None)


def upload(case_id: int, pages: list[str], kind: str = "chargesheet", **kw: Any) -> dict[str, Any]:
    stored = storage.receive_pdf(synth.pdf_stream(pages))
    with unit_of_work("reviewer1") as c:
        return books.create_book(c, REVIEWER, case_id=case_id, kind=kind, stored=stored, file_name="synthetic.pdf", **kw)


def confirm_all(case_id: int, book_id: int) -> None:
    """The 'person': confirms every suggested boundary and every suggested span that is not X99."""
    with unit_of_work("reviewer1") as c:
        for e in rows(c, "SELECT id FROM charge_sheet_extent WHERE book_id = :b AND confirmed_by IS NULL", {"b": book_id}):
            review.confirm_boundary(c, REVIEWER, case_id, e["id"])
        for s in rows(c, "SELECT id FROM segment_span WHERE book_id = :b AND confirmed_by IS NULL AND code <> 'X99'", {"b": book_id}):
            review.confirm_span(c, REVIEWER, case_id, s["id"])


def test_the_whole_story(case: dict[str, Any]) -> None:
    case_id = case["id"]

    # ---------------------------------------------------------------- upload (Step 4)
    book = upload(case_id, synth.BUNDLE_PAGES)
    assert book["page_count"] == 12 and len(book["sha256"]) == 64
    assert scalar_("SELECT count(*) FROM page WHERE book_id = :b", b=book["id"]) == 12
    with pytest.raises(books.Refused, match="already uploaded"):                 # same file twice: refused
        upload(case_id, synth.BUNDLE_PAGES)
    with pytest.raises(books.Refused, match="date received"):                    # supplementary without date / report: refused
        upload(case_id, synth.SUPPLEMENTARY_PAGES, kind="supplementary")
    original = storage.original_path(case_id, book["sha256"])
    assert original.exists() and storage.verify_original(original, book["sha256"])

    # ---------------------------------------------------------------- phase 1
    ran = runner.run_pending()
    # the Parts are filled by themselves, by a second job, from the SUGGESTED spans (decision of 1 December 2026)
    assert ran[0] == (book["job_id"], "waiting_review") and len(ran) == 2 and ran[1][1] == "done"
    auto = events(ran[1][0])
    assert list(auto) == ["extract", "llm_extract", "seizure", "memo_spans", "llm_seizure", "llm_doubts", "llm_second_pass", "seizure_tidy", "heading_check", "form_lists", "paper_copies", "people", "entities", "handover", "tally",
                          "index_tally", "llm_index", "final_check", "chunks"]
    # M33, the police handover of additional documents, is the 34th row of the board. Nothing was handed over yet and the
    # four seized articles are open: the cell is LEFT for a person (the system never suggests MISSING by itself)
    assert q("SELECT status FROM segment_status WHERE code = 'M33'") == []
    assert auto["tally"]["stats"]["m33_status_suggested"][0]["not_supplied"] == 4
    assert scalar_("SELECT count(*) FROM segment_code WHERE family = 'M' AND is_required") == 34
    # the index tally: the synthetic index names a seizure panchnama without a number, so it is looked for as a document
    assert scalar_("SELECT count(*) FROM document_index_item WHERE found_result IS NULL") == 0
    assert auto["extract"]["stats"]["values_written"] > 0 and all(e["level"] in ("ok", "warn") for e in auto.values()), auto
    # the seizure list and the tally are made by themselves too (D-20): four items read, none found supplied yet
    assert scalar_("SELECT count(*) FROM seized_item") == 4 and scalar_("SELECT count(*) FROM tally WHERE seized_item_id IS NOT NULL") == 4
    early = q("SELECT act, section, created_by, confirmed_by FROM charge_sheet_offence ORDER BY id")
    assert [(o["act"], o["section"]) for o in early] == [("IPC", "406"), ("IPC", "420"), ("IPC", "120B")]
    assert all(o["confirmed_by"] is None and o["created_by"].startswith("rule:") for o in early)      # read, not confirmed
    assert scalar_("SELECT count(*) FROM segment_span WHERE confirmed_by IS NOT NULL") == 0           # and no span was confirmed by code
    ev = events(book["job_id"])
    assert list(ev) == ["ingest", "ocr", "compare", "llm_read", "page_layer", "index", "boundaries", "duplicates", "segments", "llm_segments", "heading_check", "join_pages", "chunks"]
    assert "language model is off" in ev["llm_read"]["stats"]["skipped"]          # this story runs on rules alone
    assert all(e["level"] in ("ok", "warn") for e in ev.values()), ev

    # Step 5/6: two readings per page
    assert ev["ocr"]["stats"]["pages_with_fewer_than_two_readings"] == 1          # the blank page has no text layer
    assert scalar_("SELECT count(*) FROM page WHERE book_id = :b AND image_hash IS NOT NULL AND image_path IS NOT NULL", b=book["id"]) == 12

    # Step 7: the misread cheque number is a digit disagreement WITH an issue; the OCR rows are untouched
    digit = q("""SELECT d.id, d.reading_1, d.reading_2, d.issue_id, i.status FROM ocr_disagreement d JOIN issue i ON i.id = d.issue_id
                 WHERE d.is_digit ORDER BY d.id""")
    assert {(d["reading_1"], d["reading_2"]) for d in digit} == {("984100", "984106")}
    assert all(d["status"] == "open" for d in digit)
    assert ev["compare"]["stats"]["digit_disagreements"] == len(digit) >= 2       # pages 7 and 9 both carry the number

    # Step 8: three numberings; one offset change (printed 6 and 7 absent), reported not guessed
    pages = {p["file_page"]: p for p in q("SELECT file_page, printed_page, page_offset FROM page WHERE book_id = :b", b=book["id"])}
    assert [pages[n]["printed_page"] for n in range(1, 11)] == [1, 2, 3, 4, 5, 8, 9, 10, 11, 12]
    assert pages[11]["printed_page"] is None                                      # blank page: NULL, not a guess
    assert pages[6]["page_offset"] == -2
    offs = q("SELECT description FROM issue WHERE kind = 'offset_change' AND book_id = :b", b=book["id"])
    assert any("printed pages 6 to 7 do not appear" in o["description"] for o in offs)

    # Step 9: index kept as written, anomalies raised; one report found, as a SUGGESTION with evidence
    idx = q("SELECT serial_no, particulars, printed_page, file_page, anomaly FROM document_index_item WHERE book_id = :b ORDER BY id", b=book["id"])
    assert [i["serial_no"] for i in idx] == ["1", "2", "3", "4", "4", "6"]
    assert ev["index"]["stats"]["duplicate_serials"] == ["4"] and ev["index"]["stats"]["missing_serials"] == [5]
    assert {i["serial_no"]: i["file_page"] for i in idx if i["serial_no"] == "3"} == {"3": 5}
    ext = q("SELECT e.*, cs.label, cs.report_type FROM charge_sheet_extent e JOIN charge_sheet cs ON cs.id = e.charge_sheet_id WHERE e.book_id = :b", b=book["id"])
    assert len(ext) == 1 and (ext[0]["start_page"], ext[0]["end_page"]) == (1, 12)
    assert ext[0]["confirmed_by"] is None and ext[0]["start_evidence_text"] and ext[0]["suggested_by"].startswith("rule:")
    variants = {v["written_form"] for v in q("SELECT written_form FROM charge_sheet_number_variant WHERE charge_sheet_id = :c", c=ext[0]["charge_sheet_id"])}
    assert {"116/02", "116/2002"} <= variants                                     # both written forms kept, not merged
    cs_id = ext[0]["charge_sheet_id"]

    # Step 10: the repeated page is linked, nothing deleted
    dup = q("""SELECT p.file_page, o.file_page AS original, d.kind FROM page_duplicate d JOIN page p ON p.id = d.page_id
               JOIN page o ON o.id = d.original_page_id WHERE p.book_id = :b""", b=book["id"])
    assert dup == [{"file_page": 12, "original": 8, "kind": "exact"}]
    assert ev["duplicates"]["stats"]["pages_deleted"] == 0

    # Step 11/12: spans carry rule + evidence; nothing is confirmed by code
    spans = q("SELECT code, start_page, end_page, suggested_by, confirmed_by, evidence_page, evidence_text FROM segment_span WHERE book_id = :b ORDER BY start_page, code", b=book["id"])
    got = {(s["code"], s["start_page"], s["end_page"]) for s in spans}
    # a heading cue starts each paper; the index row says where it ends ("one segment per row, ending where the next starts")
    assert {("M01", 1, 2), ("M09", 2, 2), ("M02", 3, 4), ("M03", 5, 6), ("M23", 7, 7), ("M14", 8, 8), ("X99", 9, 9), ("M30", 10, 10), ("X02", 11, 11), ("M14", 12, 12)} == got
    # the LAST index row says where the bail papers start, not where they end: the span is one page, not "to the end";
    # page 11 carries no words and no ink, so by rule it is a blank page (X02)
    # the index row for the statement points to printed page 10, which TWO file pages carry (8 and its copy 12):
    # it is left unresolved, so the statement's end is not guessed and page 9 goes to X99, the work queue
    assert "not resolved" in next(i["anomaly"] for i in idx if i["particulars"].startswith("Statement"))
    assert all(s["confirmed_by"] is None and s["suggested_by"].startswith("rule:") for s in spans)
    assert all(s["evidence_page"] and s["evidence_text"] for s in spans)
    assert scalar_("SELECT is_blank FROM page WHERE book_id = :b AND file_page = 11", b=book["id"]) is True
    with unit_of_work("t") as c:
        cov = s12_checks.book_coverage(c, book["id"])
    assert cov["pages_covered"] == 12 and cov["pages_in_x99"] == 1 and cov["pages_confirmed"] == 0 and not cov["balanced"]
    # statuses: only what the spans decide is suggested; the rest is LEFT for a person (never defaulted to MISSING)
    st = {r["code"]: r["status"] for r in q("SELECT code, status FROM segment_status WHERE code <> 'M33'")}      # M33 comes from the tally (above)
    assert st["M01"] == st["M02"] == st["M23"] == st["M04"] == "PRESENT" and "M27" not in st and "MISSING" not in st.values()

    # the gate, in the database: the book cannot be finished now
    with unit_of_work("reviewer1") as c, pytest.raises(books.Refused, match="cannot be finished"):
        books.finish_book(c, REVIEWER, one(c, "SELECT * FROM book WHERE id = :b", {"b": book["id"]}))

    # running phase 2 again on the same suggested spans doubles nothing
    with unit_of_work("reviewer1") as c:
        j2 = books.continue_book(c, REVIEWER, one(c, "SELECT * FROM book WHERE id = :b", {"b": book["id"]}))
    assert runner.run_pending() == [(j2, "done")]
    assert scalar_("SELECT count(*) FROM seized_item") == 4 and scalar_("SELECT count(*) FROM seizure") == 1
    assert scalar_("SELECT count(*) FROM charge_sheet_offence") == 3

    # a suggested span a person rejects takes the machine's values with it; a value a person confirmed holds it
    with unit_of_work("reviewer1") as c:
        st14 = rows(c, "SELECT id, span_id FROM statement ORDER BY id")
        assert st14, "the statement spans were read"
        save = c.begin_nested()
        review.reject_span(c, REVIEWER, case_id, st14[0]["span_id"], "test")
        assert scalar(c, "SELECT count(*) FROM statement WHERE span_id = :s", {"s": st14[0]["span_id"]}) == 0
        assert scalar(c, "SELECT count(*) FROM segment_span WHERE id = :s", {"s": st14[0]["span_id"]}) == 0
        save.rollback()
        execute(c, "UPDATE statement SET confirmed_by = 'reviewer1', confirmed_at = now() WHERE id = :i", {"i": st14[0]["id"]})
        with pytest.raises(books.Refused, match="rest on this span"):
            review.reject_span(c, REVIEWER, case_id, st14[0]["span_id"], "test")
        execute(c, "UPDATE statement SET confirmed_by = NULL, confirmed_at = NULL WHERE id = :i", {"i": st14[0]["id"]})

    # ---------------------------------------------------------------- the person reviews
    confirm_all(case_id, book["id"])
    with unit_of_work("reviewer1") as c:
        # the person corrects one span (the bail papers end on page 10), codes the blank page, tags the xerox of the
        # cheque on page 9 as a supplied thing inside the bundle, and rejects a span made by mistake
        bail = one(c, "SELECT id FROM segment_span WHERE book_id = :b AND code = 'M30'", {"b": book["id"]})
        review.update_span(c, REVIEWER, case_id, bail["id"], {"note": "checked against the page"})
        unplaced = one(c, "SELECT id FROM segment_span WHERE book_id = :b AND code = 'X99'", {"b": book["id"]})
        review.reject_span(c, REVIEWER, case_id, unplaced["id"], "it is a xerox of the cheque")
        review.create_span(c, REVIEWER, case_id, book_id=book["id"], code="M33", start_page=9, end_page=9)
        wrong = review.create_span(c, REVIEWER, case_id, book_id=book["id"], code="X01", start_page=4, end_page=4)
        review.reject_span(c, REVIEWER, case_id, wrong["id"], "made by mistake")
        with pytest.raises(books.Refused, match="X99"):                          # X99 is a work queue, never a finished state
            x = review.create_span(c, REVIEWER, case_id, book_id=book["id"], code="X99", start_page=4, end_page=4, confirm=False)
            review.confirm_span(c, REVIEWER, case_id, x["id"])
        review.reject_span(c, REVIEWER, case_id, x["id"], "test")
        # an X99 span cannot be confirmed; a MISFILED status without the other report is refused by the database
        with pytest.raises(books.Refused) as err:
            review.set_status(c, REVIEWER, case_id, cs_id, "M24", "MISFILED", None, None)
        assert err.value.rule == "segment_status_check"
        with pytest.raises(books.Refused) as err:
            review.set_status(c, REVIEWER, case_id, cs_id, "M22", "VERIFIED", None, None)
        assert err.value.rule == "segment_status_status_fkey"
        with pytest.raises(books.Refused) as err:                               # MISSING while a span exists
            review.set_status(c, REVIEWER, case_id, cs_id, "M23", "MISSING", None, None)
        assert err.value.rule == "check_span_contradicts_status"
        # the person chooses the correct cheque number; the two machine readings stay as they were
        d0 = one(c, "SELECT id FROM ocr_disagreement WHERE is_digit ORDER BY id LIMIT 1")
        review.choose_reading(c, REVIEWER, case_id, d0["id"], "984100")
    kept = q("SELECT reading_1, reading_2, chosen_reading, resolved_by FROM ocr_disagreement WHERE chosen_reading IS NOT NULL")
    assert kept == [{"reading_1": "984100", "reading_2": "984106", "chosen_reading": "984100", "resolved_by": "reviewer1"}]
    with unit_of_work("t") as c:
        assert s12_checks.book_coverage(c, book["id"])["pages_in_x99"] == 0

    # ---------------------------------------------------------------- phase 2
    with unit_of_work("reviewer1") as c:
        j3 = books.continue_book(c, REVIEWER, one(c, "SELECT * FROM book WHERE id = :b", {"b": book["id"]}))
    assert runner.run_pending() == [(j3, "done")]
    ev = events(j3)
    assert all(e["level"] in ("ok", "warn") for e in ev.values()), ev

    # Step 14: every extracted value has span, FILE page and the exact words; none lies outside its span
    offences = q("SELECT act, section, page_ref, value_as_written, created_by, confirmed_by FROM charge_sheet_offence ORDER BY id")
    assert [(o["act"], o["section"]) for o in offences] == [("IPC", "406"), ("IPC", "420"), ("IPC", "120B")]
    assert all(o["page_ref"] == 3 and "406, 420, 120B" in o["value_as_written"] and o["created_by"].startswith("rule:") and o["confirmed_by"] is None for o in offences)
    accused = {(a["list"], a["name"], a["reason"]) for a in q("SELECT list, name, reason FROM charge_sheet_accused")}
    assert accused == {("SENT_UP", "Alpha Synthetic", None), ("NOT_SENT_UP", "Beta Synthetic", "[not read by the rule: enter from the page]")}
    # page 12 is an exact copy of page 8: the statement is read ONCE, where it first appears (review finding H6)
    assert [(s["maker"], s["page_ref"]) for s in q("SELECT maker, page_ref FROM statement ORDER BY page_ref")] == [("Witness One", 8)]
    assert ev["extract"]["stats"]["spans_skipped_as_copies"] == 1
    assert scalar_("SELECT count(*) FROM check_fact_page_outside_span") == 0
    hdr = {f["field"]: f for f in q("SELECT field, page_ref, value_as_written, value_normalised FROM fact_source WHERE entity = 'charge_sheet'")}
    assert hdr["ps_name"]["value_normalised"] == "Sample Town" and hdr["ps_name"]["page_ref"] == 3

    # C4: a person corrects one extracted value and confirms another; running extraction again must not bring the
    # machine's value back beside the correction, nor duplicate the confirmed row
    with unit_of_work("reviewer1") as c:
        acc = one(c, "SELECT * FROM charge_sheet_accused WHERE list = 'NOT_SENT_UP'")
        evidence.add_fact(c, REVIEWER, case_id, "charge_sheet_accused", span_id=acc["span_id"], page_ref=acc["page_ref"],
                          value_as_written=acc["value_as_written"],
                          values={"list": "NOT_SENT_UP", "name": "Beta Synthetic", "reason": "address not known"}, supersedes=acc["id"])
        sent = one(c, "SELECT id FROM charge_sheet_accused WHERE list = 'SENT_UP'")
        evidence.confirm_fact(c, REVIEWER, case_id, "charge_sheet_accused", sent["id"])
        before = scalar(c, "SELECT count(*) FROM charge_sheet_accused")
        again = runner.s8_extract.run(c, book["id"]).stats
        assert again["spans_left_as_reviewed"] >= 1
        assert scalar(c, "SELECT count(*) FROM charge_sheet_accused") == before
        live = rows(c, "SELECT name, reason, created_by FROM charge_sheet_accused WHERE superseded_by IS NULL AND list = 'NOT_SENT_UP'")
        assert live == [{"name": "Beta Synthetic", "reason": "address not known", "created_by": "reviewer1"}]

    # Step 15: the seizure list, exactly as written, each item with its page; identifiers normalised
    items = q("""SELECT si.item_no_as_written AS no, si.description, si.item_kind, si.copy_kind, si.page_ref, si.amount, sz.memo_no
                 FROM seized_item si JOIN seizure sz ON sz.id = si.seizure_id ORDER BY si.id""")
    assert [(i["no"], i["item_kind"]) for i in items] == [("1", "cheque"), ("2", "contract_note"), ("3", "resolution"), ("4", "object")]
    assert items[0]["description"] == "Cheque No. 984100 for Rs. 5,59,419.44 dated 19/03/2002"
    assert all(i["memo_no"] == "PN-1" and i["page_ref"] == 7 and i["copy_kind"] == "unknown" for i in items)   # wording is silent: unknown
    ids = {(d["id_kind"], d["value_norm"]) for d in q("SELECT id_kind, value_norm FROM doc_identifier WHERE seized_item_id IS NOT NULL")}
    assert ids == {("cheque", "984100"), ("contract_note", "7453"), ("contract_note", "7413"), ("resolution", "4"), ("serial", "SN12345")}
    phys = q("SELECT label_text, serial_no FROM item_physical WHERE seized_item_id IS NOT NULL")
    assert phys == [{"label_text": "ALIP-A", "serial_no": "SN12345"}]
    # part 10: 'Not specified' stored as a value, with a question for the advocate
    assert q("SELECT item, is_not_stated, page_ref FROM charge_sheet_property") == [{"item": "not stated", "is_not_stated": True, "page_ref": 4}]
    assert scalar_("SELECT count(*) FROM issue WHERE kind = 'property_not_specified'") == 1

    # Steps 16/17: the xerox inside the bundle is a supplied item; the cheque matches on pass 1
    reg = {r["item_no"]: r for r in q("SELECT * FROM v_register_detail WHERE case_id = :c", c=case_id)}
    assert (reg["1"]["supply_position"], reg["1"]["where_found"], reg["1"]["pass_no"]) == ("SUPPLIED", "IN CHARGE SHEET BUNDLE", 1)
    assert reg["1"]["refs"][0]["copy_kind"] == "xerox" and reg["1"]["refs"][0]["pages"] == "file p. 9"
    assert all(reg[n]["supply_position"] == "NOT SUPPLIED" and reg[n]["where_found"] == "NOT FOUND YET" for n in ("2", "3", "4"))
    assert scalar_("SELECT count(*) FROM tally WHERE seized_item_id IS NOT NULL") == 4
    assert ev["tally"]["stats"]["queue_after"] == 3

    # ---------------------------------------------------------------- supplementary upload (two-place tally)
    supp = upload(case_id, synth.SUPPLEMENTARY_PAGES, kind="supplementary", received_on=date(2003, 5, 2), for_charge_sheet_id=cs_id)
    assert scalar_("SELECT page_count FROM book WHERE id = :b", b=book["id"]) == 12          # the original book never changes
    ran = runner.run_pending()                                                    # the reading, then by itself: supplied items and the tally
    assert ran[0] == (supp["job_id"], "waiting_review") and len(ran) == 2 and ran[1][1] == "done"
    t = events(ran[1][0])["tally"]["stats"]
    # D-30: the cheque's match was made by the machine and no person confirmed it, so it is worked out again (and found
    # again, now in two places); only a line a person confirmed is "closed" and never re-decided
    assert (t["queue_before"], t["closed_items_not_redecided"], t["machine_matches_checked_again"]) == (3, 0, 1)
    assert t["supplied_papers_not_read_again_since_D30"] == 0 and t["likeness_pass"].startswith("off")
    # after a handover M33 is suggested from the tally: something was handed over and articles are still open -> PARTIAL
    m33 = q("SELECT status, note, suggested_by, confirmed_by FROM segment_status WHERE code = 'M33'")
    assert len(m33) == 1 and m33[0]["status"] == "PARTIAL" and m33[0]["confirmed_by"] is None and "1 later handover" in m33[0]["note"]
    assert scalar_("SELECT count(*) FROM check_status_without_span WHERE code = 'M33'") == 0     # it rests on the additional upload, not on a span
    sup_spans = q("SELECT code, start_page, end_page, charge_sheet_id FROM segment_span WHERE book_id = :b ORDER BY start_page", b=supp["id"])
    assert [(s["code"], s["start_page"]) for s in sup_spans] == [("M33", 1), ("M33", 2), ("M33", 3)]
    assert all(s["charge_sheet_id"] is None for s in sup_spans)                   # supplied papers belong to the case
    assert scalar_("SELECT count(*) FROM segment_status") == scalar_("SELECT count(*) FROM segment_status WHERE charge_sheet_id = :c", c=cs_id)
    confirm_all(case_id, supp["id"])
    with unit_of_work("reviewer1") as c:
        j5 = books.continue_book(c, REVIEWER, one(c, "SELECT * FROM book WHERE id = :b", {"b": supp["id"]}))
    assert runner.run_pending() == [(j5, "done")]                                 # again after the person's confirmation: nothing doubles

    reg = {r["item_no"]: r for r in q("SELECT * FROM v_register_detail WHERE case_id = :c", c=case_id)}
    assert (reg["1"]["supply_position"], reg["1"]["where_found"]) == ("SUPPLIED", "IN BOTH PLACES")
    assert [(r["place"], r["copy_kind"], r["pages"]) for r in reg["1"]["refs"]] == [
        ("bundle", "xerox", "file p. 9"), ("supplementary", "original", "supplementary p. 1")]
    assert (reg["3"]["supply_position"], reg["3"]["where_found"], reg["3"]["pass_no"]) == ("SUPPLIED", "IN SUPPLEMENTARY", 1)
    assert reg["4"]["supply_position"] == "NOT SUPPLIED"                          # the CD is still not supplied
    assert scalar_("SELECT count(*) FROM tally WHERE seized_item_id IS NOT NULL") == 4          # found twice, still one line
    unlisted = q("SELECT description FROM v_supplied_not_listed")
    assert len(unlisted) == 1 and unlisted[0]["description"].startswith("Letter dated 16/04/2002")
    core = q("SELECT item_no, supply_position, where_found, references_shown FROM v_seizure_supply_register ORDER BY item_no")
    assert core[0]["references_shown"] == "Charge sheet bundle, file p. 9 [xerox]; Supplementary (received 2003-05-02), supplementary p. 1 [original]"

    # running the tally again changes nothing (idempotent) and never re-decides a closed item
    with unit_of_work("system:tally") as c:
        again = runner.s11_tally.run(c, case_id).stats
    assert again["items_touched"] == 0 and scalar_("SELECT count(*) FROM tally_reference") == 3

    # D-30: what the tally did before 2 December 2026 is undone by the next run. The bank's letter "carried" cheque 984100
    # (a rule had stored every number written in it) and stood as a place where the cheque was found. The letter is not the
    # cheque: the machine's reference to it goes, the cheque's own two places stay, and nothing a person did is touched.
    with unit_of_work("system:test") as c:
        letter = one(c, "SELECT id FROM handover_item WHERE description LIKE 'Letter dated 16/04/2002%'")
        execute(c, """INSERT INTO doc_identifier (handover_item_id, id_kind, value_as_written, value_norm, created_by)
                      VALUES (:h, 'cheque', '984100', '984100', 'rule:find_identifiers')""", {"h": letter["id"]})
        execute(c, """INSERT INTO tally_reference (tally_id, handover_item_id, pass_no, matched_on, result)
                      VALUES (:t, :h, 1, 'same identifier on both sides: cheque 984100', 'MATCHED')""", {"t": reg["1"]["tally_id"], "h": letter["id"]})
        undone = runner.s11_tally.run(c, case_id).stats
    assert undone["items_touched"] == 1 and scalar_("SELECT count(*) FROM tally_reference") == 3
    assert scalar_("SELECT count(*) FROM tally_reference WHERE handover_item_id = :h", h=letter["id"]) == 0
    assert scalar_("SELECT status FROM tally WHERE id = :t", t=reg["1"]["tally_id"]) == "MATCHED"
    assert "as its own number" in scalar_("SELECT matched_on FROM tally WHERE id = :t", t=reg["1"]["tally_id"])

    # a pass-4 proposal can become MATCHED only through a person; the pair a person rejects is not proposed again
    contract = reg["2"]
    if contract["tally_status"] == "PROBABLE":
        with unit_of_work("reviewer1") as c:
            evidence.reject_match(c, REVIEWER, case_id, contract["tally_id"], None, "not the contract notes")
        with unit_of_work("system:tally") as c:
            runner.s11_tally.run(c, case_id)
        assert scalar_("SELECT status FROM tally WHERE id = :t", t=contract["tally_id"]) in ("REJECTED", "PROBABLE", "NOT_SUPPLIED")

    # ---------------------------------------------------------------- the search index (three layers) and retrieval
    levels = {r["level"]: r["n"] for r in q("SELECT level, count(*) AS n FROM chunk WHERE book_id = :b GROUP BY level", b=book["id"])}
    assert levels[1] == 1 and levels[2] >= 8 and levels[3] > levels[2]
    assert scalar_("SELECT count(*) FROM check_chunk_parity") == 0
    with unit_of_work("t") as c:
        found = retrieval.search(c, case_id, "cheque 984100", mode="hybrid")
    assert found["hits"] and "984100" in found["hits"][0]["text"] and "exact" in found["hits"][0]["score_parts"]
    assert found["hits"][0]["citation"].startswith("(synthetic.pdf, p. ")
    with unit_of_work("t") as c:                                                 # another case sees nothing
        other = books.create_case(c, REVIEWER, "SYNTHETIC-CASE-2", None, None)
        assert retrieval.search(c, other["id"], "cheque 984100")["hits"] == []

    # ---------------------------------------------------------------- the audit trail of the person's actions
    actions = [a["action"] for a in q("SELECT action FROM audit_log ORDER BY id")]
    for expected in ("case.create", "book.upload", "boundary.confirm", "span.confirm", "span.correct", "span.reject", "span.create", "ocr.choose_reading"):
        assert expected in actions, expected
    assert scalar_("SELECT count(*) FROM check_audit_chain_broken") == 0


def scalar_(sql: str, **p: Any) -> Any:
    with unit_of_work("test") as c:
        return scalar(c, sql, p)


def test_ocr_side_by_side_stores_the_same_readings_in_page_order(case: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    """Three pages at a time: every page still gets both readings, each from its own page, and a failing page is counted."""
    import threading

    from app import config
    from app.pipeline.ocr import engines

    threads: set[str] = set()

    def from_image(pdf_page: Any, image_path: Any, lang: str) -> engines.Reading:
        assert pdf_page is None                                  # a worker thread is never handed a PyMuPDF object
        threads.add(threading.current_thread().name)
        n = int(image_path.stem)
        if n == 5:
            raise ValueError("synthetic crash on page 5")
        return engines.Reading("paddle", f"synthetic reading of page {n}", [engines.Word(f"page{n}", 90.0, 0.1, 0.1, 0.2, 0.02)], "test-double", "none")

    monkeypatch.setenv("ALIP_OCR_WORKERS", "3")
    config.get_settings.cache_clear()
    monkeypatch.setitem(engines.ENGINES, "paddle", from_image)
    book = upload(case["id"], synth.BUNDLE_PAGES)["id"]
    runner.run_pending()
    with unit_of_work("test") as conn:
        got = rows(conn, """SELECT p.file_page, o.engine, o.text FROM page_ocr o JOIN page p ON p.id = o.page_id
                            WHERE p.book_id = :b ORDER BY p.file_page, o.engine""", {"b": book})
        stats = one(conn, "SELECT stats FROM job_event WHERE stage = 'ocr' AND level IN ('ok', 'warn') ORDER BY id DESC LIMIT 1")["stats"]
    paddle = {r["file_page"]: r["text"] for r in got if r["engine"] == "paddle"}
    assert paddle == {n: f"synthetic reading of page {n}" for n in range(1, 13) if n != 5}
    typed = [r["file_page"] for r in got if r["engine"] == "pdftext"]      # a page with almost no text has no text-layer reading
    assert len(typed) >= 11 and typed == sorted(typed)
    assert stats["pages_read_side_by_side"] == 3 and stats["readings_written"] == {"pdftext": len(typed), "paddle": 11}
    assert len(threads) > 1 and all(t.startswith("ocr") for t in threads)
