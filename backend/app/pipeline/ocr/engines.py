"""OCR engines behind one interface (architecture 6.2; prompts Steps 5 and 6).

Every engine returns the same shape: the page text, one entry per word with its confidence and its box
(as fractions of the page, so readings made at different resolutions can be aligned), the engine version
and the language setting. Readings are stored side by side in page_ocr; none ever overwrites another.

  pdftext    the text layer of a typed / born-digital PDF (no OCR; an independent reading)
  tesseract  engine 1 (TSV output: word boxes and confidence)
  paddle     engine 2 candidate: PaddleOCR models through ONNX Runtime (RapidOCR), as ALIP v2 runs them
  easyocr    engine 2 fallback
  (claude)   a third reading of hard pages by a language model is DESIGNED (the database accepts engine
             'claude') but NOT BUILT: it would send page images to an outside service, which the project
             rules forbid until the advocate decides otherwise. See docs/DECISIONS.md, D-09.

Which second engine to use is OPEN DECISION 7: it must be chosen by measuring on real scans
(scripts/ocr_benchmark.py). Nothing here claims an accuracy figure.
"""

from __future__ import annotations

import csv
import io
import threading
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pymupdf


@dataclass
class Word:
    t: str
    c: float                # confidence 0-100
    x: float
    y: float
    w: float
    h: float                # box as fractions of the page width / height
    line: int = 0
    block: int = 0

    def as_json(self) -> dict[str, Any]:
        return {"t": self.t, "c": round(self.c, 1), "x": round(self.x, 4), "y": round(self.y, 4),
                "w": round(self.w, 4), "h": round(self.h, 4), "line": self.line, "block": self.block}


@dataclass
class Reading:
    engine: str
    text: str
    words: list[Word] = field(default_factory=list)
    engine_version: str = ""
    lang: str = ""
    raw: str | None = None          # raw engine output (TSV for Tesseract), kept on disk

    @property
    def avg_confidence(self) -> float | None:
        return round(sum(w.c for w in self.words) / len(self.words), 2) if self.words else None


class EngineUnavailable(RuntimeError):
    """The engine is not installed on this machine. Reported, never silently skipped."""


