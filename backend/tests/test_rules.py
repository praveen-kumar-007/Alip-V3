"""The individual rules, one at a time. Pure functions first (no database), then the rules the DATABASE
enforces in the full schema. All inputs are SYNTHETIC; where a shape is taken from the specification
(the Navsari offsets 10 / 8 / 6, the T7 conflicts) the test says so. Nothing here was read from a real page.
"""

from __future__ import annotations

from typing import Any

import psycopg
import pytest
from sqlalchemy import Engine

from app.db.session import rows, scalar, unit_of_work
from app.db.sqlfiles import run_script
from app.pipeline import s11_tally
from app.pipeline.common import load_rules
from app.pipeline.ocr.align import compare_readings
from app.pipeline.ocr.engines import Word, parse_tesseract_tsv
from app.pipeline.s1_ingest import read_printed_number
from app.pipeline.s5_boundaries import find_starts
from app.pipeline.s7_segments import classify_item_kind, match_code
from app.pipeline.s9_seizure import parse_items, physical_fields
from app.rag import chunking
from app.rag.embeddings import HashingEmbedder, cosine


# --------------------------------------------------------------------------- page layer (Step 8)
@pytest.mark.parametrize(("text", "printed", "where"), [
    ("14\nFIRST INFORMATION REPORT\nbody", 14, "top_line"),
    ("- 16 -\nbody text\nmore", 16, "top_line"),
    ("Page 295\nbody", 295, "top_line"),
    ("पृष्ठ १४\nमजकूर", 14, "top_line"),                       # Devanagari digits are read, the raw form is kept
    ("body text line one\nmore text\nand more\n- 7 -", 7, "bottom_line"),
    ("STATEMENT OF WITNESS\nno number anywhere on this page", None, None),
])
def test_printed_number_is_read_or_left_empty(text: str, printed: int | None, where: str | None) -> None:
    got = read_printed_number(text)
    assert (got[0], got[3]) == (printed, where)


def test_typed_part_counter_is_never_the_printed_page() -> None:
    printed, raw, _conf, _where, typed = read_printed_number("Page 1 of 50\n295\nTYPED COPY: CORRECTED\nbody")
    assert typed == (1, 50) and printed == 295 and raw == "295"
    assert read_printed_number("Page 3 of 50\nbody only")[0] is None          # "Page N of M" alone gives no printed page


def test_a_crime_number_footer_is_not_a_page_number() -> None:
    # part 2 pitfall: a repeated footer such as "... I-CR No. 93/2002" says nothing about the page
    assert read_printed_number("Heading\nbody\nSample Town Police Station I-CR No. 93/2002")[0] is None


def test_offset_changes_inside_one_file_are_each_reported(engine: Engine) -> None:
    """The SHAPE of the Navsari example in section 4 (offset 10, then 8, then 6), on synthetic rows."""
    from app.pipeline.s1_ingest import _raise_offset_issues

    with unit_of_work("t") as c:
        c.exec_driver_sql("INSERT INTO alip.court_case (id, label) VALUES (1, 'SYNTHETIC-OFFSETS')")
        c.exec_driver_sql("INSERT INTO alip.book (id, case_id, kind, file_name, sha256, page_count) VALUES (1, 1, 'chargesheet', 's.pdf', 'h', 400)")
        printed = {**{fp: fp - 10 for fp in range(19, 24)}, **{fp: fp - 8 for fp in range(24, 38)}, 300: 294, 301: 295}
        for fp in range(1, 401):
            c.exec_driver_sql("INSERT INTO alip.page (book_id, file_page, printed_page) VALUES (1, %s, %s)", (fp, printed.get(fp)))
        book = {"id": 1, "case_id": 1}
        assert _raise_offset_issues(c, book) == 2
        assert _raise_offset_issues(c, book) == 2                              # idempotent: no second copy of an issue
        issues = rows(c, "SELECT description, details FROM issue WHERE kind = 'offset_change' ORDER BY id")
        runs = rows(c, "SELECT page_offset, from_file_page, to_file_page, from_printed, to_printed FROM v_page_offset_runs WHERE book_id = 1 ORDER BY from_file_page")
    assert len(issues) == 2
    assert "printed pages 14 to 15 do not appear between file page 23 (printed 13) and file page 24 (printed 16)" in issues[0]["description"]
    assert issues[1]["details"]["offset_before"] == 8 and issues[1]["details"]["offset_after"] == 6
    assert [(r["page_offset"], r["from_file_page"], r["to_file_page"]) for r in runs] == [(10, 19, 23), (8, 24, 37), (6, 300, 301)]


