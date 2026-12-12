"""Every value read from the papers is read once more, and put right by itself (decision D-55, the user's instruction of
12 December 2026: "apply opus high to verify after completion of all the queue of the chargesheet ... if wrong in the data
it should be corrected like duplicate entries and wrong entries ... automatically ... check in small points like 5 to 10
entries at a time and keep remembering the previous data ... so that all the data should be 100 % accurate").

When every file of an upload has been read to the end, Claude (Opus, high effort) reads the values again, a few at a time
(`verify_rows_per_reading`, 8), each time with:
  * the pages those values were read from, whole, with their file page markers;
  * the values themselves, every field;
  * the WHOLE list of that part for the case (one short line per value), so that a value read twice is seen wherever its
    twin stands, and the list of the people of the case. This list is the same for every reading of a part: it is sent
    first and kept in the prompt cache, read at a tenth of the price. That is how "remembering the previous data" is done
    without one endless conversation: every reading sees all the values, not only those that came before it.

For each value it says: correct; fix (a field is wrong or missing: the right value, the page and the exact words);
duplicate (the same entry read twice: which one it doubles); or wrong (no such entry: a panch taken for an article, a
mention of an earlier arrest taken for an arrest, a page of another paper).

Exact rules decide what is applied; the model only proposes:
  * a fix counts only when its words are on the cited page, the page was among those sent, and the value is in the words
    (a date or a number as such); only fields of the part are changed, never the page, the quote or who read it;
  * a duplicate counts only when the twin is a live value of the same part, case and charge sheet and, for an accused or a
    witness, of the same list number; the first value stays, everything that rested on the twin moves to it;
  * a value of the form's own list of accused or witnesses is never called wrong by the model: it may only be fixed;
  * a reading that calls more than half of its values duplicate or wrong is not applied at all: a person is told;
  * a value a person entered or confirmed is never read again and never changed.
Every verdict is kept (table `verification`) with the value as it was, so that any change can be undone.
"""

from __future__ import annotations

import json
import logging
import re
from collections import defaultdict
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import Connection
from sqlalchemy.exc import DBAPIError

from app import llm
from app.config import get_settings
from app.db.session import execute, one, rows, unit_of_work
from app.domain.text import ascii_digits, norm_for_compare
from app.domain.values import find_dates, read_number
from app.pipeline import progress
from app.pipeline.common import page_texts, raise_issue

log = logging.getLogger("alip.verify")

# the parts that are read again, with the fields that name a value in the short list of the whole part
PARTS: dict[str, tuple[str, ...]] = {
    "charge_sheet_accused": ("list", "no_in_sheet", "name", "reason"),
    "charge_sheet_witness": ("lw_no", "name", "role", "address_or_post"),
    "statement": ("kind", "maker", "recorded_on", "recorded_by"),
    "custody_event": ("event", "person_name", "event_date", "event_date_time_as_written"),
    "complainant": ("person_name", "capacity", "organisation"),
    "panchnama": ("kind", "memo_date", "place", "source_person"),
    "panch": ("name", "address"),
    "medical_examination": ("doc_kind", "person_name", "examined_on"),
    "charge_sheet_offence": ("act", "section"),
    "fir_section": ("act", "section"),
    "charge_sheet_property": ("item",),
    "fact_event": ("event_date", "actor", "act", "amount"),
    "annexure_document": ("doc_type", "title", "doc_date", "amount"),
    "expert_report": ("report_kind", "report_date", "report_no"),
    "expert_report_item": ("item",),
    "case_diary_entry": ("diary_no", "entry_date"),
    "custody_movement": ("receipt_no", "receipt_date", "article"),
    "identification_parade": ("parade_date",),
    "electronic_certificate": ("record", "cert_date"),
    "sanction": ("sanction_date",),
}
PROOF = {"id", "case_id", "charge_sheet_id", "span_id", "book_id", "page_ref", "region", "value_as_written", "value_normalised", "confidence", "created_by",
         "confirmed_by", "confirmed_at", "superseded_by", "created_at", "person_id", "maker_person_id", "embedding", "full_text"}
