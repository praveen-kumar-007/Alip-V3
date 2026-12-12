"""Text helpers shared by every stage: Indian-script digits, hashing, tokens.

Pure functions, no database. Unit-tested in tests/test_domain.py.
"""

from __future__ import annotations

import hashlib
import re
import unicodedata

# Devanagari (Hindi, Marathi) and Gujarati digits -> ASCII. The written form is always kept elsewhere.
_DIGIT_MAP = {ord(c): str(i) for digits in ("०१२३४५६७८९", "૦૧૨૩૪૫૬૭૮૯") for i, c in enumerate(digits)}


def ascii_digits(s: str) -> str:
    """Replace Devanagari and Gujarati digits by 0-9. Nothing else is changed."""
    return s.translate(_DIGIT_MAP)


def has_digit(s: str) -> bool:
    return any(ch.isdigit() for ch in s)  # str.isdigit is true for Indian-script digits too


def norm_ws(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


def norm_for_compare(s: str) -> str:
    """Form used to compare two readings of the same words: NFKC, ASCII digits, one space, lower case."""
    return norm_ws(ascii_digits(unicodedata.normalize("NFKC", s))).lower()


# A typed copy carries words that are NOT the paper's: a banner on every page ("ENGLISH TRANSLATION — TYPED COPY")
# and the typist's notes in square brackets ("[handwritten sheet no.:] 267", "[logo]", "[as read]"). They are
# metadata about the scan. A bracket is a note only when it speaks like one; "[Bank]", "[7]" or "[ K. B. Bele ]"
# are the paper's own words and stay.
_BANNER = re.compile(r"^\s*(?:(?:english|marathi|hindi|gujarati)\s+translation\s*[—–-]+\s*)?typed\s+copy\b(?:[ \t]*[—–-]+[ \t]*corrected\b)?[ \t]*", re.IGNORECASE)
_NOTE_WORDS = re.compile(r"hand-?\s?written|as read|logo|emblem|stamp|seal|signature|signed|illegible|printed|typed|sheet no|"
                         r"blank|scan|translat|slanting|marker|letterhead|border|corner|visible|initial|torn|faint|overwrit|struck", re.IGNORECASE)
# For reading the FIELDS of one line (its date, amount, original or xerox) also the reader's notes on what could not be
# read and on the margins: "[not legible]", "[Endorsement in the left margin : ...]", "[item 5 continued]", "[Note: ...]".
# Such a note once decided a field: "[... written in the original but not legible]" made a xerox article "unknown".
# NOT used for finding the lines of a page: "26. [not legible]" is an article line whose words could not be read, and
# taking the note out there took the article out (5 December 2026).
_FIELD_NOTE_WORDS = re.compile(_NOTE_WORDS.pattern + r"|as written|legible|margin|endorse|continued|not clear|unclear|doubtful|^\s*notes?\s*[:\-–]",
                               re.IGNORECASE)
_BRACKET = re.compile(r"\[([^\[\]]{1,400})\]")


def typist_notes(s: str) -> list[str]:
    """The bracketed notes of the person who typed the copy, in order, without their brackets."""
    return [m.group(1).strip() for m in _BRACKET.finditer(s) if _NOTE_WORDS.search(m.group(1)) or m.group(1).rstrip().endswith(":")]


def paper_text(s: str) -> str:
    """The page as the PAPER reads: the typed-copy banner and the typist's bracketed notes taken out. Used only to
    find what kind of paper a page is and what its heading is. The stored text of the page is never changed, and
    a value is always quoted from the page as it stands."""
    out = []
    for line in s.splitlines():
        line = _BANNER.sub("", line)
        line = _BRACKET.sub(lambda m: " " if _NOTE_WORDS.search(m.group(1)) or m.group(1).rstrip().endswith(":") else m.group(0), line)
        out.append(line)
    return "\n".join(out)


def field_text(s: str) -> str:
    """One line as the PAPER writes it, for reading its fields: paper_text, and also without the reader's notes on what
    could not be read or stands in a margin. The stored line is never changed."""
    return _BRACKET.sub(lambda m: " " if _FIELD_NOTE_WORDS.search(m.group(1)) or m.group(1).rstrip().endswith(":") else m.group(0), paper_text(s))


def text_hash(s: str) -> str:
    """Hash of a page's text, insensitive to spacing and case (basis of exact-duplicate detection)."""
    return hashlib.sha256(norm_for_compare(s).encode("utf-8")).hexdigest()


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def script_of(s: str) -> str:
    """'latin', 'devanagari', 'gujarati' or 'mixed', by counting letters."""
    counts = {"latin": 0, "devanagari": 0, "gujarati": 0}
    for ch in s:
        o = ord(ch)
        if 0x0900 <= o <= 0x097F:
            counts["devanagari"] += 1
        elif 0x0A80 <= o <= 0x0AFF:
            counts["gujarati"] += 1
        elif ch.isascii() and ch.isalpha():
            counts["latin"] += 1
    total = sum(counts.values())
    if total == 0:
        return "latin"
    top, n = max(counts.items(), key=lambda kv: kv[1])
    return top if n / total >= 0.8 else "mixed"


_WORD = re.compile(r"[^\W_]+(?:[/.\-][^\W_]+)*", re.UNICODE)


def keyword_tokens(s: str) -> list[str]:
    """Tokens for BM25 (same idea as ALIP v2 textnorm): compound references such as 116/02 or 120b stay
    whole AND their parts are added, so both '116/02' and '116' find the leaf."""
    out: list[str] = []
    for m in _WORD.finditer(norm_for_compare(s)):
        tok = m.group(0)
        out.append(tok)
        if any(sep in tok for sep in "/.-"):
            out.extend(p for p in re.split(r"[/.\-]", tok) if p)
    return out


def estimate_tokens(s: str) -> int:
    """ALIP v2's estimate: max(words * 1.3, chars / 4). Not a tokenizer count."""
    words = len(s.split())
    return int(max(words * 1.3, len(s) / 4))


_SENT_END = re.compile(r"(?<=[.?!।])\s+")


def sentences(s: str) -> list[str]:
    return [p for p in _SENT_END.split(s) if p.strip()]
