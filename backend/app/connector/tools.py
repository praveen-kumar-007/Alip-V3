"""The connector's tools: every one only READS v3's record, for one user, from the cases that user may open.

Used by /mcp (app/connector/server.py) and by Ask ALIP (app/assistant/engine.py). Each tool:
  * runs in its own READ ONLY transaction (the database itself refuses a write);
  * checks the case against the caller's access (app/api/deps.can_open_case), exactly as the screens do;
  * answers from the SAME queries as the screens (the route functions are called directly), so what an assistant
    reads is what the screens show;
  * returns {"text": ..., "data": ..., "images": [...]}; every row that names a file and a page carries `link`, the
    address of that page on v3's page screen;
  * cuts long answers into parts (offset / has_more / next_offset, or next_start_page for pages), never silently.

A failure the caller can act on raises ToolError with a sentence; anything else is logged and told as a failure.
"""

from __future__ import annotations

import base64
import json
import re
from collections.abc import Callable
from typing import Any

from sqlalchemy import Connection, text

from app.api import deps, routes_cases, routes_evidence, routes_review
from app.config import get_settings
from app.core import storage
from app.core.security import User
from app.db.session import get_engine, one, rows
from app.pipeline.common import page_texts
from app.pipeline.s8_extract import EXTRACTION_TABLES
from app.rag import retrieval
from app.services.books import Refused

from .cite import add_links, page_link

MAX_TEXT = 90_000             # characters of one tool answer; longer answers come in parts
PAGE_TEXT_MAX = 120_000       # characters of page text in one alip_read_pages answer


class ToolError(Exception):
    """Told to the assistant as it stands: a sentence it can act on."""


# --------------------------------------------------------------------------- helpers
def dumps(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, default=str, separators=(",", ":"))


def _read_only() -> Any:
    eng = get_engine()

    class _Tx:
        def __enter__(self) -> Connection:
            self.cm = eng.begin()
            conn = self.cm.__enter__()
            conn.execute(text("SET TRANSACTION READ ONLY"))
            return conn

        def __exit__(self, *exc: Any) -> Any:
            return self.cm.__exit__(*exc)

    return _Tx()


def cases_of(conn: Connection, user: User) -> list[dict[str, Any]]:
    if user.role == "administrator":
        return rows(conn, "SELECT id, label, court, notes FROM court_case ORDER BY id")
    return rows(conn, """SELECT c.id, c.label, c.court, c.notes FROM court_case c JOIN case_member m ON m.case_id = c.id
                         WHERE m.user_id = :u ORDER BY c.id""", {"u": user.id})


def resolve_case(conn: Connection, user: User, case: Any) -> int:
    """`case` may be the case number (1), "case 1", "ALIP 1" or the case's label ("Nagpur"). 404-like refusal otherwise."""
    mine = cases_of(conn, user)
    if case is None or str(case).strip() == "":
        if len(mine) == 1:
            return int(mine[0]["id"])
        raise ToolError("Say which case: pass `case` (its number or label). Cases you can open: "
                        + "; ".join(f"{c['id']} = {c['label']}" for c in mine))
    s = str(case).strip()
    m = re.fullmatch(r"(?:(?:alip|case)\s*(?:no\.?)?\s*)?#?(\d+)", s, re.IGNORECASE)
    if m:
        cid = int(m.group(1))
        if any(int(c["id"]) == cid for c in mine):
            return cid
    low = s.lower()
    hits = [c for c in mine if c["label"].lower() == low] or [c for c in mine if low in c["label"].lower()]
    if len(hits) == 1:
        return int(hits[0]["id"])
    raise ToolError(f"There is no case \"{s[:60]}\" among the cases you can open. Cases you can open: "
                    + ("; ".join(f"{c['id']} = {c['label']}" for c in mine) or "none"))