FORM_LISTS = {"charge_sheet_accused", "charge_sheet_witness"}           # the form's own lists: fixed, never thrown out by the model
ONE_OF = {"list", "event", "kind", "doc_kind", "report_kind", "act", "added_or_dropped", "is_not_stated", "in_fir", "mentioned_only", "found", "is_request_only"}
NUMBER_OF_LIST = {"charge_sheet_accused": "no_in_sheet", "charge_sheet_witness": "lw_no"}
PAGES_AROUND = 1                                                        # the page before and after the values, within their paper
MAX_PAGES = 10

RULES = """You check values that a machine read from the papers of one Indian criminal case. You are given, for one part of
the charge sheet: the list of ALL its values in the case (one short line each), the people of the case, then a few values
in full with the pages they were read from. Check ONLY the values given in full.

For each value given in full, say exactly one of:
- correct: every field agrees with the page.
- fix: a field is wrong or empty though the page gives it. For each such field give the right value, the FILE page and the
  exact words of that page it is read from (copied character for character, at most 200 characters). Fix only what the
  page says; never guess, never complete, never correct the spelling of a name: give the name as that page writes it.
  Dates as written, day first. A list (SENT_UP / NOT_SENT_UP), an event or a kind: one of the values the field allows.
- duplicate: the SAME entry read twice from the SAME paper (the same witness of the same list, the same statement, the
  same order). Give the id of the value it doubles (from the full list). The same person named in two different lists or
  papers is NOT a duplicate.
- wrong: there is no such entry on the page: a panch witness taken for an article, a mention of an earlier arrest taken for
  an arrest, the bank or an officer taken for the complainant, words of another paper. Say why.
Give a one-line reason for every verdict except correct. When in doubt, say correct: a value is changed only on proof.

What a part holds:
- accused: each accused of the charge sheet FORM's accused column once; SENT_UP only for those this charge sheet sends for trial.
- witnesses: each line of the form's list of witnesses, with its number as written.
- statements: one per statement, the person who made it, its date and the officer who recorded it.
- arrest and custody: only what the paper itself records or asks for, about the accused it names.
- complainant: the one person who lodged the complaint.
- panchnamas: one per panchnama; panch: its witnesses.
The fields of a value are given as name: value. Field names in a fix must be those of the value."""

SCHEMA: dict[str, Any] = {
    "type": "object", "additionalProperties": False, "required": ["values"],
    "properties": {"values": {"type": "array", "items": {
        "type": "object", "additionalProperties": False, "required": ["id", "verdict", "duplicate_of", "reason", "fixes"],
        "properties": {
            "id": {"type": "integer"}, "verdict": {"type": "string", "enum": ["correct", "fix", "duplicate", "wrong"]},
            "duplicate_of": {"type": "integer"}, "reason": {"type": "string"},
            "fixes": {"type": "array", "items": {"type": "object", "additionalProperties": False, "required": ["field", "value", "page", "quote"],
                                                 "properties": {"field": {"type": "string"}, "value": {"type": "string"}, "page": {"type": "integer"}, "quote": {"type": "string"}}}}}}}},
}


# --------------------------------------------------------------------------- what is read
def _columns(conn: Connection, table: str) -> dict[str, str]:
    return {r["column_name"]: r["data_type"] for r in rows(conn, "SELECT column_name, data_type FROM information_schema.columns WHERE table_schema = 'alip' AND table_name = :t",
                                                         {"t": table})}


def _short(v: Any, n: int = 70) -> str:
    s = re.sub(r"\s+", " ", str(v)).strip()
    return s if len(s) <= n else s[:n].rstrip() + "…"


def line_of(table: str, r: dict[str, Any], labels: dict[int, str], files: dict[int, str]) -> str:
    """One short line for the list of the whole part. Pure."""
    keys = "; ".join(f"{k}: {_short(r[k])}" for k in PARTS[table] if r.get(k) not in (None, ""))
    return f"id {r['id']} | {labels.get(r['charge_sheet_id'] or 0, 'no charge sheet')} | {files.get(r['book_id'], '?')} p. {r['page_ref']} | {keys}"


def full_of(table: str, r: dict[str, Any]) -> str:
    """Every field of one value, for its reading. Pure."""
    fields = {k: (str(v) if isinstance(v, (date, Decimal)) else v) for k, v in r.items() if k not in PROOF and not k.endswith("_id") and v not in (None, "")}
    return json.dumps({"id": r["id"], "file_page": r["page_ref"], "as_written_on_the_page": _short(r["value_as_written"], 400), "fields": fields}, ensure_ascii=False, default=str)