# --------------------------------------------------------------------------- OCR (Steps 5, 7)
def w(t: str, x: float, y: float, width: float = 0.08) -> Word:
    return Word(t, 90.0, x, y, width, 0.02)


def test_words_are_aligned_by_position_not_by_order() -> None:
    one = [w("Cheque", 0.1, 0.1), w("No.", 0.2, 0.1), w("984100", 0.3, 0.1), w("dated", 0.1, 0.2)]
    two = [w("dated", 0.1, 0.2), w("984106", 0.3, 0.1), w("no", 0.2, 0.1), w("cheque", 0.1, 0.1)]     # another order, another case
    cmp = compare_readings(one, two)
    assert (cmp.aligned, cmp.agreeing) == (4, 3)
    assert [(d.reading_1, d.reading_2, d.is_digit) for d in cmp.disagreements] == [("984100", "984106", True)]
    assert cmp.digit_agreement == 0.0 and cmp.word_agreement == 0.75


def test_a_number_only_one_engine_saw_reaches_a_person_but_a_stray_word_does_not() -> None:
    cmp = compare_readings([w("Total", 0.1, 0.1), w("5,59,419.44", 0.5, 0.5), w("stamp", 0.8, 0.8)], [w("Total", 0.1, 0.1)])
    assert [(d.reading_1, d.reading_2, d.is_digit) for d in cmp.disagreements] == [("5,59,419.44", "", True)]
    assert cmp.only_in_1 == 2


def test_devanagari_and_ascii_digits_agree_but_different_digits_do_not() -> None:
    assert compare_readings([w("१४", 0.1, 0.1)], [w("14", 0.1, 0.1)]).disagreements == []
    assert len(compare_readings([w("१४", 0.1, 0.1)], [w("19", 0.1, 0.1)]).disagreements) == 1


def test_tesseract_tsv_is_parsed_into_words_with_boxes_and_confidence() -> None:
    tsv = ("level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext\n"
           "1\t1\t0\t0\t0\t0\t0\t0\t1000\t2000\t-1\t\n"
           "5\t1\t1\t1\t1\t1\t100\t200\t150\t40\t96.5\tCheque\n"
           "5\t1\t1\t1\t1\t2\t260\t200\t120\t40\t41.0\t984100\n"
           "5\t1\t1\t1\t2\t1\t100\t260\t50\t40\t-1\t \n")
    words = parse_tesseract_tsv(tsv, 1000, 2000)
    assert [(x.t, x.c) for x in words] == [("Cheque", 96.5), ("984100", 41.0)]
    assert (words[0].x, words[0].y, words[0].w, words[0].h) == (0.1, 0.1, 0.15, 0.02)


# --------------------------------------------------------------------------- cues (Steps 9, 11)
def test_every_cue_in_the_rule_file_names_a_real_required_code_and_no_indic_cue_was_invented(engine: Engine) -> None:
    cfg = load_rules("segment_cues.yaml")
    with unit_of_work("t") as c:
        codes = {r["code"] for r in rows(c, "SELECT code FROM segment_code")}
        form = {r["code"] for r in rows(c, "SELECT code FROM segment_code WHERE in_form_column")}
        kinds = {r["kind"] for r in rows(c, "SELECT kind FROM thing_kind")}
        assert not rows(c, "SELECT code FROM segment_code WHERE code ~ '^M33[A-M]$'")            # removed on 2 December 2026 (D-29)
    assert set(cfg["codes"]) <= codes and set(cfg["form_columns"]) == form and set(cfg["item_kinds"]) <= kinds
    assert not (set(cfg["codes"]) & form)                                       # form columns get a status, never a span of their own
    for spec in cfg["codes"].values():
        for cue in spec["cues"]:
            assert cue["text"].isascii(), "non-English cues must come from a real page and carry 'seen:'"


