"""Stage 9: the seizure list, read from the charge sheet itself (architecture 9.8, 16.1-16.4; Step 15).

Source: seizure panchnama spans (M23), suggested or confirmed (decision D-20 of 1 December 2026: every stage runs
by itself and a person confirms afterwards). The seizure list is never uploaded separately.
(The property column M10 is read by stage 8 into charge_sheet_property, with 'not stated' kept as a value;
receipts M25 are read by stage 8 into custody_movement.)

Each numbered line of a memo becomes one seized_item EXACTLY AS WRITTEN:
  item number as written, the description untouched, the kind (a plain word, by keyword; no keyword -> other),
  copy_kind from the wording only (original / xerox, otherwise unknown: never guessed), the date and amount
  written on the line, and every identifier (cheque, contract note, account, serial, resolution) in
  doc_identifier with its written and its normalised form.
Every item carries the file page it was read from; the database refuses an item without one.

A CD, pen drive or floppy is a PHYSICAL OBJECT: only what the memo writes about it is stored (label text
exactly as written, make, capacity, serial, seal). No code in this project opens or reads media contents.
"""

from __future__ import annotations

import json
import re
from typing import Any

from sqlalchemy import Connection
from sqlalchemy.exc import DBAPIError

from app.db.session import execute, one, rows
from app.domain.details import item_details
from app.domain.identifiers import find_identifiers, normalise_identifier
from app.domain.text import ascii_digits, field_text, norm_for_compare, paper_text
from app.domain.values import first_date, item_amount, read_copy_kind
from app.pipeline import s9_memos
from app.pipeline.common import StageResult, get_book, lines_of, page_texts, raise_issue
from app.pipeline.s7_segments import classify_item_kind

_ITEM = re.compile(r"^\s*\(?([0-9०-९૦-૯]{1,3}[A-Za-z]?)\s*[.):\]-]\s*(.{3,})$")
# "No" must be the whole word ("panchnama not signed" has no number) and the value must contain a digit
_MEMO_NO = re.compile(r"(?:panchnama|memo|japti)\s*(?:no\b\.?|number)\s*[.:\-]*\s*(?=[A-Za-z0-9/\-]*[0-9])([A-Za-z0-9][A-Za-z0-9/\-]{0,19})", re.IGNORECASE)
_QUANTITY = re.compile(r"^(one|two|three|four|five|six|seven|eight|nine|ten|[0-9]{1,4})\b", re.IGNORECASE)
_LABEL = re.compile(r"(?:label(?:led)?|marked|mark|written)\s*(?:as|:)?\s*[“\"']([^”\"']{1,120})[”\"']", re.IGNORECASE)
_QUOTED = re.compile(r"[“\"]([^”\"]{1,120})[”\"]")
_SERIAL = re.compile(r"(?:serial|sr\.?|s/n)\s*(?:no|number)?\s*[.:\-#]*\s*([A-Z0-9][A-Z0-9\-/]{3,24})", re.IGNORECASE)
_CAPACITY = re.compile(r"\b([0-9]{1,4}(?:\.[0-9])?\s?(?:kb|mb|gb|tb))\b", re.IGNORECASE)
_ARTICLES = re.compile(r"\bw(?:as|ere)\s+seized\b|\barticles?\b|\bmuddamal\b|\bseized\s*:", re.IGNORECASE)
_CLOSING = re.compile(r"^(?:the\s+above|above\s+|these\s+articles|the\s+said|in\s+witness|read\s+over|this\s+panchnama)", re.IGNORECASE)
# A numbered line that is a HEADING of the memo form ("3. Place of seizure :- Head Office ..."), not an article.
# On the first real file 50 such lines were stored as seized items and went into the tally.
HEADING_LINE = re.compile(
    r"^\s*(?:place|date(?:\s+and\s+time)?|time|names?(?:\s+and\s+address(?:es)?)?)\s+of\s+[a-z ./]{2,40}?\s*[:\-–—]"
    r"|^\s*(?:police\s+station|p\.?\s*stn\.?|crime\s+no\.?|c\.?\s*r\.?\s+no\.?|sections?|seized\s+from|from\s+whom(?:\s+seized)?)\s*[:\-–—]",
    re.IGNORECASE)
