"""One FIR however its number is written. Pure.

"I-119/2002", "I-C.R. No. 119/02", "I - 119 / 2002" and "Crime No. 119/2002" are one number: the part of the register (I, II,
III; it is not always written), the serial number and the year. Part I and Part II are DIFFERENT registers, so "I-119/02" and
"II-119/02" are never the same FIR; a number without a part agrees with either."""

from __future__ import annotations

import re

from app.domain.text import ascii_digits

_NO = re.compile(r"(?<!\d)(\d{1,5})\s*/\s*((?:19|20)?\d{2})(?!\d)")
_PART = re.compile(r"(?<![A-Z])(III|II|I)\s*[-–—. ]", re.IGNORECASE)

FirKey = tuple[str | None, int, int]


def fir_key(written: str | None) -> FirKey | None:
    """(part or None, serial, year of four digits), or None when no such number is written."""
    if not written:
        return None
    s = ascii_digits(written)
    m = _NO.search(s)
    if not m:
        return None
    year = int(m.group(2))
    if year < 100:
        year += 2000 if year < 50 else 1900
    # "F.I.R." holds an I that is no register part
    head = re.sub(r"F\.?\s*I\.?\s*R\.?", " ", s[: m.start()], flags=re.IGNORECASE)
    part = _PART.search(head + " ")
    return (part.group(1).upper() if part else None, int(m.group(1)), year)


def same_fir(a: FirKey | None, b: FirKey | None) -> bool:
    return a is not None and b is not None and a[1:] == b[1:] and (a[0] is None or b[0] is None or a[0] == b[0])
