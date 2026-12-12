"""D-55: every value read once more by the model after an upload, a few at a time, and put right by itself under exact
rules. The model is a SCRIPTED stand-in: these tests prove what it is shown and what is applied, not what a real model says.
All papers are SYNTHETIC."""

from __future__ import annotations

from typing import Any

import pytest

from app import config, llm
from app.db.session import execute, one, rows, unit_of_work
from app.pipeline import runner, s14_verify
from tests import synth
from tests.test_pipeline_e2e import case, upload  # noqa: F401  (case is a fixture)


def test_a_fix_needs_its_words_on_the_page() -> None:
    page = "(13) Witness- Baby Abraham Payli, Senior Manager, Federal Bank\nDate: 24.10.2002\nRs. 27,50,00,000/- was paid"
    assert s14_verify.proved("name", "text", "Baby Abraham Payli", "(13) Witness- Baby Abraham Payli, Senior", page)[0]
    assert not s14_verify.proved("name", "text", "Baby Abraham", "Witness- Bebi Abraham Payli", page)[0]                 # words not on the page
    assert not s14_verify.proved("name", "text", "Gandhi Abraham", "(13) Witness- Baby Abraham Payli", page)[0]          # value not in the words
    assert s14_verify.proved("recorded_on", "date", "24/10/2002", "Date: 24.10.2002", page)[1].isoformat() == "2002-10-24"
    assert not s14_verify.proved("recorded_on", "date", "25/10/2002", "Date: 24.10.2002", page)[0]
    assert s14_verify.proved("amount", "numeric", "27,50,00,000", "Rs. 27,50,00,000/- was paid", page)[1] == 275000000
    assert s14_verify.proved("event", "text", "arrest", "Date: 24.10.2002", page)[0]                                     # a fixed word: its line is the proof


