"""ALIP's LOOSE page search for the seizure tally (decision D-46, the user's instruction of 10 December 2026: "first give
it to ALIP, and for the reasoning use Claude; loosen the ALIP rules so that the files get through").

What this module does and does not do:
  - It GATHERS pages. It never says found or not found and never rejects an article: Claude Opus reads what is gathered
    and decides by the office's rules R1-R9.
  - It is loose on purpose. The strict search (choose_pages, D-44) needed a number, a mark or several agreeing fields on
    one page and kept 16 pages; measured on the articles of the Nagpur case whose paper is known, it handed over the
    right paper for 55 of 84. Here every way of looking has its OWN SEATS: a page that is strong in one way only (a file
    name, a paper's title, the meaning) gets through even when nothing else agrees.
  - No article is ever sent with no pages.

The ways of looking (each one a ranked list of pages):
  G1 number      every number of three digits or more in the line, however spaced, with or without leading zeros
  G2 near number a long number with ONE digit read wrongly, or only its last five digits on the page
  G3 mark        the article's own exhibit / article mark, and a mark of the memo's own series with the item's number
  G4 amount      the same rupees, also without the paise
  G5 date        the same date in any form, also with day and month changed over; the same month and year; the period
  G6 words       every telling word of the line (not only names), rarer words counting more, with other spellings and
                 other names of the same paper (BRS = bank reconciliation; MOA = memorandum of association ...)
  G7 paper       the name of the file and the title of every paper of the case, so that a ledger or a minute book comes
                 in by what it IS, even when its pages never repeat the words of the memo
  G8 meaning     the pages nearest in meaning (the model that runs on the office's own server)
  G9 sheet no.   the sheet numbers the memo gives ("Page Nos. 26, 27, 28"), written by hand at the top of the papers
  G10 neighbours the pages round the papers already found for the articles just before and after it in the same memo
                 (the papers of one memo lie together in the files)
  G11 next pages the page after each of the best pages (a paper that runs on)

The typist's notes in square brackets are READ here (the strict search left them out): that is where a typed copy says
what is written by hand on the paper, the police mark ("ART-1879-A-2") and the sheet number among them.

Everything here is pure: no database, no model, no network. The seizure memos' own pages are never given (rule R1).
"""

from __future__ import annotations

import itertools
import math
import re
from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from app.domain.text import ascii_digits, field_text

Key = tuple[int, int]

STOP = frozenset((
    "a", "an", "and", "are", "as", "at", "be", "been", "being", "by", "for", "from", "has", "have", "in", "into", "is", "it", "its", "no", "nos",
    "not", "of", "on", "or", "per", "re", "that", "the", "their", "them", "there", "these", "this", "to", "under", "upon", "was", "were", "which",
    "with", "within", "without", "said", "same", "such", "other", "others", "above", "below", "also", "etc", "one", "two", "three", "four", "five",
    "six", "seven", "eight", "nine", "ten", "shri", "smt", "mr", "mrs", "ms", "dr", "dt", "dated", "date", "page", "pages", "sr", "item", "items",
    "number", "file", "files", "copy", "copies", "xerox", "original", "typed", "written", "write", "english", "marathi", "hindi", "front", "words",
    "word", "rs", "rupees", "only", "each", "total", "containing", "contains", "pertaining", "regarding", "sent", "given", "received", "showing",
    "details", "thereof", "respect", "name", "names", "source", "handwritten", "printed",
))

