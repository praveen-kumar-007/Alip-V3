"""Stage 'people': every person's name the case's parts hold, grouped into people (5 December 2026, D-35).

Before this stage existed nothing filled `person`: "Sunil Kedar", "Sunil Chhatrapal Kedar" and "Shri Sunil Kedar" stood as
three names, and the list of what was not supplied to each accused was empty, because it reads the accused from `person`.

The names are read from the rows already stored (accused, witnesses, statement makers, names in statements, panch
witnesses, persons a seizure was made from, complainants, custody and medical papers, identification parades); no page
is read again and no model is called. They are grouped by the rules of app.domain.names. A name that fits more than one
person is not joined to any: each fit is put to a person (person_merge_suggestion), and a person's decision
(person_name_decision) is kept and obeyed on every later run.

What the stage made before is made again on each run; a person's decisions are not touched.
"""

from __future__ import annotations

import re
from collections import defaultdict
from typing import Any

from sqlalchemy import Connection
from sqlalchemy.exc import DBAPIError

from app.db.session import execute, one, rows
from app.domain import names as nm
from app.pipeline.common import StageResult

MADE_BY = "rule:people"

# (table, column with the name, column with the person, role, has superseded_by)
SOURCES: list[tuple[str, str, str | None, str, bool]] = [
    ("charge_sheet_accused", "name", "person_id", "accused", True),
    ("charge_sheet_accused", "alias", None, "accused (alias)", True),
    ("charge_sheet_witness", "name", "person_id", "witness", True),
    ("statement", "maker", "maker_person_id", "made a statement", True),
    ("statement_mention", "person_name", "person_id", "named in a statement", True),
    ("panch", "name", "person_id", "panch witness", True),
    ("complainant", "person_name", "person_id", "complainant", True),
    ("custody_event", "person_name", "person_id", "arrest or custody", True),
    ("medical_examination", "person_name", "person_id", "medical examination", True),
    ("identification_parade_witness", "witness_name", "person_id", "identification parade", True),
    ("panchnama", "source_person", None, "seizure made from", True),
    ("seizure", "seized_from_as_written", "seized_from_person_id", "seizure made from", False),
]
# the tables whose rows a person may point at a person; a person row the machine made and one of these uses is kept
_OTHER_REFS = [("handover_event", "to_accused_id"), ("charge_sheet_offence", "accused_person_id"), ("charge_sheet_change", "person_id")]
_SPLIT = re.compile(r"(?:^|\s)\(?[0-9]{1,2}\)\s*|,\s*(?=(?:shri|shree|smt|sau|ku|kum|mr|mrs|ms|dr)\b\.?)", re.IGNORECASE)


def written_names(text: str | None) -> list[str]:
    """The cleaned names in one written field ("1) Shri Chirag Jain, Vice President ..., and 2) Shri Piyush Sharma"). Pure."""
    out: list[str] = []
    for part in _SPLIT.split(text or ""):
        for n in nm.clean(part):
            if n not in out:
                out.append(n)
    return out


