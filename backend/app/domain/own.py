"""What a paper IS, and what it bears ITSELF, as against what is only written in it (decision D-30, 2 December 2026).

Why: until 2 December 2026 a supplied paper was given every number written anywhere in its text. A bank's letter that
says "you have deposited Cheque No. 923694" then carried cheque 923694, a fund-flow chart carried every cheque it
lists, and the tally showed those papers as the cheque. The user's rule: an article is tallied only against THE
DOCUMENT ITSELF. A place where its number is written (a statement, a chart, a letter) is not that document.

So a number is a paper's OWN only when the paper is the thing the number names:

    a cheque number            on a paper that is a cheque
    a contract-note number     on a paper that is a contract note
    an account / book number   on a statement of account, pass book or register
    a resolution number        on a resolution or a minute book
    a serial number            on a physical object
    a reference / bill / D.D.  on the paper's own head (before "Dear Sir" / "Sub:"), for a letter or an unnamed paper

and a page that carries more than a few numbers of its sort is a LIST of them (a statement of cheques, a chart, a
ledger): it bears none of them itself.

What the paper is, is read from its title (its first lines), not from words deeper in it. The shapes were taken from
real pages of the first charge sheet, read through the ALIP v2 record on 2 December 2026:
    a seizure memo line    "(6) Paid cheque No. 695102 dt. 16.3.01 in the name of the Home Trade company, for the
                           amount of 15,14,80,000/-."                       (Nagpur Chargesheet 1.pdf, p. 233)
    a bank's letter        "You have deposited Cheque No. 923694 for Rs. 3,81,10,460.27 ... on 8.1.2002."
                                                                            (Nagpur Chargesheet 1.pdf, p. 254)
    a deal confirmation    "FACE VALUE : 15,00,00,000.00 ... PRINCIPAL AMOUNT : 16,19,70,000.00
                           ACCRUED INTEREST : 39,52,500.00 SETTLEMENT AMOUNT : 16,59,22,500.00"
                                                                            (Nagpur Chargesheet 1.pdf, p. 98)
No text of a real page is stored here; the tests use SYNTHETIC lines of the same shapes.

Pure functions, no database.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

from app.domain.identifiers import find_identifiers
from app.domain.text import ascii_digits, paper_text
from app.domain.values import find_dates, find_money

Classifier = Callable[[str], tuple[str, str | None]]

# Which sort of number names a thing of each kind. A kind not listed here (a letter, an unnamed paper) is named only
# by a reference, bill or D.D. number written in its own head.
OWN_ID_KINDS: dict[str, frozenset[str]] = {
    "cheque": frozenset({"cheque"}), "contract_note": frozenset({"contract_note"}),
    "bank_statement": frozenset({"account"}), "register": frozenset({"account"}),
    "resolution": frozenset({"resolution"}), "minute_book": frozenset({"resolution"}),
    "object": frozenset({"serial"}), "vehicle": frozenset({"serial"}),
}
HEAD_ONLY = frozenset({"other"})
MAX_OWN_NUMBERS = 3            # more numbers of one sort on one page: the page lists them, it is none of them
MAX_OWN_DATES = 6              # more dates than this on a page: a table of dates, not the date the paper bears
MAX_OWN_AMOUNTS = 8
HEAD_LINES = 15

_LETTER_LINE = re.compile(r"^\s*(?:dear\s+(?:sirs?|madam|shri|mr|ms)\b|respected\s+sir|sub(?:ject)?\s*[.:\-]|ref(?:erence)?\s*[.:\-]|re\s*[:\-]"
                          r"|yours\s+(?:faithfully|sincerely|truly)|to\s*,?\s*$)", re.IGNORECASE)
_NOT_A_TITLE = re.compile(r"^\s*(?:sub(?:ject)?\s*[.:\-]|ref(?:erence)?\s*[.:\-]|re\s*[:\-]|dear\s|to\s*,?\s*$|[0-9\W]+$)", re.IGNORECASE)
_COLUMN_WORD = re.compile(r"\b(date|amount|particulars|balance|debit|credit|remarks|a/c|sr|limit|rate|name)\b")
_TITLE_ID_KINDS = ("cheque", "contract_note", "resolution")
_COMPATIBLE = [frozenset({"letter", "covering_letter"})]

# Values a contract note, a deal confirmation or a cheque states under a label. Longer labels first: "accrued interest"
# is read before "interest", and a label already inside a longer one is not read twice.
FIELD_LABELS = ("settlement amount", "principal amount", "accrued interest", "total consideration", "interest days", "settlement date",
                "contract date", "trade date", "value date", "face value", "net amount", "scrip name", "brokerage", "interest", "rate")
_PERCENT = re.compile(r"(?<![0-9.])([0-9]{1,2}(?:\.[0-9]{1,3})?)\s?%")
_WORD = re.compile(r"[A-Za-z][A-Za-z'’]{3,}")
# Words that are in almost every paper of a bank case: sharing one of them says nothing about which paper it is.
_COMMON = frozenset("""
    bank banks limited company companies private mumbai bombay nagpur pune calcutta kolkata delhi india indian branch office head district
    central state maharashtra cooperative operative sahakari society letter letters cheque cheques xerox copy copies original dated date
    statement statements account accounts regarding received given paid name names amount amounts page pages contract contracts note notes
    purchase purchased sale sold securities security transaction transactions certificate certificates signature signatures signed sheet
    sheets file files book books register document documents paper papers number numbers stating respect above said from with that this
    their there have been were which shri smt messrs road street floor near opposite fort main ruikar gandhi sagar manager director
    directors chairman officer police station crime seized seizure memo panchnama article articles total rupees only crore crores lakh
    lakhs lacs year month report reports list details particulars enclosed herewith subject reference dear thanking yours faithfully
    authorised authorized signatory board meeting resolution minute minutes typed translation english marathi hindi gujarati annexure
    govt government chief general hon'ble honble value entry camp sanction sanctioned january february march april june july august
    september october november december physical