# Other names of the same paper. These are the office's own equivalences (rules of 9 December 2026) and everyday short
# forms; each group is searched as a whole when any one of its names stands in the line.
SAME_PAPER: tuple[tuple[str, ...], ...] = (
    ("bank reconciliation statement", "bank reconciliation certificate", "reconciliation bank", "bank reconciliation", "brs"),
    ("memorandum of association", "memorandum and articles", "articles of association", "moa", "aoa", "memorandum articles"),
    ("minute book", "minutes book", "minutes of the meeting", "minutes of meeting", "board meeting minutes", "minutes"),
    ("statement of amounts invested", "amounts invested", "ledger account", "ledger", "account statement", "statement of account",
     "cash transactions", "transactions done", "print-out of the transactions"),
    ("trial balance", "trail balance"),
    ("balance confirmation", "balance confirmation certificate", "confirmation of balance"),
    ("annual report", "financial statements", "financial statement", "finance statement", "balance sheet", "annual accounts", "audited accounts"),
    ("statutory register", "statutory registers", "combined register", "register of members", "register of directors"),
    ("shareholders", "share holders", "shareholding", "register of members"),
    ("contract note", "contract notes", "broker note", "brokers note"),
    ("note sheet", "notesheet", "office note", "note-sheet"),
    ("delivery challan", "delivery memo", "delivery letter"),
    ("government security", "govt security", "govt securities", "government securities", "g-sec", "goi", "g.o.i"),
    ("fax", "facsimile", "fax message"),
    ("cash transactions", "cash book", "cash account"),
    ("resignation", "resignation letter"),
    ("power of attorney", "poa"),
    ("bank statement", "statement of account", "pass book", "passbook"),
)

SEATS = {"number": 20, "near_number": 6, "mark": 12, "sheet": 12, "amount": 10, "date": 10, "words": 25, "paper": 36, "meaning": 25, "near": 16}
WEIGHT = {"number": 3.0, "mark": 3.0, "sheet": 2.0, "amount": 2.0, "paper": 2.0, "words": 1.5, "meaning": 1.5, "near": 1.4, "near_number": 1.2, "date": 1.0}
PAPERS_PER_ARTICLE = 10                      # papers that come in by their file name or title
PAPERS_OF_ONE_FILE = 2                       # ... of one file at the most, so that one big file does not fill the seats
_RRF = 12                                    # how quickly a place further down a list counts for less
ANY_MARK = re.compile(r"\b(?:ART(?:ICLE)?|EXH?(?:IBIT)?|EXB)\b[\s.\-:]*((?:[A-Z]{1,3}|\d{1,5})(?:[\s.\-/]{0,3}(?:[A-Z]{1,2}|\d{1,4})\b){0,3})", re.IGNORECASE)
_INITIALS = re.compile(r"\b(?:[A-Za-z]\.\s?){2,}(?:[A-Za-z]\b)?")
_BY_HAND = re.compile(r"hand-?\s?written[^\]]{0,90}", re.IGNORECASE)
_SHEETS = re.compile(r"\b(?:pages?|sheets?|pp?)\b\.?\s*(?:nos?\.?)?\s*:?\s*((?:\d{1,4}\s*(?:,|&|and|to|-|–|\s)\s*)*\d{1,4})", re.IGNORECASE)
_CAPITALS = re.compile(r"\b[A-Z][A-Za-z]*(?:[ \-.]{1,2}[A-Z][A-Za-z]*){2,6}")
_RUN = re.compile(r"\d(?:[ \-.,/]?\d)*")


# --------------------------------------------------------------------------- words (pure)
def fold(word: str) -> str:
    """One spelling for a word and its plural. "Securities" -> "securitie", "notes" -> "note"."""
    w = word.lower().strip("'’")
    return w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w


def skeleton(word: str) -> str | None:
    """The consonants of a longer word, double letters and a silent h taken out, so that other spellings of a name meet:
    Hoogly = Hooghly, Lloyds = Lloyd, Agarwal = Agrawal, Seth = Sheth. None for a short word (too much would meet)."""
    w = fold(word)
    if len(w) < 4 or not w.isascii() or not w.isalpha():
        return None
    s = re.sub(r"(.)\1+", r"\1", w[0] + re.sub(r"[aeiouyh]", "", w[1:]))
    return s if len(s) >= 3 else None


def words_of(text: str) -> list[str]:
    """The telling words of a text in order: initials joined ("N.D.C.C." -> "ndcc"), little words left out."""
    t = _INITIALS.sub(lambda m: " " + re.sub(r"[^A-Za-z]", "", m.group(0)) + " ", text.replace("_", " "))
    out = []
    for w in re.findall(r"[^\W\d_]{2,}", t, re.UNICODE):
        f = fold(w)
        if f not in STOP and w.lower() not in STOP and len(f) > 1:
            out.append(f)
    return out


def pairs_of(words: list[str]) -> list[str]:
    """Two telling words standing together ("cheque received"): a pair says more than its two words apart."""
    return [f"{a}+{b}" for a, b in itertools.pairwise(words) if a != b]


