"""Stage 'supplied_papers': an additional-documents file (a supplementary book) divided into its PAPERS, by rules only
(decision D-39, 6 December 2026). No page is read again and no model is called: the stage works on the stored page text.

Why. The user uploaded the police's additional documents (M33) as one file of 2,450 pages. Labelled page by page, 1,442
of its pages were called X01 ("other papers") and the rest cut into 412 small M33 pieces, so one register of 394 pages
became dozens of "items" and the tally could match almost nothing. But EVERY page of such a file is part of the police
handover (D-20, D-29): the question is only where one paper ends and the next begins. The pages say so themselves:

  divider     a page with only a short title, put in front of a paper ("HTL Physical Securities Ledger")
  source      "[Source page 1 of 69]" / "[Scan page 1 of 23]": the first page of a scanned bundle
  mark        an article mark written on the paper: "ART-BB-10", "Exh. 1813 (Article F1)"
  cover       "[Cover of the minute book ...]", "[Front cover of ...]", "Label pasted on the cover ..."
  restart     the paper's own page numbers start again at 1 ("1.", "(1)", printed page 1) after numbered pages
  header      the running header changes completely after two pages that shared one (another company's accounts)

A divider, cover or mark that follows the start of a paper before any of its content belongs to that same paper (a
title page, then the cover, then page 1). Pages that close a paper never start one: the seizure endorsement on the back
of a sheet, the handwritten label sheet in Marathi, a back cover, "Continuation of ...".

Anything a person labelled or confirmed is kept as it is, and a paper never runs across it. A blank page (X02) or an
exact duplicate (X03) labelled by the machine INSIDE a paper (the blank back of a sheet, a page scanned twice) is part of
that paper: its own label is taken away (the duplicate stays linked in page_duplicate); at a paper's edge it keeps its
label and the paper ends before it. Every other page becomes part of exactly one M33 paper; each paper's span says which sign started it (rule, page, words) and gives
its title, which the supplied-items stage uses as the item's description.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import Connection
from sqlalchemy.exc import DBAPIError

from app.db.session import execute, one, rows
from app.domain.text import paper_text
from app.pipeline.common import StageResult, get_book, page_texts

KEEP_CODES = ("X02", "X03")                       # blank and duplicate pages keep their own label
REPLACED_CODES = ("M33", "X01", "X04", "X05", "X06", "X99")

_SOURCE = re.compile(r"\[?\s*(?:source|scan)\s+page\s+(\d+)\s+of\s+(\d+)\s*\]?", re.IGNORECASE)
_MARK = re.compile(r"\bART[-. ]?[A-Z]{1,3}[-. ]?\d{1,3}(?:[-/]\d{1,3})*\b|\(?\bArticle\s+[A-Z]{1,3}\s?-?\s?\d{1,3}\b\)?|\bExh\.?\s*\d{1,5}\b")
_COVER = re.compile(r"^\W*(?:\[\s*)?(?:(?:front|inside)\s+cover|cover\s+of|cover\s+page|spine|(?:pink|white|paper)?\s*label\s+(?:pasted|stuck|on\s+the))",
                    re.IGNORECASE)
_CLOSING = re.compile(r"seizure\s+endorsement|handwriting\s+in\s+marathi|handwritten\s+sheet\s*[-–—]\s*the\s+text\s+below|back\s+of\s+(?:a|the)\s+sheet|"
                      r"back\s+cover|continuation\s+of\s+the|^\W*\[?\s*continued", re.IGNORECASE)
_NUMBERED = re.compile(r"^\W{0,3}(?:\(?(\d{1,3})[.)]\s|page\s*(?:no\.?)?\s*:?\s*(\d{1,3})\b|(\d{1,3})\s+[A-Z])", re.IGNORECASE)
_BRACKETS = re.compile(r"\[[^\[\]]{0,400}\]")
_WORD = re.compile(r"[A-Za-z]{3,}")


@dataclass
class PageView:
    file_page: int
    text: str
    printed: int | None = None
    filler: bool = False                 # a blank or duplicate page labelled by the machine: never starts a paper


@dataclass
class Paper:
    start: int
    end: int
    rule: str
    evidence: str
    title: str = ""
    mark: str | None = None
    pages: list[int] = field(default_factory=list)


def clean(text: str) -> str:
    """The page's own words: the source banner and every bracketed note of the typist taken out. Pure."""
    return re.sub(r"\s+", " ", _BRACKETS.sub(" ", _SOURCE.sub(" ", paper_text(text or "")))).strip()


