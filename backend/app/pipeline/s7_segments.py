"""Stage 7: segment code, span and status (architecture 3, 9.6, 15; prompts Steps 11 and 12).

RULES ONLY. No machine learning runs here.

Spans
  * a page inside a report gets a suggested span when a cue of segment_cues.yaml appears on its top lines;
    the span stores the rule name and the evidence (the page and the exact words that triggered it);
  * an index row that resolved to a file page gives a suggested span for the code its particulars name;
  * a supplementary book is segmented as M33, the police handover; the kind of each paper is a plain word (no report, no status);
  * a page with no rule hit is NOT guessed. By rule it can only become X02 (blank page) or X03 (an exact
    duplicate of an earlier page); everything else goes to X99, the unclassified work queue;
  * every span is a suggestion until a person confirms it. This module never confirms.

Statuses (one row per report per required code, 33 codes)
  * PRESENT is suggested when the report has a span of the code (form columns: when the column's cue is on
    the pages of the report's M02 form);
  * MISFILED is suggested when the span lies inside the pages of ANOTHER report, which is then named;
  * nothing else is decided here. In particular a code with no span is LEFT WITHOUT A ROW: the code cannot
    tell MISSING from NA from NOT_REPEATED, and "do not default to MISSING" is a rule. The missing rows show
    in check_missing_segment_status, which is exactly the person's work queue.

Idempotent: the stage removes only its own unconfirmed suggestions (suggested_by 'rule:...') and never a
span or status a person created or confirmed.
"""

from __future__ import annotations

import re
from typing import Any

from sqlalchemy import Connection

from app.db.session import execute, one, rows
from app.domain.text import norm_for_compare, paper_text
from app.pipeline.common import StageResult, get_book, lines_of, load_rules, page_texts


def match_code(text: str, cfg: dict[str, Any]) -> tuple[str, str, str, float] | None:
    """(code, cue, the line as written, score) for the first cue found on the top lines, or None. Pure."""
    settings = cfg["settings"]
    top = lines_of(paper_text(text))[: settings["heading_lines"]]     # the typist's banner and notes are not a heading
    best: tuple[int, int, str, str, str, float] | None = None
    for code, spec in cfg["codes"].items():
        for cue in spec.get("cues", []):
            words = norm_for_compare(cue["text"])
            for i, line in enumerate(top):
                ln = norm_for_compare(line)
                if cue["kind"] == "heading":
                    hit = ln.startswith(words) and len(ln) <= settings["heading_max_chars"]
                else:
                    hit = re.search(r"(?<!\w)" + re.escape(words) + r"(?!\w)", ln) is not None
                if hit:
                    key = (i, -len(words))
                    score = 0.9 if cue["kind"] == "phrase" else 0.7
                    if best is None or key < (best[0], best[1]):
                        best = (i, -len(words), code, cue["text"], line, score)
                    break
    return (best[2], best[3], best[4], best[5]) if best else None


def classify_item_kind(description: str, cfg: dict[str, Any] | None = None) -> tuple[str, str | None]:
    """The kind (a plain word of table thing_kind) of a seized or supplied thing from its description: the keyword written
    FIRST says what the thing is ("Letter stating that Contract Note No. 6753 ..." is a letter, not a contract note; D-30),
    and of two keywords that begin at the same place the longer wins ('cheque book' before 'cheque', 'covering letter'
    before 'letter'). No keyword -> other."""
    kinds = (cfg or load_rules("segment_cues.yaml"))["item_kinds"]
    norm = norm_for_compare(description)
    best: tuple[int, int, str, str] | None = None                 # (where it begins, minus its length, kind, keyword)
    for code, words in kinds.items():
        for w in words:
            m = re.search(r"(?<!\w)" + re.escape(w) + r"s?(?!\w)", norm)
            if m and (best is None or (m.start(), -len(w)) < best[:2]):
                best = (m.start(), -len(w), code, w)
    return (best[2], best[3]) if best else ("other", None)


