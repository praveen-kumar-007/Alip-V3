"""Several charge sheet files uploaded together and nothing said (D-49): the charge sheets are worked out from all of them,
main and supplementary by their dates, before any accused or witness is stored. The model is a SCRIPTED stand-in: these
tests prove what it is shown, what is checked, what is stored and what happens when it fails; they do not prove what a
real model decides. All papers are SYNTHETIC."""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest

from app import config, llm
from app.db.session import execute, one, rows, unit_of_work
from app.pipeline import runner
from app.pipeline import s5b_charge_sheets as s5b
from app.services import charge_sheets, master
from tests import synth
from tests.test_pipeline_e2e import REVIEWER, case, upload  # noqa: F401  (case is a fixture)
from tests.test_six_charge_sheets import FILES, FIR, SAID, B, G, H, K, M, N, S, T, put

NONE = {"value": "", "book": 0, "page": 0, "quote": ""}


def v(value: str, book: int, page: int, quote: str) -> dict[str, Any]:
    return {"value": value, "book": book, "page": page, "quote": quote}


def sheet(ranges: list[tuple[int, int, int]], *, number: Any = None, when: Any = None, fir: Any = None, kind: str = "none", sent: list[str] | None = None,
          titled: str = "not_said", same_as: int = 0) -> dict[str, Any]:
    return {"same_as": same_as, "number": number or NONE, "number_kind": kind, "date": when or NONE, "fir": fir or NONE, "titled": titled, "sent_up": sent or [],
            "ranges": [{"book": b, "first_page": a, "last_page": z} for b, a, z in ranges], "why": "synthetic"}


def empty(schema: dict[str, Any]) -> dict[str, Any]:
    """An answer that says nothing, for the other model stages (labels, parts, seizures): the rules do their work here."""
    kinds = {"array": [], "string": "", "integer": 0, "number": 0, "boolean": False, "object": {}}
    return {k: kinds.get(p.get("type", "string"), "") for k, p in schema.get("properties", {}).items()}


class Model:
    def __init__(self, monkeypatch: pytest.MonkeyPatch, answer: Any) -> None:
        self.asked: list[str] = []
        self.answer = answer
        monkeypatch.setenv("ALIP_CHARGE_SHEETS_WAIT_SECONDS", "0")
        config.get_settings.cache_clear()
        monkeypatch.setattr(llm, "enabled", lambda: True)
        monkeypatch.setattr(llm, "model_name", lambda: "claude-test-double")
        monkeypatch.setattr(llm, "complete_json", self.one)
        monkeypatch.setattr(llm, "complete_many", lambda calls, on_wait=None: [self.one(**c) for c in calls])

    def one(self, content: list[dict[str, Any]], schema: dict[str, Any], **kw: Any) -> llm.LLMResult:
        if schema is not s5b.SCHEMA:
            return llm.LLMResult(empty(schema), "claude-test-double", 10, 10, "end_turn")
        assert kw["effort"] == "high" and kw["stable"] == s5b.RULES
        self.asked.append("\n".join(c["text"] for c in content))
        data = self.answer(len(self.asked)) if callable(self.answer) else self.answer
        return llm.LLMResult(data, "claude-test-double", 1000, 100, "end_turn" if data else None, error=None if data else "API error 500: synthetic")