def to_check(conn: Connection, case_id: int, table: str, books: list[int] | None) -> list[dict[str, Any]]:
    """The live values of a part a machine read and no person confirmed, in the files asked for, not yet read again."""
    return rows(conn, f"""SELECT t.* FROM {table} t WHERE t.case_id = :c AND t.superseded_by IS NULL AND t.confirmed_by IS NULL
                           AND t.created_by ~ '^(rule|llm|system):' AND (CAST(:b AS int[]) IS NULL OR t.book_id = ANY(:b))
                           AND NOT EXISTS (SELECT 1 FROM verification v WHERE v.table_name = :t AND v.row_id = t.id AND v.verdict IN ('correct', 'fixed') AND v.undone_at IS NULL
                                           AND v.seen = md5(CAST(t AS text)))                       -- a value changed since it was read again is read again
                         ORDER BY t.book_id, t.span_id, t.page_ref, t.id""", {"c": case_id, "b": books, "t": table})


def own_pages(r: dict[str, Any], span: dict[str, Any] | None, n_pages: int) -> set[int]:
    """The pages one value is read against: its own, with the page before and after inside its paper. Pure."""
    lo, hi = (span["start_page"], span["end_page"]) if span else (1, n_pages)
    return {p for p in range(r["page_ref"] - PAGES_AROUND, r["page_ref"] + PAGES_AROUND + 1) if lo <= p <= hi and 1 <= p <= n_pages}


def readings(found: list[dict[str, Any]], size: int, pages_of: Any = None, max_pages: int = 12) -> list[list[dict[str, Any]]]:
    """The values in groups of at most `size`, in the order of the file, the values of neighbouring papers of one file sharing a
    reading as long as their pages together stay within `max_pages` (the cost of a reading is its pages). Pure."""
    out: list[list[dict[str, Any]]] = []
    group: list[dict[str, Any]] = []
    pages: set[int] = set()
    for r in sorted(found, key=lambda x: (x["book_id"], x["page_ref"], x["id"])):
        mine = pages_of(r) if pages_of else {r["page_ref"]}
        if group and (len(group) >= size or r["book_id"] != group[0]["book_id"] or len(pages | mine) > max_pages):
            out.append(group)
            group, pages = [], set()
        group.append(r)
        pages |= mine
    return out + ([group] if group else [])


# --------------------------------------------------------------------------- the checks (pure)
def _flat(s: str) -> str:
    return re.sub(r"[^0-9a-z]", "", norm_for_compare(ascii_digits(s)))


def proved(field: str, kind: str, value: str, quote: str, page_text: str) -> tuple[bool, Any]:
    """(the fix stands, the value in the column's type). The words are on the page and the value is in the words. Pure."""
    from app.pipeline.s8b_llm import quote_on_page

    v = value.strip()
    if not v or not quote_on_page(quote, page_text):
        return False, None
    if kind == "date":
        found = [d.value for d in find_dates(quote)]
        got = find_dates(v)
        return (bool(got) and got[0].value in found), (got[0].value if got else None)
    if kind in ("numeric", "integer"):
        n = read_number(v)
        if n is None or _flat(str(n).split(".")[0]) not in _flat(quote):
            return False, None
        return True, int(n) if kind == "integer" else n
    if kind == "boolean":
        return v.lower() in ("true", "false", "yes", "no"), v.lower() in ("true", "yes")
    if field in ONE_OF:
        return True, v
    return (bool(_flat(v)) and _flat(v) in _flat(quote)), v


def may_be_twin(table: str, a: dict[str, Any], b: dict[str, Any]) -> bool:
    """Can b be the same entry as a, read twice? Same case and charge sheet, same file, and for a list the same number. Pure."""
    if a["id"] == b["id"] or a["case_id"] != b["case_id"] or a["charge_sheet_id"] != b["charge_sheet_id"] or a["book_id"] != b["book_id"]:
        return False
    no = NUMBER_OF_LIST.get(table)
    return not (no and a.get(no) and b.get(no) and re.sub(r"\D", "", str(a[no])) != re.sub(r"\D", "", str(b[no])))


