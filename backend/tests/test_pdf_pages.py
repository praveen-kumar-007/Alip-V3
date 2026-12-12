"""PDF pages from HTML sections, safely (8 December 2026: one export's layout never ended on a real case). SYNTHETIC text."""

from __future__ import annotations

import pymupdf
import pytest

from app.services import pdf_pages

CSS = "body{font-family:sans-serif;font-size:8pt} table{border-collapse:collapse;width:100%} td{border:0.5pt solid #444;padding:2pt}"


def table(n: int) -> str:
    return "<table>" + "".join(f"<tr><td>row {i}</td><td>{'synthetic words ' * 20}</td></tr>" for i in range(n)) + "</table>"


def test_sections_follow_one_another_and_every_row_is_on_a_page() -> None:
    pdf = pdf_pages.html_sections_to_pdf(["<h1>Title</h1><p>notes</p>", "<h2>A</h2>" + table(408), "<h2>B</h2><p>None.</p>"], CSS)
    with pymupdf.open(stream=pdf, filetype="pdf") as doc:
        text = " ".join(" ".join(p.get_text().split()) for p in doc)
        assert 1 < doc.page_count < 200
    assert "Title" in text and "row 0" in text and "row 407" in text and text.index("row 407") < text.rindex("None.")


def test_a_file_never_runs_past_the_page_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(pdf_pages, "MAX_PAGES", 2)
    with pytest.raises(pdf_pages.PdfTooLong, match="more than 2 pages"):
        pdf_pages.html_sections_to_pdf([table(500)], CSS)