@pytest.mark.parametrize(("text", "code"), [
    ("9\nSEIZURE PANCHNAMA No. PN-1 dated 13/09/2002\nbody", "M23"),
    ("Statement of Witness One recorded under section 161 CrPC", "M14"),
    ("FIRST INFORMATION REPORT\nSections 406, 420 IPC", "M03"),
    ("Specimen signature panchnama\nbody", "M24"),                           # the longer cue wins over 'panchnama'
    ("Some covering text that mentions an index of things in a long sentence about nothing in particular at all here", None),
    ("The opinion of the bank was sought in this long sentence which is not a heading at all, just narrative text.", None),
    ("OPINION\nReport no. AB/95/2004", "M27"),
])
def test_match_code(text: str, code: str | None) -> None:
    got = match_code(text, load_rules("segment_cues.yaml"))
    assert (got[0] if got else None) == code


@pytest.mark.parametrize(("description", "kind"), [
    ("Cheque No. 984100", "cheque"), ("One cheque book of Sample Bank", "cheque"), ("Nine contract notes", "contract_note"),
    ('One CD marked "ALIP-A"', "object"), ("One pen drive 4 GB", "object"), ("Minute book of the board", "minute_book"),
    ("Board resolution No. 4", "resolution"), ("Covering letter with receipt", "covering_letter"), ("Letter dated 16/04/2002 from the bank", "letter"),
    ("A thing nobody has a name for", "other"),
])
def test_item_kind_from_description(description: str, kind: str) -> None:
    assert classify_item_kind(description)[0] == kind


def test_report_starts_need_a_title_and_a_header_and_copies_of_a_number_are_one_report() -> None:
    page = lambda t: {"text": t, "page_id": 0}  # noqa: E731
    texts = {
        1: page("Letter\nThis letter refers to the charge sheet filed earlier and to several other matters."),      # a mention: no header
        2: page("CHARGE SHEET\nPolice Station: A   District: B\nCharge Sheet No. 116/02 dated 10/12/2002\nFIR No. 93/2002"),
        3: page("FINAL REPORT\nPolice Station: A   District: B\nCharge Sheet No. 116/2002\nFIR No. 93/2002"),       # same number, next page
        9: page("SUPPLEMENTARY CHARGE SHEET\nPolice Station: A   District: B\nCharge Sheet No. 33/03 dated 24/03/2003\nFIR No. 93/2002"),
    }
    starts = find_starts(texts)
    assert [(s["file_page"], s["title"]["report_type"], s["report_no_norm"]) for s in starts] == [
        (2, "original", "116/2002"), (9, "supplementary", "33/2003")]


# --------------------------------------------------------------------------- seizure items (Step 15)
def test_items_are_read_as_written_and_panch_lines_are_not_items() -> None:
    items = parse_items([(7, "SEIZURE PANCHNAMA\nPanch witnesses\n1. Panch One\n2. Panch Two\nThe following articles were seized:\n"
                             "1. Cheque No. 016105\n2) One CD marked \"ALIP-A\" 700 MB serial no. SN-99\n१. देवनागरी क्रमांक असलेली वस्तू")])
    assert [(i["no"], i["description"]) for i in items] == [
        ("1", "Cheque No. 016105"), ("2", 'One CD marked "ALIP-A" 700 MB serial no. SN-99'), ("१", "देवनागरी क्रमांक असलेली वस्तू")]
    assert physical_fields(items[1]["description"]) == {"label_text": "ALIP-A", "serial_no": "SN-99", "capacity": "700 MB"}


