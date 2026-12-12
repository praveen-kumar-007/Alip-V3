"""The seizure tally as it is selected on the screen, as a PDF or a CSV file to download and keep (user, 8 December 2026:
"export in pdf or csv with found and not found, which is selected that should be exported").

The screen sends the articles it shows (its filters: position, memo, kind, words); this module builds the rows from the
database, never from the screen, so the file says exactly what the record says. Every row carries its page references;
what a machine concluded and what a person confirmed are told apart.
"""

from __future__ import annotations

import csv
import html
import io
from collections import Counter
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import Connection

from app.db.session import one, rows
from app.services.pdf_pages import html_sections_to_pdf

POSITION_WORDS = {"FOUND": "Found", "MENTION_ONLY": "Mention only", "NOT_FOUND": "Not found", "NEEDS_PERSON": "Needs a person"}
COLUMNS = ["Memo", "Memo date", "Item", "Written in the seizure memo", "Kind", "Listed at", "Position", "Found at", "How it was decided",
           "Check by the rules", "Times searched", "Near miss", "Confirmed by"]


def _position(r: dict[str, Any]) -> str:
    """The position in the words of the screen (Register.tsx, stateOf): a likely match, found, partly found, mention only
    (the check by the rules found it only named in a list), not found, not checked yet."""
    if r["tally_status"] == "PROBABLE" or r["supply_position"] == "PROBABLE":
        return "To confirm"
    if r["supply_position"] == "SUPPLIED":
        return "Found"
    if r["supply_position"] == "PARTLY SUPPLIED":
        return "Partly found"
    if r["supply_position"] == "NOT SUPPLIED":
        return "Not found (mention only)" if r["check_status"] == "MENTION_ONLY" else "Not found"
    return "Not checked yet"


def gather(conn: Connection, case_id: int, seized_item_ids: list[int]) -> list[dict[str, Any]]:
    names = {b["id"]: b["file_name"] for b in rows(conn, "SELECT id, file_name FROM book WHERE case_id = :c", {"c": case_id})}
    found = rows(conn, """
        SELECT r.seized_item_id, r.memo_no, sz.memo_date_as_written, r.item_no, r.written_in_list, r.item_kind, r.listed_book_id, r.listed_page,
               r.supply_position, r.tally_status, r.pass_no, r.confirmed_by, r.matched_on, r.missing_pages, r.refs,
               c.status AS check_status, c.reason AS check_reason, c.near_misses, c.search ->> 'method' AS check_method,
               (SELECT count(*) FROM seizure_check h WHERE h.seized_item_id = r.seized_item_id) AS times_checked
        FROM v_register_detail r JOIN seizure sz ON sz.id = r.seizure_id
        LEFT JOIN LATERAL (SELECT * FROM seizure_check x WHERE x.seized_item_id = r.seized_item_id ORDER BY x.id DESC LIMIT 1) c ON true
        WHERE r.case_id = :c AND r.seized_item_id = ANY(:ids)""", {"c": case_id, "ids": seized_item_ids})
    order = {sid: i for i, sid in enumerate(seized_item_ids)}      # the order of the screen
    found.sort(key=lambda r: order.get(r["seized_item_id"], 10**9))
    out = []
    for r in found:
        refs = r["refs"] or []
        at = "; ".join(f"{names.get(x.get('book_id')) or 'file'} {x.get('pages') or ''} ({'charge sheet' if x.get('place') == 'bundle' else 'supplementary'})".strip()
                       for x in refs)
        if r["confirmed_by"]:
            how = f"confirmed by {r['confirmed_by']}"
        elif r["pass_no"] == 5:
            how = "by the check by the rules (machine, not confirmed)"
        elif r["pass_no"]:
            how = f"by the tally's pass {r['pass_no']} (machine, not confirmed)"
        else:
            how = ""
        if r["missing_pages"]:
            how += f"; missing: {r['missing_pages']}"
        near = (r["near_misses"] or [])
        near_text = (f"{near[0].get('file_name') or 'file'} p. {near[0].get('page')}: {near[0].get('reason') or ''}" + (f" (+{len(near) - 1} more)" if len(near) > 1 else "")) if near else ""
        check = ""
        if r["check_status"]:
            check = POSITION_WORDS.get(r["check_status"], r["check_status"]) + {"full_read": " (full read by Claude)", "gathered": " (gathered by ALIP, decided by Claude)"}.get(r["check_method"], "")
        out.append({
            "Memo": r["memo_no"], "Memo date": r["memo_date_as_written"] or "", "Item": r["item_no"], "Written in the seizure memo": r["written_in_list"],
            "Kind": (r["item_kind"] or "").replace("_", " "),
            "Listed at": f"{names.get(r['listed_book_id']) or 'file'}, p. {r['listed_page']}" if r["listed_page"] else "[page not recorded]",
            "Position": _position(r), "Found at": at, "How it was decided": how, "Check by the rules": check,
            "Times searched": str(r["times_checked"]), "Near miss": near_text, "Confirmed by": r["confirmed_by"] or ""})
    return out


