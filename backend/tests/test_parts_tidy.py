"""D-54 (11 December 2026): amounts with "Rs.", one statement and one panchnama per paper, no empty rows where the model has
read the paper. SYNTHETIC papers."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from app.db.session import execute, one, rows, unit_of_work
from app.domain.values import first_date, read_number
from app.pipeline import runner, s8b_llm
from app.pipeline.common import page_texts
from app.pipeline.s8_extract import NOT_READ
from tests.test_pipeline_e2e import case, upload  # noqa: F401  (case is a fixture)


def test_the_dot_of_rs_is_not_a_decimal_point() -> None:
    for written, value in (("Rs. 27,50,00,000/-", "275000000"), ("Rs.28,75,21,758.33", "287521758.33"), ("Rs.28,75,21,758=33", "287521758.33"), ("Rs.28,75.21,758=33/-", "287521758.33"),
                           ("Rs. 3 crore", "30000000"), ("Rs.3/- Crores", "30000000"), ("₹ 12 crore 50 lakhs", "125000000"), ("5.5 crore", "55000000"), ("Rs 5,000", "5000"), ("59419.44", "59419.44"),
                           ("2,50,000.00", "250000"), ("Rs. 500", "500"), ("७,५०,०००", "750000")):
        assert read_number(written) == Decimal(value), written
    assert read_number("not stated") is None


def test_dates_with_the_month_first() -> None:
    for written, iso in (("June 24, 2003, at 17:10", "2003-06-24"), ("19th day of August, 2002", "2002-08-19"), ("24 September 2002", "2002-09-24"), ("until July 2, 2003", "2003-07-02")):
        d = first_date(written)
        assert d and d.value.isoformat() == iso, written
    assert first_date("in May 12 persons came") is None


TALE = ["Date: 18/8/2002\nMy name is Ketan Synthsheth, Age 40 years. I joined the company", "as a share broker and on 16/03/02 I went to the bank.\nThis is my fact.\nSd/- Illegible\n(M. J. Synthparmar)\nInspector of Police"]
LONE = ["National Exchange, where on 16.03.2002 I was present.\nSignature:\n(M.J. Synthparmar)\nPolice Inspector"]


def test_one_statement_one_row_with_what_its_own_pages_say(case: dict[str, Any]) -> None:  # noqa: F811
    b = upload(case["id"], ["CHARGE SHEET\nFINAL REPORT UNDER SECTION 173 CrPC\nPolice Station: Sample City\nDistrict: Sample\nCharge Sheet No. 1/02 Date: 1/9/2002\nFIR No. 9/2002", *TALE, *LONE, "PANCHNAMA\nsheet one", "sheet two"])["id"]
    runner.run_pending()
    with unit_of_work("t") as c:
        cs = one(c, "SELECT charge_sheet_id AS i FROM charge_sheet_extent WHERE book_id = :b", {"b": b})["i"]
        for t in ("statement_mention", "statement", "panch", "panchnama", "custody_event"):
            execute(c, f"DELETE FROM {t} WHERE book_id = :b", {"b": b})

        def span(code: str, s: int, e: int) -> dict[str, Any]:
            return one(c, "INSERT INTO segment_span (charge_sheet_id, book_id, code, start_page, end_page, suggested_by) VALUES (:cs, :b, :c, :s, :e, 'llm:x') RETURNING *", {"cs": cs, "b": b, "c": code, "s": s, "e": e})

        def add(table: str, sp: dict[str, Any], page: int, by: str, **f: Any) -> int:
            f = {"case_id": case["id"], "charge_sheet_id": cs, "span_id": sp["id"], "book_id": b, "page_ref": page, "value_as_written": "words", "created_by": by, **f}
            return int(one(c, f"INSERT INTO {table} ({', '.join(f)}) VALUES ({', '.join(':' + k for k in f)}) RETURNING id", f)["id"])

        texts = page_texts(c, b)
        tale = span("M17", 2, 3)
        add("statement", tale, 2, "llm:x", kind="161", maker="Ketan Synthsheth")
        piece = add("statement", tale, 3, "rule:statement_161", kind="accused", maker=NOT_READ, recorded_on="2002-03-16", recorded_on_as_written="16/03/02")
        m = add("statement_mention", tale, 3, "llm:x", statement_id=piece, person_name="A. Synthperson", sentence="words")
        assert s8b_llm.tidy_statements(c, tale, texts) == 1
        got = rows(c, "SELECT * FROM statement WHERE span_id = :s", {"s": tale["id"]})
        assert len(got) == 1 and (got[0]["kind"], got[0]["recorded_by"], str(got[0]["recorded_on"]), got[0]["start_page"], got[0]["end_page"]) == ("accused", "M. J. Synthparmar", "2002-08-18", 2, 3)
        assert one(c, "SELECT statement_id FROM statement_mention WHERE id = :i", {"i": m})["statement_id"] == got[0]["id"] and "share broker" in got[0]["full_text"]
        # a page without its head: the date of its story is not the date of the statement
        lone = span("M14", 4, 4)
        add("statement", lone, 4, "rule:statement_161", kind="161", maker=NOT_READ)
        s8b_llm.tidy_statements(c, lone, texts)
        assert one(c, "SELECT recorded_by, recorded_on, maker FROM statement WHERE span_id = :s", {"s": lone["id"]}) == {"recorded_by": "M.J. Synthparmar", "recorded_on": None, "maker": NOT_READ}
        # one panchnama given in three pieces
        memo = span("M23", 5, 6)
        first = add("panchnama", memo, 5, "llm:x", kind="seizure", place="the bank")
        second = add("panchnama", memo, 6, "llm:x", kind="seizure", memo_date="2003-12-22", place="another reading")
        add("panchnama", memo, 6, "llm:x", kind="seizure", observations="a contract note")
        add("panch", memo, 5, "llm:x", panchnama_id=second, name="Panch One")
        assert s8b_llm.tidy_panchnamas(c, memo) == 2
        p = rows(c, "SELECT * FROM panchnama WHERE span_id = :s", {"s": memo["id"]})
        assert len(p) == 1 and (p[0]["id"], p[0]["place"], str(p[0]["memo_date"]), p[0]["observations"], p[0]["end_page"]) == (first, "the bank", "2003-12-22", "a contract note", 6)
        assert one(c, "SELECT panchnama_id FROM panch WHERE span_id = :s", {"s": memo["id"]})["panchnama_id"] == first
        # an empty row of the rules goes only when the model has read the paper
        read, unread = span("M19", 6, 6), span("M18", 6, 6)
        for sp in (read, unread):
            add("custody_event", sp, 6, "rule:custody_arrest", event="arrest", person_name=NOT_READ)
        execute(c, "INSERT INTO llm_call (case_id, book_id, span_id, purpose, model) VALUES (:c, :b, :s, 'extract_parts', 'x')", {"c": case["id"], "b": b, "s": read["id"]})
        assert s8b_llm.drop_nameless(c, [read["id"], unread["id"]]) == 1
        assert [r["span_id"] for r in rows(c, "SELECT span_id FROM custody_event WHERE book_id = :b", {"b": b})] == [unread["id"]]
