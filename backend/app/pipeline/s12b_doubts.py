"""Stage 12b: where the machine is NOT sure (decision D-31, 2 December 2026).

The user's rule for an automation platform: what the machine read and checked is ACCEPTED without a person. A person is
asked only where there is a conflict or a mismatch, that is, where a check found something against the machine's own
result. This stage is those checks for the labels of the pages (the spans). Each finding is an issue attached to its
span, so the span shows "needs a person" with the reason, and everything else shows "accepted automatically".

The checks compare two independent readings of the same pages. None calls a model and none reads a page again:

  label_disagreement     the heading rule (app/rules/segment_cues.yaml) reads the first page of the span as another
                         part than the label says
  label_other_paper      a later page of the span opens with the heading of another part: a second paper may lie
                         inside the span
  label_without_proof    the words the language model quoted as its reason are not on the page it quoted them from
  labels_overlap         two labels of different parts cover the same whole page
  index_label_mismatch   the police index lists a statement at these pages, and the label says another part
  label_words_missing    the text of the span holds none of the words a paper of that part can hardly do without
                         (app/rules/segment_cues.yaml, sanity_words)

What is NOT a doubt: a label nothing speaks against. It may still be wrong; these checks only find the errors that two
readings disagree about. A person can always correct a label, and a corrected or confirmed label is never questioned
again here.

Idempotent: the stage's own open issues are rebuilt on every run; an issue a person resolved or rejected stays closed
(the dedupe key carries the span's code and pages, so it is asked again only if the label changes).
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import Connection

from app.db.session import execute, one, rows
from app.domain.text import norm_for_compare
from app.pipeline.common import StageResult, get_book, load_rules, page_texts, raise_issue
from app.pipeline.s7_segments import match_code

DOUBT_KINDS = ["label_disagreement", "label_other_paper", "label_without_proof", "labels_overlap", "index_label_mismatch", "label_words_missing"]
# Labels that say nothing about what the paper is (a blank page, a copy of another page): a heading on them is no conflict.
NOT_A_PART = ("X02", "X03")
STATEMENT_CODES = ("M14", "M15", "M16")
MAX_PAGES_PER_SPAN = 60


def _quote_on_page(quote: str, text: str) -> bool:
    from app.pipeline.s8b_llm import quote_on_page

    return quote_on_page(quote, text)


def find(conn: Connection, book_id: int) -> list[dict[str, Any]]:
    """Every doubt about the unconfirmed labels of one file, as {kind, span_id, page, description, key}. Reads only."""
    cfg = load_rules("segment_cues.yaml")
    texts = page_texts(conn, book_id)
    names = {r["code"]: r["name"] for r in rows(conn, "SELECT code, name FROM segment_code")}
    spans = rows(conn, """SELECT id, code, start_page, end_page, region, suggested_by, rule_name, evidence_page, evidence_text, confirmed_by
                          FROM segment_span WHERE book_id = :b AND parent_span_id IS NULL ORDER BY start_page, id""", {"b": book_id})
    out: list[dict[str, Any]] = []
    supplementary = (one(conn, "SELECT kind FROM book WHERE id = :b", {"b": book_id}) or {}).get("kind") == "supplementary"
    # pages the police index was READ from: the rows themselves prove the page is the index, whatever words it repeats
    index_pages = {int(r["p"]) for r in rows(conn, """SELECT DISTINCT index_file_page AS p FROM document_index_item
                                                        WHERE book_id = :b AND index_file_page IS NOT NULL""", {"b": book_id})}

    def say(code: str) -> str:
        return f"{code} ({names.get(code, 'unknown part')})"

    def add(kind: str, s: dict[str, Any], page: int, description: str, extra: str = "") -> None:
        out.append({"kind": kind, "span_id": s["id"], "page": page, "description": description,
                    "key": f"{kind}:{book_id}:{s['code']}:{s['start_page']}-{s['end_page']}:{page}:{extra}"})

    for s in spans:
        if s["confirmed_by"] is not None or s["code"] in NOT_A_PART or s["code"] == "X99":
            continue                                              # a person's label is final; X99 is asked for by its own check
        where = f"file p. {s['start_page']}" if s["start_page"] == s["end_page"] else f"file pp. {s['start_page']}-{s['end_page']}"
        by_rule = (s["suggested_by"] or "").startswith("rule:")
        for n, fp in enumerate(range(s["start_page"], min(s["end_page"], s["start_page"] + MAX_PAGES_PER_SPAN - 1) + 1)):
            hit = match_code(texts.get(fp, {}).get("text", ""), cfg)
            if hit is None or hit[0] == s["code"]:
                continue
            if n == 0 and not by_rule:
                add("label_disagreement", s, fp,
                    f"The label of {where} is {say(s['code'])}, but the heading rule reads its first page as {say(hit[0])}: “{hit[2][:160]}”. "
                    "Open the page and keep or correct the label.", hit[0])
            elif n > 0 and hit[1] and len(hit[2]) <= 90 and not (supplementary and s["code"] == "M33"):
                # (6 Dec 2026, D-40) in a file of additional documents every page is M33 (D-20): a bank's specimen-signature
                # sheet or a company's list inside a handed-over paper is part of that paper, not a police panchnama or index
                add("label_other_paper", s, fp,
                    f"Inside the span {where}, labelled {say(s['code'])}, file p. {fp} opens with the heading of {say(hit[0])}: “{hit[2][:160]}”. "
                    "A second paper may begin there. Open the page and split or keep the span.", hit[0])
        needed = (cfg.get("sanity_words") or {}).get(s["code"])
        if needed and s["code"] == "M09" and all(fp in index_pages for fp in range(s["start_page"], s["end_page"] + 1)):
            needed = None                                         # index rows were read from every page of it: it is the index
        if needed:
            body = norm_for_compare(" ".join(texts.get(fp, {}).get("text", "") for fp in range(s["start_page"], s["end_page"] + 1)))
            latin = sum(ch.isascii() and ch.isalpha() for ch in body)
            if latin >= 200 and latin >= 0.6 * sum(ch.isalpha() for ch in body) and not any(w in body for w in needed):
                add("label_words_missing", s, s["start_page"],
                    f"{where} is labelled {say(s['code'])}, but none of the words such a paper normally carries "
                    f"({', '.join(needed[:5])} ...) is anywhere in its text. Open the page and keep or correct the label.")
        if ((s["suggested_by"] or "").startswith("llm:") and s["evidence_text"] and s["evidence_page"]
                and not _quote_on_page(s["evidence_text"], texts.get(s["evidence_page"], {}).get("text", ""))):
            add("label_without_proof", s, s["evidence_page"],
                f"The label {say(s['code'])} of {where} rests on words the language model quoted (“{s['evidence_text'][:160]}”), "
                f"and those words are not on file p. {s['evidence_page']} as it is read now. Open the page and confirm or correct the label.")
    # two labels of different parts on one whole page
    full = [s for s in spans if s["region"] == "full" and s["code"] not in NOT_A_PART]
    for i, a in enumerate(full):
        for b in full[i + 1:]:
            if b["start_page"] > a["end_page"]:
                break
            if a["code"] == b["code"] or (a["confirmed_by"] is not None and b["confirmed_by"] is not None):
                continue
            page = max(a["start_page"], b["start_page"])
            asked = b if b["confirmed_by"] is None else a
            other = a if asked is b else b
            add("labels_overlap", asked, page,
                f"File p. {page} carries two labels of different parts: {say(a['code'])} (pp. {a['start_page']}-{a['end_page']}) and "
                f"{say(b['code'])} (pp. {b['start_page']}-{b['end_page']}). Keep one, or mark the two as the top and the bottom of the page.",
                f"{other['code']}:{other['start_page']}-{other['end_page']}")
    # the police index against the label
    for r in rows(conn, """SELECT d.serial_no, d.particulars, d.found_page FROM document_index_item d
                           WHERE d.found_book_id = :b AND d.found_result = 'FOUND' AND d.found_page IS NOT NULL
                             AND d.particulars ~* '^\\s*(suppl\\.?\\s+)?statement\\M'""", {"b": book_id}):
        here = [s for s in spans if s["start_page"] <= r["found_page"] <= s["end_page"] and s["code"] not in NOT_A_PART]
        if here and not any(s["code"] in STATEMENT_CODES for s in here) and here[0]["confirmed_by"] is None:
            add("index_label_mismatch", here[0], r["found_page"],
                f"The police index lists at entry {r['serial_no']} “{r['particulars'][:120]}”, found at file p. {r['found_page']}, "
                f"but that page is labelled {say(here[0]['code'])}, which is not a statement. Open the page and keep or correct the label.",
                str(r["serial_no"]))
    return out


def run(conn: Connection, book_id: int) -> StageResult:
    book = get_book(conn, book_id)
    found = find(conn, book_id)
    execute(conn, "DELETE FROM issue WHERE book_id = :b AND status = 'open' AND kind = ANY(:k)", {"b": book_id, "k": DOUBT_KINDS})
    for f in found:
        raise_issue(conn, kind=f["kind"], severity="high", case_id=book["case_id"], book_id=book_id, span_id=f["span_id"],
                    description=f["description"], dedupe_key=f["key"], created_by="rule:doubts")
    by_kind: dict[str, int] = {}
    for f in found:
        by_kind[f["kind"]] = by_kind.get(f["kind"], 0) + 1
    state = rows(conn, "SELECT review_state, count(*) AS n FROM v_span_review WHERE book_id = :b GROUP BY 1", {"b": book_id})
    return StageResult("doubts", {"doubts_found": len(found), **by_kind, "spans": {r["review_state"]: r["n"] for r in state}})
