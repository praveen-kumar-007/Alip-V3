"""Align two OCR readings of one page word by word, BY POSITION (architecture 6.2, step 2), and list where
they differ. Pure functions; unit-tested in tests/test_ocr_align.py.

Why by position and not by string order: two engines split lines and columns differently, so the same
word can sit at a different index in each text. Its place on the page is the stable thing.
"""

from __future__ import annotations

import bisect
import re
from dataclasses import dataclass

from app.domain.text import has_digit, norm_for_compare
from app.pipeline.ocr.engines import Word, geometric_lines

_EDGE_PUNCT = re.compile(r"^[\W_]+|[\W_]+$", re.UNICODE)


def comparable(word: str) -> str:
    """What is compared: case, spacing, script of digits and punctuation at the edges are ignored, so
    'Rs.' and 'Rs' agree. Punctuation INSIDE a token is kept ('5,59,419.44' is not '559419.44')."""
    return _EDGE_PUNCT.sub("", norm_for_compare(word))


@dataclass(frozen=True)
class Disagreement:
    reading_1: str
    reading_2: str
    box: str                 # 'x,y,w,h' as fractions of the page
    is_digit: bool


@dataclass(frozen=True)
class Comparison:
    aligned: int             # word pairs found at the same place
    agreeing: int
    digit_pairs: int
    digit_agreeing: int
    only_in_1: int
    only_in_2: int
    disagreements: list[Disagreement]

    @property
    def word_agreement(self) -> float | None:
        total = self.aligned + self.only_in_1 + self.only_in_2
        return self.agreeing / total if total else None

    @property
    def digit_agreement(self) -> float | None:
        return self.digit_agreeing / self.digit_pairs if self.digit_pairs else None


def _overlap(a: Word, b: Word) -> float:
    """Intersection over the smaller box: tolerant of one engine drawing a tighter box than the other."""
    ix = min(a.x + a.w, b.x + b.w) - max(a.x, b.x)
    iy = min(a.y + a.h, b.y + b.h) - max(a.y, b.y)
    if ix <= 0 or iy <= 0:
        return 0.0
    smaller = min(a.w * a.h, b.w * b.h)
    return (ix * iy) / smaller if smaller > 0 else 0.0


def _line_strings(words: list[Word]) -> list[tuple[float, float, str]]:
    """(top, bottom, the line's characters with every space and edge punctuation removed) for each line of a reading."""
    out = []
    for line in geometric_lines(words):
        text = "".join(re.sub(r"\s+", "", norm_for_compare(w.t)) for w in line)
        out.append((min(w.y for w in line), max(w.y + w.h for w in line), text))
    return out


def _written_on_line(word: Word, other_lines: list[tuple[float, float, str]]) -> bool:
    """Do the other reading's lines AT THIS HEIGHT contain this word's characters, in this order? Two engines often
    cut a line into words differently; that is not a different reading. A changed digit still fails this test."""
    text = comparable(word.t)
    if not text:
        return True
    centre = word.y + word.h / 2
    return any(top - word.h * 0.5 <= centre <= bottom + word.h * 0.5 and text in line for top, bottom, line in other_lines)


def _box(w: Word) -> str:
    return f"{w.x:.4f},{w.y:.4f},{w.w:.4f},{w.h:.4f}"


def compare_readings(words_1: list[Word], words_2: list[Word], min_overlap: float = 0.30) -> Comparison:
    """Pair each word of reading 1 with the word of reading 2 that overlaps it most (above min_overlap).

    * a pair with the same comparable text agrees;
    * a pair with different text is a disagreement;
    * a word with no partner is a disagreement against '' ONLY if it holds a digit (a number one engine saw
      and the other did not must reach a person); other unpaired words are counted, not listed.
    """
    lines_1, lines_2 = _line_strings(words_1), _line_strings(words_2)
    order = sorted(range(len(words_2)), key=lambda i: words_2[i].y + words_2[i].h / 2)
    centres = [words_2[i].y + words_2[i].h / 2 for i in order]
    used: set[int] = set()
    aligned = agreeing = digit_pairs = digit_agreeing = only_1 = 0
    out: list[Disagreement] = []
    for a in words_1:
        centre, reach = a.y + a.h / 2, max(a.h, 0.004) * 1.5
        lo, hi = bisect.bisect_left(centres, centre - reach), bisect.bisect_right(centres, centre + reach)
        best, best_score = -1, min_overlap
        for k in range(lo, hi):
            j = order[k]
            if j in used:
                continue
            score = _overlap(a, words_2[j])
            if score > best_score:
                best, best_score = j, score
        if best < 0:
            if _written_on_line(a, lines_2):
                aligned += 1                                      # the other engine has these characters, joined to a neighbour
                agreeing += 1
                digit_pairs += has_digit(a.t)
                digit_agreeing += has_digit(a.t)
                continue
            only_1 += 1
            if has_digit(a.t):
                out.append(Disagreement(a.t, "", _box(a), True))
            continue
        used.add(best)
        b = words_2[best]
        aligned += 1
        digit = has_digit(a.t) or has_digit(b.t)
        # the same characters split differently ("No.984100" against "No." "984100") are the same reading
        same = comparable(a.t) == comparable(b.t) or (_written_on_line(a, lines_2) and _written_on_line(b, lines_1))
        digit_pairs += digit
        if same:
            agreeing += 1
            digit_agreeing += digit
        else:
            out.append(Disagreement(a.t, b.t, _box(a), digit))
    only_2 = 0
    for j, b in enumerate(words_2):
        if j not in used:
            if _written_on_line(b, lines_1):
                aligned += 1
                agreeing += 1
                digit_pairs += has_digit(b.t)
                digit_agreeing += has_digit(b.t)
                continue
            only_2 += 1
            if has_digit(b.t):
                out.append(Disagreement("", b.t, _box(b), True))
    return Comparison(aligned, agreeing, digit_pairs, digit_agreeing, only_1, only_2, out)