def test_no_numbered_line_of_a_memo_is_dropped_silently() -> None:
    """Adversarial review C3: repeated item numbers, upper-case continuation lines and numbered lines before the
    line that introduces the articles were lost without a word. Now every line is an item or is reported."""
    from app.pipeline.s9_seizure import parse_memo

    items, left_out = parse_memo([(7, "SEIZURE PANCHNAMA No. PN-9\n1. One register found on the table\nPanch witnesses\n1. Panch One\n"
                                      "The following articles were seized:\n1. Cheque No. 111111\nDrawn on Sample Bank\n"
                                      "2. Cheque No. 222222\n2. Cheque No. 333333\nThe above articles were sealed.")])
    assert [(i["no"], i["description"]) for i in items] == [
        ("1", "Cheque No. 111111 Drawn on Sample Bank"), ("2", "Cheque No. 222222"), ("2", "Cheque No. 333333")]
    assert [(x["description"], x["why"]) for x in left_out] == [
        ("One register found on the table", "before the line that introduces the articles"), ("Panch One", "under a Panch heading")]


# --------------------------------------------------------------------------- tally passes (Step 17)
def item(id_: int, kind: str, **kw: Any) -> dict[str, Any]:
    return {"id": id_, "item_kind": kind, "ids": set(), "item_date": None, "amount": None, "label_text": None, "serial_no": None,
            "vec": None, "description": "", **kw}


def test_pass_1_exact_identifier_beats_everything() -> None:
    seized = item(1, "cheque", ids={("cheque", "984100")})
    hits = s11_tally.match_item(seized, [item(10, "cheque", ids={("cheque", "984100")}), item(11, "cheque")], set(), 0.6)
    assert [(h["item"]["id"], h["pass_no"], h["result"]) for h in hits] == [(10, 1, "MATCHED")]


def test_a_letter_that_only_MENTIONS_the_cheque_number_is_not_the_cheque() -> None:
    """Adversarial review C1: a supplied bank letter that quotes cheque 984100 must not make the seized
    cheque SUPPLIED. Since D-30 (2 December 2026) it is not shown as a proposal either: a place where the number
    is written is not the document."""
    seized = item(1, "cheque", ids={("cheque", "984100")})
    assert s11_tally.match_item(seized, [item(10, "letter", ids={("cheque", "984100")})], set(), 0.6) == []


def test_two_cheques_of_one_day_and_amount_with_different_numbers_do_not_match() -> None:
    """Adversarial review C2: pass 2 (kind, date, amount) must not pair cheque 111111 with cheque 222222."""
    from datetime import date
    from decimal import Decimal

    seized = item(1, "cheque", ids={("cheque", "111111")}, item_date=date(2002, 3, 19), amount=Decimal("500"))
    other = item(10, "cheque", ids={("cheque", "222222")}, item_date=date(2002, 3, 19), amount=Decimal("500"))
    unnumbered = item(11, "cheque", item_date=date(2002, 3, 19), amount=Decimal("500"))
    assert s11_tally.match_item(seized, [other], set(), 0.99) == []
    assert [(h["item"]["id"], h["pass_no"]) for h in s11_tally.match_item(seized, [other, unnumbered], set(), 0.99)] == [(11, 2)]


def test_pass_3_two_cds_that_differ_only_by_label_do_not_match_on_make_and_capacity() -> None:
    seized = item(1, "object", label_text="ALIP-A", description="One Sony CD 700 MB marked ALIP-A")
    other = item(10, "object", label_text="ALIP-B", description="One Sony CD 700 MB marked ALIP-B")
    unlabelled = item(11, "object", description="One Sony CD 700 MB")
    assert s11_tally.match_item(seized, [other, unlabelled], set(), 0.99) == []
    same = item(12, "object", label_text="alip-a")
    assert [(h["pass_no"], h["result"]) for h in s11_tally.match_item(seized, [other, same], set(), 0.99)] == [(3, "MATCHED")]
    # two different serial numbers are two different objects even if the label is the same
    assert s11_tally.match_item(item(1, "object", label_text="X", serial_no="SN1"), [item(2, "object", label_text="X", serial_no="SN2")], set(), 0.99) == []


