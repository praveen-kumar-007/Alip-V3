"""The language model as the second reader where the checks found a gap (the user's instruction of 2 December 2026:
"call the model and correct it; all should be covered", for every case, by itself).

Two jobs, both bounded by the same rule as every other model stage: NOTHING the model says is used unless the words it
quotes are on the page it quotes them from.

  second_opinion        A label that a check found something against (stage 12b) is put to the model once more, WITH
                        the doubt. If it names another part and proves it by words on the page, the label is corrected
                        in the model's name, the values a machine had read under the old label are removed, and the
                        paper is read again under the new one. If it keeps the label, the doubt stays for a person: two
                        readings still disagree, and that is exactly what a person is for.

  locate_index_lines    A line of the police index that no rule could tie to pages is put to the model with the list of
                        the papers found in the files. A placing is stored as PROBABLE (never as found), with the words
                        of the paper that show it. A line the model cannot place is marked so, and is not asked again
                        until the files or the papers change (a second asking would cost money and change nothing).

A label a person confirmed, and an index line a person confirmed, are never touched.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import Connection
from sqlalchemy.exc import DBAPIError

from app import llm
from app.db.session import execute, one, rows
from app.domain.text import paper_text
from app.pipeline.common import StageResult, get_book, lines_of, page_texts
from app.pipeline.s8b_llm import TABLES_FOR_CODE, _budget_left, _Failures, _log_call, _off, _over, quote_on_page

LABEL_DOUBTS = ["label_words_missing", "label_disagreement", "index_label_mismatch"]
SECOND_OPINION = "llm_second_opinion"
PLACED_BY_MODEL = "placed by the language model"
NOT_PLACED = "the language model could not place it either"
LINES_PER_CALL = 30
NOT_PAPERS = ("X02", "X03", "X99", "M09")           # blank pages, copies, unclassified pages and the index itself


def second_opinion(conn: Connection, book_id: int) -> StageResult:
    stage = "llm_doubts"
    if not llm.enabled():
        return _off(stage)
    if not _budget_left(conn):
        return _over(stage)
    book = get_book(conn, book_id)
    supplementary = book["kind"] == "supplementary"
    texts = page_texts(conn, book_id)
    doubted = rows(conn, """
        SELECT DISTINCT ON (s.id) s.id, s.code, s.start_page, s.end_page, s.charge_sheet_id, s.note, c.name AS code_name, i.description AS doubt
        FROM segment_span s JOIN segment_code c ON c.code = s.code JOIN issue i ON i.span_id = s.id
        WHERE s.book_id = :b AND s.confirmed_by IS NULL AND s.parent_span_id IS NULL AND i.status = 'open' AND i.kind = ANY(:k)
          AND coalesce(s.note, '') NOT LIKE '%second opinion%'
        ORDER BY s.id, i.id""", {"b": book_id, "k": LABEL_DOUBTS})
    if not doubted:
        return StageResult(stage, {"labels_in_doubt": 0})
    menu = rows(conn, """SELECT code, name FROM segment_code WHERE code <> 'X99' AND NOT in_form_column AND code <> 'M29'
                         AND ((:supp AND (code = 'M33' OR family = 'X')) OR (NOT :supp AND side = 'report' AND code <> 'M33')) ORDER BY code""",
                {"supp": supplementary})
    allowed = {m["code"] for m in menu}
    schema = {"type": "object", "additionalProperties": False, "required": ["code", "quote", "why"],
              "properties": {"code": {"type": "string", "enum": sorted(allowed)}, "quote": {"type": "string"}, "why": {"type": "string"}}}
    fails = _Failures()
    corrected = kept = no_proof = 0
    instructions = ("Pages of a charge sheet follow, with their present label and what a check found against it. Read the pages and say which ONE "
                    "kind of paper they are, choosing a code from this list:\n"
                    + "\n".join(f"{m['code']}  {m['name']}" for m in menu)
                    + "\n\nIf the present label is right, give it again. As quote give the exact words on the first page that show what the paper is "
                      "(its heading, its opening line, or the line that says who writes to whom). As why give one short sentence.")
    pages_of = {s["id"]: [(fp, texts[fp]["text"]) for fp in range(s["start_page"], min(s["end_page"], s["start_page"] + 3) + 1) if fp in texts]
                for s in doubted}
    answers = llm.complete_many([{"content": [{"type": "text", "text":
                                      f"These pages are labelled {s['code']} ({s['code_name']}). A check found this against the label:\n{s['doubt']}\n\n"
                                      + llm.papers_block(pages_of[s["id"]], max_chars_per_page=3500)}],
                                  "schema": schema, "effort": llm.effort_for("review"), "max_tokens": 32000, "stable": instructions} for s in doubted])
    for s, res in zip(doubted, answers, strict=True):
        pages = pages_of[s["id"]]
        fails.seen(res)
        data = res.data or {}
        proven = bool(data) and data.get("code") in allowed and any(quote_on_page(data.get("quote", ""), t) for _fp, t in pages)
        _log_call(conn, book, "classify_pages", res, s["id"], returned=1 if data else 0, kept=1 if proven else 0, no_proof=0 if proven or not data else 1)
        if not data:
            continue
        if not proven:
            no_proof += 1
            continue
        why = " ".join(str(data.get("why", "")).split())[:200]
        if data["code"] == s["code"]:
            kept += 1                                             # the label stands; the doubt stays open for a person
            execute(conn, "UPDATE segment_span SET note = left(coalesce(note || ' | ', '') || :n, 900) WHERE id = :id",
                    {"n": f"second opinion of the language model: the label {s['code']} stands ({why})", "id": s["id"]})
            continue
        new = data["code"]
        needs_report = not (new.startswith("X") or new.startswith("M33"))
        cs = s["charge_sheet_id"]
        if needs_report and cs is None:
            found = one(conn, """SELECT charge_sheet_id FROM charge_sheet_extent WHERE book_id = :b AND :p BETWEEN start_page AND end_page
                                 ORDER BY start_page LIMIT 1""", {"b": book_id, "p": s["start_page"]})
            cs = found["charge_sheet_id"] if found else None
        if needs_report and cs is None:
            continue                                              # no report to file the paper under: left for a person
        try:
            with conn.begin_nested():
                from app.services.review import _drop_machine_values

                _drop_machine_values(conn, [s["id"]])             # what a machine read from it under the old label goes with the label
                execute(conn, """UPDATE segment_span SET code = :c, charge_sheet_id = :cs, suggested_by = :by, rule_name = :rule,
                                        evidence_page = :p, evidence_text = :q, score = 0.5,
                                        note = left(:n, 900) WHERE id = :id AND confirmed_by IS NULL""",
                        {"c": new, "cs": cs if needs_report else None, "by": f"llm:{llm.model_name()}", "rule": SECOND_OPINION, "p": s["start_page"],
                         "q": data["quote"][:500], "id": s["id"],
                         "n": f"second opinion of the language model: relabelled from {s['code']} to {new} after a check found something against {s['code']} ({why})"})
                if new in TABLES_FOR_CODE:
                    # the paper is to be read under its new part: its last reading is marked as not standing, so the
                    # second pass reads it again (and only it)
                    execute(conn, """INSERT INTO llm_call (case_id, book_id, span_id, purpose, model, error)
                                     VALUES (:c, :b, :s, 'extract_parts', :m, :e)""",
                            {"c": book["case_id"], "b": book_id, "s": s["id"], "m": llm.model_name(),
                             "e": f"relabelled from {s['code']} to {new}: to be read again under the new part"})
                execute(conn, "DELETE FROM issue WHERE span_id = :s AND status = 'open' AND kind = ANY(:k)", {"s": s["id"], "k": LABEL_DOUBTS})
            corrected += 1
        except DBAPIError:
            continue                                              # something a person did rests on the span: it stays as it is
    if corrected and not supplementary:
        from app.pipeline.s7_segments import suggest_statuses

        suggest_statuses(conn, book["case_id"])
    return fails.result(conn, book, stage, {"labels_in_doubt": len(doubted), "relabelled_with_proof": corrected, "label_stands_doubt_left_for_a_person": kept,
                                            "answers_without_proof_not_used": no_proof, "model": llm.model_name()})


def _heading(text: str) -> str:
    """The opening of a paper, for the list of papers the model chooses from: its first lines, without the typist's notes."""
    return " / ".join(lines_of(paper_text(text))[:5])[:330]


