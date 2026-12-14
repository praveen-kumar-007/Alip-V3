"""The MASTER tables of a case (D-47): the main charge sheet and every supplementary charge sheet of one FIR merged, one
line for each accused, witness, section, document and seizure, with the charge sheets that name it, its number in each,
and the file and page in each. Read from the views of 0032_master_tables.sql: nothing is written here.
"""

from __future__ import annotations

import csv
import html
import io
import itertools
import re
from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy import Connection

from app.db.session import one, rows
from app.services.books import Refused
from app.services.pdf_pages import html_sections_to_pdf

# part -> (its name on the screen, its fields in the order a lawyer reads them). Every field is always a column, also
# when the case has one charge sheet and also when no row fills it (the user, 10 December 2026: "all fields should be there")
PARTS: dict[str, tuple[str, tuple[tuple[str, str], ...]]] = {
    "accused": ("Accused", (("final_position", "Final position"), ("alias", "Alias"), ("relative", "Father / husband"), ("age", "Age"), ("occupation", "Occupation"),
                            ("address", "Address"), ("arrest_dt", "Arrested on"), ("custody_status", "Custody"), ("remand_dates", "Remand"),
                            ("bail_details", "Bail"), ("sections", "Sections"), ("reason", "Reason if not sent up"), ("proof_of_effort", "Efforts to trace"))),
    "witness": ("Witnesses", (("role", "Role"), ("address_or_post", "Address or post"), ("subject", "What the witness is to prove"), ("pw_no", "PW no."),
                              ("statement_ref", "Statement"))),
    "section": ("Sections", (("act", "Act"), ("section", "Section"), ("in_fir", "In the FIR"), ("added_or_dropped", "Added or dropped"), ("accused", "Accused"),
                             ("flag", "Note"))),
    "document": ("Documents read", (("doc_type", "Kind"), ("mark", "Mark"), ("doc_date", "Date"), ("author", "Author"), ("numbers", "Numbers"), ("amount", "Amount"),
                                    ("start_page", "First page"), ("end_page", "Last page"), ("mentioned_only", "Only mentioned"))),
    "police_list": ("Police list of documents", (("serial_no", "Serial no."), ("doc_date_as_written", "Date"), ("printed_page", "Page in the list"),
                                                 ("pages_stated", "Pages stated"), ("found_result", "Found in the files"), ("found_page", "Found at page"))),
    "seizure": ("Seizures", (("memo_type", "Kind of memo"), ("memo_date_as_written", "Date"), ("place", "Place"), ("seized_from", "Seized from"),
                             ("io_name", "Officer"), ("articles", "Articles"), ("by_other_agency", "Other agency"))),
    # D-56: each paper once; a copy filed again (with a later charge sheet, or twice) stands under its original
    "paper": ("Papers", (("kind", "Kind"), ("code", "Code"), ("original", "Original"), ("copies", "Copies"), ("copies_at", "Copies at"))),
}
POSITION_WORDS = {"SENT_UP": "Sent up", "NOT_SENT_UP": "Not sent up"}
# Why a person never sent up was left out, in the words the papers use. English only: anything else stays "Not sent up".
_NO_EVIDENCE = re.compile(r"no\s+(?:sufficient\s+)?evidence|insufficient|not\s+(?:found\s+)?sufficient|evidence\s+(?:is\s+)?not|delet", re.IGNORECASE)
_ABSCONDING = re.compile(r"abscond|not\s+(?:yet\s+)?(?:been\s+)?arrested|wanted|not\s+traced|untraced", re.IGNORECASE)
TYPE_WORDS = {"original": "main", "supplementary": "supplementary", "further": "further", "other": "type not decided", "closure_A": "closure A", "closure_B": "closure B",
              "closure_C": "closure C"}