def test_pass_4_only_proposes_and_a_rejected_pair_is_not_proposed_again() -> None:
    e = HashingEmbedder()
    seized = item(1, "resolution", vec=e.embed("Board resolution of the directors authorising the manager"))
    close = item(10, "resolution", vec=e.embed("Resolution of the board of directors authorising the manager"), description="Resolution ...")
    far = item(11, "letter", vec=e.embed("Completely unrelated text about a vehicle"), description="other")
    hits = s11_tally.match_item(seized, [close, far], set(), 0.5)
    assert [(h["item"]["id"], h["pass_no"], h["result"]) for h in hits] == [(10, 4, "PROBABLE")] and 0.5 <= hits[0]["similarity"] <= 1
    assert s11_tally.match_item(seized, [close, far], {10}, 0.5) == []
    assert cosine(e.embed("same text"), e.embed("same text")) == pytest.approx(1.0)


# --------------------------------------------------------------------------- chunking (v2 numbers)
def test_units_tile_the_page_and_long_units_are_split_with_overlap_outside_the_text() -> None:
    page = "HEADING LINE\n1. First numbered paragraph\ncontinues here.\n\nA   table   row\nloose prose line\n"
    units = chunking.detect_units(page)
    assert [u["type"] for u in units] == ["heading", "para", "table_row", "unstructured"]
    assert "\n".join(u["text"] for u in units) == "\n".join(ln for ln in page.splitlines() if ln.strip())
    long = " ".join(f"Sentence number {i} says something about the matter." for i in range(400))
    parts = chunking.split_unit(long)
    assert len(parts) > 1 and all(chunking.estimate_tokens(p) <= chunking.SPLIT_ABOVE for p in parts)
    assert " ".join(parts) == long                                              # nothing lost, nothing repeated in `text`
    tail = chunking.overlap_tail(parts[0])
    assert tail and parts[0].endswith(tail) and len(tail) <= len(parts[0]) * chunking.OVERLAP
    assert chunking.split_unit("short") == ["short"]


def test_small_prose_is_merged_but_numbered_paragraphs_never_are() -> None:
    merged = chunking.merge_small(chunking.detect_units("tiny one\n\ntiny two\n\n1. numbered\n\n2. numbered"))
    assert [u["type"] for u in merged] == ["unstructured", "para", "para"] and merged[0]["text"] == "tiny one\ntiny two"


# --------------------------------------------------------------------------- rules the database enforces (full schema)
def run(engine: Engine, sql: str) -> None:
    with engine.begin() as c:                                   # commits on success, rolls back when the database refuses
        run_script(c, sql)


@pytest.fixture()
def small(engine: Engine) -> Engine:
    run(engine, """
        INSERT INTO alip.court_case (id, label) VALUES (1, 'SYNTHETIC-A'), (2, 'SYNTHETIC-B');
        INSERT INTO alip.fir (id, case_id, fir_no) VALUES (1, 1, 'X 1/02'), (2, 2, 'X 1/02');
        INSERT INTO alip.charge_sheet (id, fir_id, label, report_type) VALUES (1, 1, 'CS 1', 'original'), (2, 2, 'CS 1', 'original');
        INSERT INTO alip.book (id, case_id, kind, file_name, sha256, page_count) VALUES (1, 1, 'chargesheet', 'a.pdf', 'ha', 3), (2, 2, 'chargesheet', 'b.pdf', 'hb', 3);
        INSERT INTO alip.page (book_id, file_page) SELECT b, g FROM generate_series(1, 3) g, (VALUES (1), (2)) v(b);
        INSERT INTO alip.segment_span (id, charge_sheet_id, book_id, code, start_page, end_page, suggested_by) VALUES
          (1, 1, 1, 'M23', 1, 2, 'rule:test'), (2, 2, 2, 'M23', 1, 2, 'rule:test');
        SELECT setval('alip.segment_span_id_seq', 50);""")
    return engine


