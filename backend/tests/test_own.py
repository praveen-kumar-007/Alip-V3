"""The document itself, not a place that mentions it (decision D-30, 2 December 2026).

Every text here is SYNTHETIC: invented names, banks and numbers, written in the SHAPES of real pages of the first
charge sheet (a memo line "Paid cheque No. ... dt. ... for the amount of .../-", a bank's letter "You have deposited
Cheque No. ...", a deal confirmation with FACE VALUE / ACCRUED INTEREST / SETTLEMENT AMOUNT, a fund-flow chart).
Nothing here was copied from a real page.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

import pytest

from app.domain.details import item_details
from app.domain.identifiers import find_identifiers
from app.domain.own import labelled_fields, page_facts, paper_kind
from app.domain.values import find_money
from app.pipeline import s11_tally
from app.pipeline.s7_segments import classify_item_kind
from app.pipeline.s10_handover import own_facts

CHEQUE = ("TYPED COPY\n[handwritten sheet no.:] 41\nCheque No. 111222\nSample Co-op. Bank Ltd., Sampletown Branch\n"
          "Date: 16.03.2001\nPay Alpha Synthetic Trading Ltd. or order\nRupees Fifteen Crores Fourteen Lacs Eighty Thousand only\n"
          "Rs. 15,14,80,000/-\nA/c No. 2468\nSd/- Authorised Signatory")
BANK_LETTER = ("SAMPLE SAHAKARI BANK LTD.\nFort Branch, Sampletown\n8.1.2002\nTo,\nAlpha Synthetic Trading Ltd.\nDear Sir,\n"
               "Sub. : Confirmation of transactions\nYou are maintaining a Current A/c No. 2468 at our branch. You have deposited "
               "Cheque No. 111222 for Rs. 15,14,80,000/- on 16.03.2001. The said cheque has been cleared.\nYours faithfully,\nManager")
CHART = ("FUND FLOW OF ALPHA SYNTHETIC TRADING LTD.\nDate   Cheque No.   Amount (Rs. crores)   Receiving Bank   A/c No.\n"
         "16.03.01 cheque no. 111222 15.15 Sample Bank 2468\n19.03.01 cheque no. 111223 15.00 Sample Bank 2364\n"
         "19.03.01 cheque no. 111224 15.00 Other Bank 2470\n20.03.01 cheque no. 111225 4.00 Other Bank 2599\n21.03.01 cheque no. 111226 1.06 Third Bank 31")
CONFIRMATION = ("BETA SYNTHETIC MERCHANTS PVT. LTD.\nContract Note No. 7267\n25/01/2002\nTo,\nTHE SAMPLE DIST. CENTRAL CO-OP. BANK LTD.\n"
                "Dear Sir/Madam,\nWe hereby confirm the following transaction for the value date 25/01/2002.\n"
                "SCRIP NAME\n:  10.20% GOI 2005\nFACE VALUE\n:  15,00,00,000.00 (Fifteen Crores Only)\nRATE\n:  107.98\nINTEREST DAYS\n:  93\n"
                "PRINCIPAL AMOUNT\n:  16,19,70,000.00\nACCRUED INTEREST\n:  39,52,500.00\nSETTLEMENT AMOUNT\n:  16,59,22,500.00\n"
                "For BETA SYNTHETIC MERCHANTS PVT LTD.\nAuthorised Signatory")
DELIVERY_LETTER = ("GAMMA SYNTHETIC SECURITIES LTD.\n31/01/2002\nTo,\nThe Manager, Sample Bank\nDear Sir,\nSub: Delivery of securities\n"
                   "We hereby deliver the same against your purchase dated 31/01/2002. 1. 10.20% GOI 2005 - Contract Note No.7267 "
                   "Trade Date: 31/01/2002 Face Value: Rs.15,00,00,000/-\nYours faithfully")


def supplied(id_: int, text: str, *, page: int = 50, details: bool = True) -> dict[str, Any]:
    """One supplied paper as stage 10 stores it and stage 11 loads it."""
    own = own_facts([(page, text)], paper_kind(text, classify_item_kind))
    return {"id": id_, "item_kind": own["kind"], "own": own, "ids": {(n["kind"], n["norm"]) for n in own["numbers"]}, "item_date": None, "amount": None,
            "label_text": None, "serial_no": None, "vec": None, "description": text.splitlines()[0], "page_start": page, "page_count": 1,
            "details": item_details(text) if details else {}}


def seized(description: str, **kw: Any) -> dict[str, Any]:
    """One line of a seizure memo as stage 9 stores it."""
    return {"id": 1, "item_kind": classify_item_kind(description)[0], "description": description,
            "ids": {(f.kind, f.norm) for f in find_identifiers(description)}, "item_date": None, "amount": None, "label_text": None,
            "serial_no": None, "vec": None, "details": item_details(description), **kw}


# --------------------------------------------------------------------------- what a paper is
@pytest.mark.parametrize(("text", "kind"), [
    (CHEQUE, "cheque"), (BANK_LETTER, "letter"), (CONFIRMATION, "contract_note"), (DELIVERY_LETTER, "letter"), (CHART, "other"),
    ("11\nXerox copy of Cheque No. 984100\nSample Bank, Sampletown Branch\nPay Rs. 5,59,419.44", "cheque"),
    ("Sample Bank\nTo,\nThe Investigating Officer\nSub: Cheque No. 984100 returned unpaid\nDear Sir,\nThe cheque was returned.", "letter"),
    ("STATEMENT OF ACCOUNT\nA/c No. 2468   Alpha Synthetic\nfrom 01/04/2000 to 31/03/2001", "bank_statement"),
])
def test_what_a_paper_is_comes_from_its_title_not_from_words_inside_it(text: str, kind: str) -> None:
    assert paper_kind(text, classify_item_kind) == kind


@pytest.mark.parametrize(("line", "kind"), [
    ("Letter stating that Contract Note No. 6753, the purchase of securities of Rs. 20 crore, is under completion", "letter"),
    ("Paid cheque No. 111222 dt. 16.3.01 in the name of the Alpha company, for the amount of 15,14,80,000/-", "cheque"),
    ("Contract No. 6565, 11.83% G.O.I. 2014", "contract_note"), ("Statement letter regarding the interest given by the company", "letter"),
    ("One cheque book of Sample Bank", "cheque"), ("Covering letter with receipt", "covering_letter"),
])
def test_the_keyword_written_first_says_what_an_article_is(line: str, kind: str) -> None:
    assert classify_item_kind(line)[0] == kind


def test_a_number_is_a_papers_own_only_when_the_paper_is_that_thing() -> None:
    own = lambda text: {(n["kind"], n["norm"]) for n in page_facts(text, classify_item_kind)["numbers"]}   # noqa: E731
    assert own(CHEQUE) == {("cheque", "111222")}                       # the account number on a cheque does not name the cheque
    assert own(BANK_LETTER) == set()                                   # a letter QUOTES the cheque and the account
    assert own(DELIVERY_LETTER) == set()                               # a letter QUOTES the contract note
    assert own(CONFIRMATION) == {("contract_note", "7267")}
    chart = page_facts(CHART, classify_item_kind)
    assert chart["numbers"] == [] and chart["kind"] == "other"         # a chart lists cheques; it is none of them


def test_a_page_that_lists_many_numbers_of_its_own_sort_bears_none_of_them() -> None:
    register = "Cheque book\nCheques issued: cheque no. 949551, 949552, 949553, 949554, 949555"
    facts = page_facts(register, classify_item_kind)
    assert facts["kind"] == "cheque" and facts["numbers"] == [] and facts["listed"] == 5


def test_the_values_a_contract_note_states_are_read_under_their_labels() -> None:
    assert labelled_fields(CONFIRMATION) == {
        "settlement amount": "16,59,22,500.00", "principal amount": "16,19,70,000.00", "accrued interest": "39,52,500.00",
        "interest days": "93", "face value": "15,00,00,000.00 (Fifteen Crores Only)", "scrip name": "10.20% GOI 2005", "rate": "107.98"}


@pytest.mark.parametrize(("text", "values"), [
    ("for the amount of 15,14,80,000/-", {"151480000.00"}), ("Cheque of Rs. 40 crore given to the Bank", {"400000000.00"}),
    ("PRINCIPAL AMOUNT : 16,19,70,000.00", {"161970000.00"}), ("Rs. 5,59,419.44 dated 19/03/2002", {"559419.44"}),
    ("pages 12,13 and cheque No. 984100 dt. 16.3.01", set()), ("the purchase of securities of 20 crore", {"200000000.00"}),
    ("sale price was 569.94 lakhs", {"56994000.00"}), ("Contract Note No. LBL/NSE/01, 2,000/0006,472", set()),
])
def test_money_is_read_in_the_ways_memos_and_papers_write_it(text: str, values: set[str]) -> None:
    assert {str(v) for v in find_money(text)} == values


@pytest.mark.parametrize(("text", "found"), [
    ("Contract No. 6565, 11.83% G.O.I. 2014", {("contract_note", "6565")}), ("Contract Note No.7267 Trade Date: 31/01/2002", {("contract_note", "7267")}),
    ("Contract entered into with Sample Dealers in 2001", set()),
])
def test_a_contract_number_is_read_with_or_without_the_word_note(text: str, found: set[tuple[str, str]]) -> None:
    assert {(f.kind, f.norm) for f in find_identifiers(text) if f.kind == "contract_note"} == found


# --------------------------------------------------------------------------- the tally: the document itself
MEMO_CHEQUE = "Paid cheque No. 111222 dt. 16.3.01 in the name of the Alpha company, for the amount of 15,14,80,000/-."


def test_only_the_cheque_itself_is_the_cheque() -> None:
    """The user's rule of 2 December 2026. The cheque is listed in a memo; its number is ALSO written in a bank's letter
    and in a fund-flow chart. Only the cheque is found; the letter and the chart are neither counted nor shown."""
    hits = s11_tally.match_item(seized(MEMO_CHEQUE), [supplied(10, BANK_LETTER), supplied(11, CHART), supplied(12, CHEQUE)], set(), 0.6)
    assert [(h["item"]["id"], h["pass_no"], h["result"]) for h in hits] == [(12, 1, "MATCHED")]
    why = hits[0]["matched_on"]
    assert "cheque no. 111222 as its own number" in why and "date 16.03.2001 agrees" in why and "amount Rs. 15,14,80,000 agrees" in why


def test_where_only_mentions_exist_the_cheque_is_not_found_and_nothing_is_shown() -> None:
    assert s11_tally.match_item(seized(MEMO_CHEQUE), [supplied(10, BANK_LETTER), supplied(11, CHART)], set(), 0.6) == []


def test_the_right_number_with_another_amount_or_date_is_put_to_a_person_not_counted() -> None:
    other_amount = CHEQUE.replace("15,14,80,000", "15,14,08,000")
    hits = s11_tally.match_item(seized(MEMO_CHEQUE), [supplied(12, other_amount)], set(), 0.6)
    assert [(h["pass_no"], h["result"]) for h in hits] == [(1, "PROBABLE")]
    assert "the amount differs (memo: Rs. 15,14,80,000; paper: Rs. 15,14,08,000)" in hits[0]["matched_on"]
    other_date = CHEQUE.replace("16.03.2001", "19.03.2001")
    hits = s11_tally.match_item(seized(MEMO_CHEQUE), [supplied(12, other_date)], set(), 0.6)
    assert hits[0]["result"] == "PROBABLE" and "the date differs (memo: 16.03.2001; paper: 19.03.2001)" in hits[0]["matched_on"]


def test_a_number_one_figure_apart_with_the_same_date_and_amount_is_put_to_a_person_as_a_possible_misreading() -> None:
    one_off = CHEQUE.replace("111222", "111223")
    hits = s11_tally.match_item(seized(MEMO_CHEQUE), [supplied(12, one_off)], set(), 0.6)
    assert [(h["pass_no"], h["result"]) for h in hits] == [(1, "PROBABLE")] and "ONE figure differs" in hits[0]["matched_on"]
    another_cheque = one_off.replace("15,14,80,000", "4,00,00,000").replace("16.03.2001", "19.03.2001")   # another number AND other values
    assert s11_tally.match_item(seized(MEMO_CHEQUE), [supplied(12, another_cheque)], set(), 0.6) == []


def test_a_contract_note_is_matched_by_its_number_and_shows_its_amount_and_interest() -> None:
    line = seized("Contract Note No. 7267, 10.20% G.O.I. 2005, dt. 25.01.2002")
    hits = s11_tally.match_item(line, [supplied(20, DELIVERY_LETTER), supplied(21, CONFIRMATION)], set(), 0.6)
    assert [(h["item"]["id"], h["result"]) for h in hits] == [(21, "MATCHED")]
    why = hits[0]["matched_on"]
    assert "contract no. 7267 as its own number" in why and "security 10.2% agrees" in why
    for shown in ("face value 15,00,00,000.00", "principal amount 16,19,70,000.00", "accrued interest 39,52,500.00", "settlement amount 16,59,22,500.00"):
        assert shown in why


def test_a_letter_about_a_contract_note_is_a_letter_and_is_not_matched_to_the_note_itself() -> None:
    line = seized("Letter stating that Contract Note No. 7267, the purchase of securities of Rs. 15 crore, is under completion of formalities")
    assert line["item_kind"] == "letter"
    assert s11_tally.match_item(line, [supplied(21, CONFIRMATION)], set(), 0.6) == []


def test_a_cheque_inside_a_bunch_is_found_on_its_own_page() -> None:
    cover = "Sample Bank\nTo,\nThe Investigating Officer\nDear Sir,\nWe enclose the paid cheques asked for.\nYours faithfully"
    own = own_facts([(70, cover), (71, CHEQUE), (72, CHEQUE.replace("111222", "111333"))], "letter")
    bunch = {**supplied(30, cover, page=70), "own": own, "ids": {(n["kind"], n["norm"]) for n in own["numbers"]}}
    assert [(n["norm"], n["page"]) for n in own["numbers"]] == [("111222", 71), ("111333", 72)]
    hits = s11_tally.match_item(seized(MEMO_CHEQUE), [bunch], set(), 0.6)
    assert [(h["result"]) for h in hits] == ["MATCHED"] and "(file p. 71)" in hits[0]["matched_on"]


def test_a_statement_of_the_same_account_for_another_period_is_not_the_statement() -> None:
    line = seized("Xerox copy of the statement of account, A/c No. 2468 of Sample Bank, from dt. 01/04/2000 to 31/03/2001")
    same = "STATEMENT OF ACCOUNT\nSample Bank, Sampletown\nA/c No. 2468   Alpha Synthetic\nfrom 01/04/2000 to 31/03/2001\n02/04/2000  By cash  500.00"
    later = same.replace("01/04/2000 to 31/03/2001", "01/04/2001 to 31/03/2002")
    hits = s11_tally.match_item(line, [supplied(40, later), supplied(41, same)], set(), 0.6)
    assert [(h["item"]["id"], h["result"]) for h in hits] == [(40, "PROBABLE"), (41, "MATCHED")]
    assert "the period differs" in hits[0]["matched_on"] and "period agrees" in hits[1]["matched_on"]


def test_a_line_without_a_number_is_proposed_only_on_a_date_and_a_name_it_shares_with_the_paper() -> None:
    line = seized("Contract letter entered into with Indrasynth dt. 25/01/2002")
    paper = "INDRASYNTH MERCHANTS PVT. LTD.\n25/01/2002\nTo,\nThe Sample Bank\nDear Sir/Madam,\nWe hereby confirm the following transaction."
    same_day_other_firm = paper.replace("INDRASYNTH", "OTHERSYNTH")
    other_day = paper.replace("25/01/2002", "26/01/2002")
    hits = s11_tally.match_item(line, [supplied(50, same_day_other_firm), supplied(51, other_day), supplied(52, paper)], set(), 0.6)
    assert [(h["item"]["id"], h["pass_no"], h["result"]) for h in hits] == [(52, 2, "PROBABLE")]
    assert hits[0]["matched_on"] == "same date (25.01.2002) and the same name on both: indrasynth"


def test_likeness_is_off_without_a_model_and_never_overrides_a_number_or_a_kind() -> None:
    vec = [1.0] + [0.0] * 1023
    a_cheque = {**seized(MEMO_CHEQUE), "vec": vec}
    look_alike = {**supplied(60, BANK_LETTER), "vec": vec}                     # reads exactly alike, but is a letter and bears no cheque number
    assert s11_tally.match_item(a_cheque, [look_alike], set(), 0.1) == []
    unnumbered = {**seized("Letter of the bank regarding clearing"), "vec": vec}
    assert [(h["pass_no"], h["result"]) for h in s11_tally.match_item(unnumbered, [look_alike], set(), 0.1)] == [(4, "PROBABLE")]
    assert s11_tally.match_item(unnumbered, [look_alike], set(), None) == []   # no model that understands meaning: the pass is off


LEDGER = ("Sheet Control No. C/A / B No. 028152 Ledger No.\nCheques Issued   Stop Payment   Particulars of O/D Limits\n"
          "DATE PARTICULARS CHEQUE NO. DEBIT Rs. P. CREDIT Rs. P. BALANCE Rs. P.\nBrought Forward\nCarried Forward\n"
          "The Statement of Account with Sample State Co-op. Bank Ltd.\n"
          "The first two rows show cheque Nos. 111222 and 111223 with credits of Rs. 15,14,80,000 and Rs. 4,00,00,000.")


def test_a_ledger_sheet_that_posts_the_cheque_is_a_statement_and_not_the_cheque() -> None:
    """Seen on the server on 2 December 2026: a ledger sheet whose printed form has a box "Cheques Issued" was taken for
    a cheque, and the cheques posted in its rows were found on it."""
    facts = page_facts(LEDGER, classify_item_kind)
    assert facts["kind"] == "bank_statement" and facts["numbers"] == []
    assert s11_tally.match_item(seized(MEMO_CHEQUE), [supplied(13, LEDGER)], set(), 0.6) == []


def test_a_number_below_the_head_of_a_paper_is_not_its_own() -> None:
    cheque_with_a_remark = "Cheque\nSample Bank, Sampletown Branch\n" + "\n".join(f"line {i} of the form" for i in range(20)) + "\nreturned with cheque no. 111222"
    assert page_facts(cheque_with_a_remark, classify_item_kind)["numbers"] == []


def test_same_kind_date_and_amount_is_a_proposal_and_not_where_the_security_differs_or_in_a_table() -> None:
    line = seized("Cheque dt. 19/03/2002 for Rs. 5,59,419.44", item_date=date(2002, 3, 19), amount=Decimal("559419.44"))
    cheque = "Cheque\nSample Bank, Sampletown Branch\nDate 19/03/2002\nPay Rs. 5,59,419.44"
    hits = s11_tally.match_item(line, [supplied(70, cheque)], set(), 0.6)
    assert [(h["pass_no"], h["result"]) for h in hits] == [(2, "PROBABLE")] and "date 19.03.2002 and amount Rs. 5,59,419.44 on both" in hits[0]["matched_on"]
    note = seized("Letter dt. 25.1.02 regarding purchase of Govt. security 9.39% (2011) of Rs. 15 crore")
    other_security = "BETA SYNTHETIC LTD.\n25/01/2002\nTo,\nThe Bank\nDear Sir,\nSCRIP NAME : 10.20% GOI 2005\nFACE VALUE : 15,00,00,000.00"
    assert s11_tally.match_item(note, [supplied(72, other_security)], set(), 0.6) == []
    table = "Cheque register\n" + "\n".join(f"{d:02d}/03/2002  Rs. {d},59,419.44" for d in range(10, 25))
    assert s11_tally.match_item(line, [supplied(71, table)], set(), 0.6) == []
