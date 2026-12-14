"""One paper, many copies: a paper filed again with a later charge sheet is a COPY of the first, never a second paper (D-56,
12 December 2026).

Why. The police file the papers of the case (the FIR, the written complaint, its lists, panchnamas, statements) with the
main charge sheet and AGAIN with each supplementary charge sheet. On the six Valsad files the written complaint of
06/06/2002 stands four times, typed twice over; every copy was shown as a written complaint of its own. The user (12
December 2026): "the copies of the written complain stay as copies, while in the master ... only one complaint is there",
the same rule as for the accused and the witnesses.

How. Rules only, no model call. Two papers of the charge sheet files of one case are ONE paper when
  * their whole texts agree word for word (at least 97 in 100, from the opening on), or
  * a long paper (300 words or more) was typed a second time: at least 85 in 100 of its words in the same order, the same
    opening, and the dates of the one standing in the other;
  * a paper of the case itself (FIR, written complaint, its lists, the complainant's papers) under the same label was
    translated or typed again in other words: every date of the one stands in the other (at least three), at least 55 in
    100 of its figures (crime number, sections, amounts) agree, and half of its words;
and never when both name a maker ("My name is ...") and the makers differ, or their dates differ, or one has a number
where the other has a different one (the same printed form filled for another certificate, contract or transfer: Gandevi
Chargesheet 4.pdf pp. 26, 29, 32, 35 are forms 145 to 148). Two papers that come
close without passing raise an issue for a person; nothing is linked on a guess.

The ORIGINAL is the copy in the earliest charge sheet (the main one first, then by date), and in it the first file and
page. Every other copy is linked to it in `paper_copy` and keeps its own label, file and pages: nothing is deleted or
moved. Then the status board says it (s7_segments.suggest_statuses calls `adjust_statuses`):
  * COPY_ONLY   when every paper of a code in a charge sheet is a copy of a paper filed with an earlier charge sheet;
  * NOT_REPEATED for a paper of the case itself (FIR, written complaint, its lists, the complainant's papers) that a later
    charge sheet of the same FIR does not carry: it relies on the one filed earlier.
A status or link a person set or confirmed is never touched.
"""

from __future__ import annotations

import re
from collections import Counter
from difflib import SequenceMatcher
from typing import Any

from sqlalchemy import Connection

from app.db.session import execute, one, rows
from app.pipeline.common import StageResult, get_book, page_texts, raise_issue

MIN_WORDS = 30          # fewer words than this tell too little: a page repeated exactly is an X03 duplicate already
SAME = 0.97             # word for word the same paper
TYPED_AGAIN = 0.85      # the same long paper typed a second time
LONG = 300              # how long a paper must be to be recognised when typed again
MAYBE = 0.75            # close, but not enough to link: a person looks
OPENING = 60            # the words that say what a paper is and whose it is
HEAD = 150              # the words in which a paper carries its own number (contract no., certificate no., form no.)
# the papers of the case itself, which a later charge sheet relies on without filing them again
CASE_PAPERS = ("M03", "M11", "M12", "M13")
RULE = "rule:paper_copies"

_DATE = re.compile(r"\b(\d{1,2})\s*[-/.]\s*(\d{1,2})\s*[-/.]\s*(\d{2,4})\b")
_WORD = re.compile(r"[a-z0-9]+")
# the typist's page note ("[Page no. 439]", "Page 86 of 626"): a number of the FILE, never of the paper (Gandevi Chargesheet 2.pdf p. 149)
_PAGE_NOTE = re.compile(r"\[\s*page\s*(?:no\.?)?\s*\d+[^\]]*\]|\bpage\s+\d+\s+of\s+\d+", re.IGNORECASE)


def words_of(texts: list[str]) -> list[str]:
    """The words of a paper, page after page, without the typed-copy banner, page numbers and typist's notes. Pure."""
    from app.pipeline.s7c_join_pages import content

    return [w for t in texts for ln in content(t) for w in _WORD.findall(_PAGE_NOTE.sub(" ", ln).lower())]


