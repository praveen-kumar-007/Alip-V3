# ALIP v2 recon (prompts Step 0): PARTIAL

Read-only. Two tool calls were made on 30 November 2026. Everything else in Step 0 is **NOT CHECKED** and says so.
Nothing below was taken from memory or from the specification.

## What was called, and what came back

**`alip_list_all_cases`**: 20 cases. The three named in the specification:

| Case | ALIP no. | v2 case_id | Files in v2 | Pages in v2 | Status |
|---|---|---|---|---|---|
| Nagpur | 1001 | 2 | 65 | 3,456 | Trial |
| Valsad | 1004 | 5 | 28 | 2,286 | Trial |
| Navsari | 1005 | 6 | 26 | 1,938 | Trial |

The other 17: osmanabad 1002, Wardha 1003, Gandevi 1006, Morbi 1007, Varacha 1008, Umra 1009, Adajan 1010,
Udna 1011, Anand 1012, Vishrambag 1013, Santracruz 1014, Santracruz 1015, Pimpri 1016, Sarojini Nagar 1017,
Patiala House 1018, Bhat Para 1019, EOW 1020.

**`alip_get_reading_coverage(case = 1004)`** (Valsad): pages 2,286; read 778; blank 2; unreadable 0; little text 16;
nothing read 1,490.

No page was read, so no fact about the content of any paper is stated here, and no (file name, p. N) citation is
given: none was obtained.

## Spec says / v2 shows / Match?

| Claim in the architecture PDF | What v2 showed | Match? |
|---|---|---|
| Valsad is ALIP 1004 | `alip_no` 1004, title "Valsad" | **CONFIRMED** |
| Navsari is ALIP 1005 | `alip_no` 1005, title "Navsari" | **CONFIRMED** |
| Nagpur is a case in v2 | `alip_no` 1001, title "Nagpur" (the prompts file does not give its number) | **CONFIRMED** |
| Valsad has 6 books and 1,539 pages | v2 holds 28 files and 2,286 pages for the case. That is more than six books; whether six of the 28 files are the six charge-sheet books of 300 + 317 + 230 + 172 + 267 + 253 pages was **not checked** (the file list was not read) | **NOT CHECKED** |
| Valsad has 6 charge sheets | not read | **NOT CHECKED** |
| Navsari 1.pdf: the offset changes inside the file (10, then 8, then 6; printed pages 14 and 15 absent) | not read | **NOT CHECKED** |
| Nagpur: seizure memos run from page 136 to 446; property table pages 22 to 28 with 32 items; memos 33 to 43 named in the index but absent | not read | **NOT CHECKED** |
| The v2 evidence tally is empty | not called | **NOT CHECKED** |

## One thing worth the user's attention

For Valsad, v2 reports **1,490 of 2,286 pages as "nothing read"**. That is v2's own coverage figure, returned by the
tool; why it is so (pages not yet processed, evidence files, scans without text) was not looked into. Before
relying on a v2 row for Valsad, check with `alip_get_reading_coverage` and the page image whether its page was read.

## Still to do for Step 0

Items 2 to 6 of the step: `alip_get_case_particulars`, `alip_list_case_data` and coverage for all three cases;
the Nagpur seizure register and the page each item cites; the evidence tally of each case; five pages of each
case read and viewed; three exact-string searches. Then fill the table above.