# --------------------------------------------------------------------------- the run
def start(conn: Connection, case_id: int, by: str, scope: str = "new", just_read: int | None = None) -> int | None:
    """Queue one run. 'new': the values of the files read since the last run (what an upload queues by itself); 'all': every
    value of the case not yet read again (a person's button). `just_read`: the file whose reading ends now (its job is not
    finished yet). Returns the run id, or None when nothing is left to read."""
    if scope == "new":
        last = one(conn, "SELECT max(created_at) AS t FROM verify_run WHERE case_id = :c AND status <> 'failed'", {"c": case_id})
        books = [r["book_id"] for r in rows(conn, """SELECT DISTINCT j.book_id FROM job j JOIN book b ON b.id = j.book_id WHERE j.case_id = :c AND b.kind = 'chargesheet'
                                                     AND j.kind = 'pipeline' AND j.payload ->> 'phase' = '2' AND j.status IN ('done', 'waiting_review')
                                                     AND (CAST(:t AS timestamptz) IS NULL OR j.finished_at > :t)""", {"c": case_id, "t": last["t"] if last else None})]
        books = sorted(set(books) | ({just_read} if just_read else set()))
        if not books:
            return None
    else:
        books = []
    run = one(conn, "INSERT INTO verify_run (case_id, scope, books, started_by) VALUES (:c, :s, :b, :by) RETURNING id", {"c": case_id, "s": scope, "b": books, "by": by})
    assert run is not None
    from app.pipeline.runner import enqueue

    job = enqueue(conn, kind="verify", case_id=case_id, created_by=by if not by.startswith(("system:", "rule:", "llm:")) else "system", payload={"run_id": int(run["id"])})
    execute(conn, "UPDATE job SET max_attempts = 1 WHERE id = :j", {"j": job})
    execute(conn, "UPDATE verify_run SET job_id = :j WHERE id = :r", {"j": job, "r": run["id"]})
    return int(run["id"])


