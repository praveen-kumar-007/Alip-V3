"""A page's own heading beats a machine's label (D-40). Pure rules; the pages are SYNTHETIC, in the shape of a typed copy of
the printed police arrest form (heading on the first sheet, "Form : 3-B / 3-C" continuation sheets without it)."""

from __future__ import annotations

from app.pipeline.common import load_rules
from app.pipeline.s7b_heading_check import heading_code, page_codes

CFG = load_rules("segment_cues.yaml")
FORM_A = "ENGLISH TRANSLATION — TYPED COPY\n62\nARREST / COURT SURRENDER FORM Form : 3-A\n(Separate memo for each accused)\n1. *Dist. Sample"
FORM_B = "Form : 3-B\n8. The accused, after being informed of the grounds of arrest and his legal rights, was taken"
FORM_C = "63 Form : 3-C\n10. Whether finger-print taken or not ? : No"
STATEMENT = "Statement of a synthetic witness recorded on 01/01/2002\nI live at Sample Town and state as follows."


def test_the_arrest_form_heading_is_m18_and_its_sheets_follow_it() -> None:
    assert heading_code(FORM_A, CFG) == ("M18", "ARREST / COURT SURRENDER FORM Form : 3-A")
    assert heading_code(FORM_B, CFG) is None
    codes = page_codes({1: FORM_A, 2: FORM_B, 3: FORM_C, 4: FORM_A, 5: FORM_B}, CFG)
    assert {fp: c[0] for fp, c in codes.items()} == {1: "M18", 2: "M18", 3: "M18", 4: "M18", 5: "M18"}
    assert codes[1][2] and not codes[2][2]                   # own heading on the first sheet; the others inherit it


def test_inheritance_stops_after_three_sheets_and_a_long_line_is_not_a_heading() -> None:
    codes = page_codes({1: FORM_A, 2: FORM_B, 3: FORM_C, 4: "Form : 3-D", 5: STATEMENT}, CFG)
    assert 5 not in codes
    sentence = ("The witness stated that he had seen the arrest form being filled at the station in the presence of the "
                "officer, and that nothing else was written on it that day.")
    assert heading_code(sentence, CFG) is None
