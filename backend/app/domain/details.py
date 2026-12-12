"""What a line of a seizure memo, or a document, says about ITSELF beyond a cheque number: which bank, which
account or book, which period, how many pages (step 2 of the work agreed on 1 December 2026, D-27).

Why: on the first real charge sheet nine seized items in ten carry no cheque or contract-note number. They read
    "Xerox copy of the transactions done by Home Trade Ltd. with ICICI Bank, as per book 604,
     from dt. 01/04/2000 to 07/03/2001 — pages 1 to 7."
The only things such a line and the document itself have in common are the bank, the book or account number,
the period and the number of pages. These are read here by fixed patterns, each as written; nothing is inferred.
A value that is not written is left out.

Pure functions, no database. Tested on SYNTHETIC lines written in the shapes of the real ones.
"""

from __future__ import annotations

import re
from typing import Any

from app.domain.text import ascii_digits
from app.domain.values import find_dates

# Banks written in a short or special form, each with the key they are compared by.
_SPECIAL_BANKS: list[tuple[str, str]] = [
    (r"indus\s?ind", "indusind"), (r"\bicici\b", "icici"), (r"\bhdfc\b|\bh\.d\.f\.c\b", "hdfc"), (r"\babn[\s-]?amro\b", "abnamro"),
    (r"\bciti\s?bank\b", "citibank"), (r"\bhong\s?kong\s+bank\b|\bhsbc\b", "hongkongbank"), (r"\bstan(?:dard)?\s*chart(?:ered)?\b", "standardchartered"),
    (r"\bb\.?o\.?i\b|\bbank\s+of\s+india\b", "bankofindia"), (r"\bu\.?t\.?i\.?\s+bank\b", "utibank"), (r"\bi\.?d\.?b\.?i\b", "idbi"),
    (r"\bn\.?\s?d\.?\s?c\.?\s?c\.?\s?b?\b\.?|nagpur\s+district\s+central\s+co-?op", "ndccb"),
    # one bank written four ways in the Nagpur papers: "Maharashtra State Co-op. Bank", "Maha. State Co-op. Bank",
    # "M.S. Co-op. Bank", "MSC Bank" (5 December 2026: they had three different keys)
    (r"\bm\.?\s?s\.?\s+co-?op\.?\s+bank|maharashtra\s+state\s+co-?op|\bmaha\.?\s+state\s+co-?op|\bm\.?\s?s\.?\s?c\.?\s+bank\b", "maharashtrastatecoop"),
    (r"janata\s+sahakari", "janatasahakari"),
    (r"\bnabard\b", "nabard"), (r"\br\.?b\.?i\b\.?|reserve\s+bank\s+of\s+india", "rbi"),
]
_BANK = re.compile(r"\b((?:The\s+)?[A-Z][A-Za-z.&']*(?:\s+(?:of\s+)?[A-Z][A-Za-z.&']*){0,4}\s+(?:Co-?op(?:erative)?\.?\s+|Sahakari\s+)?Bank)\b")
# the rest of a bank's name written after its short form: "Maharashtra State Co-op" + ". Bank Ltd., Fort"
_BANK_TAIL = re.compile(r"^[A-Za-z.\s]{0,25}?\bbank\b(?:\s+(?:ltd|limited)\b\.?)?", re.IGNORECASE)
# "Bank" after a word that names a paper, not a bank: "Copy of the Reconciliation Bank (Statement)"
_NOT_A_BANK = {"reconciliation", "statement", "statements", "copy", "copies", "xerox", "cheque", "cheques", "letter", "letters", "pass", "the"}
_PERIOD = re.compile(
    r"(?:from|for\s+the\s+period|period)\s*(?:dt\.?|dated|date)?\s*:?\s*([0-9]{1,2}\s?[./-]\s?[0-9]{1,2}\s?[./-]\s?[0-9]{2,4})\s*"
    r"(?:to|upto|up\s+to|till|-|–)\s*(?:dt\.?|dated|date)?\s*([0-9]{1,2}\s?[./-]\s?[0-9]{1,2}\s?[./-]\s?[0-9]{2,4})", re.IGNORECASE)
