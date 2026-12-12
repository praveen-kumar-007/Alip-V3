"""Stage 5: where each report starts and ends (architecture 9.4 and chapter 10; prompts Step 9).

The hardest stage: every later stage works inside the boundaries drawn here. Therefore:
  * rules only (title cue + header fields on the same page); the cues are data in segment_cues.yaml;
  * every boundary stores its EVIDENCE (the page and the exact words);
  * every boundary is a SUGGESTION. Code never confirms one: the database refuses a confirmed_by that
    starts with 'rule:' or 'system:' and the API attributes a confirmation to the logged-in person;
  * every written form of a report number is kept as a variant with its page; variants are never merged;
  * a 'supplementary' or 'further' title is linked to the earliest report of the same FIR already known.
    If there is none, the report is stored with type 'other' and an issue says why (the database refuses a
    supplementary report with nothing to supplement, and this code does not invent an original).

Re-running: if the book already has extents, the stage adds nothing (a person may already be reviewing
them). Use the API to delete an unconfirmed suggestion or to add a report by hand.
"""

from __future__ import annotations

import re
from typing import Any

from sqlalchemy import Connection

from app.db.session import execute, one, rows, scalar
from app.domain.text import ascii_digits, norm_for_compare, paper_text
from app.domain.values import find_dates, find_report_numbers
from app.pipeline.common import StageResult, get_book, lines_of, load_rules, page_texts, raise_issue

RULE = "rule:boundary_title_and_header"
_FIR = re.compile(r"(?:f\.?\s*i\.?\s*r\.?|c\.?\s*r\.?|crime|i\s*-\s*c\.?r\.?)\s*(?:no|number)?\s*[.:\-]*\s*((?:I+\s*[-–]\s*)?(?:C\.?R\.?\s*)?(?:No\.?\s*)?[0-9]{1,5}\s*/\s*(?:19|20)?[0-9]{2})", re.IGNORECASE)
_NUMBER_LINE = re.compile(r"charge\s*-?\s*sheet|final\s+report|report\s+no", re.IGNORECASE)
_CS_NO = re.compile(r"(?:charge\s*-?\s*sheet|final\s+report)\s*(?:no|number)\s*[.:\-]*\s*((?:I+\s*[-–]\s*)?[0-9]{1,5}\s*/\s*(?:19|20)?[0-9]{2})", re.IGNORECASE)


def find_starts(texts: dict[int, dict[str, Any]]) -> list[dict[str, Any]]:
    """Pages that look like the first page of a report. Pure: used by the stage and by the tests."""
    cfg = load_rules("segment_cues.yaml")["boundaries"]
    starts: list[dict[str, Any]] = []
    for fp in sorted(texts):
        text = texts[fp]["text"]
        top = lines_of(paper_text(text))[: cfg["title_lines"]]
        top_norm = [norm_for_compare(ln) for ln in top]
        title = None
        for cue in cfg["titles"]:                      # ordered: the more specific titles come first
            for i, ln in enumerate(top_norm):
                if cue["text"] in ln and len(ln) <= 90:
                    title = {"line": top[i], "report_type": cue["report_type"], "cue": cue["text"]}
                    break
            if title:
                break
        if not title:
            continue
        page_norm = norm_for_compare(text)
        fields = [name for name, words in cfg["header_fields"].items() if any(w in page_norm for w in words)]
        if len(fields) < cfg["min_header_fields"]:
            continue                                   # a title with no header table: a mention, not a start
        starts.append({"file_page": fp, "title": title, "header_fields": fields,
                       "score": round(min(0.5 + 0.1 * len(fields), 0.95), 3)})
    # The first pages of ONE report often each look like a start (the forwarding report, then the form, then
    # the form's continuation sheets). Pages that follow one another belong to the same report unless each
    # carries a report number and the two numbers differ. 116/02 and 116/2002 are the same number.
    kept: list[dict[str, Any]] = []
    for s in starts:
        number = _report_no(texts[s["file_page"]]["text"])
        adjacent = bool(kept) and s["file_page"] == kept[-1]["last_page"] + 1 and (number is None or kept[-1]["report_no_norm"] in (None, number))
        # the forwarding report, an index and then the form: the same number again within a few pages is the same report
        same_number_nearby = bool(kept) and number is not None and number == kept[-1]["report_no_norm"]             and s["file_page"] - kept[-1]["last_page"] <= cfg["same_report_gap_pages"]
        # A later page that looks like a start but carries NO report number of its own (the form after the index, an
        # accused sheet, a continuation form) belongs to the report before it. A new report in the same file is taken
        # only when a different number is read or the title says supplementary / further. On the first real file one
        # charge sheet was cut into three reports at exactly such pages.
        unnumbered_original = bool(kept) and number is None and s["title"]["report_type"] == "original"
        if unnumbered_original and not adjacent and len(s["header_fields"]) >= 3:
            here, there = _form_date(texts[s["file_page"]]["text"]), _form_date(texts[kept[-1]["start_pages"][0]]["text"])
            if here and there and here != there:
                kept[-1].setdefault("maybe_another", []).append(s["file_page"])
        if adjacent or same_number_nearby or unnumbered_original:
            kept[-1]["last_page"] = s["file_page"]
            kept[-1]["start_pages"].append(s["file_page"])
            kept[-1]["report_no_norm"] = kept[-1]["report_no_norm"] or number
            if kept[-1]["title"]["report_type"] == "original" and s["title"]["report_type"] != "original":
                kept[-1]["title"] = s["title"]                  # the more specific title (supplementary / further) wins
            continue
        kept.append({**s, "last_page": s["file_page"], "report_no_norm": number, "start_pages": [s["file_page"]]})
    return kept


