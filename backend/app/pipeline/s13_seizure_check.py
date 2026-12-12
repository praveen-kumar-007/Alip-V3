"""The seizure item check by the office's rules R1-R9 (decision D-44, the user's instruction of 7 December 2026).

Every seized article that is NOT found yet (not supplied, rejected, waiting as a likely match, or never tallied) is
looked for again in the actual documents of the case, in any form (original, xerox or typed copy), and given exactly
one position:

  FOUND          the document itself is in the files and its identity fields agree
  MENTION ONLY   the article is only named in a register, ledger, report or list; the document itself is absent
  NOT FOUND      no document agrees; a document that carries another date is NOT FOUND and shown as a near miss
  needs a person what cannot be decided by reading: an unreadable or doubtful date or digit, a doubtful page

How it works, for one article:
  1. SEARCH (rules, no model). Every page of the case is searched for the article's keys: its numbers (also written
     with spaces or hyphens, with or without leading zeros, in Devanagari digits), its article / exhibit mark, its
     amounts, its dates (5.3.01 = 05/03/2001 = 5 March 2001), its party names and, where a model that understands
     meaning is in use, its description. The pages of the seizure memos themselves are never searched (R1: the memo's
     own entry is never a match). The likeliest pages, and the page after each (R3 f: continuation pages), are kept.
  2. READ (Claude, high effort; one request per article, sent together as one half-price batch). The model is given the
     office's rules, the memo line and the candidate pages with their file and page, and the scans of the likeliest
     pages (R8). It answers in a fixed form: the position, every document with its page and its exact words, the date
     on the document, the fields that agree, the place it is only mentioned, and the near misses.
  3. VERIFY (exact rules). A document the model calls FOUND counts only if:
       - its page was among the pages sent, and its quoted words are on that page;
       - a hard key of the article is written on the document: one of its numbers, its article mark, or its amount
         together with a party named in the line;
       - the date rule holds (R3): the memo's date is written on the document; or the document carries no date at all
         and, besides the hard key, one more field agrees (a party, the bank, the amount, a second number, the number of
         pages); a document with another date is a near miss, never FOUND;
       - a person has not rejected that paper for this article.
     A FOUND that fails on the date becomes a near miss; one that fails for any other reason waits for a person.
  4. RECORD. The result is kept with its proof and its search record (what was looked for, which pages were read,
     which scans were opened). A verified FOUND makes the tally line MATCHED on pass 5, with every document as a
     reference (R5); a document that waits for a person makes it a likely match (PROBABLE) for a person to decide.
     MENTION ONLY and NOT FOUND leave the line as it is: not supplied.

Nothing a person decided is changed: a confirmed line is never checked again, and a paper a person rejected for an
article is never put forward for it again.
"""

from __future__ import annotations

import base64
import json
import logging
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from sqlalchemy import Connection

from app import llm
from app.config import get_settings
from app.core.storage import original_path
from app.db.session import execute, one, rows, unit_of_work, vector_literal
from app.domain.details import bank_key, item_details
from app.domain.own import paper_kind, proper_names_in
from app.domain.text import ascii_digits, field_text, paper_text
from app.domain.values import find_amounts, find_dates, find_money, first_date, read_copy_kind
from app.pipeline import loose_search, progress
from app.pipeline.common import page_texts, pages_label
from app.pipeline.s7_segments import classify_item_kind
from app.pipeline.s8b_llm import quote_on_page
from app.pipeline.s10_handover import own_facts, store_own_numbers
from app.rag.embeddings import get_embedder

log = logging.getLogger("alip.seizure_check")

STATUSES = ("FOUND", "MENTION_ONLY", "NOT_FOUND", "NEEDS_PERSON")
OPEN = ("NOT_SUPPLIED", "REJECTED", "PROBABLE")          # what the button checks: everything that is not found
NUMBER_KINDS = ("cheque", "contract_note", "account", "resolution", "serial", "other")
MAX_DOC_PAGES = 12                                       # a document's pages read for its keys and its date

# an article or exhibit mark: "ART-BB-10", "Article F1", "Exh. 1813", "Exhibit 12"
MARK = re.compile(r"\bART[-. ]?[A-Z]{1,3}[-. ]?\d{1,3}(?:[-/]\d{1,3})*\b|\bArticle\s+[A-Z]{1,3}\s?-?\s?\d{1,3}\b|\bExh(?:ibit)?\.?\s*(?:No\.?\s*)?\d{1,5}\b",
                   re.IGNORECASE)