_STOP = re.compile(r"^(?:panch|sd/-|signature|before me|investigating officer|police (?:sub )?inspector)", re.IGNORECASE)


def parse_items(pages: list[tuple[int, str]]) -> list[dict[str, Any]]:
    """Numbered lines of a memo -> items. A following unnumbered line continues the description. Pure.

    A memo also numbers its panch witnesses. Those lines are NOT articles:
      * if the memo has a line that introduces the articles ('... were seized', 'articles', 'muddamal'),
        only the numbered lines AFTER that line are items;
      * numbered lines directly under a 'Panch ...' heading are skipped in any case.
    """
    return parse_memo(pages)[0]


def parse_memo(pages: list[tuple[int, str]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """(items, numbered lines that were NOT taken as items). The second list exists so that nothing is dropped
    silently: the stage raises an issue quoting every such line, and a person adds what is an article."""
    lines = [(fp, ln) for fp, text in pages for ln in lines_of(text)]
    starts = [i for i, (_, ln) in enumerate(lines) if _ARTICLES.search(ln) and not _ITEM.match(ln)]
    begin = starts[0] + 1 if starts else 0
    items: list[dict[str, Any]] = []
    left_out: list[dict[str, Any]] = []
    in_panch_list = False
    for i, (fp, ln) in enumerate(lines):
        m = _ITEM.match(ln)                                      # matched on the line AS WRITTEN (Indian-script digits allowed)
        if not m:
            in_panch_list = bool(_STOP.match(ln)) and ln.lower().startswith("panch")
            # a wrapped line of the same item: any following line on the page that is not a closing formula
            if i >= begin and items and items[-1]["page"] == fp and not _STOP.match(ln) and not _CLOSING.match(ln) and not _ARTICLES.search(ln):
                items[-1]["description"] += " " + ln.strip()
            continue
        if re.match(r"^[0-9]{1,2}[./-][0-9]{1,2}[./-][0-9]{2,4}", ascii_digits(ln.strip())):
            continue                                             # a line that starts with a date, not an item number
        entry = {"no": m.group(1), "description": m.group(2).strip(), "page": fp, "line": ln}
        if HEADING_LINE.match(m.group(2).strip()):
            left_out.append({**entry, "why": "a heading of the memo form, not an article"})
        elif i < begin or in_panch_list:
            left_out.append({**entry, "why": "under a Panch heading" if in_panch_list else "before the line that introduces the articles"})
        else:
            items.append(entry)
    return items, left_out


def article_fields(description: str) -> dict[str, Any]:
    """What one line of a memo says about the article, read from the PAPER's words only: the reader's bracketed notes
    ("[not legible]", "[Endorsement in the left margin : ... 1/5/02]") are left out, so a note can no longer decide
    original or xerox, the date or the amount (5 December 2026). Pure; the line itself is stored untouched."""
    words = field_text(description)
    kind, _word = classify_item_kind(words)
    copy_kind, copy_words = read_copy_kind(words)
    d, amount = first_date(words), item_amount(words)
    qty = _QUANTITY.match(re.sub(r"^\W*[0-9][0-9,]*\s*(?:=|\.|-)\s*00\b(?:\s*/-)?(?:\s*rs\.?)?\s*", "", words, flags=re.IGNORECASE))
    return {"kind": kind, "copy_kind": copy_kind, "copy_words": copy_words, "date": d.value if d else None, "date_as_written": d.as_written if d else None,
            "amount": amount.value if amount else None, "amount_as_written": amount.as_written if amount else None,
            "quantity": qty.group(1) if qty else None}


def physical_fields(description: str) -> dict[str, str | None]:
    """What is written ON a physical object. Label text is kept exactly as written."""
    label = _LABEL.search(description) or _QUOTED.search(description)
    serial, cap = _SERIAL.search(description), _CAPACITY.search(description)
    return {"label_text": label.group(1) if label else None, "serial_no": serial.group(1) if serial else None,
            "capacity": cap.group(1) if cap else None}


MEMO_ISSUES = ["memo_number_not_read", "seizure_lines_not_read", "seizure_memo_without_items", "seizure_item_number_repeated",
               "seizure_memo_repeated", "seizure_item_number_gap", "seizure_pages_joined"]


def same_article(stored: dict[str, Any], no: str, description: str) -> bool:
    """Is a stored item the same line of the memo? Same number, and the first words agree (a model's copy of a line and
    the rule's reading of it differ in how far the wrapped lines were taken, not in how they begin)."""
    def start(text: str) -> str:                                # without a value written before the words ("00.00 A letter ...")
        return re.sub(r"\s+", "", re.sub(r"^[^A-Za-zऀ-෿]+", "", norm_for_compare(paper_text(text))))[:40]   # the reader's "[as read]" is not the line

    a, b = start(stored["description"]), start(description)
    written = (stored["item_no_as_written"] or "").strip("()[]. ")
    no = (no or "").strip("()[]. ")                             # a model writes "(1)" or "1)" where the rule reads 1
    same_no = written == no or written in ("", "not numbered") or no in ("", "not numbered")   # an unnumbered article has no number to differ in
    return bool(a) and same_no and (a.startswith(b[:25]) or b.startswith(a[:25]))


def _delete_item(conn: Connection, item_id: int) -> bool:
    """Remove one machine-read item with what rests on it. False if the database refuses (something else refers to it)."""
    try:
        with conn.begin_nested():
            execute(conn, "DELETE FROM tally_reference WHERE tally_id IN (SELECT id FROM tally WHERE seized_item_id = :i)", {"i": item_id})
            execute(conn, "DELETE FROM tally WHERE seized_item_id = :i", {"i": item_id})
            execute(conn, "DELETE FROM doc_identifier WHERE seized_item_id = :i", {"i": item_id})
            execute(conn, "DELETE FROM item_physical WHERE seized_item_id = :i", {"i": item_id})
            execute(conn, "DELETE FROM seized_item WHERE id = :i", {"i": item_id})
        return True
    except DBAPIError:
        return False


def _delete_memo_row(conn: Connection, seizure_id: int, into: int | None = None) -> bool:
    """Remove a seizure row that no longer holds anything (a piece of a memo that is now read as one memo). The checks
    by the rules that were run for it (D-44) stay on record, under the memo it is now part of (`into`)."""
    if one(conn, "SELECT 1 AS x FROM seized_item WHERE seizure_id = :s LIMIT 1", {"s": seizure_id}):
        return False
    try:
        with conn.begin_nested():
            if into is not None:
                execute(conn, "UPDATE seizure_check_run SET seizure_id = :i WHERE seizure_id = :s", {"i": into, "s": seizure_id})
            execute(conn, "DELETE FROM charge_sheet_seizure WHERE seizure_id = :s", {"s": seizure_id})
            execute(conn, "DELETE FROM seizure WHERE id = :s AND confirmed_by IS NULL", {"s": seizure_id})
        return True
    except DBAPIError:
        return False


def run(conn: Connection, book_id: int) -> StageResult:
    """The seizure list of one file, MEMO BY MEMO (D-25; the reading itself is in s9_memos, which has no database).

    A memo is one row of `seizure` whatever number of pages or labels it runs over. Its articles are rows of
    `seized_item`, each with its page. What an earlier run stored span by span is put right here without being read
    again by any model: the pieces of one memo are joined under one row, an item already stored stays (a model's
    reading of a line is kept in place of the rule's), and a rule's row that the paper does not bear out is removed.
    Nothing a person entered or confirmed is changed."""
    book = get_book(conn, book_id)
    texts = page_texts(conn, book_id)
    spans = rows(conn, "SELECT id, code, start_page, end_page, charge_sheet_id FROM segment_span WHERE book_id = :b AND parent_span_id IS NULL ORDER BY start_page, id", {"b": book_id})
    index_pages = {r["index_file_page"] for r in rows(conn, "SELECT DISTINCT index_file_page FROM document_index_item WHERE book_id = :b", {"b": book_id})}

    def span_of(fp: int) -> dict[str, Any] | None:
        here = [s for s in spans if s["start_page"] <= fp <= s["end_page"]]
        return next((s for s in here if s["code"] in s9_memos.FAMILY), here[0] if here else None)

    pages = [{"fp": fp, "text": texts[fp]["text"], "family": (span_of(fp) or {}).get("code") in s9_memos.FAMILY, "skip": fp in index_pages,
              "panchnama": (span_of(fp) or {}).get("code") in (*s9_memos.FAMILY, "M24"), "span": (span_of(fp) or {}).get("id")} for fp in sorted(texts)]
    found = s9_memos.group_memos(pages)
    # a panchnama without a number is a memo only when it says something was seized, and once, however many copies lie in the file
    memos = [m for m in found if not m.get("told") or (m["outcome"] == "seized" and m["copy_of"] is None)]
    void = {p["fp"] for m in found if m not in memos for p in m["pages"]}
    execute(conn, "DELETE FROM issue WHERE book_id = :b AND status = 'open' AND kind = ANY(:k)", {"b": book_id, "k": MEMO_ISSUES})
    kept: set[int] = set()
    made = items_made = items_kept = items_removed = pieces_joined = fields_put_right = 0
    for m in memos:
        fps = [p["fp"] for p in m["pages"] + m["joined"]]
        first_span = span_of(fps[0])
        if first_span is None:
            continue                                               # a page no span covers: nothing can be stored without its proof
        span_ids = sorted({s["id"] for s in (span_of(fp) for fp in fps) if s})
        # The memo stored before is found by its label OR by its first page: a page that carries two labels (a search
        # panchnama running on into a seizure panchnama) gave the same memo another span on a later run, and the memo was
        # stored a second time as "7 (file p. 161)" (Nagpur book 4, found by the user on 8 December 2026).
        old = rows(conn, """SELECT id, span_id, confirmed_by FROM seizure WHERE book_id = :b
                            AND (span_id = ANY(:s) OR coalesce(start_page, page_ref) = :first) ORDER BY id""",
                   {"b": book_id, "s": span_ids, "first": fps[0]})
        primary = next((o for o in old if o["span_id"] == first_span["id"]), old[0] if old else None)
        where = f"file pages {fps[0]}-{m['pages'][-1]['fp']}" + (f" and {', '.join(str(p['fp']) for p in m['joined'])}" if m["joined"] else "")
        d = first_date(m["date_line"] or "") if m.get("told") else first_date(m["line"]) or first_date(texts[fps[0]]["text"])
        memo_no = m["no"] or (f"dated {d.value:%d/%m/%Y}" if m.get("told") and d else f"[not stated] book {book_id} p. {fps[0]}")
        vals = {"c": book["case_id"], "no": memo_no, "d": d.value if d else None, "dw": d.as_written if d else None, "s": first_span["id"],
                "code": first_span["code"] if first_span["code"] in ("M10", "M22", "M23", "M25") else None, "b": book_id, "p": fps[0], "ev": (m["line"] or "")[:500] or None, "type": m["kind"],
                "sp": fps[0], "ep": m["pages"][-1]["fp"], "src": "memo_heading" if m["no"] else None,
                "note": f"pages {', '.join(str(p['fp']) for p in m['joined'])} joined: their articles carry on this memo's numbering" if m["joined"] else None}
        seizure_id: int | None = None
        for attempt in (memo_no, f"{memo_no} (file p. {fps[0]})"):    # the same number and date already held by another memo of the case
            vals["no"] = attempt
            try:
                with conn.begin_nested():
                    if primary is None:
                        row = one(conn, """INSERT INTO seizure (case_id, memo_no, memo_date, span_id, memo_date_as_written, source_code, book_id, page_ref,
                                                                evidence_text, created_by, memo_type, start_page, end_page, number_source, pages_note)
                                           VALUES (:c, :no, :d, :s, :dw, :code, :b, :p, :ev, 'rule:seizure_memo', :type, :sp, :ep, :src, :note) RETURNING id""", vals)
                        assert row is not None
                        seizure_id = int(row["id"])
                        made += 1
                    else:
                        seizure_id = int(primary["id"])
                        if primary["confirmed_by"] is None:
                            execute(conn, """UPDATE seizure SET memo_no = :no, memo_date = coalesce(:d, memo_date), memo_date_as_written = coalesce(:dw, memo_date_as_written),
                                                    span_id = :s, source_code = :code, page_ref = :p, evidence_text = :ev, memo_type = :type,
                                                    start_page = :sp, end_page = :ep, number_source = :src, pages_note = :note WHERE id = :id""", {**vals, "id": seizure_id})
                break
            except DBAPIError:
                seizure_id = None
        if seizure_id is None:
            continue
        kept.add(seizure_id)
        if first_span["charge_sheet_id"]:
            execute(conn, "INSERT INTO charge_sheet_seizure (charge_sheet_id, seizure_id, relation) VALUES (:cs, :sz, 'FILED_HERE') ON CONFLICT DO NOTHING",
                    {"cs": first_span["charge_sheet_id"], "sz": seizure_id})
        group = sorted({o["id"] for o in old} | {seizure_id})
        have = rows(conn, "SELECT id, seizure_id, item_no_as_written, description, created_by, confirmed_by FROM seized_item WHERE seizure_id = ANY(:g) ORDER BY id", {"g": group})
        used: set[int] = set()
        headings: dict[int, str | None] = {}                       # article -> the heading of the list it stands in
        for it in m["articles"]["items"]:
            stored = next((h for h in have if h["id"] not in used and same_article(h, it["no"], it["description"])), None)
            if stored:
                used.add(stored["id"])
                items_kept += 1
                headings[stored["id"]] = it.get("list_heading")
                if stored["seizure_id"] != seizure_id:
                    execute(conn, "UPDATE seized_item SET seizure_id = :s WHERE id = :i", {"s": seizure_id, "i": stored["id"]})
                if (stored["created_by"] or "").startswith("rule:") and stored["confirmed_by"] is None and stored["description"] != it["description"]:
                    # the rule's own reading of the line, read again as the rule now stands (a list heading or a total that
                    # was taken as the end of the article before it is no longer part of it)
                    execute(conn, "UPDATE seized_item SET description = :d WHERE id = :i", {"d": it["description"], "i": stored["id"]})
                continue
            desc = it["description"]
            af = article_fields(desc)
            kind = af["kind"]
            det = {**item_details(field_text(desc)), **({"list_heading": it["list_heading"]} if it.get("list_heading") else {})}
            row = one(conn, """
                INSERT INTO seized_item (seizure_id, item_no_as_written, description, item_kind, copy_kind, quantity, item_date,
                                         amount, span_id, book_id, page_ref, copy_kind_evidence, item_date_as_written,
                                         amount_as_written, created_by, details, pages_stated)
                VALUES (:sz, :no, :descr, :kind, :ck, :q, :d, :amt, :span, :b, :p, :cke, :dw, :aw, 'rule:seizure_item_line', CAST(:det AS jsonb), :pw)
                RETURNING id""",
                      {"sz": seizure_id, "no": it["no"] if it.get("numbered", True) else "[not numbered]", "descr": desc, "kind": kind, "ck": af["copy_kind"],
                       "q": af["quantity"], "d": af["date"], "amt": af["amount"], "span": (span_of(it["page"]) or first_span)["id"], "b": book_id,
                       "p": it["page"], "cke": af["copy_words"], "dw": af["date_as_written"], "aw": af["amount_as_written"],
                       "det": json.dumps(det, ensure_ascii=False), "pw": det.get("pages_as_written")})
            assert row is not None
            headings[int(row["id"])] = it.get("list_heading")
            items_made += 1
            store_identifiers(conn, desc, seized_item_id=row["id"], book_id=book_id, page_ref=it["page"])
            if kind in ("object", "vehicle"):
                f = physical_fields(desc)
                execute(conn, "INSERT INTO item_physical (seized_item_id, label_text, serial_no, capacity) VALUES (:id, :l, :s, :c)",
                        {"id": row["id"], "l": f["label_text"], "s": f["serial_no"], "c": f["capacity"]})
        for h in have:
            if h["id"] in used:
                continue
            decided = one(conn, "SELECT 1 AS x FROM tally WHERE seized_item_id = :i AND confirmed_by IS NOT NULL", {"i": h["id"]})
            machine = bool(re.match(r"(rule|llm):", h["created_by"] or "")) and h["confirmed_by"] is None and not decided
            # a second machine reading of a line that is already kept (the rule and the model each stored it once)
            twice = machine and any(same_article(h, it["no"], it["description"]) for it in m["articles"]["items"])
            if twice and _delete_item(conn, h["id"]):
                items_removed += 1
            elif machine and ((h["created_by"] or "").startswith("rule:") or s9_memos.is_person(h["description"])) and _delete_item(conn, h["id"]):
                items_removed += 1                                 # a line the rule once took (a field of the form, a panch) and the paper does not bear out
            elif h["seizure_id"] != seizure_id:
                execute(conn, "UPDATE seized_item SET seizure_id = :s WHERE id = :i", {"s": seizure_id, "i": h["id"]})
        for o in old:
            if o["id"] != seizure_id and _delete_memo_row(conn, o["id"], into=seizure_id):
                pieces_joined += 1
        # a memo stored under "N (file p. P)" because another row held "N" takes its own number back once that row is gone
        try:
            with conn.begin_nested():
                execute(conn, """UPDATE seizure SET memo_no = :no WHERE id = :id AND memo_no <> :no AND confirmed_by IS NULL
                                 AND NOT EXISTS (SELECT 1 FROM seizure o WHERE o.case_id = seizure.case_id AND o.id <> seizure.id
                                                 AND o.memo_no = :no AND o.memo_date IS NOT DISTINCT FROM seizure.memo_date)""",
                        {"no": memo_no, "id": seizure_id})
        except DBAPIError:
            pass
        # What a model read as "IV) ...", "V) ..." are the papers INSIDE one article (a file and its contents), not articles
        # of the memo: each is put under the numbered article written last before it, and is not counted as an article.
        execute(conn, """
            UPDATE seized_item c SET parent_item_id = (
                SELECT p.id FROM seized_item p WHERE p.seizure_id = c.seizure_id AND p.id <> c.id AND p.item_no_as_written ~ '^[0-9]+$'
                  AND p.parent_item_id IS NULL AND p.page_ref <= c.page_ref ORDER BY p.page_ref DESC, p.item_no_as_written::int DESC LIMIT 1)
            WHERE c.seizure_id = :s AND c.parent_item_id IS NULL AND c.confirmed_by IS NULL AND c.created_by LIKE 'llm:%'
              AND c.item_no_as_written ~ '^[IVXLivxl]+$'""", {"s": seizure_id})
        # what each article states about itself (bank, period, pages) and every number on it: read again on each run
        # for the machine's own rows, so that an item stored before a pattern existed gains what the pattern reads
        for h in rows(conn, """SELECT id, description, page_ref, details, copy_kind, copy_kind_evidence, item_date, item_date_as_written, amount,
                                      amount_as_written, quantity FROM seized_item
                               WHERE seizure_id = :s AND confirmed_by IS NULL AND created_by ~ '^(rule|llm):'""", {"s": seizure_id}):
            words = field_text(h["description"])
            det = item_details(words)
            heading = headings.get(h["id"], (h["details"] or {}).get("list_heading"))
            if heading:
                det["list_heading"] = heading
            if det != (h["details"] or {}):
                execute(conn, "UPDATE seized_item SET details = CAST(:d AS jsonb), pages_stated = coalesce(:pw, pages_stated) WHERE id = :i",
                        {"d": json.dumps(det, ensure_ascii=False), "pw": det.get("pages_as_written"), "i": h["id"]})
            # date, amount, original or xerox and quantity, read again as the readers now stand (5 December 2026: "Rs. 25
            # crore" had been stored as 25, "29 March 2001" not read, a margin endorsement's date taken for the article's)
            af = article_fields(h["description"])
            new = {"ck": af["copy_kind"], "cke": af["copy_words"], "d": af["date"], "dw": af["date_as_written"], "amt": af["amount"],
                   "aw": af["amount_as_written"], "q": af["quantity"]}
            old_vals = {"ck": h["copy_kind"], "cke": h["copy_kind_evidence"], "d": h["item_date"], "dw": h["item_date_as_written"],
                        "amt": h["amount"], "aw": h["amount_as_written"], "q": h["quantity"]}
            if new != old_vals:
                execute(conn, """UPDATE seized_item SET copy_kind = :ck, copy_kind_evidence = :cke, item_date = :d, item_date_as_written = :dw,
                                        amount = :amt, amount_as_written = :aw, quantity = :q WHERE id = :i""", {**new, "i": h["id"]})
                fields_put_right += 1
            store_identifiers(conn, words, seized_item_id=h["id"], book_id=book_id, page_ref=h["page_ref"])
        art = m["articles"]
        if not m["no"] and not m.get("told"):
            raise_issue(conn, kind="memo_number_not_read", case_id=book["case_id"], book_id=book_id, span_id=first_span["id"],
                        description=f"Articles are listed on {where} under no memo heading. They are kept as a memo without a number; "
                                    "find on the page which memo they belong to.", dedupe_key=f"memo-no:{book_id}:{fps[0]}")
        if not one(conn, "SELECT 1 AS x FROM seized_item WHERE seizure_id = :s LIMIT 1", {"s": seizure_id}):
            raise_issue(conn, kind="seizure_memo_without_items", severity="high", case_id=book["case_id"], book_id=book_id, span_id=first_span["id"],
                        description=f"{m['kind']} {memo_no} ({where}): no article was read. Open the page: the articles may be written "
                                    "in running text, or nothing was seized.", dedupe_key=f"memo-empty:{book_id}:{fps[0]}")
        if art["gaps"]:
            raise_issue(conn, kind="seizure_item_number_gap", case_id=book["case_id"], book_id=book_id, span_id=first_span["id"],
                        description=f"{m['kind']} {memo_no} ({where}): the article numbers jump: {', '.join(map(str, art['gaps'][:30]))} "
                                    "not found. Check on the page whether the memo itself leaves the number out.",
                        dedupe_key=f"memo-gap:{book_id}:{fps[0]}:{','.join(map(str, art['gaps'][:30]))}")
        if art["repeated"]:
            raise_issue(conn, kind="seizure_item_number_repeated", severity="high", case_id=book["case_id"], book_id=book_id, span_id=first_span["id"],
                        description=f"{m['kind']} {memo_no} ({where}): article number(s) {', '.join(art['repeated'])} are written more than "
                                    "once in one list. Every line is stored as written.", dedupe_key=f"memo-repeat-no:{book_id}:{fps[0]}:{','.join(art['repeated'])}")
        if m["joined"]:
            raise_issue(conn, kind="seizure_pages_joined", case_id=book["case_id"], book_id=book_id, span_id=first_span["id"],
                        description=f"{m['kind']} {memo_no}: file page(s) {', '.join(str(p['fp']) for p in m['joined'])} stand apart from the memo "
                                    f"(file pages {fps[0]}-{m['pages'][-1]['fp']}) and were joined to it because their articles carry on its numbering. Check.",
                        dedupe_key=f"memo-joined:{book_id}:{fps[0]}:{m['joined'][0]['fp']}")
    # what an earlier run stored as a "memo" and is none (pages of the property list or of the index labelled as a memo)
    false_memos = 0
    for o in rows(conn, """SELECT sz.id, sp.start_page FROM seizure sz LEFT JOIN segment_span sp ON sp.id = sz.span_id
                           WHERE sz.book_id = :b AND sz.confirmed_by IS NULL AND sz.created_by LIKE 'rule:%' AND NOT (sz.id = ANY(:k))""",
                  {"b": book_id, "k": sorted(kept)}):
        # On a page that is another paper altogether (the property list of the form, the index) nothing is a seized item of
        # a memo, whoever read it; elsewhere only the rule's own rows go and a model's reading stays for a person to see.
        fp = o["start_page"]
        another = fp in index_pages or fp in void or (fp in texts and s9_memos.other_paper(s9_memos.page_lines(texts[fp]["text"])))
        whose = "si.created_by ~ '^(rule|llm):'" if another else "si.created_by LIKE 'rule:%'"
        for h in rows(conn, f"""SELECT si.id FROM seized_item si WHERE si.seizure_id = :s AND si.confirmed_by IS NULL AND {whose}
                                AND NOT EXISTS (SELECT 1 FROM tally t WHERE t.seized_item_id = si.id AND t.confirmed_by IS NOT NULL)""", {"s": o["id"]}):
            items_removed += _delete_item(conn, h["id"])
        false_memos += _delete_memo_row(conn, o["id"])
    kinds_put_right = refresh_kinds(conn, book["case_id"])
    return StageResult("seizure", {
        "kinds_read_again_from_the_first_keyword": kinds_put_right, "articles_with_fields_read_again": fields_put_right,
        "panchnamas_that_seized_nothing": len([m for m in found if m.get("outcome") == "nothing"]), "copies_of_a_panchnama": len([m for m in found if m.get("copy_of")]),
        "memos": len(memos), "memos_with_a_number": len([m for m in memos if m["no"]]), "memos_created": made,
        "articles_read": sum(len(m["articles"]["items"]) for m in memos), "items_created": items_made, "items_already_stored": items_kept,
        "items_removed_not_borne_out": items_removed, "pieces_joined_into_their_memo": pieces_joined, "false_memos_removed": false_memos,
        "memos_with_pages_joined": len([m for m in memos if m["joined"]]), "memos_with_a_gap_in_the_numbers": len([m for m in memos if m["articles"]["gaps"]])})


def refresh_kinds(conn: Connection, case_id: int) -> int:
    """The kind of every article a MACHINE stored and no person confirmed, read again by the rule as it now stands: the
    keyword written first says what the article is (D-30: "Letter stating that Contract Note No. 6753 ..." is a letter;
    before 2 December 2026 the longest keyword won and it was stored as a contract note, so the tally looked for a
    contract note). No page is read again and no model is called. Returns how many kinds changed."""
    changed = 0
    for h in rows(conn, """SELECT si.id, si.description, si.item_kind FROM seized_item si JOIN seizure sz ON sz.id = si.seizure_id
                           WHERE sz.case_id = :c AND si.confirmed_by IS NULL AND si.created_by ~ '^(rule|llm):'""", {"c": case_id}):
        kind, _word = classify_item_kind(paper_text(h["description"]))
        if kind != h["item_kind"]:
            changed += execute(conn, "UPDATE seized_item SET item_kind = :k WHERE id = :i", {"k": kind, "i": h["id"]})
    return changed


def _drop_heading_items(conn: Connection, book_id: int) -> int:
    """Remove seized items a MACHINE stored from a heading line of the memo form, with the unconfirmed tally line that
    rests on each. An item a person entered or confirmed, or whose tally line a person decided, is left alone; so is
    one that anything else refers to (the database then refuses the removal and the item stays)."""
    found = rows(conn, """SELECT si.id, si.description FROM seized_item si
                          WHERE si.book_id = :b AND si.confirmed_by IS NULL AND si.created_by ~ '^(rule|llm):'
                            AND NOT EXISTS (SELECT 1 FROM tally t WHERE t.seized_item_id = si.id AND t.confirmed_by IS NOT NULL)""", {"b": book_id})
    removed = 0
    for it in found:
        if not HEADING_LINE.match(it["description"]):
            continue
        try:
            with conn.begin_nested():
                execute(conn, "DELETE FROM tally_reference WHERE tally_id IN (SELECT id FROM tally WHERE seized_item_id = :i)", {"i": it["id"]})
                execute(conn, "DELETE FROM tally WHERE seized_item_id = :i", {"i": it["id"]})
                execute(conn, "DELETE FROM doc_identifier WHERE seized_item_id = :i", {"i": it["id"]})
                execute(conn, "DELETE FROM item_physical WHERE seized_item_id = :i", {"i": it["id"]})
                execute(conn, "DELETE FROM seized_item WHERE id = :i", {"i": it["id"]})
            removed += 1
        except DBAPIError:
            continue
    return removed


def store_identifiers(conn: Connection, text: str, *, seized_item_id: int | None = None, handover_item_id: int | None = None,
                      book_id: int | None = None, page_ref: int | None = None) -> int:
    n = 0
    for f in find_identifiers(text):
        n += execute(conn, """
            INSERT INTO doc_identifier (seized_item_id, handover_item_id, id_kind, value_as_written, value_norm, book_id, page_ref, created_by)
            VALUES (:si, :hi, :k, :w, :n, :b, :p, 'rule:find_identifiers') ON CONFLICT DO NOTHING""",
                     {"si": seized_item_id, "hi": handover_item_id, "k": f.kind, "w": f.as_written,
                      "n": f.norm if f.kind == "other" else normalise_identifier(f.as_written), "b": book_id, "p": page_ref})
    return n
