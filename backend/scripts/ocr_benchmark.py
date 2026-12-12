"""Measure OCR engines on YOUR pages (prompts Step 6; open decision 7). Nothing is chosen from memory.

    python scripts/ocr_benchmark.py <folder> [--engines tesseract,paddle,easyocr] [--langs eng+hin+mar+guj] [--dpi 300]

<folder> holds page images or one-page PDFs, and for the pages that have a hand-checked reference a text file
of the same name with the suffix .ref.txt (the USER supplies the reference text; this script never writes it).

For every engine and page it prints: seconds, peak memory of this process, words read, mean confidence, and
- when a reference exists - the character error rate and the digit accuracy against it. Totals at the end.
An engine that is not installed is reported as unavailable; it is not skipped silently.

Keep the folder OUT of git if the pages are privileged (the repository ignores *.pdf and data/).
This script has NOT been run in the build: no OCR engine is installed on the development machine.
"""

from __future__ import annotations

import re
import sys
import time
import tracemalloc
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pymupdf
from rapidfuzz.distance import Levenshtein

from app.domain.text import ascii_digits, norm_for_compare
from app.pipeline.ocr.engines import ENGINES, EngineUnavailable


def cer(reference: str, reading: str) -> float:
    ref, got = norm_for_compare(reference), norm_for_compare(reading)
    return Levenshtein.distance(ref, got) / max(len(ref), 1)


def digit_accuracy(reference: str, reading: str) -> float | None:
    want = re.findall(r"[0-9]+", ascii_digits(reference))
    have = set(re.findall(r"[0-9]+", ascii_digits(reading)))
    return sum(1 for d in want if d in have) / len(want) if want else None


def main() -> int:
    args = sys.argv[1:]
    if not args:
        print(__doc__)
        return 2
    folder = Path(args[0])
    opt = dict(zip(args[1::2], args[2::2], strict=False))
    engines = opt.get("--engines", "tesseract,paddle,easyocr").split(",")
    langs, dpi = opt.get("--langs", "eng+hin+mar+guj"), int(opt.get("--dpi", "300"))
    pages = sorted(p for p in folder.iterdir() if p.suffix.lower() in (".png", ".jpg", ".jpeg", ".pdf"))
    if not pages:
        print("no page images or PDFs in", folder)
        return 2
    totals: dict[str, dict[str, float]] = {e: {"pages": 0, "seconds": 0.0, "cer": 0.0, "cer_n": 0, "dig": 0.0, "dig_n": 0} for e in engines}
    print(f"{'engine':10} {'page':32} {'sec':>7} {'peakMB':>7} {'words':>6} {'conf':>6} {'CER':>7} {'digits':>7}")
    for page in pages:
        image = page
        if page.suffix.lower() == ".pdf":
            image = page.with_suffix(".bench.png")
            with pymupdf.open(page) as doc:
                doc[0].get_pixmap(dpi=dpi).save(image)
        ref_file = page.with_suffix(".ref.txt")
        reference = ref_file.read_text(encoding="utf-8") if ref_file.exists() else None
        with pymupdf.open(page if page.suffix.lower() == ".pdf" else image) as doc:
            for engine in engines:
                if engine not in ENGINES:
                    print(f"{engine:10} unknown engine")
                    continue
                tracemalloc.start()
                started = time.perf_counter()
                try:
                    reading = ENGINES[engine](doc[0], image, langs)
                except EngineUnavailable as exc:
                    print(f"{engine:10} UNAVAILABLE: {exc}")
                    tracemalloc.stop()
                    continue
                seconds = time.perf_counter() - started
                peak = tracemalloc.get_traced_memory()[1] / 1e6
                tracemalloc.stop()
                if reading is None:
                    print(f"{engine:10} {page.name[:32]:32} no reading")
                    continue
                c = cer(reference, reading.text) if reference else None
                d = digit_accuracy(reference, reading.text) if reference else None
                t = totals[engine]
                t["pages"] += 1
                t["seconds"] += seconds
                if c is not None:
                    t["cer"] += c
                    t["cer_n"] += 1
                if d is not None:
                    t["dig"] += d
                    t["dig_n"] += 1
                print(f"{engine:10} {page.name[:32]:32} {seconds:7.2f} {peak:7.1f} {len(reading.words):6} "
                      f"{reading.avg_confidence or 0:6.1f} {'' if c is None else f'{c:7.3f}':>7} {'' if d is None else f'{d:7.3f}':>7}")
    print("\nTOTALS (python-heap peak only; watch the process in `docker stats` for the real memory of a neural engine)")
    for e, t in totals.items():
        if t["pages"]:
            print(f"{e:10} pages {int(t['pages'])}  sec/page {t['seconds'] / t['pages']:.2f}  "
                  f"mean CER {t['cer'] / t['cer_n']:.3f} on {int(t['cer_n'])} pages" if t["cer_n"] else
                  f"{e:10} pages {int(t['pages'])}  sec/page {t['seconds'] / t['pages']:.2f}  no reference pages")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
