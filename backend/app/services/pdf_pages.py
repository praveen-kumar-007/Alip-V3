"""HTML sections laid out as PDF pages, safely (8 December 2026).

Why. PyMuPDF's Story was given the whole export as one HTML text and asked for pages until it said it was done. On the
Nagpur case the list "not supplied" (408 rows, notes before the table, a second heading after it) never said so: the
layout kept asking for pages without end, the request ran until the web proxy cut it at 120 seconds, and the export
failed. The same table laid out by itself ends at 27 pages. So:

  * every section is laid out as a Story of its own, one after another on the same pages;
  * a page on which a section places NOTHING although it says it has more is not asked for again: that section stops
    there and says so on the page, instead of looping;
  * a file never has more than MAX_PAGES pages: past that the export is refused with a clear reason.
"""

from __future__ import annotations

import io

import pymupdf

MAX_PAGES = 1500
MARGIN = 30
GAP = 6


class PdfTooLong(RuntimeError):
    pass


def html_sections_to_pdf(sections: list[str], css: str, *, landscape: bool = True) -> bytes:
    media = pymupdf.paper_rect("a4-l" if landscape else "a4")
    area = media + pymupdf.Rect(MARGIN, MARGIN, -MARGIN, -MARGIN)
    out = io.BytesIO()
    writer = pymupdf.DocumentWriter(out)
    device = writer.begin_page(media)
    pages, top = 1, area.y0

    def new_page() -> None:
        nonlocal device, pages, top
        writer.end_page()
        pages += 1
        if pages > MAX_PAGES:
            writer.close()
            raise PdfTooLong(f"The file would have more than {MAX_PAGES} pages. Export a smaller selection.")
        device = writer.begin_page(media)
        top = area.y0

    for html_text in sections:
        if not html_text.strip():
            continue
        story = pymupdf.Story(html=html_text, user_css=css)
        while True:
            if area.y1 - top < 24:                                  # too little room left on this page to start anything
                new_page()
            where = pymupdf.Rect(area.x0, top, area.x1, area.y1)
            more, placed_area = story.place(where)
            story.draw(device)
            filled = pymupdf.Rect(placed_area)
            placed = not filled.is_empty and filled.height > 0.5
            if not more:
                top = (filled.y1 if placed else top) + GAP
                break
            if not placed and top == area.y0:
                # nothing fits even on an empty page, yet the layout says there is more: stop this section, never loop
                break
            new_page()
    writer.end_page()
    writer.close()
    return out.getvalue()
