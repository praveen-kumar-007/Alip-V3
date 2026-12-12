"""The seizure list read memo by memo. Every memo here is SYNTHETIC, written in the layouts of the first real file."""

from __future__ import annotations

from app.pipeline import s9_memos

FORM = """-: SEIZURE MEMO ( 2 ) :- Office of the Sample Bank Ltd., Sample Town.
1) Police Station :- Sample Town.
2) Cr. No. and Section :- 116/02, u/s 406, 420 I.P.C.
3) Seizing officer :- S. Officer, Dy. Superintendent of Police.
4) Name and address of the person :- Shri Alpha Synthetic, age 45 years, R/o Sample Lane,
from whom seized Sample Town.
5) Place of seizure :- Head Office, Sample Bank, Sample Town.
6) Date and time of seizure :- Dt. 1.5.02 at 18.00 hrs.
7) Description of the seized property :- (1) The application form for opening a new account, on which
the General Manager has signed.
(2) Xerox copy of PAN No. AABFH 0000A of Sample Trade Ltd.
(3) Cheque No. 984100 dt. 21.5.01 for Rs. 5,000/-.
The documents of the above description have been seized for the purpose of evidence.
Before me Sd/-
Names of the panchas : 1) Shri Panch One, age 30 years, R/o Sample Town.
2) Shri Panch Two, age 40 years, R/o Sample Town."""

SEARCH_1 = """105
Office Seizure Panchnama ( 10 ) Dt. 15/05/2002
Panchas :
1) Panch One, age 48 years, R/o Sample Town.
2) Panch Two, age 50 years, R/o Sample Town.
I, the officer, called the above panchas and went to Room Nos. 504 and
505. The office is of 20 x 15 feet. On search by the
panchas, the following documents were found and seized.
1) Xerox copy of the transactions done by Sample Dot Com Ltd. with Sample Bank, as per book
2463, from dt. 01/04/2001 to 31/03/2002 — pages 1 to 53.
2) 00.00/- Trial balance of Sample Trade Ltd. (99-00) — pages 1 to 18."""
SEARCH_2 = """106
= 2 =
3) One computer floppy with a black cover bearing the label "ALIP-A".
5) One office file containing xerox copies.
The documents and articles of the above description were signed by the panchas."""
OTHER = "SYNTHETIC BANK LIMITED\nStatement of account of Alpha Synthetic for April 2002."
LOOSE = "– 3 –\n6) File No. 6 – Sample and Company, Sample Town.\n7) File No. 7 – Sample India Limited."
PERSONS = """PANCHNAMA (28) Date 24/6/2002
Panch (1) Shri Panch One, age 32, occupation — service
(2) Shri Panch Two, age 40, occupation — business
The following persons are present:
(1) Smt. Person One, Vice President
(2) Shri Person Two, Vice President
(1) 5,000 = 00 One mobile handset of the Sample company.
(2) 15,000 = 00 One Palm top with charger.
(2) Person Two
(1) 1,00,000 = 00 One laptop, serial No. 99-XH-0000."""


def test_the_headings_the_papers_use_are_read_with_their_number_and_type() -> None:
    for line, no, kind in (("-: SEIZURE MEMO ( 2 ) :- Office of the Bank", "2", "Seizure Memo"), ("( Seizure Panchnama ) ( 4 )", "4", "Seizure Panchnama"),
                           ("Office Search Panchnama ( 11 ) Navi Mumbai, Dt. 17/05/2002", "11", "Office Search Panchnama"),
                           ("SEARCH / SEIZURE PANCHNAMA (14) Dt. 22/6/02", "14", "Search / Seizure Panchnama"), ("[PANCHNAMA] (16)", "16", "Panchnama"),
                           ("-: SEIZURE MEMO :- (15)", "15", "Seizure Memo"), ("SEIZURE PANCHNAMA No. PN-1 dated 13/09/2002", "PN-1", "Seizure Panchnama")):
        got = s9_memos.memo_heading([line])
        assert got and (got["no"], got["kind"]) == (no, kind), line
    for line in ("Panchnama continued — Dt. 9/5/2002 Page No. 2", "27. Seizure Memo No. [7] 7.5.2002 78 to 80 3", "Reverse of the Seizure Memo (15).",
                 "Panchnama 5/5/2002", "The said panchnama was written by the police"):
        assert s9_memos.memo_heading([line]) is None, line