def run(conn: Connection, case_id: int) -> StageResult:
    found: list[dict[str, Any]] = []                            # one per written name: where it stands
    for table, col, person_col, role, superseded in SOURCES:
        live = "AND superseded_by IS NULL" if superseded else ""
        for r in rows(conn, f"SELECT id, {col} AS written, book_id, page_ref FROM {table} WHERE case_id = :c AND {col} IS NOT NULL {live}", {"c": case_id}):
            for name in written_names(r["written"]):
                found.append({"table": table, "id": r["id"], "col": col, "person_col": person_col, "role": role, "name": name,
                              "written": r["written"], "book_id": r["book_id"], "page_ref": r["page_ref"]})
    decided = rows(conn, "SELECT name_a, name_b, decision FROM person_name_decision WHERE case_id = :c", {"c": case_id})
    same = {frozenset((d["name_a"], d["name_b"])) for d in decided if d["decision"] == "same_person"}
    different = {frozenset((d["name_a"], d["name_b"])) for d in decided if d["decision"] == "different_people"}
    grouping = nm.group([f["name"] for f in found], same, different)
    preferred = {f["name"] for f in found if f["role"] in ("accused", "witness")}
    counts: dict[str, int] = defaultdict(int)                   # how often the papers write each form (D-37)
    for f in found:
        counts[f["name"]] += 1
    # the links of every field to its person are made again below (D-37)
    execute(conn, "DELETE FROM person_field_link WHERE case_id = :c", {"c": case_id})

    # what this stage made before goes; a person row that something else points at is kept and used again
    old = {r["canonical_name"]: int(r["id"]) for r in rows(conn, "SELECT id, canonical_name FROM person WHERE case_id = :c AND created_by = :m",
                                                            {"c": case_id, "m": MADE_BY})}
    if old:
        ids = sorted(old.values())
        for table, _col, person_col, _role, _s in SOURCES:
            if person_col:
                execute(conn, f"UPDATE {table} SET {person_col} = NULL WHERE {person_col} = ANY(:p)", {"p": ids})
        execute(conn, "DELETE FROM person_merge_suggestion WHERE person_a = ANY(:p) OR person_b = ANY(:p)", {"p": ids})
        execute(conn, "DELETE FROM person_name_variant WHERE person_id = ANY(:p)", {"p": ids})
    # the spelling a person of the office chose (D-42) wins over the rules' choice; it is kept by a written form
    chosen = {nm.key(r["written_name"]): r["chosen_name"].strip()
              for r in rows(conn, "SELECT written_name, chosen_name FROM person_name_choice WHERE case_id = :c ORDER BY decided_at, id", {"c": case_id})}
    group_person: dict[int, int] = {}
    kept_old: set[int] = set()
    for gi, g in enumerate(grouping.groups):
        canonical = g.canonical(preferred, counts)
        canonical = next((chosen[k] for k in (nm.key(n.written) for n in g.names) if k in chosen), canonical)
        kind_note =("Also written as: " + "; ".join(g.joined_why))[:2000] if g.joined_why else None
        if canonical in old and old[canonical] not in kept_old:
            pid = old[canonical]
            kept_old.add(pid)
            execute(conn, "UPDATE person SET notes = :n WHERE id = :p", {"n": kind_note, "p": pid})
        else:
            row = one(conn, "INSERT INTO person (case_id, canonical_name, kind, created_by, notes) VALUES (:c, :n, 'person', :m, :w) RETURNING id",
                      {"c": case_id, "n": canonical, "m": MADE_BY, "w": kind_note})
            assert row is not None
            pid = int(row["id"])
        group_person[gi] = pid
    removed_old = 0
    for pid in sorted(set(old.values()) - kept_old):
        if any(one(conn, f"SELECT 1 AS x FROM {t} WHERE {c} = :p LIMIT 1", {"p": pid}) for t, c in _OTHER_REFS):
            continue                                              # a person's handover or charge points at it: it stays
        try:
            with conn.begin_nested():
                execute(conn, "DELETE FROM person WHERE id = :p", {"p": pid})
            removed_old += 1
        except DBAPIError:
            continue
    person_of_name = {n.written: group_person[gi] for gi, g in enumerate(grouping.groups) for n in g.names}
    linked = 0
    variants: set[tuple[int, str, int, int, str]] = set()
    by_row: dict[tuple[str, int, str], int] = {}
    for f in found:
        pid = person_of_name[f["name"]]
        if f["book_id"] and f["page_ref"]:
            variants.add((pid, f["written"].strip()[:300], int(f["book_id"]), int(f["page_ref"]), f["role"]))
        if f["person_col"]:
            by_row.setdefault((f["table"], int(f["id"]), f["person_col"]), pid)   # a field naming two people links the first
    for (pid, written, book_id, page_ref, role) in sorted(variants):
        execute(conn, """INSERT INTO person_name_variant (person_id, written_name, book_id, page_ref, role_hint, created_by)
                         VALUES (:p, :w, :b, :pg, :r, :m) ON CONFLICT DO NOTHING""",
                {"p": pid, "w": written, "b": book_id, "pg": page_ref, "r": role, "m": MADE_BY})
    per_table: dict[tuple[str, str], list[tuple[int, int]]] = defaultdict(list)
    for (table, row_id, col), pid in by_row.items():
        per_table[(table, col)].append((row_id, pid))
    for (table, col), pairs in per_table.items():
        for row_id, pid in pairs:
            linked += execute(conn, f"UPDATE {table} SET {col} = :p WHERE id = :i AND {col} IS NULL", {"p": pid, "i": row_id})
    # every name field of every row -> the person of each name it holds, so a screen shows the person's canonical name
    # beside the words as written (D-37); the written words themselves are never changed
    order: dict[tuple[str, int, str], int] = defaultdict(int)
    links: list[dict[str, Any]] = []
    for f in found:
        where = (f["table"], int(f["id"]), f["col"])
        links.append({"c": case_id, "t": where[0], "r": where[1], "col": where[2], "o": order[where], "w": f["name"],
                      "p": person_of_name[f["name"]], "m": MADE_BY})
        order[where] += 1
    if links:
        execute(conn, """INSERT INTO person_field_link (case_id, tbl, row_id, col, ord, written_name, person_id, created_by)
                         VALUES (:c, :t, :r, :col, :o, :w, :p, :m) ON CONFLICT DO NOTHING""", links)
    field_links = len(links)
    suggested = 0
    for a, b, why in grouping.maybe:
        pa, pb = sorted((group_person[a], group_person[b]))
        if pa == pb:
            continue
        suggested += execute(conn, """INSERT INTO person_merge_suggestion (person_a, person_b, score, reason) VALUES (:a, :b, 0.5, :w)
                                      ON CONFLICT DO NOTHING""", {"a": pa, "b": pb, "w": why[:500]})
    joined = sum(len({n.written for n in g.names}) - 1 for g in grouping.groups)
    return StageResult("people", {"names_read": len(found), "distinct_names": len({f["name"] for f in found}), "people": len(grouping.groups),
                                  "names_joined_to_another": joined, "rows_linked_to_their_person": linked,
                                  "fields_linked_to_their_person": field_links, "may_be_one_person_for_a_person_to_decide": suggested, "decisions_obeyed": len(decided),
                                  "old_people_removed": removed_old})
