"""The seizure item check by rules R1-R9 (D-44): starting a run (the whole case or one seizure memo) and the report of rule
R9 (counts per memo, percent found, what is missing and what to do next). The check itself is app/pipeline/s13_seizure_check.py.
"""

from __future__ import annotations

import json
import re
from typing import Any

from sqlalchemy import Connection

from app import llm
from app.config import get_settings
from app.core.audit import audit
from app.core.security import User
from app.db.session import execute, one, rows, scalar
from app.pipeline import runner
from app.pipeline.s13_seizure_check import MARK, OPEN
from app.services.books import Refused

POSITIONS = ("FOUND", "MENTION_ONLY", "NOT_FOUND", "NEEDS_PERSON", "NOT_CHECKED")


def to_check(conn: Connection, case_id: int, seizure_id: int | None = None) -> int:
    return int(scalar(conn, """
        SELECT count(*) FROM seized_item si JOIN seizure sz ON sz.id = si.seizure_id LEFT JOIN tally t ON t.seized_item_id = si.id
        WHERE sz.case_id = :c AND (CAST(:s AS int) IS NULL OR sz.id = :s) AND NOT si.is_not_specified
          AND (t.id IS NULL OR t.status = ANY(:open))""", {"c": case_id, "s": seizure_id, "open": list(OPEN)}) or 0)


# Prices of claude-opus-5-5 per million tokens as published in November 2026 (USD), for the ESTIMATE shown before a run
# only: input 4, output 20, writing the prompt cache 1.25 x input, reading it 0.20, the batch half of input and output.
PRICE_IN, PRICE_OUT, PRICE_CACHE_WRITE, PRICE_CACHE_READ = 4.0, 20.0, 5.0, 0.20
CHARS_PER_TOKEN = 3.5
OUTPUT_PER_READING = 15_000            # tokens a reading of one part for one memo answers with, thinking included (a rough figure)
SECOND_READING_PER_ARTICLE = 0.05      # USD, measured on the first real run (memo 10: 70 articles, about $3.5)


