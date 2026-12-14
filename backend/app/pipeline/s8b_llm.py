"""Claude-assisted stages (user's decision of 30 November 2026). All four are SUGGESTERS with a proof gate.

  read_pages      a third reading (engine 'claude') of pages the two engines read badly or not at all.
                  Stored beside the other readings; it never overwrites one. Numbers are still decided by the
                  two-engine comparison and a person, never by this reading alone (architecture 18.2).
  classify_pages  proposes a segment code for pages left in X99. The proposal replaces the X99 placeholder
                  with a span suggested_by 'llm:<model>'. A person confirms or rejects it like any other.
  extract_parts   proposes rows for the 23 parts from the spans of a report, suggested or confirmed.
  seizure_items   proposes the item lines of seizure memos that the rules did not read.

A stage whose model calls FAIL says so (a warning on the job and a high issue) and stops after three failures in a
row: it never reports "ok" for work that was not done.

THE PROOF GATE, applied to every row before it is stored:
  1. the page it cites must lie inside the span it was asked about;
  2. its quote must be found on that page (same normalisation as the OCR comparison: case, spacing and the
     script of digits ignored; nothing else);
  3. the table and field names must be on the allow-list read from the database catalogue;
  4. the database's own constraints must accept the row.
A row that fails 1-3 is discarded and counted; one that fails 4 is counted as refused. Counts go to llm_call
and to the job event, so the screen shows how much the model returned and how much survived.

Nothing here confirms anything, sets a status, decides a tally line, or changes a row a person entered.
With the language model switched off every function returns at once and the system runs on rules alone.
"""

from __future__ import annotations

import base64
import re
from typing import Any

import pymupdf
from sqlalchemy import Connection
from sqlalchemy.exc import DBAPIError

from app import llm
from app.config import get_settings
from app.core.storage import original_path
from app.db.session import execute, one, rows
from app.domain.text import norm_for_compare
from app.domain.values import first_date, read_number
from app.pipeline import progress
from app.pipeline.common import StageResult, get_book, page_texts, raise_issue
from app.pipeline.s8_extract import EXTRACTION_TABLES, NOT_READ, duplicate_only_spans, model_read_spans, reviewed_spans
from app.pipeline.s9_memos import is_person
from app.pipeline.s9_seizure import article_fields, physical_fields, same_article, store_identifiers

PROOF = {"id", "case_id", "charge_sheet_id", "span_id", "book_id", "page_ref", "region", "value_as_written", "value_normalised",
         "confidence", "created_by", "confirmed_by", "confirmed_at", "superseded_by", "created_at"}
# which tables a span of each code may fill (architecture 13.1). Tables that need a parent row are left to a person.
TABLES_FOR_CODE: dict[str, list[str]] = {
    "M02": ["report_header", "charge_sheet_offence", "charge_sheet_accused", "charge_sheet_property", "charge_sheet_witness", "fact_event", "complainant"],
    "M01": ["report_header"], "M03": ["fir_section"], "M11": ["complainant", "annexure_document"],
    "M12": ["annexure_document"], "M13": ["annexure_document"], "M28": ["annexure_document"],
    "M14": ["statement", "statement_mention"], "M16": ["statement", "statement_mention"], "M17": ["statement", "statement_mention"],
    "M15": ["statement", "statement_mention"],                   # institutional witnesses: labelled but never read before 2 December 2026
    "M18": ["custody_event"], "M19": ["custody_event"], "M30": ["custody_event"], "M20": ["medical_examination"],
    "M21": ["panchnama", "panch"], "M22": ["panchnama", "panch"], "M23": ["panchnama", "panch"], "M24": ["panchnama", "panch"],
    "M25": ["custody_movement"],
    "M26": ["expert_report", "expert_report_item"], "M27": ["expert_report", "expert_report_item"],
    "M29A": ["electronic_certificate"], "M29B": ["sanction"],
    "M31": ["identification_parade", "identification_parade_witness"], "M32": ["case_diary_entry"],
}
# A sub-list row belongs to a row of its parent table: (parent table, the column that points at it). The model
# returns the sub-list rows straight after their parent row; the link is made here, never by the model.
PARENT_OF: dict[str, tuple[str, str]] = {
    "panch": ("panchnama", "panchnama_id"), "statement_mention": ("statement", "statement_id"),
    "expert_report_item": ("expert_report", "expert_report_id"), "identification_parade_witness": ("identification_parade", "parade_id"),
}
# Fields with a fixed set of values (the CHECK constraints of 0005_extraction.sql) and fields the table requires.
# Telling the model saves rows from being refused by the database for a wrong spelling of a fixed value.
FIELD_HINTS = {
    "charge_sheet_accused": "only from the accused column of the charge sheet FORM, never from its story, a letter or a summary of earlier charge sheets; each "
                            "accused ONCE; list is exactly SENT_UP (this charge sheet sends them for trial) or NOT_SENT_UP (named as absconding, not arrested, without "
                            "evidence, or charge-sheeted earlier, whatever the heading of the column over them says); name is required; "
                            "no_in_sheet is the serial number the paper gives this accused, as written, or left out if it gives none; "
                            "for NOT_SENT_UP give reason as written (for example absconding, charge-sheeted earlier, no evidence), or leave it out if the paper gives none",
    "charge_sheet_offence": "act is one of IPC, CrPC, Evidence Act, BNS, BNSS, BSA, Other; section and section_as_written are required",
    "charge_sheet_witness": "lw_no (the number this list gives the witness, as written: a list may begin at another number than 1) and name are required",
    "charge_sheet_property": "item is required",
    "fir_section": "act, section and section_as_written are required",
    "fact_event": "act (what happened, in the paper's words) is required; event_date only if a date is written",
    "statement": "ONE row per statement, with all its fields together in that row (do not return the name, the date and the "
                 "recording officer as separate rows); maker (whose statement) is required; quote the line that names the maker; "
                 "leave full_text out, it is copied from the pages",
    "custody_event": "only what THIS paper records or asks for; an arrest of another accused that the paper merely mentions as earlier is no row; "
                     "person_name is the accused, also when the paper names them only once at its head; event is exactly one of arrest, remand_police, remand_judicial, remand_refused, transfer_warrant, "
                     "production_warrant, production, bail_application, bail_order, release, other; person_name is required",
    "medical_examination": "doc_kind is exactly requisition (a letter to the doctor) or report; person_name is required",
    "annexure_document": "doc_type and title are required",
    "custody_movement": "article is required",
    "case_diary_entry": "summary is required",
    "electronic_certificate": "record is required",
    "complainant": "person_name is required: the ONE person who lodged the complaint, once; never the bank, its officers named in the story, or the accused",
    "panch": "one row per panch witness, placed straight after the panchnama row it belongs to; name is required",
    "statement_mention": "one row per person the statement names, placed straight after its statement row; person_name is required, "
                         "sentence is the sentence that names the person",
    "expert_report_item": "one row per article sent or examined, placed straight after its expert_report row; item is required",
    "identification_parade_witness": "one row per identifying witness, placed straight after its identification_parade row; witness_name is required",
}
CHILD_TABLES = {"panchnama": ["panch"], "statement": ["statement_mention"], "expert_report": ["expert_report_item"],
                "identification_parade": ["identification_parade_witness"]}
