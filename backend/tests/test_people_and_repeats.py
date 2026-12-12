"""On a SYNTHETIC case (5 December 2026): the model's reading of a memo adds no article the rules already stored, however
it copies the number or the tail; the stage `people` groups the names written short, links each row to its person, puts
what fits two people to a person, and obeys the decision. Names are invented."""

from __future__ import annotations

from typing import Any

import pytest

from app import llm
from app.db.session import one, rows, scalar, unit_of_work
from app.pipeline import runner, s8b_llm, s9_seizure, s9c_people
from tests import synth
from tests.test_llm import scripted
from tests.test_pipeline_e2e import case, upload  # noqa: F401  (case is a fixture)


def test_the_models_reading_of_a_stored_article_is_not_stored_again(case: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    book = upload(case["id"], synth.BUNDLE_PAGES)
    runner.run_pending()
    with unit_of_work("t") as c:
        s9_seizure.run(c, book["id"])
        before = scalar(c, "SELECT count(*) FROM seized_item")
    monkeypatch.setattr(llm, "enabled", lambda: True)
    monkeypatch.setattr(llm, "model_name", lambda: "claude-test-double")
    seen: list[str] = []
    monkeypatch.setattr(llm, "complete_json", scripted({"seizure memo": {"items": [
        {"item_no": "(1)", "page": 7, "description": "Cheque No. 984100 for Rs. 5,59,419.44"},          # number and tail copied otherwise
        {"item_no": "2)", "page": 7, "description": "Nine contract notes No. 7453"},
        {"item_no": "3", "page": 7, "description": "Board resolution No. 4 dated 03/07/2002"}]}}, seen))
    with unit_of_work("system:llm") as c:
        stats = s8b_llm.seizure_items(c, book["id"]).stats
    assert (stats["returned"], stats["kept"], stats["already_listed"]) == (3, 0, 3)
    with unit_of_work("t") as c:
        assert scalar(c, "SELECT count(*) FROM seized_item") == before
        cheque = one(c, "SELECT amount, item_date FROM seized_item WHERE description LIKE 'Cheque No. 984100%'")
    assert str(cheque["amount"]) == "559419.44" and str(cheque["item_date"]) == "2002-03-19"


def _copy_row(c: Any, table: str, name_col: str, template_id: int, name: str) -> None:
    cols = [r["column_name"] for r in rows(c, """SELECT column_name FROM information_schema.columns WHERE table_schema = 'alip' AND table_name = :t
                                                 AND column_name NOT IN ('id', 'person_id', 'maker_person_id', 'created_at')""", {"t": table})]
    sel = ", ".join(":n" if col == name_col else col for col in cols)
    c.execute(__import__("sqlalchemy").text(f"INSERT INTO alip.{table} ({', '.join(cols)}) SELECT {sel} FROM alip.{table} WHERE id = :i"),
              {"n": name, "i": template_id})


def test_names_written_short_are_one_person_and_a_doubt_waits_for_a_person(case: dict[str, Any]) -> None:  # noqa: F811
    upload(case["id"], synth.BUNDLE_PAGES)
    runner.run_pending()
    with unit_of_work("t") as c:
        acc = one(c, "SELECT id FROM charge_sheet_accused WHERE case_id = :c ORDER BY id LIMIT 1", {"c": case["id"]})
        assert acc, "the synthetic bundle has an accused"
        execute = c.exec_driver_sql
        execute("UPDATE alip.charge_sheet_accused SET name = 'Ravindra Bhaskar Tolani' WHERE id = %s", (acc["id"],))
        for name in ("Shri R. B. Tolani", "Ravindra Tolani, age 40", "Tolani", "Sarla Pendse", "Om Pendse", "Pendse"):
            _copy_row(c, "charge_sheet_accused", "name", acc["id"], name)
    with unit_of_work("system:people") as c:
        stats = s9c_people.run(c, case["id"]).stats
    assert stats["may_be_one_person_for_a_person_to_decide"] >= 2                # "Pendse" fits Om and Sarla
    with unit_of_work("t") as c:
        tolani = one(c, "SELECT id, canonical_name, notes FROM person WHERE case_id = :c AND canonical_name = 'Ravindra Bhaskar Tolani'", {"c": case["id"]})
        assert tolani and "R. B. Tolani" in tolani["notes"]
        linked = {r["name"]: r["person_id"] for r in rows(c, "SELECT name, person_id FROM charge_sheet_accused WHERE case_id = :c", {"c": case["id"]})}
        assert {linked["Shri R. B. Tolani"], linked["Ravindra Tolani, age 40"], linked["Tolani"]} == {tolani["id"]}
        assert len({linked["Sarla Pendse"], linked["Om Pendse"], linked["Pendse"]}) == 3
        spellings = {r["written_name"] for r in rows(c, "SELECT written_name FROM person_name_variant WHERE person_id = :p", {"p": tolani["id"]})}
        assert {"Shri R. B. Tolani", "Tolani", "Ravindra Tolani, age 40"} <= spellings
        sug = one(c, """SELECT s.id FROM person_merge_suggestion s JOIN person a ON a.id = s.person_a JOIN person b ON b.id = s.person_b
                        WHERE 'Pendse' IN (a.canonical_name, b.canonical_name) AND 'Sarla Pendse' IN (a.canonical_name, b.canonical_name)""")
        assert sug
        # the list of what each accused was not supplied reads the accused from `person`: it is no longer empty
        assert scalar(c, "SELECT count(DISTINCT accused_person_id) FROM v_not_supplied_per_accused WHERE case_id = :c", {"c": case["id"]}) >= 1
        # a person decides: "Pendse" is Sarla Pendse
        c.exec_driver_sql("INSERT INTO alip.person_name_decision (case_id, name_a, name_b, decision, decided_by) VALUES (%s, 'Pendse', 'Sarla Pendse', "
                          "'same_person', 'reviewer1')", (case["id"],))
    with unit_of_work("system:people") as c:
        s9c_people.run(c, case["id"])
        again = s9c_people.run(c, case["id"]).stats                             # made again: the same result, nothing piles up
    with unit_of_work("t") as c:
        linked = {r["name"]: r["person_id"] for r in rows(c, "SELECT name, person_id FROM charge_sheet_accused WHERE case_id = :c", {"c": case["id"]})}
        assert linked["Pendse"] == linked["Sarla Pendse"] != linked["Om Pendse"]
        assert scalar(c, "SELECT count(*) FROM person WHERE case_id = :c", {"c": case["id"]}) == again["people"]


def test_a_name_a_person_corrected_holds_on_every_later_grouping(case: dict[str, Any]) -> None:  # noqa: F811
    """D-42 (user, 6 Dec 2026: "ketan seth to ketan sheth"): the person takes the spelling a person chose; the papers'
    words stay as written; the choice holds when the people are grouped again. SYNTHETIC names."""
    from app.api.routes_evidence import PersonNameIn, choose_person_name
    from tests.test_pipeline_e2e import REVIEWER

    upload(case["id"], synth.BUNDLE_PAGES)
    runner.run_pending()
    with unit_of_work("t") as c:
        acc = one(c, "SELECT id FROM charge_sheet_accused WHERE case_id = :c ORDER BY id LIMIT 1", {"c": case["id"]})
        assert acc
        c.exec_driver_sql("UPDATE alip.charge_sheet_accused SET name = 'Hemant Kantilal Seth' WHERE id = %s", (acc["id"],))
        _copy_row(c, "charge_sheet_accused", "name", acc["id"], "Hemant Seth")
    with unit_of_work("system:people") as c:
        s9c_people.run(c, case["id"])
    with unit_of_work("t") as c:
        p = one(c, "SELECT id FROM person WHERE case_id = :c AND canonical_name = 'Hemant Kantilal Seth'", {"c": case["id"]})
        assert p
    with unit_of_work("reviewer1") as c:
        out = choose_person_name(case["id"], p["id"], PersonNameIn(name="  Hemant Kantilal  Sheth ", reason="spelling"), user=REVIEWER, conn=c)
    assert out["changed"] and out["name"] == "Hemant Kantilal Sheth" and out["person_id"] == p["id"]
    with unit_of_work("system:people") as c:
        s9c_people.run(c, case["id"])                                            # grouped again: the choice holds, the same row
    with unit_of_work("t") as c:
        now = rows(c, "SELECT id, canonical_name FROM person WHERE case_id = :c AND canonical_name ILIKE 'Hemant%%'", {"c": case["id"]})
        assert now == [{"id": p["id"], "canonical_name": "Hemant Kantilal Sheth"}]
        assert {r["name"] for r in rows(c, "SELECT name FROM charge_sheet_accused WHERE person_id = :p", {"p": p["id"]})} == {"Hemant Kantilal Seth", "Hemant Seth"}
        logged = one(c, "SELECT before, after FROM audit_log WHERE action = 'person.name_chosen' AND entity_id = :p", {"p": str(p["id"])})
        assert logged and logged["before"]["name"] == "Hemant Kantilal Seth" and logged["after"]["name"] == "Hemant Kantilal Sheth"