def dates_of(texts: list[str]) -> set[tuple[int, int, int]]:
    """Every date written in figures, as (day, month, year); a two-digit year is read as 19xx / 20xx. Pure."""
    out = set()
    for t in texts:
        for d, m, y in _DATE.findall(t):
            dd, mm, yy = int(d), int(m), int(y)
            if len(y) == 2:
                yy += 2000 if yy < 50 else 1900
            if 1 <= dd <= 31 and 1 <= mm <= 12:
                out.add((dd, mm, yy))
    return out


def _dice(a: list[str], b: list[str]) -> float:
    ca, cb = Counter(a), Counter(b)
    return 2 * sum((ca & cb).values()) / (len(a) + len(b)) if a and b else 0.0


def _ratio(a: list[str], b: list[str]) -> float:
    return SequenceMatcher(None, a, b, autojunk=False).ratio() if a and b else 0.0


def other_numbers(wa: list[str], wb: list[str], within: int | None = None) -> tuple[str, str] | None:
    """The first place where one paper has a number of three digits or more and the other a quite DIFFERENT number (none
    in common: "6,407" / "6,107", form 145 / 146; sections listed in another order are not that), within the first
    `within` words of the first paper when given. Pure."""
    for op, i1, i2, j1, j2 in SequenceMatcher(None, wa, wb, autojunk=False).get_opcodes():
        if within is not None and i1 >= within:
            break
        if op == "replace":
            na = {w for w in wa[i1:i2] if w.isdigit() and len(w) >= 3}
            nb = {w for w in wb[j1:j2] if w.isdigit() and len(w) >= 3}
            if na and nb and not na & nb:
                return sorted(na)[0], sorted(nb)[0]
    return None


def figures(words: list[str]) -> Counter[str]:
    """The figures of a paper (crime number, sections, dates, amounts, account numbers): what a second translation keeps. Pure."""
    return Counter(w for w in words if w.isdigit() and len(w) >= 2)


def translated(a: dict[str, Any], b: dict[str, Any]) -> float:
    """A paper of the case itself (FIR, written complaint, its lists, the complainant's papers) under the same label, translated
    or typed again in other words: every date of the one in the other (3 or more), most figures the same, half the words.
    Returns how many of the figures agree, or 0. Pure."""
    if not (a.get("code") == b.get("code") and a.get("code") in CASE_PAPERS):
        return 0.0
    da, db = a.get("dates") or set(), b.get("dates") or set()
    if min(len(da), len(db)) < 3 or not (da <= db or db <= da):
        return 0.0
    if other_numbers(a["words"], b["words"], within=HEAD):
        return 0.0                                           # another number in the heading: another contract, another note
    fa, fb = figures(a["words"]), figures(b["words"])
    same = sum((fa & fb).values()) / max(sum((fa | fb).values()), 1)
    return same if same >= 0.55 and _dice(a["words"], b["words"]) >= 0.5 else 0.0


def decide(a: dict[str, Any], b: dict[str, Any]) -> tuple[str | None, float, str]:
    """('copy' | 'maybe' | None, likeness, why) for two papers, each {words, dates, maker}. Pure."""
    found = _by_words(a, b)
    if found[0] == "copy":
        return found
    case_paper = translated(a, b)
    if case_paper:
        return "copy", case_paper, f"the same paper of the case written again in other words ({round(case_paper * 100)} in 100 of its figures agree, and every date)"
    return found


