"""Stage 8: the 23-part extraction (architecture 9.7, 12, 13; prompts Step 14).

Extraction runs INSIDE A SPAN that belongs to a report. Until 1 December 2026 only spans a person had confirmed
were read; by the user's decision of that day (docs/DECISIONS.md) suggested spans are read too, so that the Parts
are filled as soon as a file has been read. Nothing is thereby confirmed: every value stays a suggestion.
Rules only. What the rules read is deliberately modest: the fields a fixed phrase or pattern can find
(numbers, dates, sections, numbered lists, the heading of a paper). Anything a rule cannot read is NOT
filled: the field stays empty, and the review screen lets a person enter it with its page.

Every row written here carries its proof and the database refuses a row without it:
    span_id, book_id, page_ref (FILE page), value_as_written (the exact words), created_by = 'rule:<name>'.
Where the paper is silent in a place that should hold a value (the property column), "not stated" is
stored AS A VALUE and a question is raised for the advocate.

Nothing is overwritten: the stage removes only its own unconfirmed rule rows for the spans it re-reads;
rows a person entered or confirmed stay. Two readings of one header field that differ are both kept.

NOT CLAIMED: these extractors have been run on synthetic pages only (tests/test_pipeline_e2e.py). Their
accuracy on real charge sheets is unmeasured; Step 14 requires a per-field comparison on three real cases.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

from sqlalchemy import Connection

from app.db.session import execute, one, rows
from app.domain.identifiers import find_identifiers
from app.domain.text import ascii_digits, norm_for_compare, paper_text
from app.domain.values import find_amounts, find_dates, first_date, is_not_stated, tokenise_sections
from app.pipeline import progress
from app.pipeline.common import StageResult, get_book, lines_of, load_rules, page_texts, raise_issue

EXTRACTION_TABLES = [
    "complainant", "fir_section", "charge_sheet_offence", "charge_sheet_accused", "charge_sheet_property",
    "charge_sheet_witness", "fact_event", "statement", "statement_mention", "expert_report", "expert_report_item",
    "electronic_certificate", "panchnama", "panch", "custody_event", "custody_movement", "identification_parade",
    "identification_parade_witness", "medical_examination", "case_diary_entry", "annexure_document", "sanction",
]
_COLUMNS: dict[str, set[str]] = {}
# Written into a required field the rule could NOT read. It is not "not stated": that phrase is kept for places
# where the PAPER itself says nothing (the property column), and it must never be claimed for a machine's miss.
NOT_READ = "[not read by the rule: enter from the page]"


def _columns(conn: Connection, table: str) -> set[str]:
    if table not in _COLUMNS:
        _COLUMNS[table] = {r["column_name"] for r in rows(
            conn, "SELECT column_name FROM information_schema.columns WHERE table_schema = 'alip' AND table_name = :t", {"t": table})}
    return _COLUMNS[table]


class Ctx:
    """One confirmed span being read."""

    def __init__(self, conn: Connection, book: dict[str, Any], span: dict[str, Any], pages: list[tuple[int, str]]) -> None:
        self.conn, self.book, self.span, self.pages = conn, book, span, pages
        self.case_id, self.cs_id = book["case_id"], span["charge_sheet_id"]
        self.written = 0

    def lines(self) -> list[tuple[int, str]]:
        return [(fp, ln) for fp, text in self.pages for ln in lines_of(text)]

    def insert(self, table: str, rule: str, page_ref: int, as_written: str, values: dict[str, Any],
               normalised: str | None = None, confidence: float = 0.6) -> int | None:
        if not as_written or not as_written.strip():
            return None                                      # no source words -> no row (rule of Step 14.3)
        if table not in EXTRACTION_TABLES:
            raise ValueError(f"not an extraction table: {table}")
        cols = {k: v for k, v in values.items() if k in _columns(self.conn, table)}
        base = {"case_id": self.case_id, "charge_sheet_id": self.cs_id, "span_id": self.span["id"],
                "book_id": self.book["id"], "page_ref": page_ref, "region": self.span["region"],
                "value_as_written": as_written.strip()[:2000], "value_normalised": normalised,
                "confidence": confidence, "created_by": f"rule:{rule}"}
        data = {**cols, **base}
        names = ", ".join(data)                               # names come from the allow-list above and the catalogue
        row = one(self.conn, f"INSERT INTO {table} ({names}) VALUES ({', '.join(':' + k for k in data)}) RETURNING id", data)
        self.written += 1
        return int(row["id"]) if row else None

    def header_field(self, entity: str, entity_id: int, field: str, page_ref: int, as_written: str,
                     normalised: str | None, rule: str) -> None:
        execute(self.conn, """
            INSERT INTO fact_source (case_id, entity, entity_id, field, span_id, book_id, page_ref, value_as_written,
                                     value_normalised, confidence, created_by)
            VALUES (:c, :e, :id, :f, :s, :b, :p, :w, :n, 0.6, :by)
            ON CONFLICT (entity, entity_id, field, book_id, page_ref, value_as_written) DO NOTHING""",
                {"c": self.case_id, "e": entity, "id": entity_id, "f": field, "s": self.span["id"], "b": self.book["id"],
                 "p": page_ref, "w": as_written.strip()[:1000], "n": normalised, "by": f"rule:{rule}"})
        self.written += 1


# --------------------------------------------------------------------------- helpers
_NUMBERED = re.compile(r"^\s*\(?([0-9]{1,3})\s*[.):\]-]\s*(.+)$")


def numbered_after(lines: list[tuple[int, str]], cues: list[str], stop_cues: list[str], limit: int = 400) -> list[tuple[int, str, str, str]]:
    """Numbered lines after a heading cue, up to the next column heading: (page, number as written, text, the line)."""
    out, active = [], False
    for fp, ln in lines:
        norm = norm_for_compare(ln)
        if any(c in norm for c in cues) and len(norm) < 120:
            active = True
            continue
        if active and any(c in norm for c in stop_cues) and not _NUMBERED.match(ascii_digits(ln)):
            break
        if active:
            m = _NUMBERED.match(ascii_digits(ln))
            if m:
                out.append((fp, m.group(1), m.group(2).strip(), ln))
            if len(out) >= limit:
                break
    return out


def value_after(lines: list[tuple[int, str]], labels: list[str]) -> tuple[int, str, str] | None:
    """The text after a label on the same line ('Police Station: Navsari Town') -> (page, value, the line)."""
    for fp, ln in lines:
        norm = ln.lower()
        for label in labels:
            i = norm.find(label)
            if i >= 0:
                value = ln[i + len(label):].lstrip(" .:-–—\t").strip()
                value = re.split(r"\s{3,}|\t", value)[0].strip(" ,;")
                if value:
                    return fp, value, ln
    return None


_NOT_A_HEADER = re.compile(r"\b(?:retired|distance|approx|current(?:ly)?|period|during|case|f\.?i\.?r|level|the|and|of i\.?|superintendent|optional|is|was|in between)\b", re.IGNORECASE)


def header_value_ok(field: str, value: str) -> bool:
    """A police station, a district or a court is a short name. What follows the word "police station" in the middle of a
    sentence ("... police station, currently retired") is not one (the first Valsad files, D-50). Pure."""
    v = value.strip()
    if field not in ("ps_name", "district"):
        return True
    return bool(v) and v[0].isupper() and len(v) <= 60 and not re.search(r"\d", v) and v[-1] not in ".(" and not _NOT_A_HEADER.search(v)


def _is_sections_line(low: str) -> bool:
    """A line that LISTS the sections charged: it starts with 'Section(s)' or carries 'u/s' / 'Sections:'.
    Not a line that merely names the procedure a paper was made under ('Final report under section 173',
    'statement recorded under section 161'), and never a line that quotes a crime number (part 7 rule)."""
    if not re.search(r"^\s*sections?\b|\bu/s\b|\bsections?\s*:", low):
        return False
    return not re.search(r"\b(final report|charge\s*-?\s*sheet|statement|recorded|c\.?r\.?\s*no|crime\s*no|fir\s*no)\b", low)


def heading(ctx: Ctx) -> tuple[int, str]:
    """The heading of the paper: the line that made the rule suggest the span, if it is on the page;
    otherwise the first line that is not just a printed page number."""
    evidence = (ctx.span.get("evidence_text") or "").strip()
    for fp, text in ctx.pages:
        ls = lines_of(paper_text(text))                       # not the typed-copy banner, not the typist's bracketed notes
        if evidence and fp == ctx.span.get("evidence_page") and evidence in ls:
            return fp, evidence
        for ln in ls:
            if not re.fullmatch(r"[\s\-–—.:|()\[\]]*[0-9०-९૦-૯]{1,4}[\s\-–—.:|()\[\]]*", ln):
                return fp, ln
    return ctx.span["start_page"], ""


def _all_cues() -> list[str]:
    cfg = load_rules("segment_cues.yaml")
    return [c for cues in cfg["form_columns"].values() for c in cues if len(c) > 4]


# --------------------------------------------------------------------------- per-code extractors
def x_m01(ctx: Ctx) -> None:                                   # part 1 / 23: forwarding report
    for page, text in ctx.pages:
        d = first_date(text)
        if d and ctx.cs_id:
            ctx.header_field("charge_sheet", ctx.cs_id, "forwarded_on", page, d.as_written, d.value.isoformat(), "forwarding_date")
            break


def x_m02(ctx: Ctx) -> None:                                   # parts 3, 4, 5, 7-12, 23: the charge-sheet form
    lines, cs_id = ctx.lines(), ctx.cs_id
    if cs_id is None:
        return
    # part 3: header fields, each with the line it was read from
    for field, labels in (("ps_name", ["police station"]), ("district", ["district"]), ("court", ["in the court of", "court of"]),
                          ("io_name", ["investigating officer"])):
        got = value_after(lines, labels)
        if got and header_value_ok(field, got[1]):
            ctx.header_field("charge_sheet", cs_id, field, got[0], got[2], got[1], f"header_{field}")
            execute(ctx.conn, f"UPDATE charge_sheet SET {field} = :v WHERE id = :id AND {field} IS NULL", {"v": got[1][:200], "id": cs_id})
    # part 7: sections, token by token, never from a crime-number line
    for fp, ln in lines:
        low = ln.lower()
        if _is_sections_line(low):
            for sec in tokenise_sections(ln):
                known = one(ctx.conn, "SELECT 1 AS x FROM statute_section WHERE act = :a AND (section = :s OR :s = ANY(string_to_array(replace(section, ' ', ''), ',')))",
                            {"a": sec.act, "s": sec.section})
                ctx.insert("charge_sheet_offence", "sections_line", fp, ln,
                           {"act": sec.act, "section": sec.section, "section_as_written": sec.as_written, "flag": sec.flag},
                           normalised=f"{sec.act} {sec.section}")
                if not known and sec.act != "Other":
                    execute(ctx.conn, """INSERT INTO statute_not_found (act, section, case_id, book_id, page_ref)
                                         VALUES (:a, :s, :c, :b, :p) ON CONFLICT (act, section) DO NOTHING""",
                            {"a": sec.act, "s": sec.section, "c": ctx.case_id, "b": ctx.book["id"], "p": fp})
                if sec.flag:
                    raise_issue(ctx.conn, kind="section_flag", case_id=ctx.case_id, book_id=ctx.book["id"], span_id=ctx.span["id"],
                                charge_sheet_id=cs_id, description=f"File page {fp}: “{ln.strip()[:200]}”: {sec.flag}.",
                                dedupe_key=f"section-flag:{ctx.span['id']}:{fp}:{sec.section}")
    stops = _all_cues()
    # parts 8 and 9: the two accused lists
    for fp, no, text, ln in numbered_after(lines, ["accused sent for trial", "column 4(a)"], stops):
        ctx.insert("charge_sheet_accused", "accused_sent_up", fp, ln, {"list": "SENT_UP", "no_in_sheet": no, "name": text.split(",")[0].strip()[:200]})
    for fp, no, text, ln in numbered_after(lines, ["not sent for judicial proceedings", "column 4(b)"], stops):
        ctx.insert("charge_sheet_accused", "accused_not_sent_up", fp, ln,
                   {"list": "NOT_SENT_UP", "no_in_sheet": no, "name": text.split(",")[0].strip()[:200], "reason": NOT_READ})
    # part 11: witnesses
    lw = numbered_after(lines, ["list of witnesses", "witnesses"], stops)
    for fp, no, text, ln in lw:
        ctx.insert("charge_sheet_witness", "witness_list", fp, ln, {"lw_no": no, "name": text.split(",")[0].strip()[:200],
                                                                      "address_or_post": ",".join(text.split(",")[1:]).strip()[:300] or None})
    numbers = [int(n) for _, n, _, _ in lw]
    if numbers and numbers != list(range(numbers[0], numbers[0] + len(numbers))):
        raise_issue(ctx.conn, kind="witness_numbers_broken", case_id=ctx.case_id, book_id=ctx.book["id"], span_id=ctx.span["id"],
                    charge_sheet_id=cs_id, description=f"The witness numbers do not run in order without a gap: {numbers[:60]}.",
                    dedupe_key=f"lw-gap:{ctx.span['id']}")
    # part 10: property. A dash or 'not specified' is a VALUE, and a question for the advocate.
    prop = value_after(lines, ["property seized", "seized property", "muddamal"])
    if prop:
        fp, value, ln = prop
        silent = is_not_stated(value)
        ctx.insert("charge_sheet_property", "property_cell", fp, ln, {"item": "not stated" if silent else value[:500], "is_not_stated": silent})
        if silent:
            raise_issue(ctx.conn, kind="property_not_specified", severity="high", case_id=ctx.case_id, book_id=ctx.book["id"],
                        span_id=ctx.span["id"], charge_sheet_id=cs_id,
                        description=f"File page {fp}: the property column says “{value}”. Question for the advocate: were "
                                    "documents seized under panchnamas that the report does not list?",
                        dedupe_key=f"property-silent:{ctx.span['id']}:{fp}")
    # part 12: brief facts -> one row per sentence that carries a date
    active = False
    for fp, ln in lines:
        norm = norm_for_compare(ln)
        if "brief facts" in norm:
            active = True
        elif active and any(c in norm for c in stops if c != "brief facts") and len(norm) < 60:
            active = False
        if active:
            for d in find_dates(ln):
                amounts = find_amounts(ln)
                ctx.insert("fact_event", "brief_facts_dated_sentence", fp, ln,
                           {"event_date": d.value, "event_date_as_written": d.as_written, "act": ln.strip()[:1000],
                            "amount": amounts[0].value if amounts else None}, normalised=d.value.isoformat())


def x_m03(ctx: Ctx) -> None:                                   # part 6: FIR
    fir = one(ctx.conn, "SELECT f.id FROM fir f JOIN charge_sheet cs ON cs.fir_id = f.id WHERE cs.id = :id", {"id": ctx.cs_id})
    if not fir:
        return
    for fp, ln in ctx.lines():
        if _is_sections_line(ln.lower()):
            for sec in tokenise_sections(ln):
                ctx.insert("fir_section", "fir_sections_line", fp, ln, {"fir_id": fir["id"], "act": sec.act, "section": sec.section,
                                                                         "section_as_written": sec.as_written}, normalised=f"{sec.act} {sec.section}")
    for fp, text in ctx.pages:
        d = first_date(text)
        if d:
            ctx.header_field("fir", fir["id"], "fir_date", fp, d.as_written, d.value.isoformat(), "fir_first_date")
            break


def _document(doc_type: str) -> Callable[[Ctx], None]:
    def run(ctx: Ctx) -> None:                                 # part 21: one row per document
        fp, head = heading(ctx)
        text = "\n".join(t for _, t in ctx.pages)
        d, amounts = first_date(text), find_amounts(text)
        ids = find_identifiers(text)
        ctx.insert("annexure_document", f"annexure_{doc_type}", fp, head,
                   {"doc_type": doc_type, "title": head[:300], "doc_date": d.value if d else None,
                    "numbers": ", ".join(f"{i.kind} {i.as_written}" for i in ids[:40]) or None,
                    "amount": amounts[0].value if amounts else None,
                    "start_page": ctx.span["start_page"], "end_page": ctx.span["end_page"]})
        if doc_type == "complaint":                            # part 5 (the map marks this link [inference])
            got = value_after(ctx.lines(), ["complainant"])
            if got:
                ctx.insert("complainant", "complainant_line", got[0], got[2], {"person_name": got[1][:200]})
    return run


def _statement(kind: str) -> Callable[[Ctx], None]:
    def run(ctx: Ctx) -> None:                                 # part 13
        fp, head = heading(ctx)
        m = re.search(r"statement of\s+(?:the\s+)?(?:accused\s+)?(.+?)(?:\s+recorded|\s+under|\s+dated|[,.]|$)", head, re.IGNORECASE)
        text = "\n".join(t for _, t in ctx.pages)
        d = first_date(text)
        maker = m.group(1).strip() if m else None
        if not maker:
            # many statements open with a form line instead of a heading: "Name :- Bhaurao Vishwanath Aswar, age - 50 years, r/o ..."
            for ln in lines_of(paper_text(text))[:30]:
                nm = re.search(r"(?<!\w)name\s*(?:of\s+(?:the\s+)?(?:witness|deponent)\s*)?:\s*[-–—]?\s*(.+)", ln, re.IGNORECASE)
                if nm:
                    maker = re.split(r",|;|\s+(?:aged?|r/o|resident|occupation|s/o|d/o|w/o)\b", nm.group(1), maxsplit=1, flags=re.IGNORECASE)[0].strip(" .:-") or None
                    break
        ctx.insert("statement", f"statement_{kind}", fp, head,
                   {"kind": kind, "maker": (maker or NOT_READ)[:200], "recorded_on": d.value if d else None,
                    "recorded_on_as_written": d.as_written if d else None, "start_page": ctx.span["start_page"],
                    "end_page": ctx.span["end_page"], "full_text": text})
    return run


def _panchnama(kind: str) -> Callable[[Ctx], None]:
    def run(ctx: Ctx) -> None:                                 # part 16
        fp, head = heading(ctx)
        text = "\n".join(t for _, t in ctx.pages)
        d = first_date(text)
        memo = re.search(r"(?:panchnama|memo)\s*(?:no|number)\s*[.:\-]*\s*([A-Za-z0-9/\-]{1,20})", ascii_digits(text), re.IGNORECASE)
        pid = ctx.insert("panchnama", f"panchnama_{kind}", fp, head,
                         {"kind": kind, "memo_no": memo.group(1) if memo else None, "memo_date": d.value if d else None,
                          "memo_date_time_as_written": d.as_written if d else None,
                          "start_page": ctx.span["start_page"], "end_page": ctx.span["end_page"]})
        for page, _no, name, ln in numbered_after(ctx.lines(), ["panch witnesses", "panchas", "panch no"], ["article", "item", "seized"], limit=6):
            ctx.insert("panch", "panch_list", page, ln, {"panchnama_id": pid, "name": name.split(",")[0].strip()[:200],
                                                         "address": ",".join(name.split(",")[1:]).strip()[:300] or None})
    return run


_CUSTODY_WORDS = [("remand refused", "remand_refused"), ("transfer warrant", "transfer_warrant"), ("production warrant", "production_warrant"),
                  ("bail application", "bail_application"), ("bail order", "bail_order"), ("judicial custody", "remand_judicial"),
                  ("remand", "remand_police"), ("arrest", "arrest")]


def x_custody(ctx: Ctx) -> None:                               # part 17: one event per paper
    fp, head = heading(ctx)
    text = "\n".join(t for _, t in ctx.pages)
    norm = norm_for_compare(text[:1500])
    event = next((ev for words, ev in _CUSTODY_WORDS if words in norm), "other")
    d = first_date(text)
    crime = re.search(r"(?:c\.?\s*r\.?|crime)\s*no\.?\s*[.:\-]*\s*([I\-– ]*[0-9]{1,5}\s*/\s*[0-9]{2,4})", ascii_digits(text), re.IGNORECASE)
    ctx.insert("custody_event", f"custody_{event}", fp, head,
               {"event": event, "person_name": NOT_READ, "event_date": d.value if d else None,
                "event_date_time_as_written": d.as_written if d else None, "crime_no": crime.group(1).strip() if crime else None})


def x_m20(ctx: Ctx) -> None:                                   # part 19: letter and report are stored apart
    fp, head = heading(ctx)
    text = "\n".join(t for _, t in ctx.pages)
    kind = "report" if re.search(r"certificate|examined|findings", text, re.IGNORECASE) else "requisition"
    d = first_date(text)
    ctx.insert("medical_examination", f"medical_{kind}", fp, head, {"doc_kind": kind, "person_name": NOT_READ, "examined_on": d.value if d else None})


def x_m25(ctx: Ctx) -> None:                                   # part 16: receipts / chain of custody
    for fp, ln in ctx.lines():
        m = re.search(r"(?:receipt|g\.?\s*p\.?)\s*(?:no\.?)?\s*[.:\-]*\s*([0-9]{1,5}\s*/\s*[0-9]{2,4})", ascii_digits(ln), re.IGNORECASE)
        if m:
            d = first_date(ln)
            ctx.insert("custody_movement", "muddamal_receipt", fp, ln, {"receipt_no": m.group(1).replace(" ", ""),
                                                                         "receipt_date": d.value if d else None, "article": ln.strip()[:500]})


def _expert(kind: str) -> Callable[[Ctx], None]:
    def run(ctx: Ctx) -> None:                                 # part 14
        fp, head = heading(ctx)
        text = "\n".join(t for _, t in ctx.pages)
        d = first_date(text)
        no = re.search(r"report\s+no\.?\s*[.:\-]*\s*([A-Z]{1,4}/[0-9]{1,5}/[0-9]{2,4})", text)
        ctx.insert("expert_report", f"expert_{kind}", fp, head, {"report_kind": kind, "report_date": d.value if d else None,
                                                                 "report_no": no.group(1) if no else None,
                                                                 "start_page": ctx.span["start_page"], "end_page": ctx.span["end_page"]})
    return run


def x_m29a(ctx: Ctx) -> None:                                  # part 15
    fp, head = heading(ctx)
    d = first_date("\n".join(t for _, t in ctx.pages))
    ctx.insert("electronic_certificate", "certificate_65b", fp, head, {"record": head[:300], "cert_date": d.value if d else None, "found": True})


def x_m29b(ctx: Ctx) -> None:                                  # part 22
    fp, head = heading(ctx)
    d = first_date("\n".join(t for _, t in ctx.pages))
    ctx.insert("sanction", "sanction_order", fp, head, {"sanction_date": d.value if d else None, "found": True})


def x_m31(ctx: Ctx) -> None:                                   # part 18: a letter requesting a parade is not a parade
    fp, head = heading(ctx)
    text = "\n".join(t for _, t in ctx.pages)
    d = first_date(text)
    dummies = re.search(r"([0-9]{1,2})\s+dummies", ascii_digits(text), re.IGNORECASE)
    ctx.insert("identification_parade", "parade", fp, head,
               {"parade_date": d.value if d else None, "dummies": int(dummies.group(1)) if dummies else None,
                "is_request_only": bool(re.search(r"\brequest", head, re.IGNORECASE))})


def x_m32(ctx: Ctx) -> None:                                   # part 20
    for fp, ln in ctx.lines():
        m = re.search(r"diary\s+no\.?\s*[.:\-]*\s*([0-9]{1,4})", ascii_digits(ln), re.IGNORECASE)
        if m:
            d = first_date(ln)
            ctx.insert("case_diary_entry", "diary_entry", fp, ln, {"diary_no": m.group(1), "entry_date": d.value if d else None, "summary": ln.strip()[:1000]})


EXTRACTORS: dict[str, Callable[[Ctx], None]] = {
    "M01": x_m01, "M02": x_m02, "M03": x_m03,
    "M11": _document("complaint"), "M12": _document("complaint_schedule"), "M13": _document("complainant_document"),
    "M28": _document("bank_or_regulator_document"),
    "M14": _statement("161"), "M16": _statement("164"), "M17": _statement("accused"),
    # Statements of listed institutional witnesses were labelled but never read (found 2 December 2026: file 2 of the
    # first real case has six such spans and no statement row came from them). Kind 'other': the paper, not this code,
    # says under which provision a statement was recorded.
    "M15": _statement("other"),
    "M18": x_custody, "M19": x_custody, "M30": x_custody, "M20": x_m20,
    "M21": _panchnama("spot"), "M22": _panchnama("search"), "M23": _panchnama("seizure"), "M24": _panchnama("specimen_signature"),
    "M25": x_m25, "M26": _expert("request"), "M27": _expert("opinion"),
    "M29A": x_m29a, "M29B": x_m29b, "M31": x_m31, "M32": x_m32,
}


def run(conn: Connection, book_id: int) -> StageResult:
    book = get_book(conn, book_id)
    texts = page_texts(conn, book_id)
    # Suggested spans are read as well as confirmed ones (user's decision of 1 December 2026): the values are
    # suggestions either way, each unconfirmed and carrying its page and words, and a person confirms them.
    spans = rows(conn, """SELECT * FROM segment_span WHERE book_id = :b AND charge_sheet_id IS NOT NULL AND parent_span_id IS NULL
                          ORDER BY start_page, id""", {"b": book_id})          # a child span (s9b_memo_spans) is never read by itself
    # A span whose values a person has confirmed, entered or corrected is NOT read again: re-reading it would put
    # the machine's value back beside the person's correction. Only untouched spans are (re)extracted.
    reviewed = reviewed_spans(conn, [s["id"] for s in spans])
    copies = duplicate_only_spans(conn, book_id, spans)
    by_model = model_read_spans(conn, book_id)
    todo = [s for s in spans if s["id"] not in reviewed and s["id"] not in copies and s["id"] not in by_model]
    doubled = drop_rule_rows_beside_model(conn, [s["id"] for s in spans if s["id"] in by_model and s["id"] not in reviewed])
    span_ids = [s["id"] for s in todo]
    # remove only this stage's own unconfirmed rows for those spans; children before parents
    for table in reversed(EXTRACTION_TABLES):
        execute(conn, f"""DELETE FROM {table} t WHERE t.span_id = ANY(:ids) AND t.confirmed_by IS NULL AND t.created_by LIKE 'rule:%'""", {"ids": span_ids})
    per_table: dict[str, int] = {}
    written = 0
    for seq, span in enumerate(todo):
        progress.tick(seq, len(todo), "spans")
        fn = EXTRACTORS.get(span["code"])
        if fn is None:
            continue
        pages = [(fp, texts[fp]["text"]) for fp in range(span["start_page"], span["end_page"] + 1) if fp in texts]
        ctx = Ctx(conn, book, span, pages)
        fn(ctx)
        written += ctx.written
    for table in EXTRACTION_TABLES:
        n = one(conn, f"SELECT count(*) AS n FROM {table} WHERE book_id = :b AND superseded_by IS NULL", {"b": book_id})
        if n and n["n"]:
            per_table[table] = n["n"]
    conflicts = _raise_header_conflicts(conn, book)
    _check_dates(conn, book)
    return StageResult("extract", {"spans_read": len(todo), "spans_left_as_reviewed": len(reviewed),
                                   "spans_already_read_by_the_model": len(by_model), "rule_rows_removed_beside_the_models": doubled,
                                   "spans_skipped_as_copies": len(copies), "values_written": written, "rows_by_table": per_table,
                                   "header_field_conflicts": conflicts})


def model_read_spans(conn: Connection, book_id: int, purpose: str = "extract_parts") -> set[int]:
    """Spans the language model has already read with success. A paper read once is NOT read again on a later run
    (user's instruction of 1 December 2026): a second reading costs money and changes nothing. The rules do not read
    such a span again either, or their rows would come back beside the model's. A span whose reading failed is not
    in this set; neither is one a person re-coded after the reading ('llm_extract_all' reads everything again)."""
    return {r["span_id"] for r in rows(conn, """
        SELECT DISTINCT ON (c.span_id) c.span_id, c.error FROM llm_call c JOIN segment_span s ON s.id = c.span_id
        WHERE c.book_id = :b AND c.purpose = :p ORDER BY c.span_id, c.id DESC""", {"b": book_id, "p": purpose}) if not r["error"]}


# sub-list table -> (its parent table, the column that points at the parent)
SUB_LISTS = {"panch": ("panchnama", "panchnama_id"), "statement_mention": ("statement", "statement_id"),
             "expert_report_item": ("expert_report", "expert_report_id"), "identification_parade_witness": ("identification_parade", "parade_id")}


def drop_rule_rows_beside_model(conn: Connection, span_ids: list[int]) -> int:
    """In spans the model has read: remove the RULE's unconfirmed rows from every table in which the model also has rows
    for the same span, so that one paper is not shown twice. (On 1 December 2026 a second run of the rules put 73 rule
    statements back beside the model's 73.) A rule's sub-list row whose parent goes is moved under the model's row of
    that span if the model gave no sub-list of its own, otherwise it goes too. Returns the number of rows removed."""
    if not span_ids:
        return 0
    removed = 0
    beside = "t.span_id = ANY(:ids) AND t.confirmed_by IS NULL AND t.superseded_by IS NULL AND t.created_by LIKE 'rule:%'"
    for child, (parent, column) in SUB_LISTS.items():
        stranded = rows(conn, f"""
            SELECT t.id, t.span_id,
                   (SELECT min(m.id) FROM {parent} m WHERE m.span_id = t.span_id AND m.created_by LIKE 'llm:%' AND m.superseded_by IS NULL) AS model_parent,
                   EXISTS (SELECT 1 FROM {child} o JOIN {parent} op ON op.id = o.{column} WHERE o.span_id = t.span_id AND o.id <> t.id AND op.created_by LIKE 'llm:%') AS model_has_list
            FROM {child} t JOIN {parent} p ON p.id = t.{column}
            WHERE {beside} AND p.created_by LIKE 'rule:%' AND p.confirmed_by IS NULL""", {"ids": span_ids})
        for r in stranded:
            if r["model_parent"] is None:
                continue                                         # the model has no row of the parent table here: nothing is doubled
            if r["model_has_list"]:
                removed += execute(conn, f"DELETE FROM {child} WHERE id = :id", {"id": r["id"]})
            else:
                execute(conn, f"UPDATE {child} SET {column} = :p WHERE id = :id", {"p": r["model_parent"], "id": r["id"]})
    for table in reversed(EXTRACTION_TABLES):
        if table in SUB_LISTS:
            continue
        removed += execute(conn, f"""DELETE FROM {table} t WHERE {beside}
                                     AND EXISTS (SELECT 1 FROM {table} m WHERE m.span_id = t.span_id AND m.created_by LIKE 'llm:%' AND m.superseded_by IS NULL)
                                     AND NOT EXISTS (SELECT 1 FROM {table} x WHERE x.superseded_by = t.id)""", {"ids": span_ids})
    return removed


def reviewed_spans(conn: Connection, span_ids: list[int]) -> set[int]:
    """Spans holding at least one extracted row that a person confirmed, entered or corrected."""
    if not span_ids:
        return set()
    union = " UNION ".join(
        f"SELECT span_id FROM {t} WHERE span_id = ANY(:ids) AND (confirmed_by IS NOT NULL OR superseded_by IS NOT NULL "
        f"OR created_by !~ '^(rule|llm):')" for t in EXTRACTION_TABLES)
    return {r["span_id"] for r in rows(conn, union, {"ids": span_ids})}


def duplicate_only_spans(conn: Connection, book_id: int, spans: list[dict[str, Any]]) -> set[int]:
    """Spans every page of which is an exact repeat of an earlier page. The paper was already read where it first
    appears; reading the copy again would count one statement twice. The copy keeps its span (coverage) and its link."""
    dup = {r["file_page"] for r in rows(conn, """SELECT p.file_page FROM page p JOIN page_duplicate d ON d.page_id = p.id
                                              WHERE p.book_id = :b AND d.kind = 'exact'""", {"b": book_id})}
    return {s["id"] for s in spans if all(fp in dup for fp in range(s["start_page"], s["end_page"] + 1))}


def _raise_header_conflicts(conn: Connection, book: dict[str, Any]) -> int:
    """Two pages give one header field differently: both stay, a person decides (promise 2)."""
    found = rows(conn, """
        SELECT c.entity, c.entity_id, c.field,
               string_agg(DISTINCT '“' || s.value_as_written || '” (book ' || s.book_id || ' p. ' || s.page_ref || ')', ' vs ') AS readings
        FROM check_header_field_conflict c JOIN fact_source s USING (entity, entity_id, field)
        WHERE s.case_id = :c GROUP BY c.entity, c.entity_id, c.field""", {"c": book["case_id"]})
    for f in found:
        raise_issue(conn, kind="header_field_conflict", severity="high", case_id=book["case_id"], book_id=book["id"],
                    charge_sheet_id=f["entity_id"] if f["entity"] == "charge_sheet" else None,
                    description=f"{f['entity']} {f['entity_id']}, field {f['field']}: the papers give different values: {f['readings']}. "
                                "Both are kept; a person decides which is right.",
                    dedupe_key=f"header-conflict:{f['entity']}:{f['entity_id']}:{f['field']}")
    return len(found)


def _check_dates(conn: Connection, book: dict[str, Any]) -> None:
    """Part 13 check: a statement dated after its report (the report date is the one a person accepted or the rule read)."""
    late = rows(conn, """
        SELECT st.id, st.maker, st.recorded_on, st.page_ref, cs.label, cs.report_date
        FROM statement st JOIN charge_sheet cs ON cs.id = st.charge_sheet_id
        WHERE st.book_id = :b AND st.superseded_by IS NULL AND cs.report_date IS NOT NULL AND st.recorded_on > cs.report_date""", {"b": book["id"]})
    for r in late:
        raise_issue(conn, kind="statement_after_report", case_id=book["case_id"], book_id=book["id"],
                    description=f"Statement of {r['maker']} (file page {r['page_ref']}) is dated {r['recorded_on']}, after "
                                f"the date of {r['label']} ({r['report_date']}). Check both dates on the page.",
                    dedupe_key=f"stmt-late:{r['id']}")