def run(run_id: int, job_id: int | None = None) -> dict[str, Any]:
    s = get_settings()
    with unit_of_work("system:verify") as conn:
        r = one(conn, "SELECT * FROM verify_run WHERE id = :r", {"r": run_id})
        assert r is not None
        execute(conn, "UPDATE verify_run SET status = 'running', model = :m WHERE id = :r", {"m": llm.model_name(), "r": run_id})
        case_id, books = r["case_id"], (r["books"] or None)
        files = {b["id"]: b["file_name"] for b in rows(conn, "SELECT id, file_name FROM book WHERE case_id = :c", {"c": case_id})}
        counts = {b["id"]: int(b["page_count"]) for b in rows(conn, "SELECT id, page_count FROM book WHERE case_id = :c", {"c": case_id})}
        labels = {x["id"]: x["label"] for x in rows(conn, "SELECT cs.id, cs.label FROM charge_sheet cs JOIN fir f ON f.id = cs.fir_id WHERE f.case_id = :c", {"c": case_id})}
        people = "; ".join(p["canonical_name"] for p in rows(conn, "SELECT canonical_name FROM person WHERE case_id = :c ORDER BY canonical_name", {"c": case_id}))
        spans = {x["id"]: x for x in rows(conn, "SELECT id, code, start_page, end_page FROM segment_span WHERE book_id IN (SELECT id FROM book WHERE case_id = :c)", {"c": case_id})}
        texts = {b: {fp: t["text"] or "" for fp, t in page_texts(conn, b).items()} for b in files}
        work: list[dict[str, Any]] = []
        for table in PARTS:
            if not one(conn, "SELECT 1 AS x FROM information_schema.tables WHERE table_schema = 'alip' AND table_name = :t", {"t": table}):
                continue
            found = to_check(conn, case_id, table, books)
            if not found:
                continue
            everything = rows(conn, f"SELECT * FROM {table} WHERE case_id = :c AND superseded_by IS NULL ORDER BY book_id, page_ref, id", {"c": case_id})
            stable = (f"{RULES}\n\nTHE PART: {table}\nALL ITS VALUES IN THE CASE ({len(everything)}):\n" + "\n".join(line_of(table, x, labels, files) for x in everything)
                      + f"\n\nTHE PEOPLE OF THE CASE: {people}")
            def pages_of(r: dict[str, Any]) -> set[int]:
                return own_pages(r, spans.get(r["span_id"]), counts.get(r["book_id"], 0))

            for group in readings(found, max(1, s.verify_rows_per_reading), pages_of, s.verify_pages_per_reading):
                book = group[0]["book_id"]
                want = sorted(set().union(*(pages_of(x) for x in group)))
                block = llm.papers_block([(p, texts[book].get(p, "")) for p in want])
                content = [{"type": "text", "text": f"THE VALUES TO CHECK (file {files.get(book)}):\n" + "\n".join(full_of(table, x) for x in group)}, {"type": "text", "text": block}]
                work.append({"table": table, "group": group, "book": book, "pages": want,
                             "call": {"content": content, "schema": SCHEMA, "effort": s.llm_effort_verify, "max_tokens": 32000, "stable": stable}})
    progress.begin(job_id or 0, "verify")
    answers = llm.complete_many([w["call"] for w in work], on_wait=lambda d, t: progress.tick(d, t, "readings")) if work else []
    stats: dict[str, Any] = defaultdict(int)
    stats["readings"] = len(work)
    with unit_of_work("system:verify") as conn:
        for w, res in zip(work, answers, strict=True):
            execute(conn, """INSERT INTO llm_call (case_id, book_id, purpose, model, input_tokens, output_tokens, stop_reason, rows_returned, error, cache_read_tokens, cache_write_tokens)
                             VALUES (:c, :b, 'verify', :m, :i, :o, :st, :r, :e, :cr, :cw)""",
                    {"c": case_id, "b": w["book"], "m": res.model, "i": res.input_tokens, "o": res.output_tokens, "st": res.stop_reason, "r": len((res.data or {}).get("values", [])),
                     "e": res.error, "cr": res.cache_read_tokens, "cw": res.cache_write_tokens})
            if res.data is None:
                stats["readings_failed"] += 1
                continue
            apply(conn, run_id, case_id, w["table"], w["group"], {p: texts[w["book"]].get(p, "") for p in w["pages"]}, res.data.get("values", []), res.model, stats)
        if stats["fixed"] or stats["duplicate"] or stats["wrong"]:
            from app.pipeline import s7_segments, s9c_people, s9d_entities

            s9c_people.run(conn, case_id)
            s9d_entities.run(conn, case_id)
            s7_segments.suggest_statuses(conn, case_id)
        execute(conn, "UPDATE verify_run SET status = 'done', finished_at = now(), stats = CAST(:s AS jsonb) WHERE id = :r", {"s": json.dumps(dict(stats)), "r": run_id})
    return dict(stats)


def mark_failed(run_id: int, error: str) -> None:
    with unit_of_work("system:verify") as conn:
        execute(conn, "UPDATE verify_run SET status = 'failed', finished_at = now(), stats = stats || CAST(:s AS jsonb) WHERE id = :r",
                {"s": json.dumps({"error": error[:500]}), "r": run_id})


# --------------------------------------------------------------------------- applying a reading
def _children(conn: Connection, table: str) -> list[tuple[str, str]]:
    return [(r["t"], r["col"]) for r in rows(conn, """SELECT c.conrelid::regclass::text AS t, a.attname AS col FROM pg_constraint c
                                                     JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = c.conkey[1]
                                                     WHERE c.contype = 'f' AND c.confrelid = CAST(:t AS regclass) AND c.conrelid <> c.confrelid""", {"t": f"alip.{table}"})]


def _record(conn: Connection, run_id: int, case_id: int, table: str, row_id: int, verdict: str, model: str, **more: Any) -> None:
    execute(conn, f"""INSERT INTO verification (run_id, case_id, table_name, row_id, verdict, reason, duplicate_of, before, after, proof, model, seen)
                     VALUES (:r, :c, :t, :i, :v, :why, :dup, CAST(:b AS jsonb), CAST(:a AS jsonb), CAST(:p AS jsonb), :m,
                             (SELECT md5(CAST(x AS text)) FROM {table} x WHERE x.id = :i))""",
            {"r": run_id, "c": case_id, "t": table, "i": row_id, "v": verdict, "why": (more.get("reason") or "")[:600] or None, "dup": more.get("duplicate_of"),
             "b": json.dumps(more.get("before"), default=str, ensure_ascii=False) if more.get("before") is not None else None,
             "a": json.dumps(more.get("after"), default=str, ensure_ascii=False) if more.get("after") is not None else None,
             "p": json.dumps(more.get("proof") or [], ensure_ascii=False), "m": model})