def locate_index_lines(conn: Connection, case_id: int) -> StageResult:
    stage = "llm_index"
    if not llm.enabled():
        return _off(stage)
    if not _budget_left(conn):
        return _over(stage)
    books = rows(conn, "SELECT id, case_id, file_name FROM book WHERE case_id = :c ORDER BY id", {"c": case_id})
    papers: list[dict[str, Any]] = []
    for b in books:
        texts = page_texts(conn, b["id"])
        for s in rows(conn, """SELECT s.id, s.code, s.start_page, s.end_page, c.name FROM segment_span s JOIN segment_code c ON c.code = s.code
                               WHERE s.book_id = :b AND s.parent_span_id IS NULL AND NOT (s.code = ANY(:no)) ORDER BY s.start_page, s.id""",
                      {"b": b["id"], "no": list(NOT_PAPERS)}):
            body = [texts[fp]["text"] for fp in range(s["start_page"], min(s["end_page"], s["start_page"] + 2) + 1) if fp in texts]
            if body and body[0].strip():
                papers.append({**s, "book_id": b["id"], "file": b["file_name"], "head": _heading(body[0]), "text": "\n".join(body)})
    asked_with = f"asked with {len(books)} file(s) and {len(papers)} papers"
    lines = rows(conn, """SELECT i.id, i.serial_no, i.particulars, i.doc_date_as_written, i.found_how FROM document_index_item i JOIN book b ON b.id = i.book_id
                          WHERE b.case_id = :c AND i.confirmed_by IS NULL AND i.found_result = 'NOT_FOUND' ORDER BY i.id""", {"c": case_id})
    lines = [ln for ln in lines if asked_with not in (ln["found_how"] or "")]     # not asked again while nothing has changed
    if not lines or not papers:
        return StageResult(stage, {"index_lines_to_place": 0, "papers_to_choose_from": len(papers)})
    listing = "\n".join(f"[{n}] {p['file']} pp. {p['start_page']}-{p['end_page']} · {p['code']} {p['name']} · {p['head']}" for n, p in enumerate(papers))
    schema = {"type": "object", "additionalProperties": False, "required": ["placed"],
              "properties": {"placed": {"type": "array", "items": {
                  "type": "object", "additionalProperties": False, "required": ["line", "paper", "quote"],
                  "properties": {"line": {"type": "string"}, "paper": {"type": "integer"}, "quote": {"type": "string"}}}}}}
    fails = _Failures()
    case_book = {"case_id": case_id, "id": None}
    placed = no_proof = calls = 0
    # The list of papers (about 85,000 tokens on the first case) is the same in every call: it goes first and is read
    # from the cache after the first call. Only the index lines change.
    instructions = ("Below is a numbered list of the papers found in the uploaded files of a charge sheet, each with its opening words, and after it "
                    "lines of the charge sheet's index (the police's own list of the papers they filed). For each index line, give the number of the "
                    "ONE paper it describes, if that paper is in the list. Go by what the line says: who wrote to whom, the kind of paper, its date, "
                    "its number, the person's name. As quote give the exact words from that paper's opening (as shown in the list) that show it is "
                    "the paper. Leave a line out if no paper in the list is clearly it: a wrong placing is worse than none.\n\n<papers>\n" + listing + "\n</papers>")
    batches = [lines[i:i + LINES_PER_CALL] for i in range(0, len(lines), LINES_PER_CALL)]
    answers = llm.complete_many([{"content": [{"type": "text", "text": "INDEX LINES\n"
                                      + "\n".join(f"line {ln['serial_no']}: {' '.join((ln['particulars'] or '').split())}"
                                                  + (f" (dated {ln['doc_date_as_written']})" if ln["doc_date_as_written"] else "") for ln in batch)}],
                                  "schema": schema, "effort": llm.effort_for("index"), "max_tokens": 32000, "stable": instructions} for batch in batches])
    for batch, res in zip(batches, answers, strict=True):
        calls += 1
        fails.seen(res)
        got = (res.data or {}).get("placed", []) if res.data else []
        by_serial = {ln["serial_no"]: ln for ln in batch}
        kept_here = 0
        done: set[int] = set()
        for g in got:
            ln = by_serial.get(str(g["line"]).replace("line", "").strip())
            if ln is None or ln["id"] in done or not 0 <= g["paper"] < len(papers) or not quote_on_page(g["quote"], papers[g["paper"]]["text"]):
                no_proof += 1
                continue
            p = papers[g["paper"]]
            done.add(ln["id"])
            kept_here += 1
            execute(conn, """UPDATE document_index_item SET found_result = 'PROBABLE', found_book_id = :b, found_page = :s, found_page_end = :e, found_how = :how
                             WHERE id = :id AND confirmed_by IS NULL""",
                    {"b": p["book_id"], "s": p["start_page"], "e": p["end_page"], "id": ln["id"],
                     "how": f"{PLACED_BY_MODEL}, to be checked: the paper opens “{g['quote'][:160]}”"})
        if res.data is not None:
            for ln in batch:
                if ln["id"] not in done:
                    execute(conn, "UPDATE document_index_item SET found_how = :how WHERE id = :id AND confirmed_by IS NULL AND found_result = 'NOT_FOUND'",
                            {"how": f"not found in the files uploaded so far; {NOT_PLACED} ({asked_with})", "id": ln["id"]})
        placed += kept_here
        _log_call(conn, case_book, "classify_pages", res, returned=len(got), kept=kept_here, no_proof=len(got) - kept_here)
    stats = {"index_lines_to_place": len(lines), "papers_to_choose_from": len(papers), "calls": calls, "placed_as_probable": placed,
             "answers_without_proof_not_used": no_proof, "still_not_located": len(lines) - placed, "model": llm.model_name()}
    if fails.count:
        return StageResult(stage, {**stats, "model_calls_failed": fails.count}, warnings=[f"The language model failed on {fails.count} call(s): {fails.first[:200]}"])
    return StageResult(stage, stats)
