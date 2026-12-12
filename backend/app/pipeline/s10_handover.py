"""Stage 10: what the police supplied (architecture 16.5-16.7; prompts Step 16).

A supplied thing is a span of code M33, suggested or confirmed (D-20, D-29), and, in a charge
sheet's own book, a document filed with the report: M12, M13, M28 (D-21). The stage turns each such span into
one handover_item, in either kind of book:

  * a supplementary book (uploaded with the second button): one handover_event per book, mode 'paper',
    dated with the book's received_on;
  * the charge sheet's own book: one handover_event with mode 'in_chargesheet_bundle' that POINTS AT the
    charge sheet book and its pages. Annexures inside the bundle are never copied into a new book.

Each item keeps: the description as written (the first lines of the span), original / xerox from the
wording only, its pages, its identifiers, and for physical objects what is written on them.
A CD, pen drive or floppy is a physical object; its contents are never opened. A photograph of a label is
simply a page of the book and was read like any other page.

M33 codes are not required codes: no status rows are created for a supplementary book.
"""

from __future__ import annotations

import re
from typing import Any

from sqlalchemy import Connection
from sqlalchemy.exc import DBAPIError

from app.db.session import execute, one, rows, vector_literal
from app.domain.details import item_details
from app.domain.own import own_id_kinds, page_facts, paper_kind
from app.domain.text import paper_text
from app.domain.values import find_amounts, first_date, read_copy_kind
from app.pipeline.common import StageResult, get_book, lines_of, page_texts, pages_label
from app.pipeline.s7_segments import classify_item_kind
from app.pipeline.s9_seizure import physical_fields
from app.rag.embeddings import get_embedder

_SOURCE_BANNER = re.compile(r"\[?\s*(?:source|scan)\s+page\s+\d+\s+of\s+\d+\s*\]?", re.IGNORECASE)

# Papers of the report that are themselves the documents supplied with it (decision D-21).
BUNDLE_DOCUMENT_CODES = ("M12", "M13", "M28")


