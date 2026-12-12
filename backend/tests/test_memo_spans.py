"""One panchnama = one M23 span (s9b_memo_spans). The page rule is pure; the folding of the pieces is tested on a
real database with SYNTHETIC rows."""

from sqlalchemy import Engine

from app.db.session import execute, one, rows, unit_of_work
from app.pipeline import s9b_memo_spans


def test_a_page_of_the_property_list_is_told_from_a_memo() -> None:
    listed = "7 Seizure Memo No. 5, muddemal at Sr. Nos. 1 00.00 - Shri A B (synthetic), age 40\n8 Seizure Memo No. 6, 2 documents in 00.00"
    assert s9b_memo_spans.is_property_list_page(listed)
    assert s9b_memo_spans.is_property_list_page("Details of the property seized\n1 a thing")
    memo = "Seizure Memo No. 5\nPolice Station :- Sample\n1) One cheque book (synthetic)\n2) One letter"
    assert not s9b_memo_spans.is_property_list_page(memo)


def test_the_pieces_of_a_memo_become_one_m23_span_and_nothing_resting_on_them_is_lost(engine: Engine) -> None:
    with unit_of_work("t") as c:
        execute(c, "INSERT INTO court_case (id, label) VALUES (901, 'SYNTHETIC memo spans')")
        execute(c, "INSERT INTO fir (id, case_id, fir_no) VALUES (901, 901, '1/2002')")
        execute(c, "INSERT INTO charge_sheet (id, fir_id, label, report_type) VALUES (901, 901, 'Report 1', 'original')")
        execute(c, """INSERT INTO book (id, case_id, kind, file_name, sha256, page_count, state)
                      VALUES (901, 901, 'chargesheet', 'synthetic-memo.pdf', repeat('a', 64), 12, 'review')""")
        execute(c, """INSERT INTO segment_span (id, charge_sheet_id, book_id, code, start_page, end_page, suggested_by) VALUES
                      (9011, 901, 901, 'M23', 3, 3, 'rule:cue:x'), (9012, 901, 901, 'M22', 4, 5, 'rule:cue:x'), (9013, 901, 901, 'M09', 6, 6, 'rule:cue:x'),
                      (9014, 901, 901, 'M28', 7, 8, 'rule:cue:x'), (9015, 901, 901, 'X03', 5, 5, 'rule:dup')""")
        execute(c, """INSERT INTO seizure (id, case_id, memo_no, span_id, book_id, page_ref, start_page, end_page, memo_type, source_code, created_by)
                      VALUES (901, 901, '5', 9011, 901, 3, 3, 6, 'Search / Seizure Panchnama', 'M23', 'rule:seizure_memo')""")
        execute(c, """INSERT INTO seized_item (id, seizure_id, item_no_as_written, description, item_kind, span_id, book_id, page_ref, created_by)
                      VALUES (9011, 901, '1', 'One cheque book (synthetic)', 'cheque', 9012, 901, 4, 'rule:seizure_item_line')""")
    with unit_of_work("t") as c:
        first = s9b_memo_spans.run(c, 901).stats
    with unit_of_work("t") as c:
        again = s9b_memo_spans.run(c, 901).stats
        spans = rows(c, "SELECT id, code, start_page, end_page, parent_span_id FROM segment_span WHERE book_id = 901 ORDER BY parent_span_id NULLS FIRST, start_page, id")
        item = one(c, "SELECT span_id FROM seized_item WHERE id = 9011")
        memo = one(c, "SELECT span_id, source_code FROM seizure WHERE id = 901")
    assert first["memos_made_one_span"] == 1 and first["pieces_folded"] == 2 and first["search_spans_added"] == 1
    assert again["memos_already_one_span"] == 1 and again["pieces_folded"] == 0 and again["search_spans_added"] == 0      # twice = once
    top = [(s["id"], s["code"], s["start_page"], s["end_page"]) for s in spans if s["parent_span_id"] is None]
    assert top == [(9011, "M23", 3, 6), (9015, "X03", 5, 5), (9014, "M28", 7, 8)]         # the duplicate link and the other paper are untouched
    child = [(s["code"], s["start_page"], s["end_page"], s["parent_span_id"]) for s in spans if s["parent_span_id"] is not None]
    assert child == [("M22", 3, 6, 9011)]                                                # the heading says it is also the search
    assert item == {"span_id": 9011} and memo == {"span_id": 9011, "source_code": "M23"}  # what rested on a piece now rests on the memo's span