def test_the_memo_form_gives_its_articles_and_not_its_fields_or_its_panchas() -> None:
    got = s9_memos.read_articles([(7, FORM)])
    assert [(i["no"], i["numbered"]) for i in got["items"]] == [("1", True), ("2", True), ("3", True)]
    assert got["items"][0]["description"] == "The application form for opening a new account, on which the General Manager has signed."
    assert got["items"][2]["description"] == "Cheque No. 984100 dt. 21.5.01 for Rs. 5,000/-."      # the closing sentence is not part of it
    assert got["form_fields"] == 7 and got["persons"] >= 1 and got["gaps"] == []
    # one article written in the field without a number is still the memo's article
    one = s9_memos.read_articles([(9, "SEIZURE MEMO (32)\n7) Description of the seized property :- 1 – lap-top of the Sample company, with bag.\n"
                                      "The muddemal of the above description was produced.")])
    assert [(i["no"], i["numbered"], i["description"]) for i in one["items"]] == [("1", False, "1 – lap-top of the Sample company, with bag.")]


def test_one_memo_runs_over_its_pages_whatever_they_are_labelled_and_stops_at_another_paper() -> None:
    pages = [{"fp": 181, "text": SEARCH_1, "family": True}, {"fp": 182, "text": SEARCH_2, "family": False},      # labelled something else
             {"fp": 183, "text": OTHER, "family": False}, {"fp": 184, "text": FORM, "family": True},
             {"fp": 230, "text": LOOSE, "family": True}]
    memos = s9_memos.group_memos(pages)
    assert [(m["no"], m["kind"], [p["fp"] for p in m["pages"]], [p["fp"] for p in m["joined"]]) for m in memos] == [
        ("10", "Office Seizure Panchnama", [181, 182], [230]), ("2", "Seizure Memo", [184], [])]
    ten = memos[0]["articles"]
    # "505. The office ..." and "2463, from dt. ..." at the start of a line are not articles; the loose sheet carries the numbering on
    assert [i["no"] for i in ten["items"]] == ["1", "2", "3", "5", "6", "7"] and ten["gaps"] == [4]
    assert ten["items"][0]["description"].endswith("pages 1 to 53.") and ten["items"][0]["page"] == 181 and ten["items"][5]["page"] == 230
    assert ten["persons"] == 2


def test_the_cases_settled_against_the_pages_of_the_first_real_file() -> None:
    # a panch signing as "2) Sd/-" is not article 2; the article written in the field without a number is the only one
    one = s9_memos.read_articles([(283, "SEIZURE MEMO (19)\n6) From whom seized :- Shri Person One, age 52 years.\n"
                                        "7) Description of the seized property :- Attendance register of the meetings of the Board,\n"
                                        "having in all 398 pages.\nThe register of the description in column No. 7 above is being seized.\n"
                                        "( S. Officer ) Signature of panchas 1) Sd/- [signature]\n2) Sd/-\nCopy of the Seizure Memo received. Sd/-")])
    assert [(i["no"], i["numbered"]) for i in one["items"]] == [("1", False)] and one["items"][0]["description"].endswith("398 pages.")
    # the field label worded differently and broken over two lines
    three = s9_memos.read_articles([(288, "SEIZURE MEMO (22)\n7) What was seized (description of :- 1) 1 Sample laptop, Serial No. 3J13, with\n"
                                          "the property) cover and adapter.\n2) Palmtop, Serial No. 3C80, with adapter.\n3) Mobile phone, Serial No. 4492.\n"
                                          "The property of the above description has been seized.")])
    assert [i["no"] for i in three["items"]] == ["1", "2", "3"]
    # a panchnama told as running text: what was taken stands on lines of its own, each with its value in front
    told = s9_memos.read_articles([(275, "[PANCHNAMA] (16)\nOn looking in the lower drawer, 7 CDs in all were found, and they were taken\ninto possession.\n"
                                         "00.00 – Seven C.D.\n00 = 00 One fax message, FAX No. 079 0000000, dt. 20.04.02.\nThe said panchnama was concluded at 14.00 hrs.")])
    assert [(i["numbered"], i["description"]) for i in told["items"]] == [(False, "00.00 – Seven C.D."), (False, "00 = 00 One fax message, FAX No. 079 0000000, dt. 20.04.02.")]


def test_persons_who_produced_the_articles_are_not_articles_and_each_starts_a_list() -> None:
    got = s9_memos.read_articles([(299, PERSONS)])
    assert [(i["no"], i["sub_list"]) for i in got["items"]] == [("1", 0), ("2", 0), ("1", 1)]
    assert got["persons"] == 4 and "mobile handset" in got["items"][0]["description"]