def _by_words(a: dict[str, Any], b: dict[str, Any]) -> tuple[str | None, float, str]:
    from app.pipeline.s7c_join_pages import same_name

    wa, wb = a["words"], b["words"]
    short, long_ = sorted((len(wa), len(wb)))
    if short < MIN_WORDS or short / long_ < 0.75 or _dice(wa, wb) < 0.8:
        return None, 0.0, ""
    if a.get("maker") and b.get("maker") and not same_name(a["maker"], b["maker"]):
        return None, 0.0, "made by two different persons"
    da, db = a.get("dates") or set(), b.get("dates") or set()
    # the dates of one stand in the other (a second typing may read lines the first marked "unreadable")
    if da and db and len(da & db) / min(len(da), len(db)) < 0.8:
        return None, 0.0, "the dates differ"
    opening = _ratio(wa[:OPENING], wb[:OPENING])
    r = _ratio(wa, wb)
    if other_numbers(wa, wb, within=HEAD):
        # the same printed form with another number in its heading (a certificate, a transfer form, a contract note): two papers
        return None, r, "another number in the heading"
    swapped = other_numbers(wa, wb)
    if swapped and r >= MAYBE and opening >= 0.8:
        return "maybe", r, f"the words agree ({round(r * 100)} in 100) but a number differs: {swapped[0]} in the one, {swapped[1]} in the other"
    if r >= SAME and opening >= 0.9:
        return "copy", r, f"the same paper word for word ({round(r * 100)} in 100 words)"
    if r >= TYPED_AGAIN and short >= LONG and opening >= 0.8:
        return "copy", r, f"the same paper typed again ({round(r * 100)} in 100 words in the same order, the same opening and dates)"
    if r >= MAYBE and opening >= 0.8 and short >= 100:
        return "maybe", r, f"{round(r * 100)} in 100 words in the same order: not enough to say it is a copy"
    return None, r, ""


def papers(conn: Connection, case_id: int) -> list[dict[str, Any]]:
    """Every paper of the case's charge sheet files that belongs to a charge sheet, in the order an original is chosen."""
    from app.pipeline.s7c_join_pages import maker

    found = rows(conn, """
        SELECT s.id, s.code, s.book_id, s.start_page, s.end_page, s.charge_sheet_id, s.confirmed_by, b.file_name, sh.fir_id, sh.ord
        FROM segment_span s JOIN book b ON b.id = s.book_id JOIN v_master_sheet sh ON sh.charge_sheet_id = s.charge_sheet_id
        WHERE b.case_id = :c AND b.kind = 'chargesheet' AND s.parent_span_id IS NULL AND s.code LIKE 'M%' AND s.code NOT LIKE 'M33%'
        ORDER BY sh.fir_id, sh.ord, s.book_id, s.start_page, s.id""", {"c": case_id})
    texts: dict[int, dict[int, dict[str, Any]]] = {}
    for p in found:
        if p["book_id"] not in texts:
            texts[p["book_id"]] = page_texts(conn, p["book_id"])
        pages = [(texts[p["book_id"]].get(fp) or {}).get("text") or "" for fp in range(p["start_page"], p["end_page"] + 1)]
        p["words"] = words_of(pages)
        p["face"] = words_of(pages[:1])                      # its first page: what printed form it is
        p["dates"] = dates_of(pages)
        p["maker"] = maker(pages[0]) if pages and p["code"] in ("M14", "M15", "M16", "M17") else None
    return found


def link(found: list[dict[str, Any]]) -> tuple[dict[int, tuple[int, float, str]], list[tuple[int, int, float, str]]]:
    """({copy span -> (original span, likeness, why)}, [(span, span, likeness, why) to look at]). `found` is in the order
    an original is chosen: the first paper of a group is its original. Pure."""
    copies: dict[int, tuple[int, float, str]] = {}
    maybe: list[tuple[int, int, float, str]] = []
    originals: list[dict[str, Any]] = []
    for p in found:
        best: tuple[dict[str, Any], float, str] | None = None
        for o in originals:
            if o["fir_id"] != p["fir_id"]:
                continue
            verdict, r, why = decide(o, p)
            if verdict == "copy" and (best is None or r > best[1]):
                best = (o, r, why)
            elif verdict == "maybe":
                maybe.append((o["id"], p["id"], r, why))
        if best is None:
            originals.append(p)
        else:
            copies[p["id"]] = (best[0]["id"], best[1], best[2])
    held = set(copies)
    return copies, [m for m in maybe if m[1] not in held]


