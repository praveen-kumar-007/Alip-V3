"""Stage 'heading_check': a page's OWN heading beats a label the machine gave it (decision D-40, 6 December 2026).

Why. On the Nagpur file 1, file pp. 109-135 are nine arrest forms ("ARREST / COURT SURRENDER FORM  Form : 3-A", then
"Form : 3-B", "Form : 3-C"). The police index placed "Seizure Memo No. 1" and another paper among them by sheet number,
and the seizure reader once took one form for a memo: pp. 112-125 and 130-135 were labelled M23 (seizure panchnama),
pp. 127-128 M03, though every one of those pages says on its face that it is an arrest form (M18). A label resting on
an index line, on a memo reading or on the language model is a SUGGESTION; the heading printed on the page is the
paper's own word. Rules only: no model call, no page read again.

How.
  1. Every page whose first lines carry a heading cue of a code (segment_cues.yaml; the cue on one of the first three
     lines, the line short like a heading) is a page of that code.
  2. A page without any heading cue that follows such a page within three pages (the continuation sheets of a form,
     "Form : 3-B", "Form : 3-C") is a page of the same code, unless a label nothing contradicts is already on it.
  3. A machine's label (rule or model, never a person's) over pages whose own heading names ANOTHER code is corrected:
       - all its pages name that code -> the label becomes that code (same span: what rests on it stays linked);
       - only some do -> the span keeps its own pages and the others get a span of the code their heading names.
     Every correction keeps its reason in the span's note.
A person's label is never touched. Report papers (M codes) only; an X label is not changed here.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import Connection

from app.db.session import execute, one, rows
from app.domain.text import norm_for_compare, paper_text
from app.pipeline.common import StageResult, get_book, lines_of, load_rules, page_texts

FOLLOW_PAGES = 3          # continuation sheets that follow a heading page without one of their own
# The police index (M09) lists every kind of paper, so its lines carry every cue: an index page is never relabelled by
# them. A search panchnama and a seizure panchnama are one family: which of the two a memo is, and the M22 child span of a
# search, are settled by the memo stages (D-29), never here.
NEVER_FROM_HEADING = {"M09"}
SAME_FAMILY = [{"M22", "M23"}]


def _same(a: str, b: str) -> bool:
    return a == b or any(a in f and b in f for f in SAME_FAMILY)
HEAD_LINES = 3            # the cue must be on one of the first lines of the page


def heading_code(text: str, cfg: dict[str, Any]) -> tuple[str, str] | None:
    """(code, the heading line) when a cue of a code stands on one of the first lines, the line short. Pure."""
    settings = cfg["settings"]
    for line in lines_of(paper_text(text or ""))[:HEAD_LINES]:
        ln = norm_for_compare(line)
        if len(ln) > settings["heading_max_chars"]:
            continue
        best: tuple[int, str] | None = None
        for code, spec in cfg["codes"].items():
            if not code.startswith("M"):
                continue
            for cue in spec.get("cues", []):
                words = norm_for_compare(cue["text"])
                hit = ln.startswith(words) if cue["kind"] == "heading" else f" {words} " in f" {ln} "
                if hit and (best is None or len(words) > best[0]):
                    best = (len(words), code)
        if best:
            return best[1], line[:200]
    return None


def page_codes(texts: dict[int, str], cfg: dict[str, Any]) -> dict[int, tuple[str, str, bool]]:
    """file page -> (code, the heading line, own) where own = the heading is on this page, not inherited. Pure."""
    out: dict[int, tuple[str, str, bool]] = {}
    last: tuple[int, str, str] | None = None          # (page, code, line) of the last heading seen
    for fp in sorted(texts):
        found = heading_code(texts[fp], cfg)
        if found:
            out[fp] = (found[0], found[1], True)
            last = (fp, found[0], found[1])
        elif last and fp - last[0] <= FOLLOW_PAGES and fp - 1 in out:
            out[fp] = (last[1], f"continues the {last[1]} paper of file p. {last[0]}: {last[2]}", False)
    return out


def _runs(pages: list[int], code_of: dict[int, str]) -> list[tuple[int, int, str]]:
    runs: list[tuple[int, int, str]] = []
    for fp in pages:
        c = code_of[fp]
        if runs and runs[-1][2] == c and runs[-1][1] == fp - 1:
            runs[-1] = (runs[-1][0], fp, c)
        else:
            runs.append((fp, fp, c))
    return runs


def run(conn: Connection, book_id: int) -> StageResult:
    book = get_book(conn, book_id)
    if book["kind"] != "chargesheet":
        return StageResult("heading_check", {"skipped": "only a charge sheet file"})
    cfg = load_rules("segment_cues.yaml")
    texts = {fp: t["text"] or "" for fp, t in page_texts(conn, book_id).items()}
    index_pages = {int(r["p"]) for r in rows(conn, """SELECT DISTINCT index_file_page AS p FROM document_index_item
                                                        WHERE book_id = :b AND index_file_page IS NOT NULL""", {"b": book_id})}
    index_pages |= {fp for r in rows(conn, """SELECT start_page, end_page FROM segment_span WHERE book_id = :b AND code = 'M09'""",
                                     {"b": book_id}) for fp in range(r["start_page"], r["end_page"] + 1)}
    heads = {fp: h for fp, h in page_codes(texts, cfg).items() if fp not in index_pages}
    spans = rows(conn, """SELECT id, code, start_page, end_page, charge_sheet_id, suggested_by, rule_name, note FROM segment_span
                          WHERE book_id = :b AND parent_span_id IS NULL AND confirmed_by IS NULL AND code LIKE 'M%' AND code <> 'M33'
                            AND (suggested_by LIKE 'rule:%' OR suggested_by LIKE 'llm:%') ORDER BY start_page""", {"b": book_id})
    relabelled = split = 0
    changed: list[dict[str, Any]] = []
    for s in spans:
        if s["code"] in NEVER_FROM_HEADING:
            continue
        pages = list(range(s["start_page"], s["end_page"] + 1))
        # a page's own heading counts; an inherited one (a continuation sheet) only right after its form's first page
        # inside this same span, so a paper that merely begins after a form is never pulled into it
        code_of: dict[int, str] = {}
        for fp in pages:
            h = heads.get(fp)
            own_head = bool(h and h[2])
            continues_form = bool(h and fp - 1 in code_of and code_of[fp - 1] == h[0])
            code_of[fp] = h[0] if h and (own_head or continues_form) and not _same(h[0], s["code"]) else s["code"]
        if all(c == s["code"] for c in code_of.values()):
            continue
        if not any(fp in heads and heads[fp][2] and not _same(heads[fp][0], s["code"]) for fp in pages):
            continue                                     # only inherited headings disagree: not enough to change a label
        runs = _runs(pages, code_of)
        why = "; ".join(f"file p. {a}" + (f"-{b}" if b != a else "") + f" heads as {c}" for a, b, c in runs if c != s["code"])
        if len(runs) == 1:
            new_code = runs[0][2]
            execute(conn, """UPDATE segment_span SET code = :c, note = left(coalesce(note || ' | ', '') || :n, 500) WHERE id = :id""",
                    {"c": new_code, "n": f"was {s['code']} ({s['rule_name'] or s['suggested_by']}); the pages' own heading says {new_code}: "
                                         f"{heads[s['start_page']][1] if s['start_page'] in heads else why}", "id": s["id"]})
            relabelled += 1
            changed.append({"span": s["id"], "from": s["code"], "to": new_code, "pages": f"{s['start_page']}-{s['end_page']}"})
            continue
        # keep the span on the longest run of its own code (what rests on it stays linked); the other runs get spans of
        # the code their headings name
        own = [r for r in runs if r[2] == s["code"]]
        keep = max(own, key=lambda r: r[1] - r[0]) if own else max(runs, key=lambda r: r[1] - r[0])
        execute(conn, """UPDATE segment_span SET code = :c, start_page = :a, end_page = :z,
                                note = left(coalesce(note || ' | ', '') || :n, 500) WHERE id = :id""",
                {"c": keep[2], "a": keep[0], "z": keep[1], "n": f"pages split off by their own heading: {why}", "id": s["id"]})
        for a, z, c in runs:
            if (a, z, c) == keep:
                continue
            if one(conn, """SELECT 1 AS x FROM segment_span WHERE book_id = :b AND code = :c AND start_page <= :a AND end_page >= :z
                            AND parent_span_id IS NULL""", {"b": book_id, "c": c, "a": a, "z": z}):
                continue
            execute(conn, """INSERT INTO segment_span (charge_sheet_id, book_id, code, start_page, end_page, suggested_by, rule_name,
                                                      evidence_page, evidence_text, score, note)
                             VALUES (:cs, :b, :c, :a, :z, 'rule:heading_check', 'heading_check', :a, :t, 0.9, :n)""",
                    {"cs": s["charge_sheet_id"], "b": book_id, "c": c, "a": a, "z": z,
                     "t": (heads[a][1] if a in heads else "")[:500] or None,
                     "n": f"split from {s['code']} file pp. {s['start_page']}-{s['end_page']} ({s['rule_name'] or s['suggested_by']}): "
                          f"the page's own heading says {c}"[:500]})
        split += 1
        changed.append({"span": s["id"], "from": s["code"], "split_into": [f"{c} {a}-{z}" for a, z, c in runs]})
    return StageResult("heading_check", {"pages_with_a_heading": sum(1 for v in heads.values() if v[2]),
                                         "machine_labels_checked": len(spans), "labels_corrected": relabelled,
                                         "labels_split": split, "changes": changed[:50]})