def sheets(conn: Connection, case_id: int) -> list[dict[str, Any]]:
    """Every FIR of the case with its charge sheets in order, and how many lines of each part were read from each one."""
    found = rows(conn, "SELECT * FROM v_master_sheet WHERE case_id = :c ORDER BY fir_id, ord", {"c": case_id})
    counts: dict[int, dict[str, int]] = {}
    for r in rows(conn, "SELECT charge_sheet_id, part, count(*) AS n FROM v_master_row WHERE case_id = :c GROUP BY 1, 2", {"c": case_id}):
        counts.setdefault(r["charge_sheet_id"], {})[r["part"]] = int(r["n"])
    court = {r["id"]: r["no"] for r in rows(conn, """SELECT n.charge_sheet_id AS id, string_agg(n.value, ', ' ORDER BY n.id) AS no FROM charge_sheet_note n
        JOIN charge_sheet cs ON cs.id = n.charge_sheet_id JOIN fir f ON f.id = cs.fir_id WHERE f.case_id = :c AND n.kind = 'court_case_no' GROUP BY 1""", {"c": case_id})}
    firs: dict[int, dict[str, Any]] = {}
    for s in found:
        f = firs.setdefault(s["fir_id"], {"fir_id": s["fir_id"], "fir_no": s["fir_no"], "charge_sheets": []})
        f["charge_sheets"].append({k: s[k] for k in ("charge_sheet_id", "label", "report_no", "report_type", "report_date", "ord", "counts", "known_from_summary_only")}
                                  | {"type_word": "later charge sheet" if s["report_type"] == "original" and s["ord"] > 1 else TYPE_WORDS.get(s["report_type"], s["report_type"]), "rows": counts.get(s["charge_sheet_id"], {}), "court_case_no": court.get(s["charge_sheet_id"])})
    for f in firs.values():
        f["sheets_counted"] = sum(1 for s in f["charge_sheets"] if s["counts"])
        f["single"] = f["sheets_counted"] <= 1
    return list(firs.values())


def final_position(appearances: list[dict[str, Any]]) -> str:
    """Section 7.2 of the user's schema paper: sent up in ANY charge sheet = charge-sheeted; never sent up: what the latest
    mention says (no evidence / absconding); named both ways in ONE charge sheet = a person looks."""
    sent: list[str] = []
    both: list[str] = []
    for a in appearances:
        if a["fields"].get("list") == "SENT_UP" and a["label"] not in sent:
            sent.append(a["label"])
            if any(b["label"] == a["label"] and b["fields"].get("list") == "NOT_SENT_UP" for b in appearances):
                both.append(a["label"])
    if sent:
        out = "Charge-sheeted (" + ", ".join(sent) + ")"
        return out + (f"; also listed as not sent up in {', '.join(both)}: check" if both else "")
    last = next((a for a in reversed(appearances) if a["fields"].get("list")), None)
    if last is None:
        return "Not stated"
    words = " ".join(str(x or "") for x in (last["fields"].get("reason"), last["fields"].get("custody_status"), last["value_as_written"]))
    if _NO_EVIDENCE.search(words):
        return "Not sent up: no evidence"
    return "Not sent up: absconding" if _ABSCONDING.search(words) else "Not sent up"


def _change(line: dict[str, Any], fir: dict[str, Any], part: str) -> list[str]:
    """What the later charge sheets changed for one line, in plain words. "Dropped" is never concluded from silence: a
    supplementary charge sheet often names only what is new, so a name it leaves out is said to be "not named" there."""
    if fir["single"]:
        return []
    if part == "paper":                                       # a paper is not "named": its copies are said in the line itself
        return []
    by_ord = {s["ord"]: s for s in fir["charge_sheets"]}
    named = {a["charge_sheet_id"] for a in line["appearances"]}
    out = []
    if line["first_ord"] > 1:
        out.append(f"New in {by_ord[line['first_ord']]['label']}")
    if part == "accused":
        by_sheet: dict[int, str] = {}
        for a in line["appearances"]:
            if by_sheet.get(a["ord"]) != "SENT_UP":
                by_sheet[a["ord"]] = a["fields"].get("list", "")
        seen = [(o, v) for o, v in sorted(by_sheet.items()) if v]
        for (_o, before), (o, now) in itertools.pairwise(seen):
            if (before, now) == ("NOT_SENT_UP", "SENT_UP"):
                out.append(f"Sent up in {by_ord[o]['label']} (before that: not sent up)")
            elif before != now:                               # often "charged earlier": it does not undo the earlier charge sheet
                out.append(f"Listed as not sent up in {by_ord[o]['label']}, after being sent up in an earlier charge sheet")
    # only a later sheet in which this part was read at all can be said not to name it
    silent = [s["label"] for s in fir["charge_sheets"] if s["counts"] and s["ord"] > line["first_ord"] and s["charge_sheet_id"] not in named and s["rows"].get(part)]
    if silent:
        out.append("Not named in " + ", ".join(silent))
    return out