_FIRM = re.compile(r"\b[A-Z][A-Za-z.&]*(?:\s+(?:and\s+|&\s+)?[A-Z][A-Za-z.&]*){1,5}")


def short_forms(line: str) -> list[str]:
    """The short forms a file name may use for a firm of the line: "Home Trade Limited" / "Home Trade Company" -> ht, htl,
    htc. Only of words written with a capital, side by side."""
    out: list[str] = []
    for m in _FIRM.finditer(line):
        ws = [w for w in re.findall(r"[A-Za-z]+", m.group(0)) if w.lower() not in ("and", "of", "the", "dt", "copy", "xerox")]
        firm = [w for w in ws if w.lower() not in ("ltd", "limited", "co", "company", "pvt", "private")]
        for i in range(len(firm)):
            for j in range(i + 2, min(len(firm), i + 4) + 1):
                a = "".join(w[0] for w in firm[i:j]).lower()
                out += [a + "l", a + "pl"] + ([a] if len(a) > 2 else [])
    return list(dict.fromkeys(out))


def widen(line: str) -> tuple[list[str], list[str]]:
    """(the line's own words, the words of the other names of the same paper)."""
    own = words_of(line)
    low = " " + re.sub(r"\s+", " ", re.sub(r"[^a-z.\- ]", " ", line.lower())) + " "
    extra: list[str] = []
    for group in SAME_PAPER:
        if any(re.search(r"(?<![a-z])" + re.escape(name) + r"(?![a-z])", low) for name in group):
            for name in group:
                extra += words_of(name)
    have = set(own)
    return own, [w for w in dict.fromkeys(extra) if w not in have]


class Bm25:
    """Rare words count more, long pages do not win by length alone."""

    def __init__(self, docs: dict[Any, list[str]]):
        self.freq = {k: Counter(v) for k, v in docs.items()}
        self.len = {k: len(v) for k, v in docs.items()}
        self.avg = (sum(self.len.values()) / len(docs)) if docs else 1.0
        self.where: dict[str, list[Any]] = defaultdict(list)
        for k, c in self.freq.items():
            for w in c:
                self.where[w].append(k)
        self.n = len(docs)

    def idf(self, w: str) -> float:
        n = len(self.where.get(w, ()))
        return math.log(1 + (self.n - n + 0.5) / (n + 0.5)) if n else 0.0

    def rank(self, query: dict[str, float]) -> dict[Any, float]:
        out: dict[Any, float] = defaultdict(float)
        for w, weight in query.items():
            idf = self.idf(w)
            for k in self.where.get(w, ()):
                f = self.freq[k][w]
                out[k] += weight * idf * f * 2.2 / (f + 1.2 * (0.25 + 0.75 * self.len[k] / max(self.avg, 1)))
        return out


def _with_skeletons(words: Iterable[str]) -> list[str]:
    out = []
    for w in words:
        out.append(w)
        s = skeleton(w)
        if s:
            out.append("~" + s)
    return out


# --------------------------------------------------------------------------- numbers, marks, dates (pure)
def numbers_in_line(line: str, known: Iterable[str] = ()) -> list[str]:
    """Every number of the line worth looking for: three digits or more, not a year, not part of a date or an amount."""
    t = ascii_digits(line)
    t = re.sub(r"\b\d{1,2}\s*[./\-]\s*\d{1,2}\s*[./\-]\s*\d{2,4}\b", " ", t)                      # dates
    t = re.sub(r"\b\d{1,3}(?:,\d{2,3})+(?:\.\d+)?(?:\s*/-)?", " ", t)                                # amounts with commas
    t = re.sub(r"\b\d+\.\d+\s*%?", " ", t)                                                           # rates
    found = [re.sub(r"\D", "", k.split(":", 1)[-1]) for k in known]
    found += [re.sub(r"\D", "", m) for m in re.findall(r"\d{3,}(?:\s?[\-/]\s?\d{1,5})?", t)] + re.findall(r"\d{3,}", t)
    out = []
    for n in found:
        n = n.lstrip("0")
        if len(n) >= 3 and not (len(n) == 4 and 1985 <= int(n) <= 2015) and n not in out:
            out.append(n)
    return out[:14]