def header_key(text: str) -> frozenset[str]:
    """The first six words of a page (letters only, upper case), its leading page number skipped: the running header."""
    words = [w.upper() for w in _WORD.findall(clean(text)[:200])]
    return frozenset(words[:6])


def _jaccard(a: frozenset[str], b: frozenset[str]) -> float:
    return len(a & b) / len(a | b) if a and b else 0.0


_CONTINUES = re.compile(r"^\W{0,3}(?:\(?continued\)?|resolved\s+further|further\s+resolved|and\b|or\b|of\b|the\s+chairman|it\s+was)",
                        re.IGNORECASE)


def continues(text: str) -> bool:
    """A page that begins in the middle of what the page before was saying (a small letter, "(continued)", "RESOLVED
    FURTHER THAT", "and ..."): it never starts a paper by a change of header. Pure."""
    own = clean(text)
    return bool(own) and (own[0].islower() or bool(_CONTINUES.match(own)))


_CLAUSE = re.compile(r"\b\d{1,3}\.\s*(?:\([a-z]\)|[A-Z][a-z])")
_RUNS_ON = re.compile(r"^[^()]{0,40}\)|^\W*\w+\s*,\s+[a-z]")
_COLUMNS = re.compile(r"^\W*date\b", re.IGNORECASE)


def title_kind(text: str) -> str | None:
    """The kind of paper a page names in its FIRST words ("Letter dated ...", "Original Cheque No. ...", "Board Resolution
    No. 4"): such a page is the first page of a paper of that kind. None when the page does not begin so. Pure."""
    from app.domain.text import norm_for_compare
    from app.pipeline.s7_segments import classify_item_kind

    first = clean(text)[:120]
    if not first:
        return None
    # not a heading: a numbered clause ("182. (a) A document", "11. The Company"), a sentence running on from the page
    # before ("Audited Statement of Accounts) the proxy"), the column headings of a statement ("Date Chq No. Particulars")
    if _CLAUSE.search(first[:60]) or _RUNS_ON.match(first) or _COLUMNS.match(first):
        return None
    kind, word = classify_item_kind(first)
    if word is None:
        return None
    norm = re.sub(r"^(?:(?:original|xerox|photo\s*copy|copy|certified|true|attested)\s+(?:of\s+)?(?:the\s+)?)+", "", norm_for_compare(first))
    at = norm.find(norm_for_compare(word))
    lead = norm[:at].split() if at >= 0 else ["x"] * 9
    # the word begins the page, or follows at most two plain words ("Board Resolution", "Bank Balance Certificate");
    # never a number ("4.11. The share register" is a clause, not a register)
    return kind if at >= 0 and len(lead) <= 2 and all(t.isalpha() for t in lead) else None


def is_divider(text: str) -> bool:
    """A title page: a few words only, letters, no sentence."""
    own = clean(text)
    words = own.split()
    return (1 <= len(words) <= 7 and len(own) <= 70 and bool(_WORD.search(own)) and not own[:1].isdigit()
            and not own.endswith((".", ",", ";", ":")) and ":" not in own)


def page_number(view: PageView) -> int | None:
    if view.printed:
        return view.printed
    m = _NUMBERED.match(clean(view.text))
    if not m:
        return None
    n = int(next(g for g in m.groups() if g))
    return n if 1 <= n <= 999 else None


def kind_of_page(text: str) -> str:
    """'closing' | 'cover' | 'divider' | 'content' (what a page is to the division). Pure."""
    raw = (text or "").strip()
    if _CLOSING.search(raw[:400]):
        return "closing"
    if _COVER.search(_SOURCE.sub(" ", raw)[:200]):
        return "cover"
    if is_divider(raw):
        return "divider"
    return "content"


def title_of(views: list[PageView]) -> str:
    """The paper's title: a divider's words, else the first line of its first page with words of its own."""
    for v in views[:3]:
        if kind_of_page(v.text) == "divider":
            return clean(v.text)[:160]
    for v in views[:4]:
        own = clean(v.text)
        if own and kind_of_page(v.text) in ("content", "cover"):
            return own[:160]
    return clean(views[0].text)[:160] if views else ""


