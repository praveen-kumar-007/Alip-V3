"""Reading seizure and search panchnamas MEMO BY MEMO (user's decision of 1 December 2026, docs/DECISIONS.md D-25).

Before this module the seizure list was read span by span, and a span is a run of pages with one label. On the
first real charge sheet that cut one memo of twelve pages into three "memos", lost its number, and skipped the
articles written on a page labelled "search". 77 pieces were stored where the papers hold about 35 memos.

Here a memo is found from the PAPER, not from the labels:

  * a memo STARTS on a page whose first lines carry a memo heading with its number, in the forms the papers use:
        -: SEIZURE MEMO ( 2 ) :-        Office Seizure Panchnama ( 10 ) Dt. 15/05/2002
        ( Seizure Panchnama ) ( 4 )     SEARCH / SEIZURE PANCHNAMA (14)        PANCHNAMA (26) Date 12/6/2002
        SEIZURE PANCHNAMA No. PN-1
  * it RUNS over the pages that follow while a page is labelled as a panchnama, or says it continues, or carries the
    next article number; it ends at the next memo heading or at the first page that is something else;
  * a page of articles that stands apart (the typed copy has some sheets out of order) is joined to the memo whose
    numbering it continues, and the memo says so.

Inside a memo the ARTICLES are the numbered lines that are not fields of the memo form ("1) Police Station :- ...")
and not persons (the panch witnesses: "1) Rajendra More, age 48 ..."). Every article keeps the page it is on and
the words as written. Nothing is guessed: a memo whose number is not read says so, a gap in the numbering is
reported, and no line is dropped without being counted.

All functions here are pure (no database), and are tested on SYNTHETIC memos written in the layout of the real ones.
"""

from __future__ import annotations

import re
from difflib import SequenceMatcher
from typing import Any

from app.domain.text import ascii_digits, paper_text
from app.pipeline.common import lines_of

FAMILY = ("M22", "M23")            # search panchnama, seizure panchnama: the papers a memo is made of

_HEAD = re.compile(
    r"^\W*(?P<kind>(?:office\s+)?(?:(?:search|seizure)\s*/\s*)?(?:house\s+search\s+|search\s+|seizure\s+)?(?:memo|panchnama))\b"
    r"\W{0,8}(?:no\b\.?\W{0,4})?(?P<no>[0-9]{1,3})(?![0-9/.])", re.IGNORECASE)
# a number that is not plain digits ("No. PN-1"): the value must contain a digit
_HEAD_NAMED = re.compile(
    r"^\W*(?P<kind>(?:office\s+)?(?:(?:search|seizure)\s*/\s*)?(?:house\s+search\s+|search\s+|seizure\s+)?(?:memo|panchnama))\s*"
    r"(?:no\b\.?|number)\s*[.:\-]*\s*(?=[A-Za-z0-9/\-]*[0-9])(?P<no>[A-Za-z0-9][A-Za-z0-9/\-]{0,19})", re.IGNORECASE)