def one_digit_off(a: str, b: str) -> bool:
    return len(a) == len(b) and sum(x != y for x, y in zip(a, b, strict=True)) == 1


def mark_parts(mark: str) -> tuple[str, ...]:
    """"ART-1878-A-2" -> ("1878", "A", "2"); "Art 1878 A-2" the same."""
    return tuple(p.lstrip("0") or "0" for p in re.findall(r"[A-Z]+|\d+", mark.upper()) if p not in ("ART", "ARTICLE", "EX", "EXH", "EXHIBIT", "EXB"))


def marks_on(text: str) -> set[tuple[str, ...]]:
    return {p for m in ANY_MARK.finditer(text) if (p := mark_parts(m.group(1)))}


def sheets_in_line(line: str) -> list[int]:
    """The sheet numbers the memo gives for the article: "Page Nos. 131 to 141" -> 131 ... 141."""
    out: list[int] = []
    for m in _SHEETS.finditer(ascii_digits(line)):
        nums = re.findall(r"\d{1,4}|to|-|–", m.group(1))
        for i, n in enumerate(nums):
            if not n.isdigit():
                continue
            if i >= 2 and not nums[i - 1].isdigit() and nums[i - 2].isdigit() and 0 < int(n) - int(nums[i - 2]) <= 60:
                out += range(int(nums[i - 2]) + 1, int(n) + 1)
            else:
                out.append(int(n))
    return list(dict.fromkeys(out))[:80]


def sheets_on(raw: str) -> set[int]:
    """The numbers written by hand at the head of a paper, from the typist's notes: "[handwritten page no.:] 28"."""
    head = ascii_digits(raw[:700])
    out: set[int] = set()
    for m in _BY_HAND.finditer(head):
        piece = m.group(0)
        after = re.match(r"\]?\s*:?\s*[\"“”'‘’]?\s*(\d{1,4})\b(?!\s*[./\-]\s*\d)", head[m.end():])
        if after:
            out.add(int(after.group(1)))
        out |= {int(x) for x in re.findall(r"[\"“”'‘’(]\s*(\d{1,4})\s*[\"“”'‘’)]", piece)}
    return out


def _swap(iso: str) -> str | None:
    y, m, d = iso.split("-")
    return f"{y}-{d}-{m}" if int(d) <= 12 and d != m else None


# --------------------------------------------------------------------------- the case, made ready once
@dataclass
class Paper:
    """One paper (or one whole file) by its name, for the list Claude is shown and for the search by title."""
    book_id: int
    first: int
    last: int
    file_name: str
    kind: str                                # chargesheet / supplementary
    title: str


@dataclass
class Ready:
    pages: dict[Key, Any]
    memo: set[Key]
    papers: list[Paper]
    words: Bm25
    titles: Bm25
    runs: dict[Key, set[str]]
    marks: dict[tuple[str, ...], list[Key]]
    sheets: dict[int, list[Key]] = field(default_factory=lambda: defaultdict(list))
    month: dict[str, list[Key]] = field(default_factory=lambda: defaultdict(list))
    by_date: dict[str, list[Key]] = field(default_factory=lambda: defaultdict(list))
    by_amount: dict[int, list[Key]] = field(default_factory=lambda: defaultdict(list))


def _page_terms(raw: str) -> list[str]:
    """The words of a page for the search: each word, its spelling skeleton, the pairs, and the initials of the names
    written out on it ("Nagpur District Central Co-op." -> ndcc, as a memo writes it)."""
    text = _no_banner(raw)
    words = words_of(text)
    initials = set()
    for m in _CAPITALS.finditer(text):
        first = [w[0].lower() for w in re.findall(r"[A-Za-z]+", m.group(0))]
        initials |= {"".join(first[i:i + n]) for n in (3, 4) for i in range(len(first) - n + 1)}
    return _with_skeletons(words) + pairs_of(words) + sorted(initials)


def _no_banner(raw: str) -> str:
    """A typed page without the typist's own frame words ("Source page 3 of 71", "MARATHI TRANSLATION - TYPED COPY")."""
    t = re.sub(r"\[?\s*Source page \d+ of \d+\s*\]?", " ", raw)
    return re.sub(r"\b(?:ENGLISH|MARATHI|HINDI)\s+TRANSLATION\s*[—–-]*\s*TYPED COPY", " ", t)