def _form_date(text: str) -> str | None:
    """The date a form gives for itself: on the line that names its number or date. None when there is none."""
    for ln in ascii_digits(text).splitlines()[:25]:
        if re.search(r"charge\s*-?\s*sheet\s*no|final\s+report\s*no|^\s*date\b", ln, re.IGNORECASE):
            found = find_dates(ln)
            if found:
                return found[0].value.isoformat()
    return None


def _same_fir(conn: Connection, case_id: int, written: str) -> dict[str, Any] | None:
    """The FIR of the case this number names, however it is written (D-48)."""
    from app.services.charge_sheets import find_fir

    return find_fir(conn, case_id, written)


def _court_numbers(texts: dict[int, dict[str, Any]]) -> set[str]:
    """The numbers of this file that its papers call the COURT's case number (C.C. No. 2121/02): never a charge sheet's (D-50)."""
    from app.pipeline.s5b_charge_sheets import is_court_no, number_uses

    uses = number_uses({0: {fp: t["text"] or "" for fp, t in texts.items()}})
    return {n for n in uses if is_court_no(n, uses)}


def _store_numbers(conn: Connection, book_id: int, cs_id: int, pages: list[int], texts: dict[int, dict[str, Any]]) -> int:
    """Every written form of the report number on these pages, each with ITS page. Only lines that speak of the report
    number are read, so a date or a crime number is not taken for a variant."""
    n = 0
    courts = _court_numbers(texts)
    for vp in pages:
        for ln in texts[vp]["text"].splitlines():
            if not _NUMBER_LINE.search(ln):
                continue
            for written, norm, _pos in find_report_numbers(_NUMBER_LINE.split(ln, maxsplit=1)[-1].split("FIR")[0].split("fir")[0]):
                if norm in courts:
                    continue
                n += execute(conn, """
                    INSERT INTO charge_sheet_number_variant (charge_sheet_id, written_form, page_id, accepted, kind,
                                                             normalised, book_id, file_page, evidence_text)
                    SELECT :cs, :w, :pid, false, 'number', :n, :b, :fp, :ev
                    WHERE NOT EXISTS (SELECT 1 FROM charge_sheet_number_variant
                                      WHERE charge_sheet_id = :cs AND written_form = :w AND file_page = :fp)""",
                             {"cs": cs_id, "w": written, "pid": texts[vp]["page_id"], "n": norm, "b": book_id, "fp": vp, "ev": ln.strip()[:500]})
    return n