_CONTINUES = re.compile(r"^\W*(?:page\s*(?:no\.?)?\W{0,3}[0-9]{1,2}\b|\(?\s*continued\b|panchnama\s+continued|[-=–]\s*[0-9]{1,2}\s*[-=–]\W*$)", re.IGNORECASE)
_OTHER_PAPER = re.compile(r"details of the propert|description of paper|description of property", re.IGNORECASE)
_ARTICLE = re.compile(r"^\s*[\(\[]?\s*([0-9]{1,3})\s*(?:[\)\]]\s*|\.\s+)(\S.{2,})$")
_FORM_FIELD = re.compile(r"^[^:]{2,70}?:\s*[-–—]")                    # "Police Station :- Ganeshpeth, Nagpur."
_PERSON = re.compile(r"\bage[d]?\b\W{0,3}[0-9]{2}\b|\br/o\b|\boccupation\b|\bresid(?:ent|ing)\b", re.IGNORECASE)
# a HEADING over the list of panch witnesses ("Panchas :", "— Panchas —", "Names of the panchas : 1) ..."), not a sentence
# that merely begins with the word ("panchas, the following documents were found and seized.")
_PANCH_HEAD = re.compile(r"^\W*(?:names?\s+of\s+(?:the\s+)?panch\w*|panch(?:as|es)?|panch\s+witness(?:es)?)\W*(?::|$|[\(\[]?\s*1\s*[\)\]])", re.IGNORECASE)
# a numbered line that names a person and nothing else: "(1) Smt. Sandhya Chitale, Vice President", "(2) Shilpa Joglekar"
_NAME_LINE = re.compile(r"^(?i:shri|smt|sau|ku|kum|mr|mrs|ms|m/s)\b\.?\s|^[A-Z][a-z]+(?:\s+[A-Z][a-z.]+){1,3}\s*$")
# the field of the memo form that holds the articles: "7) Description of the seized property :- (1) Triplicate rent ..."
#   also "7) What was seized (description of :- 1) 1 Compaq ..." where the label itself is broken over two lines
_ARTICLES_FIELD = re.compile(r"description\s+of\b|what\s+was\s+seized|seized\s+(?:propert|articles?|documents?)", re.IGNORECASE)
_SIGNED = re.compile(r"^sd\s*/|^signature\b", re.IGNORECASE)        # "2) Sd/-": the second panch signing, not an article
# an article written with its value and no number, in a panchnama told as running text: "00 = 00 One fax message, ..."
_VALUE_LINE = re.compile(r"^\W*[0-9][0-9,]*\s*(?:\.|=)\s*00(?:\s*/-)?\s*[–—-]?\s*([A-Za-z0-9].{4,})$")
_CLOSING = re.compile(
    r"^\W*(?:the\s+(?:above|said|documents|articles)\b|above\s+|as\s+above|these\s+articles|in\s+witness|read\s+over|this\s+panchnama|"
    r"the\s+said\s+seizure|sd\s*/|signature|before\s+me|investigating\s+officer|police\s+(?:sub\s+)?inspector|dy\.?\s+superintendent)"
    r"|\b(?:ha(?:s|ve)\s+been|w(?:as|ere)|(?:is|are)\s+being)\s+seized\b|taken\s+into\s+possession|of\s+the\s+above\s+description"
    r"|description\s+(?:at\s+sr\b|in\s+column)|column\s+no\.?\s*[0-9]+\s+above|signature\s+of\s+(?:the\s+)?(?:panch|person)", re.IGNORECASE)
_SHEET_MARK = re.compile(r"^\W*(?:[0-9]{1,4}|\(\s*[0-9]{1,2}\s*\)\s*[0-9]{0,4}|[-=–]\s*[0-9]{1,2}\s*[-=–]|page\s*(?:no\.?)?\W{0,3}[0-9]{1,2}|\(?\s*continued\)?.{0,90})\W*$", re.IGNORECASE)
# The heading of a list of its own inside one memo: the articles each person produced, each list numbered from 1
# ("Likewise, description of the articles produced by Sr. No. 2, Shri Vikrant Kanyal :-"). It ends the article before it;
# on 5 December 2026 it was stored as the last words of that article.
_LIST_HEAD = re.compile(r"(?:^|\b)(?:likewise,?\s+)?(?:the\s+)?(?:description\s+of\s+(?:the\s+)?)?(?:articles?|documents?|property)\s+"
                        r"(?:produced|handed\s+over|found|seized)\s+(?:by|from|with)\b.{0,120}$", re.IGNORECASE)
# the officer's account of moving on, between two lists of one search ("Thereafter, on coming into the hall, there is a
# showcase ...", "Thereafter, to the east of the hall there is a bedroom, and on inspecting the cupboards ..."): it ends the
# article before it and heads the list that follows (before 5 December 2026 it was stored as the end of that article)
_NARRATIVE = re.compile(r"^\W*(?:thereafter|after\s+that|on\s+(?:searching|coming|going|entering|opening|inspecting)\b|then,)", re.IGNORECASE)
# a line that only gives a total, or begins with one: it ends the list ("1,20,000 = 00 Total price Rs. ...", "1,50,000.00")
_TOTAL = re.compile(r"^\W*(?:total\b|[0-9][0-9,]*\s*(?:=|\.)\s*00\s*(?:/-)?\s*(?:rs\.?)?\s*(?:total\b|\[.*\]\s*$|$))", re.IGNORECASE)
# An arrest / court-surrender form: its numbered fields (place of arrest, particulars of the accused, ...) are not
# articles. On 5 December 2026 two runs of such forms (file 1, pages 112-125 and 130-135) were read as two memos.
_ARREST_FORM = [re.compile(p, re.IGNORECASE) for p in (
    r"place\s+of\s+arrest", r"arrest\s*/\s*(?:court\s+)?surrender", r"particulars\s+of\s+the\s+accused", r"grounds\s+of\s+arrest",
    r"arrested\s+and\s+(?:forwarded|released)", r"injuries,?\s+cause\s+of\s+injuries", r"arrest\s+(?:/\s*court\s+surrender\s+)?form",
    # the second and third sheets of the same form (Form 3-B, 3-C): personal search, intimation, finger-prints, profile
    r"physical\s+search,?\s+conducted\s+on\s+the\s+person", r"wearing\s+apparels?\s+were\s+left", r"intimation\s+given\s+to",
    r"whether\s+finger-?\s*prints?\s+(?:were\s+)?taken", r"socio-?\s*economic\s+profile\s+of\s+the\s+accused", r"previously\s+escaped")]