def _with_children(conn: Connection, table: str, row: dict[str, Any]) -> dict[str, Any]:
    kids = {f"{t}.{col}": rows(conn, f"SELECT * FROM {t} WHERE {col} = :i", {"i": row["id"]}) for t, col in _children(conn, table)}
    return {"row": row, "children": {k: v for k, v in kids.items() if v}}


def apply(conn: Connection, run_id: int, case_id: int, table: str, group: list[dict[str, Any]], pages: dict[int, str], said: list[dict[str, Any]], model: str,
          stats: dict[str, Any]) -> None:
    """What one reading says, after the exact checks. Only the values of the group can be touched."""
    mine = {r["id"]: r for r in group}
    said = [v for v in said if v["id"] in mine]
    harsh = [v for v in said if v["verdict"] in ("duplicate", "wrong")]
    if len(group) >= 2 and len(harsh) * 2 > len(group):
        raise_issue(conn, kind="verification_doubt", severity="high", case_id=case_id, book_id=group[0]["book_id"],
                    description=f"The check read {len(group)} values of {table} on file page(s) {sorted({r['page_ref'] for r in group})} and called {len(harsh)} of them duplicate or wrong. "
                                "So many are not taken out by a machine: look at them.", dedupe_key=f"verify-doubt:{table}:{group[0]['id']}")
        stats["readings_not_applied"] += 1
        for v in said:
            _record(conn, run_id, case_id, table, v["id"], "refused", model, reason=f"not applied: {v['verdict']} ({v['reason']}); too many in one reading")
        return
    cols = _columns(conn, table)
    for v in said:
        row = one(conn, f"SELECT * FROM {table} WHERE id = :i AND superseded_by IS NULL AND confirmed_by IS NULL", {"i": v["id"]})
        if row is None:
            continue
        verdict = v["verdict"]
        if verdict == "correct":
            _record(conn, run_id, case_id, table, row["id"], "correct", model)
            stats["correct"] += 1
        elif verdict == "fix":
            _fix(conn, run_id, case_id, table, row, v, cols, pages, model, stats)
        elif verdict == "duplicate":
            twin = one(conn, f"SELECT * FROM {table} WHERE id = :i AND superseded_by IS NULL", {"i": v["duplicate_of"]})
            if twin is None or not may_be_twin(table, row, twin):
                _record(conn, run_id, case_id, table, row["id"], "refused", model, reason=f"duplicate of {v['duplicate_of']} not taken: not the same list or paper ({v['reason']})")
                stats["refused"] += 1
                continue
            _remove(conn, run_id, case_id, table, row, "duplicate", model, v["reason"], stats, keep_id=twin["id"])     # the value read in full goes; its twin stays
        elif verdict == "wrong":
            span = one(conn, "SELECT code FROM segment_span WHERE id = :s", {"s": row["span_id"]})
            if table in FORM_LISTS and span and span["code"] == "M02":
                _record(conn, run_id, case_id, table, row["id"], "refused", model, reason=f"a line of the form's own list is never taken out by a machine ({v['reason']})")
                stats["refused"] += 1
                continue
            _remove(conn, run_id, case_id, table, row, "wrong", model, v["reason"], stats)