def table(conn: Connection, case_id: int, part: str, fir_id: int | None = None) -> dict[str, Any]:
    """The merged table of one part for one FIR of the case (its first FIR with a charge sheet when none is named)."""
    if part not in PARTS:
        raise Refused("There is no such merged table.", status=404)
    firs = sheets(conn, case_id)
    if fir_id is not None and all(f["fir_id"] != fir_id for f in firs):
        raise Refused("That FIR has no charge sheet in this case.", status=404)
    fir = next((f for f in firs if f["fir_id"] == fir_id), firs[0] if firs else None)
    lines: list[dict[str, Any]] = []
    if fir is not None:
        lines = rows(conn, """SELECT part, merge_key, person_id, name, named_in, sheets_in_fir, first_ord, last_ord, fields, differing_fields, appearances
                              FROM v_master_table WHERE case_id = :c AND fir_id = :f AND part = :p ORDER BY first_ord, name, merge_key""",
                     {"c": case_id, "f": fir["fir_id"], "p": part})
        for ln in lines:
            ln["changes"] = _change(ln, fir, part)
            if part == "accused":
                ln["fields"]["final_position"] = final_position(ln["appearances"])
            ln["not_linked"] = part in ("accused", "witness") and ln["person_id"] is None
            if part == "paper":
                _paper_fields(ln)
        lines.sort(key=lambda ln: (ln["first_ord"], ln["appearances"][0]["book_id"] or 0, ln["appearances"][0]["page"] or 0, ln["appearances"][0]["row_id"]))
    return {"part": part, "title": PARTS[part][0], "fields": [{"name": n, "label": lab} for n, lab in PARTS[part][1]], "firs": firs,
            "fir_id": fir["fir_id"] if fir else None, "lines": lines, "parts": [{"part": p, "title": t} for p, (t, _f) in PARTS.items()]}


def _pages(a: dict[str, Any]) -> str:
    f = a["fields"]
    first, last = f.get("start_page", a["page"]), f.get("end_page", a["page"])
    return f"{a['file_name']} " + (f"p. {first}" if first == last else f"pp. {first}-{last}")


def _paper_fields(ln: dict[str, Any]) -> None:
    """The fields of one paper: its kind, its original and every copy with its charge sheet, file and pages (D-56)."""
    apps = ln["appearances"]
    orig = next((a for a in apps if a["fields"].get("copy") == "original"), apps[0])
    copies = [a for a in apps if a is not orig]
    ln["fields"] = {"kind": orig["fields"].get("kind"), "code": orig["fields"].get("code"), "original": f"{orig['label']}: {_pages(orig)}",
                    "copies": len(copies), "copies_at": "; ".join(f"{a['label']}: {_pages(a)}" for a in copies)}
    ln["differing_fields"] = []


# --------------------------------------------------------------------------- to keep: CSV and PDF
def _word(name: str, v: Any) -> str:
    if v is None or v == "":
        return ""
    if isinstance(v, bool):
        return "Yes" if v else "No"
    if name == "list":
        return POSITION_WORDS.get(str(v), str(v))
    if isinstance(v, str) and len(v) == 10 and v[4:5] == "-" and v[7:8] == "-":
        try:
            return date.fromisoformat(v).strftime("%d-%m-%Y")
        except ValueError:
            return v
    return str(v)


def _clean(v: str) -> str:
    """A value a spreadsheet would run as a formula is kept as text."""
    return "'" + v if v[:1] in ("=", "+", "-", "@", "\t", "\r") else v


def in_sheet(line: dict[str, Any], charge_sheet_id: int) -> str:
    """What one charge sheet says of the line, in short: "no. 45, p. 212" or "no. 2, not sent up, p. 8"."""
    out = []
    for a in line["appearances"]:
        if a["charge_sheet_id"] == charge_sheet_id:
            out.append(", ".join(x for x in (f"no. {a['no_in_sheet']}" if a.get("no_in_sheet") else "", POSITION_WORDS.get(a["fields"].get("list", ""), "").lower(), f"p. {a['page']}") if x))
    return "; ".join(dict.fromkeys(out))


