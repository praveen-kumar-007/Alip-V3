"""Dates, amounts, report numbers, law sections and original/xerox marks, read from text as written.

Every function returns the written form together with the normalised form, or None. None means
"the paper does not say"; callers store that, they never guess.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation

from app.domain.text import ascii_digits

# --------------------------------------------------------------------------- dates
_DATE = re.compile(r"(?<![0-9/.\-])([0-3]?[0-9])\s*[/.\-]\s*([01]?[0-9])\s*[/.\-]\s*((?:19|20)?[0-9]{2})(?![0-9])")
# a date with the month in words, day first: "29 March 2001", "14th September 2000", "15 Sept. 2000", "5 March 01"
_MONTHS = {"jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6, "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12}
_DATE_WORDS = re.compile(
    r"(?<![0-9A-Za-z])([0-3]?[0-9])(?:st|nd|rd|th)?\s*(?:day\s+)?(?:of\s+)?"
    r"(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
    r"(?![A-Za-z])\.?,?\s*((?:19|20)?[0-9]{2})(?![0-9])", re.IGNORECASE)


_MONTH_FIRST = re.compile(
    r"(?<![A-Za-z0-9])(?<![0-9]\s)(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
    r"\.?\s+([0-3]?[0-9])(?:st|nd|rd|th)?\s*,\s*((?:19|20)[0-9]{2})(?![0-9])", re.IGNORECASE)


@dataclass(frozen=True)
class FoundDate:
    as_written: str
    value: date
    start: int
    two_digit_year: bool


def find_dates(text: str) -> list[FoundDate]:
    """Day-first dates (dd/mm/yyyy, dd.mm.yy, dd-mm-yyyy, and "29 March 2001"), as Indian police papers write them,
    in the order written.

    A two-digit year is read as 19yy when yy >= 50 and 20yy otherwise, and flagged so the caller can
    raise it for a person if the century matters."""
    out = []
    t = ascii_digits(text)
    found = [(m, int(m.group(2))) for m in _DATE.finditer(t)]
    found += [(m, _MONTHS[m.group(2)[:3].lower()]) for m in _DATE_WORDS.finditer(t)]
    # the month first: "June 24, 2003" (the Valsad papers); the year must be written in full
    found += [(m, _MONTHS[m.group(1)[:3].lower()]) for m in _MONTH_FIRST.finditer(t)]
    for m, mth in sorted(found, key=lambda f: f[0].start()):
        d, y = int(m.group(2) if m.re is _MONTH_FIRST else m.group(1)), m.group(3)
        two = len(y) == 2
        year = int(y) + (1900 if int(y) >= 50 else 2000) if two else int(y)
        try:
            out.append(FoundDate(text[m.start():m.end()], date(year, mth, d), m.start(), two))
        except ValueError:
            continue                              # 31/02/2002 and the like: not a date, left for the issue queue
    return out


def first_date(text: str) -> FoundDate | None:
    found = find_dates(text)
    return found[0] if found else None


# --------------------------------------------------------------------------- amounts
# the currency word must stand alone: 'registers 2001-02' and 'numbers 984100' are not rupees
_AMOUNT = re.compile(r"(?:(?<![A-Za-z])(?:rs\.?|rupees|inr)(?![A-Za-z])|₹|रु\.?|रुपये|રૂ\.?)\s*([0-9][0-9,]*(?:\.[0-9]{1,2})?)(?![0-9]*[-/][0-9])"
                     r"(?:\s*(crores?|lakhs?|lacs?)(?![A-Za-z]))?", re.IGNORECASE)


@dataclass(frozen=True)
class FoundAmount:
    as_written: str
    value: Decimal
    start: int


def find_amounts(text: str) -> list[FoundAmount]:
    """Rupee amounts. Indian grouping (24,76,52,925) and western grouping both normalise to a plain number, and a
    unit written after the number counts: "Rs. 25 crore" is 25,00,00,000 (before 5 December 2026 it was stored as 25)."""
    out = []
    t = ascii_digits(text)
    for m in _AMOUNT.finditer(t):
        try:
            value = Decimal(m.group(1).replace(",", ""))
        except InvalidOperation:
            continue
        if m.group(2):
            value *= Decimal(10_000_000) if m.group(2)[0].lower() == "c" else Decimal(100_000)
        out.append(FoundAmount(text[m.start():m.end()], value, m.start()))
    return out


_NUMBER_WRITTEN = re.compile(r"[0-9][0-9,.=]*")
_UNIT_AFTER = re.compile(r"(?:\s*/\s*-)?\s*(crores?|lakhs?|lacs?)(?![A-Za-z])(?:\s*(?:and\s*)?([0-9]{1,2}(?:\.[0-9]+)?)\s*(?:lakhs?|lacs?)(?![A-Za-z]))?", re.IGNORECASE)


def read_number(written: str) -> Decimal | None:
    """The number a field writes, as a plain number: "Rs. 27,50,00,000/-", "Rs.28,75,21,758=33", "28,75.21,758=33", "3 crore".

    Before 11 December 2026 every character but digits and dots was taken out and the rest read as it stood: the dot of "Rs."
    became a decimal point (Rs. 27,50,00,000 was stored as 0.275), and the word crore was lost (Rs. 3 crore as 0.3)."""
    t = ascii_digits(written)
    m = _NUMBER_WRITTEN.search(t)
    if not m:
        return None
    raw = m.group(0).rstrip(".,=")
    tail = re.search(r"[.=]([0-9]{1,2})$", raw)                 # paise, or the decimals of "5.5 crore"
    whole, part = (raw[:tail.start()], tail.group(1)) if tail else (raw, "")
    digits = re.sub(r"[^0-9]", "", whole)
    value = Decimal(f"{digits or '0'}.{part or '0'}")
    unit = _UNIT_AFTER.match(t, m.end())
    if unit:
        value *= Decimal(10_000_000) if unit.group(1)[0].lower() == "c" else Decimal(100_000)
        if unit.group(2):                                       # "12 crore 50 lakhs"
            value += Decimal(unit.group(2)) * Decimal(100_000)
    return value


_GROUPED = r"[0-9]{1,3}(?:,[0-9]{2,3})*,[0-9]{3}(?:\.[0-9]{1,2})?"       # the last group has three digits: "pages 12,13" is not money
_UNIT = r"(?:crores?|lakhs?|lacs?)"
_MONEY = re.compile(
    rf"(?:(?<![A-Za-z])(?:rs\.?|rupees|inr)(?![A-Za-z])|₹|रु\.?|रुपये|રૂ\.?)\s*(?P<a>[0-9][0-9,]*(?:\.[0-9]{{1,2}})?)(?![0-9]*[-/][0-9])(?:\s*(?P<au>{_UNIT})(?![A-Za-z]))?"
    rf"|(?<![0-9A-Za-z,./\-])(?P<b>{_GROUPED})(?![0-9,]|\s?[/\-]\s?[0-9])"
    rf"|(?<![0-9A-Za-z,./\-])(?P<c>[0-9]{{3,}}(?:\.[0-9]{{1,2}})?)\s?/-"
    rf"|(?<![0-9A-Za-z,./\-])(?P<d>[0-9]+(?:\.[0-9]{{1,2}})?)\s*(?P<du>{_UNIT})(?![A-Za-z])", re.IGNORECASE)
_UNIT_VALUE = {"c": Decimal(10_000_000), "l": Decimal(100_000)}


def find_money(text: str) -> set[Decimal]:
    """Every amount of money written in a text, as plain numbers, for COMPARING two papers (never for storing a value:
    find_amounts does that, with the words as written). Wider than find_amounts, because a seizure memo and the paper
    it lists write the same amount in different ways:
        "Rs. 5,59,419.44"   "for the amount of 15,14,80,000/-"   "16,19,70,000.00"   "Rs. 40 crore"   "20 crore"
    A number with digit grouping, a number followed by "/-", or a number with the word crore / lakh is an amount.
    "Rs. 40 crore" is 40,00,00,000. A bare number without any of these is not read as money."""
    out: set[Decimal] = set()
    for m in _MONEY.finditer(ascii_digits(text)):
        raw = m.group("a") or m.group("b") or m.group("c") or m.group("d")
        unit = (m.group("au") or m.group("du") or "").lower()
        try:
            value = Decimal(raw.replace(",", ""))
        except InvalidOperation:
            continue
        if unit:
            value *= _UNIT_VALUE[unit[0]]
        if value > 0:
            out.add(value.quantize(Decimal("0.01")))
    return out


# the value column of a memo written in front of the article: "1,00,000 = 00 Rs. One lap-top ...", "5000.00 One mobile",
# "00-00 Cheque book ..." (nil). Two digits after the separator are the paise.
_VALUE_IN_FRONT = re.compile(r"^\W*(?P<v>[0-9][0-9,]*)\s*(?:=|\.|-)\s*(?P<p>[0-9]{2})(?![0-9]|\s*%|\s*[./-]\s*[0-9])(?:\s*/-)?(?:\s*(?:rs\.?|rupees)(?![A-Za-z]))?", re.IGNORECASE)
_STAMP_BEFORE = re.compile(r"stamp\s*(?:paper\s*)?(?:of|worth|for)?\s*$", re.IGNORECASE)


def item_amount(text: str) -> FoundAmount | None:
    """The amount of ONE article of a seizure memo or of one supplied paper, as written: the value written in front of
    the article when there is one (the memo's value column), else the first amount of money in its words
    ("for the amount of 15,14,80,000/-", "Rs. 40 crore", "Rs. 35,000/-"). Not the price of the stamp paper it is
    written on ("on stamp paper of Rs. 50/-"). A nil value (00.00) is not an amount. None when nothing is written."""
    t = ascii_digits(text)
    front = _VALUE_IN_FRONT.match(t)
    if front:
        value = Decimal(front.group("v").replace(",", "") + "." + front.group("p"))
        if value > 0:
            return FoundAmount(text[front.start():front.end()].strip(), value, front.start())
    for m in _MONEY.finditer(t):
        if _STAMP_BEFORE.search(t[max(0, m.start() - 30):m.start()]):
            continue
        raw = m.group("a") or m.group("b") or m.group("c") or m.group("d")
        unit = (m.group("au") or m.group("du") or "").lower()
        try:
            value = Decimal(raw.replace(",", ""))
        except InvalidOperation:
            continue
        if unit:
            value *= _UNIT_VALUE[unit[0]]
        if value > 0:
            return FoundAmount(text[m.start():m.end()].strip(), value.quantize(Decimal("0.01")), m.start())
    return None


# --------------------------------------------------------------------------- report numbers
_REPORT_NO = re.compile(r"(?<![0-9A-Za-z/.])((?:I+\s*[-–]\s*)?[0-9]{1,5})\s*/\s*((?:19|20)?[0-9]{2})(?![0-9])(?!\s*[/.\-]\s*[0-9])")


def normalise_report_no(written: str) -> str | None:
    """'116/02', '116/2002', 'I-116/02' -> '116/2002'. Variants stay stored as written; this is only the
    key used to see that two written forms are the same number. Different numbers are never merged."""
    m = _REPORT_NO.search(ascii_digits(written))
    if not m:
        return None
    num = re.sub(r"^I+\s*[-–]\s*", "", m.group(1)).lstrip("0") or "0"
    y = m.group(2)
    year = int(y) + (1900 if int(y) >= 50 else 2000) if len(y) == 2 else int(y)
    return f"{num}/{year}"


def find_report_numbers(text: str) -> list[tuple[str, str, int]]:
    """(as written, normalised, position) for every number/year token."""
    out = []
    t = ascii_digits(text)
    for m in _REPORT_NO.finditer(t):
        norm = normalise_report_no(m.group(0))
        if norm:
            out.append((text[m.start():m.end()], norm, m.start()))
    return out


# --------------------------------------------------------------------------- sections of law
# Each Act word must stand alone (not letters inside another word: "jobs and" is not BSA), and its letters may be
# dotted but not spaced apart. "X Act" for an Act this table does not know is still an Act: it ends the reach
# of the Act before it, and its sections are filed under 'Other' rather than under the wrong Act.
_ACT_WORDS = [
    ("IPC", r"(?<![A-Za-z])(?:i\.?p\.?c\.?|indian\s+penal\s+code)(?![A-Za-z])|भा\.?\s*दं\.?\s*वि\.?"),
    ("CrPC", r"(?<![A-Za-z])(?:cr\.?\s?p\.?c\.?|code\s+of\s+criminal\s+procedure)(?![A-Za-z])"),
    ("Evidence Act", r"(?<![A-Za-z])evidence\s+act(?![A-Za-z])"),
    ("BNSS", r"(?<![A-Za-z])b\.?n\.?s\.?s\.?(?![A-Za-z])"),
    ("BNS", r"(?<![A-Za-z])b\.?n\.?s\.?(?![A-Za-z.]|\.?s)"),
    ("BSA", r"(?<![A-Za-z])b\.?s\.?a\.?(?![A-Za-z])"),
    ("Other", r"(?<![A-Za-z])(?!evidence\s)[A-Za-z][A-Za-z.&]*\s+act(?![A-Za-z])"),
]
_DATE_LIKE = re.compile(r"[0-9]{1,2}\s*[/.\-]\s*[0-9]{1,2}\s*[/.\-]\s*[0-9]{2,4}")
_SECTION_TOKEN = re.compile(r"(?<![0-9A-Za-z/])([0-9]{1,3}(?:[A-Za-z]{1,2}(?![A-Za-z]))?(?:\([0-9a-z]{1,3}\))*)(?![0-9/])")


@dataclass(frozen=True)
class FoundSection:
    act: str                 # 'IPC', 'CrPC', ... or 'Other' when the line names no Act
    section: str             # normalised: '120B', '173(2)'
    as_written: str
    flag: str | None         # e.g. a bare '120' where 120B is the usual conspiracy section


def tokenise_sections(line: str) -> list[FoundSection]:
    """Split a sections line into tokens and attach each to the Act named on the line (part 7 rule).

    Rules from chapter 12, part 7:
      * a bare '120' is flagged, never turned into 120B;
      * a number that is part of a crime number or report number (93/2002) is not a section, so any
        number followed or preceded by '/' is skipped.
    """
    t = ascii_digits(line)
    t = _DATE_LIKE.sub(lambda m: " " * len(m.group(0)), t)        # a date on the line is not a list of sections
    acts = [(m.start(), m.end(), name) for name, pat in _ACT_WORDS for m in re.finditer(pat, t, re.IGNORECASE)]
    acts.sort()
    numbers = list(_SECTION_TOKEN.finditer(t))
    # Two ways of writing: "IPC 406, 420" (the Act first) and "406, 420 IPC" (the Act after its numbers).
    # The line is read in the way its FIRST Act word shows: if a number comes before it, Acts follow their numbers.
    act_after = bool(acts) and bool(numbers) and numbers[0].start() < acts[0][0]
    out, seen = [], set()
    for m in numbers:
        if any(start <= m.start() < end for start, end, _ in acts):
            continue                                              # digits inside an Act's own name
        raw = m.group(1)
        sec = re.sub(r"\s", "", raw).upper()
        sec = re.sub(r"\(([0-9A-Z]+)\)", lambda g: "(" + g.group(1).lower() + ")", sec)
        if act_after:
            following = [name for start, _end, name in acts if start > m.start()]
            act = following[0] if following else "Other"
        else:
            before = [name for start, _end, name in acts if start <= m.start()]
            act = before[-1] if before else "Other"
        if (act, sec) in seen:
            continue
        seen.add((act, sec))
        flag = "bare 120: the paper does not say 120B" if sec == "120" else None
        out.append(FoundSection(act, sec, raw, flag))
    return out


# --------------------------------------------------------------------------- original or xerox
_XEROX = re.compile(r"xerox|photo\s*-?\s*cop(?:y|ies)|photostat|zerox|attested\s+cop(?:y|ies)|certified\s+cop(?:y|ies)|true\s+cop(?:y|ies)|\bcop(?:y|ies)\s+of\b|झेरॉक्स|छायाप्रत|छायांकित|नक्कल|ઝેરોક્ષ|નકલ", re.IGNORECASE)
_ORIGINAL = re.compile(r"\boriginals?\b|\bin\s+original\b|मूळ|मूल|अस्सल|અસલ|મૂળ", re.IGNORECASE)


def read_copy_kind(text: str) -> tuple[str, str | None]:
    """('original' | 'xerox' | 'unknown', the words that decided it).

    Only wording decides (section 16.8). If both kinds of wording are present, or neither, the answer is
    'unknown' and the conflict screen shows REVIEW. This function never guesses 'original'."""
    x, o = _XEROX.search(text), _ORIGINAL.search(text)
    if x and not o:
        return "xerox", x.group(0)
    if o and not x:
        return "original", o.group(0)
    return "unknown", None


# --------------------------------------------------------------------------- "not specified"
_NOT_STATED = re.compile(r"^\s*(?:[-–—.]+|nil|none|n\.?\s*a\.?|not\s+(?:specified|stated|applicable)(?:\s+in\s+the\s+document)?|\(\s*not\s+specified[^)]*\)|निरंक|नाही|નથી)\s*$", re.IGNORECASE)


def is_not_stated(cell: str) -> bool:
    """A property cell that holds a dash, 'Nil' or 'not specified'. It is stored as a VALUE (part 10)."""
    return bool(_NOT_STATED.match(cell))