def title_of(pages: dict[Key, Any], book: int, first: int, last: int, chars: int = 260) -> str:
    """What a paper says it is: the first words of its first page that has some, the typist's notes taken out."""
    for fp in range(first, min(last, first + 2) + 1):
        p = pages.get((book, fp))
        if p is None:
            continue
        t = re.sub(r"\s+", " ", _no_banner(p.text)).strip()
        if len(t) > 25:
            return t[:chars]
    return ""


def make_ready(pages: dict[Key, Any], memo: set[Key], paper_rows: list[dict[str, Any]]) -> Ready:
    """Every page and every paper of the case, made ready for the search. `paper_rows`: book_id, page_start, page_end."""
    open_pages = {k: p for k, p in pages.items() if k not in memo}
    papers: list[Paper] = []
    seen: set[tuple[int, int, int]] = set()
    last_page: dict[int, int] = {}
    for b, fp in pages:
        last_page[b] = max(last_page.get(b, 0), fp)
    first_of = {b: min(fp for bb, fp in pages if bb == b) for b in last_page}
    whole = [{"book_id": b, "page_start": first_of[b], "page_end": last_page[b]} for b in sorted(last_page)
             if next(p.book_kind for k, p in pages.items() if k[0] == b) == "supplementary"]
    for r in sorted([*paper_rows, *whole], key=lambda r: (r["book_id"], r["page_start"], r["page_end"])):
        key = (r["book_id"], r["page_start"], r["page_end"])
        first = next((fp for fp in range(r["page_start"], r["page_end"] + 1) if (r["book_id"], fp) in open_pages), None)
        if key in seen or first is None:
            continue
        seen.add(key)
        p = open_pages[(r["book_id"], first)]
        papers.append(Paper(r["book_id"], r["page_start"], r["page_end"], p.file_name, p.book_kind, title_of(open_pages, r["book_id"], first, r["page_end"])))
    ready = Ready(
        pages, memo, papers,
        words=Bm25({k: _page_terms(p.text) for k, p in open_pages.items()}),
        titles=Bm25({i: _with_skeletons((words_of(re.sub(r"\.pdf$", "", p.file_name, flags=re.I)) * 2 if p.kind == "supplementary" else []) + words_of(p.title))
                     for i, p in enumerate(papers)}),
        runs={k: {re.sub(r"\D", "", m).lstrip("0") for m in _RUN.findall(p.plain)} | {m.lstrip("0") for m in re.findall(r"\d{3,}", p.plain)} for k, p in open_pages.items()},
        marks=defaultdict(list))
    for k, p in open_pages.items():
        for m in marks_on(ascii_digits(p.text)):
            ready.marks[m].append(k)
        for n in sheets_on(p.text):
            ready.sheets[n].append(k)
        for d in p.dates:
            ready.by_date[d].append(k)
            ready.month[d[:7]].append(k)
        for a in p.amounts:
            ready.by_amount[int(a)].append(k)
    return ready


def memo_series(ready: Ready, found: Iterable[tuple[str, Iterable[Key]]]) -> set[tuple[str, ...]]:
    """The mark series of one memo, learnt from its articles already found: when the paper of item 2 bears "Art 1878
    A-2", the series ("1878", "A") is this memo's, and its next papers are looked for by it."""
    out: set[tuple[str, ...]] = set()
    of_page: dict[Key, set[tuple[str, ...]]] = defaultdict(set)
    for m, ks in ready.marks.items():
        for k in ks:
            of_page[k].add(m)
    for item_no, its_pages in found:
        n = re.sub(r"\D", "", item_no or "").lstrip("0")
        for k in its_pages:
            out |= {m[:-1] for m in of_page.get(k, set()) if n and len(m) >= 2 and m[-1] == n}
    return out


