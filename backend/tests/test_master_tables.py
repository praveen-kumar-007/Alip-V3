"""The merged charge sheet tables (D-47): the main charge sheet and its supplementary charge sheets in one table per part.
All papers are SYNTHETIC; they go through the real pipeline (reading, boundaries, spans, extraction, people)."""

from __future__ import annotations

from typing import Any

import pytest

from app.db.session import execute, one, rows, unit_of_work
from app.pipeline import runner
from app.services import master
from app.services.books import Refused
from tests import synth
from tests.test_pipeline_e2e import case, upload  # noqa: F401  (case is a fixture)


def supplementary(no: str, when: str, accused: list[str], witnesses: list[str], sections: str, not_sent: list[str] | None = None) -> list[str]:
    """A synthetic supplementary charge sheet of the same FIR: a covering page and the form."""
    sent = "\n".join(f"{i}. {a}" for i, a in enumerate(accused, start=1))
    left = "\n".join(f"{i}. {a}" for i, a in enumerate(not_sent or [], start=1))
    wit = "\n".join(f"{i}. {w}" for i, w in enumerate(witnesses, start=1))
    return [
        f"1\nFORWARDING REPORT\nTo the Hon'ble Judicial Magistrate First Class, Sampletown\nSupplementary Charge Sheet No. {no} in FIR No. I-CR 93/2002 is forwarded herewith.",
        f"2\nSUPPLEMENTARY CHARGE SHEET\nFINAL REPORT UNDER SECTION 173 CrPC\nPolice Station: Sample Town\nDistrict: Sampleshire\n"
        f"Charge Sheet No. {no}     Date: {when}\nFIR No. I-CR 93/2002\nSections: {sections}\nAccused sent for trial\n{sent}\n"
        + (f"Not sent for judicial proceedings\n{left}\n" if left else "") + f"List of witnesses\n{wit}\n"
        "Investigating Officer: G. D. Synthetic\nSd/- Police Sub Inspector",
    ]


MAIN = [p.replace("1. Witness One, Manager, Sample Bank\n2. Witness Two, Clerk, Sample Bank", "1. Kiran Synthdesai, Manager, Sample Bank\n2. Meena Synthpatil, Clerk, Sample Bank")
        for p in synth.BUNDLE_PAGES]


def five_sheets(case_id: int) -> None:
    assert MAIN != synth.BUNDLE_PAGES
    upload(case_id, MAIN)
    runner.run_pending()
    one_ = "Kiran Synthdesai, Manager, Sample Bank"
    upload(case_id, supplementary("33/03", "24/03/2003", ["Gamma Synthetic, aged 35, Broker"], ["Rajesh Synthkulkarni, Panch", one_], "IPC 406, 467"))
    upload(case_id, supplementary("12/04", "02/02/2004", ["Delta Synthetic, aged 50, Trader"], [one_], "IPC 406"))
    upload(case_id, supplementary("40/05", "05/05/2005", ["Gamma Synthetic, aged 37, Broker"], [one_, "Sunil Synthjoshi, Officer"], "IPC 406"))
    upload(case_id, supplementary("7/06", "06/06/2006", ["Epsilon Synthetic, aged 29, Clerk"], [one_], "IPC 406", not_sent=["Delta Synthetic, no evidence found"]))
    runner.run_pending()