def run(conn: Connection, book_id: int) -> StageResult:
    book = get_book(conn, book_id)
    cfg = load_rules("segment_cues.yaml")
    execute(conn, "DELETE FROM segment_span WHERE book_id = :b AND confirmed_by IS NULL AND suggested_by LIKE 'rule:%' "
                  "AND NOT EXISTS (SELECT 1 FROM segment_span c WHERE c.parent_span_id = segment_span.id) "
                  "AND NOT EXISTS (SELECT 1 FROM issue i WHERE i.span_id = segment_span.id) "
                  "AND NOT EXISTS (SELECT 1 FROM chunk k WHERE k.span_id = segment_span.id)", {"b": book_id})
    # X99 is a placeholder, not a label: every unconfirmed one is taken away and the pages are placed afresh below
    execute(conn, "UPDATE issue SET span_id = NULL WHERE span_id IN (SELECT id FROM segment_span WHERE book_id = :b AND code = 'X99' AND confirmed_by IS NULL)", {"b": book_id})
    execute(conn, "DELETE FROM segment_span WHERE book_id = :b AND code = 'X99' AND confirmed_by IS NULL "
                  "AND NOT EXISTS (SELECT 1 FROM segment_span c WHERE c.parent_span_id = segment_span.id)", {"b": book_id})
    texts = page_texts(conn, book_id)
    stats: dict[str, Any] = {"spans_by_cue": 0, "spans_by_index": 0, "x02_blank": 0, "x03_duplicate": 0, "x99": 0}
    if book["kind"] == "supplementary":
        stats["spans_supplied"] = _supplied_spans(conn, book, texts, cfg)
    else:
        stats["spans_by_cue"] = _report_spans(conn, book, texts, cfg)
        stats["spans_by_index"] = _index_spans(conn, book, cfg)
    stats.update(_leftover_pages(conn, book))
    if book["kind"] == "chargesheet":
        stats["statuses_suggested"] = suggest_statuses(conn, book["case_id"], cfg)
    return StageResult("segments", stats)


def _insert_span(conn: Connection, *, book_id: int, code: str, start: int, end: int, charge_sheet_id: int | None,
                 rule: str, evidence_page: int | None, evidence_text: str | None, score: float | None, note: str | None = None) -> bool:
    """Insert a suggestion unless the same code already covers the same pages (suggested or confirmed)."""
    same = one(conn, """SELECT 1 AS x FROM segment_span WHERE book_id = :b AND code = :c AND start_page <= :s AND end_page >= :e
                        AND charge_sheet_id IS NOT DISTINCT FROM :cs""",
               {"b": book_id, "c": code, "s": start, "e": end, "cs": charge_sheet_id})
    if same:
        return False
    execute(conn, """INSERT INTO segment_span (charge_sheet_id, book_id, code, start_page, end_page, suggested_by,
                                              rule_name, evidence_page, evidence_text, score, note)
                     VALUES (:cs, :b, :c, :s, :e, :by, :rule, :ep, :et, :score, :note)""",
            {"cs": charge_sheet_id, "b": book_id, "c": code, "s": start, "e": end, "by": f"rule:{rule}", "rule": rule,
             "ep": evidence_page, "et": (evidence_text or "")[:500] or None, "score": score, "note": note})
    return True


def _report_spans(conn: Connection, book: dict[str, Any], texts: dict[int, dict[str, Any]], cfg: dict[str, Any]) -> int:
    extents = rows(conn, "SELECT charge_sheet_id, start_page, end_page FROM charge_sheet_extent WHERE book_id = :b ORDER BY start_page", {"b": book["id"]})
    continuation = cfg["settings"].get("continuation", "off") == "suggest"
    made = 0
    for ext in extents:
        hits = []
        for fp in range(ext["start_page"], ext["end_page"] + 1):
            m = match_code(texts.get(fp, {}).get("text", ""), cfg)
            if m:
                hits.append((fp, *m))
        for i, (fp, code, cue, line, score) in enumerate(hits):
            end, note = fp, None
            next_start = hits[i + 1][0] if i + 1 < len(hits) else ext["end_page"] + 1
            if continuation and next_start - 1 > fp:
                end = next_start - 1
                note = f"pages {fp + 1}-{end} have no heading of their own: continuation assumed, to be checked"
                score = round(score - 0.2, 3)
            made += _insert_span(conn, book_id=book["id"], code=code, start=fp, end=end, charge_sheet_id=ext["charge_sheet_id"],
                                 rule=f"cue:{cue}", evidence_page=fp, evidence_text=line, score=score, note=note)
    return made