def _fix(conn: Connection, run_id: int, case_id: int, table: str, row: dict[str, Any], v: dict[str, Any], cols: dict[str, str], pages: dict[int, str], model: str,
         stats: dict[str, Any]) -> None:
    new: dict[str, Any] = {}
    proof: list[dict[str, Any]] = []
    left: list[str] = []
    for f in v["fixes"]:
        name = f["field"]
        if name not in cols or name in PROOF or name.endswith("_id"):
            left.append(f"{name}: not a field of the part")
            continue
        ok, value = proved(name, cols[name], f["value"], f["quote"], pages.get(f["page"], ""))
        if not ok or str(row.get(name) or "") == str(value):
            left.append(f"{name}: {'the words are not on page ' + str(f['page']) if not ok else 'already so'}")
            continue
        new[name] = value
        proof.append({"field": name, "page": f["page"], "quote": f["quote"][:300]})
    if not new:
        _record(conn, run_id, case_id, table, row["id"], "refused", model, reason=f"fix not taken: {'; '.join(left) or 'nothing to change'} ({v['reason']})")
        stats["refused"] += 1
        return
    try:
        with conn.begin_nested():
            execute(conn, f"UPDATE {table} SET {', '.join(f'{k} = :{k}' for k in new)} WHERE id = :id", {**new, "id": row["id"]})
    except DBAPIError as exc:
        _record(conn, run_id, case_id, table, row["id"], "refused", model, reason=f"the database refused the fix: {str(exc.orig)[:200]}")
        stats["refused"] += 1
        return
    _record(conn, run_id, case_id, table, row["id"], "fixed", model, reason=v["reason"], before={k: row.get(k) for k in new}, after=new, proof=proof)
    stats["fixed"] += 1


def _remove(conn: Connection, run_id: int, case_id: int, table: str, row: dict[str, Any], verdict: str, model: str, reason: str, stats: dict[str, Any],
            keep_id: int | None = None) -> None:
    before = _with_children(conn, table, row)
    try:
        with conn.begin_nested():
            for t, col in _children(conn, table):
                if keep_id is not None:
                    execute(conn, f"UPDATE {t} SET {col} = :k WHERE {col} = :i", {"k": keep_id, "i": row["id"]})
                else:
                    execute(conn, f"DELETE FROM {t} WHERE {col} = :i AND confirmed_by IS NULL", {"i": row["id"]})
            execute(conn, f"DELETE FROM {table} WHERE id = :i AND confirmed_by IS NULL", {"i": row["id"]})
    except DBAPIError as exc:
        _record(conn, run_id, case_id, table, row["id"], "refused", model, reason=f"{verdict} not taken out: something rests on it ({str(exc.orig)[:160]})")
        stats["refused"] += 1
        return
    _record(conn, run_id, case_id, table, row["id"], verdict, model, reason=reason, duplicate_of=keep_id, before=before)
    stats[verdict] += 1


# --------------------------------------------------------------------------- putting a change back
def undo(conn: Connection, verification_id: int, by: str) -> dict[str, Any]:
    """Put one change back: the fields as they were, or the value (with what rested on it) taken out."""
    from app.services.books import Refused

    v = one(conn, "SELECT * FROM verification WHERE id = :i", {"i": verification_id})
    if v is None or v["verdict"] not in ("fixed", "duplicate", "wrong") or v["undone_at"] is not None:
        raise Refused("There is no change to put back.", status=404)
    table = v["table_name"]
    if table not in PARTS:
        raise Refused("Not a part that the check changes.", status=422)
    if v["verdict"] == "fixed":
        execute(conn, f"UPDATE {table} SET {', '.join(f'{k} = :{k}' for k in v['before'])} WHERE id = :id", {**v["before"], "id": v["row_id"]})
    else:
        def put(t: str, r: dict[str, Any]) -> None:
            cols = [k for k in r if k != "embedding"]
            execute(conn, f"INSERT INTO {t} ({', '.join(cols)}) VALUES ({', '.join(':' + k for k in cols)}) ON CONFLICT (id) DO NOTHING", {k: r[k] for k in cols})

        put(table, v["before"]["row"])
        for key, kids in v["before"].get("children", {}).items():
            t, col = key.split(".")
            for k in kids:
                if v["verdict"] == "duplicate":
                    execute(conn, f"UPDATE {t} SET {col} = :i WHERE id = :k", {"i": v["row_id"], "k": k["id"]})
                else:
                    put(t, k)
    execute(conn, "UPDATE verification SET undone_by = :u, undone_at = now() WHERE id = :i", {"u": by, "i": verification_id})
    return {"verification_id": verification_id, "table": table, "row_id": v["row_id"], "put_back": v["verdict"]}