@pytest.mark.parametrize(("sql", "why"), [
    ("UPDATE alip.segment_span SET confirmed_by = 'rule:cue', confirmed_at = now() WHERE id = 1", "span_confirmed_by_a_person"),
    ("UPDATE alip.segment_span SET confirmed_by = 'llm:claude', confirmed_at = now() WHERE id = 1", "span_confirmed_by_a_person"),
    ("UPDATE alip.segment_span SET confirmed_by = 'advocate' WHERE id = 1", "span_confirmed_by_a_person"),          # no time: refused
    ("INSERT INTO alip.statement (case_id, kind, maker, span_id, book_id, page_ref, value_as_written, created_by) VALUES (1, '161', 'X', 1, 1, 1, '   ', 'rule:t')", "value_as_written"),
    ("INSERT INTO alip.statement (case_id, kind, maker, book_id, page_ref, value_as_written, created_by) VALUES (1, '161', 'X', 1, 1, 'words', 'rule:t')", "span_id"),
    ("INSERT INTO alip.statement (case_id, kind, maker, span_id, book_id, value_as_written, created_by) VALUES (1, '161', 'X', 1, 1, 'words', 'rule:t')", "page_ref"),
    ("INSERT INTO alip.charge_sheet_accused (case_id, list, name, span_id, book_id, page_ref, value_as_written, created_by) VALUES (1, 'NOT_SENT_UP', 'X', 1, 1, 1, 'w', 'rule:t')", "charge_sheet_accused_check"),
    ("INSERT INTO alip.seizure (id, case_id, memo_no) VALUES (9, 1, 'PN-9'); INSERT INTO alip.seized_item (seizure_id, item_no_as_written, description, item_kind) VALUES (9, '1', 'no page given', 'cheque')", "seized_item_has_page"),
    ("INSERT INTO alip.page_ocr (page_id, engine, text) VALUES (1, 'gpt', 'x')", "page_ocr_engine_check"),
    ("UPDATE alip.book SET state = 'finished', finished_by = 'advocate' WHERE id = 1", "cannot be finished"),
    ("INSERT INTO alip.charge_sheet_extent (charge_sheet_id, book_id, start_page, end_page, suggested_by, confirmed_by) VALUES (1, 1, 1, 3, 'rule:b', 'system:runner')", "charge_sheet_extent_confirmed_by_check"),
    ("INSERT INTO alip.issue (kind, description, status) VALUES ('k', 'd', 'resolved')", "issue_resolution_attributed"),
])
def test_the_database_refuses(small: Engine, sql: str, why: str) -> None:
    with pytest.raises(psycopg.Error, match=why):
        run(small, sql)


def test_an_extracted_value_citing_a_page_outside_its_span_shows_in_the_check(small: Engine) -> None:
    run(small, "INSERT INTO alip.statement (case_id, kind, maker, span_id, book_id, page_ref, value_as_written, created_by) VALUES (1, '161', 'X', 1, 1, 3, 'words', 'rule:t')")
    with unit_of_work("t") as c:
        assert rows(c, "SELECT tbl, page_ref FROM check_fact_page_outside_span") == [{"tbl": "statement", "page_ref": 3}]