def _clean(value: Any) -> str:
    return "".join(ch for ch in str(value) if ch in "\t\n" or ord(ch) >= 32)


def to_csv(lines: list[dict[str, Any]]) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(COLUMNS)
    for ln in lines:
        w.writerow([_clean(ln[c]) for c in COLUMNS])
    return ("﻿" + buf.getvalue()).encode("utf-8")             # the mark lets Excel read Indian scripts and the rupee sign


def to_pdf(conn: Connection, case_id: int, lines: list[dict[str, Any]], selection: str) -> bytes:
    case = one(conn, "SELECT label, court FROM court_case WHERE id = :c", {"c": case_id}) or {"label": str(case_id), "court": None}
    e = html.escape                                                  # every value from the papers is data, never markup
    counts = Counter(ln["Position"] for ln in lines)
    head_cols = ["Memo", "Item", "Written in the seizure memo", "Listed at", "Position", "Found at", "How it was decided", "Check by the rules", "Near miss"]
    trs_list = ["<tr>" + "".join(f"<td>{e(_clean(ln[c]))}</td>" for c in head_cols) + "</tr>" for ln in lines]
    header = (f"<h1>Seizure tally: {e(case['label'])}</h1>"
              + (f"<p>{e(case['court'])}</p>" if case.get("court") else "")
              + f"<p><b>Selection:</b> {e(selection or 'all articles')}. <b>Articles:</b> {len(lines)}. "
              + " · ".join(f"{e(k)}: {v}" for k, v in sorted(counts.items()))
              + f". <b>Not found in all (mention only included):</b> {sum(v for k, v in counts.items() if k.startswith('Not found'))}" + "</p>"
              + f"<p>Generated by ALIP v3 on {datetime.now(UTC).strftime('%d %B %Y %H:%M UTC')}. Page numbers are FILE pages (1 = first page of the PDF). "
                "A machine filled this list from the papers; read each line against its page before relying on it. Working paper, not a filing.</p>")
    th = "<tr>" + "".join(f"<th>{e(c)}</th>" for c in head_cols) + "</tr>"
    # the table in pieces of 60 rows, each with its heading row, laid out one after another (app/services/pdf_pages.py)
    chunks = [f"<table>{th}{''.join(trs_list[i:i + 60])}</table>" for i in range(0, len(trs_list), 60)] if lines else ["<p>No article in this selection.</p>"]
    css = ("body{font-family:sans-serif;font-size:7.5pt} h1{font-size:13pt} table{border-collapse:collapse;width:100%}"
           " th,td{border:0.5pt solid #444;padding:2pt;text-align:left;vertical-align:top} th{background-color:#ddd}")
    return html_sections_to_pdf([header, *chunks], css)