def _numbers_on_said_sheets(conn: Connection, book: dict[str, Any]) -> int:
    """The charge sheets of this file were said by a person (D-48). The numbers the forms themselves bear are still
    noted with their page, and a form that bears another number than the one said is put to the person."""
    said = rows(conn, """SELECT e.charge_sheet_id, e.start_page, e.end_page, cs.label, cs.report_no_norm FROM charge_sheet_extent e JOIN charge_sheet cs ON cs.id = e.charge_sheet_id
                         WHERE e.book_id = :b AND e.confirmed_by IS NOT NULL AND e.start_signal = 'said by the person who knows the file'""", {"b": book["id"]})
    if not said:
        return 0
    texts = page_texts(conn, book["id"])
    n = 0
    for e in said:
        inside = {fp: t for fp, t in texts.items() if e["start_page"] <= fp <= e["end_page"]}
        pages = [fp for st in find_starts(inside) for fp in st["start_pages"]]
        n += _store_numbers(conn, book["id"], e["charge_sheet_id"], pages, texts)
        other = rows(conn, "SELECT DISTINCT written_form, file_page FROM charge_sheet_number_variant WHERE charge_sheet_id = :cs AND book_id = :b AND normalised <> :n ORDER BY file_page",
                     {"cs": e["charge_sheet_id"], "b": book["id"], "n": e["report_no_norm"]}) if e["report_no_norm"] else []
        if other:
            raise_issue(conn, kind="report_number_variants", severity="normal", case_id=book["case_id"], book_id=book["id"], charge_sheet_id=e["charge_sheet_id"],
                        description=f"You named this charge sheet {e['label']}. Its papers also bear: " + "; ".join(f"{o['written_form']} (file p. {o['file_page']})" for o in other[:8])
                                    + ". The name you gave is kept; the other forms are noted with their page.", dedupe_key=f"variants:{e['charge_sheet_id']}:{book['id']}")
    return n


def _report_no(text: str) -> str | None:
    m = _CS_NO.search(ascii_digits(text))
    if not m:
        return None
    found = find_report_numbers(m.group(1))
    return found[0][1] if found else None