def run(conn: Connection, book_id: int) -> StageResult:
    book = get_book(conn, book_id)
    supplementary = book["kind"] == "supplementary"
    # D-20: suggested spans count as well as confirmed ones. D-21: in a charge sheet's own book the documents filed
    # WITH the report (complaint schedules, the complainant's documents, bank / regulator papers) are what was supplied
    # in the bundle, so each such paper is a supplied item too; without them the tally found nothing supplied at all.
    # M33 = a paper or thing of the police handover (every page of an additional-documents file; in a charge sheet's
    # book, a page a person marked so). Its KIND (cheque, letter, object ...) is read from its first lines (D-29).
    spans = rows(conn, """SELECT s.* FROM segment_span s
                          WHERE s.book_id = :b AND s.parent_span_id IS NULL AND (s.code = 'M33' OR (NOT :supp AND s.code = ANY(:docs)))
                          ORDER BY s.start_page, s.id""", {"b": book_id, "supp": supplementary, "docs": list(BUNDLE_DOCUMENT_CODES)})
    if not spans:
        return StageResult("handover", {"spans_read": 0, "items_created": 0})
    event = one(conn, "SELECT id FROM handover_event WHERE book_id = :b", {"b": book_id})
    if event is None:
        event = one(conn, """INSERT INTO handover_event (case_id, handed_on, mode, book_id, created_by)
                             VALUES (:c, :d, :m, :b, 'rule:handover_event') RETURNING id""",
                    {"c": book["case_id"], "d": book["received_on"], "m": "paper" if supplementary else "in_chargesheet_bundle", "b": book_id})
    assert event is not None
    texts = page_texts(conn, book_id)
    embedder = get_embedder()
    made = 0
    refreshed = 0
    # A page of a seizure memo is the LIST of what was seized, never one of the papers supplied: where a memo's page was
    # labelled as a document it would be found "supplied" by matching its own words (seen on 1 December 2026: a laptop
    # "matched" on its serial number against the memo that lists it). Such spans are not supplied items.
    memo_pages: set[int] = set()
    for r in rows(conn, "SELECT start_page, end_page FROM seizure WHERE book_id = :b AND start_page IS NOT NULL", {"b": book_id}):
        memo_pages.update(range(r["start_page"], (r["end_page"] or r["start_page"]) + 1))
    memo_pages.update(r["page_ref"] for r in rows(conn, "SELECT DISTINCT page_ref FROM seized_item WHERE book_id = :b AND page_ref IS NOT NULL", {"b": book_id}))
    in_a_memo = [s for s in spans if any(fp in memo_pages for fp in range(s["start_page"], s["end_page"] + 1))]
    spans = [s for s in spans if s not in in_a_memo]
    removed = 0
    for s in in_a_memo:
        for stale in rows(conn, "SELECT id FROM handover_item WHERE span_id = :s AND confirmed_by IS NULL AND created_by LIKE 'rule:%'", {"s": s["id"]}):
            try:
                with conn.begin_nested():
                    execute(conn, "DELETE FROM tally_reference WHERE handover_item_id = :i", {"i": stale["id"]})
                    execute(conn, "DELETE FROM tally WHERE handover_item_id = :i AND confirmed_by IS NULL AND seized_item_id IS NULL", {"i": stale["id"]})
                    execute(conn, "UPDATE tally SET handover_item_id = NULL WHERE handover_item_id = :i AND confirmed_by IS NULL", {"i": stale["id"]})
                    execute(conn, "DELETE FROM doc_identifier WHERE handover_item_id = :i", {"i": stale["id"]})
                    execute(conn, "DELETE FROM item_physical WHERE handover_item_id = :i", {"i": stale["id"]})
                    execute(conn, "DELETE FROM handover_item WHERE id = :i", {"i": stale["id"]})
                removed += 1
            except DBAPIError:
                continue                                           # a person's decision rests on it: it stays
    for span in spans:
        old = one(conn, "SELECT id, description, created_by, confirmed_by FROM handover_item WHERE span_id = :s ORDER BY id LIMIT 1", {"s": span["id"]})
        if old and (old["confirmed_by"] or not (old["created_by"] or "").startswith("rule:")):
            continue                                                # an item a person made or confirmed stays as it is
        # The item is described by the PAPER's words: the typed-copy banner and the typist's bracketed notes are not
        # part of it (D-23). Before 1 December 2026 every description began "TYPED COPY [handwritten sheet no.:] ..."
        # and the tally compared seized articles with those notes.
        pages = [(fp, paper_text(texts[fp]["text"])) for fp in range(span["start_page"], span["end_page"] + 1) if fp in texts]
        whole = "\n".join(t for _, t in pages)
        head = " ".join(lines_of(whole)[:3])[:600] or f"[no text read on file pages {span['start_page']}-{span['end_page']}]"
        if span.get("rule_name") == "supplied_papers" and span.get("evidence_text"):
            # a paper of an additional-documents file divided by rules (D-39): its title first, then its opening words
            head = f"{span['evidence_text']} — {_SOURCE_BANNER.sub(' ', head)}"[:600]
        copy_kind, copy_words = read_copy_kind(whole[:3000])
        d, amounts = first_date(whole), find_amounts(whole)
        extra: dict[str, Any] = {}
        # The kind is what the paper IS, read from its title: a letter that speaks of a cheque is a letter (D-30).
        kind = paper_kind(pages[0][1], classify_item_kind) if pages else "other"
        if span["code"] in BUNDLE_DOCUMENT_CODES and kind in ("object", "vehicle"):
            # a PAPER that speaks of a laptop or a CD is not the laptop or the CD: a page filed in the charge sheet is
            # never a physical object (on 1 December 2026 a seized ThinkPad "matched" a letter quoting its serial number)
            kind = "other"
        if kind in ("object", "vehicle"):
            extra = {k: v for k, v in physical_fields(whole).items() if v}
        # what the document states about itself (its bank, the period it covers): compared with what a seized line states (D-27)
        # What the paper bears ITSELF (D-30): its own numbers, page by page, and the dates, amounts and labelled values of
        # those pages. A number that is only written in it (a letter that quotes a cheque, a chart that lists it) is not
        # stored at all: the tally compares an article with the document itself, never with a place that mentions it.
        own = own_facts(pages, kind)
        fields = {**extra, "details": item_details(whole[:4000]), "own": own}
        if old:
            execute(conn, """UPDATE handover_item SET extra_fields = CAST(:x AS jsonb), item_kind = :k
                             WHERE id = :id AND (extra_fields::text IS DISTINCT FROM :x OR item_kind IS DISTINCT FROM :k)""",
                    {"x": _json(fields), "k": kind, "id": old["id"]})
            # the span a person widened or narrowed: the machine's item follows its pages (6 December 2026, the HTL ledger
            # of Nagpur book 6 kept "pp. 169-258" after its span was joined to 169-407)
            execute(conn, """UPDATE handover_item SET page_start = :ps, page_end = :pe, pages = :pages
                             WHERE id = :id AND (page_start IS DISTINCT FROM :ps OR page_end IS DISTINCT FROM :pe OR pages IS DISTINCT FROM :pages)""",
                    {"ps": span["start_page"], "pe": span["end_page"], "pages": pages_label(span["start_page"], span["end_page"], supplementary),
                     "id": old["id"]})
            if kind not in ("object", "vehicle"):
                execute(conn, "DELETE FROM item_physical WHERE handover_item_id = :id", {"id": old["id"]})
            store_own_numbers(conn, old["id"], own, book_id)
            # the machine's own unconfirmed item, described again from the paper's words; nothing a person did is touched
            if old["description"] != head:
                execute(conn, """UPDATE handover_item SET item_kind = :k, copy_kind = :ck, description = :descr, copy_kind_evidence = :cke,
                                        item_date = :d, amount = :amt, embedding = CAST(:emb AS vector) WHERE id = :id""",
                        {"k": kind, "ck": copy_kind, "descr": head, "cke": copy_words, "d": d.value if d else None,
                         "amt": amounts[0].value if amounts else None, "emb": vector_literal(embedder.embed(whole[:6000] or head)), "id": old["id"]})
                refreshed += 1
            continue
        row = one(conn, """
            INSERT INTO handover_item (event_id, item_kind, copy_kind, description, span_id, pages, extra_fields, book_id,
                                       page_start, page_end, copy_kind_evidence, item_date, amount, embedding, created_by)
            VALUES (:e, :k, :ck, :descr, :s, :pages, CAST(:x AS jsonb), :b, :ps, :pe, :cke, :d, :amt, CAST(:emb AS vector), 'rule:handover_item')
            RETURNING id""",
                  {"e": event["id"], "k": kind, "ck": copy_kind, "descr": head, "s": span["id"],
                   "pages": pages_label(span["start_page"], span["end_page"], supplementary), "x": _json(fields), "b": book_id,
                   "ps": span["start_page"], "pe": span["end_page"], "cke": copy_words, "d": d.value if d else None,
                   "amt": amounts[0].value if amounts else None, "emb": vector_literal(embedder.embed(whole[:6000] or head))})
        assert row is not None
        made += 1
        store_own_numbers(conn, row["id"], own, book_id)
        if extra:
            execute(conn, "INSERT INTO item_physical (handover_item_id, label_text, serial_no, capacity) VALUES (:id, :l, :s, :c)",
                    {"id": row["id"], "l": extra.get("label_text"), "s": extra.get("serial_no"), "c": extra.get("capacity")})
    return StageResult("handover", {"spans_read": len(spans), "items_created": made, "items_described_again": refreshed,
                                    "pages_of_a_memo_not_counted_as_supplied": len(in_a_memo), "such_items_removed": removed,
                                    "mode": "paper" if supplementary else "in_chargesheet_bundle"})