# A panchnama with a heading and NO number, told in running text (the six Valsad files, 11 December 2026): "PANCHNAMA", the two
# panch witnesses in a numbered list or a table, then the story. Its numbered lines are the witnesses, never articles.
_BARE = re.compile(r"^\W*(?:(?:seizure|search|specimen\s+signatures?)\s+)?panch(?:n|an)am\w*\W*$", re.IGNORECASE)
_NOTHING_SEIZED = re.compile(
    r"\bno\s+(?:items?|documents?|articles?|materials?|things?|property|goods)\b[^.]{0,60}\b(?:was|were|been)\s+seized\b|\bnothing\s+(?:was|has\s+been)\s+seized\b"
    r"|\b(?:did|have|has|had)\s+not\s+seized?\b|\bno\s+seizure\b", re.IGNORECASE)
_SEIZED = re.compile(r"\bseized?\b|\bsealed\b|\btaken\s+into\s+(?:police\s+)?(?:custody|possession)\b", re.IGNORECASE)
# the words that introduce a list of what was seized ("the following articles were seized", "seized as under")
_SEIZED_LIST = re.compile(r"\bfollowing\b.{0,80}\b(?:seized|taken\s+into)\b|\bseized\b.{0,80}\b(?:following|as\s+under|as\s+below|described\s+below)\b", re.IGNORECASE)
# a person in the list of panch witnesses without the word "age": "Dharmesh Synthpanchal, 24, Mechanic, ..." and the row of a
# table: "Fatesinh Synthmorarbhai 56 Business Valsad, ..."
_PERSON_ROW = re.compile(r"^(?!(?:One|Two|Three|Four|Five|Six|Seven|Eight|Nine|Ten|File|Contract|Cheque|Letter)\b)(?:(?:[A-Z][A-Za-z.]+\s+){1,4}[A-Z][A-Za-z.]+\s*,\s*[1-9][0-9]\s*,\s*[A-Za-z]"
                         r"|(?:[A-Z][A-Za-z.]+\s+){2,5}[1-9][0-9]\s+(?i:business|service|job|trade|farmer|agricultur\w*|driver|auto|labou?r\w*|student|housewife|retired|mechanic|contractor)\b)")
_DATE_LINE = re.compile(r"^\W*dated?\b\s*[:.\-]?\s*[0-9]", re.IGNORECASE)


def is_person(words: str) -> bool:
    """Does this numbered line name a person (a panch witness, an accused) and no article? Pure."""
    return bool(_PERSON.search(words) or _PERSON_ROW.match(words) or _NAME_LINE.match(words))


def bare_panchnama(lines: list[str]) -> bool:
    """Does this page begin a panchnama that has a heading but no number? Pure."""
    return memo_heading(lines) is None and any(_BARE.match(ln) for ln in lines[:4])


def outcome(pages: list[tuple[int, str]]) -> str:
    """What a panchnama told in running text says was done: 'nothing' (it says nothing was seized), 'seized', or 'other' (a
    panchnama of a place, of an arrest). Pure."""
    told = " ".join(ln for _fp, text in pages for ln in page_lines(text))
    if _NOTHING_SEIZED.search(told):
        return "nothing"
    return "seized" if _SEIZED.search(told) else "other"