HEADER_FIELDS = ["ps_name", "district", "court", "io_name", "io_rank", "report_no", "report_date", "submitted_at", "signed_on",
                 "forwarded_by", "forwarded_on", "received_by_court_on", "fir_no", "fir_date"]
FIXED_BY_CODE = {"M14": {"kind": "161"}, "M15": {"kind": "other"}, "M16": {"kind": "164"}, "M17": {"kind": "accused"}, "M21": {"kind": "spot"},
                 "M22": {"kind": "search"}, "M23": {"kind": "seizure"}, "M24": {"kind": "specimen_signature"},
                 "M26": {"report_kind": "request"}, "M27": {"report_kind": "opinion"}}
ROWS_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["rows"],
    "properties": {"rows": {"type": "array", "items": {
        "type": "object", "additionalProperties": False, "required": ["table", "page", "quote", "fields"],
        "properties": {"table": {"type": "string"}, "page": {"type": "integer"}, "quote": {"type": "string"},
                       "fields": {"type": "array", "items": {"type": "object", "additionalProperties": False, "required": ["name", "value"],
                                                             "properties": {"name": {"type": "string"}, "value": {"type": "string"}}}}}}}},
}


def quote_on_page(quote: str, page_text: str) -> bool:
    """The gate: the quoted words must be on the page. Compared after the same normalisation the OCR comparison
    uses and with spacing removed, so a line break in the scan does not hide a true quote. Pure."""
    q = re.sub(r"\s+", "", norm_for_compare(quote))
    return len(q) >= 4 and q in re.sub(r"\s+", "", norm_for_compare(page_text))


def _log_call(conn: Connection, book: dict[str, Any], purpose: str, res: llm.LLMResult, span_id: int | None = None,
              returned: int = 0, kept: int = 0, no_proof: int = 0, refused: int = 0) -> None:
    execute(conn, """INSERT INTO llm_call (case_id, book_id, span_id, purpose, model, input_tokens, output_tokens, stop_reason,
                                           rows_returned, rows_kept, rows_discarded_no_proof, rows_refused_by_database, error,
                                           cache_read_tokens, cache_write_tokens)
                     VALUES (:c, :b, :s, :p, :m, :i, :o, :st, :r, :k, :np, :rf, :e, :cr, :cw)""",
            {"c": book["case_id"], "b": book["id"], "s": span_id, "p": purpose, "m": res.model, "i": res.input_tokens, "o": res.output_tokens,
             "st": res.stop_reason, "r": returned, "k": kept, "np": no_proof, "rf": refused, "e": res.error,
             "cr": res.cache_read_tokens, "cw": res.cache_write_tokens})


def _off(stage: str) -> StageResult:
    return StageResult(stage, {"skipped": "the language model is off; rules only"})


def _budget_left(conn: Connection) -> bool:
    used = one(conn, "SELECT count(*) AS n FROM llm_call WHERE at > now() - interval '24 hours'")
    return used is not None and used["n"] < get_settings().llm_max_calls_per_day


class _Failures:
    """Model calls that failed in one stage. A stage whose calls fail must SAY so: on 1 December 2026 the API
    account had no credit, 77 calls failed in 24 seconds and the stage reported 'ok' with nothing kept.
    After three failures in a row the stage stops calling (the cause is the account or the network, not a page)."""

    def __init__(self) -> None:
        self.count, self.in_a_row, self.first, self.not_sent = 0, 0, "", 0

    def seen(self, res: llm.LLMResult) -> bool:
        """Record one call. True when the stage should stop calling."""
        if res.data is None and (res.error or "").startswith("not sent:"):
            self.not_sent += 1                     # never sent, because the calls before it failed: not a failed call itself
            return True
        if res.data is None and res.error:
            self.count += 1
            self.in_a_row += 1
            self.first = self.first or res.error
        else:
            self.in_a_row = 0
        return self.in_a_row >= 3

    def result(self, conn: Connection, book: dict[str, Any], stage: str, stats: dict[str, Any]) -> StageResult:
        if not self.count:
            return StageResult(stage, stats)
        stopped = " The stage stopped calling after three failures in a row" + (f"; {self.not_sent} more were not sent." if self.not_sent else ".") \
            if self.in_a_row >= 3 or self.not_sent else ""
        words = f"The language model FAILED on {self.count} call(s) in this stage, so its part of the work is NOT done.{stopped} First error: {self.first[:300]}"
        raise_issue(conn, kind="llm_calls_failed", severity="high", case_id=book["case_id"], book_id=book["id"],
                    description=f"{stage}: {words} Fix the cause (for example the API account's credit) and run the stage again.",
                    dedupe_key=f"llm-failed:{book['id']}:{stage}:{self.first[:80]}")
        return StageResult(stage, {**stats, "model_calls_failed": self.count, "first_error": self.first[:300]}, warnings=[words])


def clear_settled_failures(conn: Connection, book_id: int) -> int:
    """The issue "the language model FAILED on N call(s)" is the machine's own statement, and it must stop saying so once
    it is no longer true: when the LAST call for every paper of the file succeeded (a later run, or the second pass, read
    what had failed). On the first real case such an issue stayed open for a day after the paper had been read. An
    issue a person closed is not touched. Returns how many were removed."""
    still = one(conn, """SELECT count(*) AS n FROM (SELECT DISTINCT ON (span_id, purpose) error FROM llm_call
                                                   WHERE book_id = :b AND span_id IS NOT NULL AND purpose IN ('extract_parts', 'seizure_items')
                                                   ORDER BY span_id, purpose, id DESC) x WHERE error IS NOT NULL""", {"b": book_id})
    if still and still["n"]:
        return 0
    return execute(conn, """DELETE FROM issue WHERE book_id = :b AND kind = 'llm_calls_failed' AND status = 'open'
                            AND dedupe_key ~ ('^llm-failed:' || :b || ':(llm_extract|llm_retry|llm_sublists|llm_seizure|llm_second_pass):')""", {"b": book_id})


def _over(stage: str) -> StageResult:
    limit = get_settings().llm_max_calls_per_day
    return StageResult(stage, {"skipped": f"the daily limit of {limit} model calls is reached"},
                       warnings=[f"The language model was NOT used: the limit of {limit} calls in 24 hours is reached (ALIP_LLM_MAX_CALLS_PER_DAY)."])