MAX_PAGES_READ = 80          # of one span; a longer bunch is read to here and says so in `own.pages_not_read`


def own_facts(pages: list[tuple[int, str]], kind: str) -> dict[str, Any]:
    """What a supplied paper bears itself, for the tally (D-30). `pages` are (file page, the page as the paper reads).

      kind      what the paper is (its first page's title)
      first     its first file page
      numbers   its OWN numbers, each with the file page that bears it: a span that holds several papers (a bunch of
                contract notes filed as one) is read page by page, so each note's number points at its own page
      pages     for the first page and for every page that bears an own number: the dates, amounts, labelled values
                and coupon rates written on that page (what the tally shows beside a match)
      listed    numbers of its own sort that it only LISTS (more than a few on one page): how many, never which
    A page whose own kind is another (a covering letter in front of the cheques) bears no number of the bunch."""
    out: dict[str, Any] = {"v": 1, "kind": kind, "first": pages[0][0] if pages else None, "numbers": [], "pages": {}, "listed": 0}
    seen: set[tuple[str, str]] = set()
    for n, (fp, text) in enumerate(pages[:MAX_PAGES_READ]):
        facts = page_facts(text, classify_item_kind)
        if n == 0 and facts["kind"] != kind:                      # the stage overruled the title (a filed paper is never an object)
            if own_id_kinds(kind) != own_id_kinds(facts["kind"]):
                facts["numbers"] = []
            facts["kind"] = kind
        out["listed"] += facts["listed"]
        keep = n == 0
        for num in facts["numbers"]:
            if (num["kind"], num["norm"]) in seen:
                continue
            seen.add((num["kind"], num["norm"]))
            out["numbers"].append({**num, "page": fp})
            keep = True
        if keep:
            out["pages"][str(fp)] = {k: facts[k] for k in ("kind", "dates", "few_dates", "amounts", "few_amounts", "fields", "percents", "head")}
    if len(pages) > MAX_PAGES_READ:
        out["pages_not_read"] = len(pages) - MAX_PAGES_READ
    return out


def store_own_numbers(conn: Connection, handover_item_id: int, own: dict[str, Any], book_id: int) -> None:
    """doc_identifier holds, for a supplied paper, ONLY the numbers it bears itself, each with its page. What a rule
    stored before (every number written anywhere in the paper) is replaced; a number a person entered stays."""
    execute(conn, "DELETE FROM doc_identifier WHERE handover_item_id = :id AND created_by LIKE 'rule:%'", {"id": handover_item_id})
    for num in own["numbers"]:
        execute(conn, """INSERT INTO doc_identifier (handover_item_id, id_kind, value_as_written, value_norm, book_id, page_ref, created_by)
                         VALUES (:hi, :k, :w, :n, :b, :p, 'rule:own_number') ON CONFLICT DO NOTHING""",
                {"hi": handover_item_id, "k": num["kind"], "w": num["written"], "n": num["norm"], "b": book_id, "p": num["page"]})


def _json(value: dict[str, Any]) -> str:
    import json

    return json.dumps(value, ensure_ascii=False)
