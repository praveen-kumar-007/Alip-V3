"""Stage 'entities': the places, police stations, courts, banks, bank branches, offices and companies the parts name,
grouped into one entity each (6 December 2026, D-37).

The user: "'V B Singh' or 'Vikash Bharti Singh' are the same; if yes make them correct. Fix this problem with names of
persons, places, things, entities ... no need to run all the pages again, just fix this data only." People are the stage
`people` (D-35); this stage does the same for the rest. The values are read from the rows already stored; no page is
read again and no model is called. They are grouped by the rules of app.domain.entities; what the rules cannot tell is
put to a person (entity_merge_suggestion) and that person's decision (entity_name_decision) is obeyed on every run.

Nothing stored is overwritten: each row keeps its words as written (the proof); entity_variant says which entity each
row's column names, so a screen can show the canonical name beside them.

Two checks follow, raised as issues of kind `entity_value_conflict` (they wait for a person):
  * one account number written on seized articles with two different banks;
  * one seizure memo whose place the seizure list and the Panchnamas part give as two different places.
A pair the rules could not tell apart (a suggestion) is not a conflict: it waits as a suggestion.

What the stage made before is made again on each run; a person's decisions are not touched.
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from sqlalchemy import Connection
from sqlalchemy.exc import DBAPIError

from app.db.session import execute, one, rows
from app.domain import entities as en
from app.pipeline.common import StageResult, raise_issue

MADE_BY = "rule:entities"
CONFLICT = "entity_value_conflict"

_LIVE = "AND superseded_by IS NULL"
# (table, column, kind of the column or None = only what the words show, the query: id, written, book_id, page_ref)
SOURCES: list[tuple[str, str, str | None, str]] = [
    ("fir", "police_station", "police_station", "SELECT id, police_station AS written, book_id, page_ref FROM fir WHERE case_id = :c"),
    ("fir", "place", "place", "SELECT id, place AS written, book_id, page_ref FROM fir WHERE case_id = :c"),
    ("charge_sheet", "ps_name", "police_station",
     "SELECT cs.id, cs.ps_name AS written, NULL::int AS book_id, NULL::int AS page_ref FROM charge_sheet cs JOIN fir f ON f.id = cs.fir_id WHERE f.case_id = :c"),
    ("charge_sheet", "court", "court",
     "SELECT cs.id, cs.court AS written, NULL::int AS book_id, NULL::int AS page_ref FROM charge_sheet cs JOIN fir f ON f.id = cs.fir_id WHERE f.case_id = :c"),
    ("charge_sheet", "district", "place",
     "SELECT cs.id, cs.district AS written, NULL::int AS book_id, NULL::int AS page_ref FROM charge_sheet cs JOIN fir f ON f.id = cs.fir_id WHERE f.case_id = :c"),
    ("seizure", "place", "place", "SELECT id, place AS written, book_id, page_ref FROM seizure WHERE case_id = :c"),
    ("seizure", "by_other_agency", "office", "SELECT id, by_other_agency AS written, book_id, page_ref FROM seizure WHERE case_id = :c"),
    ("seized_item", "details.bank", "bank",
     "SELECT si.id, si.details->>'bank' AS written, si.book_id, si.page_ref FROM seized_item si JOIN seizure sz ON sz.id = si.seizure_id WHERE sz.case_id = :c"),
    ("panchnama", "place", "place", f"SELECT id, place AS written, book_id, page_ref FROM panchnama WHERE case_id = :c {_LIVE}"),
    ("panchnama", "sent_to", "office", f"SELECT id, sent_to AS written, book_id, page_ref FROM panchnama WHERE case_id = :c {_LIVE}"),
    ("panchnama", "by_other_agency", "office", f"SELECT id, by_other_agency AS written, book_id, page_ref FROM panchnama WHERE case_id = :c {_LIVE}"),
    ("statement", "place", "place", f"SELECT id, place AS written, book_id, page_ref FROM statement WHERE case_id = :c {_LIVE}"),
    ("complainant", "organisation", "organisation", f"SELECT id, organisation AS written, book_id, page_ref FROM complainant WHERE case_id = :c {_LIVE}"),
    ("charge_sheet_property", "sent_to", "office", f"SELECT id, sent_to AS written, book_id, page_ref FROM charge_sheet_property WHERE case_id = :c {_LIVE}"),
    ("custody_movement", "deposited_with", "office", f"SELECT id, deposited_with AS written, book_id, page_ref FROM custody_movement WHERE case_id = :c {_LIVE}"),
    ("custody_event", "authority", None, f"SELECT id, authority AS written, book_id, page_ref FROM custody_event WHERE case_id = :c {_LIVE}"),
    ("sanction", "authority", "office", f"SELECT id, authority AS written, book_id, page_ref FROM sanction WHERE case_id = :c {_LIVE}"),
    ("expert_report", "author", None, f"SELECT id, author AS written, book_id, page_ref FROM expert_report WHERE case_id = :c {_LIVE}"),
    ("annexure_document", "author", None, f"SELECT id, author AS written, book_id, page_ref FROM annexure_document WHERE case_id = :c {_LIVE}"),
]


def read_values(conn: Connection, case_id: int) -> list[dict[str, Any]]:
    """One entry per entity a stored row names: where it stands and as what kind."""
    found: list[dict[str, Any]] = []
    for table, col, default, sql in SOURCES:
        for r in rows(conn, sql, {"c": case_id}):
            written = (r["written"] or "").strip()
            if not written or len(written) > 200:                  # a description or a whole address is not a name
                continue
            kind = en.classify(written, default)
            name = en.clean(written)
            if kind is None or name is None:
                continue
            for facet_kind, facet_name in en.facets(kind, name):
                found.append({"table": table, "id": int(r["id"]), "col": col, "kind": facet_kind, "name": facet_name,
                              "written": written, "book_id": r["book_id"], "page_ref": r["page_ref"]})
    return found


def run(conn: Connection, case_id: int) -> StageResult:
    found = read_values(conn, case_id)
    decided = rows(conn, "SELECT kind, name_a, name_b, decision FROM entity_name_decision WHERE case_id = :c", {"c": case_id})
    same = {(d["kind"], frozenset((d["name_a"], d["name_b"]))) for d in decided if d["decision"] == "same_entity"}
    different = {(d["kind"], frozenset((d["name_a"], d["name_b"]))) for d in decided if d["decision"] == "different_entities"}
    grouping = en.group([(f["kind"], f["name"]) for f in found], same, different)
    counts: dict[str, int] = defaultdict(int)
    for f in found:
        counts[f["name"]] += 1

    # what this stage made before: an entity of the same kind and canonical name keeps its number
    old = {(r["kind"], r["canonical_name"]): int(r["id"])
           for r in rows(conn, "SELECT id, kind, canonical_name FROM entity WHERE case_id = :c AND created_by = :m", {"c": case_id, "m": MADE_BY})}
    if old:
        ids = sorted(old.values())
        execute(conn, "DELETE FROM entity_merge_suggestion WHERE entity_a = ANY(:e) OR entity_b = ANY(:e)", {"e": ids})
        execute(conn, "DELETE FROM entity_variant WHERE entity_id = ANY(:e)", {"e": ids})
    group_entity: dict[int, int] = {}
    kept: set[int] = set()
    for gi, g in enumerate(grouping.groups):
        canonical = g.canonical(counts)
        note = ("Also written as: " + "; ".join(g.joined_why))[:2000] if g.joined_why else None
        eid = old.get((g.kind, canonical))
        if eid is not None and eid not in kept:
            execute(conn, "UPDATE entity SET notes = :n WHERE id = :e", {"n": note, "e": eid})
        else:
            row = one(conn, "INSERT INTO entity (case_id, kind, canonical_name, created_by, notes) VALUES (:c, :k, :n, :m, :w) RETURNING id",
                      {"c": case_id, "k": g.kind, "n": canonical, "m": MADE_BY, "w": note})
            assert row is not None
            eid = int(row["id"])
        kept.add(eid)
        group_entity[gi] = eid
    gone = sorted(set(old.values()) - kept)
    if gone:
        execute(conn, "DELETE FROM entity WHERE id = ANY(:e)", {"e": gone})
    entity_of = {(v.kind, v.written): group_entity[gi] for gi, g in enumerate(grouping.groups) for v in g.values}

    variants: dict[tuple[int, str, int, str], dict[str, Any]] = {}
    for f in found:
        eid = entity_of.get((f["kind"], f["name"]))
        if eid is None:
            continue
        variants.setdefault((eid, f["table"], f["id"], f["col"]),
                            {"e": eid, "w": f["written"][:300], "t": f["table"], "r": f["id"], "col": f["col"], "b": f["book_id"],
                             "p": f["page_ref"], "m": MADE_BY})
    if variants:
        execute(conn, """INSERT INTO entity_variant (entity_id, written_name, tbl, row_id, col, book_id, page_ref, created_by)
                         VALUES (:e, :w, :t, :r, :col, :b, :p, :m) ON CONFLICT DO NOTHING""", list(variants.values()))
    uncertain: set[frozenset[int]] = set()
    suggested = 0
    for a, b, why in grouping.maybe:
        ea, eb = sorted((group_entity[a], group_entity[b]))
        if ea == eb:
            continue
        uncertain.add(frozenset((ea, eb)))
        suggested += execute(conn, """INSERT INTO entity_merge_suggestion (entity_a, entity_b, score, reason) VALUES (:a, :b, 0.5, :w)
                                      ON CONFLICT DO NOTHING""", {"a": ea, "b": eb, "w": why[:500]})
    conflicts = _conflicts(conn, case_id, found, entity_of, uncertain)
    joined = sum(len(g.values) - 1 for g in grouping.groups)
    by_kind: dict[str, int] = defaultdict(int)
    for g in grouping.groups:
        by_kind[g.kind] += 1
    return StageResult("entities", {"values_read": len(found), "distinct_values": len({(f["kind"], f["name"]) for f in found}),
                                    "entities": len(grouping.groups), "entities_by_kind": dict(sorted(by_kind.items())),
                                    "values_joined_to_another": joined, "may_be_one_for_a_person_to_decide": suggested,
                                    "decisions_obeyed": len(decided), "values_naming_nothing": len(grouping.left_out),
                                    "conflicts_raised": conflicts})


def _conflicts(conn: Connection, case_id: int, found: list[dict[str, Any]], entity_of: dict[tuple[str, str], int],
               uncertain: set[frozenset[int]]) -> int:
    """Raise an issue where two rows give a different entity for one account or one memo; remove this stage's open
    issues that no longer hold. Returns how many hold now."""
    names = {int(r["id"]): r["canonical_name"] for r in rows(conn, "SELECT id, canonical_name FROM entity WHERE case_id = :c", {"c": case_id})}
    files = {int(r["id"]): r["file_name"] for r in rows(conn, "SELECT id, file_name FROM book WHERE case_id = :c", {"c": case_id})}
    at: dict[tuple[str, int, str, str], dict[str, Any]] = {}
    for f in found:
        eid = entity_of.get((f["kind"], f["name"]))
        if eid is not None:
            at.setdefault((f["table"], f["id"], f["col"], f["kind"]), {**f, "entity": eid})

    def where(f: dict[str, Any]) -> str:
        page = f"p. {f['page_ref']}" if f.get("page_ref") else "[page not recorded]"
        return f"“{f['written']}” ({files.get(f['book_id'], 'file not recorded')}, {page})"

    def clash(entries: list[dict[str, Any]]) -> bool:
        ids = sorted({e["entity"] for e in entries})
        return len(ids) >= 2 and not any(frozenset((a, b)) in uncertain for i, a in enumerate(ids) for b in ids[i + 1:])

    keys: set[str] = set()
    # 1. one account number, two banks
    per_account: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in rows(conn, """SELECT d.value_norm, d.value_as_written, si.id FROM doc_identifier d JOIN seized_item si ON si.id = d.seized_item_id
                           JOIN seizure sz ON sz.id = si.seizure_id WHERE sz.case_id = :c AND d.id_kind = 'account'""", {"c": case_id}):
        bank = at.get(("seized_item", int(r["id"]), "details.bank", "bank"))
        if bank:
            per_account[r["value_norm"]].append({**bank, "account": r["value_as_written"]})
    for account, entries in sorted(per_account.items()):
        if not clash(entries):
            continue
        key = f"{CONFLICT}:account:{case_id}:{account}"
        keys.add(key)
        banks = sorted({names.get(e["entity"], "") for e in entries})
        raise_issue(conn, kind=CONFLICT, dedupe_key=key, case_id=case_id, book_id=entries[0]["book_id"], created_by=MADE_BY,
                    description=f"Account No. {entries[0]['account']} is written with {len(banks)} different banks: "
                                + "; ".join(where(e) for e in entries[:6]) + ". One of the readings, or the paper, is wrong.",
                    details={"account": account, "banks": banks,
                             "rows": [{"table": e["table"], "id": e["id"], "written": e["written"], "book_id": e["book_id"], "page": e["page_ref"]}
                                      for e in entries]})
    # 2. one seizure memo, two places
    for r in rows(conn, """SELECT DISTINCT sz.id AS seizure_id, sz.memo_no, pn.id AS panchnama_id FROM seizure sz
                           LEFT JOIN segment_span sp ON sp.id = sz.span_id
                           JOIN panchnama pn ON pn.case_id = sz.case_id AND pn.superseded_by IS NULL AND pn.place IS NOT NULL
                            AND (pn.seizure_id = sz.id OR (pn.book_id = sz.book_id AND pn.page_ref BETWEEN coalesce(sz.start_page, sp.start_page, sz.page_ref)
                                                                                                     AND coalesce(sz.end_page, sp.end_page, sz.page_ref)))
                           WHERE sz.case_id = :c AND sz.place IS NOT NULL ORDER BY sz.id, pn.id""", {"c": case_id}):
        a = at.get(("seizure", int(r["seizure_id"]), "place", "place"))
        b = at.get(("panchnama", int(r["panchnama_id"]), "place", "place"))
        if not a or not b or not clash([a, b]):
            continue
        key = f"{CONFLICT}:memo_place:{r['seizure_id']}:{r['panchnama_id']}"
        keys.add(key)
        raise_issue(conn, kind=CONFLICT, dedupe_key=key, case_id=case_id, book_id=a["book_id"], created_by=MADE_BY,
                    description=f"Seizure memo {r['memo_no']}: the seizure list gives the place as {where(a)}, the Panchnamas part as "
                                f"{where(b)}. They are not the same place by the rules; one of the readings, or the paper, is wrong.",
                    details={"seizure_id": r["seizure_id"], "panchnama_id": r["panchnama_id"],
                             "places": [names.get(a["entity"]), names.get(b["entity"])]})
    # what this stage raised before and no longer holds, still open and untouched by a person, goes
    for r in rows(conn, "SELECT id, dedupe_key FROM issue WHERE case_id = :c AND kind = :k AND created_by = :m AND status = 'open'",
                  {"c": case_id, "k": CONFLICT, "m": MADE_BY}):
        if r["dedupe_key"] in keys:
            continue
        try:
            with conn.begin_nested():
                execute(conn, "DELETE FROM issue WHERE id = :i", {"i": r["id"]})
        except DBAPIError:
            continue
    return len(keys)
