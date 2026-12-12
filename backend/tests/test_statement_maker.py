"""The rule that reads whose statement a paper is, on a SYNTHETIC statement that opens with a 'Name :-' line."""

from __future__ import annotations

from typing import Any

from app.pipeline import s8_extract


class _Ctx:
    def __init__(self, text: str) -> None:
        self.pages = [(5, text)]
        self.span = {"start_page": 5, "end_page": 5, "evidence_text": None, "evidence_page": None}
        self.rows: list[dict[str, Any]] = []

    def insert(self, table: str, rule: str, page_ref: int, as_written: str, values: dict[str, Any], **kw: Any) -> int:
        self.rows.append({"table": table, "as_written": as_written, **values})
        return 1


def _maker(text: str) -> tuple[str, str]:
    ctx = _Ctx(text)
    s8_extract.EXTRACTORS["M14"](ctx)  # type: ignore[arg-type]
    return ctx.rows[0]["maker"], ctx.rows[0]["as_written"]


def test_the_maker_is_read_from_the_name_line_when_there_is_no_statement_of_heading() -> None:
    maker, head = _maker("MARATHI TRANSLATION — TYPED COPY\n[handwritten:] S-140 [handwritten sheet no.:] 442\nNagpur\nStatement Date : 01/05/2002\n"
                         "[statement handwritten in Marathi; translated below]\nName :- Synthetic Person Alpha, age - 50 years, r/o Sample Lane, Sample Town\n"
                         "On being asked in person I give my statement that I live at the above address.")
    assert maker == "Synthetic Person Alpha"
    assert "TYPED COPY" not in head and "handwritten" not in head        # the heading is the paper's, not the typist's


def test_the_heading_still_wins_and_a_statement_with_neither_is_left_for_a_person() -> None:
    assert _maker("Statement of Witness One recorded under section 161\nName :- Somebody Else")[0] == "Witness One"
    assert _maker("Further statement\nI state that the cheque was given to me on 19/03/2002.")[0] == s8_extract.NOT_READ