# --------------------------------------------------------------------------- the search
def neighbours(found: list[tuple[int, list[Key]]], position: int) -> list[Key]:
    """Pages round the papers found for the nearest articles of the same memo. `found`: (place in the memo, its pages);
    `position`: the article's own place. The nearest article counts first; its own pages, then one page away, two ..."""
    out: list[Key] = []
    before = max((f for f in found if f[0] < position), key=lambda f: f[0], default=None)
    after = min((f for f in found if f[0] > position), key=lambda f: f[0], default=None)
    for step in range(0, 9):
        for side, f in ((1, before), (-1, after)):
            if f is None or not f[1]:
                continue
            for k in {max(f[1]) if side == 1 else min(f[1])}:
                out += [(k[0], k[1] + side * step)] + ([(k[0], k[1] - side * step)] if step and step <= 3 else [])
    return list(dict.fromkeys(out))


def gather(item: dict[str, Any], keys: dict[str, Any], ready: Ready, meaning: list[Key], series: Iterable[tuple[str, ...]] = (),
           limit: int = 60, near_pages: Iterable[Key] = ()) -> tuple[list[Key], list[dict[str, Any]], list[int]]:
    """The pages for one article: (pages in file order, the search record of each, the papers that came in by title)."""
    line = ascii_digits(field_text(item["description"] or ""))
    lists: dict[str, list[Key]] = {}
    why: dict[Key, list[str]] = defaultdict(list)

    def put(way: str, ranked: list[Key], reason: Any) -> None:
        kept = [k for k in dict.fromkeys(ranked) if k in ready.pages and k not in ready.memo][: SEATS[way]]
        lists[way] = kept
        for k in kept:
            why[k].append(reason(k) if callable(reason) else reason)

    own, other = widen(line)
    query: dict[str, float] = {}
    for w in _with_skeletons(dict.fromkeys(own)):
        query[w] = 0.45 if w.startswith("~") else 1.0
    for w in pairs_of(own):
        query[w] = 0.8
    for w in [*other, *short_forms(line)]:
        query.setdefault(w, 0.5)
    by_words = ready.words.rank(query)

    # G1, G2 numbers
    numbers = numbers_in_line(line, [n["written"] or n["norm"] for n in keys["numbers"]])
    hit: dict[Key, float] = defaultdict(float)
    near: dict[Key, float] = defaultdict(float)
    which: dict[Key, list[str]] = defaultdict(list)
    for n in numbers:
        pattern = re.compile(r"(?<![0-9])0*" + r"[ \-.,/]?".join(n) + r"(?![0-9])")
        on = [k for k, runs in ready.runs.items() if n in runs or (len(n) >= 4 and any(n in r for r in runs if len(r) > len(n)) and pattern.search(ready.pages[k].plain))]
        for k in on:
            hit[k] += len(n) / (1 + math.log(1 + len(on)))
            which[k].append(n)
        if len(n) >= 6:
            for k, runs in ready.runs.items():
                if k not in on and any(one_digit_off(n, r) or (len(r) == 5 and n.endswith(r)) for r in runs):
                    near[k] += 1
    put("number", sorted(hit, key=lambda k: (-hit[k], -by_words.get(k, 0), k)), lambda k: "number " + ", ".join(which[k][:3]))
    put("near_number", sorted(near, key=lambda k: (-near[k], -by_words.get(k, 0), k)), "a number with one digit different, or its last digits")

    # G3 marks: the line's own, and the memo's series with this item's number
    item_no = re.sub(r"\D", "", item.get("item_no_as_written") or "").lstrip("0")
    wanted = marks_on(line) | {(*s, item_no) for s in series if item_no}
    put("mark", [k for m in sorted(wanted) for k in ready.marks.get(m, [])], "exhibit / article mark")

    # G9 the sheet numbers the memo gives; G10 round the papers of the neighbouring articles
    sheet: dict[Key, float] = defaultdict(float)
    for sheet_no in sheets_in_line(line):
        for k in ready.sheets.get(sheet_no, []):
            sheet[k] += 1
    put("sheet", sorted(sheet, key=lambda k: (-by_words.get(k, 0), k)), "the sheet number the memo gives, written by hand on the paper")
    put("near", list(near_pages), "beside the paper of a neighbouring article of the memo")

    # G4 amounts (the same rupees, paise or not)
    amt: dict[Key, float] = defaultdict(float)
    for a in keys["amounts"]:
        if Decimal(a) >= 100:
            for k in ready.by_amount.get(int(a), []):
                amt[k] += 1
    put("amount", sorted(amt, key=lambda k: (-amt[k], -by_words.get(k, 0), k)), "the same amount")

    # G5 dates: the same date, day and month changed over, the same month
    when: dict[Key, float] = defaultdict(float)
    dates = set(keys["dates"]) | set(keys.get("period") or [])
    for d in dates:
        for k in ready.by_date.get(d, []):
            when[k] += 3
        if (s := _swap(d)) is not None:
            for k in ready.by_date.get(s, []):
                when[k] += 1.5
        for k in ready.month.get(d[:7], []):
            when[k] += 0.5
    top = max(by_words.values(), default=1.0) or 1.0
    put("date", sorted(when, key=lambda k: (-(when[k] + 4 * by_words.get(k, 0) / top), k)), "the date, its month, or day and month changed over")

    # G6 words, G8 meaning
    put("words", sorted(by_words, key=lambda k: (-by_words[k], k)), "the words of the line")
    put("meaning", meaning, "near in meaning")

    # G7 papers, by the name of the file and the title of the paper
    by_title = ready.titles.rank(query)
    papers: list[int] = []
    of_file: Counter[int] = Counter()
    for i in sorted(by_title, key=lambda i: (-by_title[i], i)):
        b = ready.papers[i].book_id
        if len(papers) < PAPERS_PER_ARTICLE and of_file[b] < PAPERS_OF_ONE_FILE:
            papers.append(i)
            of_file[b] += 1
    from_papers: list[Key] = []
    for i in papers:
        p = ready.papers[i]
        inside = [(p.book_id, fp) for fp in range(p.first, p.last + 1) if (p.book_id, fp) in ready.pages and (p.book_id, fp) not in ready.memo]
        best = sorted(inside, key=lambda k: (-by_words.get(k, 0), k))[:2]
        from_papers += [*inside[:3], *best]
    put("paper", from_papers, "a paper whose file name or title reads like the line")

    score: dict[Key, float] = defaultdict(float)
    for way, ks in lists.items():
        for i, k in enumerate(ks):
            score[k] += WEIGHT[way] / (_RRF + i)
    # first of all the best of every way of looking, then the best over all ways together
    sure: list[Key] = []
    for depth in range(3):
        for way in WEIGHT:
            ks = lists.get(way, [])
            if depth < len(ks) and ks[depth] not in sure:
                sure.append(ks[depth])
    ranked = list(dict.fromkeys([*sure, *sorted(score, key=lambda k: (-score[k], k))]))
    # seats left over go to the next pages by the words of the line, then by meaning: room is never left empty
    more = [k for k in [*sorted(by_words, key=lambda k: (-by_words[k], k))[: 2 * limit], *meaning] if k in ready.pages and k not in ready.memo]
    for k in more if ranked else ():
        if len(ranked) >= limit:
            break
        if k not in score:
            score[k] = 0.0
            ranked.append(k)
            why[k].append("further down the list by the words of the line or by meaning")
    if not ranked:                                            # never an article with no pages: the opening page of every paper
        ranked = [(p.book_id, p.first) for p in ready.papers if (p.book_id, p.first) in ready.pages and (p.book_id, p.first) not in ready.memo]
    best_pages = ranked[:limit]
    chosen = set(best_pages)
    for b, fp in best_pages[: limit // 3]:                    # G11 the page after each of the best
        nxt = (b, fp + 1)
        if nxt in ready.pages and nxt not in ready.memo and nxt not in chosen:
            chosen.add(nxt)
            why[nxt].append("the page after a likely page")
    record = [{"book_id": k[0], "page": k[1], "score": round(100 * score.get(k, 0), 1), "why": "; ".join(dict.fromkeys(why.get(k) or ["the opening page of a paper"]))}
              for k in sorted(chosen)]
    return sorted(chosen), record, papers


def catalogue(ready: Ready, chars: int = 110) -> str:
    """Every paper of the case in one line each, so that the reader can ask for one that was not handed over."""
    out = []
    for p in ready.papers:
        where = f"page {p.first}" if p.first == p.last else f"pages {p.first}-{p.last}"
        out.append(f"book {p.book_id} {where} | {p.file_name} | {p.title[:chars]}")
    return "\n".join(out)