def six(ids: dict[str, int]) -> dict[str, Any]:
    b = ids
    form = "Charge Sheet No. ______     Date: {}"
    return {"charge_sheets": [
        sheet([(b["B4"], 1, 6), (b["B5"], 1, 5)], number=v("146/02", b["B4"], 1, "Charge Sheet No. 146/02 dated 10/11/2002"), when=v("10/11/2002", b["B4"], 1, "Charge Sheet No. 146/02 dated 10/11/2002"),
              fir=v(FIR, b["B4"], 1, f"in FIR No. {FIR}"), kind="charge_sheet", sent=[K, S]),
        sheet([(b["B6"], 1, 5)], number=v("33/03", b["B6"], 1, "Charge Sheet No. 33/03"), when=v("24/03/2003", b["B6"], 1, "Charge Sheet No. 33/03     Date: 24/03/2003"),
              fir=v("I-C.R. No. 119/02", b["B6"], 1, "FIR No. I-C.R. No. 119/02"), kind="charge_sheet", sent=[B]),
        sheet([(b["B1"], 1, 15)], number=v("179/03", b["B1"], 1, "Charge Sheet No. 179/03"), when=v("15/08/2003", b["B1"], 1, form.format("15/08/2003")), sent=[M], kind="charge_sheet"),   # a number no page bears
        sheet([(b["B1"], 16, 18), (b["B2"], 1, 3), (b["B2"], 5, 17)], when=v("25/03/2006", b["B1"], 16, form.format("25/03/2006")), sent=[T]),
        sheet([(b["B2"], 18, 18)], when=v("18/09/2006", b["B2"], 18, form.format("18/09/2006")), sent=[N]),
        sheet([(b["B3"], 1, 4), (b["B2"], 4, 4)], when=v("05/05/2008", b["B3"], 1, form.format("05/05/2008")), sent=[G]),
    ], "outside": [{"book": b["B6"], "first_page": 6, "last_page": 7, "why": "FIR of Othertown"}], "doubts": [{"book": b["B2"], "page": 4, "why": "a copy of a page of another file"}]}