def told_articles(pages: list[tuple[int, str]]) -> dict[str, Any]:
    """The articles of a panchnama without a number. Only a list that the paper itself introduces as seized is read by these
    rules; what is told in running text is left to the model, and the memo says that no article was read. Pure."""
    lines = [(fp, ln) for fp, text in pages for ln in page_lines(text)]
    at = next((i for i, (_fp, ln) in enumerate(lines) if _SEIZED_LIST.search(ln) and not _article(ln)), None)
    if at is None:
        return {"items": [], "persons": 0, "form_fields": 0, "gaps": [], "repeated": []}
    after: dict[int, list[str]] = {}
    for fp, ln in lines[at + 1:]:
        if _DATE_LINE.match(ascii_digits(ln)):
            break                                                 # the date of the panchnama ends what it tells
        after.setdefault(fp, []).append(ln)
    return read_articles([(fp, "\n".join(ls)) for fp, ls in after.items()])


def _letters(pages: list[tuple[int, str]]) -> str:
    """The words of a memo without its page numbers, to see that one panchnama lies twice in a file."""
    lines = [ln for _fp, text in pages for ln in page_lines(text) if not re.match(r"^\W*page\s+[0-9]+\s+of\b", ln, re.IGNORECASE) and not _SHEET_MARK.match(ln)]
    return re.sub(r"[^a-z0-9]", "", " ".join(lines).lower())


def page_lines(text: str) -> list[str]:
    """The lines of a page as the paper reads: not the typed-copy banner, not the typist's bracketed notes."""
    return lines_of(paper_text(text))


def arrest_form(lines: list[str]) -> bool:
    """Is this page an arrest or court-surrender form (two or more of its fields among the first lines)? Pure."""
    head = lines[:25]
    return sum(1 for p in _ARREST_FORM if any(p.search(ln) for ln in head)) >= 2


def other_paper(lines: list[str]) -> bool:
    """Is this page another paper altogether: the property list of the charge-sheet form, the index, or an arrest form?"""
    return any(_OTHER_PAPER.search(ln) for ln in lines[:4]) or (arrest_form(lines) and memo_heading(lines) is None)


def memo_heading(lines: list[str], look: int = 8) -> dict[str, str] | None:
    """The memo heading among the first lines of a page: {'no', 'kind', 'line'}, or None. Pure."""
    for ln in lines[:look]:
        norm = ascii_digits(ln)
        m = _HEAD.match(norm) or _HEAD_NAMED.match(norm)
        if m and len(m.group("kind")) >= 4:
            kind = " ".join(w.capitalize() if w != "/" else w for w in re.sub(r"\s+", " ", m.group("kind")).replace("/", " / ").split())
            return {"no": m.group("no"), "kind": kind, "line": ln.strip()}
    return None


def _article(line: str) -> tuple[int, str] | None:
    m = _ARTICLE.match(ascii_digits(line))
    if not m or not re.search(r"[A-Za-zऀ-෿]{2}", m.group(2)):
        return None                                               # "2. ............": a blank of a form, not an article
    return int(m.group(1)), m.group(2).strip()