def run(conn: Connection, book_id: int) -> StageResult:
    book = get_book(conn, book_id)
    if book["kind"] != "chargesheet":
        return StageResult("boundaries", {"skipped": "a supplementary book holds supplied papers, not reports"})
    existing = scalar(conn, "SELECT count(*) FROM charge_sheet_extent WHERE book_id = :b", {"b": book_id})
    if existing:
        noted = _numbers_on_said_sheets(conn, book)
        return StageResult("boundaries", {"skipped": f"{existing} boundaries already exist for this book", **({"numbers_noted": noted} if noted else {})})
    texts = page_texts(conn, book_id)
    starts = find_starts(texts)
    if not starts:
        return _whole_book_without_title(conn, book)
    end_words = load_rules("segment_cues.yaml")["boundaries"]["end_signals"]
    courts = _court_numbers(texts)
    made = []
    for i, st in enumerate(starts):
        fp = st["file_page"]
        end_page = starts[i + 1]["file_page"] - 1 if i + 1 < len(starts) else book["page_count"]
        text = texts[fp]["text"]
        norm_text = ascii_digits(text)
        end_evidence = _end_evidence(texts, fp, end_page, end_words)
        # --- FIR: read from the page; never assumed
        fir_m = _FIR.search(norm_text)
        fir_written = re.sub(r"\s+", " ", fir_m.group(1)).strip() if fir_m else None
        fir_no = fir_written or "[not stated]"
        fir = one(conn, "SELECT id FROM fir WHERE case_id = :c AND fir_no = :n", {"c": book["case_id"], "n": fir_no}) or _same_fir(conn, book["case_id"], fir_no)
        if fir is None:
            fir = one(conn, "INSERT INTO fir (case_id, fir_no, created_by) VALUES (:c, :n, :by) RETURNING id",
                      {"c": book["case_id"], "n": fir_no, "by": RULE})
        assert fir is not None
        # --- number and date as written
        cs_m = _CS_NO.search(norm_text)
        numbers = find_report_numbers(cs_m.group(1)) if cs_m else []
        written_no, norm_no = (numbers[0][0], numbers[0][1]) if numbers and numbers[0][1] not in courts else (None, None)
        dates = find_dates(text)
        label = f"CS {written_no}" if written_no else f"Report at book {book_id} p. {fp}"
        if one(conn, "SELECT 1 FROM charge_sheet WHERE fir_id = :f AND label = :l", {"f": fir["id"], "l": label}):
            label = f"{label} (book {book_id} p. {fp})"
        # --- type and chain
        report_type, supplements_id, chain_seq = st["title"]["report_type"], None, 1
        if report_type in ("supplementary", "further"):
            prev = one(conn, """SELECT id, chain_seq FROM charge_sheet WHERE fir_id = :f
                                ORDER BY report_date NULLS LAST, id LIMIT 1""", {"f": fir["id"]})
            if prev:
                supplements_id = prev["id"]
                chain_seq = scalar(conn, "SELECT coalesce(max(chain_seq), 0) + 1 FROM charge_sheet WHERE fir_id = :f", {"f": fir["id"]})
            else:
                report_type = "other"
        cs = one(conn, """
            INSERT INTO charge_sheet (fir_id, label, report_no, report_no_norm, report_date, report_type,
                                      supplements_id, chain_seq, suggested_by)
            VALUES (:f, :label, :no, :norm, :d, :t, :sup, :seq, :by) RETURNING id""",
                 {"f": fir["id"], "label": label, "no": written_no, "norm": norm_no,
                  "d": dates[0].value if dates else None, "t": report_type, "sup": supplements_id, "seq": chain_seq, "by": RULE})
        assert cs is not None
        if st["title"]["report_type"] in ("supplementary", "further") and report_type == "other":
            raise_issue(conn, kind="supplement_without_original", severity="high", case_id=book["case_id"], book_id=book_id,
                        charge_sheet_id=cs["id"], page_id=texts[fp]["page_id"],
                        description=f"File page {fp} is titled “{st['title']['line']}” but no earlier report of FIR "
                                    f"{fir_no} is in the case yet. It is stored with type 'other'. Upload or add the "
                                    "original report, then set the type and the report it supplements.",
                        dedupe_key=f"no-original:{book_id}:{fp}")
        if fir_written is None:
            raise_issue(conn, kind="fir_number_not_read", severity="normal", case_id=book["case_id"], book_id=book_id,
                        charge_sheet_id=cs["id"], page_id=texts[fp]["page_id"],
                        description=f"No FIR / crime number was read on file page {fp}. The report is filed under "
                                    "FIR “[not stated]” until a person enters the number from the page.",
                        dedupe_key=f"no-fir:{book_id}:{fp}")
        execute(conn, """
            INSERT INTO charge_sheet_extent (charge_sheet_id, book_id, start_page, end_page, start_signal,
                 start_evidence_page, start_evidence_text, end_signal, end_evidence_page, end_evidence_text, score, suggested_by)
            VALUES (:cs, :b, :s, :e, :sig, :sp, :st, :esig, :ep, :et, :score, :by)""",
                {"cs": cs["id"], "b": book_id, "s": fp, "e": end_page,
                 "sig": f"title “{st['title']['cue']}” + header fields {', '.join(st['header_fields'])}",
                 "sp": fp, "st": st["title"]["line"][:500], "esig": end_evidence[0], "ep": end_evidence[1],
                 "et": end_evidence[2], "score": st["score"], "by": RULE})
        _store_numbers(conn, book_id, cs["id"], st["start_pages"], texts)
        # A form further on in the same file that gives no number of its own, but another date, may be the first page of
        # ANOTHER charge sheet whose number was left blank. The rules do not decide that: a person is told where to look.
        for other in st.get("maybe_another", []):
            raise_issue(conn, kind="report_assumed_for_file", severity="high", case_id=book["case_id"], book_id=book_id, charge_sheet_id=cs["id"], page_id=texts[other]["page_id"],
                        description=f"File page {other} looks like the first page of another charge sheet: it is a form of its own with another date, and no number is written on it. "
                                    f"Its pages are still under {label}. If it is another charge sheet, say so under “Charge sheets in this file”.",
                        dedupe_key=f"another-report:{book_id}:{other}")
        made.append({"charge_sheet_id": cs["id"], "label": label, "start": fp, "end": end_page, "type": report_type})
    variants = rows(conn, """SELECT charge_sheet_id, count(DISTINCT normalised) AS forms FROM charge_sheet_number_variant
                             WHERE book_id = :b GROUP BY charge_sheet_id HAVING count(DISTINCT normalised) > 1""", {"b": book_id})
    for v in variants:
        raise_issue(conn, kind="report_number_variants", severity="normal", case_id=book["case_id"], book_id=book_id,
                    charge_sheet_id=v["charge_sheet_id"],
                    description=f"{v['forms']} different numbers are written on the first page of this report. All are "
                                "kept as variants; a person marks the accepted one. They are not merged.",
                    dedupe_key=f"variants:{v['charge_sheet_id']}")
    from app.pipeline.s5b_charge_sheets import relink

    return StageResult("boundaries", {"reports_suggested": len(made), "reports": made, "main_and_supplementary": relink(conn, book["case_id"])})