def test_six_files_at_once_in_any_order_and_nothing_said(case: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    ids: dict[str, int] = {}
    model = Model(monkeypatch, lambda _n: six(ids))
    for name in ("B1", "B3", "B6", "B2", "B5", "B4"):                                     # the main charge sheet last
        ids[name] = put(case["id"], name, None)
    done = runner.run_pending()
    assert all(s in ("done", "waiting_review") for _j, s in done)
    assert len(model.asked) == 1                                                        # ONE reading, after all six were read
    assert all(f"book {i} page 1]]" in model.asked[0] or f"book {i} page 1 |" in model.asked[0] for i in ids.values())
    assert f"copy of book {ids['B3']} page 1" in model.asked[0]                          # it is told which pages are copies

    with unit_of_work("t") as c:
        firs = master.sheets(c, case["id"])
        acc = {ln["name"]: ln for ln in master.table(c, case["id"], "accused")["lines"]}
        wit = {ln["name"]: ln for ln in master.table(c, case["id"], "witness")["lines"]}
        ext = rows(c, "SELECT confirmed_by, suggested_by FROM charge_sheet_extent")
        order = rows(c, "SELECT j.id, j.kind, j.payload ->> 'phase' AS phase FROM job j ORDER BY j.finished_at, j.id")
        event = one(c, "SELECT stats FROM job_event WHERE stage = 'charge_sheets' AND level = 'ok' ORDER BY id DESC LIMIT 1")["stats"]
        out = rows(c, "SELECT DISTINCT s.code, s.confirmed_by FROM segment_span s WHERE s.book_id = :b AND s.start_page > 5", {"b": ids["B6"]})
        spread = one(c, "SELECT count(DISTINCT b.id) AS n FROM book b JOIN job j ON j.book_id = b.id AND j.payload ->> 'phase' = '2'")["n"]
    assert len(firs) == 1 and firs[0]["fir_no"] == FIR
    sheets = firs[0]["charge_sheets"]
    assert [s["report_type"] for s in sheets] == ["original"] + ["supplementary"] * 5                                   # nobody said it: the dates did
    assert [s["label"] for s in sheets] == ["CS 146/02", "CS 33/03", "CS of 15-08-2003 (no number on the paper)", "CS of 25-03-2006 (no number on the paper)",
                                             "CS of 18-09-2006 (no number on the paper)", "CS of 05-05-2008 (no number on the paper)"]
    assert any("179/03" in n and "not proved" in n for n in event["put_right"])                                         # a number no page bears is never stored
    kinds = [(o["kind"], o["phase"]) for o in order]
    assert kinds.index(("charge_sheets", None)) < kinds.index(("pipeline", "2")) and spread == 6                          # decided BEFORE any accused was stored
    assert all(e["confirmed_by"] is None and e["suggested_by"].startswith("llm:") for e in ext)                          # a machine's word is never a person's
    assert out == [{"code": "X01", "confirmed_by": None}]
    assert {n: ln["fields"]["final_position"].split(" (")[0] for n, ln in acc.items()} == {**dict.fromkeys((K, S, B, M, T, N, G), "Charge-sheeted"), H: "Not sent up: no evidence"}
    desai = wit["Dharmin Synthdesai"]
    assert (desai["named_in"], desai["sheets_in_fir"]) == (6, 6) and [a["no_in_sheet"] for a in desai["appearances"]] == ["1", "2", "2", "46", "2", "2"]


def test_a_later_upload_joins_the_charge_sheets_already_there(case: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    """First the later charge sheet alone, then the main one, then one more volume of the main one."""
    ids: dict[str, int] = {}

    def answer(n: int) -> dict[str, Any]:
        full = six({**dict.fromkeys(FILES, 0), **ids})["charge_sheets"]
        if n == 1:
            return {"charge_sheets": [full[1]], "outside": [{"book": ids["B6"], "first_page": 6, "last_page": 7, "why": "x"}], "doubts": []}
        if n == 2:
            return {"charge_sheets": [{**full[0], "ranges": [{"book": ids["B4"], "first_page": 1, "last_page": 6}]}], "outside": [], "doubts": []}
        with unit_of_work("t") as c:
            main = one(c, "SELECT id FROM charge_sheet WHERE label = 'CS 146/02'")["id"]
        return {"charge_sheets": [sheet([(ids["B5"], 1, 5)], number=v("146/01", ids["B5"], 1, "Charge Sheet No. 146/01"), kind="charge_sheet", same_as=main)], "outside": [], "doubts": []}

    model = Model(monkeypatch, answer)
    for name in ("B6", "B4", "B5"):
        ids[name] = put(case["id"], name, None)
        runner.run_pending()
    assert len(model.asked) == 3 and "CS 33/03" in model.asked[1] and B in model.asked[1]                                # it is told what the case holds
    with unit_of_work("t") as c:
        got = master.sheets(c, case["id"])[0]["charge_sheets"]
        files = one(c, "SELECT count(DISTINCT book_id) AS n FROM charge_sheet_extent e JOIN charge_sheet s ON s.id = e.charge_sheet_id WHERE s.label = 'CS 146/02'")["n"]
    assert [(s["label"], s["report_type"]) for s in got] == [("CS 146/02", "original"), ("CS 33/03", "supplementary")] and files == 2    # 33/03 came first and is supplementary now


def test_when_the_model_cannot_answer_the_files_are_read_on_by_the_rules(case: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    model = Model(monkeypatch, None)
    for name in ("B6", "B4"):
        put(case["id"], name, None)
    assert all(s in ("done", "waiting_review") for _j, s in runner.run_pending())
    assert len(model.asked) == 2                                                        # tried twice, never more
    with unit_of_work("t") as c:
        got = [(s["label"], s["report_type"]) for s in master.sheets(c, case["id"])[0]["charge_sheets"]]
        said = one(c, "SELECT count(*) AS n FROM issue WHERE description LIKE '%could not be worked out from all the files%' AND status = 'open'")["n"]
        assert one(c, "SELECT count(*) AS n FROM charge_sheet_witness")["n"] > 0             # the accused and witnesses were still read
    assert got == [("CS 146/02", "original"), ("CS 33/03", "supplementary")] and said == 2


def test_a_file_that_fails_does_not_hold_back_the_others(case: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    ids: dict[str, int] = {}
    Model(monkeypatch, lambda _n: {"charge_sheets": [sheet([(ids["B4"], 1, 6)], number=v("146/02", ids["B4"], 1, "Charge Sheet No. 146/02"), kind="charge_sheet")], "outside": [], "doubts": []})
    ids["B4"], bad = put(case["id"], "B4", None), put(case["id"], "B6", None)
    with unit_of_work("t") as c:
        execute(c, "UPDATE job SET max_attempts = 1 WHERE book_id = :b", {"b": bad})
    real = runner.STAGES["ocr"]
    monkeypatch.setitem(runner.STAGES, "ocr", (real[0], lambda c, b: real[1](c, b) if b["id"] != bad else (_ for _ in ()).throw(RuntimeError("synthetic failure"))))
    runner.run_pending()
    with unit_of_work("t") as c:
        assert one(c, "SELECT count(*) AS n FROM job WHERE book_id = :b AND payload ->> 'phase' = '2' AND status = 'done'", {"b": ids["B4"]})["n"] == 1
        assert one(c, "SELECT state FROM book WHERE id = :b", {"b": bad})["state"] == "failed"


def test_what_a_person_said_is_not_decided_again(case: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    model = Model(monkeypatch, lambda _n: pytest.fail("a person said it: the model is not asked"))
    put(case["id"], "B4", SAID["B4"])
    put(case["id"], "B6", SAID["B6"])
    runner.run_pending()
    assert model.asked == []
    with unit_of_work("t") as c:
        assert [(s["label"], s["report_type"]) for s in master.sheets(c, case["id"])[0]["charge_sheets"]] == [("CS 146/02", "original"), ("CS 33/03", "supplementary")]
        assert one(c, "SELECT count(*) AS n FROM charge_sheet_accused")["n"] > 0


def test_a_machine_decision_can_be_corrected_by_a_person(case: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    ids: dict[str, int] = {}
    Model(monkeypatch, lambda _n: {"charge_sheets": [sheet([(ids["B1"], 1, 18)], when=v("15/08/2003", ids["B1"], 1, "Date: 15/08/2003"))], "outside": [], "doubts": []})      # wrong: there are two
    ids["B1"] = put(case["id"], "B1", None)
    runner.run_pending()
    with unit_of_work("reviewer1") as c:
        charge_sheets.declare(c, REVIEWER, case["id"], ids["B1"], [{**SAID["B1"][0], "kind": "original"}, SAID["B1"][1]])
    with unit_of_work("t") as c:
        assert [s["label"] for s in master.sheets(c, case["id"])[0]["charge_sheets"]] == ["CS 179/03", "CS 110/03"]


def test_no_page_is_lost_and_no_page_is_given_twice() -> None:
    texts = {1: {p: f"page {p}" for p in range(1, 11)}}
    got, outside, notes = s5b.settle({"charge_sheets": [sheet([(1, 2, 4)]), sheet([(1, 4, 6), (1, 9, 99)]), sheet([(7, 1, 3)])], "outside": [{"book": 1, "first_page": 8, "last_page": 8, "why": "x"}]},
                                     {1: 10}, texts, set())
    assert [s["pieces"] for s in got] == [[(1, 1, 4)], [(1, 5, 7), (1, 9, 10)]] and outside == {1: [(8, 8)]}
    assert any("page 4 was given to two" in n for n in notes) and any("not placed" in n for n in notes)
    assert s5b.settle({"charge_sheets": [], "outside": []}, {1: 10}, texts, set())[0] == []
    whole = s5b.label_of({"number": None, "date": date(2003, 8, 15), "court_case": False, "pieces": [(1, 1, 4)]})
    assert whole == "CS of 15-08-2003 (no number on the paper)" and s5b.label_of({"number": "876/06", "date": date(2006, 3, 25), "pieces": []}) == "CS 876/06"


def test_one_ordinary_charge_sheet_still_goes_through(case: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    ids: list[int] = []
    Model(monkeypatch, lambda _n: {"charge_sheets": [sheet([(ids[0], 1, 12)], number=v("116/02", ids[0], 1, "Charge Sheet No. 116/02"), when=v("10/12/2002", ids[0], 1, "dated 10/12/2002"),
                                                         fir=v("I-CR 93/2002", ids[0], 1, "FIR No. I-CR 93/2002"), kind="charge_sheet")], "outside": [], "doubts": []})
    ids.append(upload(case["id"], synth.BUNDLE_PAGES)["id"])
    runner.run_pending()
    with unit_of_work("t") as c:
        f = master.sheets(c, case["id"])
        assert len(f) == 1 and f[0]["single"] and f[0]["charge_sheets"][0]["label"] == "CS 116/02" and f[0]["charge_sheets"][0]["report_type"] == "original"
        assert len(master.table(c, case["id"], "seizure")["lines"]) == 1