def _mark_key(mark: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", mark.upper().replace("EXHIBIT", "EXH").replace("ARTICLE", "ART"))


# --------------------------------------------------------------------------- the pages of the case
@dataclass
class Page:
    book_id: int
    file_page: int
    file_name: str
    book_kind: str
    text: str
    plain: str = ""                                      # ASCII digits, the typist's banner and notes taken out
    flat: str = ""                                       # lower case, every space and stroke taken out (for written-out marks)
    dates: set[str] = field(default_factory=set)
    amounts: set[Decimal] = field(default_factory=set)
    words: set[str] = field(default_factory=set)
    label: str = ""

    @property
    def key(self) -> tuple[int, int]:
        return (self.book_id, self.file_page)


def load_pages(conn: Connection, case_id: int) -> tuple[dict[tuple[int, int], Page], set[tuple[int, int]]]:
    """Every page of the case with what the search needs, and the pages of the seizure memos (never searched, R1)."""
    books = rows(conn, "SELECT id, file_name, kind FROM book WHERE case_id = :c ORDER BY id", {"c": case_id})
    pages: dict[tuple[int, int], Page] = {}
    for b in books:
        labels: dict[int, list[str]] = {}
        for s in rows(conn, "SELECT code, start_page, end_page FROM segment_span WHERE book_id = :b AND parent_span_id IS NULL", {"b": b["id"]}):
            for fp in range(s["start_page"], s["end_page"] + 1):
                labels.setdefault(fp, []).append(s["code"])
        for fp, t in page_texts(conn, b["id"]).items():
            raw = t["text"] or ""
            if not raw.strip():
                continue
            plain = ascii_digits(paper_text(raw))
            pages[(b["id"], fp)] = Page(
                b["id"], fp, b["file_name"], b["kind"], raw, plain=plain, flat=re.sub(r"[\s\-./,]", "", plain.lower()),
                dates={d.value.isoformat() for d in find_dates(plain)}, amounts=set(find_money(plain)),
                words={w.lower() for w in re.findall(r"[A-Za-z][A-Za-z'’]{3,}", plain)}, label=",".join(sorted(set(labels.get(fp, [])))))
    memo: set[tuple[int, int]] = set()
    for r in rows(conn, "SELECT book_id, start_page, end_page, page_ref FROM seizure WHERE case_id = :c AND book_id IS NOT NULL", {"c": case_id}):
        first = r["start_page"] or r["page_ref"]
        if first:
            memo.update((r["book_id"], fp) for fp in range(first, (r["end_page"] or first) + 1))
    for r in rows(conn, """SELECT DISTINCT si.book_id, si.page_ref FROM seized_item si JOIN seizure sz ON sz.id = si.seizure_id
                           WHERE sz.case_id = :c AND si.page_ref IS NOT NULL""", {"c": case_id}):
        memo.add((r["book_id"], r["page_ref"]))
    return pages, memo


# --------------------------------------------------------------------------- what the article states (pure)
def number_pattern(norm: str) -> re.Pattern[str] | None:
    """A number as it may be written on a page: with spaces, hyphens or commas between its digits, with or without
    leading zeros ('016105' = '16105' = '0 16 105'). Only numbers of three digits or more are searched."""
    digits = re.sub(r"[^0-9]", "", norm)
    if len(digits) < 3 or not norm.replace("/", "").replace("-", "").isdigit():
        return None
    return re.compile(r"(?<![0-9])0*" + r"[ \-.,/]?".join(digits.lstrip("0") or "0") + r"(?![0-9])")


def item_keys(item: dict[str, Any], ids: list[dict[str, Any]]) -> dict[str, Any]:
    """What the memo line states about its article, for the search and for the check. Pure."""
    words = ascii_digits(field_text(item["description"] or ""))
    details = item.get("details") or {}
    period = {details.get("period_from"), details.get("period_to")} - {None}
    dates = {d.value.isoformat() for d in find_dates(words)} - period
    if not dates and item.get("item_date") is not None and item["item_date"].isoformat() not in period:
        dates = {item["item_date"].isoformat()}
    amounts = set(find_money(words))
    if item.get("amount") is not None:
        amounts.add(Decimal(item["amount"]).quantize(Decimal("0.01")))
    numbers = []
    for r in ids:
        pattern = number_pattern(r["value_norm"].split(":", 1)[-1])
        numbers.append({"kind": r["id_kind"], "norm": r["value_norm"], "written": r["value_as_written"], "pattern": pattern})
    bank = bank_key(words)
    return {"numbers": numbers, "marks": sorted({m.group(0).strip() for m in MARK.finditer(words)}), "dates": dates,
            "dates_written": item.get("item_date_as_written"), "amounts": amounts, "names": proper_names_in(words),
            "bank": bank[1] if bank else None, "pages_stated": details.get("pages"), "period": sorted(period)}


def _number_on(page: Page, n: dict[str, Any]) -> bool:
    if n["pattern"] is not None:
        return bool(n["pattern"].search(page.plain))
    flat = re.sub(r"[\s\-./,]", "", (n["written"] or "").lower())
    return len(flat) >= 4 and flat in page.flat


def _mark_on(page: Page, mark: str) -> bool:
    want = _mark_key(mark)
    return any(_mark_key(m.group(0)) == want for m in MARK.finditer(page.plain))


def keys_on(page: Page, keys: dict[str, Any]) -> dict[str, list[str]]:
    """Which of the article's keys are written on one page. Pure."""
    out: dict[str, list[str]] = {}
    nums = [f"{n['kind'].replace('_', ' ')} no. {n['written']}" for n in keys["numbers"] if _number_on(page, n)]
    if nums:
        out["number"] = nums
    marks = [m for m in keys["marks"] if _mark_on(page, m)]
    if marks:
        out["mark"] = marks
    if keys["amounts"] & page.amounts:
        out["amount"] = [f"Rs. {a:,.2f}" for a in sorted(keys["amounts"] & page.amounts)]
    if keys["dates"] & page.dates:
        out["date"] = sorted(keys["dates"] & page.dates)
    names = sorted(keys["names"] & page.words)
    if names:
        out["party"] = names[:6]
    if keys["bank"]:
        found = bank_key(page.plain)
        if found and found[1] == keys["bank"]:
            out["bank"] = [found[0]]
    return out


def score(hits: dict[str, list[str]]) -> float:
    return (10 * len(hits.get("number", [])) + 10 * len(hits.get("mark", [])) + 4 * bool(hits.get("amount")) + 3 * bool(hits.get("date"))
            + min(len(hits.get("party", [])), 3) + 2 * bool(hits.get("bank")))


def choose_pages(keys: dict[str, Any], pages: dict[tuple[int, int], Page], memo: set[tuple[int, int]], semantic: list[tuple[int, int]],
                 limit: int) -> tuple[list[Page], list[dict[str, Any]]]:
    """The likeliest pages for one article and, after each of the best, the page that follows it (a continuation).
    Returns the pages in file order and the search record of each kept page. Pure."""
    scored: list[tuple[float, Page, dict[str, list[str]]]] = []
    bonus = {k: 3.0 - 2.0 * i / max(len(semantic), 1) for i, k in enumerate(semantic)}
    for k, p in pages.items():
        if k in memo:
            continue
        hits = keys_on(p, keys)
        s = score(hits) + bonus.get(k, 0.0)
        # a page that only shares a party name or a date says little: it is kept only with something more
        if s >= 4 or hits.get("number") or hits.get("mark") or k in bonus:
            scored.append((s, p, hits))
    scored.sort(key=lambda x: (-x[0], x[1].book_id, x[1].file_page))
    best = scored[:limit]
    chosen: dict[tuple[int, int], tuple[Page, dict[str, Any]]] = {}
    for s, p, hits in best:
        chosen[p.key] = (p, {"book_id": p.book_id, "page": p.file_page, "score": round(s, 1), "keys": hits, "why": "keys on the page" if hits else "reads alike"})
    for _s, p, _hits in best[: max(limit // 2, 1)]:
        nxt = (p.book_id, p.file_page + 1)
        if nxt in pages and nxt not in chosen and nxt not in memo:
            chosen[nxt] = (pages[nxt], {"book_id": nxt[0], "page": nxt[1], "score": 0, "keys": {}, "why": "the page after a likely page (continuation)"})
    ordered = sorted(chosen.values(), key=lambda x: (x[0].book_id, x[0].file_page))
    return [p for p, _ in ordered], [r for _, r in ordered]


# --------------------------------------------------------------------------- the request
RULES = """You check one seized article of an Indian criminal case against the documents of the case. The office's rules:

R1. Check the item against the actual documents: the scanned or typed pages, in any form (original, xerox, or retyped
copy). The seizure list, panchanama or memo's own entry never counts as a match. (The pages of the seizure memos are not
given to you.)

R2. Give exactly one status:
- FOUND: the item itself exists as a document AND the identity fields agree (R3). Give every such document with its
  file page and the exact words.
- MENTION_ONLY: the item is only mentioned in a register, ledger, report, index or list, and the document itself is
  absent. Give the one place where it is mentioned. Never count it as found.
- NOT_FOUND: no document matches after looking by exhibit / article mark, cheque number, contract number, amount, date,
  name and description. A document that carries a date different from the memo date is NOT_FOUND: report it as a near
  miss. There is no "found, date differs".
- NEEDS_PERSON: you cannot decide from what you see (rule R3 e, or a doubtful page).

R3. Match on identity, not on a single field: article / exhibit mark, cheque or contract-note number, amount, date,
parties and description together. A generic word match is not a match.
What "the memo date" means here (the office's correction of 9 December 2026):
- It is the date or period written in the ARTICLE'S OWN LINE of the memo. The date on which the seizure memo itself was
  made is NEVER compared: papers seized on that day are naturally dated before it. A line that gives no date of its own
  is rule (d) below, whatever the date of the memo.
- For a ledger, statement, register or print-out that covers a period, compare the dates of its ENTRIES with the date or
  period in the line, not only its printed heading: a ledger headed "1-Jan-2001 to 31-Mar-2001" whose entries run from
  5-2-2001 to 28-3-2001 agrees with a line "from 1/2/2001 to 31/3/2001".
- An exhibit or article mark in a series that follows the memo's item numbers (for example "Art 1878 A-1" ... "A-5" on
  papers that match items 1 to 5 of one memo) is a hard key for the item of that number, when the paper's description
  agrees with the line. Two names for the same paper count as the same paper (a "statement of amounts invested with a
  bank" and that bank's ledger account in the company's books; a "bank reconciliation statement" and a "bank
  reconciliation certificate").
Date rule, in this order:
a) The document shows a date and it equals the memo date: the date agrees. 5.3.01, 05/03/2001, 5-3-2001, 5 March 2001
   and Devanagari digits are the same date. Read day / month / year unless the page shows otherwise.
b) The document shows a date and it differs from the memo date (memo 5.3.01, document 5.2.01): NOT_FOUND, and the
   document goes under near_misses with the reason. It never counts as found.
c) The document carries no date anywhere (the page is clean and complete, not torn, cut off or unreadable): the date
   cannot be tested. FOUND only if BOTH hold: at least one hard key matches exactly (cheque number, contract or
   certificate number, exhibit / article mark, or amount together with the party), AND at least one more field matches
   (party, drawer or drawee, bank, scrip, description, number of pages). Set undated true and list the fields. Otherwise
   NOT_FOUND, or NEEDS_PERSON if the page is doubtful.
d) The memo gives no date: apply (c) the same way.
e) The date on the document is illegible, cut off, or you are unsure of a digit: do not decide. Set ocr_uncertain true
   and give NEEDS_PERSON.
f) The document has a date elsewhere in the same paper (a covering letter, a stamp, the next page of the same document):
   use that date under (a) or (b). Follow continuation pages before deciding a document is undated.

R4. Handwritten page numbers, circled marks, stamps and margin notes on retyped copies are evidence, but not required. A
retyped copy without them is still a document.

R5. If several documents are found for one item, list all of them. Do not pick one. If only some match, list those that
match as documents and the others as near misses.

R6. For each document give the file page where it begins (book and page from the marker) and its last page, the exact
words that identify it, the date as written on it ("" if none) and the fields that agree. For a NOT_FOUND item give the
closest document as a near miss (or none) with the reason it was rejected (date, amount, number or party).

R7. Look in English, Hindi and Marathi, for spelling variants, spaced or hyphenated numbers and Devanagari digits. Follow
every continuation page. Never guess a page number: use only the book and page numbers of the markers.

R8. Mark any unreadable or doubtful page with ocr_uncertain. Do not claim a result you did not verify. Where the scan of
a page is given, look at it before calling an item NOT_FOUND, before rejecting a date and before calling a document
undated.

How to answer:
- The pages are given as [[book B page P | file NAME | label CODE]] followed by the page's text. Cite a page by its B and
  P. The scans given are of the pages named above each image.
- Every quote must be copied character for character from that page's text (at most 300 characters).
- A paper a person of the office already rejected for this article is listed; never give it as FOUND.
- searched_for: the keys you looked for (numbers, marks, amounts, dates, names, words).
- reason: one or two plain sentences for the lawyer: why this status."""

SCHEMA: dict[str, Any] = {
    "type": "object", "additionalProperties": False,
    "required": ["status", "documents", "mentions", "near_misses", "ocr_uncertain", "searched_for", "reason"],
    "properties": {
        "status": {"type": "string", "enum": list(STATUSES)},
        "documents": {"type": "array", "items": {
            "type": "object", "additionalProperties": False,
            "required": ["book", "page", "last_page", "quote", "date_as_written", "undated", "matched_fields", "form"],
            "properties": {"book": {"type": "integer"}, "page": {"type": "integer"}, "last_page": {"type": "integer"},
                           "quote": {"type": "string"}, "date_as_written": {"type": "string"}, "undated": {"type": "boolean"},
                           "matched_fields": {"type": "array", "items": {"type": "string"}},
                           "form": {"type": "string", "enum": ["original", "xerox", "typed copy", "not stated"]}}}},
        "mentions": {"type": "array", "items": {
            "type": "object", "additionalProperties": False, "required": ["book", "page", "quote", "what"],
            "properties": {"book": {"type": "integer"}, "page": {"type": "integer"}, "quote": {"type": "string"}, "what": {"type": "string"}}}},
        "near_misses": {"type": "array", "items": {
            "type": "object", "additionalProperties": False, "required": ["book", "page", "quote", "date_as_written", "reason"],
            "properties": {"book": {"type": "integer"}, "page": {"type": "integer"}, "quote": {"type": "string"},
                           "date_as_written": {"type": "string"}, "reason": {"type": "string"}}}},
        "ocr_uncertain": {"type": "boolean"},
        "searched_for": {"type": "array", "items": {"type": "string"}},
        "reason": {"type": "string"},
    },
}


def article_block(item: dict[str, Any], keys: dict[str, Any], rejected: list[dict[str, Any]]) -> str:
    lines = [
        "THE ARTICLE",
        f"Seizure memo: {item['memo_no']}" + (f" (the memo itself was made on {item['memo_date_as_written']}: this is NOT the date of the article)"
                                               if item.get("memo_date_as_written") else ""),
        f"Item number in the memo: {item['item_no_as_written']}",
        f"Kind (read by keyword): {item['item_kind']}",
        f"Line as written in the memo (file {item['listed_file']}, page {item['page_ref']}):",
        f"  {item['description']}",
        f"Date written in the line: {keys['dates_written'] or 'not stated'}",
        "Numbers read from the line: " + (", ".join(f"{n['kind'].replace('_', ' ')} {n['written']}" for n in keys["numbers"]) or "none"),
        "Marks read from the line: " + (", ".join(keys["marks"]) or "none"),
    ]
    if rejected:
        lines.append("Papers a person of the office REJECTED for this article (never FOUND): "
                     + "; ".join(f"book {r['book_id']} pages {r['page_start']}-{r['page_end']}" for r in rejected))
    return "\n".join(lines)


def pages_block(chosen: list[Page], chars: int) -> str:
    parts = []
    for p in chosen:
        body = p.text if len(p.text) <= chars else p.text[:chars] + "\n[... the rest of this page was not sent]"
        parts.append(f"[[book {p.book_id} page {p.file_page} | file {p.file_name} | label {p.label or 'none'}]]\n{body}")
    return "<papers>\n" + "\n\n".join(parts) + "\n</papers>" if parts else "<papers>\n(no page of the case carries any key of this article)\n</papers>"


# --------------------------------------------------------------------------- the check of the model's answer (pure)
def _doc_pages(pages: dict[tuple[int, int], Page], book: int, first: int, last: int) -> list[Page]:
    last = max(first, min(last or first, first + MAX_DOC_PAGES - 1))
    return [pages[(book, fp)] for fp in range(first, last + 1) if (book, fp) in pages]


def verify_document(doc: dict[str, Any], keys: dict[str, Any], pages: dict[tuple[int, int], Page], sent: set[tuple[int, int]],
                    rejected: set[tuple[int, int]]) -> dict[str, Any]:
    """The exact rules a document the model calls FOUND must pass. Returns {ok, why, fields, undated, failure} where
    failure is 'date' (another date: a near miss), 'rejected' (a person rejected it) or 'doubt' (a person decides). Pure."""
    where = (doc["book"], doc["page"])
    if where not in sent or where not in pages:
        return {"ok": False, "failure": "doubt", "why": f"book {doc['book']} page {doc['page']} was not among the pages read"}
    if where in rejected:
        return {"ok": False, "failure": "rejected", "why": "a person of the office rejected this paper for this article"}
    span = _doc_pages(pages, doc["book"], doc["page"], doc.get("last_page") or doc["page"])
    if not any(quote_on_page(doc["quote"], p.text) for p in span):
        return {"ok": False, "failure": "doubt", "why": "the quoted words are not on the page"}
    hits: dict[str, list[str]] = {}
    for p in span:
        for k, v in keys_on(p, keys).items():
            hits.setdefault(k, [])
            hits[k] += [x for x in v if x not in hits[k]]
    hard = [k for k in ("number", "mark") if hits.get(k)] + (["amount with the party"] if hits.get("amount") and hits.get("party") else [])
    if not hard:
        return {"ok": False, "failure": "doubt", "why": "no number, mark, or amount with the party of the article is written on the document",
                "fields": hits}
    on_doc = set().union(*(p.dates for p in span)) if span else set()
    written = {d.value.isoformat() for d in find_dates(ascii_digits(doc.get("date_as_written") or ""))}
    others = [k for k in ("party", "bank", "amount") if hits.get(k)] + (["a second number"] if len(hits.get("number", [])) > 1 else [])
    if keys.get("pages_stated") and len(span) == keys["pages_stated"]:
        others.append("number of pages")
    memo_dates = keys["dates"]
    if written and not written & on_doc:
        return {"ok": False, "failure": "doubt", "why": f"the date given ({doc['date_as_written']}) is not written on the document", "fields": hits}
    if memo_dates and memo_dates & (written or on_doc):
        return {"ok": True, "why": "date agrees", "fields": hits, "hard": hard, "undated": False}
    if memo_dates and written:
        return {"ok": False, "failure": "date", "why": f"the document is dated {doc['date_as_written']}; the memo gives {', '.join(sorted(memo_dates))}",
                "fields": hits}
    if memo_dates and on_doc:
        # the model called it undated, but dates stand on the page: a person looks (R8)
        return {"ok": False, "failure": "doubt", "why": f"the document shows dates ({', '.join(sorted(on_doc)[:4])}) but not the memo date", "fields": hits}
    # undated document, or no memo date: rule R3 c / d
    if len(hard) + len([o for o in others if o not in hard]) < 2:
        return {"ok": False, "failure": "doubt", "why": "an undated document needs a hard key AND one more agreeing field", "fields": hits}
    return {"ok": True, "why": "undated: matched on " + ", ".join(dict.fromkeys(hard + others)), "fields": hits, "hard": hard, "undated": True,
            "memo_date_not_stated": not memo_dates}


def verify_proof(doc: dict[str, Any], keys: dict[str, Any], pages: dict[tuple[int, int], Page], sent: set[tuple[int, int]],
                 rejected: set[tuple[int, int]]) -> dict[str, Any]:
    """The full read (D-45): ALIP's own key and date checks are OFF; the model applied rules R1-R9. Only proof is checked:
    the page exists and was read, the quoted words stand on it (or on the document's next pages), and a person has not
    rejected that paper for this article. Pure."""
    where = (doc["book"], doc["page"])
    if where not in sent or where not in pages:
        return {"ok": False, "failure": "doubt", "why": f"book {doc['book']} page {doc['page']} was not among the pages read"}
    if where in rejected:
        return {"ok": False, "failure": "rejected", "why": "a person of the office rejected this paper for this article"}
    span = _doc_pages(pages, doc["book"], doc["page"], doc.get("last_page") or doc["page"])
    if not any(quote_on_page(doc["quote"], p.text) for p in span):
        return {"ok": False, "failure": "doubt", "why": "the quoted words are not on the page"}
    fields = ", ".join(doc.get("matched_fields") or []) or "the fields the model gave"
    if doc.get("undated"):
        return {"ok": True, "why": f"[document undated; matched on: {fields}] (read in full by the model; words verified on the page)", "undated": True}
    return {"ok": True, "why": f"matched on: {fields}" + (f"; dated {doc['date_as_written']}" if doc.get("date_as_written") else "")
            + " (read in full by the model; words verified on the page)", "undated": False}


def decide(answer: dict[str, Any] | None, keys: dict[str, Any], pages: dict[tuple[int, int], Page], sent: set[tuple[int, int]],
           rejected: set[tuple[int, int]], error: str | None = None, verify: Any = None) -> dict[str, Any]:
    """The article's position from the model's answer, after the checks (`verify`: the exact checks of D-44 by default,
    the proof-only check of the full read, D-45). Pure."""
    def ref(book: int, page: int) -> dict[str, Any]:
        p = pages.get((book, page))
        return {"book_id": book, "page": page, "file_name": p.file_name if p else None, "place": (p.book_kind if p else None)}

    if answer is None:
        return {"status": "NEEDS_PERSON", "documents": [], "mentions": [], "near_misses": [], "matched_on": None, "undated": False,
                "memo_date_not_stated": False, "ocr_uncertain": False, "reason": f"The model gave no answer ({error or 'unknown error'}). Check again later."}
    documents, near, doubts = [], [], []
    undated = no_memo_date = False
    for d in answer.get("documents", []):
        v = (verify or verify_document)(d, keys, pages, sent, rejected)
        entry = {**ref(d["book"], d["page"]), "last_page": max(d.get("last_page") or d["page"], d["page"]), "quote": d["quote"][:400],
                 "date_as_written": d.get("date_as_written") or "", "form": d.get("form"), "matched_fields": d.get("matched_fields") or [],
                 "keys_on_page": v.get("fields") or {}}
        if v["ok"]:
            entry["verified"] = v["why"]
            documents.append(entry)
            undated = undated or bool(v.get("undated"))
            no_memo_date = no_memo_date or bool(v.get("memo_date_not_stated"))
        elif v["failure"] in ("date", "rejected"):
            near.append({**entry, "reason": v["why"]})
        else:
            doubts.append({**entry, "reason": v["why"]})
    for n in answer.get("near_misses", []):
        p = pages.get((n["book"], n["page"]))
        if p is not None and quote_on_page(n["quote"], p.text):
            near.append({**ref(n["book"], n["page"]), "quote": n["quote"][:400], "date_as_written": n.get("date_as_written") or "", "reason": n["reason"][:300]})
    mentions = []
    for m in answer.get("mentions", []):
        p = pages.get((m["book"], m["page"]))
        if p is not None and (m["book"], m["page"]) in sent and quote_on_page(m["quote"], p.text):
            mentions.append({**ref(m["book"], m["page"]), "quote": m["quote"][:400], "what": m.get("what", "")[:200]})
    said = answer.get("status")
    ocr = bool(answer.get("ocr_uncertain"))
    reason = (answer.get("reason") or "").strip()[:1000]
    if documents:
        status = "FOUND"
        matched = "; ".join(f"book {d['book_id']} p. {d['page']}: {d['verified']}" for d in documents)
    elif said == "FOUND" and doubts:
        status, matched = "NEEDS_PERSON", None
        reason = (reason + " " if reason else "") + "The machine's check did not bear the FOUND out: " + "; ".join(d["reason"] for d in doubts[:3]) + "."
    elif said == "FOUND":
        status, matched = "NOT_FOUND", None
        reason = (reason + " " if reason else "") + "Every document put forward carries another date or was rejected by a person: see the near misses."
    elif said == "MENTION_ONLY" and mentions:
        status, matched = "MENTION_ONLY", None
    elif said == "MENTION_ONLY":
        status, matched = ("NEEDS_PERSON" if verify is verify_proof else "NOT_FOUND"), None
        reason = (reason + " " if reason else "") + "The place of the mention could not be verified on the page."
    elif said == "NEEDS_PERSON" or ocr:
        status, matched = "NEEDS_PERSON", None
    else:
        status, matched = "NOT_FOUND", None
    return {"status": status, "documents": documents, "mentions": mentions[:3], "near_misses": (near + doubts)[:6], "matched_on": matched,
            "undated": undated, "memo_date_not_stated": no_memo_date, "ocr_uncertain": ocr, "reason": reason or None,
            "candidates_for_person": doubts if status == "NEEDS_PERSON" else []}


# --------------------------------------------------------------------------- the database
def targets(conn: Connection, case_id: int, seizure_id: int | None) -> list[dict[str, Any]]:
    """The articles the button checks: every one that is not found (not supplied, rejected, likely, never tallied)."""
    return rows(conn, """
        SELECT si.id, si.description, si.item_kind, si.item_no_as_written, si.item_date, si.item_date_as_written, si.amount, si.details,
               si.book_id, si.page_ref, sz.id AS seizure_id, sz.memo_no, sz.memo_date_as_written, b.file_name AS listed_file,
               t.id AS tally_id, t.status
        FROM seized_item si JOIN seizure sz ON sz.id = si.seizure_id LEFT JOIN book b ON b.id = si.book_id
        LEFT JOIN tally t ON t.seized_item_id = si.id
        WHERE sz.case_id = :c AND (CAST(:s AS int) IS NULL OR sz.id = :s) AND NOT si.is_not_specified
          AND (t.id IS NULL OR t.status = ANY(:open))
        ORDER BY sz.id, si.page_ref, si.id""", {"c": case_id, "s": seizure_id, "open": list(OPEN)})


def _rejected(conn: Connection, tally_id: int | None) -> list[dict[str, Any]]:
    if tally_id is None:
        return []
    return rows(conn, """SELECT hi.book_id, hi.page_start, hi.page_end FROM tally_reference tr JOIN handover_item hi ON hi.id = tr.handover_item_id
                         WHERE tr.tally_id = :t AND tr.result = 'REJECTED' AND hi.book_id IS NOT NULL""", {"t": tally_id})


def _semantic_pages(conn: Connection, case_id: int, description: str) -> list[tuple[int, int]]:
    embedder = get_embedder()
    if not embedder.semantic:
        return []
    vec = embedder.embed(paper_text(description))
    found = rows(conn, """SELECT book_id, page_start FROM chunk WHERE case_id = :c AND level = 3 AND embedding IS NOT NULL AND embedder = :e
                          AND page_start IS NOT NULL ORDER BY embedding <=> CAST(:v AS vector) LIMIT 8""",
                 {"c": case_id, "e": embedder.name, "v": vector_literal(vec)})
    return list(dict.fromkeys((r["book_id"], r["page_start"]) for r in found))


def _handover_for(conn: Connection, case_id: int, pages: dict[tuple[int, int], Page], book_id: int, first: int, last: int) -> int:
    """The supplied paper that holds a found document: the existing one of the file that covers its first page, or a
    new one for exactly the document's pages (a paper the earlier stages never took as supplied, for example a page of
    the charge sheet labelled as another part)."""
    found = one(conn, """SELECT id FROM handover_item WHERE book_id = :b AND parent_item_id IS NULL AND page_start <= :p AND page_end >= :p
                         ORDER BY page_end - page_start, id LIMIT 1""", {"b": book_id, "p": first})
    if found:
        return int(found["id"])
    book = one(conn, "SELECT id, kind, received_on FROM book WHERE id = :b", {"b": book_id})
    assert book is not None
    supplementary = book["kind"] == "supplementary"
    event = one(conn, "SELECT id FROM handover_event WHERE book_id = :b ORDER BY id LIMIT 1", {"b": book_id})
    if event is None:
        event = one(conn, """INSERT INTO handover_event (case_id, handed_on, mode, book_id, created_by)
                             VALUES (:c, :d, :m, :b, 'rule:handover_event') RETURNING id""",
                    {"c": case_id, "d": book["received_on"], "m": "paper" if supplementary else "in_chargesheet_bundle", "b": book_id})
    assert event is not None
    last = max(first, last)
    doc = [(fp, paper_text(pages[(book_id, fp)].text)) for fp in range(first, last + 1) if (book_id, fp) in pages]
    whole = "\n".join(t for _, t in doc)
    kind = paper_kind(doc[0][1], classify_item_kind) if doc else "other"
    if kind in ("object", "vehicle"):
        kind = "other"                                      # a page is never the object itself
    head = " ".join(ln.strip() for ln in whole.splitlines() if ln.strip())[:600] or f"[file pages {first}-{last}]"
    own = own_facts(doc, kind)
    copy_kind, copy_words = read_copy_kind(whole[:3000])
    d, amounts = first_date(whole), find_amounts(whole)
    row = one(conn, """INSERT INTO handover_item (event_id, item_kind, copy_kind, description, pages, extra_fields, book_id, page_start, page_end,
                                                  copy_kind_evidence, item_date, amount, embedding, created_by)
                       VALUES (:e, :k, :ck, :descr, :pages, CAST(:x AS jsonb), :b, :ps, :pe, :cke, :d, :amt, CAST(:emb AS vector), 'rule:document_check')
                       RETURNING id""",
              {"e": event["id"], "k": kind, "ck": copy_kind, "descr": head, "pages": pages_label(first, last, supplementary),
               "x": json.dumps({"details": item_details(whole[:4000]), "own": own, "made_by": "the seizure item check (D-44)"}, ensure_ascii=False),
               "b": book_id, "ps": first, "pe": last, "cke": copy_words, "d": d.value if d else None, "amt": amounts[0].value if amounts else None,
               "emb": vector_literal(get_embedder().embed(whole[:6000] or head))})
    assert row is not None
    store_own_numbers(conn, int(row["id"]), own, book_id)
    return int(row["id"])


def apply_to_tally(conn: Connection, case_id: int, item: dict[str, Any], result: dict[str, Any], pages: dict[tuple[int, int], Page]) -> str:
    """The article's tally line after the check. Returns what was done."""
    tally = one(conn, "SELECT id, status, confirmed_by FROM tally WHERE seized_item_id = :s", {"s": item["id"]})
    if tally and tally["status"] in ("MATCHED", "PARTIAL"):
        return "already found: not changed"
    if tally:                                                # the machine's earlier pass-5 proposals are worked out afresh
        execute(conn, "DELETE FROM tally_reference WHERE tally_id = :t AND pass_no = 5 AND result IS DISTINCT FROM 'REJECTED'", {"t": tally["id"]})
    docs, result_kind = result["documents"], "MATCHED"
    if result["status"] == "NEEDS_PERSON" and result.get("candidates_for_person"):
        docs, result_kind = [d for d in result["candidates_for_person"] if (d["book_id"], d["page"]) in pages], "PROBABLE"
    elif result["status"] != "FOUND":
        docs = []
    if not docs:
        if tally and tally["status"] == "PROBABLE" and not one(conn, """SELECT 1 AS x FROM tally_reference WHERE tally_id = :t
                                                                           AND result IS DISTINCT FROM 'REJECTED'""", {"t": tally["id"]}):
            execute(conn, """UPDATE tally SET status = 'NOT_SUPPLIED', handover_item_id = NULL, pass_no = NULL, similarity = NULL, missing_pages = NULL,
                                              matched_on = NULL, supplied_text = NULL, confirmed_by = NULL WHERE id = :t""", {"t": tally["id"]})
            return "the earlier likely match is gone: not found"
        if tally is None:
            execute(conn, """INSERT INTO tally (seized_item_id, status, seized_text) VALUES (:s, 'NOT_SUPPLIED', :st)""",
                    {"s": item["id"], "st": item["description"]})
        return "not changed"
    first_hi: int | None = None
    on = []
    for d in docs:
        hid = _handover_for(conn, case_id, pages, d["book_id"], d["page"], d.get("last_page") or d["page"])
        first_hi = first_hi or hid
        why = (f"the document check (rules R1-R9): file p. {d['page']}" + (f"-{d['last_page']}" if d.get("last_page", d["page"]) != d["page"] else "")
               + f": {d.get('verified') or d.get('reason')}; words: “{d['quote'][:160]}”")
        on.append(why)
        if tally is None:
            tally = one(conn, "INSERT INTO tally (seized_item_id, handover_item_id, status, pass_no, matched_on, seized_text) "
                              "VALUES (:s, :h, :st, 5, :on, :stext) RETURNING id, status, confirmed_by",
                        {"s": item["id"], "h": hid, "st": result_kind, "on": why[:2000], "stext": item["description"]})
            assert tally is not None
        execute(conn, """INSERT INTO tally_reference (tally_id, handover_item_id, pass_no, matched_on, result) VALUES (:t, :h, 5, :on, :r)
                         ON CONFLICT (tally_id, handover_item_id) DO UPDATE SET pass_no = 5, matched_on = :on, result = :r, similarity = NULL
                         WHERE tally_reference.result IS DISTINCT FROM 'REJECTED' AND tally_reference.result IS DISTINCT FROM 'MATCHED'""",
                {"t": tally["id"], "h": hid, "on": why[:2000], "r": result_kind})
    supplied = one(conn, "SELECT description FROM handover_item WHERE id = :h", {"h": first_hi})
    assert tally is not None
    execute(conn, """UPDATE tally SET status = :st, handover_item_id = :h, pass_no = 5, similarity = NULL, missing_pages = NULL, matched_on = :on,
                                      seized_text = :stext, supplied_text = :htext, confirmed_by = NULL WHERE id = :t""",
            {"st": result_kind, "h": first_hi, "on": " | ".join(on)[:4000], "stext": item["description"],
             "htext": supplied["description"] if supplied else None, "t": tally["id"]})
    return "found: matched on pass 5" if result_kind == "MATCHED" else "a likely match for a person to decide"


def _image_blocks(conn: Connection, case_id: int, chosen: list[Page], record: list[dict[str, Any]], n: int) -> tuple[list[dict[str, Any]], list[str]]:
    """The scans of the likeliest pages (R8), as image blocks, each named by its book and page."""
    if n <= 0 or not chosen:
        return [], []
    import pymupdf

    best = sorted(record, key=lambda r: -r["score"])[:n]
    out: list[dict[str, Any]] = []
    opened: list[str] = []
    for r in best:
        book = one(conn, "SELECT case_id, sha256 FROM book WHERE id = :b", {"b": r["book_id"]})
        if not book:
            continue
        try:
            with pymupdf.open(original_path(book["case_id"], book["sha256"])) as doc:
                jpg = doc[r["page"] - 1].get_pixmap(dpi=150).tobytes("jpg", jpg_quality=80)
        except Exception as exc:                            # a scan that cannot be opened: said in the search record
            opened.append(f"book {r['book_id']} p. {r['page']}: scan not opened ({type(exc).__name__})")
            continue
        out.append({"type": "text", "text": f"Scan of book {r['book_id']} page {r['page']}:"})
        out.append({"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": base64.standard_b64encode(jpg).decode("ascii")}})
        opened.append(f"book {r['book_id']} p. {r['page']}")
    return out, opened


def run(run_id: int, job_id: int | None = None) -> dict[str, Any]:
    """One run of the check (a button). The run says how: `gathered` (D-46: ALIP gathers the pages by its loose rules, the
    model reads them five articles at a time and decides), `full_read` (D-45: the model reads every page; ALIP's search
    and key checks are off) or `rules_search` (D-44: ALIP chooses the pages strictly and checks the keys)."""
    s = get_settings()
    with unit_of_work("system:seizure_check") as conn:
        r = one(conn, "SELECT * FROM seizure_check_run WHERE id = :r", {"r": run_id})
        assert r is not None
        effort = s.llm_effort_check if r["method"] == "rules_search" else s.llm_effort_locate
        execute(conn, "UPDATE seizure_check_run SET status = 'running', model = :m, effort = :e WHERE id = :r",
                {"m": llm.model_name(), "e": effort, "r": run_id})
    if r["method"] == "full_read":
        return _run_full_read(r, job_id)
    if r["method"] == "gathered":
        return _run_gathered(r, job_id)
    return _run_rules_search(r, job_id)


def _run_rules_search(r: dict[str, Any], job_id: int | None) -> dict[str, Any]:
    s = get_settings()
    run_id, case_id, seizure_id = r["id"], r["case_id"], r["seizure_id"]
    work: list[dict[str, Any]] = []
    with unit_of_work("system:seizure_check") as conn:
        pages, memo = load_pages(conn, case_id)
        items = targets(conn, case_id, seizure_id)
        ids: dict[int, list[dict[str, Any]]] = {}
        for x in rows(conn, """SELECT d.seized_item_id, d.id_kind, d.value_norm, d.value_as_written FROM doc_identifier d
                               JOIN seized_item si ON si.id = d.seized_item_id JOIN seizure sz ON sz.id = si.seizure_id WHERE sz.case_id = :c""", {"c": case_id}):
            ids.setdefault(x["seized_item_id"], []).append(x)
        for it in items:
            keys = item_keys(it, ids.get(it["id"], []))
            rejected = _rejected(conn, it["tally_id"])
            semantic = _semantic_pages(conn, case_id, it["description"] or "")
            chosen, record = choose_pages(keys, pages, memo, semantic, s.check_pages_per_item)
            images, opened = _image_blocks(conn, case_id, chosen, record, s.check_images_per_item)
            content = [{"type": "text", "text": article_block(it, keys, rejected)}, {"type": "text", "text": pages_block(chosen, s.check_chars_per_page)}, *images]
            rejected_pages = {(x["book_id"], fp) for x in rejected for fp in range(x["page_start"], x["page_end"] + 1)}
            search = {"method": "rules_search",
                      "looked_for": {"numbers": [n["written"] for n in keys["numbers"]], "marks": keys["marks"], "dates": sorted(keys["dates"]),
                                     "amounts": [str(a) for a in sorted(keys["amounts"])], "names": sorted(keys["names"])[:12], "bank": keys["bank"],
                                     "description": "by meaning" if semantic else "not by meaning (no model that understands meaning)"},
                      "pages_in_case": len(pages), "memo_pages_not_searched": len(memo), "pages_read": record, "scans_opened": opened,
                      "chars_per_page_sent": s.check_chars_per_page}
            work.append({"item": it, "keys": keys, "sent": {p.key for p in chosen}, "rejected": rejected_pages, "search": search,
                         "memo_date_not_stated": not keys["dates"],
                         "call": {"content": content, "schema": SCHEMA, "effort": s.llm_effort_check, "max_tokens": 32000, "stable": RULES}})
        execute(conn, "UPDATE seizure_check_run SET items = :n WHERE id = :r", {"n": len(work), "r": run_id})
    if job_id is not None:
        progress.begin(job_id, "seizure_check")
    answers = llm.complete_many([w["call"] for w in work], on_wait=lambda d, t: progress.tick(d, t, "articles")) if work else []
    return _record(r, work, answers, pages, None, s.llm_effort_check)


def _record(r: dict[str, Any], work: list[dict[str, Any]], answers: Sequence[llm.LLMResult | None], pages: dict[tuple[int, int], Page], verify: Any,
            effort: str) -> dict[str, Any]:
    """Every article's position, its proof and its search record; the tally line that follows; the run's numbers.
    `answers[i]` None: the article was not put to the model (the full read found no place for it); its result is ready."""
    run_id, case_id = r["id"], r["case_id"]
    counts = dict.fromkeys(STATUSES, 0)
    tally_changes: dict[str, int] = {}
    failed = 0
    for w, res in zip(work, answers, strict=True):
        try:
            with unit_of_work("system:seizure_check") as conn:
                if res is not None:
                    execute(conn, """INSERT INTO llm_call (case_id, purpose, model, input_tokens, output_tokens, stop_reason, rows_returned, rows_kept, error,
                                                          cache_read_tokens, cache_write_tokens)
                                     VALUES (:c, 'seizure_check', :m, :i, :o, :st, :ret, :kept, :e, :cr, :cw)""",
                            {"c": case_id, "m": res.model, "i": res.input_tokens, "o": res.output_tokens, "st": res.stop_reason,
                             "ret": len((res.data or {}).get("documents", [])), "kept": 0, "e": res.error, "cr": res.cache_read_tokens, "cw": res.cache_write_tokens})
                    result = decide(res.data, w["keys"], pages, w["sent"], w["rejected"], res.error, verify)
                    if w.get("unread_parts") and result["status"] in ("NOT_FOUND", "MENTION_ONLY"):
                        # a part of the case was not read for this article: "not found" would not be true of the whole case
                        result = {**result, "status": "NEEDS_PERSON", "reason": (result["reason"] or "") + f" Part(s) {', '.join(map(str, w['unread_parts']))} of the case "
                                  "could not be read for this article, so it is not called not found. Check again."}
                    if res.data is None:
                        failed += 1
                    search = {**w["search"], "model_searched_for": (res.data or {}).get("searched_for", []), "model_said": (res.data or {}).get("status")}
                    model = res.model
                else:
                    result, search, model = w["result"], w["search"], llm.model_name()
                execute(conn, """INSERT INTO seizure_check (run_id, seized_item_id, status, documents, mentions, near_misses, matched_on, undated,
                                                          memo_date_not_stated, ocr_uncertain, reason, search, model, created_by)
                                 VALUES (:r, :s, :st, CAST(:docs AS jsonb), CAST(:men AS jsonb), CAST(:near AS jsonb), :on, :und, :nomemo, :ocr, :why,
                                         CAST(:search AS jsonb), :m, :by)
                                 ON CONFLICT (run_id, seized_item_id) DO NOTHING""",
                        {"r": run_id, "s": w["item"]["id"], "st": result["status"], "docs": json.dumps(result["documents"], ensure_ascii=False, default=str),
                         "men": json.dumps(result["mentions"], ensure_ascii=False, default=str), "near": json.dumps(result["near_misses"], ensure_ascii=False, default=str),
                         "on": result["matched_on"], "und": result["undated"], "nomemo": bool(result["memo_date_not_stated"] or w["memo_date_not_stated"]),
                         "ocr": result["ocr_uncertain"], "why": result["reason"], "search": json.dumps(search, ensure_ascii=False, default=str),
                         "m": model, "by": f"llm:{model}"})
                done = apply_to_tally(conn, case_id, w["item"], result, pages)
                tally_changes[done] = tally_changes.get(done, 0) + 1
                counts[result["status"]] += 1
        except Exception:                                    # one article's failure does not lose the others
            log.exception("seizure check: article %s not recorded", w["item"]["id"])
            failed += 1
    stats = {"articles": len(work), **{k.lower(): v for k, v in counts.items()}, "model_answers_missing": failed, "tally": tally_changes,
             "model": llm.model_name(), "effort": effort, **(r.get("_extra_stats") or {})}
    with unit_of_work("system:seizure_check") as conn:
        if counts["FOUND"] or tally_changes:
            from app.pipeline.s11_tally import _refresh_unlisted, suggest_m33_status

            _refresh_unlisted(conn, case_id)                 # a paper now found for an article is no longer "in no memo"
            suggest_m33_status(conn, case_id)
        execute(conn, "UPDATE seizure_check_run SET status = 'done', finished_at = now(), stats = CAST(:st AS jsonb) WHERE id = :r",
                {"st": json.dumps(stats, default=str), "r": run_id})
    return stats


# --------------------------------------------------------------------------- the full read (D-45)
LOCATE_RULES = """You are given ONE PART of all the pages of an Indian criminal case (the charge sheets and the documents the police
handed over later), and the seized articles of ONE seizure memo of that case. Read every page of the part.

For each article, list EVERY place in this part where:
- document: the article ITSELF is (the paper, statement, ledger, book, file, cheque ... that the memo line describes), in
  any form: original, xerox or typed copy;
- mention: the article is only named, in a register, ledger, report, index, list, letter or statement, and the page is
  not the article itself;
- near_miss: a paper that comes close but differs in an identity field (another date or period, another account or book
  number, another amount, another party).

Look by every identity field, together: exhibit / article marks; cheque, contract-note, account and book numbers (also
spaced, hyphenated, broken over lines, inside brackets, with or without leading zeros, in Devanagari digits); amounts;
dates and periods in any written form (5.3.01 = 05/03/2001 = 5 March 2001); financial years such as (99-00) or
(2000-2001); parties, companies and banks with their spellings and short forms; the description and the number of pages.
The date that counts is the one written in the article's own line, never the date on which the memo was made; for a
ledger or statement compare the dates of its entries, not only its heading. Exhibit or article marks in a series that
follows the memo's item numbers ("Art 1878 A-1" ... "A-5") point to the item of that number: list such papers as
documents.
Search in English, Hindi and Marathi. Follow continuation pages: a document that runs over several pages is one place,
from its first page (page) to its last (last_page).

The pages of the seizure memos themselves are left out: a memo's own line is never the article (rule R1).

Rules of the answer:
- Cite a page only by the book and page of its marker [[book B page P | file NAME]]. Never guess a page.
- quote: words copied character for character from that page (at most 300 characters) that show why it is this place.
- date_as_written: the date or period written on the place, as written; "" if none.
- note: one short sentence: what the place is and what agrees or differs.
- Do not decide FOUND or NOT FOUND here: a second reading applies the office's rules R1 to R9. List candidates
  generously, but never invent one. An article with no place in this part gets an empty list.
- Answer for every article by its tag (A1, A2 ...)."""

LOCATE_SCHEMA: dict[str, Any] = {
    "type": "object", "additionalProperties": False, "required": ["articles"],
    "properties": {"articles": {"type": "array", "items": {
        "type": "object", "additionalProperties": False, "required": ["tag", "places"],
        "properties": {"tag": {"type": "string"}, "places": {"type": "array", "items": {
            "type": "object", "additionalProperties": False, "required": ["book", "page", "last_page", "kind", "quote", "date_as_written", "note"],
            "properties": {"book": {"type": "integer"}, "page": {"type": "integer"}, "last_page": {"type": "integer"},
                           "kind": {"type": "string", "enum": ["document", "mention", "near_miss"]}, "quote": {"type": "string"},
                           "date_as_written": {"type": "string"}, "note": {"type": "string"}}}}}}}},
}
KIND_WEIGHT = {"document": 3, "mention": 2, "near_miss": 1, "asked": 1}


def split_parts(pages: dict[tuple[int, int], Page], memo: set[tuple[int, int]], max_chars: int) -> list[list[Page]]:
    """Every page of the case except the memos' own pages, in file order, cut into parts of at most `max_chars`
    characters of page text. A page is never cut. Pure."""
    parts: list[list[Page]] = [[]]
    size = 0
    for key in sorted(pages):
        if key in memo:
            continue
        p = pages[key]
        n = len(p.text) + 80
        if parts[-1] and size + n > max_chars:
            parts.append([])
            size = 0
        parts[-1].append(p)
        size += n
    return [x for x in parts if x]


def part_block(part: list[Page], k: int, of: int) -> str:
    body = "\n\n".join(f"[[book {p.book_id} page {p.file_page} | file {p.file_name}]]\n{p.text}" for p in part)
    return f"PART {k} OF {of} OF THE PAGES OF THE CASE\n<papers>\n{body}\n</papers>"


def memo_block(memo_no: str, memo_date: str | None, articles: list[dict[str, Any]]) -> str:
    lines = [f"SEIZURE MEMO {memo_no}" + (f" (made on {memo_date}: NOT the date of any article; an article's date is the one in its own line)" if memo_date else ""),
             "Its articles (tag: item number: the line as written):"]
    lines += [f"A{i + 1}: item {a['item_no_as_written']}: {a['description']}" for i, a in enumerate(articles)]
    return "\n".join(lines)


FIRST_FULL = "A first reading of EVERY page of the case found these places (check each one yourself on the pages below):"
FIRST_GATHERED = ("A first reading of the pages gathered for this article found these places, and asked for some papers to be opened "
                  "(check each one yourself on the pages below):")


def plain_article_block(item: dict[str, Any], places: list[dict[str, Any]], rejected: list[dict[str, Any]], first: str = FIRST_FULL) -> str:
    """The article as the memo writes it and the places the full read found: nothing read by ALIP's rules (D-45)."""
    lines = [
        "THE ARTICLE",
        f"Seizure memo: {item['memo_no']}" + (f" (the memo itself was made on {item['memo_date_as_written']}: this is NOT the date of the article)"
                                               if item.get("memo_date_as_written") else ""),
        f"Item number in the memo: {item['item_no_as_written']}",
        f"Line as written in the memo (file {item['listed_file']}, page {item['page_ref']}):",
        f"  {item['description']}",
        "",
        first,
    ]
    lines += [f"- book {p['book']} page {p['page']}" + (f"-{p['last_page']}" if p.get("last_page", p["page"]) != p["page"] else "")
              + f" ({p['kind'].replace('_', ' ')}): {p['note']}" for p in places]
    if rejected:
        lines.append("Papers a person of the office REJECTED for this article (never FOUND): "
                     + "; ".join(f"book {r['book_id']} pages {r['page_start']}-{r['page_end']}" for r in rejected))
    return "\n".join(lines)


def _second_reading(case_id: int, items: list[dict[str, Any]], places: dict[int, list[dict[str, Any]]], pages: dict[tuple[int, int], Page],
                    memo: set[tuple[int, int]], rejected_of: dict[int, list[dict[str, Any]]], nothing: Any, searched: Any, first: str,
                    unread: dict[int, list[int]], most_pages: int) -> tuple[list[dict[str, Any]], list[llm.LLMResult | None], int]:
    """Each article with places, read again BY ITSELF with those pages and their scans, by rules R1-R9. An article with no
    place at all keeps the answer `nothing(article)` gives. Returns the work, its answers and how many were read again."""
    s = get_settings()
    work: list[dict[str, Any]] = []
    calls: list[dict[str, Any]] = []
    with unit_of_work("system:seizure_check") as conn:
        for it in items:
            found = sorted(places[it["id"]], key=lambda p: (-KIND_WEIGHT[p["kind"]], p["book"], p["page"]))
            rejected = rejected_of[it["id"]]
            rejected_pages = {(x["book_id"], fp) for x in rejected for fp in range(x["page_start"], x["page_end"] + 1)}
            search = {**searched(it), "places_found": found}
            base = {"item": it, "keys": {}, "rejected": rejected_pages, "memo_date_not_stated": not it.get("item_date_as_written")}
            if not found:
                status, reason = nothing(it)
                result: dict[str, Any] = {"status": status, "documents": [], "mentions": [], "near_misses": [], "matched_on": None, "undated": False,
                                          "memo_date_not_stated": False, "ocr_uncertain": False, "reason": reason}
                work.append({**base, "sent": set(), "search": {**search, "pages_read": []}, "result": result})
                continue
            send: list[tuple[int, int]] = []
            for pl in found:
                for fp in range(pl["page"], pl["last_page"] + 2):           # the place and the page after it (a continuation)
                    key = (pl["book"], fp)
                    if key in pages and key not in memo and key not in send:
                        send.append(key)
            left_out = len(send) - most_pages
            if left_out > 0:
                search["pages_not_sent_for_length"] = left_out
            send = send[:most_pages]
            chosen = [pages[k] for k in sorted(send)]
            record = [{"book_id": k[0], "page": k[1], "score": max([KIND_WEIGHT[p["kind"]] for p in found if p["book"] == k[0] and p["page"] <= k[1] <= p["last_page"]] or [0]),
                       "why": "a place the first reading found" if any(p["book"] == k[0] and p["page"] <= k[1] <= p["last_page"] for p in found) else "the page after a place"}
                      for k in sorted(send)]
            images, opened = _image_blocks(conn, case_id, chosen, record, s.check_images_per_item)
            content = [{"type": "text", "text": plain_article_block(it, found, rejected, first)}, {"type": "text", "text": pages_block(chosen, 10**9)}, *images]
            work.append({**base, "sent": set(send), "unread_parts": unread[it["id"]], "search": {**search, "pages_read": record, "scans_opened": opened}})
            calls.append({"content": content, "schema": SCHEMA, "effort": s.llm_effort_check, "max_tokens": 32000, "stable": RULES})
    answers_iter = iter(llm.complete_many(calls, on_wait=lambda d, t: progress.tick(d, t, "articles")) if calls else [])
    return work, [None if "result" in w else next(answers_iter) for w in work], len(calls)


def _run_full_read(r: dict[str, Any], job_id: int | None) -> dict[str, Any]:
    """Claude reads every page of the case (in parts) once for each seizure memo, lists the places of each article, and
    then reads each article again with its places by rules R1-R9. ALIP's own search, keys and date checks take no part."""
    s = get_settings()
    run_id, case_id, seizure_id = r["id"], r["case_id"], r["seizure_id"]
    with unit_of_work("system:seizure_check") as conn:
        pages, memo = load_pages(conn, case_id)
        items = targets(conn, case_id, seizure_id)
        rejected_of = {it["id"]: _rejected(conn, it["tally_id"]) for it in items}
        execute(conn, "UPDATE seizure_check_run SET items = :n WHERE id = :r", {"n": len(items), "r": run_id})
    parts = split_parts(pages, memo, s.check_part_chars)
    by_memo: dict[int, list[dict[str, Any]]] = {}
    for it in items:
        by_memo.setdefault(it["seizure_id"], []).append(it)
    # A memo's articles are asked about in groups of at most `check_articles_per_reading`: the answer for 70 articles at
    # once could run past the length an answer may have, and the whole part would be lost for all of them.
    size = max(1, s.check_articles_per_reading)
    groups = [arts[i:i + size] for arts in by_memo.values() for i in range(0, len(arts), size)]
    read_pages = {p.key for part in parts for p in part}
    # ---- step 1: every part, for every group. Part by part, so that the part stays in the prompt cache for the next group.
    places: dict[int, list[dict[str, Any]]] = {it["id"]: [] for it in items}
    unread: dict[int, list[int]] = {it["id"]: [] for it in items}
    not_exact = 0
    total, done_calls = len(parts) * len(groups), 0
    if job_id is not None:
        progress.begin(job_id, "seizure_check")
    # With more than one reading of a part the part is the cached text (written once at 1.25 times the price, read again at
    # a twentieth); with one reading it is sent as ordinary text and no cache premium is paid.
    cache_part = len(groups) > 1
    for k, part in enumerate(parts, start=1):
        block = part_block(part, k, len(parts))
        stable = LOCATE_RULES + "\n\n" + block if cache_part else LOCATE_RULES
        in_part = {p.key: p for p in part}
        queue = list(groups)
        while queue:
            arts = queue.pop(0)
            content = ([] if cache_part else [{"type": "text", "text": block}]) + [
                {"type": "text", "text": memo_block(arts[0]["memo_no"], arts[0]["memo_date_as_written"], arts)}]
            res = llm.complete_json(content, LOCATE_SCHEMA, effort=s.llm_effort_locate, max_tokens=64000, stable=stable)
            if res.data is None and res.stop_reason == "max_tokens" and len(arts) > 1:
                # the answer was cut off: the group is asked again in two halves (nothing of a cut-off answer is used)
                queue[:0] = [arts[: len(arts) // 2], arts[len(arts) // 2:]]
                total += 1
            elif res.data is None:
                res = llm.complete_json(content, LOCATE_SCHEMA, effort=s.llm_effort_locate, max_tokens=64000, stable=stable)   # once more
            done_calls += 1
            progress.tick(done_calls, total, "readings")
            tags = {f"A{i + 1}": a for i, a in enumerate(arts)}
            kept = 0
            if res.data is None:
                if not (res.stop_reason == "max_tokens" and len(arts) > 1):
                    for a in arts:
                        unread[a["id"]].append(k)
            else:
                answered: set[str] = set()
                for entry in res.data.get("articles", []):
                    art = tags.get(entry.get("tag", ""))
                    if art is None:
                        continue
                    answered.add(entry["tag"])
                    for pl in entry.get("places", []):
                        page = in_part.get((pl["book"], pl["page"]))
                        if page is None:
                            continue                          # a page that is not in this part: no place
                        exact = quote_on_page(pl["quote"], page.text)
                        not_exact += not exact
                        # a place whose quoted words are not exactly on the page is KEPT: the second reading looks at the page
                        # again, and if it cannot prove the place either, the article waits for a person (never a silent miss)
                        places[art["id"]].append({**pl, "last_page": max(pl.get("last_page") or pl["page"], pl["page"]), "part": k, "words_exact": exact})
                        kept += 1
                for tag, a in tags.items():                    # an article the answer left out was not looked for in this part
                    if tag not in answered:
                        unread[a["id"]].append(k)
            with unit_of_work("system:seizure_check") as conn:
                execute(conn, """INSERT INTO llm_call (case_id, purpose, model, input_tokens, output_tokens, stop_reason, rows_returned, rows_kept,
                                                      rows_discarded_no_proof, error, cache_read_tokens, cache_write_tokens)
                                 VALUES (:c, 'seizure_locate', :m, :i, :o, :st, :ret, :kept, 0, :e, :cr, :cw)""",
                        {"c": case_id, "m": res.model, "i": res.input_tokens, "o": res.output_tokens, "st": res.stop_reason,
                         "ret": sum(len(e.get("places", [])) for e in (res.data or {}).get("articles", [])), "kept": kept, "e": res.error,
                         "cr": res.cache_read_tokens, "cw": res.cache_write_tokens})
    # ---- step 2: each article with places, read again with those pages and their scans, by rules R1-R9
    def nothing(it: dict[str, Any]) -> tuple[str, str]:
        if unread[it["id"]]:
            return "NEEDS_PERSON", (f"Part(s) {', '.join(map(str, unread[it['id']]))} of the case could not be read by the model for this memo; "
                                    "nothing was found in the other parts. Check again.")
        return "NOT_FOUND", (f"Claude read every page of the case ({len(read_pages)} pages, in {len(parts)} parts; the seizure memos' own pages left out) "
                             "and found no place where this article is, is mentioned, or nearly matches.")

    def searched(it: dict[str, Any]) -> dict[str, Any]:
        return {"method": "full_read", "parts": len(parts), "pages_read_in_full": len(read_pages), "memo_pages_left_out": len(memo),
                "parts_not_read": unread[it["id"]]}

    work, answers, put = _second_reading(case_id, items, places, pages, memo, rejected_of, nothing, searched, FIRST_FULL, unread, s.check_pages_per_article)
    r = {**r, "_extra_stats": {"method": "full_read", "parts": len(parts), "pages_read_in_full": len(read_pages), "readings": total,
                               "places_words_not_exact_on_page": not_exact, "articles_put_to_second_reading": put}}
    return _record(r, work, answers, pages, verify_proof, s.llm_effort_check)


# --------------------------------------------------------------------------- ALIP gathers, Claude decides (D-46)
GATHER_RULES = """You look for seized articles of an Indian criminal case in the case's own papers. You are given:
1. THE LIST OF ALL PAPERS of the case (one line each: book, pages, file name, how the paper begins);
2. PAGES GATHERED by the office's computer for a few articles (at most five) of ONE seizure memo. The computer gathers
   loosely: many of these pages have nothing to do with the articles. It decides nothing. You decide;
3. the articles, as the memo writes them.

Read every page given, for every article. For each article list every place where:
- document: the article ITSELF is (the paper, statement, ledger, book, file, cheque ... that the memo line describes), in
  any form: original, xerox or typed copy;
- mention: the article is only named, in a register, ledger, report, index, list, letter or statement, and the page is
  not the article itself;
- near_miss: a paper that comes close but differs in an identity field (another date or period, another account or book
  number, another amount, another party).

Look by every identity field, together: exhibit / article marks; cheque, contract-note, account and book numbers (also
spaced, hyphenated, broken over lines, with or without leading zeros, in Devanagari digits); amounts; dates and periods in
any written form (5.3.01 = 05/03/2001 = 5 March 2001); parties, companies and banks with their spellings and short forms;
the description and the number of pages; the sheet numbers the memo gives ("Page Nos. 26, 27, 28"), which are often written
by hand at the top of the papers. Two names for the same paper count as the same paper (a statement of amounts invested
with a bank and that bank's ledger account; a bank reconciliation statement and a reconciliation certificate).
The date that counts is the one written in the article's own line, never the date on which the memo was made; for a ledger
or statement compare the dates of its entries, not only its heading. Exhibit or article marks in a series that follows the
memo's item numbers ("Art 1878 A-1" ... "A-5") point to the item of that number. The articles of the memo already found
are shown with their place: they show the memo's mark series and where its papers lie in the files.
Search in English, Hindi and Marathi. Follow continuation pages: a document that runs over several pages is one place, from
its first page (page) to its last (last_page).

ASK FOR WHAT IS MISSING. The gathered pages may not hold the right paper. Go through THE LIST OF ALL PAPERS for every
article: when a paper of the list could be the article, or could hold it, and its pages are not among those given, put it
in open_papers (book, first page, last page: at most 12 pages for one paper, the pages most worth opening) with the reason.
Those pages will be opened and the article read again. Ask generously; an article that is neither found nor asked for is
recorded as not found.

Rules of the answer:
- Cite a page only by the book and page of its marker [[book B page P | file NAME]]. Never guess a page.
- quote: words copied character for character from that page (at most 300 characters) that show why it is this place.
- date_as_written: the date or period written on the place, as written; "" if none.
- note: one short sentence: what the place is and what agrees or differs.
- Do not decide FOUND or NOT FOUND here: a second reading of each article by itself applies the office's rules R1 to R9.
  Never invent a place.
- The pages of the seizure memos themselves are left out: a memo's own line is never the article (rule R1).
- Answer for EVERY article by its tag (A1, A2 ...), also for one with no place and nothing to open."""

_PLACES = LOCATE_SCHEMA["properties"]["articles"]["items"]["properties"]["places"]
GATHER_SCHEMA: dict[str, Any] = {
    "type": "object", "additionalProperties": False, "required": ["articles"],
    "properties": {"articles": {"type": "array", "items": {
        "type": "object", "additionalProperties": False, "required": ["tag", "places", "open_papers"],
        "properties": {"tag": {"type": "string"}, "places": _PLACES, "open_papers": {"type": "array", "items": {
            "type": "object", "additionalProperties": False, "required": ["book", "first_page", "last_page", "reason"],
            "properties": {"book": {"type": "integer"}, "first_page": {"type": "integer"}, "last_page": {"type": "integer"}, "reason": {"type": "string"}}}}}}}},
}
ASKED_PAGES = 12                                         # pages of one asked-for paper that are opened


def _found_before(conn: Connection, case_id: int) -> dict[int, list[dict[str, Any]]]:
    """{memo: its articles already found, with the pages of their papers}: what the search learns the memo's mark series
    and the place of its papers from, and what the model is shown as context."""
    out: dict[int, list[dict[str, Any]]] = {}
    for x in rows(conn, """SELECT sz.id AS seizure_id, si.id, si.item_no_as_written, si.description, hi.book_id, hi.page_start, hi.page_end, tr.matched_on
                           FROM tally t JOIN tally_reference tr ON tr.tally_id = t.id AND tr.result = 'MATCHED' JOIN handover_item hi ON hi.id = tr.handover_item_id
                           JOIN seized_item si ON si.id = t.seized_item_id JOIN seizure sz ON sz.id = si.seizure_id
                           WHERE sz.case_id = :c AND t.status IN ('MATCHED', 'PARTIAL') AND hi.book_id IS NOT NULL AND hi.page_start IS NOT NULL
                           ORDER BY sz.id, si.page_ref, si.id, tr.id""", {"c": case_id}):
        m = re.search(r"file p\. (\d+)(?:-(\d+))?", x["matched_on"] or "")        # the document's own pages, when the check recorded them
        x["first"], x["last"] = (int(m.group(1)), int(m.group(2) or m.group(1))) if m else (x["page_start"], x["page_end"])
        out.setdefault(x["seizure_id"], []).append(x)
    return out


def _meaning_pages(conn: Connection, case_id: int, item_id: int) -> list[tuple[int, int]]:
    """The pages nearest in meaning to the article, nearest first, by the vectors already stored (no model is run).
    `+ 0`: every stored piece is compared, not only those an index happens to visit."""
    embedder = get_embedder()
    if not embedder.semantic:
        return []
    found = rows(conn, """SELECT ch.book_id, ch.page_start, ch.page_end FROM chunk ch, seized_item si
                          WHERE si.id = :i AND si.embedding IS NOT NULL AND ch.case_id = :c AND ch.level = 3 AND ch.embedding IS NOT NULL AND ch.embedder = :e
                            AND ch.page_start IS NOT NULL
                          ORDER BY (ch.embedding <=> si.embedding) + 0 LIMIT 120""", {"i": item_id, "c": case_id, "e": embedder.name})
    return list(dict.fromkeys((r["book_id"], fp) for r in found for fp in range(r["page_start"], (r["page_end"] or r["page_start"]) + 1)))


def gather_for(conn: Connection, case_id: int, items: list[dict[str, Any]], pages: dict[tuple[int, int], Page], memo: set[tuple[int, int]],
               found: dict[int, list[dict[str, Any]]], limit: int) -> tuple[dict[int, dict[str, Any]], str]:
    """ALIP's part (D-46): the pages of every article by the loose rules, and the list of all papers of the case."""
    papers = rows(conn, """SELECT h.book_id, h.page_start, h.page_end FROM handover_item h JOIN book b ON b.id = h.book_id
                           WHERE b.case_id = :c AND h.parent_item_id IS NULL AND h.page_start IS NOT NULL AND h.page_end IS NOT NULL""", {"c": case_id})
    ready = loose_search.make_ready(pages, memo, papers)
    ids: dict[int, list[dict[str, Any]]] = {}
    for x in rows(conn, """SELECT d.seized_item_id, d.id_kind, d.value_norm, d.value_as_written FROM doc_identifier d
                           JOIN seized_item si ON si.id = d.seized_item_id JOIN seizure sz ON sz.id = si.seizure_id WHERE sz.case_id = :c""", {"c": case_id}):
        ids.setdefault(x["seized_item_id"], []).append(x)
    order: dict[int, int] = {}
    for x in rows(conn, """SELECT si.id, row_number() OVER (PARTITION BY si.seizure_id ORDER BY si.page_ref, si.id) AS n
                           FROM seized_item si JOIN seizure sz ON sz.id = si.seizure_id WHERE sz.case_id = :c""", {"c": case_id}):
        order[x["id"]] = int(x["n"])
    out: dict[int, dict[str, Any]] = {}
    for it in items:
        known = found.get(it["seizure_id"], [])
        series = loose_search.memo_series(ready, [(k["item_no_as_written"], [(k["book_id"], fp) for fp in range(k["first"], min(k["last"], k["first"] + 5) + 1)])
                                                  for k in known])
        beside = loose_search.neighbours([(order[k["id"]], [(k["book_id"], k["first"]), *([(k["book_id"], k["last"])] if k["last"] - k["first"] < 12 else [])])
                                          for k in known if k["id"] in order], order.get(it["id"], 0))
        keys = item_keys(it, ids.get(it["id"], []))
        chosen, record, by_title = loose_search.gather(it, keys, ready, _meaning_pages(conn, case_id, it["id"]), series, limit, beside)
        out[it["id"]] = {"pages": chosen, "record": record, "papers_by_title": [f"{ready.papers[i].file_name} p. {ready.papers[i].first}" for i in by_title],
                         "looked_for": {"numbers": loose_search.numbers_in_line(it["description"] or "", [n["written"] or n["norm"] for n in keys["numbers"]]),
                                        "marks": keys["marks"], "mark_series_of_the_memo": sorted("-".join(m) for m in series), "dates": sorted(keys["dates"]),
                                        "amounts": [str(a) for a in sorted(keys["amounts"])], "sheets": loose_search.sheets_in_line(it["description"] or "")[:20]}}
    return out, loose_search.catalogue(ready)


def known_block(known: list[dict[str, Any]]) -> str:
    if not known:
        return "No article of this memo has been found yet."
    lines = ["Articles of this memo ALREADY FOUND (context only; do not answer for them):"]
    lines += [f"- item {k['item_no_as_written']}: {(k['description'] or '')[:140]} -> book {k['book_id']} page {k['first']}"
              + (f"-{k['last']}" if k["last"] != k["first"] else "") for k in known[:60]]
    return "\n".join(lines)


def _run_gathered(r: dict[str, Any], job_id: int | None) -> dict[str, Any]:
    """ALIP gathers pages for every article by its loose rules; Claude reads the pages of five articles of one memo at a
    time, with the list of all papers, and lists the places and the papers it wants opened; then every article with a
    place or an asked-for paper is read again BY ITSELF by rules R1-R9. ALIP decides nothing."""
    s = get_settings()
    run_id, case_id, seizure_id = r["id"], r["case_id"], r["seizure_id"]
    if job_id is not None:
        progress.begin(job_id, "seizure_check")
    with unit_of_work("system:seizure_check") as conn:
        pages, memo = load_pages(conn, case_id)
        items = targets(conn, case_id, seizure_id)
        rejected_of = {it["id"]: _rejected(conn, it["tally_id"]) for it in items}
        execute(conn, "UPDATE seizure_check_run SET items = :n WHERE id = :r", {"n": len(items), "r": run_id})
        known = _found_before(conn, case_id)
        gathered, listing = gather_for(conn, case_id, items, pages, memo, known, s.check_pages_gathered)
    by_memo: dict[int, list[dict[str, Any]]] = {}
    for it in items:
        by_memo.setdefault(it["seizure_id"], []).append(it)
    size = max(1, s.check_articles_per_reading)
    stable = GATHER_RULES + "\n\nTHE LIST OF ALL PAPERS OF THE CASE\n" + listing
    places: dict[int, list[dict[str, Any]]] = {it["id"]: [] for it in items}
    asked: dict[int, list[dict[str, Any]]] = {it["id"]: [] for it in items}
    given: dict[int, int] = {it["id"]: 0 for it in items}
    unread: dict[int, list[int]] = {it["id"]: [] for it in items}
    not_exact = readings = asked_outside = 0
    queue = [arts[i:i + size] for arts in by_memo.values() for i in range(0, len(arts), size)]
    # A cut-off answer is asked again in two halves; a failed one, and an article the answer left out, once more. What is
    # still unanswered after that was NOT read for, and waits for a person.
    for attempt in range(1, 5):
        if not queue:
            break
        calls, pools = [], []
        for arts in queue:
            pool = sorted({k for a in arts for k in gathered[a["id"]]["pages"]})
            pools.append(set(pool))
            calls.append({"content": [{"type": "text", "text": "PAGES GATHERED FOR THESE ARTICLES\n" + pages_block([pages[k] for k in pool], 10**9)},
                                      {"type": "text", "text": known_block(known.get(arts[0]["seizure_id"], [])) + "\n\n"
                                       + memo_block(arts[0]["memo_no"], arts[0]["memo_date_as_written"], arts)}],
                          "schema": GATHER_SCHEMA, "effort": s.llm_effort_locate, "max_tokens": 64000, "stable": stable})
        answers = llm.complete_many(calls, on_wait=lambda d, t: progress.tick(d, t, "readings"))
        again: list[list[dict[str, Any]]] = []
        for arts, pool_set, res in zip(queue, pools, answers, strict=True):
            readings += 1
            kept = 0
            tags = {f"A{i + 1}": a for i, a in enumerate(arts)}
            left = set(tags)
            for entry in (res.data or {}).get("articles", []):
                art = tags.get(entry.get("tag", ""))
                if art is None or entry["tag"] not in left:
                    continue
                left.discard(entry["tag"])
                given[art["id"]] = len(pool_set)
                for pl in entry.get("places", []):
                    key = (pl["book"], pl["page"])
                    if key not in pool_set:
                        continue                             # a page that was not given: no place
                    exact = quote_on_page(pl["quote"], pages[key].text)
                    not_exact += not exact
                    places[art["id"]].append({**pl, "last_page": max(pl.get("last_page") or pl["page"], pl["page"]), "words_exact": exact})
                    kept += 1
                for want in entry.get("open_papers", []):
                    first = want["first_page"]
                    last = min(max(want["last_page"], first), first + ASKED_PAGES - 1)
                    have = [fp for fp in range(first, last + 1) if (want["book"], fp) in pages and (want["book"], fp) not in memo]
                    if not have:
                        asked_outside += 1
                        continue
                    asked[art["id"]].append({"book": want["book"], "page": have[0], "last_page": have[-1], "kind": "asked", "quote": "", "date_as_written": "",
                                             "note": f"asked to be opened: {want['reason'][:200]}", "words_exact": False})
            if res.data is None and res.stop_reason == "max_tokens" and len(arts) > 1:
                again += [arts[: len(arts) // 2], arts[len(arts) // 2:]]
            elif left and attempt < 4:
                again.append([tags[t] for t in tags if t in left])
            else:
                for t in left:
                    unread[tags[t]["id"]].append(1)
            with unit_of_work("system:seizure_check") as conn:
                execute(conn, """INSERT INTO llm_call (case_id, purpose, model, input_tokens, output_tokens, stop_reason, rows_returned, rows_kept,
                                                      rows_discarded_no_proof, error, cache_read_tokens, cache_write_tokens)
                                 VALUES (:c, 'seizure_locate', :m, :i, :o, :st, :ret, :kept, 0, :e, :cr, :cw)""",
                        {"c": case_id, "m": res.model, "i": res.input_tokens, "o": res.output_tokens, "st": res.stop_reason,
                         "ret": sum(len(e.get("places", [])) for e in (res.data or {}).get("articles", [])), "kept": kept, "e": res.error,
                         "cr": res.cache_read_tokens, "cw": res.cache_write_tokens})
        queue = again
    for arts in queue:                                       # still unanswered after every attempt
        for a in arts:
            unread[a["id"]].append(1)
    for i, wants in asked.items():
        places[i] += wants
    in_case = len(pages) - len([k for k in memo if k in pages])

    def nothing(it: dict[str, Any]) -> tuple[str, str]:
        if unread[it["id"]]:
            return "NEEDS_PERSON", "The model gave no answer for this article, so it is not called not found. Check again."
        return "NOT_FOUND", (f"ALIP gathered {len(gathered[it['id']]['pages'])} pages for this article; Claude read them together with those of the articles beside it "
                             f"({given[it['id']]} of the {in_case} pages of the case) and the list of all papers, and found no place where the article is, is mentioned, "
                             "or nearly matches, and no other paper worth opening.")

    def searched(it: dict[str, Any]) -> dict[str, Any]:
        g = gathered[it["id"]]
        return {"method": "gathered", "pages_gathered": len(g["pages"]), "pages_given": given[it["id"]], "pages_in_case": in_case, "memo_pages_left_out": len(memo),
                "looked_for": g["looked_for"], "papers_by_title": g["papers_by_title"], "gathered": g["record"], "papers_asked_for": asked[it["id"]]}

    work, results, put = _second_reading(case_id, items, places, pages, memo, rejected_of, nothing, searched, FIRST_GATHERED, unread, 2 * s.check_pages_per_article)
    r = {**r, "_extra_stats": {"method": "gathered", "readings": readings, "places_words_not_exact_on_page": not_exact, "articles_put_to_second_reading": put,
                               "papers_asked_for": sum(map(len, asked.values())), "papers_asked_for_not_in_the_case": asked_outside}}
    return _record(r, work, results, pages, verify_proof, s.llm_effort_check)


def mark_failed(run_id: int, error: str) -> None:
    with unit_of_work("system:seizure_check") as conn:
        execute(conn, """UPDATE seizure_check_run SET status = 'failed', finished_at = now(),
                         stats = stats || CAST(:st AS jsonb) WHERE id = :r AND status <> 'done'""",
                {"st": json.dumps({"error": error[:500]}), "r": run_id})