KEEP_LABEL = ("M01", "M02")                                  # a charge sheet's own covering report and form are never relabelled here


def same_form(a: dict[str, Any], b: dict[str, Any]) -> bool:
    """The first pages of two papers are the same printed form (another number on it allowed). Pure."""
    fa, fb = a.get("face") or [], b.get("face") or []
    return min(len(fa), len(fb)) >= MIN_WORDS and _ratio(fa[:OPENING], fb[:OPENING]) >= 0.9 and _ratio(fa, fb) >= 0.85


def form_runs(found: list[dict[str, Any]]) -> dict[int, str]:
    """{paper -> label} for papers whose label differs from the rest of their run: consecutive papers of one file on the same
    printed form (a set of contract notes, certificates, transfer forms) are one kind of paper and take the label most of
    them have. A label a person set or confirmed is never changed. Pure."""
    out: dict[int, str] = {}
    ordered = sorted(found, key=lambda p: (p["book_id"], p["start_page"]))
    run: list[dict[str, Any]] = []

    def close() -> None:
        if len(run) >= 3:
            count = Counter(p["code"] for p in run)
            top, n = count.most_common(1)[0]
            if n * 2 > len(run) and top not in KEEP_LABEL:
                out.update({p["id"]: top for p in run if p["code"] != top and not p.get("confirmed_by") and p["code"] not in KEEP_LABEL})

    for p in ordered:
        if run and (p["book_id"] != run[-1]["book_id"] or p["start_page"] != run[-1]["end_page"] + 1 or not same_form(run[-1], p)):
            close()
            run = []
        run.append(p)
    close()
    return out


_COMPLAINANTS_LIST = re.compile(r"\bcomplainant\b.{0,120}\b(?:list|documentary)\b|\b(?:list|documentary)\b.{0,120}\bcomplainant\b")


def complainants_papers(found: list[dict[str, Any]]) -> dict[int, str]:
    """{paper -> 'M13'} for papers labelled M28 that follow, page after page, the complainant's own list of documents ("List of
    Documentary Evidence on Behalf of the Complainant", Gandevi Chargesheet 2.pdf p. 148; "The complainant of this case presents
    the following documentary list", Gandevi Chargesheet 1.pdf p. 172): they are the complainant's documents. The run ends at
    the first paper of another kind. Pure."""
    out: dict[int, str] = {}
    ordered = sorted(found, key=lambda p: (p["book_id"], p["start_page"]))
    after_list: dict[str, Any] | None = None
    for p in ordered:
        if after_list is not None and p["book_id"] == after_list["book_id"] and p["start_page"] == after_list["end_page"] + 1 and p["code"] in ("M13", "M28"):
            if p["code"] == "M28":
                out[p["id"]] = "M13"
            after_list = p
            continue
        after_list = p if p["code"] in ("M09", "M13") and _COMPLAINANTS_LIST.search(" ".join((p.get("face") or p.get("words") or [])[:80])) else None
    return out


