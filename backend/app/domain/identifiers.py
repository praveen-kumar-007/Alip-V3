"""Identifier normalisation and extraction (architecture 17.1; prompts Step 15, item 4).

The rule, from the specification:
  * remove spaces, "No.", punctuation and Indian digit grouping;
  * KEEP the written form (the caller stores it next to the normalised form);
  * drop leading zeros ONLY in the normalised form, so "016105" and "16105" compare equal;
  * "No. 984100" and "984100" compare equal.

What is NOT claimed: the formats recognised below are the ones that appear in the specification's own
examples (cheque 984100, 550703, 13649, 016105; contract notes 7453, 6577; G.P. 68/03; report AB/95/2004).
The specification asks for a unit test on every format found in the six Valsad books; that needs the real
pages and is listed as open work in docs/BUILD_STATUS.md. Add each new real format as a test first.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.domain.text import ascii_digits

ID_KINDS = ("cheque", "contract_note", "account", "serial", "resolution", "other")

_PREFIX = re.compile(r"^\s*(?:nos|number|num|no|sr|#|क्रमांक|क्र|नं|નં)\s*[.:\-]*\s*", re.IGNORECASE)   # longer words first: 'Nos.' is not 'No' + 's'


def normalise_identifier(written: str) -> str:
    """One canonical form for matching. Never shown in place of the written form."""
    s = ascii_digits(written).strip()
    s = _PREFIX.sub("", s)
    s = re.sub(r"[\s,.'’`_]", "", s)           # spaces, digit grouping commas, stray dots
    s = s.strip("-/:;()[]{}")
    s = s.upper()
    if not s:
        return ""
    if s.isdigit():
        return s.lstrip("0") or "0"
    # Compound references keep their separators but lose padding zeros in each numeric part:
    # 'G.P. 068/03' -> 'GP68/03' ; 'AB/095/2004' -> 'AB/95/2004'
    # every run of digits loses its padding zeros, also after letters: 'GP068/03' -> 'GP68/3'
    return re.sub(r"[0-9]+", lambda m: m.group(0).lstrip("0") or "0", s)


@dataclass(frozen=True)
class FoundIdentifier:
    kind: str
    as_written: str
    norm: str
    start: int
    end: int


# Each pattern captures the number as written. Keywords in English, Hindi/Marathi and Gujarati.
# A number is one unbroken run of digits, or digits grouped by commas with no space (9,84,100). A SPACE ends the
# number: 'Cheque No. 984100 12/03/2002' is cheque 984100 followed by a date, never 98410012.
_D = "0-9०-९૦-૯"
_NUM = rf"[{_D}]{{1,3}}(?:,[{_D}]{{2,3}})+(?![{_D}/.\-])|[{_D}]{{3,}}(?![/.\-][{_D}])"
_SEP = r"\s*(?:nos|number|num|no|क्रमांक|क्र|नं|નં)?\s*[.:\-#]*\s*"
_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("cheque", re.compile(rf"(?:cheques?|chq|धनादेश|चेक|ચેક){_SEP}({_NUM})", re.IGNORECASE)),
    ("contract_note", re.compile(rf"(?:contract\s+notes?|कॉन्ट्रॅक्ट\s+नोट|કોન્ટ્રાક્ટ\s+નોટ){_SEP}({_NUM})", re.IGNORECASE)),
    # A memo's list also writes it without the word "note": "Contract No. 6565, 11.83% G.O.I. 2014" (D-30). The word
    # "No" is required here: "contract 2001" is a year, not a number of a contract.
    ("contract_note", re.compile(rf"(?<![A-Za-z])contracts?\s+(?:nos|number|no)\s*[.:\-#]*\s*({_NUM})", re.IGNORECASE)),
    ("account", re.compile(rf"(?:a/c|acct?|account|खाते|खाता|ખાતા){_SEP}({_NUM})", re.IGNORECASE)),
    # Forms found on the first real seizure memos (D-27). A bank's ledger for one account is its "book":
    # "as per book 2463"; and an account written in groups: "IndusInd 0006-550703-060".
    ("account", re.compile(rf"(?<![A-Za-z])(?:as\s+per\s+)?book{_SEP}({_NUM})", re.IGNORECASE)),
    ("account", re.compile(r"(?<![0-9/\-])([0-9]{3,6}-[0-9]{4,8}-[0-9]{2,4})(?![0-9/\-])")),
    # a serial needs the WORD (not letters inside another word such as 'misrepresentation') and a value with a digit
    ("serial", re.compile(r"(?<![A-Za-z])(?:serial\s*(?:no|number)?|sr\.?\s*no|s/n|imei)\s*[.:\-#]*\s*(?=[A-Z0-9\-/]*[0-9])([A-Z0-9][A-Z0-9\-/]{3,24})", re.IGNORECASE)),
    ("resolution", re.compile(r"(?:resolution|ठराव|ઠરાવ)\s*(?:no|number|क्र|क्रमांक|નં)?\s*[.:\-#]*\s*([0-9०-९૦-૯]{1,6}(?:/[0-9०-९૦-૯]{1,4})?)", re.IGNORECASE)),
]


# Numbers of other sorts that a line and a document can share (D-27). They are all stored under the kind 'other', so
# the SORT is kept in front of the normalised value ("BILL:1/1/260"): a bill number never equals a fax number.
_OTHER: list[tuple[str, re.Pattern[str]]] = [
    ("BILL", re.compile(r"(?<![A-Za-z])bill\s+no\.?\s*[:\-]?\s*([0-9]{1,4}(?:\s?/\s?[0-9]{1,6}){1,3})", re.IGNORECASE)),
    ("FAX", re.compile(r"(?<![A-Za-z])fax\s+(?:no\.?)?\s*[:\-]?\s*([0-9][0-9 ]{6,13}[0-9])", re.IGNORECASE)),
    ("DD", re.compile(r"(?<![A-Za-z])d\.?\s?d\.?\s+no\.?\s*[:\-]?\s*([0-9]{4,10})", re.IGNORECASE)),
    ("PAN", re.compile(r"(?<![A-Za-z])(?i:pan)\s+(?i:no\.?)?\s*[:\-]?\s*([A-Z]{5}\s?[0-9]{4}\s?[A-Z])\b")),
    ("REF", re.compile(r"(?<![A-Za-z])(?i:no\.|ref(?:erence)?\.?(?:\s+no\.?)?)\s*[:\-]?\s*([A-Z]{2,8}[A-Z.]{0,6}(?:\s?[/]\s?[A-Z0-9.\-]{1,12}){2,5})")),
]


def find_identifiers(text: str) -> list[FoundIdentifier]:
    """Identifiers in a description, each with the exact characters as written. A keyword followed by
    several numbers ('cheques no. 550703, 550704') yields one identifier per number."""
    found: list[FoundIdentifier] = []
    seen: set[tuple[str, str]] = set()
    for sort, pattern in _OTHER:
        for m in pattern.finditer(ascii_digits(text)):
            norm = f"{sort}:{normalise_identifier(m.group(1))}"
            if ("other", norm) not in seen and len(norm) > len(sort) + 3:
                seen.add(("other", norm))
                found.append(FoundIdentifier("other", m.group(1).strip(), norm, m.start(1), m.end(1)))
    for kind, pattern in _PATTERNS:
        for m in pattern.finditer(text):
            written, start = m.group(1).strip(" ,"), m.start(1)
            pieces = [(written, start)]
            if kind != "serial" and re.search(r",\s|\s+and\s+|\s+व\s+", written):
                pieces = [(p.group(0), start + p.start()) for p in re.finditer(r"[0-9०-९૦-૯]+", written)]
            # a list after the keyword continues: ', 550704 and 550705'
            if kind in ("cheque", "contract_note"):
                tail = re.match(r"((?:\s*(?:,|and|&|व)\s*[0-9०-९૦-૯]{3,})+)", text[m.end(1):])
                if tail:
                    pieces += [(p.group(0), m.end(1) + p.start()) for p in re.finditer(r"[0-9०-९૦-૯]{3,}", tail.group(1))]
            for w, pos in pieces:
                norm = normalise_identifier(w)
                if norm and (kind, norm) not in seen:
                    seen.add((kind, norm))
                    found.append(FoundIdentifier(kind, w, norm, pos, pos + len(w)))
    return sorted(found, key=lambda f: f.start)
