"""The corrected (canonical) name behind each written name of a row (D-37, 6 December 2026).

A row keeps its words as the page wrote them: they are the proof and are never overwritten. The stages `people` and
`entities` record which person (person_field_link) or which place, bank, court, office or company (entity_variant)
each written value stands for. This module reads those links back, so a screen can show the canonical name and, below
it, "written as: ...".
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from sqlalchemy import Connection

from app.db.session import rows

# a bank value that names its branch is linked to the bank and to the branch: the branch is the fuller answer
_ENTITY_PREFERENCE = {"bank_branch": 0, "police_station": 1, "court": 1, "office": 1, "organisation": 1, "place": 1, "bank": 2}


def for_rows(conn: Connection, table: str, row_ids: list[int]) -> dict[int, dict[str, str]]:
    """{row id: {column: canonical name}} for the rows of one table. A field naming two people gives both, joined by "; "."""
    out: dict[int, dict[str, str]] = defaultdict(dict)
    if not row_ids:
        return out
    people: dict[tuple[int, str], list[str]] = defaultdict(list)
    for r in rows(conn, """SELECT l.row_id, l.col, p.canonical_name FROM person_field_link l JOIN person p ON p.id = l.person_id
                           WHERE l.tbl = :t AND l.row_id = ANY(:ids) ORDER BY l.row_id, l.col, l.ord""", {"t": table, "ids": row_ids}):
        names = people[(int(r["row_id"]), r["col"])]
        if r["canonical_name"] not in names:
            names.append(r["canonical_name"])
    for (row_id, col), names in people.items():
        out[row_id][col] = "; ".join(names)
    # The person id is the authority (user, 6 Dec 2026: "by person id all the names are the same: use the full name"):
    # where a row points at a person, its name column shows that person's full name, even when the field was never
    # linked by name or the link names someone else; a field that names two people keeps both.
    from app.pipeline.s9c_people import SOURCES

    for src_table, name_col, person_col, _role, _sup in SOURCES:
        if src_table != table or not person_col:
            continue
        for r in rows(conn, f"""SELECT t.id, p.canonical_name FROM {table} t JOIN person p ON p.id = t.{person_col}
                                WHERE t.id = ANY(:ids)""", {"ids": row_ids}):
            if len(people.get((int(r["id"]), name_col), [])) <= 1:
                out[int(r["id"])][name_col] = r["canonical_name"]
    best: dict[tuple[int, str], tuple[int, str]] = {}
    for r in rows(conn, """SELECT v.row_id, v.col, e.kind, e.canonical_name FROM entity_variant v JOIN entity e ON e.id = v.entity_id
                           WHERE v.tbl = :t AND v.row_id = ANY(:ids)""", {"t": table, "ids": row_ids}):
        where = (int(r["row_id"]), r["col"])
        rank = _ENTITY_PREFERENCE.get(r["kind"], 3)
        if where not in best or rank < best[where][0]:
            best[where] = (rank, r["canonical_name"])
    for (row_id, col), (_rank, name) in best.items():
        out[row_id].setdefault(col, name)
    return out


def attach(conn: Connection, table: str, data: list[dict[str, Any]], key: str = "canonical_names") -> list[dict[str, Any]]:
    """Add {column: canonical name} to every row of `data` (rows of `table`, each with its "id")."""
    found = for_rows(conn, table, [int(r["id"]) for r in data])
    for r in data:
        r[key] = found.get(int(r["id"]), {})
    return data