# --------------------------------------------------------------------------- what it costs and what it did
PRICE_IN, PRICE_OUT, PRICE_CACHE_READ = 4.0, 20.0, 0.20           # USD per million tokens, as seizure_check uses
OUTPUT_PER_READING = 4_000                                         # the answer of one reading, thinking included (a rough figure)
TOKENS_PER_PAGE = 700


def estimate(conn: Connection, case_id: int, scope: str = "all") -> dict[str, Any]:
    s = get_settings()
    values = groups = 0
    listed = 0
    spans = {x["id"]: x for x in rows(conn, "SELECT id, start_page, end_page FROM segment_span WHERE book_id IN (SELECT id FROM book WHERE case_id = :c)", {"c": case_id})}
    counts = {b["id"]: int(b["page_count"]) for b in rows(conn, "SELECT id, page_count FROM book WHERE case_id = :c", {"c": case_id})}
    page_total = 0
    for table in PARTS:
        found = to_check(conn, case_id, table, None)
        if found:
            values += len(found)
            got = readings(found, max(1, s.verify_rows_per_reading), lambda r: own_pages(r, spans.get(r["span_id"]), counts.get(r["book_id"], 0)), s.verify_pages_per_reading)
            groups += len(got)
            page_total += sum(len(set().union(*(own_pages(r, spans.get(r["span_id"]), counts.get(r["book_id"], 0)) for r in g))) for g in got)
            listed += len(rows(conn, f"SELECT id FROM {table} WHERE case_id = :c AND superseded_by IS NULL", {"c": case_id}))
    half = 0.5 if s.llm_use_batch else 1.0
    pages = page_total * TOKENS_PER_PAGE
    usd = (pages * PRICE_IN + groups * 2_000 * PRICE_IN + listed * 40 * PRICE_IN + groups * listed * 40 / max(1, len(PARTS)) * PRICE_CACHE_READ
           + groups * OUTPUT_PER_READING * PRICE_OUT) * half / 1e6
    return {"values": values, "readings": groups, "values_per_reading": s.verify_rows_per_reading, "usd_low": round(usd * 0.7, 1), "usd_high": round(usd * 1.5 + 1, 1),
            "model": llm.model_name(), "effort": s.llm_effort_verify}


def report(conn: Connection, case_id: int) -> dict[str, Any]:
    runs = rows(conn, "SELECT id, scope, status, stats, started_by, created_at, finished_at, model FROM verify_run WHERE case_id = :c ORDER BY id DESC LIMIT 20", {"c": case_id})
    changes = rows(conn, """SELECT v.id, v.run_id, v.table_name, v.row_id, v.verdict, v.reason, v.duplicate_of, v.before, v.after, v.proof, v.undone_by, v.undone_at, v.created_at
                            FROM verification v WHERE v.case_id = :c AND v.verdict <> 'correct' ORDER BY v.id DESC LIMIT 2000""", {"c": case_id})
    for ch in changes:
        b: dict[str, Any] = ch["before"] or {}
        r = b.get("row") if isinstance(b, dict) and "row" in b else None
        ch["page"] = (r or {}).get("page_ref") if r else None
        ch["book_id"] = (r or {}).get("book_id") if r else None
        ch["as_written"] = (r or {}).get("value_as_written") if r else None
        ch["before"] = None if r else ch["before"]
    if changes:
        live = {(c["table_name"], c["row_id"]) for c in changes if c["verdict"] == "fixed"}
        where: dict[tuple[str, int], dict[str, Any]] = {}
        for table in {t for t, _ in live}:
            for x in rows(conn, f"SELECT id, book_id, page_ref, value_as_written FROM {table} WHERE id = ANY(:i)", {"i": [i for t, i in live if t == table]}):
                where[(table, x["id"])] = x
        for ch in changes:
            found = where.get((ch["table_name"], ch["row_id"]))
            if found:
                x = found
                ch["page"], ch["book_id"], ch["as_written"] = x["page_ref"], x["book_id"], x["value_as_written"]
    totals = {r["verdict"]: int(r["n"]) for r in rows(conn, "SELECT verdict, count(*) AS n FROM verification WHERE case_id = :c AND undone_at IS NULL GROUP BY 1", {"c": case_id})}
    return {"runs": runs, "changes": changes, "totals": totals}