def divide(views: list[PageView]) -> list[Paper]:
    """The papers of a run of pages, in order. Every page is in exactly one paper. Pure."""
    papers: list[Paper] = []
    has_content = False                  # the paper being built has a page of content already
    numbered_at: int | None = None       # the last own page number seen in the current paper
    keys: list[frozenset[str]] = []      # running headers of the current paper's content pages
    cur_kind: str | None = None          # the kind of paper the current paper's first page named
    prev_fp: int | None = None
    prev_src: tuple[int, int] | None = None   # (k, n) of the last "Source page k of n" seen
    for v in views:
        kind = "filler" if v.filler else kind_of_page(v.text)
        top = (v.text or "")[:300]
        src = _SOURCE.search(top)
        mark = _MARK.search(top)
        num = page_number(v) if kind == "content" else None
        key = header_key(v.text) if kind == "content" else frozenset()
        here = (int(src.group(1)), int(src.group(2))) if src else None
        # inside one scanned bundle ("Source page k of n" following "k-1 of n") a change of heading is a new entry of the same
        # register or minute book, not a new paper: only a mark, a cover, a divider or a new bundle starts one there
        in_bundle = here is not None and prev_src is not None and here[1] == prev_src[1] and here[0] == prev_src[0] + 1
        start: tuple[str, str] | None = None
        if not papers or (prev_fp is not None and v.file_page != prev_fp + 1):
            start = ("first page" if not papers else "after a gap", clean(v.text)[:120])
        elif kind in ("closing", "filler"):
            start = None
        elif mark and has_content:
            start = ("mark", mark.group(0))
        elif src and src.group(1) == "1" and has_content:
            start = ("source", src.group(0).strip("[] "))
        elif kind == "cover" and has_content:
            start = ("cover", clean(v.text)[:120])
        elif kind == "divider" and has_content:
            start = ("divider", clean(v.text)[:120])
        elif (kind == "content" and has_content and not in_bundle and not continues(v.text) and (named := title_kind(v.text))
              and named != cur_kind and not (keys and _jaccard(key, keys[-1]) >= 0.5)):
            start = ("title", f"{named}: {clean(v.text)[:110]}")
        elif kind == "content" and num == 1 and numbered_at is not None and numbered_at >= 2 and has_content:
            start = ("restart", clean(v.text)[:120])
        elif (kind == "content" and not in_bundle and len(keys) >= 2 and key and not continues(v.text) and _jaccard(keys[-1], keys[-2]) >= 0.5
              and _jaccard(key, keys[-1]) == 0 and _jaccard(key, keys[-2]) == 0 and num in (None, 1)):
            start = ("header", clean(v.text)[:120])
        if start is not None:
            papers.append(Paper(start=v.file_page, end=v.file_page, rule=start[0], evidence=start[1]))
            has_content, numbered_at, keys, cur_kind = False, None, [], None
        paper = papers[-1]
        paper.end = v.file_page
        paper.pages.append(v.file_page)
        if mark and paper.mark is None:
            paper.mark = mark.group(0)
        if kind == "content":
            if not has_content:
                cur_kind = title_kind(v.text)
            has_content = True
            if num is not None:
                numbered_at = num
            if key:
                keys.append(key)
        prev_fp = v.file_page
        if here is not None:
            prev_src = here
    by_page = {v.file_page: v for v in views}
    for p in papers:                     # a blank or duplicate page at the edge of a paper keeps its own label
        while len(p.pages) > 1 and by_page[p.pages[-1]].filler:
            p.pages.pop()
        while len(p.pages) > 1 and by_page[p.pages[0]].filler:
            p.pages.pop(0)
        p.start, p.end = p.pages[0], p.pages[-1]
    papers = [p for p in papers if not (len(p.pages) == 1 and by_page[p.pages[0]].filler)]
    for p in papers:
        p.title = title_of([by_page[fp] for fp in p.pages if not by_page[fp].filler])
        if p.mark and p.mark not in p.title:
            p.title = f"{p.mark} · {p.title}"[:180]
    return papers