def read_articles(pages: list[tuple[int, str]], any_start: bool = False) -> dict[str, Any]:
    """The articles of ONE memo, in the order written, over all its pages. Pure.

    any_start: the pages are a continuation, so the first article may carry any number. Otherwise a list begins at
    1 or 2: "505. The office is of 20 x 15 feet." at the start of a line is a room number, not article 505.

    Returns {'items': [{'no', 'description', 'page', 'line', 'sub_list'}], 'persons': n, 'form_fields': n,
             'gaps': [missing numbers of the first list], 'repeated': [numbers written twice in one list]}.
    A numbered line counts as an article when it is not a field of the memo form, not a person, and its number
    carries the list on (the next number, a small jump which is then reported as a gap, or 1: a new list inside
    the same memo, as where the articles of each person are listed apart)."""
    items: list[dict[str, Any]] = []
    persons = fields = 0
    in_panch = False
    open_item = False              # may the next unnumbered line continue the last article?
    last, sub = 0, 0
    heading: str | None = None     # the heading of the list the next articles belong to ("articles produced by ...")
    fresh = False                  # was that heading written after the last article (so it heads the next list)?

    def list_head(text: str) -> tuple[str, str | None]:
        """(the words before a list heading, the heading) of one line; the heading None when there is none."""
        m = _LIST_HEAD.search(text)
        if not m:
            return text, None
        head = re.sub(r"^(?:likewise,?\s+)?(?:the\s+)?(?:description\s+of\s+(?:the\s+)?)?", "", m.group(0).strip(), flags=re.IGNORECASE)
        return text[:m.start()].rstrip(" ,;"), head.rstrip(" :-–—").strip()

    for fp, text in pages:
        for ln in page_lines(text):
            got = _article(ln)
            if got is None:
                if _PANCH_HEAD.match(ln):
                    in_panch, open_item = True, False
                    continue
                in_panch = False
                if _SHEET_MARK.match(ln):
                    continue                                      # a sheet number or "Page No. - 2": neither ends nor continues an article
                before, new_head = list_head(ln)
                if new_head:
                    if open_item and items and before.strip():
                        items[-1]["description"] = f"{items[-1]['description']} {before.strip()}"[:4000]
                    heading, open_item, fresh = new_head, False, True
                    continue
                if items and _NARRATIVE.match(ln):
                    words_ = ln.strip()
                    heading, open_item, fresh = (words_[:150] + ("…" if len(words_) > 150 else "")), False, True
                    continue
                if _TOTAL.match(ascii_digits(ln)):
                    open_item = False                             # the total of the list: neither an article nor part of one
                    continue
                if _CLOSING.search(ln) or memo_heading([ln], 1):
                    open_item = False
                elif open_item and items:
                    items[-1]["description"] = f"{items[-1]['description']} {ln.strip()}"[:4000]
                continue
            no, words = got
            words, head_after = list_head(words)                 # "... price Rs. Likewise, description of the articles produced by ..."
            if _FORM_FIELD.match(words):
                fields += 1
                open_item = False
                label, _, value = words.partition(":")
                value = value.lstrip(" -–—").strip()
                if _ARTICLES_FIELD.search(label) and len(value) > 2:
                    # the first (or the only) article is written in the field itself, with or without its number
                    lead = re.match(r"^[\(\[]?\s*([0-9]{1,3})\s*[\)\]]\s*(\S.+)$", ascii_digits(value))
                    numbered = lead is not None and int(lead.group(1)) == 1
                    items.append({"no": "1", "description": lead.group(2).strip() if lead is not None and numbered else value, "page": fp,
                                  "line": ln, "sub_list": sub, "numbered": numbered, "list_heading": heading})
                    last, open_item = 1, True
                continue
            if in_panch or is_person(words) or _SIGNED.match(words):
                persons += 1
                open_item = False
                continue
            if not items and not any_start and no > 2:
                continue                                          # a list does not begin at 505
            if items and not (no == last + 1 or no == 1 or last < no <= last + 3):
                # a number that does not carry the list on ("2603, ..." broken at a line's start): words of the article before it
                if open_item:
                    items[-1]["description"] = f"{items[-1]['description']} {ln.strip()}"[:4000]
                continue
            if items and no == 1 and last >= 1:
                sub += 1
                if not fresh:
                    heading = None                                # a new list with no heading of its own does not take the last one's
            items.append({"no": str(no), "description": words, "page": fp, "line": ln, "sub_list": sub, "numbered": True, "list_heading": heading})
            last, open_item, fresh = no, True, False
            if head_after:
                heading, open_item, fresh = head_after, False, True
    if not items:
        # No numbered article anywhere: a panchnama told as running text lists what was taken on lines of their own,
        # each with its value in front. These are taken as its articles, marked as not numbered.
        for fp, text in pages:
            for ln in page_lines(text):
                if _VALUE_LINE.match(ascii_digits(ln)) and not _CLOSING.search(ln):
                    items.append({"no": str(len(items) + 1), "description": ln.strip(), "page": fp, "line": ln, "sub_list": 0, "numbered": False})
    first = [int(i["no"]) for i in items if i["sub_list"] == 0 and i.get("numbered", True)]
    gaps = [n for n in range(first[0], first[-1] + 1) if n not in set(first)] if first else []
    seen: dict[tuple[int, str], int] = {}
    for i in items:
        seen[(i["sub_list"], i["no"])] = seen.get((i["sub_list"], i["no"]), 0) + 1
    return {"items": items, "persons": persons, "form_fields": fields, "gaps": gaps,
            "repeated": sorted({no for (_, no), n in seen.items() if n > 1}, key=int)}


def _first_article_no(text: str) -> int | None:
    found = read_articles([(0, text)], any_start=True)["items"]
    return int(found[0]["no"]) if found else None