def labels(found: list[dict[str, Any]], copy_of: dict[int, int]) -> dict[int, tuple[str, str]]:
    """{paper -> (label, why)} for the papers whose label must change so that a copy has the label of its original and a
    run of one printed form has one label (Gandevi Chargesheet 2.pdf: a set of contract notes, some labelled M13, some M28).
    Worked out in memory, in that order and the copies once more; a label a person set or confirmed is never changed. Pure."""
    by_id = {p["id"]: p for p in found}
    code = {p["id"]: p["code"] for p in found}
    why: dict[int, str] = {}

    def free(i: int) -> bool:
        return not by_id[i].get("confirmed_by") and by_id[i]["code"] not in KEEP_LABEL

    def copies_follow() -> None:
        for c, o in copy_of.items():
            if c in code and o in code and code[c] != code[o] and free(c) and code[o] not in KEEP_LABEL:
                code[c], why[c] = code[o], "a copy has the label of its original"

    for i, c in complainants_papers([{**p, "code": code[p["id"]]} for p in found]).items():
        if free(i):
            code[i], why[i] = c, "it follows the complainant's own list of documents"
    copies_follow()
    for i, c in form_runs([{**p, "code": code[p["id"]]} for p in found]).items():
        code[i], why[i] = c, "the same printed form as the papers around it"
    copies_follow()
    return {i: (code[i], why[i]) for i in code if code[i] != by_id[i]["code"]}


def _relabel(conn: Connection, span_id: int, code: str, why: str) -> None:
    execute(conn, """UPDATE segment_span SET code = :c, note = left(coalesce(note || ' | ', '') || :n, 900) WHERE id = :i AND confirmed_by IS NULL""",
            {"i": span_id, "c": code, "n": why})


def run_case(conn: Connection, case_id: int) -> dict[str, Any]:
    """Link the copies of the case's papers afresh (a person's links are kept) and put the status board right."""
    from app.pipeline.s7_segments import suggest_statuses

    found = papers(conn, case_id)
    kept = {r["span_id"]: r for r in rows(conn, """SELECT pc.* FROM paper_copy pc JOIN segment_span s ON s.id = pc.span_id JOIN book b ON b.id = s.book_id
                                                   WHERE b.case_id = :c AND pc.confirmed_by IS NOT NULL""", {"c": case_id})}
    execute(conn, """DELETE FROM paper_copy pc USING segment_span s, book b WHERE s.id = pc.span_id AND b.id = s.book_id AND b.case_id = :c
                     AND pc.confirmed_by IS NULL""", {"c": case_id})
    copies, maybe = link([p for p in found if p["id"] not in kept])
    by_id = {p["id"]: p for p in found}
    for span_id, (orig, r, why) in copies.items():
        execute(conn, "INSERT INTO paper_copy (span_id, original_span_id, likeness, how) VALUES (:s, :o, :r, :w)",
                {"s": span_id, "o": orig, "r": round(r, 3), "w": why})
    relabelled = labels(found, {**{k: v[0] for k, v in copies.items()}, **{k: v["original_span_id"] for k, v in kept.items()}})
    for span_id, (code, why) in relabelled.items():
        _relabel(conn, span_id, code, f"{by_id[span_id]['code']} -> {code}: {why} (D-56)")
        by_id[span_id]["code"] = code
    keys = [f"paper_maybe_copy:{a}:{b}" for a, b, _r, _w in maybe]
    execute(conn, """DELETE FROM issue WHERE kind = 'paper_maybe_copy' AND case_id = :c AND status = 'open' AND NOT (dedupe_key = ANY(:k))""",
            {"c": case_id, "k": keys})                       # a question the papers no longer raise goes
    for a, b, r, why in maybe:
        o, p = by_id[a], by_id[b]
        raise_issue(conn, kind="paper_maybe_copy", case_id=case_id, book_id=p["book_id"], span_id=b, charge_sheet_id=p["charge_sheet_id"],
                    dedupe_key=f"paper_maybe_copy:{a}:{b}", details={"original_span_id": a, "likeness": round(r, 3)},
                    description=f"{p['file_name']} pp. {p['start_page']}-{p['end_page']} ({p['code']}) may be a copy of {o['file_name']} pp. "
                                f"{o['start_page']}-{o['end_page']}: {why}. Link it as a copy, or leave it as a paper of its own.")
    statuses = suggest_statuses(conn, case_id)
    return {"papers": len(found), "copies": len(copies), "kept_from_a_person": len(kept), "to_look_at": len(maybe), "relabelled": len(relabelled),
            "statuses": statuses}