def test_five_charge_sheets_of_one_fir_become_one_table_with_number_file_and_page_of_each(case: dict[str, Any]) -> None:  # noqa: F811
    case_id = case["id"]
    five_sheets(case_id)
    with unit_of_work("t") as c:                                                  # the model reads ages; the rules alone do not
        execute(c, "UPDATE charge_sheet_accused SET age = CASE charge_sheet_id WHEN (SELECT id FROM charge_sheet WHERE report_no = '33/03') THEN '35' ELSE '37' END "
                   "WHERE name LIKE 'Gamma%'")
        before = {t: one(c, f"SELECT count(*) AS n, md5(string_agg(x::text, '|' ORDER BY x.id)) AS h FROM {t} x")
                  for t in ("charge_sheet_witness", "charge_sheet_accused", "charge_sheet_offence", "charge_sheet", "person")}
        wit = master.table(c, case_id, "witness")
        acc = master.table(c, case_id, "accused")
        sec = master.table(c, case_id, "section")
        after = {t: one(c, f"SELECT count(*) AS n, md5(string_agg(x::text, '|' ORDER BY x.id)) AS h FROM {t} x") for t in before}
        flat = one(c, "SELECT * FROM v_master_witness WHERE name ILIKE 'Kiran Synthdesai%'")
    assert before == after                                                        # a merge reads; it changes no row

    fir = wit["firs"][0]
    assert len(wit["firs"]) == 1 and fir["sheets_counted"] == 5 and not fir["single"]
    assert [s["report_type"] for s in fir["charge_sheets"]] == ["original"] + ["supplementary"] * 4            # the main one first
    assert [s["report_no"] for s in fir["charge_sheets"]] == ["116/02", "33/03", "12/04", "40/05", "7/06"]

    w = next(ln for ln in wit["lines"] if ln["name"].startswith("Kiran Synthdesai"))
    assert len([ln for ln in wit["lines"] if ln["name"].startswith("Kiran Synthdesai")]) == 1                           # one witness, one line
    assert (w["named_in"], w["sheets_in_fir"]) == (5, 5)                           # "in how many charge sheets of the FIR is this name?"
    assert [a["report_no"] for a in w["appearances"]] == ["116/02", "33/03", "12/04", "40/05", "7/06"]
    assert [a["no_in_sheet"] for a in w["appearances"]] == ["1", "2", "1", "1", "1"]   # its number in each charge sheet
    assert [a["page"] for a in w["appearances"]] == [4, 2, 2, 2, 2] and all(a["file_name"] == "synthetic.pdf" for a in w["appearances"])
    assert len({a["book_id"] for a in w["appearances"]}) == 5 and w["changes"] == []
    assert flat["named_in"] == 5 and "synthetic.pdf, p. 4" in flat["charge_sheets_and_pages"] and "33/03 no. 2" in flat["charge_sheets_and_pages"]

    three = next(ln for ln in wit["lines"] if ln["name"].startswith("Rajesh Synthkulkarni"))
    assert three["named_in"] == 1 and three["changes"][0] == "New in CS 33/03"
    assert "dropped" not in " ".join(three["changes"]).lower()                    # silence is not a dropping
    assert three["changes"][1].startswith("Not named in CS 12/04")

    delta = next(ln for ln in acc["lines"] if ln["name"].startswith("Delta"))
    # the user's schema paper, 7.2: sent up in ANY charge sheet = charge-sheeted, also when a later one lists them as not sent up
    assert delta["named_in"] == 2 and delta["fields"]["final_position"] == "Charge-sheeted (CS 12/04)"
    assert "Listed as not sent up in CS 7/06, after being sent up in an earlier charge sheet" in delta["changes"] and "list" in delta["differing_fields"]
    gamma = next(ln for ln in acc["lines"] if ln["name"].startswith("Gamma"))
    assert gamma["fields"]["age"] == "37" and "age" in gamma["differing_fields"]    # the latest value; that it differs is said
    assert [a["fields"].get("age") for a in gamma["appearances"]] == ["35", "37"]      # both stay to be read, each with its page

    s467 = [ln for ln in sec["lines"] if ln["fields"].get("section") == "467"]
    assert len(s467) == 1 and s467[0]["changes"][0] == "New in CS 33/03"
    assert next(ln for ln in sec["lines"] if ln["fields"].get("section") == "406")["named_in"] == 5