def _index_spans(conn: Connection, book: dict[str, Any], cfg: dict[str, Any]) -> int:
    """'One segment per index row, ending where the next starts' (part 1), for rows resolved to a file page
    whose particulars carry a cue."""
    items = rows(conn, """SELECT id, serial_no, particulars, file_page, row_text, index_file_page FROM document_index_item
                          WHERE book_id = :b ORDER BY id""", {"b": book["id"]})
    made = 0
    for i, it in enumerate(items):
        if it["file_page"] is None:
            continue                                            # the row did not resolve to a page: no span from it
        m = match_code(it["particulars"], cfg)
        if not m:
            continue
        ext = one(conn, """SELECT charge_sheet_id, end_page FROM charge_sheet_extent
                           WHERE book_id = :b AND :p BETWEEN start_page AND end_page ORDER BY start_page LIMIT 1""",
                  {"b": book["id"], "p": it["file_page"]})
        if ext is None:
            continue                                            # the row points outside every report: left for a person
        # where the paper ends: the page before the NEXT ROW of the index, if that row resolved to a later page.
        # If the next row did not resolve, the end is not known and the span is just the first page (no guess).
        nxt = items[i + 1] if i + 1 < len(items) else None
        if nxt is None:
            end = it["file_page"]                               # the last row: where the paper ends is not written; no guess
        elif nxt["file_page"] is not None and nxt["file_page"] > it["file_page"]:
            end = min(nxt["file_page"] - 1, ext["end_page"])
        else:
            end = it["file_page"]
        end = max(end, it["file_page"])
        note = f"index serial {it['serial_no']}: “{it['particulars'][:120]}”"
        # the heading cue already suggested this paper on the same first page: one span, with both pieces of evidence
        same = one(conn, """SELECT id, end_page FROM segment_span WHERE book_id = :b AND code = :c AND start_page = :s
                            AND charge_sheet_id = :cs AND confirmed_by IS NULL AND suggested_by LIKE 'rule:cue:%'""",
                   {"b": book["id"], "c": m[0], "s": it["file_page"], "cs": ext["charge_sheet_id"]})
        if same:
            if end > same["end_page"]:
                execute(conn, "UPDATE segment_span SET end_page = :e, note = :n WHERE id = :id",
                        {"e": end, "n": f"end page from the index ({note}, read on file page {it['index_file_page']})", "id": same["id"]})
            continue
        made += _insert_span(conn, book_id=book["id"], code=m[0], start=it["file_page"], end=end,
                             charge_sheet_id=ext["charge_sheet_id"], rule="index_row", evidence_page=it["index_file_page"],
                             evidence_text=it["row_text"], score=0.8, note=note)
    return made


def _supplied_spans(conn: Connection, book: dict[str, Any], texts: dict[int, dict[str, Any]], cfg: dict[str, Any]) -> int:
    """One suggested M33 span per page of a supplementary book, from the words on the page; neighbouring
    pages of the same kind are joined into one suggestion that a person splits or confirms."""
    runs: list[dict[str, Any]] = []
    for fp in sorted(texts):
        text = texts[fp]["text"]
        if not text.strip():
            continue
        head = " ".join(lines_of(text)[:8])
        code, word = classify_item_kind(head, cfg)
        if word is None:
            continue                                            # no keyword: not guessed, goes to X99
        if runs and runs[-1]["code"] == code and runs[-1]["end"] == fp - 1:
            runs[-1]["end"] = fp
        else:
            runs.append({"code": code, "start": fp, "end": fp, "word": word, "line": lines_of(text)[0]})
    # every such paper is a page of the police handover, M33; its kind stays in the rule name (D-29)
    return sum(_insert_span(conn, book_id=book["id"], code="M33", start=r["start"], end=r["end"], charge_sheet_id=None,
                            rule=f"item_kind:{r['word']}", evidence_page=r["start"], evidence_text=r["line"], score=0.6)
               for r in runs)


def _leftover_pages(conn: Connection, book: dict[str, Any]) -> dict[str, int]:
    """Pages no span covers: X02 if blank, X03 if an exact duplicate, otherwise X99 (never the nearest guess)."""
    left = rows(conn, """
        SELECT p.id, p.file_page, p.is_blank,
               (SELECT d.original_page_id FROM page_duplicate d WHERE d.page_id = p.id AND d.kind = 'exact' LIMIT 1) AS dup_of
        FROM page p WHERE p.book_id = :b AND NOT EXISTS (
            SELECT 1 FROM segment_span s WHERE s.book_id = p.book_id AND p.file_page BETWEEN s.start_page AND s.end_page)
        ORDER BY p.file_page""", {"b": book["id"]})
    counts = {"x02_blank": 0, "x03_duplicate": 0, "x99": 0}
    for p in left:
        if p["is_blank"]:
            code, rule, text, key = "X02", "blank_page", "no words were read on this page by any engine", "x02_blank"
        elif p["dup_of"]:
            orig = one(conn, "SELECT book_id, file_page FROM page WHERE id = :id", {"id": p["dup_of"]})
            assert orig is not None
            code, rule, key = "X03", "exact_duplicate", "x03_duplicate"
            text = f"same image or text hash as book {orig['book_id']} file page {orig['file_page']}"
        else:
            code, rule, text, key = "X99", "unclassified", "no rule placed this page", "x99"
        _insert_span(conn, book_id=book["id"], code=code, start=p["file_page"], end=p["file_page"], charge_sheet_id=None,
                     rule=rule, evidence_page=p["file_page"], evidence_text=text, score=None)
        counts[key] += 1
    return counts