def adjust_statuses(conn: Connection, case_id: int) -> int:
    """COPY_ONLY and NOT_REPEATED from the copies (see the module text). Only the machine's own PRESENT suggestions are
    changed, and a missing row is added only for a paper of the case itself. Returns how many rows changed."""
    changed = 0
    present = rows(conn, """
        SELECT st.id, st.charge_sheet_id, st.code FROM segment_status st JOIN charge_sheet cs ON cs.id = st.charge_sheet_id JOIN fir f ON f.id = cs.fir_id
        WHERE f.case_id = :c AND st.status = 'PRESENT' AND st.confirmed_by IS NULL AND st.suggested_by = 'rule:status_from_span'""", {"c": case_id})
    for st in present:
        spans = rows(conn, """
            SELECT s.id, s.book_id, s.start_page, s.end_page, o.charge_sheet_id AS orig_cs, ob.file_name AS orig_file, o.start_page AS orig_start, o.end_page AS orig_end
            FROM segment_span s LEFT JOIN paper_copy pc ON pc.span_id = s.id LEFT JOIN segment_span o ON o.id = pc.original_span_id
            LEFT JOIN book ob ON ob.id = o.book_id
            WHERE s.charge_sheet_id = :cs AND s.code = :code AND s.parent_span_id IS NULL""", {"cs": st["charge_sheet_id"], "code": st["code"]})
        if not spans or any(s["orig_cs"] is None or s["orig_cs"] == st["charge_sheet_id"] for s in spans):
            continue
        first = spans[0]
        label = (one(conn, "SELECT label FROM charge_sheet WHERE id = :i", {"i": first["orig_cs"]}) or {}).get("label")
        where = "; ".join(f"book {s['book_id']} pp {s['start_page']}-{s['end_page']}" for s in spans)
        changed += execute(conn, """UPDATE segment_status SET status = 'COPY_ONLY', other_charge_sheet_id = :o, suggested_by = 'rule:status_copy_only',
                                    note = :n WHERE id = :i""",
                           {"i": st["id"], "o": first["orig_cs"],
                            "n": f"only a copy of the paper filed with {label} ({first['orig_file']} pp {first['orig_start']}-{first['orig_end']}): {where}"})
    sheets = rows(conn, "SELECT charge_sheet_id, label, fir_id, ord FROM v_master_sheet WHERE case_id = :c AND counts ORDER BY fir_id, ord", {"c": case_id})
    for code in CASE_PAPERS:
        filed: dict[int, dict[str, Any]] = {}
        for sh in sheets:
            now = one(conn, "SELECT status FROM segment_status WHERE charge_sheet_id = :cs AND code = :c", {"cs": sh["charge_sheet_id"], "c": code})
            earlier = filed.get(sh["fir_id"])
            if now and now["status"] in ("PRESENT", "PARTIAL", "ERROR", "LATE"):
                filed.setdefault(sh["fir_id"], sh)
            elif now is None and earlier is not None:
                changed += execute(conn, """INSERT INTO segment_status (charge_sheet_id, code, status, other_charge_sheet_id, note, suggested_by)
                                            VALUES (:cs, :code, 'NOT_REPEATED', :o, :n, 'rule:status_not_repeated') ON CONFLICT (charge_sheet_id, code) DO NOTHING""",
                                   {"cs": sh["charge_sheet_id"], "code": code, "o": earlier["charge_sheet_id"],
                                    "n": f"not filed again: this charge sheet relies on the one filed with {earlier['label']}"})
    return changed


def run(conn: Connection, book_id: int) -> StageResult:
    book = get_book(conn, book_id)
    if book["kind"] != "chargesheet":
        return StageResult("paper_copies", {"skipped": "only a charge sheet file"})
    return StageResult("paper_copies", run_case(conn, book["case_id"]))