# --------------------------------------------------------------------------- the stage
def _remove_span(conn: Connection, span_id: int) -> bool:
    """Takes away one machine span of the file and what was made from it by machine. False when a person's work rests on it."""
    try:
        with conn.begin_nested():
            for item in rows(conn, "SELECT id, confirmed_by, created_by FROM handover_item WHERE span_id = :s", {"s": span_id}):
                if item["confirmed_by"] or not (item["created_by"] or "").startswith("rule:"):
                    raise DBAPIError("kept", {}, Exception("a person's item"))
                if one(conn, "SELECT 1 AS x FROM tally WHERE handover_item_id = :i AND confirmed_by IS NOT NULL", {"i": item["id"]}):
                    raise DBAPIError("kept", {}, Exception("a person's tally"))
                execute(conn, "DELETE FROM tally_reference WHERE handover_item_id = :i", {"i": item["id"]})
                execute(conn, "DELETE FROM tally WHERE handover_item_id = :i AND seized_item_id IS NULL", {"i": item["id"]})
                execute(conn, "UPDATE tally SET handover_item_id = NULL WHERE handover_item_id = :i", {"i": item["id"]})
                execute(conn, "DELETE FROM doc_identifier WHERE handover_item_id = :i", {"i": item["id"]})
                execute(conn, "DELETE FROM item_physical WHERE handover_item_id = :i", {"i": item["id"]})
                execute(conn, "DELETE FROM handover_item WHERE id = :i", {"i": item["id"]})
            execute(conn, "UPDATE issue SET span_id = NULL WHERE span_id = :s", {"s": span_id})
            execute(conn, "UPDATE chunk SET span_id = NULL WHERE span_id = :s", {"s": span_id})
            execute(conn, "DELETE FROM segment_span WHERE id = :s", {"s": span_id})
        return True
    except DBAPIError:
        return False


def run(conn: Connection, book_id: int) -> StageResult:
    book = get_book(conn, book_id)
    if book["kind"] != "supplementary":
        return StageResult("supplied_papers", {"skipped": "only a file of additional documents is divided this way"})
    spans = rows(conn, """SELECT s.id, s.code, s.start_page, s.end_page, s.confirmed_by, s.suggested_by,
                                 EXISTS (SELECT 1 FROM segment_span c WHERE c.parent_span_id = s.id) AS has_children
                          FROM segment_span s WHERE s.book_id = :b AND s.parent_span_id IS NULL ORDER BY s.start_page""", {"b": book_id})

    def machine(s: dict[str, Any]) -> bool:
        return not s["confirmed_by"] and not s["has_children"] and (s["suggested_by"] or "").startswith(("rule:", "llm:"))

    fixed_pages: set[int] = set()                 # a person's labels (and what could not be taken away): papers stop at them
    filler: dict[int, int] = {}                   # page -> the machine's X02 / X03 span on it
    removed = kept_spans = 0
    for s in spans:
        if s["code"] in KEEP_CODES and machine(s) and s["start_page"] == s["end_page"]:
            filler[s["start_page"]] = s["id"]
            continue
        if s["code"] in REPLACED_CODES and machine(s) and _remove_span(conn, s["id"]):
            removed += 1
            continue
        kept_spans += 1
        fixed_pages.update(range(s["start_page"], s["end_page"] + 1))
    texts = page_texts(conn, book_id)
    views = [PageView(fp, texts[fp]["text"] or "", texts[fp].get("printed_page"), fp in filler)
             for fp in sorted(texts) if fp not in fixed_pages]
    papers = divide(views)
    absorbed = 0
    for p in papers:
        for fp in range(p.start, p.end + 1):
            if fp in filler and _remove_span(conn, filler[fp]):
                absorbed += 1
    by_rule: dict[str, int] = {}
    for p in papers:
        by_rule[p.rule] = by_rule.get(p.rule, 0) + 1
        execute(conn, """INSERT INTO segment_span (charge_sheet_id, book_id, code, start_page, end_page, suggested_by, rule_name,
                                                  evidence_page, evidence_text, score, note)
                         VALUES (NULL, :b, 'M33', :s, :e, 'rule:supplied_papers', 'supplied_papers', :ep, :title, 0.8, :note)""",
                {"b": book_id, "s": p.start, "e": p.end, "ep": p.start, "title": (p.title or "")[:500] or None,
                 "note": f"starts at a {p.rule}: {p.evidence}"[:500]})
    return StageResult("supplied_papers", {"pages_divided": len(views), "papers": len(papers), "papers_by_starting_sign": by_rule,
                                           "machine_labels_replaced": removed, "blank_or_duplicate_pages_inside_a_paper": absorbed,
                                           "labels_kept": kept_spans, "papers_with_an_article_mark": sum(1 for p in papers if p.mark)})