def test_T7_conflicts_through_the_v3_views_and_a_decision_is_scoped_to_its_case(small: Engine) -> None:
    """The three conflicts of Appendix D (T7), now WITH pages, in two cases that share the same cheque number."""
    from app.core.security import User
    from app.services import evidence

    run(small, """
        INSERT INTO alip.seizure (id, case_id, memo_no, memo_date) VALUES (1, 1, 'PN-1', '2002-09-13'), (2, 1, 'PN-13', '2002-10-01'), (3, 2, 'PN-1', '2002-09-13');
        INSERT INTO alip.seized_item (id, seizure_id, item_no_as_written, description, item_kind, copy_kind, span_id, book_id, page_ref) VALUES
          (5, 1, '5', 'Cheque 550703', 'cheque', 'original', 1, 1, 1), (6, 2, '2', 'Cheque 550703 (copy)', 'cheque', 'xerox', 1, 1, 2),
          (7, 2, '3', 'Cheque 13649', 'cheque', 'original', 1, 1, 2), (8, 2, '4', 'Cheque 13649', 'cheque', 'original', 1, 1, 2),
          (9, 2, '5', 'Cheque 016105', 'cheque', 'unknown', 1, 1, 2), (10, 2, '6', 'Cheque 16105', 'cheque', 'unknown', 1, 1, 2),
          (21, 3, '1', 'Cheque 550703', 'cheque', 'original', 2, 2, 1), (22, 3, '2', 'Cheque 550703', 'cheque', 'original', 2, 2, 1);
        INSERT INTO alip.doc_identifier (seized_item_id, id_kind, value_as_written, value_norm) VALUES
          (5, 'cheque', '550703', '550703'), (6, 'cheque', '550703', '550703'), (7, 'cheque', '13649', '13649'), (8, 'cheque', '13649', '13649'),
          (9, 'cheque', '016105', '16105'), (10, 'cheque', '16105', '16105'), (21, 'cheque', '550703', '550703'), (22, 'cheque', '550703', '550703');
        INSERT INTO alip.app_user (id, username, full_name, role, password_hash) VALUES (1, 'advocate', 'A', 'reviewer', 'x');""")
    with unit_of_work("advocate") as c:
        got = {r["value_norm"]: r for r in rows(c, "SELECT * FROM v_identifier_conflict_case WHERE case_id = 1")}
        assert {k: v["severity"] for k, v in got.items()} == {
            "550703": "LOW (original + xerox)", "13649": "HIGH (two originals or two xerox)", "16105": "REVIEW (copy kind not known)"}
        assert "Memo PN-1 item 5 [original] file p. 1" in got["550703"]["where_it_appears"]           # pages are shown now
        other = rows(c, "SELECT severity FROM v_identifier_conflict_case WHERE case_id = 2")
        assert other == [{"severity": "HIGH (two originals or two xerox)"}]
        user = User(1, "advocate", "A", "reviewer")
        with pytest.raises(Exception, match="one of"):
            evidence.decide_conflict(c, user, 1, "seized", "cheque", "550703", "merge", None)
        evidence.decide_conflict(c, user, 1, "seized", "cheque", "550703", "same_item", "one cheque and its copy")
        assert scalar(c, "SELECT count(*) FROM v_identifier_conflict_case WHERE case_id = 1 AND decision_recorded IS NULL") == 2
        # the SAME number in the other case is still open: a decision never crosses cases
        assert scalar(c, "SELECT count(*) FROM v_identifier_conflict_case WHERE case_id = 2 AND decision_recorded IS NULL") == 1
        assert scalar(c, "SELECT count(*) FROM seized_item") == 8                                     # nothing merged, nothing deleted
        assert scalar(c, "SELECT count(*) FROM audit_log WHERE action = 'conflict.decide'") == 1


