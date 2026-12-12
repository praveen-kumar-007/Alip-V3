"""On a SYNTHETIC case (6 December 2026, D-37): the stages `people` and `entities` correct the names in the tables
without changing the words as written; places, police stations and banks are grouped; what the rules cannot tell waits
for a person, whose decision is obeyed; a conflict (one account, two banks; one memo, two places) is an issue for a
person. No model is called. Every name and number here is invented."""

from __future__ import annotations

from typing import Any

from sqlalchemy import text

from app.api import routes_evidence, routes_review
from app.db.session import one, rows, scalar, unit_of_work
from app.pipeline import runner, s9c_people, s9d_entities
from tests import synth
from tests.test_people_and_repeats import _copy_row
from tests.test_pipeline_e2e import REVIEWER, case, upload  # noqa: F401  (case is a fixture)


def _sql(conn: Any, sql: str, **p: Any) -> None:
    conn.execute(text(sql), p)


def test_tables_show_the_corrected_name_and_keep_the_words_as_written(case: dict[str, Any]) -> None:  # noqa: F811
    cid = case["id"]
    upload(cid, synth.BUNDLE_PAGES)
    runner.run_pending()
    with unit_of_work("t") as c:
        acc = one(c, "SELECT id FROM charge_sheet_accused WHERE case_id = :c ORDER BY id LIMIT 1", {"c": cid})
        assert acc, "the synthetic bundle has an accused"
        _sql(c, "UPDATE charge_sheet_accused SET name = 'Vikash Bharti Singh' WHERE id = :i", i=acc["id"])
        _copy_row(c, "charge_sheet_accused", "name", acc["id"], "Shri V.B. Singh")
        sz = rows(c, "SELECT id, book_id, page_ref, span_id FROM seizure WHERE case_id = :c ORDER BY id", {"c": cid})
        assert sz, "the synthetic bundle has a seizure memo"
        memo = sz[0]
        _sql(c, "UPDATE seizure SET place = 'Ganeshpeth, Nagpur', seized_from_as_written = 'Shri V B Singh, R/o Sample Lane' WHERE id = :i", i=memo["id"])
        _sql(c, "UPDATE fir SET police_station = 'P.S. Sitabuldi' WHERE case_id = :c", c=cid)
        _sql(c, """UPDATE charge_sheet SET ps_name = 'SITABULDI POLICE STATION'
                   WHERE fir_id IN (SELECT id FROM fir WHERE case_id = :c)""", c=cid)
        # a panchnama of the same memo, writing the place another way
        _sql(c, "UPDATE panchnama SET place = NULL WHERE case_id = :c", c=cid)          # the synthetic ones say nothing of the place
        _sql(c, """INSERT INTO panchnama (case_id, kind, memo_no, place, seizure_id, span_id, book_id, page_ref, value_as_written, created_by)
                   VALUES (:c, 'seizure', 'SYN-1', 'Ganesh Peth, Nagpure', :s, :sp, :b, :p, 'synthetic panchnama line', 'rule:test')""",
             c=cid, s=memo["id"], sp=memo["span_id"], b=memo["book_id"], p=memo["page_ref"])
        # two seized articles: one account number, two banks
        items = rows(c, "SELECT si.id FROM seized_item si WHERE si.seizure_id = :s ORDER BY si.id LIMIT 2", {"s": memo["id"]})
        assert len(items) == 2
        for item, bank in zip(items, ("Sample Co-op. Bank, Fort Branch", "Other Urban Bank"), strict=True):
            _sql(c, "UPDATE seized_item SET details = details || jsonb_build_object('bank', CAST(:b AS text)) WHERE id = :i", b=bank, i=item["id"])
            _sql(c, "INSERT INTO doc_identifier (seized_item_id, id_kind, value_as_written, value_norm) VALUES (:i, 'account', 'A/c 99001', '99001')", i=item["id"])
    with unit_of_work("system:people") as c:
        s9c_people.run(c, cid)
    with unit_of_work("system:entities") as c:
        stats = s9d_entities.run(c, cid).stats
    assert stats["conflicts_raised"] == 1, stats                               # the account; the two places are one place
    with unit_of_work("t") as c:
        # the person: both spellings show "Vikash Bharti Singh"; the words as written are untouched
        facts = routes_review.facts(cid, "charge_sheet_accused", None, False, REVIEWER, c)
        by_name = {r["name"]: r for r in facts}
        assert by_name["Shri V.B. Singh"]["canonical_names"]["name"] == "Vikash Bharti Singh"
        assert by_name["Vikash Bharti Singh"]["canonical_names"]["name"] == "Vikash Bharti Singh"
        # the seizure list: the person and the place corrected, as written kept
        memo_row = next(m for m in routes_evidence.seizures(cid, REVIEWER, c) if m["id"] == memo["id"])
        assert memo_row["seized_from_as_written"] == "Shri V B Singh, R/o Sample Lane"
        assert memo_row["canonical"]["seized_from_as_written"] == "Vikash Bharti Singh"
        place = one(c, "SELECT e.canonical_name FROM entity e JOIN entity_variant v ON v.entity_id = e.id WHERE v.tbl = 'panchnama' AND v.col = 'place'")
        assert place and place["canonical_name"] in ("Ganeshpeth, Nagpur", "Ganesh Peth, Nagpure")
        assert memo_row["canonical"]["place"] == place["canonical_name"]
        # the police station written three ways is one
        ps = rows(c, "SELECT canonical_name FROM entity WHERE case_id = :c AND kind = 'police_station'", {"c": cid})
        assert [p["canonical_name"] for p in ps] == ["SITABULDI POLICE STATION"]
        # the bank and its branch; the conflict waits for a person, with both banks and their pages
        kinds = {r["kind"] for r in rows(c, "SELECT kind FROM entity WHERE case_id = :c", {"c": cid})}
        assert {"bank", "bank_branch", "place", "police_station"} <= kinds
        issue = one(c, "SELECT description FROM v_issue_needing_person WHERE kind = 'entity_value_conflict' AND case_id = :c", {"c": cid})
        assert issue and "99001" in issue["description"] and "Other Urban Bank" in issue["description"]
        listed = routes_evidence.entities(cid, REVIEWER, c)
        assert len(listed["conflicts"]) == 1 and listed["entities"]

    # the panchnama now writes another place: by the rules it MAY be the same (a part of the other): a suggestion, no conflict
    with unit_of_work("t") as c:
        _sql(c, "UPDATE panchnama SET place = 'Ganeshpeth' WHERE case_id = :c AND memo_no = 'SYN-1'", c=cid)
        stats = s9d_entities.run(c, cid).stats
    assert stats["conflicts_raised"] == 1 and stats["may_be_one_for_a_person_to_decide"] >= 1
    with unit_of_work("t") as c:
        sug = next(s for s in routes_evidence.entities(cid, REVIEWER, c)["may_be_same"] if {s["name_a"], s["name_b"]} == {"Ganeshpeth", "Ganeshpeth, Nagpur"})
        # a person decides they are different places: the decision is kept, the grouping runs again, and now it is a conflict
        out = routes_evidence.decide_entities(cid, routes_evidence.EntityDecisionIn(suggestion_id=sug["id"], decision="different_entities"), REVIEWER, c)
        assert out["grouped_again"]["conflicts_raised"] == 2
        assert scalar(c, "SELECT count(*) FROM audit_log WHERE action = 'entities.decision'") == 1
    with unit_of_work("system:entities") as c:
        again = s9d_entities.run(c, cid).stats                                  # made again: the same, nothing piles up
        assert again["conflicts_raised"] == 2 and again["decisions_obeyed"] == 1
        assert scalar(c, "SELECT count(*) FROM entity WHERE case_id = :c", {"c": cid}) == again["entities"]
        assert scalar(c, "SELECT count(*) FROM issue WHERE kind = 'entity_value_conflict' AND case_id = :c", {"c": cid}) == 2
    # back to one spelling of one place: the memo-place conflict no longer holds and goes; the account conflict stays
    with unit_of_work("t") as c:
        _sql(c, "UPDATE panchnama SET place = 'Ganeshpeth, Nagpur' WHERE case_id = :c AND memo_no = 'SYN-1'", c=cid)
        assert s9d_entities.run(c, cid).stats["conflicts_raised"] == 1
        assert scalar(c, "SELECT count(*) FROM issue WHERE kind = 'entity_value_conflict' AND case_id = :c", {"c": cid}) == 1