def resolve_book(conn: Connection, case_id: int, file: Any) -> dict[str, Any]:
    books = rows(conn, "SELECT id, kind, file_name, page_count, received_on FROM book WHERE case_id = :c ORDER BY id", {"c": case_id})
    if not books:
        raise ToolError("This case has no file uploaded yet.")
    if file is None or str(file).strip() == "":
        if len(books) == 1:
            return books[0]
        raise ToolError("Say which file: pass `file` (its number or name). Files of this case: "
                        + "; ".join(f"{b['id']} = {b['file_name']} ({b['page_count']} pages)" for b in books))
    s = str(file).strip()
    if s.isdigit() and any(b["id"] == int(s) for b in books):
        return next(b for b in books if b["id"] == int(s))
    low = s.lower()
    hits = [b for b in books if b["file_name"].lower() == low] or [b for b in books if low in b["file_name"].lower()]
    if len(hits) == 1:
        return hits[0]
    raise ToolError(f"No single file of this case matches \"{s[:80]}\". Files: "
                    + "; ".join(f"{b['id']} = {b['file_name']}" for b in books))


def _window(items: list[Any], args: dict[str, Any], default_limit: int = 200) -> tuple[list[Any], dict[str, Any]]:
    offset = max(0, int(args.get("offset") or 0))
    limit = max(1, min(int(args.get("limit") or default_limit), 1000))
    part = items[offset:offset + limit]
    more = offset + limit < len(items)
    return part, {"total": len(items), "offset": offset, "returned": len(part), "has_more": more,
                  **({"next_offset": offset + limit} if more else {})}