def test_two_statements_of_one_account_are_shown_as_a_conflict_for_a_person_to_decide(small: Engine) -> None:
    """Seen on the first real file (2 December 2026): a memo lists two statements "as per book 2463", one for each year.
    The user's decision of that day: the conflict stays (the same number on two articles is always put to a person, who
    may record "two different items"); only the way it was shown was wrong. Synthetic rows."""
    run(small, """
        INSERT INTO alip.seizure (id, case_id, memo_no) VALUES (1, 1, 'PN-10');
        INSERT INTO alip.seized_item (id, seizure_id, item_no_as_written, description, item_kind, copy_kind, span_id, book_id, page_ref, details) VALUES
          (1, 1, '1', 'statement as per book 2463, 2001-02', 'other', 'xerox', 1, 1, 1, '{"period_from": "2001-04-01", "period_to": "2002-03-31"}'),
          (2, 1, '2', 'statement as per book 2463, 2000-01', 'other', 'xerox', 1, 1, 1, '{"period_from": "2000-04-01", "period_to": "2001-03-31"}'),
          (3, 1, '3', 'statement as per book 604, 2000-01', 'other', 'xerox', 1, 1, 2, '{"period_from": "2000-04-01", "period_to": "2001-03-31"}'),
          (4, 1, '4', 'statement as per book 604, 2000-01 again', 'other', 'xerox', 1, 1, 2, '{"period_from": "2000-04-01", "period_to": "2001-03-31"}'),
          (5, 1, '5', 'pass book of account 77', 'other', 'unknown', 1, 1, 2, '{}'), (6, 1, '6', 'pass book of account 77', 'other', 'unknown', 1, 1, 2, '{}');
        INSERT INTO alip.doc_identifier (seized_item_id, id_kind, value_as_written, value_norm) VALUES
          (1, 'account', '2463', '2463'), (2, 'account', '2463', '2463'), (3, 'account', '604', '604'), (4, 'account', '604', '604'),
          (5, 'account', '77', '77'), (6, 'account', '77', '77');""")
    with unit_of_work("t") as c:
        assert [r["value_norm"] for r in rows(c, "SELECT value_norm FROM v_identifier_conflict_case WHERE case_id = 1 ORDER BY 1")] == ["2463", "604", "77"]
        both = rows(c, "SELECT seized_item_id, book_id, page_ref FROM v_identifier_conflict_detail WHERE case_id = 1 AND value_norm = '2463' ORDER BY 1")
        assert [(r["seized_item_id"], r["book_id"], r["page_ref"]) for r in both] == [(1, 1, 1), (2, 1, 1)]      # two lines of ONE page


def test_a_semantic_match_needs_a_person_and_must_show_its_evidence(small: Engine) -> None:
    run(small, """
        INSERT INTO alip.seizure (id, case_id, memo_no) VALUES (1, 1, 'PN-1');
        INSERT INTO alip.seized_item (id, seizure_id, item_no_as_written, description, item_kind, span_id, book_id, page_ref) VALUES (1, 1, '1', 'thing', 'other', 1, 1, 1);
        INSERT INTO alip.handover_event (id, case_id, mode, book_id) VALUES (1, 1, 'in_chargesheet_bundle', 1);
        INSERT INTO alip.handover_item (id, event_id, item_kind, description) VALUES (1, 1, 'other', 'a thing');""")
    with pytest.raises(psycopg.Error, match="tally_check3"):
        run(small, "INSERT INTO alip.tally (seized_item_id, handover_item_id, status, pass_no, similarity, supplied_text) VALUES (1, 1, 'MATCHED', 4, 0.9, 't')")
    with pytest.raises(psycopg.Error, match="tally_pass4_shows_evidence"):
        run(small, "INSERT INTO alip.tally (seized_item_id, handover_item_id, status, pass_no) VALUES (1, 1, 'PROBABLE', 4)")
    with pytest.raises(psycopg.Error, match="tally_confirmed_by_a_person"):
        run(small, "INSERT INTO alip.tally (seized_item_id, handover_item_id, status, pass_no, similarity, supplied_text, confirmed_by) VALUES (1, 1, 'MATCHED', 4, 0.9, 't', 'ml:model')")
    run(small, "INSERT INTO alip.tally (seized_item_id, handover_item_id, status, pass_no, similarity, supplied_text, confirmed_by) VALUES (1, 1, 'MATCHED', 4, 0.9, 't', 'advocate')")
    run(small, "UPDATE alip.tally SET status = 'REJECTED' WHERE seized_item_id = 1")
    with unit_of_work("t") as c:                                                # nothing is overwritten: the earlier position is kept
        assert rows(c, "SELECT status, confirmed_by FROM tally_history") == [{"status": "MATCHED", "confirmed_by": "advocate"}]