""".split())  # noqa: SIM905  (a word list a lawyer can read and add to)


def lines(text: str) -> list[str]:
    """The non-empty lines of a page as the PAPER reads (typed-copy banner and typist's notes taken out), each cut to
    a safe length for pattern matching."""
    out = []
    for ln in paper_text(text).splitlines():
        ln = re.sub(r"[ \t ]{4,}", "   ", ln).strip()[:1000]
        if ln:
            out.append(ln)
    return out


def own_id_kinds(kind: str) -> frozenset[str]:
    """The sorts of number that name a thing of this kind."""
    return OWN_ID_KINDS.get(kind, HEAD_ONLY)


def compatible(a: str, b: str) -> bool:
    """May a thing listed as kind `a` be a paper of kind `b`? The same kind; or one side does not say (other);
    or two names of one kind of paper (a letter and a covering letter)."""
    return a == b or "other" in (a, b) or any(a in g and b in g for g in _COMPATIBLE)


def is_letter(page_lines: list[str]) -> bool:
    return any(_LETTER_LINE.match(ln) for ln in page_lines[:60])


_LEDGER_WORD = re.compile(r"\b(debit|credit|balance|particulars|brought\s+forward|carried\s+forward|ledger)\b", re.IGNORECASE)


def is_ledger(page_lines: list[str]) -> bool:
    """A sheet ruled as an account: at least four of debit, credit, balance, particulars, brought / carried forward, ledger."""
    return len({re.sub(r"\s+", " ", w.lower()) for ln in page_lines for w in _LEDGER_WORD.findall(ln)}) >= 4


def paper_kind(text: str, classify: Classifier) -> str:
    """What a paper is, from its TITLE: the first of its opening lines that names a kind. A letter that speaks of a
    cheque is a letter; "Sub: Cheque No. ..." is a subject line, never a title."""
    page = lines(text)

    def by_title(candidates: list[str]) -> str | None:
        for ln in candidates:
            if _NOT_A_TITLE.match(ln) or len(ln.split()) > 14:
                continue
            # the heading row of a table ("Date / Cheque No. / Amount / Receiving Bank") names its columns, not the paper
            if not re.search(r"[0-9]", ln) and len(set(_COLUMN_WORD.findall(ln.lower()))) >= 2:
                continue
            kind, word = classify(ln)
            if kind != "other" and word:
                # a title begins with what the paper is ("Xerox copy of Cheque No. ..."); a row of a table begins with a
                # date or a serial number and names a cheque further along
                before = ln[:max(ln.lower().find(word.split()[0]), 0)]
                if len(before) <= 40 and not re.search(r"[0-9]", before):
                    return kind
                continue
            # a title in a language the keyword list does not cover still begins with the number it bears
            for f in find_identifiers(ln):
                if f.kind in _TITLE_ID_KINDS and f.start <= 30:
                    return f.kind
        return None

    # A ledger or statement sheet is known by its ruling (date / particulars / debit / credit / balance), whatever labels
    # its printed form carries: on the first real file a ledger sheet with a box "Cheques Issued" was taken for a cheque,
    # and the two cheques posted in its rows were "found" on it (Nagpur Chargesheet 1.pdf, p. 224; seen 2 December 2026).
    if is_ledger(page):
        return "bank_statement"
    kind = by_title(page[:4])
    if kind:
        return kind
    if is_letter(page):
        return "letter"
    return by_title(page[4:10]) or "other"


def head_of(page_lines: list[str]) -> list[str]:
    """The head of a paper: its lines down to the salutation or the subject line, at most HEAD_LINES."""
    out: list[str] = []
    for ln in page_lines[:HEAD_LINES]:
        if re.match(r"^\s*(?:dear\s|respected\s+sir|sub(?:ject)?\s*[.:\-])", ln, re.IGNORECASE):
            break
        out.append(ln)
    return out


def labelled_fields(text: str) -> dict[str, str]:
    """label -> the value as written, for the labels of FIELD_LABELS that the page states ("ACCRUED INTEREST : 39,52,500.00";
    the colon may stand on the next line, as typed copies of forms have it)."""
    out: dict[str, str] = {}
    taken: list[tuple[int, int]] = []
    plain = "\n".join(lines(text))
    for label in FIELD_LABELS:
        pattern = r"(?<![A-Za-z])" + label.replace(" ", r"\s+") + r"[ \t]*\n?[ \t]*[:\-–][ \t]*(?:rs\.?[ \t]*)?([^\n]{1,70})"
        for m in re.finditer(pattern, plain, re.IGNORECASE):
            if any(a <= m.start() < b for a, b in taken):
                continue                                          # "interest" inside "accrued interest": already read
            taken.append((m.start(), m.end()))
            value = re.split(r"\s{3,}", m.group(1).strip())[0].strip(" .;")
            if value and re.search(r"[0-9]", value):
                out.setdefault(label, value)
            break
    return out


def names_in(text: str) -> set[str]:
    """The telling words of a text, lower case: words of four letters or more that are not in almost every paper."""
    return {w.lower().strip("'’") for w in _WORD.findall(text)} - _COMMON


def proper_names_in(text: str) -> set[str]:
    """As names_in, but only words written with a capital: the names of people, firms and places."""
    return {w.lower().strip("'’") for w in _WORD.findall(text) if w[0].isupper()} - _COMMON


def percents_in(text: str) -> set[str]:
    """Coupon rates as written in a security's name ("10.47% G.O.I. 2015" -> {"10.47"})."""
    return {m.group(1).rstrip("0").rstrip(".") if "." in m.group(1) else m.group(1) for m in _PERCENT.finditer(ascii_digits(text))}


def page_facts(text: str, classify: Classifier) -> dict[str, Any]:
    """What ONE page says about itself.

      kind      what the page is, by its title
      numbers   the numbers it bears as its own: [{"kind", "norm", "written"}]; empty for a page that only quotes or lists
      listed    how many numbers of its own sort it carries when they are too many to be its own (a list), else 0
      dates     ISO dates written on it (all of them; `few_dates` says whether they are few enough to be its own)
      amounts   rupee amounts written on it, as plain decimal strings
      fields    labelled values as written (face value, accrued interest, settlement amount ...)
      percents  coupon rates written on it
      head      the telling words of its head
    """
    page = lines(text)
    whole = "\n".join(page)
    kind = paper_kind(text, classify)
    wanted = own_id_kinds(kind)
    # A paper states its own number in its HEAD (its title and opening lines). A number further down is one it speaks
    # of: the rows of a ledger, the body of a letter, a typist's remark under the form. Only what is written ON an object
    # (its serial number) may stand anywhere on the page that shows it.
    head = "\n".join(head_of(page))
    if wanted is HEAD_ONLY:
        found = [f for f in find_identifiers(head) if f.kind == "other" and f.norm.split(":")[0] in ("REF", "BILL", "DD")]
    elif "serial" in wanted:
        found = [f for f in find_identifiers(whole) if f.kind in wanted]
    else:
        found = [f for f in find_identifiers(head) if f.kind in wanted]
        if len({f.norm for f in find_identifiers(whole) if f.kind in wanted}) > MAX_OWN_NUMBERS:
            found = find_identifiers(whole)                       # it carries many below its head as well: a list
            found = [f for f in found if f.kind in wanted]
    listed = len(found) if len(found) > MAX_OWN_NUMBERS else 0
    numbers = [] if listed else [{"kind": f.kind, "norm": f.norm, "written": f.as_written} for f in found]
    dates = sorted({d.value.isoformat() for d in find_dates(whole)})
    amounts = sorted({str(a) for a in find_money(whole)})
    return {"kind": kind, "numbers": numbers, "listed": listed, "dates": dates[:40], "few_dates": len(dates) <= MAX_OWN_DATES,
            "amounts": amounts[:80], "few_amounts": len(amounts) <= MAX_OWN_AMOUNTS, "fields": labelled_fields(text),
            "percents": sorted(percents_in(whole))[:20], "head": sorted(names_in("\n".join(page[:HEAD_LINES])))[:60]}