def where(line: dict[str, Any]) -> str:
    out = []
    for a in line["appearances"]:
        page = f"{a['file_name'] or 'file not recorded'}, p. {a['page']}" + (f" (printed p. {a['printed_page']})" if a.get("printed_page") else "")
        out.append(f"{a['label']}" + (f", no. {a['no_in_sheet']}" if a.get("no_in_sheet") else "") + f": {page}")
    return "; ".join(out)


def gather(conn: Connection, case_id: int, part: str, fir_id: int | None, keys: list[str] | None) -> tuple[dict[str, Any], list[str], list[list[str]]]:
    """The lines shown on the screen, in its order, as words: every field a column."""
    t = table(conn, case_id, part, fir_id)
    lines = t["lines"]
    if keys is not None:
        by = {ln["merge_key"]: ln for ln in lines}
        lines = [by[k] for k in dict.fromkeys(keys) if k in by]
    # one column for each charge sheet, as in the user's schema paper: the number it gives there and its file page
    fir = next((f for f in t["firs"] if f["fir_id"] == t["fir_id"]), None)
    each = [] if fir is None or fir["single"] else [s for s in fir["charge_sheets"] if s["counts"]]
    head = ["Name" if part in ("accused", "witness") else t["title"], "Named in", "Charge sheets", "Changes", *[s["label"] for s in each], *[f["label"] for f in t["fields"]],
            "Where written (file page)"]
    data = []
    for ln in lines:
        labels = list(dict.fromkeys(a["label"] for a in ln["appearances"]))
        data.append([ln["name"], f"{ln['named_in']} of {ln['sheets_in_fir']}", ", ".join(labels), "; ".join(ln["changes"]), *[in_sheet(ln, s["charge_sheet_id"]) for s in each],
                     *[_word(f["name"], ln["fields"].get(f["name"])) for f in t["fields"]], where(ln)])
    return t, head, data


def to_csv(head: list[str], data: list[list[str]]) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(head)
    for r in data:
        w.writerow([_clean(v) for v in r])
    return ("﻿" + buf.getvalue()).encode("utf-8")


def to_pdf(conn: Connection, case_id: int, t: dict[str, Any], head: list[str], data: list[list[str]], selection: str) -> bytes:
    e = html.escape
    case = one(conn, "SELECT label FROM court_case WHERE id = :c", {"c": case_id}) or {"label": str(case_id)}
    fir = next((f for f in t["firs"] if f["fir_id"] == t["fir_id"]), None)
    # a column no line fills would only take width from the others on paper: it is named above the table instead
    full = [i for i in range(len(head)) if i < 4 or i == len(head) - 1 or any(r[i] for r in data)]
    empty = [head[i] for i in range(len(head)) if i not in full]
    names = "; ".join(f"{s['label']} ({s['type_word']}{', ' + s['report_date'].strftime('%d-%m-%Y') if s['report_date'] else ''})" for s in fir["charge_sheets"]) if fir else "none"
    top = (f"<h1>{e(t['title'])}: {e(case['label'])}</h1><p><b>FIR:</b> {e(fir['fir_no'] if fir else 'none')}. <b>Charge sheets merged:</b> {e(names)}.</p>"
           f"<p><b>Selection:</b> {e(selection or 'all')}. <b>Lines:</b> {len(data)}."
           + (f" <b>Not filled for any line:</b> {e(', '.join(empty))}." if empty else "") + "</p>"
           f"<p>Generated by ALIP v3 on {datetime.now(UTC).strftime('%d %B %Y %H:%M UTC')}. Page numbers are FILE pages (1 = first page of the PDF). "
           "A machine filled this list from the papers; read each line against its page before relying on it. Working paper, not a filing.</p>")
    th = "<tr>" + "".join(f"<th>{e(head[i])}</th>" for i in full) + "</tr>"
    trs = ["<tr>" + "".join(f"<td>{e(r[i])}</td>" for i in full) + "</tr>" for r in data]
    chunks = [f"<table>{th}{''.join(trs[i:i + 50])}</table>" for i in range(0, len(trs), 50)] or ["<p>No line in this selection.</p>"]
    css = ("body{font-family:sans-serif;font-size:7.5pt} h1{font-size:13pt} table{border-collapse:collapse;width:100%}"
           " th,td{border:0.5pt solid #444;padding:2pt;text-align:left;vertical-align:top} th{background-color:#ddd}")
    return html_sections_to_pdf([top, *chunks], css)