def geometric_lines(words: list[Word]) -> list[list[Word]]:
    """Words grouped into the lines a reader sees: by their height on the page, left to right.

    An OCR engine often puts the columns of a table into separate blocks (all serial numbers, then all titles,
    then all page numbers). Grouping by position instead gives each ROW of the table as one line, which is what
    the index reader, the form reader and the seizure-list reader need. Found on the first real OCR run."""
    if not words:
        return []
    ordered = sorted(words, key=lambda w: w.y + w.h / 2)
    heights = sorted(w.h for w in words if w.h > 0)
    tolerance = (heights[len(heights) // 2] if heights else 0.01) * 0.6
    lines: list[list[Word]] = [[ordered[0]]]
    for w in ordered[1:]:
        last = lines[-1]
        centre = sum(x.y + x.h / 2 for x in last) / len(last)
        if abs((w.y + w.h / 2) - centre) <= tolerance:
            last.append(w)
        else:
            lines.append([w])
    return [sorted(line, key=lambda w: w.x) for line in lines]


def words_to_text(words: list[Word]) -> str:
    return "\n".join(" ".join(w.t for w in line) for line in geometric_lines(words))


# --------------------------------------------------------------------------- pdftext
MIN_TEXT_LAYER_CHARS = 20


def has_usable_text_layer(pdf_page: pymupdf.Page) -> bool:
    """Does the page's own text amount to something to read? A page with a stamp, a page number or two words in its
    text layer has none: it must be read from its picture like a scan."""
    return sum(len(w[4]) for w in pdf_page.get_text("words")) >= MIN_TEXT_LAYER_CHARS


def read_pdftext(pdf_page: pymupdf.Page, image_path: Path | None, lang: str) -> Reading | None:
    raw = pdf_page.get_text("words")          # x0, y0, x1, y1, word, block, line, word_no
    if sum(len(w[4]) for w in raw) < MIN_TEXT_LAYER_CHARS:
        return None                           # no usable text layer: this page needs real OCR
    pw, ph = pdf_page.rect.width or 1.0, pdf_page.rect.height or 1.0
    words = [Word(w[4], 100.0, w[0] / pw, w[1] / ph, (w[2] - w[0]) / pw, (w[3] - w[1]) / ph, int(w[6]), int(w[5]))
             for w in raw if w[4].strip()]
    return Reading("pdftext", words_to_text(words), words, f"pymupdf {pymupdf.VersionBind}", "text-layer")


def is_typed_page(pdf_page: pymupdf.Page) -> bool:
    """Is this page TYPED: its words are real, visible text drawn by the file itself, not a picture of paper?

    On such a page the text layer is exact (it is what the page shows), so OCR can only do worse than it and a
    comparison with OCR raises nothing but false alarms ("1 to 3" against "1103"). Three things must all hold:
      * no image covers most of the page (a scan with a searchable layer is a picture: its layer is itself OCR);
      * the text is visible (a scanner's OCR layer is written invisibly over the picture);
      * the text is readable Unicode (a broken font mapping gives private-use or replacement characters).
    NOT COVERED: a page typed in a legacy non-Unicode Indian font (its letters are stored as Latin codes) passes
    these tests and reads as nonsense. Switch ALIP_OCR_TRUST_TYPED_TEXT off for such a file."""
    area = abs(pdf_page.rect) or 1.0
    if any(abs(pymupdf.Rect(i["bbox"]) & pdf_page.rect) / area > 0.5 for i in pdf_page.get_image_info()):
        return False
    visible = hidden = 0
    for span in pdf_page.get_texttrace():
        n = len(span.get("chars", ()))
        if span.get("type") == 3 or span.get("opacity", 1) == 0:     # render mode 3 = neither filled nor stroked
            hidden += n
        else:
            visible += n
    chars = [c for c in pdf_page.get_text() if not c.isspace()]
    broken = sum(1 for c in chars if c == "�" or unicodedata.category(c) in ("Co", "Cn", "Cc"))
    return visible >= 20 and hidden <= visible * 0.02 and broken <= len(chars) * 0.01


# --------------------------------------------------------------------------- tesseract
def parse_tesseract_tsv(tsv: str, width: int, height: int) -> list[Word]:
    """Tesseract TSV -> words. Level 5 rows are words; conf -1 marks structure rows."""
    words = []
    for row in csv.DictReader(io.StringIO(tsv), delimiter="\t", quoting=csv.QUOTE_NONE):
        try:
            if int(row["level"]) != 5:
                continue
            text, conf = (row.get("text") or "").strip(), float(row["conf"])
            if not text or conf < 0:
                continue
            words.append(Word(text, conf, int(row["left"]) / width, int(row["top"]) / height,
                              int(row["width"]) / width, int(row["height"]) / height,
                              int(row["par_num"]) * 1000 + int(row["line_num"]), int(row["block_num"])))
        except (KeyError, ValueError, TypeError):
            continue
    return words


def read_tesseract(pdf_page: pymupdf.Page, image_path: Path | None, lang: str) -> Reading | None:
    try:
        import pytesseract
        from PIL import Image
    except ImportError as exc:
        raise EngineUnavailable("pytesseract / pillow are not installed (pip install '.[ocr]')") from exc
    if image_path is None:
        return None
    try:
        version = str(pytesseract.get_tesseract_version())
        installed = set(pytesseract.get_languages(config=""))
    except Exception as exc:
        raise EngineUnavailable("the tesseract program is not installed or not on PATH") from exc
    wanted = lang.split("+")
    usable = [code for code in wanted if code in installed]
    if not usable:
        raise EngineUnavailable(f"none of the Tesseract languages {wanted} is installed (installed: {sorted(installed)})")
    with Image.open(image_path) as img:
        tsv = pytesseract.image_to_data(img, lang="+".join(usable), output_type=pytesseract.Output.STRING)
        words = parse_tesseract_tsv(tsv, img.width, img.height)
    return Reading("tesseract", words_to_text(words), words, f"tesseract {version}", "+".join(usable), raw=tsv)


# --------------------------------------------------------------------------- neural engines
def _line_to_words(text: str, box: list[list[float]], conf: float, width: int, height: int, line_no: int) -> list[Word]:
    """A neural engine returns one box per text LINE. Split it into words, sharing the box along the line
    in proportion to each word's length, so the words can be aligned with Tesseract's word boxes."""
    xs, ys = [p[0] for p in box], [p[1] for p in box]
    x0, y0, x1, y1 = min(xs), min(ys), max(xs), max(ys)
    parts = text.split()
    total = sum(len(p) for p in parts) + max(len(parts) - 1, 0)
    out, cursor = [], 0
    for p in parts:
        wx = x0 + (x1 - x0) * cursor / max(total, 1)
        ww = (x1 - x0) * len(p) / max(total, 1)
        out.append(Word(p, conf, wx / width, y0 / height, ww / width, (y1 - y0) / height, line_no, 0))
        cursor += len(p) + 1
    return out


def read_paddle(pdf_page: pymupdf.Page, image_path: Path | None, lang: str) -> Reading | None:
    try:
        import rapidocr
        from PIL import Image
    except ImportError as exc:
        raise EngineUnavailable("rapidocr is not installed (pip install '.[ocr-paddle]')") from exc
    if image_path is None:
        return None
    engine = _cached("paddle", rapidocr.RapidOCR)
    with Image.open(image_path) as img:
        width, height = img.width, img.height
    result = engine(str(image_path))
    boxes, txts, scores = getattr(result, "boxes", None), getattr(result, "txts", None), getattr(result, "scores", None)
    words: list[Word] = []
    if boxes is not None and txts:
        for i, (box, txt, score) in enumerate(zip(boxes, txts, scores or [], strict=False)):
            words += _line_to_words(str(txt), [list(map(float, p)) for p in box], float(score) * 100, width, height, i)
    return Reading("paddle", words_to_text(words), words, f"rapidocr {getattr(rapidocr, '__version__', '?')}", "auto")


def read_easyocr(pdf_page: pymupdf.Page, image_path: Path | None, lang: str) -> Reading | None:
    try:
        import easyocr
        from PIL import Image
    except ImportError as exc:
        raise EngineUnavailable("easyocr is not installed (pip install '.[ocr-easyocr]')") from exc
    if image_path is None:
        return None
    codes = {"eng": "en", "hin": "hi", "mar": "mr"}             # EasyOCR has no Gujarati model: reported in docs
    langs = [codes[c] for c in lang.split("+") if c in codes] or ["en"]
    reader = _cached("easyocr:" + ",".join(langs), lambda: easyocr.Reader(langs, gpu=False))
    with Image.open(image_path) as img:
        width, height = img.width, img.height
    words: list[Word] = []
    for i, (box, txt, score) in enumerate(reader.readtext(str(image_path))):
        words += _line_to_words(str(txt), [list(map(float, p)) for p in box], float(score) * 100, width, height, i)
    return Reading("easyocr", words_to_text(words), words, f"easyocr {getattr(easyocr, '__version__', '?')}", "+".join(langs))


_instances = threading.local()


def _cached(key: str, factory: Callable[[], Any]) -> Any:
    """One loaded model per THREAD: the OCR stage reads several pages side by side, and a model object is not
    promised to be safe to call from two threads at once."""
    store: dict[str, Any] = _instances.__dict__.setdefault("models", {})
    if key not in store:
        store[key] = factory()
    return store[key]


EngineFn = Callable[[pymupdf.Page, Path | None, str], Reading | None]

# Engines that read the PDF itself, not the page image. They run in the thread that opened the file.
NEEDS_PDF_PAGE = {"pdftext"}

# The registry. Tests replace an entry with a deterministic stand-in; production never does.
ENGINES: dict[str, EngineFn] = {
    "pdftext": read_pdftext,
    "tesseract": read_tesseract,
    "paddle": read_paddle,
    "easyocr": read_easyocr,
}