_PAGES_RANGE = re.compile(r"\bpages?\s*(?:nos?\.?)?\s*([0-9]{1,4})\s*(?:to|-|–)\s*([0-9]{1,4})\b", re.IGNORECASE)
_PAGES_COUNT = re.compile(r"\b(?:in\s+all\s+)?([0-9]{1,4})\s+pages?\b|\bpages?\s*[:\-–]\s*([0-9]{1,4})\b", re.IGNORECASE)
_PAGES_LIST = re.compile(r"\bpage\s+nos?\.?\s*((?:[0-9]{1,4}\s*(?:,|and|&)\s*)+[0-9]{1,4})", re.IGNORECASE)


def special_bank(text: str) -> tuple[str, str] | None:
    """(the bank as written, its key) when the text names one of the banks written in short or special forms (ICICI,
    B.O.I., MSC Bank ...), or None. Used to group a bank's spellings (app/domain/entities.py, D-37). Pure."""
    found = bank_key(text)
    return found if found and found[1] in {key for _, key in _SPECIAL_BANKS} else None


def bank_key(text: str) -> tuple[str, str] | None:
    """(the bank as written, the key it is compared by) for the first bank named, or None. Pure."""
    best: tuple[int, str, str] | None = None
    for pattern, key in _SPECIAL_BANKS:
        m = re.search(pattern, text, re.IGNORECASE)
        if m and (best is None or m.start() < best[0]):
            written = m.group(0).strip()
            if not re.search(r"\bbank\b", written, re.IGNORECASE):      # the name as written in full, up to "Bank (Ltd.)"
                tail = _BANK_TAIL.match(text[m.end():])
                if tail:
                    written = text[m.start():m.end() + tail.end()].strip()
            best = (m.start(), written, key)
    for m in _BANK.finditer(text):
        if best is not None and m.start() >= best[0]:
            break
        words = m.group(1).strip()
        first = re.sub(r"[^a-z]", "", words.split()[0].lower())
        if first in _NOT_A_BANK and len(words.split()) <= 2:
            continue
        key = re.sub(r"[^a-z]", "", re.sub(r"\b(the|ltd|limited|bank)\b", "", words.lower()))
        if len(key) >= 3 and key not in _NOT_A_BANK:
            best = (m.start(), words, key)
            break
    return (best[1], best[2]) if best else None


def item_details(text: str) -> dict[str, Any]:
    """The details a line states about itself. Keys are present only for what is written:
    bank, bank_key, period_from, period_to (ISO dates), period_as_written, pages (a count), pages_as_written."""
    out: dict[str, Any] = {}
    plain = ascii_digits(text)
    bank = bank_key(plain)
    if bank:
        out["bank"], out["bank_key"] = bank
    m = _PERIOD.search(plain)
    if m:
        d1, d2 = find_dates(m.group(1)), find_dates(m.group(2))
        if d1 and d2 and d1[0].value <= d2[0].value:
            out["period_from"], out["period_to"] = d1[0].value.isoformat(), d2[0].value.isoformat()
            out["period_as_written"] = re.sub(r"\s+", " ", m.group(0)).strip()
    r = _PAGES_RANGE.search(plain)
    if r and int(r.group(2)) >= int(r.group(1)):
        out["pages"], out["pages_as_written"] = int(r.group(2)) - int(r.group(1)) + 1, r.group(0).strip()
    else:
        lst = _PAGES_LIST.search(plain)
        cnt = _PAGES_COUNT.search(plain)
        if lst:
            out["pages"], out["pages_as_written"] = len(re.findall(r"[0-9]{1,4}", lst.group(1))), lst.group(0).strip()
        elif cnt:
            out["pages"], out["pages_as_written"] = int(cnt.group(1) or cnt.group(2)), cnt.group(0).strip()
    return out


def same_paper_reasons(seized: dict[str, Any], supplied: dict[str, Any], supplied_pages: int | None) -> list[str]:
    """Why a seized line and a supplied document may be the same paper, from what each states: the same bank AND the
    same period (the two must both be written on both sides). The number of pages is added when it agrees too.
    An empty list means: no such reason. Never a certainty: the caller proposes it for a person to confirm."""
    if not (seized.get("bank_key") and seized.get("period_from") and supplied.get("bank_key") and supplied.get("period_from")):
        return []
    if seized["bank_key"] != supplied["bank_key"]:
        return []
    if (seized["period_from"], seized["period_to"]) != (supplied["period_from"], supplied["period_to"]):
        return []
    why = [f"same bank ({seized['bank']})", f"same period ({seized['period_as_written']})"]
    if seized.get("pages") and supplied_pages and seized["pages"] == supplied_pages:
        why.append(f"same number of pages ({supplied_pages})")
    return why