def _whole_book_without_title(conn: Connection, book: dict[str, Any]) -> StageResult:
    """No page of the file looks like the first page of a report. The pages are still papers of a charge sheet and
    must be labelled and read, so the whole file is put under a report, as a SUGGESTION with an issue that says so:

      * the case already has a report: the file is taken as a further VOLUME of the report whose pages were uploaded
        last (a charge sheet filed in several volumes has its title page in the first only);
      * the case has none: a report without number or date is made for the file, type 'other', for a person to fill.

    Before 1 December 2026 such a file was left with no report: every page X99, nothing extracted (the second Nagpur
    file, 515 pages)."""
    book_id, case_id = book["id"], book["case_id"]
    prev = one(conn, """SELECT cs.id, cs.label, b.file_name FROM charge_sheet cs JOIN fir f ON f.id = cs.fir_id
                        JOIN charge_sheet_extent e ON e.charge_sheet_id = cs.id JOIN book b ON b.id = e.book_id
                        WHERE f.case_id = :c AND b.id <> :b ORDER BY b.uploaded_at DESC, b.id DESC, e.end_page DESC LIMIT 1""",
               {"c": case_id, "b": book_id})
    if prev:
        cs_id, label, how = prev["id"], prev["label"], "continuation_volume"
        signal = f"no title page in this file: taken as a further volume of {prev['label']} (last pages in {prev['file_name']})"
        words = (f"No page of this file looks like the first page of a charge sheet, so the whole file (pages 1 to {book['page_count']}) "
                 f"is taken as a further volume of {prev['label']}. Check that this is the right report; if not, correct the boundary.")
    else:
        fir = one(conn, "SELECT id FROM fir WHERE case_id = :c AND fir_no = '[not stated]'", {"c": case_id}) or one(
            conn, "INSERT INTO fir (case_id, fir_no, created_by) VALUES (:c, '[not stated]', :by) RETURNING id", {"c": case_id, "by": RULE})
        assert fir is not None
        label, how = f"Report in book {book_id} (no title page read)", "report_without_title"
        cs = one(conn, """INSERT INTO charge_sheet (fir_id, label, report_type, chain_seq, suggested_by)
                          VALUES (:f, :l, 'other', (SELECT coalesce(max(chain_seq), 0) + 1 FROM charge_sheet WHERE fir_id = :f), :by) RETURNING id""",
                 {"f": fir["id"], "l": label, "by": "rule:report_without_title"})
        assert cs is not None
        cs_id = cs["id"]
        signal = "no title page was read in this file: one report made for the whole file"
        words = (f"No page of this file looks like the first page of a charge sheet. So that its pages are still labelled and read, "
                 f"one report without number or date was made for the whole file (pages 1 to {book['page_count']}). Enter its "
                 "number, date and FIR from the papers, or correct the boundary.")
    execute(conn, """INSERT INTO charge_sheet_extent (charge_sheet_id, book_id, start_page, end_page, start_signal, score, suggested_by)
                     VALUES (:cs, :b, 1, :e, :sig, 0.4, :by)""",
            {"cs": cs_id, "b": book_id, "e": book["page_count"], "sig": signal, "by": f"rule:{how}"})
    # the earlier wording ("nothing was guessed") is no longer true for this book
    execute(conn, "DELETE FROM issue WHERE dedupe_key = :k AND status = 'open'", {"k": f"no-report:{book_id}"})
    raise_issue(conn, kind="report_assumed_for_file", severity="high", case_id=case_id, book_id=book_id, charge_sheet_id=cs_id,
                description=words, dedupe_key=f"report-assumed:{book_id}")
    return StageResult("boundaries", {"reports_suggested": 0, "whole_file_put_under": label, "how": how})


def _end_evidence(texts: dict[int, dict[str, Any]], start: int, end: int, words: list[str]) -> tuple[str, int | None, str | None]:
    """The last page of the stretch that carries a signature-block cue, as evidence for the end."""
    for fp in range(end, start - 1, -1):
        for ln in reversed(lines_of(texts.get(fp, {}).get("text", ""))[-12:]):
            if any(w in norm_for_compare(ln) for w in words):
                where = "last page before the next report / end of book" if fp == end else "signature block before the next start"
                return where, fp, ln[:500]
    return "page before the next report start, or the last page of the book (no signature block read)", None, None


def _line_with(text: str, fragment: str) -> str:
    for ln in text.splitlines():
        if fragment in ln:
            return ln.strip()[:500]
    return fragment