def test_one_charge_sheet_fills_the_same_tables_with_all_the_fields(case: dict[str, Any]) -> None:  # noqa: F811
    case_id = case["id"]
    upload(case_id, MAIN)
    runner.run_pending()
    with unit_of_work("t") as c:
        for part in master.PARTS:
            t = master.table(c, case_id, part)
            assert t["firs"][0]["single"] and t["firs"][0]["sheets_counted"] == 1
            assert [f["name"] for f in t["fields"]] == [n for n, _l in master.PARTS[part][1]]                     # every field is a column
            assert all(ln["changes"] == [] and ln["named_in"] == 1 and ln["sheets_in_fir"] == 1 for ln in t["lines"])
            assert all(a["page"] and a["file_name"] for ln in t["lines"] for a in ln["appearances"])
        acc = master.table(c, case_id, "accused")["lines"]
        stored = one(c, "SELECT count(*) AS n FROM charge_sheet_accused WHERE superseded_by IS NULL")["n"]
        assert sum(len(ln["appearances"]) for ln in acc) == stored >= 2                                          # nothing is lost in the merge
        assert len(master.table(c, case_id, "seizure")["lines"]) == 1
        with pytest.raises(Refused):
            master.table(c, case_id, "no_such_part")
        with pytest.raises(Refused):
            master.table(c, case_id, "accused", fir_id=99999)


def test_names_are_joined_only_by_the_person_and_a_row_without_one_stays_alone(case: dict[str, Any]) -> None:  # noqa: F811
    case_id = case["id"]
    five_sheets(case_id)
    with unit_of_work("t") as c:
        last = one(c, "SELECT id FROM charge_sheet_witness WHERE name LIKE 'Kiran Synthdesai%' ORDER BY id DESC LIMIT 1")["id"]
        execute(c, "UPDATE charge_sheet_witness SET person_id = NULL WHERE id = :i", {"i": last})
        lines = [ln for ln in master.table(c, case_id, "witness")["lines"] if ln["name"].startswith("Kiran Synthdesai")]
        assert sorted(ln["named_in"] for ln in lines) == [1, 4] and [ln["not_linked"] for ln in lines if ln["named_in"] == 1] == [True]
        # 120[B], 120 B and a bare 120 whose words on the page say 120[B] are one section
        o = one(c, "SELECT * FROM charge_sheet_offence ORDER BY id LIMIT 1")
        for sec, words in (("120", "406, 409, 120[B], 34 I.P.C."), ("120[B]", "120[B]"), ("120B", "120B"), ("120", "section 120 of another Act")):
            execute(c, """INSERT INTO charge_sheet_offence (case_id, charge_sheet_id, act, section, section_as_written, span_id, book_id, page_ref, value_as_written, created_by)
                          VALUES (:c, :cs, 'IPC', :s, :s, :sp, :b, :p, :w, 'rule:test')""",
                    {"c": case_id, "cs": o["charge_sheet_id"], "s": sec, "sp": o["span_id"], "b": o["book_id"], "p": o["page_ref"], "w": words})
        got = {ln["fields"]["section"]: len(ln["appearances"]) for ln in master.table(c, case_id, "section")["lines"] if ln["fields"]["section"].startswith("120")}
        base = rows(c, "SELECT section FROM charge_sheet_offence WHERE section IN ('120', '120B', '120[B]')")
    assert set(got) == {"120B", "120"} and got["120"] == 1 and sum(got.values()) == len(base)


def test_the_merged_table_is_exported_as_shown(case: dict[str, Any]) -> None:  # noqa: F811
    import pymupdf

    case_id = case["id"]
    five_sheets(case_id)
    with unit_of_work("t") as c:
        t, head, data = master.gather(c, case_id, "witness", None, None)
        keys = [ln["merge_key"] for ln in t["lines"] if ln["named_in"] == 5]
        _t, _h, some = master.gather(c, case_id, "witness", None, [*keys, "person:0"])
        pdf = master.to_pdf(c, case_id, t, head, data, "all witnesses")
    assert head[:4] == ["Name", "Named in", "Charge sheets", "Changes"] and head[-1].startswith("Where written")
    assert len(some) == len(keys) == 1 and some[0][1] == "5 of 5" and "CS 33/03, no. 2: synthetic.pdf, p. 2" in some[0][-1]
    assert master.to_csv(head, data).decode("utf-8-sig").splitlines()[0].startswith("Name,Named in,Charge sheets")
    with pymupdf.open(stream=pdf, filetype="pdf") as doc:
        words = " ".join("".join(p.get_text() for p in doc).split())
    assert "Charge sheets merged:" in words and "5 of 5" in words