def group_memos(pages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The memos of one file. `pages` in file order: {'fp', 'text', 'family' (labelled M22 / M23), 'skip' (an index page),
    'panchnama' (labelled M22 / M23 / M24), 'span' (the label it stands under)}.

    A panchnama with a heading and no number is one memo too, marked 'told', with its 'outcome' (seized / nothing / other), its
    'date_line', and 'copy_of' when the same panchnama stands earlier in the file.

    Returns memos in the order found: {'no', 'kind', 'line', 'pages': [...], 'joined': [...], 'articles': {...}}. Pure."""
    memos: list[dict[str, Any]] = []
    orphans: list[list[dict[str, Any]]] = []
    cur: dict[str, Any] | None = None
    told: list[dict[str, Any]] = []
    prev_fp: int | None = None
    for pg in pages:
        lines = page_lines(pg["text"])
        other = pg.get("skip") or other_paper(lines)
        head = None if other else memo_heading(lines)
        adjacent = cur is not None and prev_fp is not None and pg["fp"] == prev_fp + 1
        prev_fp = pg["fp"]
        if told and told[-1]["open"]:
            # the pages of one panchnama without a number: those of its own label
            if pg["fp"] == told[-1]["pages"][-1]["fp"] + 1 and pg.get("span") is not None and pg["span"] == told[-1]["pages"][0].get("span") and not other and not head \
                    and not bare_panchnama(lines):
                told[-1]["pages"].append(pg)
                continue
            told[-1]["open"] = False
        if not head and not other and pg.get("panchnama") and bare_panchnama(lines):
            cur = None
            told.append({"no": None, "kind": "Panchnama", "line": next(ln for ln in lines if _BARE.match(ln)).strip(), "pages": [pg], "joined": [], "open": True, "told": True})
            continue
        if head and (cur is None or head["no"] != cur["no"] or not adjacent):
            cur = {**head, "pages": [pg], "joined": []}
            memos.append(cur)
            continue
        if cur is not None and adjacent and not other:
            last = cur.get("_last")
            if last is None:
                found = read_articles([(p["fp"], p["text"]) for p in cur["pages"]])["items"]
                last = int(found[-1]["no"]) if found else 0
            first_no = _first_article_no(pg["text"])
            carries_on = first_no is not None and last and first_no == last + 1
            if head or pg.get("family") or carries_on or any(_CONTINUES.match(ln) for ln in lines[:4]):
                cur["pages"].append(pg)
                cur.pop("_last", None)
                continue
        cur = None
        if pg.get("family") and not other and _first_article_no(pg["text"]) is not None:
            if orphans and orphans[-1][-1]["fp"] == pg["fp"] - 1:
                orphans[-1].append(pg)
            else:
                orphans.append([pg])
    for m in memos:
        m["articles"] = read_articles([(p["fp"], p["text"]) for p in m["pages"]])
    # a run of article pages with no heading: joined to the memo whose numbering it carries on (the nearest one before it)
    left: list[list[dict[str, Any]]] = []
    for run in orphans:
        first_no = _first_article_no(run[0]["text"])
        fits = [m for m in memos if m["pages"][0]["fp"] < run[0]["fp"] and m["articles"]["items"]
                and first_no == int(m["articles"]["items"][-1]["no"]) + 1 and first_no > 1]
        if fits:
            memo = max(fits, key=lambda m: m["pages"][0]["fp"])
            memo["joined"] += run
            memo["articles"] = read_articles([(p["fp"], p["text"]) for p in memo["pages"] + memo["joined"]])
        else:
            left.append(run)
    for run in left:                                              # articles under no memo heading: kept, as a memo without a number
        memos.append({"no": None, "kind": "Panchnama", "line": page_lines(run[0]["text"])[0] if page_lines(run[0]["text"]) else "",
                      "pages": run, "joined": [], "articles": read_articles([(p["fp"], p["text"]) for p in run], any_start=True)})
    earlier: list[tuple[str, int]] = []
    for m in told:
        of = [(p["fp"], p["text"]) for p in m["pages"]]
        m.pop("open")
        m["articles"], m["outcome"] = told_articles(of), outcome(of)
        m["date_line"] = next((ln for _fp, text in reversed(of) for ln in reversed(page_lines(text)) if _DATE_LINE.match(ascii_digits(ln))), None)
        words = _letters(of)
        m["copy_of"] = next((fp for w, fp in earlier if SequenceMatcher(None, w, words, autojunk=False).ratio() >= 0.95), None)
        earlier.append((words, m["pages"][0]["fp"]))
        memos.append(m)
    for m in memos:
        m.pop("_last", None)
    return sorted(memos, key=lambda m: m["pages"][0]["fp"])