def test_twins_only_in_the_same_list() -> None:
    a = {"id": 1, "case_id": 3, "charge_sheet_id": 20, "book_id": 46, "lw_no": "13"}
    assert s14_verify.may_be_twin("charge_sheet_witness", a, {**a, "id": 2, "lw_no": "(13)"})
    assert not s14_verify.may_be_twin("charge_sheet_witness", a, {**a, "id": 2, "lw_no": "14"})
    assert not s14_verify.may_be_twin("charge_sheet_witness", a, {**a, "id": 2, "charge_sheet_id": 21})                  # the same witness in another charge sheet
    assert not s14_verify.may_be_twin("statement", a, a)
    found = [{"id": i, "book_id": 1 + i // 20, "span_id": 10 + i // 10, "page_ref": i} for i in range(25)]
    assert [len(g) for g in s14_verify.readings(found, 10)] == [10, 10, 5]                                              # neighbouring papers share a reading, files never
    assert [len(g) for g in s14_verify.readings(found, 10, lambda r: {r["page_ref"], r["page_ref"] + 1}, 6)] == [5, 5, 5, 5, 5]   # within the pages a reading may carry


class Model:
    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.asked: list[dict[str, Any]] = []
        self.say: dict[tuple[str, int], dict[str, Any]] = {}
        monkeypatch.setenv("ALIP_CHARGE_SHEETS_WAIT_SECONDS", "0")
        config.get_settings.cache_clear()
        monkeypatch.setattr(llm, "enabled", lambda: True)
        monkeypatch.setattr(llm, "model_name", lambda: "claude-test-double")
        monkeypatch.setattr(llm, "complete_json", self.one)
        monkeypatch.setattr(llm, "complete_many", lambda calls, on_wait=None: [self.one(**c) for c in calls])

    def one(self, content: list[dict[str, Any]], schema: dict[str, Any], **kw: Any) -> llm.LLMResult:
        if schema is not s14_verify.SCHEMA:
            kinds = {"array": [], "string": "", "integer": 0, "number": 0, "boolean": False, "object": {}}
            return llm.LLMResult({k: kinds.get(p.get("type", "string"), "") for k, p in schema.get("properties", {}).items()}, "claude-test-double", 1, 1, "end_turn")
        self.asked.append({"stable": kw.get("stable"), "text": "\n".join(c["text"] for c in content), "effort": kw.get("effort")})
        ids = [int(x) for x in __import__("re").findall(r'\{"id": (\d+)', content[0]["text"])]
        part = __import__("re").search(r"THE PART: (\w+)", kw.get("stable") or "").group(1)
        return llm.LLMResult({"values": [self.say.get((part, i), {"id": i, "verdict": "correct", "duplicate_of": 0, "reason": "", "fixes": []}) for i in ids]}, "claude-test-double", 1000, 100, "end_turn")


def test_after_an_upload_every_value_is_read_again_and_put_right(case: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    model = Model(monkeypatch)
    b = upload(case["id"], synth.BUNDLE_PAGES)["id"]
    runner.run_pending()
    with unit_of_work("t") as c:
        run = one(c, "SELECT * FROM verify_run WHERE case_id = :c", {"c": case["id"]})
        assert run is not None and run["status"] == "done" and run["scope"] == "new" and run["books"] == [b]           # queued by itself when the upload was read
        assert model.asked and all(a["effort"] == "high" for a in model.asked) and "ALL ITS VALUES IN THE CASE" in model.asked[0]["stable"]
        wit = rows(c, "SELECT * FROM charge_sheet_witness WHERE book_id = :b ORDER BY id", {"b": b})
        assert len(wit) >= 2
        text = {r["file_page"]: r["text"] for r in rows(c, "SELECT p.file_page, o.text FROM page p JOIN page_ocr o ON o.page_id = p.id WHERE p.book_id = :b", {"b": b})}
        # three faults of a machine reading: a field read wrong, a line read twice, a line that is no witness
        execute(c, "UPDATE charge_sheet_witness SET name = 'Wrong Synthname' WHERE id = :i", {"i": wit[0]["id"]})
        twin = one(c, "INSERT INTO charge_sheet_witness (case_id, charge_sheet_id, lw_no, name, span_id, book_id, page_ref, region, value_as_written, created_by) "
                      "SELECT case_id, charge_sheet_id, lw_no, name, span_id, book_id, page_ref, region, value_as_written, 'llm:x' FROM charge_sheet_witness WHERE id = :i RETURNING id", {"i": wit[1]["id"]})["id"]
        stmt = one(c, "SELECT * FROM statement WHERE book_id = :b ORDER BY id LIMIT 1", {"b": b})
        execute(c, "UPDATE segment_span SET code = 'M14' WHERE id = :s", {"s": stmt["span_id"]})
        execute(c, "UPDATE statement SET recorded_by = 'Synth Officer' WHERE id = :i", {"i": stmt["id"]})              # changed since it was read again: read again
        line = next(ln for ln in text[wit[0]["page_ref"]].splitlines() if ln.strip().startswith("1."))
        right = line.split(".", 1)[1].split(",")[0].strip()
        model.say = {("charge_sheet_witness", wit[0]["id"]): {"id": wit[0]["id"], "verdict": "fix", "duplicate_of": 0, "reason": "the page writes another name", "fixes": [
                         {"field": "name", "value": right, "page": wit[0]["page_ref"], "quote": line.strip()[:120]}]},
                     ("charge_sheet_witness", twin): {"id": twin, "verdict": "duplicate", "duplicate_of": wit[1]["id"], "reason": "the same line read twice", "fixes": []},
                     ("statement", stmt["id"]): {"id": stmt["id"], "verdict": "wrong", "duplicate_of": 0, "reason": "no such statement", "fixes": []}}
        run_id = s14_verify.start(c, case["id"], "reviewer1", "all")
    assert run_id is not None
    runner.run_pending()
    with unit_of_work("t") as c:
        got = {r["verdict"]: r for r in rows(c, "SELECT * FROM verification WHERE run_id = :r AND verdict <> 'correct'", {"r": run_id})}
        assert set(got) == {"fixed", "duplicate", "wrong"}
        assert one(c, "SELECT name FROM charge_sheet_witness WHERE id = :i", {"i": wit[0]["id"]})["name"] == right
        assert one(c, "SELECT 1 AS x FROM charge_sheet_witness WHERE id = :i", {"i": twin}) is None
        assert one(c, "SELECT 1 AS x FROM statement WHERE id = :i", {"i": stmt["id"]}) is None
        # a value already read again is not read again; a person's value never
        assert s14_verify.to_check(c, case["id"], "charge_sheet_witness", None) == []
        # every change can be put back
        for v in got.values():
            s14_verify.undo(c, v["id"], "reviewer1")
        assert one(c, "SELECT name FROM charge_sheet_witness WHERE id = :i", {"i": wit[0]["id"]})["name"] == "Wrong Synthname"
        assert one(c, "SELECT 1 AS x FROM charge_sheet_witness WHERE id = :i", {"i": twin}) and one(c, "SELECT 1 AS x FROM statement WHERE id = :i", {"i": stmt["id"]})


def test_a_reading_that_throws_out_most_values_is_not_applied(case: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    model = Model(monkeypatch)
    monkeypatch.setenv("ALIP_VERIFY_AFTER_UPLOAD", "false")
    config.get_settings.cache_clear()
    b = upload(case["id"], synth.BUNDLE_PAGES)["id"]
    runner.run_pending()
    with unit_of_work("t") as c:
        assert one(c, "SELECT count(*) AS n FROM verify_run")["n"] == 0                                                    # the switch is honoured
        wit = rows(c, "SELECT * FROM charge_sheet_witness WHERE book_id = :b ORDER BY id", {"b": b})
        model.say = {("charge_sheet_witness", w["id"]): {"id": w["id"], "verdict": "wrong", "duplicate_of": 0, "reason": "x", "fixes": []} for w in wit}
        execute(c, "UPDATE segment_span SET code = 'M08' WHERE id IN (SELECT span_id FROM charge_sheet_witness WHERE book_id = :b)", {"b": b})
        run_id = s14_verify.start(c, case["id"], "reviewer1", "all")
    runner.run_pending()
    with unit_of_work("t") as c:
        assert one(c, "SELECT count(*) AS n FROM charge_sheet_witness WHERE book_id = :b", {"b": b})["n"] == len(wit)
        assert one(c, "SELECT count(*) AS n FROM issue WHERE kind = 'verification_doubt'")["n"] >= 1
        assert {r["verdict"] for r in rows(c, "SELECT verdict FROM verification WHERE run_id = :r AND table_name = 'charge_sheet_witness'", {"r": run_id})} == {"refused"}


def test_a_line_of_the_form_is_never_thrown_out(case: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    model = Model(monkeypatch)
    b = upload(case["id"], synth.BUNDLE_PAGES)["id"]
    runner.run_pending()
    with unit_of_work("t") as c:
        w = one(c, "SELECT w.* FROM charge_sheet_witness w JOIN segment_span s ON s.id = w.span_id WHERE w.book_id = :b AND s.code = 'M02' LIMIT 1", {"b": b})
        model.say = {("charge_sheet_witness", w["id"]): {"id": w["id"], "verdict": "wrong", "duplicate_of": 0, "reason": "x", "fixes": []}}
        execute(c, "DELETE FROM verification", {})
        s14_verify.start(c, case["id"], "reviewer1", "all")
    runner.run_pending()
    with unit_of_work("t") as c:
        assert one(c, "SELECT 1 AS x FROM charge_sheet_witness WHERE id = :i", {"i": w["id"]})