_COLUMN_ROWS = (("M04", "charge_sheet_accused", "AND list = 'SENT_UP'"), ("M05", "charge_sheet_accused", "AND list = 'NOT_SENT_UP'"), ("M06", "charge_sheet_offence", ""),
                ("M08", "charge_sheet_witness", ""), ("M10", "charge_sheet_property", ""))


def suggest_statuses(conn: Connection, case_id: int, cfg: dict[str, Any] | None = None) -> int:
    """Suggest PRESENT / MISFILED where the spans decide it. Never touches a status a person set or confirmed."""
    cfg = cfg or load_rules("segment_cues.yaml")
    execute(conn, """DELETE FROM segment_status st USING charge_sheet cs, fir f
                     WHERE st.charge_sheet_id = cs.id AND cs.fir_id = f.id AND f.case_id = :c
                       AND st.confirmed_by IS NULL AND st.suggested_by LIKE 'rule:%'""", {"c": case_id})
    reports = rows(conn, "SELECT cs.id FROM charge_sheet cs JOIN fir f ON f.id = cs.fir_id WHERE f.case_id = :c", {"c": case_id})
    made = 0
    for rep in reports:
        spans = rows(conn, """
            SELECT s.code, s.book_id, s.start_page, s.end_page,
                   (SELECT e.charge_sheet_id FROM charge_sheet_extent e WHERE e.book_id = s.book_id
                      AND s.start_page BETWEEN e.start_page AND e.end_page ORDER BY e.start_page LIMIT 1) AS lies_in
            FROM segment_span s JOIN segment_code c ON c.code = s.code
            WHERE s.charge_sheet_id = :cs AND c.is_required""", {"cs": rep["id"]})
        by_code: dict[str, list[dict[str, Any]]] = {}
        for sp in spans:
            by_code.setdefault(sp["code"], []).append(sp)
        for code, sps in by_code.items():
            foreign = {sp["lies_in"] for sp in sps if sp["lies_in"] not in (None, rep["id"])}
            own = [sp for sp in sps if sp["lies_in"] in (None, rep["id"])]
            where = "; ".join(f"book {sp['book_id']} pp {sp['start_page']}-{sp['end_page']}" for sp in sps)
            if own or not foreign:
                made += _suggest(conn, rep["id"], code, "PRESENT", None, f"span found: {where}", "rule:status_from_span")
            else:
                other = sorted(foreign)[0]
                made += _suggest(conn, rep["id"], code, "MISFILED", other, f"span lies in another report's pages: {where}", "rule:status_misfiled")
        # a column whose lines were read is there, whatever words head it on this form (D-50)
        for code, table, more in _COLUMN_ROWS:
            r = one(conn, f"SELECT count(*) AS n, min(page_ref) AS p FROM {table} WHERE charge_sheet_id = :cs AND superseded_by IS NULL {more}", {"cs": rep["id"]})
            if r and r["n"]:
                made += _suggest(conn, rep["id"], code, "PRESENT", None, f"{r['n']} line(s) read, the first on file p. {r['p']}", "rule:status_from_rows")
        # form columns: no pages of their own; look for the column's cue on the pages of the M02 form
        form_pages = rows(conn, """SELECT s.book_id, gs AS file_page FROM segment_span s, generate_series(s.start_page, s.end_page) gs
                                   WHERE s.charge_sheet_id = :cs AND s.code = 'M02'""", {"cs": rep["id"]})
        if form_pages:
            text = " ".join(norm_for_compare(t["text"] or "") for fp in form_pages for t in [
                one(conn, """SELECT o.text FROM page p JOIN page_ocr o ON o.page_id = p.id
                             WHERE p.book_id = :b AND p.file_page = :f ORDER BY o.engine = 'pdftext' DESC LIMIT 1""",
                    {"b": fp["book_id"], "f": fp["file_page"]}) or {"text": ""}])
            for code, cues in cfg["form_columns"].items():
                found = next((c for c in cues if c in text), None)
                if found:
                    made += _suggest(conn, rep["id"], code, "PRESENT", None, f"column cue “{found}” is on the form pages", "rule:status_form_column")
    # a paper that is only a copy of one filed with an earlier charge sheet, or not filed again at all (D-56)
    from app.pipeline.s9e_paper_copies import adjust_statuses

    return made + adjust_statuses(conn, case_id)


def _suggest(conn: Connection, cs_id: int, code: str, status: str, other: int | None, note: str, rule: str) -> int:
    return execute(conn, """INSERT INTO segment_status (charge_sheet_id, code, status, other_charge_sheet_id, note, suggested_by)
                            VALUES (:cs, :code, :st, :other, :note, :rule) ON CONFLICT (charge_sheet_id, code) DO NOTHING""",
                   {"cs": cs_id, "code": code, "st": status, "other": other, "note": note, "rule": rule})
