"""SYNTHETIC test papers. Nothing here is a real case paper, and nothing here imitates one as real.

The PDFs are made with PyMuPDF and carry a text layer, so the 'pdftext' reading works without an OCR
program. The numbers reuse the shape of the specification's own sample (cheque 984100, memo PN-1, report
116/02) so that the tally example of chapter 17 can be followed; every name is invented and says so.

`install_second_engine()` replaces the 'paddle' engine by a stand-in that returns the text-layer words
with chosen digits changed, so the two-engine comparison has real disagreements to find. It is a test
double: it proves the comparison logic, NOT the accuracy of any OCR engine.
"""

from __future__ import annotations

import io
from pathlib import Path

import pymupdf

from app.pipeline.ocr import engines

BUNDLE_PAGES: list[str] = [
    # 1
    "1\nFORWARDING REPORT\nTo the Hon'ble Judicial Magistrate First Class, Sampletown\n"
    "Police Station: Sample Town      District: Sampleshire\n"
    "Charge Sheet No. 116/02 dated 10/12/2002 in FIR No. I-CR 93/2002 is forwarded herewith.\n"
    "Sd/- Investigating Officer",
    # 2  (index: serial 4 twice, serial 5 absent)
    "2\nINDEX\nList of documents\n"
    "1   Forwarding report             1\n"
    "2   Final report                  3\n"
    "3   First Information Report      5\n"
    "4   Seizure panchnama             9\n"
    "4   Statement under section 161   10\n"
    "6   Bail application              12",
    # 3  (the number is written 116/2002 here: a variant of 116/02)
    "3\nFINAL REPORT UNDER SECTION 173 CrPC\nPolice Station: Sample Town\nDistrict: Sampleshire\n"
    "Charge Sheet No. 116/2002     Date: 10/12/2002\nFIR No. I-CR 93/2002\n"
    "Sections: IPC 406, 420, 120B\n"
    "Accused sent for trial\n1. Alpha Synthetic, aged 40, Share Broker\n"
    "Not sent for judicial proceedings\n1. Beta Synthetic, address not known",
    # 4
    "4\nProperty seized: Not specified\n"
    "Brief facts\nOn 19/03/2002 the accused issued cheque for Rs. 5,59,419.44 to the bank.\n"
    "List of witnesses\n1. Witness One, Manager, Sample Bank\n2. Witness Two, Clerk, Sample Bank\n"
    "Investigating Officer: G. D. Synthetic\nSd/- Police Sub Inspector",
    # 5
    "5\nFIRST INFORMATION REPORT\nSections 406, 420 IPC\nDated 18/08/2002\nThe complainant states as follows.",
    # 6  (printed 8: printed pages 6 and 7 do not appear)
    "8\nThe complainant further states that the securities were never delivered to the bank and the amount remains due.",
    # 7
    "9\nSEIZURE PANCHNAMA No. PN-1 dated 13/09/2002\nPanch witnesses\n1. Panch One, Sampletown\n2. Panch Two, Sampletown\n"
    "The following articles were seized:\n"
    "1. Cheque No. 984100 for Rs. 5,59,419.44 dated 19/03/2002\n"
    "2. Nine contract notes No. 7453, 7413\n"
    "3. Board resolution No. 4 dated 03/07/2002\n"
    '4. One CD marked "ALIP-A" serial no. SN12345',
    # 8
    "10\nStatement of Witness One recorded under section 161 CrPC\nDated 14/09/2002\n"
    "I am the manager of Sample Bank. I state that the cheque was presented and returned unpaid.",
    # 9  (an annexure inside the bundle: a xerox of the cheque)
    "11\nXerox copy of Cheque No. 984100\nSample Bank, Sampletown Branch\nPay Rs. 5,59,419.44\nDated 19/03/2002",
    # 10
    "12\nBAIL APPLICATION\nIn the Court of the Sessions Judge, Sampleshire\nThe applicant prays for bail.",
    # 11 blank
    "",
    # 12 (an exact repeat of page 8)
    "10\nStatement of Witness One recorded under section 161 CrPC\nDated 14/09/2002\n"
    "I am the manager of Sample Bank. I state that the cheque was presented and returned unpaid.",
]

SUPPLEMENTARY_PAGES: list[str] = [
    "Original Cheque No. 984100\nSample Bank, Sampletown Branch\nPay Rs. 5,59,419.44\nDated 19/03/2002",
    "Board Resolution No. 4\nResolved at the meeting of the Board of Directors held on 03/07/2002 that the manager is authorised.",
    "Letter dated 16/04/2002 from the bank\nTo the Investigating Officer\nWe enclose the statement requested.",
]


# A typed file in which one page carries only its page number: no page may be left without a reading (5 December 2026).
STAMP_ONLY_PAGES: list[str] = [
    "Letter dated 16/04/2002 from the bank\nTo the Investigating Officer\nWe enclose the statement requested.",
    "Scan page 2 of 3 pages",
    "Statement of account of Alpha Synthetic\nfrom 01/04/2001 to 31/03/2002\n02/04/2001  By cash  500.00",
]


def make_pdf(pages: list[str]) -> bytes:
    doc = pymupdf.open()
    for text in pages:
        page = doc.new_page(width=595, height=842)
        y = 60
        for line in text.split("\n"):
            page.insert_text((60, y), line, fontsize=11)
            y += 20
    data = doc.tobytes()
    doc.close()
    return data


_BYTES: dict[int, bytes] = {}


def pdf_stream(pages: list[str]) -> io.BytesIO:
    """The same list gives the SAME bytes every time (PyMuPDF stamps each new file with a fresh id, and the
    duplicate-upload rule compares bytes, so a re-upload test must send the identical file)."""
    if id(pages) not in _BYTES:
        _BYTES[id(pages)] = make_pdf(pages)
    return io.BytesIO(_BYTES[id(pages)])


def write_pdf(path: Path, pages: list[str]) -> Path:
    path.write_bytes(make_pdf(pages))
    return path


def install_second_engine(monkeypatch, changes: dict[str, str] | None = None) -> None:  # type: ignore[no-untyped-def]
    """Stand-in second reader: the text-layer words, with `changes` applied (e.g. {'984100': '984106'}).
    On a page without text it returns a reading with no words, so a blank page still has a second reading."""
    changes = changes or {}

    def fake(pdf_page: pymupdf.Page, image_path: Path | None, lang: str) -> engines.Reading:
        base = engines.read_pdftext(pdf_page, image_path, lang)
        if base is None:
            return engines.Reading("paddle", "", [], "test-double", "none")
        words = [engines.Word(changes.get(w.t, w.t), 91.0, w.x, w.y, w.w, w.h, w.line, w.block) for w in base.words]
        return engines.Reading("paddle", engines.words_to_text(words), words, "test-double", "none")

    monkeypatch.setitem(engines.ENGINES, "paddle", fake)