def full_read_estimate(conn: Connection, case_id: int, seizure_id: int | None) -> dict[str, Any]:
    """What a full read (D-45) would read and roughly cost: an ESTIMATE, shown before a person starts it."""
    chars = int(scalar(conn, """
        SELECT coalesce(sum(t.len), 0) FROM (
          SELECT p.id, max(length(coalesce(o.text, ''))) AS len FROM page p JOIN book b ON b.id = p.book_id LEFT JOIN page_ocr o ON o.page_id = p.id
          WHERE b.case_id = :c AND NOT EXISTS (SELECT 1 FROM seizure sz WHERE sz.book_id = p.book_id
                                                 AND p.file_page BETWEEN coalesce(sz.start_page, sz.page_ref) AND coalesce(sz.end_page, sz.start_page, sz.page_ref))
          GROUP BY p.id) t""", {"c": case_id}) or 0)
    per_memo = [int(r["n"]) for r in rows(conn, """
        SELECT sz.id, count(*) AS n FROM seized_item si JOIN seizure sz ON sz.id = si.seizure_id LEFT JOIN tally t ON t.seized_item_id = si.id
        WHERE sz.case_id = :c AND (CAST(:s AS int) IS NULL OR sz.id = :s) AND NOT si.is_not_specified AND (t.id IS NULL OR t.status = ANY(:open))
        GROUP BY sz.id""", {"c": case_id, "s": seizure_id, "open": list(OPEN)})]
    memos = len(per_memo)
    size = max(1, get_settings().check_articles_per_reading)
    groups = sum(-(-n // size) for n in per_memo)                 # a memo's articles are asked about in groups
    articles = to_check(conn, case_id, seizure_id)
    part_chars = get_settings().check_part_chars
    parts = max(1, -(-chars // part_chars)) if chars else 0
    tokens = chars / CHARS_PER_TOKEN
    if groups > 1:
        reading = tokens * PRICE_CACHE_WRITE / 1e6 + (groups - 1) * tokens * PRICE_CACHE_READ / 1e6
    else:
        reading = groups * tokens * PRICE_IN / 1e6
    answers = groups * parts * OUTPUT_PER_READING * PRICE_OUT / 1e6
    total = reading + answers + articles * SECOND_READING_PER_ARTICLE
    return {"method": "full_read", "memos": memos, "articles": articles, "articles_per_reading": size, "parts": parts, "case_tokens": int(tokens), "readings": groups * parts,
            "usd_low": round(total * 0.7), "usd_high": round(total * 1.5 + 1), "minutes_per_reading": "1-3"}


PAGES_SHARED = 2.6                     # pages of a group of five articles, as a multiple of the pages gathered for one (measured: 156,000 tokens a group)
LISTING_TOKENS_PER_PAPER = 46


def gathered_estimate(conn: Connection, case_id: int, seizure_id: int | None) -> dict[str, Any]:
    """What "ALIP gathers, Claude decides" (D-46) would read and roughly cost: an ESTIMATE, shown before a person starts
    it. The readings go as one half-price batch."""
    s = get_settings()
    full = full_read_estimate(conn, case_id, seizure_id)
    per_memo = [int(r["n"]) for r in rows(conn, """
        SELECT count(*) AS n FROM seized_item si JOIN seizure sz ON sz.id = si.seizure_id LEFT JOIN tally t ON t.seized_item_id = si.id
        WHERE sz.case_id = :c AND (CAST(:s AS int) IS NULL OR sz.id = :s) AND NOT si.is_not_specified AND (t.id IS NULL OR t.status = ANY(:open))
        GROUP BY sz.id""", {"c": case_id, "s": seizure_id, "open": list(OPEN)})]
    size = max(1, s.check_articles_per_reading)
    groups = sum(-(-n // size) for n in per_memo)
    n_pages = int(scalar(conn, "SELECT count(*) FROM page p JOIN book b ON b.id = p.book_id WHERE b.case_id = :c", {"c": case_id}) or 0)
    papers = int(scalar(conn, "SELECT count(*) FROM handover_item h JOIN book b ON b.id = h.book_id WHERE b.case_id = :c AND h.parent_item_id IS NULL", {"c": case_id}) or 0)
    pages_of_group = min(n_pages, round(s.check_pages_gathered * PAGES_SHARED))
    tokens = full["case_tokens"] * pages_of_group / n_pages if n_pages else 0
    half = 0.5 if s.llm_use_batch else 1.0
    reading = groups * (tokens + papers * LISTING_TOKENS_PER_PAPER + 2_000) * PRICE_IN * half / 1e6
    answers = groups * OUTPUT_PER_READING * PRICE_OUT * half / 1e6
    total = reading + answers + full["articles"] * SECOND_READING_PER_ARTICLE
    return {"method": "gathered", "memos": len(per_memo), "articles": full["articles"], "articles_per_reading": size, "readings": groups,
            "pages_per_article": min(n_pages, s.check_pages_gathered), "pages_in_case": n_pages, "case_tokens": full["case_tokens"],
            "usd_low": round(total * 0.7), "usd_high": round(total * 1.5 + 1)}


def estimate(conn: Connection, case_id: int, seizure_id: int | None, method: str) -> dict[str, Any]:
    return full_read_estimate(conn, case_id, seizure_id) if method == "full_read" else gathered_estimate(conn, case_id, seizure_id)


DEFAULT_METHOD = "gathered"


def start(conn: Connection, user: User, case_id: int, seizure_id: int | None, method: str = DEFAULT_METHOD) -> dict[str, Any]:
    """Queue one run of the check. Refused when the model is off, a run of the case is already waiting or running, the
    daily limit of model calls would be passed, or nothing is left to check. `gathered` (D-46, the default since
    10 December 2026): ALIP gathers the pages by loose rules, the model reads them five articles at a time and decides;
    `full_read` (D-45): the model reads every page; `rules_search` (D-44): ALIP chooses the pages strictly."""
    if method not in ("gathered", "full_read", "rules_search"):
        raise Refused("Unknown way of checking.", status=422)
    if not llm.enabled():
        raise Refused("The language model is switched off on this server, so the check by the rules cannot read the pages.", status=409)
    if seizure_id is not None and not one(conn, "SELECT 1 AS x FROM seizure WHERE id = :s AND case_id = :c", {"s": seizure_id, "c": case_id}):
        raise Refused("That seizure memo is not in this case.", status=404)
    if one(conn, "SELECT 1 AS x FROM seizure_check_run WHERE case_id = :c AND status IN ('queued', 'running')", {"c": case_id}):
        raise Refused("A check of this case is already waiting or running. Wait for it to finish.")
    n = to_check(conn, case_id, seizure_id)
    if n == 0:
        raise Refused("Every article here is already found. Nothing is left to check.", status=422)
    est = estimate(conn, case_id, seizure_id, method) if method != "rules_search" else None
    needed = n + (est["readings"] if est else 0)
    used = int(scalar(conn, "SELECT count(*) FROM llm_call WHERE at > now() - interval '24 hours'") or 0)
    limit = get_settings().llm_max_calls_per_day
    if used + needed > limit:
        raise Refused(f"This check needs about {needed} model calls; {used} of the {limit} allowed in 24 hours are used. Check one memo, or try later.")
    run = one(conn, """INSERT INTO seizure_check_run (case_id, seizure_id, items, started_by, model, effort, method)
                       VALUES (:c, :s, :n, :u, :m, :e, :method) RETURNING id""",
              {"c": case_id, "s": seizure_id, "n": n, "u": user.username, "m": llm.model_name(), "e": get_settings().llm_effort_locate, "method": method})
    assert run is not None
    job_id = runner.enqueue(conn, kind="seizure_check", case_id=case_id, created_by=user.username, payload={"run_id": run["id"]})
    execute(conn, "UPDATE job SET max_attempts = 1 WHERE id = :j", {"j": job_id})      # paid calls: never repeated by themselves
    execute(conn, "UPDATE seizure_check_run SET job_id = :j WHERE id = :r", {"j": job_id, "r": run["id"]})
    audit(conn, actor=user.username, actor_role=user.role, action="seizure_check.start", entity="court_case", entity_id=case_id, case_id=case_id,
          after={"run_id": run["id"], "seizure_id": seizure_id, "articles": n, "job_id": job_id, "method": method, "estimate": est})
    return {"run_id": run["id"], "job_id": job_id, "articles": n, "method": method, "estimate": est}


def _mark(description: str) -> str | None:
    m = MARK.search(description or "")
    return m.group(0) if m else None


def report(conn: Connection, case_id: int) -> dict[str, Any]:
    """Every article with its position under the rules, and the summary of rule R9."""
    items = rows(conn, """
        SELECT si.id AS seized_item_id, sz.id AS seizure_id, sz.memo_no, sz.memo_date, sz.memo_date_as_written, si.item_no_as_written AS item_no,
               si.item_kind, si.description, si.amount_as_written, si.item_date_as_written, si.book_id AS listed_book_id, si.page_ref AS listed_page,
               b.file_name AS listed_file, t.status AS tally_status, t.confirmed_by AS tally_confirmed_by, t.pass_no,
               c.id AS check_id, c.run_id, c.status AS check_status, c.documents, c.mentions, c.near_misses, c.matched_on, c.undated,
               c.memo_date_not_stated, c.ocr_uncertain, c.reason, c.created_at AS checked_at, c.model,
               jsonb_array_length(coalesce(c.search -> 'pages_read', '[]'::jsonb)) AS pages_read,
               coalesce(c.search -> 'scans_opened', '[]'::jsonb) AS scans_opened, c.search -> 'looked_for' AS looked_for,
               coalesce(c.search ->> 'method', 'rules_search') AS method, (c.search ->> 'pages_read_in_full')::int AS pages_read_in_full,
               (c.search ->> 'parts')::int AS parts, (c.search ->> 'pages_gathered')::int AS pages_gathered, (c.search ->> 'pages_given')::int AS pages_given,
               (c.search ->> 'pages_in_case')::int AS pages_in_case, jsonb_array_length(coalesce(c.search -> 'papers_asked_for', '[]'::jsonb)) AS papers_asked_for,
               (SELECT count(*) FROM seizure_check h WHERE h.seized_item_id = si.id) AS times_checked,
               (SELECT coalesce(jsonb_agg(jsonb_build_object('run_id', h.run_id, 'status', h.status, 'at', h.created_at) ORDER BY h.id), '[]'::jsonb)
                  FROM seizure_check h WHERE h.seized_item_id = si.id) AS history
        FROM seized_item si JOIN seizure sz ON sz.id = si.seizure_id LEFT JOIN book b ON b.id = si.book_id
        LEFT JOIN tally t ON t.seized_item_id = si.id
        LEFT JOIN LATERAL (SELECT * FROM seizure_check x WHERE x.seized_item_id = si.id ORDER BY x.id DESC LIMIT 1) c ON true
        WHERE sz.case_id = :c AND NOT si.is_not_specified
        ORDER BY sz.id, si.page_ref, si.id""", {"c": case_id})
    for it in items:
        found_by_tally = it["tally_status"] in ("MATCHED", "PARTIAL")
        if found_by_tally:
            it["position"] = "FOUND"
            it["found_by"] = "the rules check" if it["pass_no"] == 5 and it["check_status"] == "FOUND" else (
                "a person" if it["tally_confirmed_by"] else "the tally's exact rules")
        else:
            it["position"] = it["check_status"] or "NOT_CHECKED"
            it["found_by"] = None
        it["mark"] = _mark(it["description"])
    memos: list[dict[str, Any]] = []
    by_memo: dict[int, dict[str, Any]] = {}
    for it in items:
        m = by_memo.get(it["seizure_id"])
        if m is None:
            m = {"seizure_id": it["seizure_id"], "memo_no": it["memo_no"], "memo_date": it["memo_date"], "items": 0,
                 **{p.lower(): 0 for p in POSITIONS}, "missing": [], "to_check": 0, "runs": set(), "last_checked_at": None}
            by_memo[it["seizure_id"]] = m
            memos.append(m)
        m["items"] += 1
        m[it["position"].lower()] += 1
        if it["position"] in ("NOT_FOUND", "MENTION_ONLY"):
            m["missing"].append(it["item_no"])
        if it["tally_status"] not in ("MATCHED", "PARTIAL"):
            m["to_check"] += 1
        for h in it["history"] or []:
            m["runs"].add(h["run_id"])
            if m["last_checked_at"] is None or str(h["at"]) > str(m["last_checked_at"]):
                m["last_checked_at"] = h["at"]
    # a check run for one memo counts for it even when none of its articles was left to record (merged, found since)
    for r in rows(conn, """SELECT id, seizure_id, coalesce(finished_at, created_at) AS at FROM seizure_check_run
                           WHERE case_id = :c AND seizure_id IS NOT NULL AND status = 'done'""", {"c": case_id}):
        m = by_memo.get(r["seizure_id"])
        if m is not None:
            m["runs"].add(r["id"])
            if m["last_checked_at"] is None or str(r["at"]) > str(m["last_checked_at"]):
                m["last_checked_at"] = r["at"]
    for m in memos:
        m["percent_found"] = round(100 * m["found"] / m["items"]) if m["items"] else 0
        m["times_checked"] = len(m.pop("runs"))          # how many checks (button presses) covered this memo
    totals = {p.lower(): sum(1 for i in items if i["position"] == p) for p in POSITIONS}
    totals["items"] = len(items)
    totals["checks_run"] = int(scalar(conn, "SELECT count(*) FROM seizure_check_run WHERE case_id = :c AND status = 'done'", {"c": case_id}) or 0)
    totals["percent_found"] = round(100 * totals["found"] / len(items)) if items else 0

    def short(i: dict[str, Any]) -> dict[str, Any]:
        return {"seized_item_id": i["seized_item_id"], "memo_no": i["memo_no"], "item_no": i["item_no"], "description": i["description"]}

    date_near = []
    for i in items:
        if i["position"] == "NOT_FOUND":
            near = [n for n in (i["near_misses"] or []) if re.search(r"\bdate|dated\b", n.get("reason") or "", re.IGNORECASE)]
            if near:
                date_near.append({**short(i), "near_miss": near[0]})
    runs = rows(conn, """SELECT r.id, r.seizure_id, sz.memo_no, r.status, r.items, r.model, r.effort, r.method, r.stats, r.started_by, r.created_at, r.finished_at, r.job_id
                         FROM seizure_check_run r LEFT JOIN seizure sz ON sz.id = r.seizure_id WHERE r.case_id = :c ORDER BY r.id DESC LIMIT 10""", {"c": case_id})
    running = next((r for r in runs if r["status"] in ("queued", "running")), None)
    return {
        "items": items,
        "memos": memos,
        "totals": totals,
        "found_without_date": [{**short(i), "documents": i["documents"], "memo_date_not_stated": i["memo_date_not_stated"]}
                               for i in items if i["check_status"] == "FOUND" and (i["undated"] or i["memo_date_not_stated"])],
        "multiple_documents": [{**short(i), "documents": i["documents"]} for i in items if i["check_status"] == "FOUND" and len(i["documents"] or []) > 1],
        "date_near_misses": date_near,
        "next_steps": {
            "request_from_court": [short(i) for i in items if i["position"] in ("NOT_FOUND", "MENTION_ONLY")],
            "scans_to_check": [{**short(i), "reason": i["reason"]} for i in items if i["position"] == "NEEDS_PERSON" or (i["ocr_uncertain"] and i["position"] != "FOUND")],
        },
        "runs": runs,
        "running": running,
        "can_run": llm.enabled(),
        "to_check": sum(m["to_check"] for m in memos),
        "method": DEFAULT_METHOD,
        "estimate": gathered_estimate(conn, case_id, None) if llm.enabled() else None,
        "model": llm.model_name(),
        "effort": get_settings().llm_effort_check,
        "rules": "R1-R9 of the office (D-44)",
    }


# --------------------------------------------------------------------------- near misses (user, 8 December 2026)
def near_misses(conn: Connection, case_id: int) -> dict[str, Any]:
    """Every near miss of the latest check of every article: the paper that came closest and why the rules did not count
    it, for a person to look at again and accept or set aside ("some data are available in near miss; I will re-verify
    and accept")."""
    found = rows(conn, """
        WITH latest AS (SELECT DISTINCT ON (seized_item_id) * FROM seizure_check ORDER BY seized_item_id, id DESC)
        SELECT l.id AS check_id, l.status AS check_status, l.created_at AS checked_at, n.ord - 1 AS idx, n.v AS near,
               si.id AS seized_item_id, si.item_no_as_written AS item_no, si.description, si.item_kind, si.item_date_as_written, si.amount_as_written,
               si.book_id AS listed_book_id, si.page_ref AS listed_page, sz.id AS seizure_id, sz.memo_no, sz.memo_date_as_written,
               t.status AS tally_status, t.confirmed_by AS tally_confirmed_by
        FROM latest l CROSS JOIN LATERAL jsonb_array_elements(l.near_misses) WITH ORDINALITY AS n(v, ord)
        JOIN seized_item si ON si.id = l.seized_item_id JOIN seizure sz ON sz.id = si.seizure_id LEFT JOIN tally t ON t.seized_item_id = si.id
        WHERE sz.case_id = :c ORDER BY sz.id, si.page_ref, si.id, n.ord""", {"c": case_id})
    out = []
    for r in found:
        n = r.pop("near")
        decision = n.get("decision") or None
        out.append({**r, "book_id": n.get("book_id"), "page": n.get("page"), "last_page": n.get("last_page"), "file_name": n.get("file_name"),
                    "place": n.get("place"), "quote": n.get("quote"), "date_as_written": n.get("date_as_written"), "reason": n.get("reason"),
                    "decision": decision})
    open_ = [x for x in out if not x["decision"]]
    return {"near_misses": out, "totals": {"near_misses": len(out), "articles": len({x["seized_item_id"] for x in out}),
                                           "to_decide": len(open_), "articles_to_decide": len({x["seized_item_id"] for x in open_}),
                                           "accepted": len([x for x in out if (x["decision"] or {}).get("result") == "accepted"]),
                                           "set_aside": len([x for x in out if (x["decision"] or {}).get("result") == "set_aside"])}}


def decide_near_miss(conn: Connection, user: User, case_id: int, check_id: int, index: int, accept: bool, note: str | None) -> dict[str, Any]:
    """A person's decision on one near miss. ACCEPT: the paper IS the article: the tally line becomes MATCHED in the
    person's name, with that paper as its reference. SET ASIDE: it is not; it stays on record, marked so. Both are
    written on the near miss itself and in the audit log."""
    from app.pipeline.common import page_texts
    from app.pipeline.s11_tally import _refresh_unlisted, suggest_m33_status
    from app.pipeline.s13_seizure_check import Page, _handover_for

    chk = one(conn, """SELECT c.id, c.seized_item_id, c.near_misses, si.description FROM seizure_check c JOIN seized_item si ON si.id = c.seized_item_id
                       JOIN seizure sz ON sz.id = si.seizure_id WHERE c.id = :k AND sz.case_id = :c FOR UPDATE OF c""", {"k": check_id, "c": case_id})
    if chk is None:
        raise Refused("That check is not in this case.", status=404)
    nears = list(chk["near_misses"] or [])
    if not 0 <= index < len(nears):
        raise Refused("That near miss does not exist.", status=404)
    near = dict(nears[index])
    if near.get("decision"):
        raise Refused(f"This near miss was already {'accepted' if near['decision'].get('result') == 'accepted' else 'set aside'} by {near['decision'].get('by')}.")
    if accept:
        book = one(conn, "SELECT id, file_name, kind FROM book WHERE id = :b AND case_id = :c", {"b": near.get("book_id"), "c": case_id})
        if book is None:
            raise Refused("The file of this near miss is no longer in the case.", status=409)
        first, last = int(near["page"]), int(near.get("last_page") or near["page"])
        texts = page_texts(conn, book["id"])
        pages = {(book["id"], fp): Page(book["id"], fp, book["file_name"], book["kind"], texts[fp]["text"] or "") for fp in range(first, last + 1) if fp in texts}
        if (book["id"], first) not in pages:
            raise Refused("That page is no longer in the file.", status=409)
        hid = _handover_for(conn, case_id, pages, book["id"], first, last)
        why = (f"accepted by {user.username} from a near miss of the check by the rules: file p. {first}"
               + (f"-{last}" if last != first else "") + f": “{(near.get('quote') or '')[:160]}”"
               + (f" (the check had said: {near.get('reason')})" if near.get("reason") else "") + (f"; note: {note}" if note else ""))
        tally = one(conn, "SELECT id FROM tally WHERE seized_item_id = :s", {"s": chk["seized_item_id"]})
        if tally is None:
            tally = one(conn, "INSERT INTO tally (seized_item_id, handover_item_id, status, pass_no, matched_on, seized_text, confirmed_by, decided_at) "
                              "VALUES (:s, :h, 'MATCHED', 5, :on, :st, :u, now()) RETURNING id",
                        {"s": chk["seized_item_id"], "h": hid, "on": why[:2000], "st": chk["description"], "u": user.username})
            assert tally is not None
        execute(conn, """INSERT INTO tally_reference (tally_id, handover_item_id, pass_no, matched_on, result) VALUES (:t, :h, 5, :on, 'MATCHED')
                         ON CONFLICT (tally_id, handover_item_id) DO UPDATE SET pass_no = 5, matched_on = :on, result = 'MATCHED', similarity = NULL""",
                {"t": tally["id"], "h": hid, "on": why[:2000]})
        supplied = one(conn, "SELECT description FROM handover_item WHERE id = :h", {"h": hid})
        execute(conn, """UPDATE tally SET status = 'MATCHED', handover_item_id = :h, pass_no = 5, similarity = NULL, missing_pages = NULL, matched_on = :on,
                                          supplied_text = :ht, seized_text = :st, confirmed_by = :u, decided_at = now() WHERE id = :t""",
                {"h": hid, "on": why[:2000], "ht": supplied["description"] if supplied else None, "st": chk["description"], "u": user.username, "t": tally["id"]})
        execute(conn, "INSERT INTO review (entity, entity_id, reviewer, decision, note) VALUES ('tally', :t, :u, 'confirmed', :n)",
                {"t": str(tally["id"]), "u": user.username, "n": ("near miss accepted. " + (note or ""))[:1000]})
        _refresh_unlisted(conn, case_id)
        suggest_m33_status(conn, case_id)
    near["decision"] = {"result": "accepted" if accept else "set_aside", "by": user.username, "note": (note or None)}
    execute(conn, """UPDATE seizure_check SET near_misses = jsonb_set(near_misses, ARRAY[CAST(:i AS text)],
                                                      CAST(:v AS jsonb) || jsonb_build_object('decision', jsonb_build_object('result', CAST(:r AS text), 'by', CAST(:u AS text),
                                                                                                                          'note', CAST(:n AS text), 'at', now())))
                     WHERE id = :k""",
            {"i": index, "v": json.dumps({k: v for k, v in near.items() if k != "decision"}, ensure_ascii=False, default=str),
             "r": near["decision"]["result"], "u": user.username, "n": note, "k": check_id})
    audit(conn, actor=user.username, actor_role=user.role, action="seizure_check.near_miss_" + ("accepted" if accept else "set_aside"), entity="seizure_check",
          entity_id=check_id, case_id=case_id, after={"index": index, "seized_item_id": chk["seized_item_id"], "book_id": near.get("book_id"),
                                                      "page": near.get("page"), "note": note})
    return {"check_id": check_id, "index": index, "result": near["decision"]["result"]}