def _fit(data: dict[str, Any], list_key: str) -> dict[str, Any]:
    """Shrinks the list `list_key` until the answer fits MAX_TEXT; says so in `has_more` / `next_offset`."""
    while len(dumps(data)) > MAX_TEXT and len(data.get(list_key) or []) > 1:
        keep = max(1, len(data[list_key]) * 2 // 3)
        data[list_key] = data[list_key][:keep]
        page = data.setdefault("part", {})
        page["returned"] = keep
        page["has_more"] = True
        page["next_offset"] = int(page.get("offset", 0)) + keep
    return data


def _contains(items: list[dict[str, Any]], needle: str | None) -> list[dict[str, Any]]:
    if not needle:
        return items
    low = needle.lower()
    return [r for r in items if low in dumps(r).lower()]


# --------------------------------------------------------------------------- the tools
def t_list_cases(conn: Connection, user: User, a: dict[str, Any]) -> dict[str, Any]:
    out = []
    for c in cases_of(conn, user):
        b = rows(conn, """SELECT kind, count(*) AS files, sum(page_count) AS pages FROM book WHERE case_id = :c GROUP BY kind""", {"c": c["id"]})
        out.append({**c, "files": {r["kind"]: {"files": r["files"], "pages": int(r["pages"] or 0)} for r in b}})
    return {"cases": out, "note": "Pass a case's number or label as `case` to the other tools."}


def t_case_overview(conn: Connection, user: User, a: dict[str, Any]) -> dict[str, Any]:
    cid = resolve_case(conn, user, a.get("case"))
    case = routes_cases.get_case(cid, user=user, conn=conn)
    for b in case["books"]:
        b.pop("sha256", None)
        b["what_it_is"] = ("additional documents handed over later by the police (supplementary upload)" if b["kind"] == "supplementary"
                           else "charge sheet file")
    labels = rows(conn, """SELECT s.book_id, s.code, c.name, count(*) AS papers, sum(s.end_page - s.start_page + 1) AS pages
                           FROM segment_span s JOIN segment_code c ON c.code = s.code JOIN book b ON b.id = s.book_id
                           WHERE b.case_id = :c AND s.parent_span_id IS NULL GROUP BY s.book_id, s.code, c.name ORDER BY s.book_id, s.code""", {"c": cid})
    facts = routes_review.fact_counts(cid, user=user, conn=conn)
    memos = one(conn, """SELECT count(*) AS memos, (SELECT count(*) FROM seized_item si JOIN seizure z ON z.id = si.seizure_id WHERE z.case_id = :c) AS articles
                         FROM seizure WHERE case_id = :c""", {"c": cid}) or {}
    supplied = rows(conn, """SELECT (e.mode <> 'in_chargesheet_bundle') AS handed_over_later, count(*) AS items FROM handover_item hi
                             JOIN handover_event e ON e.id = hi.event_id WHERE e.case_id = :c GROUP BY 1""", {"c": cid})
    tally = rows(conn, """SELECT t.status, count(*) AS n FROM tally t JOIN seized_item si ON si.id = t.seized_item_id
                          JOIN seizure sz ON sz.id = si.seizure_id WHERE sz.case_id = :c GROUP BY 1 ORDER BY 1""", {"c": cid})
    people = one(conn, "SELECT count(*) AS n FROM person WHERE case_id = :c", {"c": cid}) or {}
    issues = rows(conn, "SELECT kind, count(*) AS n FROM issue WHERE case_id = :c AND status = 'open' GROUP BY kind ORDER BY n DESC", {"c": cid})
    jobs = rows(conn, """SELECT id, kind, book_id, status, stage FROM job WHERE case_id = :c AND status IN ('queued','running','failed','waiting_review')
                         ORDER BY id""", {"c": cid})
    return {"case": {k: case[k] for k in ("id", "label", "court", "notes")}, "files": case["books"],
            "reports": [{k: r.get(k) for k in ("id", "label", "report_no", "report_date", "report_type", "fir_no")} for r in case["reports"]],
            "papers_by_kind_per_file": labels,
            "tables_of_the_23_parts": [f for f in facts if f["rows_total"]],
            "seizure_list": memos, "supplied_items": supplied, "tally": tally, "people": people.get("n", 0),
            "open_issues_by_kind": issues, "jobs_not_finished": jobs,
            "how_to_go_on": "alip_list_documents lists every paper of every file with its pages; alip_read_pages reads them; "
                            "alip_query_table reads a part's table; alip_get_seizure_register, alip_get_reconciliation and "
                            "alip_get_supplied_documents give the seizure list, what was supplied and what was not."}


def t_list_documents(conn: Connection, user: User, a: dict[str, Any]) -> dict[str, Any]:
    cid = resolve_case(conn, user, a.get("case"))
    book = resolve_book(conn, cid, a.get("file")) if a.get("file") else None
    code = (a.get("code") or "").strip().upper() or None
    spans = rows(conn, """
        SELECT s.id AS span_id, s.book_id, b.file_name, b.kind AS file_kind, b.received_on, s.code, c.name AS kind_of_paper,
               s.start_page, s.end_page, (s.end_page - s.start_page + 1) AS pages, cs.label AS report,
               (s.confirmed_by IS NOT NULL) AS confirmed_by_a_person, s.suggested_by
        FROM segment_span s JOIN segment_code c ON c.code = s.code JOIN book b ON b.id = s.book_id
        LEFT JOIN charge_sheet cs ON cs.id = s.charge_sheet_id
        WHERE b.case_id = :c AND s.parent_span_id IS NULL AND (CAST(:b AS int) IS NULL OR s.book_id = :b)
          AND (CAST(:code AS text) IS NULL OR s.code = :code)
        ORDER BY s.book_id, s.start_page, s.id""", {"c": cid, "b": book["id"] if book else None, "code": code})
    # the first words of each paper: what it is, as the paper itself says (from the stored page text; nothing is read again)
    texts: dict[int, dict[int, dict[str, Any]]] = {}
    for s in spans:
        if s["book_id"] not in texts:
            texts[s["book_id"]] = page_texts(conn, s["book_id"])
        first = (texts[s["book_id"]].get(s["start_page"]) or {}).get("text") or ""
        s["first_words"] = re.sub(r"\s+", " ", first).strip()[:220]
    spans = _contains(spans, a.get("contains"))
    part, meta = _window(spans, a, 300)
    return _fit(add_links(cid, {"documents": part, "part": meta,
                                "note": "Each row is one paper as the files were divided: its kind (segment code and name), file and pages. "
                                        "Supplementary files hold the documents the police handed over later (code M33)."}), "documents")


def t_read_pages(conn: Connection, user: User, a: dict[str, Any]) -> dict[str, Any]:
    cid = resolve_case(conn, user, a.get("case"))
    book = resolve_book(conn, cid, a.get("file"))
    start = max(1, int(a.get("start_page") or 1))
    end = min(int(a.get("end_page") or start), book["page_count"])
    if end < start:
        raise ToolError(f"{book['file_name']} has {book['page_count']} pages; start_page {start} is past its end.")
    budget = min(int(a.get("max_chars") or PAGE_TEXT_MAX), PAGE_TEXT_MAX)
    texts = page_texts(conn, book["id"])
    labels = rows(conn, """SELECT s.code, c.name, s.start_page, s.end_page FROM segment_span s JOIN segment_code c ON c.code = s.code
                           WHERE s.book_id = :b AND s.parent_span_id IS NULL AND s.end_page >= :a AND s.start_page <= :z""",
                  {"b": book["id"], "a": start, "z": end})
    pages: list[dict[str, Any]] = []
    used, last = 0, start - 1
    for p in range(start, end + 1):
        t = texts.get(p) or {}
        body = t.get("text") or ""
        if pages and used + len(body) > budget:
            break
        lab = [f"{x['code']} {x['name']}" for x in labels if x["start_page"] <= p <= x["end_page"]]
        pages.append({"file_page": p, "printed_page": t.get("printed_page"), "read_by": t.get("engine"),
                      "labelled_as": lab, "link": page_link(cid, book["id"], p), "text": body[:budget]})
        used += len(body)
        last = p
    more = last < end
    return {"file": book["file_name"], "book_id": book["id"], "page_count": book["page_count"], "pages": pages,
            "has_more": more, **({"next_start_page": last + 1} if more else {}),
            "note": "Page numbers are those of the file (1 = its first page). printed_page is the number printed on the paper, when read."}


def t_view_page_image(conn: Connection, user: User, a: dict[str, Any]) -> dict[str, Any]:
    cid = resolve_case(conn, user, a.get("case"))
    book = resolve_book(conn, cid, a.get("file"))
    page = int(a.get("page") or 0)
    row = one(conn, "SELECT image_path FROM page WHERE book_id = :b AND file_page = :p", {"b": book["id"], "p": page})
    if row is None or not row["image_path"]:
        raise ToolError(f"There is no image of page {page} of {book['file_name']}.")
    try:
        path = storage.resolve_under(get_settings().page_images_dir, row["image_path"])
    except ValueError as exc:
        raise ToolError("That page image cannot be opened.") from exc
    if not path.exists():
        raise ToolError("That page image is not on the server.")
    import pymupdf

    pix = pymupdf.Pixmap(str(path))
    while max(pix.width, pix.height) > 1800:
        pix.shrink(1)                                     # halves each side: a page at 300 dpi becomes about 150 dpi
    png = pix.tobytes("png")
    return {"file": book["file_name"], "file_page": page, "link": page_link(cid, book["id"], page),
            "_images": [{"data": base64.b64encode(png).decode(), "mimeType": "image/png"}]}


def t_search(conn: Connection, user: User, a: dict[str, Any]) -> dict[str, Any]:
    cid = resolve_case(conn, user, a.get("case"))
    q = str(a.get("query") or "").strip()
    if len(q) < 2:
        raise ToolError("Give a query of at least two characters.")
    mode = str(a["mode"]) if a.get("mode") in ("hybrid", "exact", "semantic") else "hybrid"
    filters: dict[str, Any] = {"book_id": None, "charge_sheet_id": None, "segment_code": (a.get("code") or None)}
    if a.get("file"):
        filters["book_id"] = resolve_book(conn, cid, a.get("file"))["id"]
    found = retrieval.search(conn, cid, q[:500], mode, filters)
    hits = found.get("hits") if isinstance(found, dict) else None
    if isinstance(hits, list):
        for h in hits:
            if isinstance(h.get("text"), str):
                h["text"] = h["text"][:1500]
    return add_links(cid, found)


def t_list_tables(conn: Connection, user: User, a: dict[str, Any]) -> dict[str, Any]:
    cid = resolve_case(conn, user, a.get("case"))
    counts = routes_review.fact_counts(cid, user=user, conn=conn)
    fields = {t["table"]: [f["name"] for f in t["fields"]] for t in routes_review.fact_tables(user, conn=conn)}
    for c in counts:
        c["fields"] = fields.get(c["table"], [])
    return {"tables": counts, "other_lists": ["seizure register (alip_get_seizure_register)", "supplied documents (alip_get_supplied_documents)",
                                              "reconciliation / not supplied (alip_get_reconciliation)", "people (alip_get_people)",
                                              "police index (alip_get_police_index)", "status board (alip_get_status_board)"]}


def t_query_table(conn: Connection, user: User, a: dict[str, Any]) -> dict[str, Any]:
    cid = resolve_case(conn, user, a.get("case"))
    table = str(a.get("table") or "").strip()
    if table not in EXTRACTION_TABLES:
        raise ToolError("Unknown table. Tables: " + ", ".join(EXTRACTION_TABLES))
    data = routes_review.facts(cid, table, user=user, conn=conn)
    for r in data:
        for k in ("embedding",):
            r.pop(k, None)
    data = _contains(data, a.get("contains"))
    part, meta = _window(data, a, 150)
    return _fit(add_links(cid, {"table": table, "part_of_charge_sheet": routes_review.PART_OF_TABLE.get(table), "rows": part, "part": meta,
                                "note": "Rows were filled by the machine from the pages (created_by); confirmed_by names a person who checked it. "
                                        "value_as_written / evidence words are the proof: open the link before relying on a row."}), "rows")


def t_seizure_register(conn: Connection, user: User, a: dict[str, Any]) -> dict[str, Any]:
    cid = resolve_case(conn, user, a.get("case"))
    memos = routes_evidence.seizures(cid, user=user, conn=conn)
    memo_no = str(a.get("memo_no") or "").strip()
    if memo_no:
        memos = [m for m in memos if str(m.get("memo_no") or "").strip().lower() == memo_no.lower()]
    memos = _contains(memos, a.get("contains"))
    part, meta = _window(memos, a, 15)
    return _fit(add_links(cid, {"memos": part, "part": meta,
                                "note": "Each memo with its articles exactly as written, with file and page."}), "memos")


def t_reconciliation(conn: Connection, user: User, a: dict[str, Any]) -> dict[str, Any]:
    cid = resolve_case(conn, user, a.get("case"))
    data = routes_evidence.reconciliation(cid, user=user, conn=conn)
    pos = (a.get("position") or "").strip().lower()
    memos = data.get("memos") or []
    for m in memos:
        if pos:
            m["items"] = [i for i in m["items"] if pos in str(i.get("position") or "").lower() or pos in str(i.get("supply_position") or "").lower()]
        m.pop("evidence_text", None)
    if pos:
        memos = [m for m in memos if m["items"]]
    memos = _contains(memos, a.get("contains"))
    part, meta = _window(memos, a, 12)
    out = {k: v for k, v in data.items() if k != "memos"}
    out.update({"memos": part, "part": meta,
                "how_to_read": "Each memo with its articles; for each article: position (in the charge sheet / handed over later / "
                               "likely, to be confirmed / not supplied), the file and page where the article is written (listed_file, "
                               "listed_page) and refs = where the paper itself was found."})
    return _fit(add_links(cid, out), "memos")


def t_supplied(conn: Connection, user: User, a: dict[str, Any]) -> dict[str, Any]:
    cid = resolve_case(conn, user, a.get("case"))
    data = routes_evidence.documents_vs_seizure(cid, user=user, conn=conn)
    docs = data.get("documents") or []
    if a.get("only_handed_over_later"):
        docs = [d for d in docs if d.get("handed_over_later")]
    docs = _contains(docs, a.get("contains"))
    part, meta = _window(docs, a, 120)
    return _fit(add_links(cid, {"documents": part, "part": meta, "totals": data.get("totals"), "note": data.get("note"),
                                "about": "Every paper supplied: those filed in the charge sheet bundle (M12, M13, M28) and those handed over "
                                         "later in a supplementary upload (M33), each with the seizure memo article it matches, if any."}), "documents")


def t_people(conn: Connection, user: User, a: dict[str, Any]) -> dict[str, Any]:
    cid = resolve_case(conn, user, a.get("case"))
    data = routes_evidence.people(cid, user=user, conn=conn)
    people = data["people"]
    if a.get("name"):
        people = _contains(people, a.get("name"))
    for p in people:
        p["variants"] = p["variants"][:40]
    part, meta = _window(people, a, 120)
    return _fit(add_links(cid, {"people": part, "part": meta, "may_be_same": data["may_be_same"][:100],
                                "note": "One row per person; every way the papers write the name, with file and page."}), "people")


def t_police_index(conn: Connection, user: User, a: dict[str, Any]) -> dict[str, Any]:
    cid = resolve_case(conn, user, a.get("case"))
    data = routes_cases.case_index(cid, user=user, conn=conn)
    items = _contains(data.pop("items"), a.get("contains"))
    data.pop("index_pages", None)
    part, meta = _window(items, a, 120)
    return _fit(add_links(cid, {**data, "items": part, "part": meta}), "items")


def t_status_board(conn: Connection, user: User, a: dict[str, Any]) -> dict[str, Any]:
    cid = resolve_case(conn, user, a.get("case"))
    return add_links(cid, routes_review.status_board(cid, user=user, conn=conn))


def t_issues(conn: Connection, user: User, a: dict[str, Any]) -> dict[str, Any]:
    cid = resolve_case(conn, user, a.get("case"))
    status = str(a["status"]) if a.get("status") in ("open", "resolved", "rejected", "all") else "open"
    data = routes_review.issues(cid, status=status, kind=a.get("kind") or None, book_id=None, limit=2000, user=user, conn=conn)
    items = data.pop("items")
    part, meta = _window(items, a, 150)
    return _fit(add_links(cid, {**data, "items": part, "part": meta}), "items")


def t_completeness(conn: Connection, user: User, a: dict[str, Any]) -> dict[str, Any]:
    cid = resolve_case(conn, user, a.get("case"))
    data = routes_cases.case_completeness(cid, user=user, conn=conn)
    text_ = dumps(data)
    if len(text_) > MAX_TEXT:
        return {"truncated": True, "summary": {k: v for k, v in data.items() if not isinstance(v, list)},
                "note": "The full ledger is long; ask for one file's page ledger with alip_read_pages, or the lists one by one."}
    return add_links(cid, data)


def t_lookup_law(conn: Connection, user: User, a: dict[str, Any]) -> dict[str, Any]:
    q = str(a.get("query") or "").strip().lower()
    secs = rows(conn, "SELECT * FROM statute_section ORDER BY act, id")
    if q:
        secs = [s for s in secs if q in dumps(s).lower()]
    return {"sections": secs[:200], "note": "A working table from the architecture document; rows with verified = false must be "
                                            "written with [verify]. Never cite a judgment from memory: [authority to be verified]."}


def t_entities(conn: Connection, user: User, a: dict[str, Any]) -> dict[str, Any]:
    cid = resolve_case(conn, user, a.get("case"))
    fn = getattr(routes_evidence, "entities", None)
    if fn is None:
        raise ToolError("The list of places, banks and organisations is not available on this server yet.")
    data = fn(cid, user=user, conn=conn)
    return _fit(add_links(cid, data if isinstance(data, dict) else {"entities": data}), "entities")


_CASE = {"case": {"type": ["string", "integer"], "description": "The case: its number (e.g. 1) or label (e.g. \"Nagpur\"). From alip_list_cases."}}
_FILE = {"file": {"type": ["string", "integer"], "description": "The file: its number (book id) or name, from alip_case_overview."}}
_PAGING = {"offset": {"type": "integer", "minimum": 0}, "limit": {"type": "integer", "minimum": 1, "maximum": 1000},
           "contains": {"type": "string", "description": "Keep only rows containing these words (case-insensitive)."}}


def _schema(props: dict[str, Any], required: list[str] | None = None) -> dict[str, Any]:
    return {"type": "object", "properties": props, "required": required or [], "additionalProperties": False}


TOOLS: list[dict[str, Any]] = [
    {"name": "alip_list_cases", "title": "Cases", "_group": "Start here", "_fn": t_list_cases, "inputSchema": _schema({}),
     "description": "The cases you can open in ALIP v3, with how many files and pages each holds. Start here."},
    {"name": "alip_case_overview", "title": "What this case holds", "_group": "Start here", "_fn": t_case_overview, "inputSchema": _schema(_CASE),
     "description": "Everything ALIP v3 holds for one case: every uploaded file (charge sheet files and supplementary 'additional documents' "
                    "files with the date received), the reports, how many papers of each kind each file contains, the tables filled "
                    "and their row counts, seizure memos and articles, supplied items, the tally, people, open issues and running jobs. "
                    "Use it to answer 'what data / which documents do I have'."},
    {"name": "alip_list_documents", "title": "Papers in the files", "_group": "Papers", "_fn": t_list_documents,
     "inputSchema": _schema({**_CASE, **_FILE, "code": {"type": "string", "description": "Only papers of this segment code, e.g. M14 (statements), M23 (panchnamas), M33 (documents handed over later)."},
                             **_PAGING}),
     "description": "Every paper of every file of the case, in order: its kind (segment code and name), file, first and last page, the report it "
                    "belongs to, and its first words. The way to know which documents exist and where."},
    {"name": "alip_read_pages", "title": "Read pages", "_group": "Papers", "_fn": t_read_pages,
     "inputSchema": _schema({**_CASE, **_FILE, "start_page": {"type": "integer", "minimum": 1}, "end_page": {"type": "integer", "minimum": 1},
                             "max_chars": {"type": "integer", "minimum": 1000, "maximum": PAGE_TEXT_MAX}}, ["file", "start_page"]),
     "description": "The text of pages of one file, word for word as read (file page numbers), with the label of each page and a link. "
                    "Long ranges come in parts: follow next_start_page until has_more is false."},
    {"name": "alip_view_page_image", "title": "Page image", "_group": "Papers", "_fn": t_view_page_image,
     "inputSchema": _schema({**_CASE, **_FILE, "page": {"type": "integer", "minimum": 1}}, ["file", "page"]),
     "description": "The scan of one page as an image, to check a hard-to-read page, a signature, a stamp or handwriting."},
    {"name": "alip_search", "title": "Search the record", "_group": "Papers", "_fn": t_search,
     "inputSchema": _schema({**_CASE, "query": {"type": "string"}, "mode": {"type": "string", "enum": ["hybrid", "exact", "semantic"]},
                             **_FILE, "code": {"type": "string", "description": "Only papers of this segment code."}}, ["query"]),
     "description": "Search the pages of a case by meaning and by exact words (hybrid), or exact words only, or meaning only. Each hit has "
                    "its file and page. Names are spelt many ways: search more than one spelling."},
    {"name": "alip_list_tables", "title": "Tables of the 23 parts", "_group": "Tables", "_fn": t_list_tables, "inputSchema": _schema(_CASE),
     "description": "The tables filled from the charge sheet (accused, witnesses, statements, panchnamas, offences, custody, medical, ...) "
                    "with their row counts and fields."},
    {"name": "alip_query_table", "title": "Read a table", "_group": "Tables", "_fn": t_query_table,
     "inputSchema": _schema({**_CASE, "table": {"type": "string", "enum": EXTRACTION_TABLES}, **_PAGING}, ["table"]),
     "description": "The rows of one table, each with its file, page and the exact words it was read from. Filter with `contains`."},
    {"name": "alip_get_seizure_register", "title": "Seizure register", "_group": "Seizures and supply", "_fn": t_seizure_register,
     "inputSchema": _schema({**_CASE, "memo_no": {"type": "string"}, **_PAGING}),
     "description": "The seizure memos (panchnamas) read from the charge sheet, memo by memo, each article as written, with file and page."},
    {"name": "alip_get_reconciliation", "title": "Seized vs supplied", "_group": "Seizures and supply", "_fn": t_reconciliation,
     "inputSchema": _schema({**_CASE, "position": {"type": "string", "description": "e.g. 'not supplied', 'handed over later', 'in the charge sheet'"}, **_PAGING}),
     "description": "For every seized article: is it in the charge sheet, handed over later (M33), or not supplied, with both pages "
                    "(where the article is written and where the paper is); and a summary per memo."},
    {"name": "alip_get_supplied_documents", "title": "Supplied documents", "_group": "Seizures and supply", "_fn": t_supplied,
     "inputSchema": _schema({**_CASE, "only_handed_over_later": {"type": "boolean"}, **_PAGING}),
     "description": "Every document the police supplied: in the charge sheet bundle, and in each supplementary upload (the additional "
                    "documents, M33) with its kind, original/xerox, pages, and the seizure memo article it is listed in, if any."},
    {"name": "alip_get_people", "title": "People", "_group": "People", "_fn": t_people,
     "inputSchema": _schema({**_CASE, "name": {"type": "string"}, **_PAGING}),
     "description": "Every person of the case (accused, witnesses, panchas, makers of statements, persons named) with every spelling the "
                    "papers use, each with file and page; and names that may be one person."},
    {"name": "alip_get_entities", "title": "Places, banks, organisations", "_group": "People", "_fn": t_entities, "inputSchema": _schema(_CASE),
     "description": "Places, banks, companies, police stations and offices named in the case, grouped across spellings."},
    {"name": "alip_get_police_index", "title": "Police index", "_group": "Checks", "_fn": t_police_index, "inputSchema": _schema({**_CASE, **_PAGING}),
     "description": "The charge sheet's own index (list of documents) row by row, and where each listed paper was found among the files."},
    {"name": "alip_get_status_board", "title": "Status board", "_group": "Checks", "_fn": t_status_board, "inputSchema": _schema(_CASE),
     "description": "For each report and each required part (M01-M33): present, partial, missing, not applicable ..., with the pages."},
    {"name": "alip_get_issues", "title": "Issues", "_group": "Checks", "_fn": t_issues,
     "inputSchema": _schema({**_CASE, "status": {"type": "string", "enum": ["open", "resolved", "rejected", "all"]}, "kind": {"type": "string"}, **_PAGING}),
     "description": "What the checks found: unreadable digits, gaps, conflicting identifiers, doubtful labels, with file and page."},
    {"name": "alip_get_completeness", "title": "Reading coverage", "_group": "Checks", "_fn": t_completeness, "inputSchema": _schema(_CASE),
     "description": "What was read and labelled in every file and exactly what was not (pages without text or label, papers not read). "
                    "Check it before saying the record is silent."},
    {"name": "alip_lookup_law", "title": "Law table", "_group": "Law", "_fn": t_lookup_law,
     "inputSchema": _schema({"query": {"type": "string", "description": "A section, an Act or words, e.g. '420', 'cheating', 'BNSS'."}}),
     "description": "The working table of sections IPC/BNS, CrPC/BNSS, Evidence Act/BSA with their mapping. Verify before citing."},
]
HANDLERS: dict[str, Callable[[Connection, User, dict[str, Any]], dict[str, Any]]] = {t["name"]: t["_fn"] for t in TOOLS}


def call(name: str, args: dict[str, Any] | None, user: User) -> dict[str, Any]:
    """{"text", "data", "images"}. Raises ToolError for what the caller can correct."""
    if name not in HANDLERS:
        raise ToolError(f"There is no tool called {name}.")
    args = dict(args or {})
    props = next(t for t in TOOLS if t["name"] == name)["inputSchema"]["properties"]
    unknown = [k for k in args if k not in props]
    for k in unknown:
        args.pop(k)
    with _read_only() as conn:
        try:
            data = HANDLERS[name](conn, user, args)
        except deps.HTTPException as exc:                   # a route's own 404 / 403
            raise ToolError("That is not in the cases you can open." if exc.status_code == 404 else str(exc.detail)) from exc
        except Refused as exc:
            raise ToolError(exc.reason) from exc
    images = data.pop("_images", None) or []
    body = dumps(data)
    if len(body) > MAX_TEXT + 20_000:
        body = body[:MAX_TEXT] + "… [cut: ask for the next part with offset or a narrower filter]"
    return {"text": body, "data": data, "images": images}
