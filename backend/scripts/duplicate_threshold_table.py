"""Near-duplicate threshold table for one case (prompts Step 10 item 3): threshold against pairs found.

    ALIP_DATABASE_URL=... python scripts/duplicate_threshold_table.py "<case label>" [--sample 20]

The 0.90 threshold in the specification is a starting guess. This prints, for thresholds 0.70 to 0.99, how
many page pairs of the case would be linked, and lists sample pairs at each level so that a person can look
at them (page viewer) and decide. It READS the database; it changes nothing. The decision is the user's:
set ALIP_NEAR_DUPLICATE_THRESHOLD afterwards and record the measurement in docs/DECISIONS.md.

NOT RUN on real pages in the build (no real case has been loaded into v3 yet).
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from rapidfuzz import fuzz

from app.db.session import one, rows, unit_of_work
from app.domain.text import norm_for_compare
from app.pipeline.common import READING_ORDER


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    sample = int(sys.argv[sys.argv.index("--sample") + 1]) if "--sample" in sys.argv else 20
    order = "ARRAY[" + ",".join(f"'{e}'" for e in READING_ORDER) + "]"
    with unit_of_work("system:script") as conn:
        case = one(conn, "SELECT id FROM court_case WHERE label = :l", {"l": sys.argv[1]})
        if case is None:
            print("no such case")
            return 2
        pages = rows(conn, f"""
            SELECT DISTINCT ON (p.id) p.book_id, p.file_page, o.text FROM page p JOIN book b ON b.id = p.book_id
            JOIN page_ocr o ON o.page_id = p.id WHERE b.case_id = :c AND NOT p.is_blank
            ORDER BY p.id, array_position({order}, o.engine)""", {"c": case["id"]})
    for p in pages:
        p["norm"] = norm_for_compare(p["text"] or "")
    pages = [p for p in pages if len(p["norm"]) >= 200]
    pages.sort(key=lambda p: (p["book_id"], p["file_page"]))
    pairs = []
    for i, a in enumerate(pages):
        for b in pages[:i]:
            if 0.8 <= len(b["norm"]) / len(a["norm"]) <= 1.25:
                score = fuzz.ratio(a["norm"], b["norm"], score_cutoff=70)
                if score:
                    pairs.append((score / 100, a, b))
    print(f"{len(pages)} pages with text, {len(pairs)} pairs at 0.70 or above\n")
    print("threshold   pairs")
    for t in (0.70, 0.75, 0.80, 0.85, 0.88, 0.90, 0.92, 0.95, 0.97, 0.99):
        print(f"   {t:.2f}   {sum(1 for s, _, _ in pairs if s >= t):6}")
    print(f"\n{sample} pairs to look at, spread over the range (similarity, later page, earlier page):")
    pairs.sort(key=lambda x: x[0])
    step = max(len(pairs) // sample, 1)
    for s, a, b in pairs[::step][:sample]:
        print(f"  {s:.3f}   book {a['book_id']} p. {a['file_page']:<5}  ~  book {b['book_id']} p. {b['file_page']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