# --------------------------------------------------------------------------- 1. third reading of hard pages
def read_pages(conn: Connection, book_id: int) -> StageResult:
    if not llm.enabled():
        return _off("llm_read")
    if not _budget_left(conn):
        return _over("llm_read")
    s = get_settings()
    book = get_book(conn, book_id)
    weak = rows(conn, """
        SELECT p.id, p.file_page FROM page p
        WHERE p.book_id = :b AND NOT EXISTS (SELECT 1 FROM page_ocr o WHERE o.page_id = p.id AND o.engine = 'claude')
          AND (EXISTS (SELECT 1 FROM issue i WHERE i.page_id = p.id AND i.kind = 'poor_page')
               OR (SELECT count(*) FROM page_ocr o WHERE o.page_id = p.id AND o.word_count > 0) < 2
               OR (SELECT min(o.avg_confidence) FROM page_ocr o WHERE o.page_id = p.id AND o.engine <> 'pdftext') < :low)
          AND NOT EXISTS (SELECT 1 FROM page_ocr o WHERE o.page_id = p.id AND o.engine = 'pdftext' AND o.word_count > 0)
        ORDER BY p.file_page LIMIT :lim""", {"b": book_id, "low": s.ocr_low_conf_word, "lim": s.llm_max_vision_pages_per_book})
    schema = {"type": "object", "additionalProperties": False, "required": ["text", "legible"],
              "properties": {"text": {"type": "string"}, "legible": {"type": "boolean"}}}
    read = failed = 0
    fails = _Failures()
    calls = []
    with pymupdf.open(original_path(book["case_id"], book["sha256"])) as doc:
        for p in weak:
            jpg = doc[p["file_page"] - 1].get_pixmap(dpi=150).tobytes("jpg", jpg_quality=80)
            calls.append({"content": [
                {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": base64.standard_b64encode(jpg).decode("ascii")}},
                {"type": "text", "text": "Transcribe this page exactly as written, line by line, in the script it is written in. "
                                         "Do not translate, summarise, correct or add anything. Where a word cannot be read write [illegible]. "
                                         "Set legible to false if most of the page cannot be read. An empty page gives an empty text."}],
                "schema": schema, "effort": llm.effort_for("read_page"), "max_tokens": 32000})
    for p, res in zip(weak, llm.complete_many(calls, on_wait=lambda d, t: progress.tick(d, t)), strict=True):
        if True:
            _log_call(conn, book, "read_page", res, returned=1 if res.data else 0, kept=1 if res.data else 0)
            fails.seen(res)
            if res.data is None:
                failed += 1
                continue
            execute(conn, """INSERT INTO page_ocr (page_id, engine, text, avg_confidence, engine_version, lang, word_count)
                             VALUES (:p, 'claude', :t, NULL, :v, 'auto', :n) ON CONFLICT (page_id, engine) DO NOTHING""",
                    {"p": p["id"], "t": res.data["text"], "v": res.model, "n": len(res.data["text"].split())})
            read += 1
            if not res.data["legible"]:
                raise_issue(conn, kind="page_illegible", severity="high", case_id=book["case_id"], book_id=book_id, page_id=p["id"],
                            description=f"File page {p['file_page']}: the two OCR engines and the model reading all found it hard to read. "
                                        "Look at the scan; treat nothing from this page as read.", dedupe_key=f"illegible:{p['id']}")
    return fails.result(conn, book, "llm_read", {"weak_pages": len(weak), "read": read, "failed": failed, "model": llm.model_name(),
                                                 "note": "a third reading stored beside the engine readings; it overwrites nothing"})


# --------------------------------------------------------------------------- 2. propose codes for X99 pages
def split_x99(conn: Connection, book_id: int) -> int:
    """An unclassified label of several pages back into one label per page, so that every page is put to the model.

    Why (13 December 2026, Navsari, Varacha): pages outside every charge sheet were not asked about in the first reading;
    stage join_pages then joined neighbouring X99 pages into one X99 label of many pages, and when the charge sheets were
    worked out and the model was asked again, it was asked only about one-page X99 labels: 480 pages stayed unclassified
    without ever being read. No row is deleted (values, chunks and reviews may point at a label): the label keeps its
    first page and each further page gets its own X99. Only a machine's label; one a person confirmed is never touched.
    Returns how many labels were split."""
    multi = rows(conn, """SELECT id, charge_sheet_id, region, start_page, end_page, suggested_by, rule_name, score
                          FROM segment_span WHERE book_id = :b AND code = 'X99' AND confirmed_by IS NULL AND parent_span_id IS NULL
                            AND end_page > start_page ORDER BY start_page""", {"b": book_id})
    for x in multi:
        execute(conn, """INSERT INTO segment_span (charge_sheet_id, book_id, code, region, start_page, end_page, suggested_by, rule_name,
                                                  evidence_page, score, note)
                         SELECT :cs, :b, 'X99', :rg, g, g, :by, :rn, g, :sc, 'a page of an unclassified label of several pages, put on its own'
                         FROM generate_series(CAST(:s AS integer), CAST(:e AS integer)) AS g""",
                {"cs": x["charge_sheet_id"], "b": book_id, "rg": x["region"], "by": x["suggested_by"], "rn": x["rule_name"],
                 "sc": x["score"], "s": x["start_page"] + 1, "e": x["end_page"]})
        execute(conn, "UPDATE segment_span SET end_page = start_page WHERE id = :id", {"id": x["id"]})
    return len(multi)


def classify_pages(conn: Connection, book_id: int) -> StageResult:
    if not llm.enabled():
        return _off("llm_segments")
    if not _budget_left(conn):
        return _over("llm_segments")
    s = get_settings()
    book = get_book(conn, book_id)
    supplementary = book["kind"] == "supplementary"
    texts = page_texts(conn, book_id)
    split = split_x99(conn, book_id)
    x99 = rows(conn, """SELECT s.id, s.start_page AS file_page,
                               (SELECT e.charge_sheet_id FROM charge_sheet_extent e WHERE e.book_id = s.book_id
                                  AND s.start_page BETWEEN e.start_page AND e.end_page ORDER BY e.start_page LIMIT 1) AS cs
                        FROM segment_span s WHERE s.book_id = :b AND s.code = 'X99' AND s.confirmed_by IS NULL AND s.start_page = s.end_page
                        ORDER BY s.start_page""", {"b": book_id})
    x99 = [x for x in x99 if texts.get(x["file_page"], {}).get("text", "").strip() and (supplementary or x["cs"] is not None)]
    if not x99:
        return StageResult("llm_segments", {"x99_pages": 0, "x99_split": split})
    menu = rows(conn, """SELECT code, name FROM segment_code WHERE code <> 'X99' AND NOT in_form_column AND code <> 'M29'
                         AND ((:supp AND (code = 'M33' OR family = 'X')) OR (NOT :supp AND side = 'report' AND code <> 'M33')) ORDER BY code""",
                {"supp": supplementary})
    allowed = {m["code"] for m in menu}
    schema = {"type": "object", "additionalProperties": False, "required": ["pages"],
              "properties": {"pages": {"type": "array", "items": {
                  "type": "object", "additionalProperties": False, "required": ["page", "code", "quote", "starts_new_paper"],
                  "properties": {"page": {"type": "integer"}, "code": {"type": "string", "enum": sorted(allowed)}, "quote": {"type": "string"},
                                 "starts_new_paper": {"type": "boolean"}}}}}}
    proposals: dict[int, dict[str, Any]] = {}
    calls = no_proof = 0
    fails = _Failures()
    instructions = ("For each page in the papers below, say which kind of paper it is, choosing one code from this list:\n"
                    + "\n".join(f"{m['code']}  {m['name']}" for m in menu)
                    + "\n\nGive the page number, the code, and as quote the exact words on that page that show what it is (its heading, or "
                      "its first line if it continues a paper from the page before). Set starts_new_paper to true only if a new paper "
                      "begins on the page. Leave a page out if you cannot tell.")
    batches = [x99[i:i + s.llm_classify_pages_per_call] for i in range(0, len(x99), s.llm_classify_pages_per_call)]
    answers = llm.complete_many([{"content": [{"type": "text", "text":
                                     llm.papers_block([(b["file_page"], texts[b["file_page"]]["text"]) for b in batch], max_chars_per_page=2500)}],
                                  "schema": schema, "effort": llm.effort_for("classify"), "max_tokens": 32000, "stable": instructions}
                                 for batch in batches], on_wait=lambda d, t: progress.tick(d, t))
    for batch, res in zip(batches, answers, strict=True):
        calls += 1
        fails.seen(res)
        got = (res.data or {}).get("pages", [])
        kept = 0
        wanted = {b["file_page"] for b in batch}
        for g in got:
            if g["page"] in wanted and g["code"] in allowed and quote_on_page(g["quote"], texts[g["page"]]["text"]):
                proposals[g["page"]] = g
                kept += 1
            else:
                no_proof += 1
        _log_call(conn, book, "classify_pages", res, returned=len(got), kept=kept, no_proof=len(got) - kept)
    by_page = {x["file_page"]: x for x in x99}
    made = 0
    pages = sorted(proposals)
    i = 0
    while i < len(pages):                                         # join neighbouring pages of one paper into one suggestion
        start = pages[i]
        code, cs = proposals[start]["code"], by_page[start]["cs"]
        end = start
        while (i + 1 < len(pages) and pages[i + 1] == end + 1 and proposals[pages[i + 1]]["code"] == code
               and by_page[pages[i + 1]]["cs"] == cs and not proposals[pages[i + 1]]["starts_new_paper"]):
            i += 1
            end = pages[i]
        for fp in range(start, end + 1):
            execute(conn, "DELETE FROM segment_span WHERE id = :id AND code = 'X99' AND confirmed_by IS NULL", {"id": by_page[fp]["id"]})
        needs_report = not (code.startswith("X") or code.startswith("M33"))
        execute(conn, """INSERT INTO segment_span (charge_sheet_id, book_id, code, start_page, end_page, suggested_by, rule_name,
                                                  evidence_page, evidence_text, score, note)
                         VALUES (:cs, :b, :c, :s, :e, :by, 'llm_classify', :s, :q, 0.5, 'proposed by the language model; a person confirms')""",
                {"cs": cs if needs_report else None, "b": book_id, "c": code, "s": start, "e": end, "by": f"llm:{llm.model_name()}",
                 "q": proposals[start]["quote"][:500]})
        made += 1
        i += 1
    if made and not supplementary:
        from app.pipeline.s7_segments import suggest_statuses

        suggest_statuses(conn, book["case_id"])                  # the new suggestions may decide a PRESENT / MISFILED suggestion
    return fails.result(conn, book, "llm_segments", {
        "x99_pages": len(x99), "x99_split": split, "calls": calls, "pages_proposed": len(proposals), "spans_suggested": made,
        "discarded_no_proof": no_proof, "still_x99": len(x99) - len(proposals), "model": llm.model_name()})


# --------------------------------------------------------------------------- 3. the 23 parts
def _catalogue(conn: Connection, table: str) -> dict[str, str]:
    return {r["column_name"]: r["data_type"] for r in rows(
        conn, "SELECT column_name, data_type FROM information_schema.columns WHERE table_schema = 'alip' AND table_name = :t", {"t": table})
        if r["column_name"] not in PROOF}


def _coerce(value: str, data_type: str) -> Any:
    """A model's string into the column's type, or ValueError. Dates must be day-first as the papers write them."""
    v = value.strip()
    if not v:
        raise ValueError("empty")
    if data_type == "date":
        d = first_date(v)
        if d is None:
            raise ValueError("not a date")
        return d.value
    if data_type == "integer":
        return int(re.sub(r"[^\d-]", "", v))
    if data_type == "numeric":
        n = read_number(v)
        if n is None:
            raise ValueError("not a number")
        return n
    if data_type == "boolean":
        return v.lower() in ("true", "yes", "1")
    return v[:2000]


def extract_parts(conn: Connection, book_id: int, only_missing_sublists: bool = False, only_failed: bool = False,
                  read_again: bool = False) -> StageResult:
    """A paper the model has read with success is not read again (and not paid for again) unless read_again is set.
    only_missing_sublists: read again ONLY the papers whose sub-list (persons named in a statement, panch witnesses,
    articles sent to an expert) is still empty. Used once after the bug that refused every sub-list row.
    only_failed: read again ONLY the papers whose last model call failed (cut off, refused, network)."""
    stage = "llm_sublists" if only_missing_sublists else "llm_retry" if only_failed else "llm_extract"
    if not llm.enabled():
        return _off(stage)
    if not _budget_left(conn):
        return _over(stage)
    s = get_settings()
    book = get_book(conn, book_id)
    texts = page_texts(conn, book_id)
    actor = f"llm:{llm.model_name()}"
    spans = rows(conn, """SELECT * FROM segment_span WHERE book_id = :b AND charge_sheet_id IS NOT NULL AND parent_span_id IS NULL
                          ORDER BY start_page, id""", {"b": book_id})   # suggested spans too, as in s8_extract.run; a child span is never read by itself
    spans = [sp for sp in spans if sp["code"] in TABLES_FOR_CODE]
    skip = reviewed_spans(conn, [sp["id"] for sp in spans]) | duplicate_only_spans(conn, book_id, spans)
    spans = [sp for sp in spans if sp["id"] not in skip]         # a span a person has worked on is not read again
    already = model_read_spans(conn, book_id)
    if not (read_again or only_missing_sublists or only_failed):
        spans = [sp for sp in spans if sp["id"] not in already]  # read once with success: not read, and not paid for, again
    if only_missing_sublists:
        def lacks(sp: dict[str, Any]) -> bool:
            subs = [t for t in TABLES_FOR_CODE[sp["code"]] if t in PARENT_OF]
            return bool(subs) and not any(one(conn, f"SELECT 1 AS x FROM {t} WHERE span_id = :s LIMIT 1", {"s": sp["id"]}) for t in subs)
        spans = [sp for sp in spans if lacks(sp)]
    if only_failed:
        failed = {r["span_id"] for r in rows(conn, """
            SELECT DISTINCT ON (span_id) span_id, error FROM llm_call WHERE book_id = :b AND purpose = 'extract_parts' AND span_id IS NOT NULL
            ORDER BY span_id, id DESC""", {"b": book_id}) if r["error"]}
        spans = [sp for sp in spans if sp["id"] in failed]
    ids = [sp["id"] for sp in spans]
    for child, (parent_table, column) in PARENT_OF.items():      # a rule's sub-list row moved under a model row goes with that row
        execute(conn, f"""DELETE FROM {child} c USING {parent_table} p WHERE c.{column} = p.id AND p.span_id = ANY(:ids)
                          AND p.created_by LIKE 'llm:%' AND p.confirmed_by IS NULL AND c.confirmed_by IS NULL AND c.created_by LIKE 'rule:%'""", {"ids": ids})
    for table in reversed(EXTRACTION_TABLES):                    # only this stage's own unconfirmed rows are replaced
        execute(conn, f"""DELETE FROM {table} t WHERE t.span_id = ANY(:ids) AND t.confirmed_by IS NULL AND t.created_by LIKE 'llm:%'""", {"ids": ids})
    totals = {"spans": len(spans), "papers_already_read_not_read_again": len(already), "calls": 0, "returned": 0, "kept": 0, "discarded_no_proof": 0, "refused_by_database": 0, "errors": 0,
              "rule_rows_replaced": 0, "rule_rows_kept_linked": 0}
    fails = _Failures()
    # Every piece of work is (span, its pages, the tables asked for). All of them go out together (one batch at half price);
    # an answer too long to finish is cut smaller and sent in the next round, down to one page and one table.
    tables_of = {sp["id"]: TABLES_FOR_CODE[sp["code"]] for sp in spans}
    cols_of: dict[int, dict[str, dict[str, str]]] = {}
    menu_of: dict[int, dict[str, str]] = {}
    work: list[tuple[dict[str, Any], list[tuple[int, str]], list[str]]] = []
    for span in spans:
        tables = tables_of[span["id"]]
        cols_of[span["id"]] = {t: _catalogue(conn, t) for t in tables if t != "report_header"}
        menu_of[span["id"]] = {}
        for t in tables:
            names = HEADER_FIELDS if t == "report_header" else [c for c in cols_of[span["id"]][t] if not c.endswith("_id") and c not in FIXED_BY_CODE.get(span["code"], {})]
            menu_of[span["id"]][t] = f"table {t}: fields {', '.join(names)}" + (f"  ({FIELD_HINTS[t]})" if t in FIELD_HINTS else "")
        pages = [(fp, texts[fp]["text"]) for fp in range(span["start_page"], span["end_page"] + 1) if fp in texts and texts[fp]["text"].strip()]
        work += [(span, pages[i:i + s.llm_max_span_pages_per_call], list(tables)) for i in range(0, len(pages), s.llm_max_span_pages_per_call)]

    def instructions(span: dict[str, Any], asked: list[str]) -> str:
        # the same for every paper of one part (157 papers of M28 in the first case): sent first, read from the cache
        return (f"The pages in the papers below are one paper of a charge sheet (segment {span['code']}). Extract what is written into rows of these tables:\n"
                + "\n".join(menu_of[span["id"]][t] for t in asked)
                + "\n\nOne row per thing (one accused, one witness, one section, one dated event, one document ...). For table "
                  "report_header return one row per FIELD you find, with a single field in it. Take EVERY row of every list on the "
                  "pages (every accused, every witness, every article of a property list, every panch): a list that runs over "
                  "several pages is read to its last row. Each row needs the file page and an exact "
                  "quote of the words it was read from. Give each field's value exactly as written; dates as written (day first). "
                  "Use only the field names listed. Where the paper says nothing was seized / not specified / nil for property, "
                  "return that as a charge_sheet_property row with item \"not stated\" and is_not_stated true.")

    while work:
        answers = llm.complete_many([{"content": [*_sent_up_note(conn, span), {"type": "text", "text": llm.papers_block(chunk)}], "schema": ROWS_SCHEMA,
                                      "effort": llm.effort_for("extract"), "max_tokens": 64000, "stable": instructions(span, asked)}
                                     for span, chunk, asked in work], on_wait=lambda d, t: progress.tick(d, t, "pieces"))
        next_round: list[tuple[dict[str, Any], list[tuple[int, str]], list[str]]] = []
        for (span, chunk, asked), res in zip(work, answers, strict=True):
            tables = tables_of[span["id"]]
            cols = cols_of[span["id"]]
            totals["calls"] += 1
            if res.data is None and res.stop_reason == "max_tokens" and (len(chunk) > 1 or len(asked) > 1):
                # the answer for these pages was too long to finish (a long list of witnesses or articles): nothing of
                # a cut-off answer is used; the pages are read again in two halves, and so on down to single pages.
                # A SINGLE page whose answer is still too long (the first page of a form that feeds seven tables) is asked
                # again table by table. Before 2 December 2026 such a page simply failed and waited for an operator.
                _log_call(conn, book, "extract_parts", res, span["id"])
                totals["split_and_read_again"] = totals.get("split_and_read_again", 0) + 1
                if len(chunk) > 1:
                    next_round += [(span, chunk[:len(chunk) // 2], asked), (span, chunk[len(chunk) // 2:], asked)]
                else:
                    next_round += [(span, chunk, asked[:len(asked) // 2]), (span, chunk, asked[len(asked) // 2:])]
                continue
            fails.seen(res)
            if res.data is None:
                totals["errors"] += 1
                _log_call(conn, book, "extract_parts", res, span["id"])
                continue
            page_text = dict(chunk)
            got = res.data.get("rows", [])
            kept = no_proof = refused = 0
            filled: set[str] = set()
            last_id: dict[str, int] = {}                          # table -> the row of it stored last, for its sub-list rows
            for r in got:
                if r["table"] not in tables or r["page"] not in page_text or not quote_on_page(r["quote"], page_text[r["page"]]):
                    no_proof += 1
                    continue
                fields = {f["name"]: f["value"] for f in r["fields"]}
                if r["table"] == "report_header":
                    ok: int | bool | None = _store_header(conn, book, span, r, fields, actor)
                else:
                    ok = _store_row(conn, book, span, r, fields, cols[r["table"]], actor, last_id)
                if ok is None:
                    no_proof += 1
                elif ok:
                    kept += 1
                    filled.add(r["table"])
                    if not isinstance(ok, bool):
                        last_id[r["table"]] = ok
                else:
                    refused += 1
            # Two machines must not both fill one table for one paper. Where the model's rows passed the proof gate,
            # the RULE's unconfirmed rows for the same span and table are removed (the span was untouched by a person:
            # reviewed spans are skipped above). The model reads more fields; the rule stays the fallback when it is off.
            for table in filled - {"report_header"}:
                try:
                    with conn.begin_nested():
                        for child in CHILD_TABLES.get(table, []):   # rows that point at the rows being replaced
                            if child in filled or table not in last_id:
                                execute(conn, f"DELETE FROM {child} WHERE span_id = :s AND confirmed_by IS NULL AND created_by LIKE 'rule:%'", {"s": span["id"]})
                            else:
                                # the model gave no sub-list: what the RULE read (the panch witnesses of a memo) is kept and
                                # moved under the model's row, not thrown away with the rule's parent row
                                execute(conn, f"UPDATE {child} SET {PARENT_OF[child][1]} = :new WHERE span_id = :s AND created_by LIKE 'rule:%'",
                                        {"new": last_id[table], "s": span["id"]})
                        totals["rule_rows_replaced"] += execute(
                            conn, f"DELETE FROM {table} WHERE span_id = :s AND confirmed_by IS NULL AND created_by LIKE 'rule:%'", {"s": span["id"]})
                except DBAPIError:
                    totals["rule_rows_kept_linked"] += 1          # something still points at them: both sets stay, a person sorts it out
            _log_call(conn, book, "extract_parts", res, span["id"], returned=len(got), kept=kept, no_proof=no_proof, refused=refused)
            totals["returned"] += len(got)
            totals["kept"] += kept
            totals["discarded_no_proof"] += no_proof
            totals["refused_by_database"] += refused
        work = next_round
    totals["statement_rows_joined"] = sum(tidy_statements(conn, sp, texts) for sp in spans if "statement" in TABLES_FOR_CODE[sp["code"]])
    totals["panchnama_rows_joined"] = sum(tidy_panchnamas(conn, sp) for sp in spans if "panchnama" in TABLES_FOR_CODE[sp["code"]])
    totals["nameless_rows_removed"] = drop_nameless(conn, [sp["id"] for sp in spans])
    return fails.result(conn, book, stage, {**totals, "model": llm.model_name(), "note": "every kept row quotes its page and is unconfirmed"})


def _sent_up_note(conn: Connection, span: dict[str, Any]) -> list[dict[str, Any]]:
    """For the form of a charge sheet: whom it sends for trial, already worked out from all the files together (D-49, D-50)."""
    if span["code"] != "M02":
        return []
    names = [r["value"] for r in rows(conn, "SELECT value FROM charge_sheet_note WHERE charge_sheet_id = :i AND kind = 'sent_up' ORDER BY id", {"i": span["charge_sheet_id"]})]
    return [{"type": "text", "text": "This charge sheet sends for trial only: " + "; ".join(names) + ". Every other accused of its accused column is NOT_SENT_UP."}] if names else []


_STATEMENT_FIELDS = ("maker", "recorded_on", "recorded_on_as_written", "recorded_by", "place", "withheld_portion")


def tidy_statements(conn: Connection, span: dict[str, Any], texts: dict[int, dict[str, Any]]) -> int:
    """One statement, one row, WITH what was said. Returns how many rows were joined into another.

    The model often returns a statement in pieces: one row quoting the name line, one the date, one the officer's
    signature (seen on the first real run: 111 rows for 73 statements, none with the statement's words). Here the
    pieces of one span are joined: a row that names no maker, or the same maker, belongs to the statement before it,
    and gives it the fields that one lacks. Then each statement gets its pages and its full text, which are copied
    from the stored pages by this code, not by the model. Only the model's own unconfirmed rows are touched."""
    own = "span_id = :s AND created_by ~ '^(llm|rule):' AND confirmed_by IS NULL AND superseded_by IS NULL"
    found = [{**r, "maker": None if r["maker"] == NOT_READ else r["maker"]}
             for r in rows(conn, f"SELECT * FROM statement WHERE {own} ORDER BY page_ref, (maker = :nr), id", {"s": span["id"], "nr": NOT_READ})]
    joined = 0
    kept: list[dict[str, Any]] = []
    for row in found:
        head = kept[-1] if kept else None
        same = head is not None and (not row["maker"] or not head["maker"] or norm_for_compare(row["maker"]) == norm_for_compare(head["maker"] or ""))
        if head is None or not same:
            kept.append(row)
            continue
        # a rule takes the first date of a page for the date of the statement: on a later page that is a date of the story
        gain = {f: row[f] for f in _STATEMENT_FIELDS if row[f] is not None and head[f] is None and not row["created_by"].startswith("rule:")}
        if gain:
            execute(conn, f"UPDATE statement SET {', '.join(f'{f} = :{f}' for f in gain)} WHERE id = :id", {**gain, "id": head["id"]})
            head.update(gain)
        execute(conn, "UPDATE statement_mention SET statement_id = :to WHERE statement_id = :old", {"to": head["id"], "old": row["id"]})
        execute(conn, "DELETE FROM statement WHERE id = :id", {"id": row["id"]})
        joined += 1
    for i, row in enumerate(kept):
        start = span["start_page"] if i == 0 else row["page_ref"]
        end = kept[i + 1]["page_ref"] - 1 if i + 1 < len(kept) and kept[i + 1]["page_ref"] > start else span["end_page"]
        end = max(end, start)
        words = "\n\n".join(texts[fp]["text"] for fp in range(start, end + 1) if fp in texts)
        execute(conn, "UPDATE statement SET start_page = :s, end_page = :e, full_text = :t WHERE id = :id",
                {"s": start, "e": end, "t": words or None, "id": row["id"]})
        _from_the_pages(conn, row, span["code"], (texts.get(start) or {}).get("text") or "", (texts.get(end) or {}).get("text") or "")
    return joined


_OFFICER = re.compile(r"\(?\s*\b((?:[A-Z]\.?\s?){1,3}[A-Z][a-z]{2,})\s*\)?\s*,?\s*(?i:police\s+(?:sub\s*-?\s*)?inspector|inspector\s+of\s+police|sub\s+inspector|p\.?s\.?i\b)")
_RANK = re.compile(r"\b(police\s+(?:sub\s*-?\s*)?inspector|inspector\s+of\s+police)\b", re.IGNORECASE)
_HEAD_DATE = re.compile(r"^\W*(?:statement\s+)?(?:dated?|dt)\b", re.IGNORECASE)


def _from_the_pages(conn: Connection, row: dict[str, Any], code: str, first: str, last: str) -> None:
    """What a statement's own head and foot say and no reading gave: whose it is, its date, the officer who took it. A date is
    taken only from a line at the head that is a date line, never from the story. Nothing already read is changed."""
    from app.pipeline.s7c_join_pages import content, maker

    head, foot = content(first)[:5], content(last)[-8:]
    new: dict[str, Any] = {}
    if not row["maker"] and (who := maker(first)):
        new["maker"] = who
    of_the_story = row["created_by"].startswith("rule:") and not row["maker"]      # a date the rule took from the story of a page without its head
    if row["recorded_on"] is None or of_the_story:
        d = (None if of_the_story else first_date(row["recorded_on_as_written"] or "")) or next((x for ln in head if _HEAD_DATE.match(ln) and (x := first_date(ln))), None)
        if d:
            new |= {"recorded_on": d.value, "recorded_on_as_written": d.as_written if of_the_story else row["recorded_on_as_written"] or d.as_written}
    if not row["recorded_by"]:
        signed = " ".join(foot)
        names, rank = _OFFICER.findall(signed), _RANK.search(signed)
        if names or rank:                                         # the last signature of the paper; its rank when no name is typed
            new["recorded_by"] = re.sub(r"\s+", " ", names[-1]).strip() if names else rank.group(1) if rank else None
    if code == "M17" and row["kind"] != "accused":
        new["kind"] = "accused"
    if new:
        execute(conn, f"UPDATE statement SET {', '.join(f'{k} = :{k}' for k in new)} WHERE id = :id", {**new, "id": row["id"]})


def tidy_panchnamas(conn: Connection, span: dict[str, Any]) -> int:
    """One panchnama, one row: the model often gives its heading, its date and what was seen as separate rows (four for one
    paper of the second real case). The pieces of one paper are joined; the first keeps its own values and gains the rest."""
    found = rows(conn, "SELECT * FROM panchnama WHERE span_id = :s AND created_by LIKE 'llm:%' AND confirmed_by IS NULL AND superseded_by IS NULL ORDER BY page_ref, id", {"s": span["id"]})
    if len(found) < 2:
        return 0
    head, fields = found[0], [k for k in found[0] if k not in PROOF and k not in ("kind", "start_page", "end_page")]
    gain: dict[str, Any] = {"start_page": span["start_page"], "end_page": span["end_page"]}
    for r in found[1:]:
        gain |= {k: r[k] for k in fields if r[k] is not None and head[k] is None and k not in gain}
        execute(conn, "UPDATE panch SET panchnama_id = :to WHERE panchnama_id = :old", {"to": head["id"], "old": r["id"]})
        execute(conn, "DELETE FROM panchnama WHERE id = :i", {"i": r["id"]})
    execute(conn, f"UPDATE panchnama SET {', '.join(f'{k} = :{k}' for k in gain)} WHERE id = :id", {**gain, "id": head["id"]})
    return len(found) - 1


def drop_nameless(conn: Connection, span_ids: list[int]) -> int:
    """A rule cannot read whose arrest, remand or medical paper a page is: it says so and waits for the model. Where the model
    has read the paper with success, that empty row has done its work and goes (54 of 305 such rows in the second real case)."""
    if not span_ids:
        return 0
    n = 0
    for table in ("custody_event", "medical_examination"):
        n += execute(conn, f"""DELETE FROM {table} t WHERE t.span_id = ANY(:s) AND t.person_name = :nr AND t.created_by LIKE 'rule:%' AND t.confirmed_by IS NULL
                               AND EXISTS (SELECT 1 FROM llm_call c WHERE c.span_id = t.span_id AND c.purpose = 'extract_parts' AND c.error IS NULL)""", {"s": span_ids, "nr": NOT_READ})
    return n


def tidy_parts(conn: Connection, book_id: int) -> StageResult:
    """The joining step on its own, for a book that was read before the step existed. No model call is made."""
    texts = page_texts(conn, book_id)
    spans = rows(conn, "SELECT * FROM segment_span WHERE book_id = :b AND id IN (SELECT span_id FROM statement) ORDER BY start_page, id", {"b": book_id})
    joined = sum(tidy_statements(conn, sp, texts) for sp in spans)
    left = one(conn, "SELECT count(*) AS n, count(full_text) AS with_text FROM statement WHERE book_id = :b AND superseded_by IS NULL", {"b": book_id})
    return StageResult("tidy_parts", {"statement_spans": len(spans), "statement_rows_joined": joined,
                                      "statements": left["n"] if left else 0, "statements_with_their_text": left["with_text"] if left else 0})


def _store_row(conn: Connection, book: dict[str, Any], span: dict[str, Any], r: dict[str, Any], fields: dict[str, str],
               catalogue: dict[str, str], actor: str, last_id: dict[str, int] | None = None) -> int | bool | None:
    """Store one proposed row. Returns its id, None if it carried nothing usable, False if the database refused it."""
    values: dict[str, Any] = {}
    for name, raw in fields.items():
        if name not in catalogue or name.endswith("_id"):
            continue                                              # not on the allow-list: ignored
        try:
            values[name] = _coerce(raw, catalogue[name])
        except ValueError:
            continue
    # the fixed value of the paper's own table only ('kind' of a statement is not a column of statement_mention: on the
    # first run with sub-lists this line gave every sub-list row an unknown column and the database refused all 462)
    values.update({k: v for k, v in FIXED_BY_CODE.get(span["code"], {}).items() if k in catalogue})
    if not values:
        return None
    if r["table"] == "charge_sheet_accused" and values.get("list") == "NOT_SENT_UP":
        values.setdefault("reason", "[reason not read: enter from the page]")
    # links the model cannot know and must not invent: they are set here from what the database already holds
    if r["table"] == "fir_section":
        fir = one(conn, "SELECT fir_id FROM charge_sheet WHERE id = :id", {"id": span["charge_sheet_id"]})
        if not fir or not fir["fir_id"]:
            return False
        values["fir_id"] = fir["fir_id"]
    if r["table"] in PARENT_OF:
        parent_table, column = PARENT_OF[r["table"]]
        parent = (last_id or {}).get(parent_table)
        if parent is None:                                        # no parent row in this answer: the span's own, if it has just one
            found = rows(conn, f"SELECT id FROM {parent_table} WHERE span_id = :s AND superseded_by IS NULL ORDER BY id", {"s": span["id"]})
            parent = found[0]["id"] if len(found) == 1 else None
        if parent is None:
            return False
        values[column] = parent
    data = {**values, "case_id": book["case_id"], "charge_sheet_id": span["charge_sheet_id"], "span_id": span["id"], "book_id": book["id"],
            "page_ref": r["page"], "region": span["region"], "value_as_written": r["quote"][:2000], "confidence": 0.5, "created_by": actor}
    try:
        with conn.begin_nested():
            made = one(conn, f"INSERT INTO {r['table']} ({', '.join(data)}) VALUES ({', '.join(':' + k for k in data)}) RETURNING id", data)
        return int(made["id"]) if made else False
    except DBAPIError:
        return False                                              # a constraint refused it (a missing required field, a bad value)


def _store_header(conn: Connection, book: dict[str, Any], span: dict[str, Any], r: dict[str, Any], fields: dict[str, str], actor: str) -> bool | None:
    stored = False
    fir = one(conn, "SELECT fir_id FROM charge_sheet WHERE id = :id", {"id": span["charge_sheet_id"]})
    for name, raw in fields.items():
        if name not in HEADER_FIELDS or not raw.strip() or not quote_on_page(raw, r["quote"]):
            continue                                              # the value itself must be inside the quoted words
        entity, entity_id = ("fir", fir["fir_id"]) if name.startswith("fir_") and fir else ("charge_sheet", span["charge_sheet_id"])
        d = first_date(raw) if name.endswith(("_date", "_on")) else None
        execute(conn, """INSERT INTO fact_source (case_id, entity, entity_id, field, span_id, book_id, page_ref, value_as_written,
                                                 value_normalised, confidence, created_by)
                         VALUES (:c, :e, :id, :f, :s, :b, :p, :w, :n, 0.5, :by)
                         ON CONFLICT (entity, entity_id, field, book_id, page_ref, value_as_written) DO NOTHING""",
                {"c": book["case_id"], "e": entity, "id": entity_id, "f": name, "s": span["id"], "b": book["id"], "p": r["page"],
                 "w": r["quote"][:1000], "n": d.value.isoformat() if d else raw.strip()[:500], "by": actor})
        stored = True
    return stored or None


# --------------------------------------------------------------------------- 4. items of seizure memos
def seizure_items(conn: Connection, book_id: int) -> StageResult:
    if not llm.enabled():
        return _off("llm_seizure")
    if not _budget_left(conn):
        return _over("llm_seizure")
    book = get_book(conn, book_id)
    texts = page_texts(conn, book_id)
    memos = rows(conn, """SELECT sz.id, sz.memo_no, sp.id AS span_id, sp.start_page, sp.end_page FROM seizure sz
                          JOIN segment_span sp ON sp.id = sz.span_id WHERE sz.book_id = :b ORDER BY sp.start_page, sz.id""", {"b": book_id})
    fails = _Failures()
    done = model_read_spans(conn, book_id, "seizure_items")       # a memo read once with success is not read again
    memos = [m for m in memos if m["span_id"] not in done]
    schema = {"type": "object", "additionalProperties": False, "required": ["items"],
              "properties": {"items": {"type": "array", "items": {
                  "type": "object", "additionalProperties": False, "required": ["item_no", "page", "description"],
                  "properties": {"item_no": {"type": "string"}, "page": {"type": "integer"}, "description": {"type": "string"}}}}}}
    totals = {"memos": len(memos), "returned": 0, "kept": 0, "discarded_no_proof": 0, "already_listed": 0}
    instructions = ("The papers below are a seizure memo (panchnama). List every article or document it says was SEIZED, one per item, in the order written. "
                    "item_no is the item's number exactly as written. description is the item's line copied exactly, character for character, "
                    "without its number. Do not list the panch witnesses, the accused, or anything that was not seized. "
                    "The names at the head and at the foot of a panchnama are its witnesses, also when they are numbered: never articles. A panchnama often "
                    "tells in running text what was taken (specimen signatures put in a sealed cover, a contract note, a letter): give each such thing once, as "
                    "the words that name it, with item_no \"\". Documents only shown to the accused or described, and not taken, are not articles. "
                    "If nothing was seized, return an empty list.")
    work = []
    for memo in memos:
        pages = [(fp, texts[fp]["text"]) for fp in range(memo["start_page"], memo["end_page"] + 1) if fp in texts and texts[fp]["text"].strip()]
        if pages:
            work.append((memo, pages))
    answers = llm.complete_many([{"content": [{"type": "text", "text": llm.papers_block(pages)}], "schema": schema, "effort": llm.effort_for("seizure"),
                                  "max_tokens": 64000, "stable": instructions} for _memo, pages in work], on_wait=lambda d, t: progress.tick(d, t, "memos"))
    for (memo, pages), res in zip(work, answers, strict=True):
        fails.seen(res)
        if res.data is None:
            _log_call(conn, book, "seizure_items", res, memo["span_id"])
            continue
        got = (res.data or {}).get("items", [])
        page_text = dict(pages)
        # What is already stored for the memo, each row usable ONCE: the model's reading of a line the rules already stored
        # is the same article (same number, the same first words), however differently the two copied the rest of it.
        # Before 5 December 2026 only a letter-for-letter equal line counted as stored, and 89 articles of the Nagpur
        # case were listed twice. A memo that numbers each person's articles from 1 keeps all of them: each stored row
        # answers for one reading only.
        have = rows(conn, "SELECT id, item_no_as_written, description FROM seized_item WHERE seizure_id = :s ORDER BY id", {"s": memo["id"]})
        taken: set[int] = set()
        kept = no_proof = 0
        for it in got:
            desc = it["description"].strip()
            if it["page"] not in page_text or not quote_on_page(desc, page_text[it["page"]]) or is_person(desc):
                no_proof += 1
                continue
            same = next((h for h in have if h["id"] not in taken and same_article(h, it["item_no"], desc)), None)
            if same is not None:
                taken.add(same["id"])
                totals["already_listed"] += 1                    # the rules (or an earlier run) already stored this article
                continue
            af = article_fields(desc)
            kind = af["kind"]
            row = one(conn, """
                INSERT INTO seized_item (seizure_id, item_no_as_written, description, item_kind, copy_kind, item_date, amount, span_id,
                                         book_id, page_ref, copy_kind_evidence, item_date_as_written, amount_as_written, quantity, created_by)
                VALUES (:sz, :no, :descr, :kind, :ck, :d, :amt, :span, :b, :p, :cke, :dw, :aw, :q, :by) RETURNING id""",
                      {"sz": memo["id"], "no": (it["item_no"].strip()[:40] or "[not numbered]"), "descr": desc, "kind": kind, "ck": af["copy_kind"],
                       "d": af["date"], "amt": af["amount"], "span": memo["span_id"], "b": book_id,
                       "p": it["page"], "cke": af["copy_words"], "dw": af["date_as_written"],
                       "aw": af["amount_as_written"], "q": af["quantity"], "by": f"llm:{llm.model_name()}"})
            assert row is not None
            have.append({"id": int(row["id"]), "item_no_as_written": (it["item_no"].strip()[:40] or "[not numbered]"), "description": desc})
            taken.add(int(row["id"]))
            store_identifiers(conn, desc, seized_item_id=row["id"], book_id=book_id, page_ref=it["page"])   # identifiers by the exact rules
            if kind in ("object", "vehicle"):
                f = physical_fields(desc)
                execute(conn, "INSERT INTO item_physical (seized_item_id, label_text, serial_no, capacity) VALUES (:id, :l, :s, :c)",
                        {"id": row["id"], "l": f["label_text"], "s": f["serial_no"], "c": f["capacity"]})
            kept += 1
        _log_call(conn, book, "seizure_items", res, memo["span_id"], returned=len(got), kept=kept, no_proof=no_proof)
        totals["returned"] += len(got)
        totals["kept"] += kept
        totals["discarded_no_proof"] += no_proof
    return fails.result(conn, book, "llm_seizure", {**totals, "model": llm.model_name()})

